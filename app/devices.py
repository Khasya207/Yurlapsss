"""Manajemen perangkat: deteksi YurLaps Decoder & pemasangan driver WinUSB.

Kenapa perlu?
  YurLaps Decoder di Windows membutuhkan driver WinUSB. Tanpa driver itu,
  decoder tidak bisa membuka perangkatnya. YurLaps dapat memeriksa dan
  memasangnya sendiri lewat ``wdi-simple.exe`` (contoh CLI resmi dari libwdi;
  lisensi LGPL-3.0) yang ikut dibundel di folder ``vendor/win/``.

Catatan penting:
  * Pemasangan driver membutuhkan **hak administrator** (UAC). Di UI, tombol
    "Pasang driver" akan memunculkan dialog UAC — itu normal.
  * Tanpa wdi-simple.exe, YurLaps tetap berjalan dan tetap dapat memakai
    perangkat yang drivernya sudah siap. Zadig hanya menjadi fallback manual.
"""

from __future__ import annotations

import os
import ctypes
import ctypes.util
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import app_root

IS_WINDOWS = os.name == "nt"

# Nilai keluar untuk CLI installer (lihat app/main.py --driver-status):
#     0 = driver siap, 2 = perlu dipasang, 3 = decoder belum terhubung,
#     4 = tidak dapat dipastikan.
DRIVER_STATUS_OK = 0
DRIVER_STATUS_NEEDS_INSTALL = 2
DRIVER_STATUS_NOT_CONNECTED = 3
DRIVER_STATUS_UNKNOWN = 4

# Nilai keluar untuk --install-driver.  Installer memakai kode ini untuk
# membedakan UAC yang dibatalkan/timeout dari kegagalan driver biasa.
DRIVER_INSTALL_FAILED = 1
DRIVER_INSTALL_CANCELLED = 5


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------
@dataclass
class DeviceInfo:
    present: bool = False
    name: str = ""
    vid: Optional[str] = None
    pid: Optional[str] = None
    interface_id: Optional[int] = None   # MI_00 -> 0, untuk perangkat composite
    driver_ok: Optional[bool] = None      # None = tidak bisa dipastikan
    service: str = ""                    # "WinUSB", "RTL2832U_IR", "bulk", ...
    status: str = "unknown"              # ok | no_driver | not_plugged | unknown
    message: str = ""
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "present": self.present, "name": self.name, "vid": self.vid,
            "pid": self.pid, "interface_id": self.interface_id,
            "driver_ok": self.driver_ok, "service": self.service,
            "status": self.status, "message": self.message, "details": self.details,
        }


@dataclass
class InstallResult:
    ok: bool
    message: str
    log: str = ""
    needs_admin: bool = False


# ---------------------------------------------------------------------------
# lokasi tool
# ---------------------------------------------------------------------------
def wdi_simple_path() -> Optional[Path]:
    """Cari wdi-simple.exe (bundled atau di PATH)."""
    candidates = [
        app_root() / "vendor" / "win" / "wdi-simple.exe",
        app_root() / "vendor" / "wdi-simple.exe",
        app_root() / "_internal" / "vendor" / "win" / "wdi-simple.exe",
    ]
    # saat dibundel PyInstaller, file data ada di sys._MEIPASS
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.insert(0, Path(base) / "vendor" / "win" / "wdi-simple.exe")
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which("wdi-simple") or shutil.which("wdi-simple.exe")
    return Path(found) if found else None


# ---------------------------------------------------------------------------
# deteksi perangkat
# ---------------------------------------------------------------------------
def _run(cmd: list[str], timeout: int = 25) -> str:
    try:
        flags = 0x08000000 if IS_WINDOWS else 0     # CREATE_NO_WINDOW
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=flags)
        return (out.stdout or "") + (out.stderr or "")
    except Exception as exc:
        return f"__error__ {exc}"


