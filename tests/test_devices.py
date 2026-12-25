"""Tes status dan pemasangan driver WinUSB tanpa hardware/Windows.

Fokus:
  * pemetaan status perangkat -> exit code installer;
  * pemilihan interface MI_00 pada RTL2832U composite;
  * deteksi otomatis kedua ID didukung (0BDA:2838 dan 0BDA:2832);
  * perintah wdi-simple (VID/PID/interface nyata, --dest absolut unik, --log 0,
    tanpa --silent) dan elevasi seluruh proses lewat helper PowerShell;
  * penangkapan stdout/stderr dan log persisten;
  * pemetaan kode keluar libwdi, termasuk -19 katalog hilang/tidak valid vs
    katalog valid ditolak;
  * pemetaan exit code batal UAC/timeout vs gagal biasa;
  * pesan pengguna saat decoder belum terhubung atau pemasangan dibatalkan.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from contextlib import ExitStack, redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import devices, main
from app.club import ClubStore
from app.config import Config
from app.devices import (
    DRIVER_INSTALL_CANCELLED,
    DRIVER_INSTALL_FAILED,
    DRIVER_STATUS_NEEDS_INSTALL,
    DRIVER_STATUS_NOT_CONNECTED,
    DRIVER_STATUS_OK,
    DRIVER_STATUS_UNKNOWN,
    DeviceInfo,
    InstallResult,
)
from app.engine import Engine
from app.webapp import AppContext, EventBus, make_handler

REAL_MKDTEMP = tempfile.mkdtemp


def elevated_workspace(harness: SimpleNamespace) -> Path:
    workspaces = list(harness.temp.glob("yurlaps-wdi-*"))
    if len(workspaces) != 1:
        raise AssertionError(f"workspace tidak tunggal: {workspaces}")
    return workspaces[0]


def helper_command(helper: Path) -> tuple[str, str, Path, Path]:
    text = helper.read_text(encoding="utf-8-sig")
    args = re.search(r"-ArgumentList '([^']*)'", text)
    out = re.search(r"-RedirectStandardOutput '([^']*)'", text)
    err = re.search(r"-RedirectStandardError '([^']*)'", text)
    if not (args and out and err):
        raise AssertionError(f"helper tidak lengkap: {text}")
    return text, args.group(1), Path(out.group(1)), Path(err.group(1))


def dest_from_windows_args(arguments: str) -> Path:
    match = re.search(r'--dest (?:"([^"]+)"|(\S+))', arguments)
    if not match:
        raise AssertionError(f"--dest tidak ada: {arguments}")
    return Path(match.group(1) or match.group(2))


class DriverToolTest(unittest.TestCase):
    def test_automatic_install_requires_wdi_simple(self):
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "wdi_simple_path", return_value=Path("/v/wdi-simple.exe")), \
             patch.object(devices, "zadig_path", return_value=None):
            self.assertEqual(devices.can_install_driver(), (True, "siap"))

        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "wdi_simple_path", return_value=None), \
             patch.object(devices, "zadig_path", return_value=Path("/v/zadig.exe")):
            ok, why = devices.can_install_driver()
            self.assertFalse(ok)
            self.assertIn("Zadig", why)
            self.assertIn("manual", why)

        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "wdi_simple_path", return_value=None), \
             patch.object(devices, "zadig_path", return_value=None):
            ok, why = devices.can_install_driver()
            self.assertFalse(ok)
            self.assertIn("belum tersedia", why)

    def test_posix_has_no_automatic_driver_install(self):
        with patch.object(devices, "IS_WINDOWS", False):
            ok, why = devices.can_install_driver()
        self.assertFalse(ok)
        self.assertIn("Windows", why)

    def test_config_defaults_and_supported_ids(self):
        cfg = Config()
        self.assertEqual((cfg.driver_vid, cfg.driver_pid), ("", ""))
        expected = [("0x0BDA", "0x2838"), ("0x0BDA", "0x2832")]
        self.assertEqual(devices.resolve_driver_ids(cfg.driver_vid, cfg.driver_pid),
                         expected)
        self.assertEqual(devices.resolve_driver_ids(), expected)
        for vid, pid in (("0x0bda", "0x2838"), ("0x0bda", "0x2832")):
            self.assertEqual(devices.resolve_driver_ids(vid, pid), expected)


class DetectTest(unittest.TestCase):
    def test_composite_device_prefers_interface_with_winusb(self):
        parent = {
            "Name": "RTL2832U",
            "PNPDeviceID": r"USB\VID_0BDA&PID_2838\6&1&0",
            "Service": "RTL2832U",
            "Status": "OK",
        }
        interface = {
            "Name": "Bulk-In, Interface 0",
            "PNPDeviceID": r"USB\VID_0BDA&PID_2838&MI_00\7&2&0",
            "Service": "WinUSB",
            "Status": "OK",
        }
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "_run", return_value=json.dumps([parent, interface])):
            info = devices.detect("0x0bda", "0x2838")
        self.assertTrue(info.present)
        self.assertEqual((info.vid, info.pid, info.interface_id),
                         ("0x0BDA", "0x2838", 0))
        self.assertEqual(info.service, "WinUSB")
        self.assertTrue(info.driver_ok)
        self.assertEqual(info.status, "ok")

    def test_missing_device_explains_how_to_connect(self):
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "_run", return_value="[]"):
            info = devices.detect("0x0bda", "0x2838")
        self.assertFalse(info.present)
        self.assertEqual(info.status, "not_plugged")
        self.assertIn("Hubungkan", info.message)
        self.assertNotIn("colok", info.message.lower())


class DevicePayloadTest(unittest.TestCase):
    def test_payload_reports_installer_and_interface(self):
        info = DeviceInfo(present=True, status="no_driver", driver_ok=False,
                          interface_id=0, service="RTL2832U")
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "detect", return_value=info), \
             patch.object(devices, "wdi_simple_path", return_value=Path("/v/wdi-simple.exe")), \
             patch.object(devices, "zadig_path", return_value=None):
            payload = devices.device_payload("0x0bda", "0x2838")
        self.assertTrue(payload["present"])
        self.assertEqual(payload["interface_id"], 0)
        self.assertTrue(payload["can_install"])
        self.assertEqual(payload["installer"], "wdi-simple")
        self.assertEqual(payload["platform"], "windows")
        self.assertEqual(payload["status"], "no_driver")

    def test_payload_with_only_zadig_is_not_one_click(self):
        info = DeviceInfo(present=True, status="no_driver", driver_ok=False)
        with patch.object(devices, "IS_WINDOWS", True), \
             patch.object(devices, "detect", return_value=info), \
             patch.object(devices, "wdi_simple_path", return_value=None), \
             patch.object(devices, "zadig_path", return_value=Path("/v/zadig.exe")):
            payload = devices.device_payload()
        self.assertFalse(payload["can_install"])
        self.assertEqual(payload["installer"], "zadig")
        self.assertIn("Zadig", payload["install_reason"])


class InstallDriverTest(unittest.TestCase):
    def _install(self, **overrides) -> SimpleNamespace:
        work = Path(REAL_MKDTEMP(prefix="yurlaps-devices-test-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        # Spasi disengaja: path pengguna Windows juga sering mengandung spasi.
        temp_root = work / "temp files"
        temp_root.mkdir()
        data_dir = work / "data"
        data_dir.mkdir()
        values = {
            "IS_WINDOWS": True,
            "wdi_simple_path": Path("/v/wdi-simple.exe"),
            "zadig_path": None,
            "_is_admin": True,
            "run": (0, "ok"),
        }
        values.update(overrides)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(devices, "IS_WINDOWS", values["IS_WINDOWS"]))
        stack.enter_context(patch.object(devices, "wdi_simple_path",
                                         return_value=values["wdi_simple_path"]))
        stack.enter_context(patch.object(devices, "zadig_path",
                                         return_value=values["zadig_path"]))
        stack.enter_context(patch.object(devices, "_is_admin",
                                         return_value=values["_is_admin"]))
        stack.enter_context(patch.object(devices, "default_data_dir",
                                         return_value=data_dir))
        stack.enter_context(patch.object(devices.tempfile, "gettempdir",
                                         return_value=str(temp_root)))

        def fake_mkdtemp(suffix=None, prefix=None, dir=None):
            return REAL_MKDTEMP(suffix=suffix, prefix=prefix or "yurlaps-wdi-",
                                dir=dir or str(temp_root))

        stack.enter_context(patch.object(devices.tempfile, "mkdtemp",
                                         side_effect=fake_mkdtemp))
        run_value = values["run"]

        def fake_run(cmd, timeout=25):
            if callable(run_value):
                return run_value(cmd, timeout)
            return run_value

        run_mock = stack.enter_context(patch.object(
            devices, "_run_with_code", side_effect=fake_run))
        return SimpleNamespace(run=run_mock, work=work, temp=temp_root,
                               data=data_dir,
                               log_path=data_dir / "driver-install.log")

    def test_builds_wdi_simple_command_with_detected_ids_and_interface(self):
        observed = {}

        def fake_run(cmd, timeout=25):
            observed["cmd"] = list(cmd)
            observed["timeout"] = timeout
            dest = Path(cmd[cmd.index("--dest") + 1])
            observed["dest"] = dest
            observed["dest_existed_before"] = dest.exists()
            return 0, "Extracting driver files...\nSuccess"

        h = self._install(run=fake_run)
        result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
        self.assertTrue(result.ok)
        self.assertIn("berhasil", result.message)
        self.assertEqual(observed["timeout"], 300)
        cmd = observed["cmd"]
        self.assertEqual(cmd[0], "/v/wdi-simple.exe")
        self.assertEqual(cmd[cmd.index("--type") + 1], "0")
        self.assertEqual(cmd[cmd.index("--name") + 1], "YurLapsDecoder")
        self.assertEqual(cmd[cmd.index("--manufacturer") + 1], "Realtek")
        self.assertEqual(cmd[cmd.index("--vid") + 1], "0x0BDA")
        self.assertEqual(cmd[cmd.index("--pid") + 1], "0x2832")
        self.assertEqual(cmd[cmd.index("--iid") + 1], "0")
        self.assertEqual(cmd[cmd.index("--log") + 1], "0")
        self.assertNotIn("--silent", cmd)
        dest = observed["dest"]
        self.assertTrue(dest.is_absolute())
        self.assertEqual(dest.parent, h.temp)
        self.assertRegex(dest.name, r"^YurLapsDriver-\d{8}-\d{6}-\d+-[0-9a-f]{8}$")
        self.assertFalse(observed["dest_existed_before"])
        self.assertFalse(dest.exists())
        self.assertIn("Mode: langsung (sudah administrator)", result.log)
        self.assertIn("Exit code: 0", result.log)
        self.assertIn("Katalog: ", result.log)
        self.assertIn("Extracting driver files...", result.log)
        self.assertEqual(h.log_path.read_text(encoding="utf-8"), result.log)

    def test_non_composite_installation_omits_iid_and_uses_unique_dest(self):
        runs = []

        def fake_run(cmd, timeout=25):
            runs.append(list(cmd))
            dest = Path(cmd[cmd.index("--dest") + 1])
            if not dest.exists():
                dest.mkdir(parents=True)
            return 0, "ok"

        h = self._install(run=fake_run)
        first = devices.install_driver("0x0BDA", "0x2832")
        second = devices.install_driver("0x0BDA", "0x2832")
        self.assertTrue(first.ok)
        self.assertTrue(second.ok)
        self.assertEqual(len(runs), 2)
        for cmd in runs:
            self.assertNotIn("--iid", cmd)
            self.assertEqual(cmd[cmd.index("--vid") + 1], "0x0BDA")
            self.assertEqual(cmd[cmd.index("--pid") + 1], "0x2832")
        dests = [cmd[cmd.index("--dest") + 1] for cmd in runs]
        self.assertEqual(len(set(dests)), 2)
        self.assertFalse(any(Path(dest).exists() for dest in dests))

    def test_non_admin_elevates_whole_wdi_simple_and_captures_streams(self):
        captured = {}

        def fake_run(cmd, timeout=25):
            captured["launcher"] = list(cmd)
            captured["timeout"] = timeout
            workspace = elevated_workspace(h)
            captured["workspace"] = workspace
            helper = workspace / "run-wdi.ps1"
            captured["helper"] = helper
            captured["helper_existed"] = helper.is_file()
            captured["helper_bytes"] = helper.read_bytes()
            text, args, out_path, err_path = helper_command(helper)
            captured.update(helper_text=text, helper_args=args,
                            out_path=out_path, err_path=err_path)
            dest = dest_from_windows_args(args)
            captured["dest"] = dest
            captured["dest_existed_before"] = dest.exists()
            dest.mkdir(parents=True)
            (dest / "usb_device.cat").write_bytes(b"\x30\x82\x01\x00\x00")
            out_path.write_text("wdi stdout line\n", encoding="utf-8")
            err_path.write_text("wdi stderr line\n", encoding="utf-8")
            return 0, ""

        h = None
        h = self._install(_is_admin=False, run=fake_run)
        result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
        self.assertTrue(result.ok)
        self.assertEqual(captured["timeout"], 300)
        launcher = captured["launcher"]
        self.assertEqual(launcher[0], "powershell")
        self.assertIn("-NoProfile", launcher)
        outer = launcher[-1]
        self.assertIn("Start-Process", outer)
        self.assertIn("-Verb RunAs", outer)
        self.assertIn("-Wait", outer)
        self.assertIn("-PassThru", outer)
        self.assertIn("-WindowStyle Hidden", outer)
        self.assertIn("exit $p.ExitCode", outer)
        self.assertIn("catch { exit 1223 }", outer)
        self.assertIn("run-wdi.ps1", outer)
        # Elevasi hanya membungkus helper; wdi-simple dijalankan di dalam helper.
        self.assertNotIn("wdi-simple.exe", outer)
        self.assertTrue(captured["helper_existed"])
        self.assertTrue(captured["helper_bytes"].startswith(b"\xef\xbb\xbf"))
        helper_text = captured["helper_text"]
        self.assertIn("Start-Process -FilePath '/v/wdi-simple.exe'", helper_text)
        self.assertIn("-RedirectStandardOutput", helper_text)
        self.assertIn("-RedirectStandardError", helper_text)
        self.assertIn("-WindowStyle Hidden -PassThru -Wait", helper_text)
        self.assertNotIn("-Verb", helper_text)
        self.assertNotIn("RunAs", helper_text)
        args = captured["helper_args"]
        self.assertIn("--vid 0x0BDA", args)
        self.assertIn("--pid 0x2832", args)
        self.assertIn("--iid 0", args)
        self.assertIn("--log 0", args)
        self.assertNotIn("--silent", args)
        dest = captured["dest"]
        self.assertTrue(dest.is_absolute())
        self.assertEqual(dest.parent, h.temp)
        # Path bersaksi spasi harus dikutip satu argumen saat lewat Start-Process.
        self.assertIn(f'--dest "{dest}"', args)
        self.assertFalse(captured["dest_existed_before"])
        self.assertIn("Mode: PowerShell RunAs (elevated)", result.log)
        self.assertIn("Exit code: 0", result.log)
        self.assertIn("wdi stdout line", result.log)
        self.assertIn("wdi stderr line", result.log)
        self.assertIn("ada=True", result.log)
        self.assertIn("valid=True", result.log)
        self.assertFalse(captured["workspace"].exists())
        self.assertFalse(dest.exists())
        self.assertEqual(h.log_path.read_text(encoding="utf-8"), result.log)

    def test_known_exit_codes_are_classified_accurately(self):
        missing = {"exists": False, "size": 0, "valid": False}
        cases = [
            (1223, True, ("dibatalkan", "UAC")),
            (-14, True, ("dibatalkan sebelum selesai", "UAC")),
            (-15, True, ("memerlukan izin administrator", "belum menjalankannya")),
            (-3, False, ("akses ke folder", "sementara")),
            (-18, False, ("usb_device.cat", "tidak ditemukan")),
            (-17, False, ("INF", "tidak valid")),
            (-6, False, ("proses lain", "Tutup aplikasi SDR lain")),
            (-4, False, ("tidak ditemukan saat pemasangan", "terhubung")),
            (-7, True, ("Waktu pemasangan driver habis",)),
            (-9, False, ("belum selesai",)),
            (-13, False, ("sudah ada di Windows", "Periksa ulang")),
            (-16, False, ("32-bit", "64-bit")),
            (-1, False, ("baca/tulis", "ruang disk")),
            (-2, False, ("Argumen", "tidak valid")),
            (-5, False, ("File pendukung", "tidak ditemukan")),
            (-99, False, ("kode -99", "terhubung")),
        ]
        for code, needs_admin, needles in cases:
            with self.subTest(code=code):
                result = devices._install_result_for_code(code, missing)
                self.assertFalse(result.ok)
                self.assertEqual(result.needs_admin, needs_admin)
                for needle in needles:
                    self.assertIn(needle, result.message)
        success = devices._install_result_for_code(0, missing)
        self.assertTrue(success.ok)
        self.assertFalse(success.needs_admin)
        self.assertIn("Hubungkan kembali YurLaps Decoder", success.message)

    def test_minus_19_splits_missing_or_invalid_catalog_from_rejected_catalog(self):
        outcomes = {
            "missing": (None, "tidak ditemukan atau tidak valid"),
            "invalid": (b"not a catalog", "tidak ditemukan atau tidak valid"),
            "valid": (b"\x30\x82\x01\x00\x00", "Windows menolak katalog driver"),
        }
        for kind, (payload, expected) in outcomes.items():
            with self.subTest(kind=kind):
                seen = {}

                def fake_run(cmd, timeout=25):
                    workspace = elevated_workspace(h)
                    helper = workspace / "run-wdi.ps1"
                    _, args, out_path, err_path = helper_command(helper)
                    dest = dest_from_windows_args(args)
                    seen["dest"] = dest
                    dest.mkdir(parents=True)
                    if payload is not None:
                        (dest / "usb_device.cat").write_bytes(payload)
                    out_path.write_text("wdi failure detail\n", encoding="utf-8")
                    err_path.write_text("", encoding="utf-8")
                    # DWORD untuk -19 pada proses Windows.
                    return 4294967277, ""

                h = None
                h = self._install(_is_admin=False, run=fake_run)
                result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
                self.assertFalse(result.ok)
                self.assertFalse(result.needs_admin)
                self.assertIn(expected, result.message)
                self.assertIn("Exit code: -19", result.log)
                self.assertIn("wdi failure detail", result.log)
                if kind == "valid":
                    self.assertNotIn("tidak ditemukan atau tidak valid", result.message)
                    self.assertIn("kebijakan driver sistem", result.message)
                    self.assertIn("valid=True", result.log)
                else:
                    self.assertNotIn("kebijakan driver sistem", result.message)
                    self.assertIn("valid=False", result.log)
                self.assertEqual(h.log_path.read_text(encoding="utf-8"), result.log)
                self.assertFalse(seen["dest"].exists())

    def test_signed_exit_code_normalizes_windows_dword(self):
        self.assertEqual(devices._signed_exit_code(4294967277), -19)
        self.assertEqual(devices._signed_exit_code(4294967295), -1)
        self.assertEqual(devices._signed_exit_code(1223), 1223)
        self.assertIsNone(devices._signed_exit_code(None))

    def test_cancelled_uac_timeout_and_launch_failure(self):
        def fake_cancel(cmd, timeout=25):
            return 1223, ""

        cancel = self._install(_is_admin=False, run=fake_cancel)
        result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_admin)
        self.assertIn("dibatalkan", result.message)
        self.assertIn("UAC", result.message)
        self.assertIn("Exit code: 1223", result.log)
        self.assertTrue(cancel.log_path.is_file())

        def fake_timeout(cmd, timeout=25):
            return None, "__timeout__ 300s"

        timed = self._install(_is_admin=False, run=fake_timeout)
        result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_admin)
        self.assertIn("Waktu pemasangan driver habis", result.message)
        self.assertIn("Exit code: tidak ada", result.log)
        self.assertTrue(timed.log_path.is_file())

        def raise_launch(cmd, timeout=25):
            raise OSError("tidak bisa dijalankan")

        launched = self._install(run=raise_launch)
        result = devices.install_driver("0x0BDA", "0x2832", interface_id=0)
        self.assertFalse(result.ok)
        self.assertFalse(result.needs_admin)
        self.assertIn("Gagal menjalankan pemasang driver", result.message)
        self.assertIn("Pastikan folder aplikasi lengkap", result.message)
        self.assertIn("tidak bisa dijalankan", result.log)
        self.assertTrue(launched.log_path.is_file())

    def test_zadig_is_manual_only_and_missing_tool_fails_cleanly(self):
        h = self._install(wdi_simple_path=None, zadig_path=Path("/v/zadig.exe"))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertIn("wdi-simple", result.message)
        self.assertIn("Zadig", result.message)
        h.run.assert_not_called()

        h = self._install(wdi_simple_path=None, zadig_path=None)
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertIn("belum tersedia", result.message)
        h.run.assert_not_called()


class DriverExitCodeTest(unittest.TestCase):
    def test_exit_codes_match_installer_contract(self):
        self.assertEqual(main._driver_exit_code({"present": False}), DRIVER_STATUS_NOT_CONNECTED)
        self.assertEqual(main._driver_exit_code(
            {"present": True, "driver_ok": True}), DRIVER_STATUS_OK)
        self.assertEqual(main._driver_exit_code(
            {"present": True, "driver_ok": False, "can_install": True}),
            DRIVER_STATUS_NEEDS_INSTALL)
        self.assertEqual(main._driver_exit_code(
            {"present": True, "driver_ok": False, "can_install": False}),
            DRIVER_STATUS_UNKNOWN)
        self.assertEqual(main._driver_exit_code(
            {"present": True, "driver_ok": None, "can_install": True}),
            DRIVER_STATUS_UNKNOWN)

    def test_status_command_prints_json_and_returns_contract_code(self):
        payload = {"present": True, "driver_ok": False, "can_install": True,
                   "status": "no_driver", "message": "Perlu driver."}
        args = main.build_parser().parse_args(["--driver-status"])
        out = io.StringIO()
        with patch.object(main, "_driver_config", return_value=Config()), \
             patch.object(devices, "device_payload", return_value=payload), \
             redirect_stdout(out):
            code = main.run_driver_status(args)
        self.assertEqual(code, DRIVER_STATUS_NEEDS_INSTALL)
        self.assertEqual(json.loads(out.getvalue()), payload)

    def test_install_command_refuses_when_decoder_is_disconnected(self):
        before = {"present": False, "status": "not_plugged"}
        args = main.build_parser().parse_args(["--install-driver"])
        out = io.StringIO()
        with patch.object(main, "_driver_config", return_value=Config()), \
             patch.object(devices, "device_payload", return_value=before), \
             redirect_stdout(out):
            code = main.run_driver_install(args)
        self.assertEqual(code, DRIVER_STATUS_NOT_CONNECTED)
        data = json.loads(out.getvalue())
        self.assertFalse(data["ok"])
        self.assertIn("belum terhubung", data["error"])
        self.assertIn("Hubungkan", data["error"])

    def test_install_command_passes_detected_ids_and_interface(self):
        before = {"present": True, "vid": "0x0BDA", "pid": "0x2832",
                  "interface_id": 0, "driver_ok": False}
        after = {"present": True, "vid": "0x0BDA", "pid": "0x2832",
                 "interface_id": 0, "driver_ok": True}
        args = main.build_parser().parse_args(["--install-driver"])
        out = io.StringIO()
        result = InstallResult(True, "Driver WinUSB berhasil dipasang.")
        with patch.object(main, "_driver_config", return_value=Config()), \
             patch.object(devices, "device_payload", side_effect=[before, after]), \
             patch.object(devices, "install_driver", return_value=result) as install, \
             redirect_stdout(out):
            code = main.run_driver_install(args)
        self.assertEqual(code, 0)
        install.assert_called_once_with("0x0BDA", "0x2832", interface_id=0)
        data = json.loads(out.getvalue())
        self.assertTrue(data["ok"])
        self.assertEqual(data["device"], after)

    def _install_exit_code(self, result):
        before = {"present": True, "vid": "0x0BDA", "pid": "0x2838",
                  "interface_id": 0, "driver_ok": False}
        after = dict(before)
        args = main.build_parser().parse_args(["--install-driver"])
        with patch.object(main, "_driver_config", return_value=Config()), \
             patch.object(devices, "device_payload", side_effect=[before, after]), \
             patch.object(devices, "install_driver", return_value=result), \
             redirect_stdout(io.StringIO()):
            return main.run_driver_install(args)

    def test_install_command_distinguishes_cancelled_uac_from_failure(self):
        cancelled = InstallResult(False, "Pemasangan driver dibatalkan.",
                                  needs_admin=True)
        failed = InstallResult(False, "Pemasangan driver gagal.")
        self.assertEqual(self._install_exit_code(cancelled),
                         DRIVER_INSTALL_CANCELLED)
        self.assertEqual(self._install_exit_code(failed),
                         DRIVER_INSTALL_FAILED)


class DriverApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.engine = Engine(Config())
        self.ctx = AppContext(self.engine.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _post(self, path, body=None):
        data = json.dumps(body or {}).encode()
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=data, method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    def test_install_endpoint_uses_detected_ids_and_returns_failure_fields(self):
        before = {"present": True, "vid": "0x0BDA", "pid": "0x2832",
                  "interface_id": 0, "driver_ok": False,
                  "can_install": True, "status": "no_driver"}
        after = dict(before)
        failure = InstallResult(
            False,
            "Katalog driver (usb_device.cat) tidak ditemukan atau tidak valid, "
            "sehingga Windows tidak dapat memverifikasi driver. Setujui dialog "
            "izin administrator (UAC) saat pemasangan, lalu coba lagi.",
            log="Exit code: -19", needs_admin=False)
        with patch.object(devices, "device_payload",
                          side_effect=[before, after]) as payload, \
             patch.object(devices, "install_driver",
                          return_value=failure) as install:
            status, body = self._post("/api/device/install-driver", {})
        self.assertEqual(status, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"], failure.message)
        self.assertEqual(body["message"], failure.message)
        self.assertEqual(body["device"], after)
        self.assertFalse(body["needs_admin"])
        self.assertIn("usb_device.cat", body["error"])
        install.assert_called_once_with("0x0BDA", "0x2832", interface_id=0)
        self.assertEqual(payload.call_args_list[0].args, ("", ""))

    def test_install_endpoint_success_omits_error(self):
        before = {"present": True, "vid": "0x0BDA", "pid": "0x2838",
                  "interface_id": 0, "driver_ok": False,
                  "can_install": True, "status": "no_driver"}
        after = dict(before, driver_ok=True, status="ok")
        success = InstallResult(
            True,
            "Driver WinUSB berhasil dipasang. Hubungkan kembali YurLaps "
            "Decoder, lalu tekan Periksa ulang.",
            log="Exit code: 0", needs_admin=False)
        with patch.object(devices, "device_payload",
                          side_effect=[before, after]), \
             patch.object(devices, "install_driver",
                          return_value=success) as install:
            status, body = self._post("/api/device/install-driver", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["message"], success.message)
        self.assertNotIn("error", body)
        install.assert_called_once_with("0x0BDA", "0x2838", interface_id=0)


if __name__ == "__main__":
    unittest.main()
