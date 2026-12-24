"""Tes status dan pemasangan driver WinUSB tanpa hardware/Windows.

Fokus:
  * pemetaan status perangkat -> exit code installer;
  * pemilihan interface MI_00 pada RTL2832U composite;
  * perintah wdi-simple (termasuk --iid) dan jalur elevasi UAC;
  * pembedaan exit code batal UAC/timeout vs gagal biasa;
  * pesan pengguna saat decoder belum terhubung atau pemasangan dibatalkan.
"""
from __future__ import annotations

import io
import json
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app import devices, main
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
        self.assertEqual(info.interface_id, 0)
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
    def _install(self, **overrides):
        values = {
            "IS_WINDOWS": True,
            "wdi_simple_path": Path("/v/wdi-simple.exe"),
            "zadig_path": None,
            "_is_admin": True,
            "_run_with_code": (0, "ok"),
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
        return stack.enter_context(patch.object(
            devices, "_run_with_code", return_value=values["_run_with_code"]))

    def test_builds_wdi_simple_command_with_interface(self):
        run = self._install()
        result = devices.install_driver("0bda", "2838", interface_id=0)
        self.assertTrue(result.ok)
        self.assertIn("berhasil", result.message)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "/v/wdi-simple.exe")
        self.assertEqual(cmd[cmd.index("--type") + 1], "0")
        self.assertEqual(cmd[cmd.index("--vid") + 1], "0x0BDA")
        self.assertEqual(cmd[cmd.index("--pid") + 1], "0x2838")
        self.assertEqual(cmd[cmd.index("--iid") + 1], "0")
        self.assertIn("--silent", cmd)

    def test_non_admin_uses_powershell_runas(self):
        run = self._install(_is_admin=False)
        result = devices.install_driver(interface_id=0)
        self.assertTrue(result.ok)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "powershell")
        script = cmd[-1]
        self.assertIn("Start-Process", script)
        self.assertIn("-Verb RunAs", script)
        self.assertIn("wdi-simple.exe", script)
        self.assertIn("--iid", script)
        self.assertIn("catch { exit 1223 }", script)

    def test_cancelled_uac_is_reported_as_admin_problem(self):
        self._install(_run_with_code=(1, "The operation was canceled by the user."))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_admin)
        self.assertIn("dibatalkan", result.message)
        self.assertIn("UAC", result.message)

    def test_error_cancelled_code_is_language_independent(self):
        self._install(_run_with_code=(1223, ""))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_admin)
        self.assertIn("dibatalkan", result.message)
        self.assertIn("UAC", result.message)

    def test_timeout_and_generic_failure_are_distinct(self):
        self._install(_run_with_code=(None, "__timeout__ 300s"))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_admin)
        self.assertIn("Waktu", result.message)

        self._install(_run_with_code=(1, "driver package rejected"))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertFalse(result.needs_admin)
        self.assertIn("gagal", result.message.lower())

    def test_zadig_is_manual_only_and_missing_tool_fails_cleanly(self):
        self._install(wdi_simple_path=None, zadig_path=Path("/v/zadig.exe"))
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertIn("wdi-simple", result.message)
        self.assertIn("Zadig", result.message)

        self._install(wdi_simple_path=None, zadig_path=None)
        result = devices.install_driver()
        self.assertFalse(result.ok)
        self.assertIn("belum tersedia", result.message)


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

    def test_install_command_passes_interface_and_returns_success(self):
        before = {"present": True, "interface_id": 0, "driver_ok": False}
        after = {"present": True, "interface_id": 0, "driver_ok": True}
        args = main.build_parser().parse_args(["--install-driver"])
        out = io.StringIO()
        result = InstallResult(True, "Driver WinUSB berhasil dipasang.")
        with patch.object(main, "_driver_config", return_value=Config()), \
             patch.object(devices, "device_payload", side_effect=[before, after]), \
             patch.object(devices, "install_driver", return_value=result) as install, \
             redirect_stdout(out):
            code = main.run_driver_install(args)
        self.assertEqual(code, 0)
        install.assert_called_once_with("0x0bda", "0x2838", interface_id=0)
        data = json.loads(out.getvalue())
        self.assertTrue(data["ok"])
        self.assertEqual(data["device"], after)

    def _install_exit_code(self, result):
        before = {"present": True, "interface_id": 0, "driver_ok": False}
        after = {"present": True, "interface_id": 0, "driver_ok": False}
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


if __name__ == "__main__":
    unittest.main()