def _run_with_code(cmd: list[str], timeout: int = 25) -> tuple[Optional[int], str]:
    """Jalankan perintah dan kembalikan (exit code, gabungan stdout/stderr).

    Exit code None berarti proses tidak sempat berjalan atau melewati batas
    waktu; pemanggil dapat membedakannya dari exit code 0.
    """
    try:
        flags = 0x08000000 if IS_WINDOWS else 0     # CREATE_NO_WINDOW
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=flags)
        return out.returncode, (out.stdout or "") + (out.stderr or "")
    except subprocess.TimeoutExpired as exc:
        output = ""
        if exc.stdout:
            output += exc.stdout if isinstance(exc.stdout, str) else exc.stdout.decode("utf-8", "replace")
        if exc.stderr:
            output += exc.stderr if isinstance(exc.stderr, str) else exc.stderr.decode("utf-8", "replace")
        return None, f"__timeout__ {exc}\n{output}"
    except Exception as exc:
        return None, f"__error__ {exc}"


def list_sdr_devices(vid: str = "0x0bda", pid: str = "0x2838") -> list[dict]:
    """List attached RTL-SDRs with their EEPROM USB serial when available.

    librtlsdr reads the actual USB string descriptor. Windows PnP is only a
    fallback; a location-generated instance ID is never treated as a serial.
    """
    # The packaged decoder uses its own statically linked librtlsdr. Ask that
    # same library for EEPROM serials before relying on Windows PnP IDs, which
    # may change when the dongle's product descriptors are customized.
    if IS_WINDOWS:
        roots = [app_root() / "vendor" / "decoder",
                 app_root() / "_internal" / "vendor" / "decoder"]
        base = getattr(sys, "_MEIPASS", None)
        if base:
            roots.insert(0, Path(base) / "vendor" / "decoder")
        for root in roots:
            exe = root / "YurLapsDecoder.exe"
            if not exe.is_file():
                continue
            raw = _run([str(exe), "--list-devices"], timeout=5)
            devices = []
            for line in raw.splitlines():
                fields = line.split("\t", 2)
                if len(fields) != 3 or fields[0] != "YURLAPS_DEVICE":
                    continue
                try:
                    index = int(fields[1])
                except ValueError:
                    continue
                serial = fields[2].strip()
                if serial:
                    devices.append({"serial": serial, "name": "YurLaps Decoder",
                                    "index": index, "source": "decoder",
                                    "selectable": True})
            if devices:
                return _mark_unique(devices)
    candidates = []
    base = getattr(sys, "_MEIPASS", None)
    for root in filter(None, [Path(base) if base else None,
                              app_root(), app_root() / "vendor" / "decoder",
                              app_root() / "_internal" / "vendor" / "decoder"]):
        for name in ("librtlsdr.dll", "rtlsdr.dll", "librtlsdr.so", "librtlsdr.dylib"):
            candidates.append(str(root / name))
    lib_name = ctypes.util.find_library("rtlsdr")
    if lib_name:
        candidates.append(lib_name)
    for candidate in candidates:
        try:
            lib = ctypes.CDLL(candidate)
            lib.rtlsdr_get_device_count.restype = ctypes.c_uint32
            lib.rtlsdr_get_device_usb_strings.argtypes = [
                ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
            lib.rtlsdr_get_device_usb_strings.restype = ctypes.c_int
            lib.rtlsdr_get_device_name.argtypes = [ctypes.c_uint32]
            lib.rtlsdr_get_device_name.restype = ctypes.c_char_p
            devices = []
            for index in range(min(lib.rtlsdr_get_device_count(), 32)):
                maker, product, serial = (ctypes.create_string_buffer(256) for _ in range(3))
                if lib.rtlsdr_get_device_usb_strings(index, maker, product, serial) != 0:
                    continue
                value = serial.value.decode("utf-8", "replace").strip()
                name = (lib.rtlsdr_get_device_name(index) or b"RTL-SDR").decode("utf-8", "replace")
                devices.append({"serial": value, "name": name, "index": index,
                                "source": "eeprom", "selectable": bool(value)})
            if devices:
                return _mark_unique(devices)
        except (OSError, AttributeError, ValueError):
            continue
    if not IS_WINDOWS:
        return []
    ps = ("Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPDeviceID -like 'USB*' } | "
          "Select-Object Name,PNPDeviceID,Service | ConvertTo-Json -Compress")
    raw = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
    try:
        records = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if isinstance(records, dict):
        records = [records]
    tag = f"VID_{_norm_hex(vid)[2:]}&PID_{_norm_hex(pid)[2:]}"
    devices = []
    for item in records:
        original_id = str(item.get("PNPDeviceID") or "")
        pnp = original_id.upper()
        if tag not in pnp or "&MI_" in pnp:
            continue
        suffix = original_id.rsplit("\\", 1)[-1]
        # Windows synthesizes location IDs such as 6&123AB&0&2.
        real_serial = bool(suffix and "&" not in suffix)
        devices.append({"serial": suffix if real_serial else "",
                        "name": item.get("Name") or "RTL-SDR", "index": None,
                        "source": "windows-usb" if real_serial else "unavailable",
                        "selectable": real_serial})
    return _mark_unique(devices)


def _mark_unique(devices: list[dict]) -> list[dict]:
    counts = {}
    for device in devices:
        serial = device["serial"]
        if serial:
            counts[serial] = counts.get(serial, 0) + 1
    for device in devices:
        if device["serial"] and counts[device["serial"]] > 1:
            device["selectable"] = False
            device["problem"] = "Serial sama dengan dongle lain; tulis serial EEPROM unik."
        elif not device["selectable"]:
            device["problem"] = "Serial EEPROM belum dapat dibaca."
    return devices


def detect(vid: str = "0x0bda", pid: str = "0x2838") -> DeviceInfo:
    """Cari YurLaps Decoder yang terpasang dan periksa driver-nya."""
    if not IS_WINDOWS:
        return _detect_posix()

    vid_hex = _norm_hex(vid)
    pid_hex = _norm_hex(pid)
    info = DeviceInfo(vid=vid_hex, pid=pid_hex)

    # 1) cara paling andal di Windows: WMI (bisa tanpa driver terpasang)
    ps = (
        "Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.PNPDeviceID -like 'USB*' } | "
        "Select-Object Name,PNPDeviceID,Service,Status | ConvertTo-Json -Compress"
    )
    raw = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
    if raw.startswith("__error__"):
        return _detect_fallback(info, vid_hex, pid_hex)

    import json
    try:
        data = json.loads(raw) if raw.strip().startswith(("[", "{")) else []
    except Exception:
        data = []
    if isinstance(data, dict):
        data = [data]

    # Perangkat RTL2832U biasanya composite: parent USB + interface MI_00.
    # Pilih entri interface (MI_) lebih dulu supaya service yang dibaca adalah
    # service interface yang dipakai decoder, bukan service parent.
    matches = []
    for dev in data:
        pnp = (dev.get("PNPDeviceID") or "").upper()
        if f"VID_{vid_hex[2:]}&PID_{pid_hex[2:]}" in pnp:
            matches.append(dev)
    if not matches:
        info.status = "not_plugged"
        info.message = ("YurLaps Decoder tidak terdeteksi. Hubungkan ke port USB "
                        "dan coba lagi.")
        return info

    def _mi(dev):
        found = re.search(r"&MI_([0-9A-F]{2})", str(dev.get("PNPDeviceID") or "").upper())
        return int(found.group(1), 16) if found else 99

    chosen = sorted(matches, key=_mi)[0]
    pnp = (chosen.get("PNPDeviceID") or "").upper()
    info.present = True
    info.name = chosen.get("Name") or "YurLaps Decoder"
    info.service = chosen.get("Service") or ""
    info.details = {k: v for k, v in chosen.items() if k != "PNPDeviceID"}
    found = re.search(r"&MI_([0-9A-F]{2})", pnp)
    if found:
        info.interface_id = int(found.group(1), 16)

    return _classify(info)


def _detect_fallback(info: DeviceInfo, vid: str, pid: str) -> DeviceInfo:
    """Kalau PowerShell diblokir: pakai pnputil / wmic."""
    raw = _run(["pnputil", "/enum-devices", "/connected"])
    if "__error__" not in raw and f"VID_{vid[2:]}&PID_{pid[2:]}" in raw.upper():
        info.present = True
        info.name = "YurLaps Decoder (via pnputil)"
        return _classify(info)
    info.status = "unknown"
    info.message = "Tidak bisa memeriksa perangkat USB secara otomatis di sistem ini."
    return info


def _classify(info: DeviceInfo) -> DeviceInfo:
    svc = (info.service or "").lower()
    name = (info.name or "").lower()

    winusb_services = ("winusb",)
    bulk_services = ("librtlsdr", "rtl2832u_ir", "libusbk", "libusb0", "rtlsdr")
    blocked = ("rtl2832u_nir", "rtl2832u", "rtl28xx", "dvb", "realtek")

    if any(s in svc for s in winusb_services):
        info.driver_ok, info.status = True, "ok"
        info.message = "Driver WinUSB siap — YurLaps Decoder dapat dipakai."
    elif any(s in svc for s in bulk_services):
        info.driver_ok, info.status = True, "ok"
        info.message = (f"Driver alternatif terpasang ({info.service or 'bulk'}). "
                        "Biasanya tetap dapat dipakai decoder.")
    elif any(s in svc for s in blocked) or "rtl" in name and "sdr" not in name:
        info.driver_ok, info.status = False, "no_driver"
        info.message = ("YurLaps Decoder memakai driver DVB-T bawaan Windows ("
                        f"{info.service or 'Realtek'}). Perlu diganti ke WinUSB "
                        "supaya decoder dapat membukanya.")
    elif not svc:
        info.driver_ok, info.status = False, "no_driver"
        info.message = ("Belum ada driver untuk YurLaps Decoder (tanda seru kuning di "
                        "Device Manager). Pasang driver WinUSB.")
    else:
        info.driver_ok, info.status = None, "unknown"
        info.message = f"Driver terpasang: {info.service}. Belum bisa dipastikan cocok."
    return info


def _detect_posix() -> DeviceInfo:
    info = DeviceInfo()
    for dev in Path("/dev").glob("bus/usb/*/*"):
        try:
            usbid = (dev.parent.name + ":" + dev.name).lower()
        except Exception:
            continue
        if "0bda" in usbid:
            info.present = True
            info.name = "YurLaps Decoder (Linux)"
            info.driver_ok = True
            info.status = "ok"
            info.message = ("Terdeteksi di Linux. Kalau perangkat dipakai DVB-T, buat "
                            "aturan udev agar driver bawaan tidak mengambilnya.")
            return info
    info.status = "not_plugged"
    info.message = "YurLaps Decoder tidak terdeteksi di /dev/bus/usb."
    return info


def _norm_hex(v: str) -> str:
    v = (v or "").strip()
    if not v:
        return "0x0bda"
    if v.lower().startswith(("0x", "0X")):
        return "0x" + v[2:].upper().rjust(4, "0")
    return "0x" + v.upper().rjust(4, "0")


# ---------------------------------------------------------------------------
# pemasangan driver
# ---------------------------------------------------------------------------
def zadig_path() -> Optional[Path]:
    """Zadig (GUI) — fallback manual kalau wdi-simple tidak tersedia."""
    candidates = [
        app_root() / "vendor" / "win" / "zadig.exe",
        app_root() / "_internal" / "vendor" / "win" / "zadig.exe",
    ]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.insert(0, Path(base) / "vendor" / "win" / "zadig.exe")
    for c in candidates:
        if c.is_file():
            return c
    return None


def driver_tool() -> tuple[str, Optional[Path]]:
    """Kembalikan ('wdi-simple'|'zadig'|'', path)."""
    w = wdi_simple_path()
    if w:
        return "wdi-simple", w
    z = zadig_path()
    if z:
        return "zadig", z
    return "", None


def _is_admin() -> bool:
    """True kalau proses ini sudah berjalan dengan hak administrator."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


def _ps_quote(value: str) -> str:
    """Kutip satu nilai untuk PowerShell: 'teks'."""
    return "'" + str(value).replace("'", "''") + "'"


def can_install_driver() -> tuple[bool, str]:
    """Pemasangan otomatis hanya lewat wdi-simple, bukan GUI Zadig."""
    if not IS_WINDOWS:
        return False, "Pemasangan driver otomatis hanya tersedia di Windows."
    kind, _ = driver_tool()
    if kind == "wdi-simple":
        return True, "siap"
    if kind == "zadig":
        return False, ("Zadig tersedia sebagai alat manual. Buka Zadig dari folder "
                       "aplikasi, pilih YurLaps Decoder, lalu Install Driver.")
    return False, ("Alat pemasang driver belum tersedia di paket ini. "
                   "Pasang ulang aplikasi versi lengkap, atau pasang driver manual "
                   "dengan Zadig.")


def device_payload(vid: str = "0x0bda", pid: str = "0x2838") -> dict:
    """Status perangkat + ketersediaan alat pasang, untuk API/state/CLI."""
    info = detect(vid, pid)
    ok, why = can_install_driver()
    kind, _ = driver_tool()
    data = info.to_dict()
    data["can_install"] = ok
    data["install_reason"] = why
    data["installer"] = kind
    data["platform"] = "windows" if IS_WINDOWS else os.name
    return data


def _elevated_wdi_command(cmd: list[str]) -> list[str]:
    """Bungkus wdi-simple dengan PowerShell RunAs supaya muncul UAC.

    Installer utama YurLaps berjalan per-user (tidak elevated), sedangkan
    penggantian driver WinUSB wajib elevated. Inno ``-full`` sudah elevated,
    jadi jalur ini hanya dipakai saat diperlukan.
    """
    arguments = ", ".join(_ps_quote(part) for part in cmd[1:])
    # 1223 = ERROR_CANCELLED.  Exit code ini tidak bergantung bahasa Windows,
    # berbeda dari teks error PowerShell yang bisa diterjemahkan.
    script = (
        f"$ErrorActionPreference = 'Stop'; "
        f"try {{ $p = Start-Process -FilePath {_ps_quote(cmd[0])} "
        f"-ArgumentList @({arguments}) -Verb RunAs -Wait -PassThru "
        f"-WindowStyle Hidden; if ($p) {{ exit $p.ExitCode }} "
        f"else {{ exit 1223 }} }} catch {{ exit 1223 }}"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-Command", script]


def install_driver(vid: str = "0x0bda", pid: str = "0x2838",
                   timeout: int = 300,
                   interface_id: Optional[int] = None) -> InstallResult:
    """Pasang driver WinUSB lewat wdi-simple (memunculkan UAC bila perlu)."""
    kind, exe = driver_tool()
    if kind == "zadig" and exe is not None:
        return InstallResult(
            False,
            "Pemasangan satu klik memerlukan wdi-simple. Zadig tersedia sebagai "
            "alat manual di folder aplikasi: pilih YurLaps Decoder, lalu klik "
            "Install Driver.")
    if kind != "wdi-simple" or exe is None:
        ok, why = can_install_driver()
        return InstallResult(False, why)

    cmd = [
        str(exe),
        "--type", "0",                      # 0 = WinUSB
        # Satu kata, tanpa spasi: nama perangkat muncul di Device Manager/registry.
        "--name", "YurLapsDecoder",
        "--manufacturer", "Realtek",
        "--vid", _norm_hex(vid),
        "--pid", _norm_hex(pid),
    ]
    if interface_id is not None:
        # RTL2832U adalah perangkat composite; decoder memakai interface 0.
        cmd.extend(["--iid", str(interface_id)])
    cmd.append("--silent")

    run_cmd = cmd if _is_admin() else _elevated_wdi_command(cmd)
    code, raw = _run_with_code(run_cmd, timeout=timeout)
    if code is None:
        if raw.startswith("__timeout__"):
            return InstallResult(
                False,
                "Waktu pemasangan driver habis. Tutup aplikasi SDR lain, lalu coba lagi.",
                raw, needs_admin=True)
        return InstallResult(False, "Gagal menjalankan pemasang driver.",
                             raw, needs_admin=True)
    if code == 0:
        msg = ("Driver WinUSB berhasil dipasang. Hubungkan kembali YurLaps Decoder, "
               "lalu tekan Periksa ulang.")
        return InstallResult(True, msg, raw)

    low = raw.lower()
    cancelled = code == 1223 or any(k in low for k in (
        "cancel", "elevat", "uac", "denied", "access is denied", "dibatalkan"))
    msg = ("Pemasangan driver dibatalkan. Setujui dialog izin administrator (UAC), "
           "lalu coba lagi." if cancelled else
           "Pemasangan driver gagal. Tutup aplikasi SDR lain, pastikan decoder "
           "terhubung, lalu coba lagi.")
    return InstallResult(False, msg, raw, needs_admin=cancelled)


def windows_driver_help() -> list[str]:
    """Langkah manual kalau pemasangan otomatis tidak memungkinkan."""
    return [
        "Hubungkan YurLaps Decoder.",
        "Buka Device Manager → cari perangkat bertanda seru (Bulk-In, Interface 0).",
        "Klik kanan → Update driver → Browse → Let me pick → WinUSB (atau pakai Zadig).",
        "Hubungkan kembali YurLaps Decoder, lalu tekan Periksa ulang di YurLaps.",
    ]
