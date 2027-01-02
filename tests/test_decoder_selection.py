"""Focused tests for Windows RTL-SDR serial selection."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import devices
from app.config import Config
from app.decoder_manager import DecoderManager
from app.decoder import DecoderClient, parse_passing


class DummyEngine:
    decoder_online = False
    decoder_last_msg = 0

    def log(self, *_args):
        pass

    def mono(self):
        return 0


class DecoderSelectionTest(unittest.TestCase):
    def test_bundled_decoder_lists_custom_eeprom_serial(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'vendor' / 'decoder' / 'YurLapsDecoder.exe'
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b'MZ')
            with patch.object(devices, 'IS_WINDOWS', True), \
                 patch.object(devices, 'app_root', return_value=Path(folder)), \
                 patch.object(devices, '_run', return_value='YURLAPS_DEVICE\t0\tYD0001\n'):
                found = devices.list_sdr_devices('0x1234', '0xabcd')
            self.assertEqual([(d['serial'], d['source'], d['selectable']) for d in found],
                             [('YD0001', 'decoder', True)])

    def test_manager_rejects_unpatched_decoder(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch('app.decoder_manager.default_data_dir', return_value=Path(folder)):
            exe = Path(folder) / 'YurLapsDecoder.exe'
            exe.write_bytes(b'MZ')
            manager = DecoderManager(Config(), DummyEngine())
            result = type('Result', (), {'returncode': 1, 'stdout': b'', 'stderr': b'unknown option'})()
            with patch('app.decoder_manager.subprocess.run', return_value=result), \
                 patch('app.decoder_manager.subprocess.Popen') as launch:
                self.assertFalse(manager._start_process(exe))
                launch.assert_not_called()

    def test_saved_old_decoder_path_falls_back_to_bundled_decoder(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch('app.decoder_manager.default_data_dir', return_value=Path(folder)), \
             patch('app.decoder_manager.app_root', return_value=Path(folder)):
            old = Path(folder) / 'old_decoder.exe'
            old.write_bytes(b'MZ')
            bundled = Path(folder) / 'vendor' / 'decoder' / 'YurLapsDecoder.exe'
            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b'MZ')
            manager = DecoderManager(Config(decoder_exe=str(old)), DummyEngine())
            self.assertEqual(manager.find_decoder(), bundled)

    def test_saved_serial_is_tried_even_if_windows_scan_misses_it(self):
        cfg = Config(decoder_device_serial='YD0001',
                     decoder_devices={'YD0001': {'enabled': True}})
        with tempfile.TemporaryDirectory() as folder, \
             patch('app.decoder_manager.default_data_dir', return_value=Path(folder)):
            manager = DecoderManager(cfg, DummyEngine())
            manager._device_present = False
            with patch.object(manager, 'find_decoder', return_value=Path(folder) / 'YurLapsDecoder.exe'), \
                 patch.object(manager, '_start_process', side_effect=lambda _: manager._stop_event.set() or False) as launch:
                manager.run()
            launch.assert_called_once()

    def test_only_opn_and_amb_reach_engine_even_with_old_decoder(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(
                (passing.transponder_type, passing.transponder_id))
            def on_timesync(self, _parts): self.seen.append('timesync')

        engine = Engine()
        client = DecoderClient(engine, 'inproc://test')
        for typ in ('RC3', 'RC4', 'RC4Hybrid', 'Vostok'):
            client.process_message(f'P 100 {typ} 44 -30 2 90000')
            client.process_message(f'T 100 {typ} 44 123')
            self.assertIsNone(parse_passing(f'P 100 {typ} 44 -30 2 90000'))
        client.process_message('L 100 START -30')
        client.process_message('L 101 DONE 44 5')
        self.assertEqual(engine.seen, [])
        self.assertEqual(client.rx_counts['bad'], 0)
        client.process_message('P 102 YUL 45 -30 2 90000')
        client.process_message('P 103 YUL 46 -30 2 90000')
        self.assertEqual(engine.seen, [('YUL', 45), ('YUL', 46)])
        self.assertEqual(parse_passing('P 103 YUL 46 -30 2 90000').transponder_type, 'YUL')

    def test_passing_jitter_is_reordered_by_decoder_timestamp(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(
                (passing.transponder_id, passing.decoder_timecode))
        engine = Engine()
        client = DecoderClient(engine, "inproc://test", reorder_ms=40)
        client._reorder_enabled = True
        client._dispatch_message("P 120 YUL 11 -30 2 90000")
        client._dispatch_message("P 100 YUL 22 -30 2 90000")
        self.assertEqual(engine.seen, [])
        client._flush_pending(force=True)
        self.assertEqual(engine.seen, [(22, 100), (11, 120)])

    def test_opn_and_amb_share_one_timestamp_order(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(
                (passing.transponder_type, passing.transponder_id))

        engine = Engine()
        client = DecoderClient(engine, "inproc://test", reorder_ms=40)
        client._reorder_enabled = True
        client._dispatch_message("P 120 YUL 11 -30 2 90000")
        client._dispatch_message("P 100 YUL 22 -30 2 90000")
        client._flush_pending(force=True)
        self.assertEqual(engine.seen, [("YUL", 22), ("YUL", 11)])

    def test_three_passings_wait_for_quiet_window(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(passing.transponder_id)

        engine = Engine()
        client = DecoderClient(engine, 'inproc://test', reorder_ms=40)
        client._reorder_enabled = True
        with patch('app.decoder.time.monotonic') as clock:
            for arrival, timestamp, transponder in [(1.0, 120, 1),
                                                    (1.02, 115, 2),
                                                    (1.035, 100, 3)]:
                clock.return_value = arrival
                client._dispatch_message(f'P {timestamp} YUL {transponder} -30 2 90000')
            clock.return_value = 1.074
            client._flush_pending()
            self.assertEqual(engine.seen, [])
            clock.return_value = 1.076
            client._flush_pending()
        self.assertEqual(engine.seen, [3, 2, 1])

    def test_continuous_passings_flush_at_max_wait(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(passing.transponder_id)

        engine = Engine()
        client = DecoderClient(engine, 'inproc://test', reorder_ms=40, max_reorder_ms=150)
        client._reorder_enabled = True
        with patch('app.decoder.time.monotonic') as clock:
            for i, arrival in enumerate((1.0, 1.035, 1.07, 1.105, 1.14)):
                clock.return_value = arrival
                client._dispatch_message(f'P {100+i} YUL {i+1} -30 2 90000')
            self.assertEqual(engine.seen, [])
            clock.return_value = 1.151
            client._flush_pending()
        self.assertEqual(engine.seen, [1, 2, 3, 4, 5])

    def test_decoder_clock_reset_does_not_mix_batches(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing): self.seen.append(passing.decoder_timecode)

        engine = Engine()
        client = DecoderClient(engine, 'inproc://test', reorder_ms=40)
        client._reorder_enabled = True
        client._dispatch_message('P 100000 YUL 1 -30 2 90000')
        client._dispatch_message('P 200 YUL 2 -30 2 90000')
        self.assertEqual(engine.seen, [100000])
        client._flush_pending(force=True)
        self.assertEqual(engine.seen, [100000, 200])

    def test_deferred_callback_failure_keeps_next_passing(self):
        class Engine:
            def __init__(self): self.seen = []
            def log(self, *_args): pass
            def on_passing(self, passing):
                self.seen.append(passing.transponder_id)
                if passing.transponder_id == 1:
                    raise RuntimeError('storage failed')

        engine = Engine()
        client = DecoderClient(engine, 'inproc://test', reorder_ms=40)
        client._reorder_enabled = True
        with tempfile.TemporaryDirectory() as folder, \
             patch('app.config.default_data_dir', return_value=Path(folder)):
            client._dispatch_message('P 100 YUL 1 -30 2 90000')
            client._dispatch_message('P 101 YUL 2 -30 2 90000')
            with self.assertLogs('app.decoder', level='ERROR'):
                client._flush_pending(force=True)
            self.assertIn('storage failed', (Path(folder) / 'receiver-errors.log').read_text())
        self.assertEqual(engine.seen, [1, 2])

    def test_windows_pnp_serial_and_duplicate_rejection(self):
        rows = [
            {"Name": "RTL-SDR", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\YD0001", "Service": "WinUSB"},
            {"Name": "RTL-SDR", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\YD0001", "Service": "WinUSB"},
        ]
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices.ctypes, "CDLL", side_effect=OSError("missing")), \
             patch.object(devices.ctypes.util, "find_library", return_value=None), \
             patch.object(devices, "_run", return_value=json.dumps(rows)):
            found = devices.list_sdr_devices()
            self.assertEqual([x["serial"] for x in found], ["YD0001", "YD0001"])
            self.assertTrue(all(not x["selectable"] for x in found))
            self.assertTrue(devices.detect().present)

    def test_location_id_is_not_serial(self):
        rows = [{"Name": "RTL-SDR", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\6&ABC&0&2"}]
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices.ctypes, "CDLL", side_effect=OSError("missing")), \
             patch.object(devices.ctypes.util, "find_library", return_value=None), \
             patch.object(devices, "_run", return_value=json.dumps(rows)):
            self.assertEqual(devices.list_sdr_devices()[0]["serial"], "")

    def test_pnp_and_detection_cover_both_supported_pids(self):
        rows = [
            {"Name": "RTL-SDR", "PNPDeviceID": "USB\\VID_0BDA&PID_2832\\YD2832",
             "Service": "WinUSB"},
            {"Name": "RTL-SDR", "PNPDeviceID": "USB\\VID_0BDA&PID_2838\\YD2838",
             "Service": "WinUSB"},
            {"Name": "Other", "PNPDeviceID": "USB\\VID_1234&PID_5678\\YD9999",
             "Service": "WinUSB"},
        ]
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices.ctypes, "CDLL", side_effect=OSError("missing")), \
             patch.object(devices.ctypes.util, "find_library", return_value=None), \
             patch.object(devices, "_run", return_value=json.dumps(rows)):
            found = devices.list_sdr_devices()
            self.assertEqual([x["serial"] for x in found], ["YD2832", "YD2838"])
            self.assertTrue(devices.detect().present)

    def test_detect_auto_selects_each_supported_pid_and_interface(self):
        for pid in ("2838", "2832"):
            rows = [
                {"Name": "RTL2832U",
                 "PNPDeviceID": f"USB\\VID_0BDA&PID_{pid}\\6&1&0",
                 "Service": "RTL2832U", "Status": "OK"},
                {"Name": "Bulk-In, Interface 0",
                 "PNPDeviceID": f"USB\\VID_0BDA&PID_{pid}&MI_00\\7&2&0",
                 "Service": "WinUSB", "Status": "OK"},
                {"Name": "Bulk-In, Interface 1",
                 "PNPDeviceID": f"USB\\VID_0BDA&PID_{pid}&MI_01\\7&2&1",
                 "Service": "", "Status": "OK"},
            ]
            with self.subTest(pid=pid), \
                 patch.object(devices, "IS_WINDOWS", True), \
                 patch.object(devices, "_run", return_value=json.dumps(rows)):
                info = devices.detect()
            self.assertTrue(info.present)
            self.assertEqual((info.vid, info.pid, info.interface_id,
                              info.service, info.status, info.driver_ok),
                             ("0x0BDA", f"0x{pid}", 0, "WinUSB", "ok", True))

    def test_legacy_config_pid_values_do_not_restrict_detection(self):
        rows = [
            {"Name": "RTL2832U",
             "PNPDeviceID": "USB\\VID_0BDA&PID_2832\\6&1&0",
             "Service": "RTL2832U", "Status": "OK"},
            {"Name": "Bulk-In, Interface 0",
             "PNPDeviceID": "USB\\VID_0BDA&PID_2832&MI_00\\7&2&0",
             "Service": "WinUSB", "Status": "OK"},
        ]
        expected = [("0x0BDA", "0x2838"), ("0x0BDA", "0x2832")]
        self.assertEqual(devices.resolve_driver_ids(), expected)
        for vid, pid in [(None, None), ("", ""), ("0x0bda", "0x2838"),
                         ("0x0bda", "0x2832")]:
            with self.subTest(vid=vid, pid=pid):
                self.assertEqual(devices.resolve_driver_ids(vid, pid), expected)
                with patch.object(devices, "IS_WINDOWS", True), \
                     patch.object(devices, "_run", return_value=json.dumps(rows)):
                    info = devices.detect(vid, pid)
                self.assertEqual((info.vid, info.pid, info.interface_id,
                                  info.status),
                                 ("0x0BDA", "0x2832", 0, "ok"))
        self.assertEqual(devices.resolve_driver_ids("0x1234", "0x5678"),
                         [("0x1234", "0x5678")])

    def test_saved_serial_and_configurable_gain_are_passed_to_decoder(self):
        cfg = Config(decoder_device_serial="YD0001", decoder_args="-g 12 -m")
        # Default gain is 20 dB; legacy -g tokens in decoder_args are ignored.
        self.assertEqual(cfg.decoder_gain, 20.0)
        args = cfg.effective_decoder_args()
        self.assertEqual(args[:4], ["-g", "20", "-d", "YD0001"])
        self.assertEqual(args.count("-g"), 1)
        self.assertNotIn("12", args)
        self.assertIn("-m", args)
        cfg.decoder_gain = 37.5
        self.assertEqual(cfg.effective_decoder_args()[:2], ["-g", "37.5"])
        # Fractional and boundary values are formatted compactly.
        for gain, token in ((0, "0"), (49, "49"), (49.0, "49"),
                            (12.25, "12.25"), (-5, "0"), (80, "49"),
                            (float("nan"), "20"), ("bad", "20"),
                            (None, "20"), (float("inf"), "20")):
            cfg.decoder_gain = gain
            self.assertEqual(cfg.effective_decoder_args()[:2],
                             ["-g", token], gain)
        cfg.decoder_gain = 20.0
        cfg.decoder_args = "-g 7 -m -g17 -g"
        args = cfg.effective_decoder_args()
        self.assertEqual(args.count("-g"), 1)
        self.assertEqual(args[:2], ["-g", "20"])
        self.assertNotIn("7", args)
        self.assertNotIn("17", args)
        self.assertIn("-m", args)
        cfg.zmq_endpoint = "tcp://127.0.0.1:5560"
        args = cfg.effective_decoder_args()
        self.assertIn("-p", args)
        self.assertEqual(args[args.index("-p") + 1], "5560")

    def test_legacy_serial_port_and_gain_migrate_together(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps({
                "decoder_args": "-g 30 -d YD0001 -p 5560 -b -m",
                "decoder_gain": 30,
                "decoder_devices": {"YD0001": {"enabled": True, "gain": 30}},
            }))
            with patch.object(Config, "path", return_value=path):
                cfg = Config.load()
            self.assertEqual(cfg.decoder_gain, 30.0)
            self.assertEqual(cfg.decoder_devices["YD0001"],
                             {"enabled": True, "gain": 30.0})
            self.assertEqual(cfg.decoder_device_serial, "YD0001")
            self.assertEqual(cfg.zmq_endpoint, "tcp://127.0.0.1:5560")
            self.assertTrue(cfg.decoder_bias_tee and cfg.decoder_monitor)
            self.assertEqual(cfg.decoder_args, "")
            self.assertEqual(cfg.effective_decoder_args()[:2], ["-g", "30"])
            stored = json.loads(path.read_text())
            self.assertEqual(stored["decoder_gain"], 30.0)
            self.assertEqual(stored["decoder_args"], "")
            self.assertEqual(stored["decoder_devices"],
                             {"YD0001": {"enabled": True, "gain": 30.0}})

            # Legacy -g inside decoder_args migrates when decoder_gain is
            # absent; per-device profiles gain the migrated value.
            path.write_text(json.dumps({
                "decoder_args": "-g 42 -d YD0002 -m",
                "decoder_devices": {"YD0002": {"enabled": True}},
            }))
            with patch.object(Config, "path", return_value=path):
                migrated = Config.load()
            self.assertEqual(migrated.decoder_gain, 42.0)
            self.assertEqual(migrated.decoder_args, "")
            self.assertEqual(migrated.decoder_devices["YD0002"],
                             {"enabled": True, "gain": 42.0})
            self.assertEqual(migrated.effective_decoder_args()[:2], ["-g", "42"])
            stored = json.loads(path.read_text())
            self.assertEqual(stored["decoder_gain"], 42.0)
            self.assertEqual(stored["decoder_devices"],
                             {"YD0002": {"enabled": True, "gain": 42.0}})

            # Out-of-range stored gains are clamped; invalid profiles dropped;
            # a missing decoder_gain defaults to 20 dB and is persisted.
            path.write_text(json.dumps({
                "decoder_args": "-m",
                "decoder_gain": 80,
                "decoder_devices": {
                    "YD0001": {"enabled": True, "gain": 99},
                    "YD0002": {"enabled": False, "gain": -3},
                    "YD0003": "junk",
                    "YD0004": {"enabled": True, "gain": "bad"},
                },
            }))
            with patch.object(Config, "path", return_value=path):
                clamped = Config.load()
            self.assertEqual(clamped.decoder_gain, 49.0)
            self.assertEqual(clamped.decoder_devices, {
                "YD0001": {"enabled": True, "gain": 49.0},
                "YD0002": {"enabled": False, "gain": 0.0},
                "YD0004": {"enabled": True, "gain": 49.0},
            })
            self.assertEqual(clamped.effective_decoder_args()[:2], ["-g", "49"])
            stored = json.loads(path.read_text())
            self.assertEqual(stored["decoder_gain"], 49.0)
            self.assertEqual(stored["decoder_devices"], {
                "YD0001": {"enabled": True, "gain": 49.0},
                "YD0002": {"enabled": False, "gain": 0.0},
                "YD0004": {"enabled": True, "gain": 49.0},
            })

            path.write_text(json.dumps({"decoder_args": "-m"}))
            with patch.object(Config, "path", return_value=path):
                defaulted = Config.load()
            self.assertEqual(defaulted.decoder_gain, 20.0)
            self.assertTrue(defaulted.decoder_monitor)
            self.assertEqual(defaulted.decoder_args, "")
            stored = json.loads(path.read_text())
            self.assertEqual(stored["decoder_gain"], 20.0)
            self.assertEqual(stored["decoder_args"], "")
            self.assertTrue(stored["decoder_monitor"])

    def test_start_process_uses_saved_gain_and_apply_gain_clamps_and_restarts(
            self):
        cfg = Config(decoder_args="-g 8", decoder_device_serial="YD0001",
                     decoder_gain=35.5)
        with tempfile.TemporaryDirectory() as folder, \
             patch("app.decoder_manager.default_data_dir",
                   return_value=Path(folder)), \
             patch.object(Config, "path",
                          return_value=Path(folder) / "config.json"):
            exe = Path(folder) / "YurLapsDecoder.exe"
            exe.write_bytes(b"MZ")
            manager = DecoderManager(cfg, DummyEngine())
            result = type("Result", (), {
                "returncode": 0, "stdout": b"YURLAPS_YLP1=1", "stderr": b""})()
            proc = type("Proc", (), {"pid": 4321, "poll": lambda self: None})()
            with patch("app.decoder_manager.subprocess.run", return_value=result), \
                 patch("app.decoder_manager.subprocess.Popen", return_value=proc) as launch, \
                 patch.object(manager, "_record_decoder_log", lambda *a: None), \
                 patch.object(manager, "_wait_radio_line", lambda *a: None):
                self.assertTrue(manager._start_process(exe))
            command = launch.call_args.args[0]
            self.assertEqual(command.count("-g"), 1)
            self.assertEqual(command[command.index("-g") + 1], "35.5")
            self.assertNotIn("8", command)
            self.assertEqual(manager.status.args[:2], ["-g", "35.5"])
            self.assertEqual(manager.status.gain, 35.5)
            self.assertEqual(manager.status.to_dict()["gain"], 35.5)

            restarts = []

            def restart_later(delay, reason=""):
                restarts.append((delay, reason))

            with patch.object(manager, "restart_later",
                              side_effect=restart_later):
                applied = manager.apply_gain(28, delay=0.5)
                self.assertEqual(applied, 28.0)
                self.assertEqual(manager.status.gain, 28.0)
                # status.args keeps the old command until the restart runs.
                self.assertEqual(manager.status.args[:2], ["-g", "35.5"])
                self.assertEqual(manager.status.to_dict()["gain"], 28.0)
                self.assertEqual(restarts, [(0.5, "gain 28 dB")])
                self.assertEqual(Config.load().decoder_gain, 28.0)

                # No restart when the decoder is unmanaged or not running.
                cfg.manage_decoder = False
                self.assertEqual(manager.apply_gain(31), 31.0)
                self.assertEqual(restarts, [(0.5, "gain 28 dB")])
                cfg.manage_decoder = True
                manager.status.running = False
                self.assertEqual(manager.apply_gain(32), 32.0)
                self.assertEqual(restarts, [(0.5, "gain 28 dB")])
                manager.status.running = True

                # Out-of-range values clamp to 0..49; non-finite values keep
                # the current gain.
                self.assertEqual(manager.apply_gain(99), 49.0)
                self.assertEqual(manager.status.gain, 49.0)
                self.assertEqual(restarts[-1], (1.2, "gain 49 dB"))
                self.assertEqual(manager.apply_gain(-5), 0.0)
                self.assertEqual(manager.status.gain, 0.0)
                self.assertEqual(restarts[-1], (1.2, "gain 0 dB"))
                self.assertEqual(manager.apply_gain(float("nan")), 0.0)
                self.assertEqual(manager.status.gain, 0.0)
                self.assertEqual(manager.status.to_dict()["gain"], 0.0)
                stored = Config.load()
                self.assertEqual(stored.decoder_gain, 0.0)

    def test_unselected_device_never_starts_process(self):
        cfg = Config(decoder_auto_download=False)
        with tempfile.TemporaryDirectory() as folder, \
             patch("app.decoder_manager.default_data_dir", return_value=Path(folder)):
            manager = DecoderManager(cfg, DummyEngine())
            manager.device_changed(True)
            manager.start()
            manager.join(timeout=0.1)
            self.assertEqual(manager.status.state, "waiting")
            self.assertIsNone(manager._proc)
            manager.stop()
            manager.join(timeout=1)

    def test_quiet_decoder_is_not_treated_as_missing_usb(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch("app.decoder_manager.default_data_dir", return_value=Path(folder)):
            manager = DecoderManager(Config(), DummyEngine())
            manager.status.started_at = 1
            manager._log_path.write_text("=== old start\nno supported devices\n=== current start\n")
            self.assertFalse(manager._waiting_for_dongle())
            manager._log_path.write_text("=== current start\nno supported devices\n")
            self.assertTrue(manager._waiting_for_dongle())

    def test_temporary_usb_scan_miss_keeps_running_decoder(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch("app.decoder_manager.default_data_dir", return_value=Path(folder)):
            manager = DecoderManager(Config(), DummyEngine())
            process = type("Process", (), {"poll": lambda self: None})()
            manager._proc = process
            manager.device_changed(True)
            with patch.object(manager, "_kill_process") as kill, \
                 patch.object(manager, "restart_now") as restart:
                manager.device_changed(False)
                manager.device_changed(True)
            kill.assert_not_called()
            restart.assert_not_called()
            self.assertIs(manager._proc, process)


if __name__ == "__main__":
    unittest.main()
