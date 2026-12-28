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
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import app_root, default_data_dir

IS_WINDOWS = os.name == "nt"

# Pasangan VID/PID decoder yang didukung untuk deteksi dan pemasangan driver
# satu klik. Tambahkan pasangan baru di sini hanya setelah diuji pada perangkat
# nyata; deteksi otomatis dan pemilihan PID memakai daftar ini.
SUPPORTED_DRIVER_IDS: tuple[tuple[str, str], ...] = (
    ("0x0BDA", "0x2838"),
    ("0x0BDA", "0x2832"),
)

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


def _norm_hex(v: Optional[str], default: str = "") -> str:
    v = (v or "").strip()
    if not v:
        return default
    if v.lower().startswith(("0x", "0X")):
        return "0x" + v[2:].upper().rjust(4, "0")
    return "0x" + v.upper().rjust(4, "0")


def _hex4(v: str) -> str:
    return _norm_hex(v)[2:]


def resolve_driver_ids(vid: Optional[str] = None,
                       pid: Optional[str] = None) -> list[tuple[str, str]]:
    """Daftar pasangan (vid, pid) yang diperiksa.

    Kosong berarti semua ID di ``SUPPORTED_DRIVER_IDS``. Nilai config lama
    (0x0bda dengan 0x2838 atau 0x2832) juga diperluas ke semua ID supaya
    config.json lama tidak membatasi deteksi ke satu PID saja. Pasangan lain
    dipertahankan untuk pemanggil eksplisit.
    """
    raw_vid = (vid or "").strip()
    raw_pid = (pid or "").strip()
    if not raw_vid and not raw_pid:
        return list(SUPPORTED_DRIVER_IDS)
    pair = (_norm_hex(raw_vid, "0x0bda"), _norm_hex(raw_pid, "0x2838"))
    if pair in SUPPORTED_DRIVER_IDS:
        return list(SUPPORTED_DRIVER_IDS)
    return [pair]


def _pnp_pair(pnp: str,
              pairs: list[tuple[str, str]]) -> Optional[tuple[str, str]]:
    """Kembalikan pasangan (vid, pid) yang cocok dengan PNPDeviceID."""
    text = (pnp or "").upper()
    for vid, pid in pairs:
        pattern = rf"VID_{_hex4(vid)}&PID_{_hex4(pid)}(?:[&\\]|$)"
        if re.search(pattern, text):
            return vid, pid
    return None


def list_sdr_devices(vid: Optional[str] = None,
                     pid: Optional[str] = None) -> list[dict]:
    """List attached RTL-SDRs with their EEPROM USB serial when available.

    librtlsdr reads the actual USB string descriptor. Windows PnP is only a
    fallback; a location-generated instance ID is never treated as a serial.
    """
    pairs = resolve_driver_ids(vid, pid)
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
                name = (lib.rtlsdr_get_device_name(index) or b"YurLaps Decoder").decode("utf-8", "replace")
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
    devices = []
    for item in records:
        original_id = str(item.get("PNPDeviceID") or "")
        pnp = original_id.upper()
        if "&MI_" in pnp or not _pnp_pair(pnp, pairs):
            continue
        suffix = original_id.rsplit("\\", 1)[-1]
        # Windows synthesizes location IDs such as 6&123AB&0&2.
        real_serial = bool(suffix and "&" not in suffix)
        devices.append({"serial": suffix if real_serial else "",
                        "name": item.get("Name") or "YurLaps Decoder", "index": None,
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


def detect(vid: Optional[str] = None,
           pid: Optional[str] = None) -> DeviceInfo:
    """Cari YurLaps Decoder yang terpasang dan periksa driver-nya.

    Tanpa argumen (atau dengan nilai config lama 0x0bda + 0x2838/0x2832),
    kedua PID didukung diperiksa otomatis. ``DeviceInfo.vid``/``pid`` berisi
    pasangan yang benar-benar terdeteksi, bukan nilai yang diminta pemanggil.
    """
    if not IS_WINDOWS:
        return _detect_posix()

    pairs = resolve_driver_ids(vid, pid)
    info = DeviceInfo()

    # 1) cara paling andal di Windows: WMI (bisa tanpa driver terpasang)
    ps = (
        "Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.PNPDeviceID -like 'USB*' } | "
        "Select-Object Name,PNPDeviceID,Service,Status | ConvertTo-Json -Compress"
    )
    raw = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps])
    if raw.startswith("__error__"):
        return _detect_fallback(info, pairs)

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
        matched = _pnp_pair(pnp, pairs)
        if matched:
            matches.append((dev, matched))
    if not matches:
        info.status = "not_plugged"
        info.message = ("YurLaps Decoder tidak terdeteksi. Hubungkan ke port USB "
                        "dan coba lagi.")
        return info

    def _mi(match):
        pnp_id = str(match[0].get("PNPDeviceID") or "").upper()
        found = re.search(r"&MI_([0-9A-F]{2})", pnp_id)
        return int(found.group(1), 16) if found else 99

    chosen, (pair_vid, pair_pid) = sorted(matches, key=_mi)[0]
    pnp = (chosen.get("PNPDeviceID") or "").upper()
    info.present = True
    info.vid, info.pid = pair_vid, pair_pid
    info.name = chosen.get("Name") or "YurLaps Decoder"
    info.service = chosen.get("Service") or ""
    info.details = {k: v for k, v in chosen.items() if k != "PNPDeviceID"}
    found = re.search(r"&MI_([0-9A-F]{2})", pnp)
    if found:
        info.interface_id = int(found.group(1), 16)

    return _classify(info)


def _detect_fallback(info: DeviceInfo,
                     pairs: list[tuple[str, str]]) -> DeviceInfo:
    """Kalau PowerShell diblokir: pakai pnputil / wmic."""
    raw = _run(["pnputil", "/enum-devices", "/connected"])
    if not raw.startswith("__error__"):
        matched = _pnp_pair(raw, pairs)
        if matched:
            info.present = True
            info.vid, info.pid = matched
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


def device_payload(vid: Optional[str] = None,
                   pid: Optional[str] = None) -> dict:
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
    """Bungkus perintah dengan PowerShell Start-Process -Verb RunAs (UAC).

    Installer utama YurLaps berjalan per-user (tidak elevated), sedangkan
    wdi-simple.exe x64 hasil build CI tidak membawa manifest
    RequireAdministrator. Seluruh proses wdi-simple harus elevated sebelum
    wdi_prepare_driver membuat dan menandatangani usb_device.cat.
    """
    # Satu string command-line yang sudah dikutip supaya argumen dengan spasi
    # (mis. path --dest) tidak terpecah saat melewati Start-Process.
    arguments = subprocess.list2cmdline([str(part) for part in cmd[1:]])
    # 1223 = ERROR_CANCELLED. Kode ini tidak bergantung bahasa Windows,
    # berbeda dari teks error PowerShell yang bisa diterjemahkan.
    script = (
        f"$ErrorActionPreference = 'Stop'; "
        f"try {{ $p = Start-Process -FilePath {_ps_quote(str(cmd[0]))} "
        f"-ArgumentList {_ps_quote(arguments)} -Verb RunAs -Wait -PassThru "
        f"-WindowStyle Hidden; if ($p) {{ exit $p.ExitCode }} "
        f"else {{ exit 1223 }} }} catch {{ exit 1223 }}"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-Command", script]


def _unique_driver_dest() -> Path:
    """Folder --dest unik dan absolut; sengaja belum dibuat (libwdi membuatnya)."""
    base = Path(tempfile.gettempdir()).expanduser().absolute()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return base / f"YurLapsDriver-{stamp}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def _signed_exit_code(code: Optional[int]) -> Optional[int]:
    """Ubah exit code DWORD Windows (mis. 4294967277) menjadi signed (-19)."""
    if code is None:
        return None
    value = int(code)
    if value > 0x7FFFFFFF:
        value -= 0x100000000
    return value


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _write_elevated_helper(workspace: Path, exe: str, args: list[str],
                           stdout_path: Path, stderr_path: Path) -> Path:
    """Tulis skrip PowerShell kecil untuk dijalankan elevated.

    Skrip ini yang menjalankan wdi-simple (tanpa -Verb lagi karena sudah
    elevated) dan mengarahkan stdout/stderr ke file supaya keluarannya dapat
    dibaca proses utama yang tidak elevated.
    """
    helper = workspace / "run-wdi.ps1"
    arguments = subprocess.list2cmdline([str(part) for part in args])
    script = (
        "$ErrorActionPreference = 'Stop'\r\n"
        "try {\r\n"
        f"  $p = Start-Process -FilePath {_ps_quote(exe)} "
        f"-ArgumentList {_ps_quote(arguments)} "
        f"-RedirectStandardOutput {_ps_quote(str(stdout_path))} "
        f"-RedirectStandardError {_ps_quote(str(stderr_path))} "
        "-WindowStyle Hidden -PassThru -Wait\r\n"
        "  if ($p) { exit $p.ExitCode } else { exit 1 }\r\n"
        "} catch {\r\n"
        f"  try {{ [System.IO.File]::WriteAllText({_ps_quote(str(stderr_path))}, "
        "($_ | Out-String)) } catch {}\r\n"
        "  exit 1\r\n"
        "}\r\n"
    )
    # Windows PowerShell 5.1 membaca file .ps1 non-ASCII dengan benar hanya
    # bila ada BOM UTF-8; path pengguna bisa memuat huruf non-ASCII.
    helper.write_text(script, encoding="utf-8-sig")
    return helper


def _run_wdi_process(cmd: list[str], elevated: bool,
                     timeout: int) -> tuple[Optional[int], str, str]:
    """Jalankan wdi-simple; kembalikan (exit code signed, stdout, stderr)."""
    if not elevated:
        code, raw = _run_with_code(cmd, timeout=timeout)
        return _signed_exit_code(code), raw, ""
    workspace = Path(tempfile.mkdtemp(prefix="yurlaps-wdi-"))
    try:
        stdout_path = workspace / "stdout.txt"
        stderr_path = workspace / "stderr.txt"
        helper = _write_elevated_helper(workspace, cmd[0], cmd[1:],
                                        stdout_path, stderr_path)
        launcher = _elevated_wdi_command([
            "powershell.exe", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(helper),
        ])
        code, outer = _run_with_code(launcher, timeout=timeout)
        stdout = _read_text_file(stdout_path)
        stderr = _read_text_file(stderr_path)
        outer = (outer or "").strip()
        if outer:
            stderr = (stderr.rstrip() + "\n" + outer).lstrip("\n") if stderr.strip() else outer
        return _signed_exit_code(code), stdout, stderr
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def _inspect_catalog(dest: Path) -> dict:
    """Periksa keberadaan dan struktur dasar usb_device.cat hasil wdi-simple."""
    cat = dest / "usb_device.cat"
    info = {"path": str(cat), "exists": False, "size": 0, "valid": False}
    try:
        if not cat.is_file():
            return info
        info["exists"] = True
        info["size"] = cat.stat().st_size
        head = cat.read_bytes()[:8]
        # Catalog adalah PKCS#7 DER yang diawali ASN.1 SEQUENCE (0x30).
        info["valid"] = (len(head) >= 4 and head[0] == 0x30
                         and info["size"] > 4)
    except OSError:
        pass
    return info


def _format_install_log(*, started: float, cmd: list[str], elevated: bool,
                        code: Optional[int], stdout: str, stderr: str,
                        cat: dict, outcome: str) -> str:
    return "\n".join([
        f"Waktu: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(started))}",
        "Mode: PowerShell RunAs (elevated)" if elevated
        else "Mode: langsung (sudah administrator)",
        "Perintah: " + subprocess.list2cmdline([str(part) for part in cmd]),
        f"Exit code: {code if code is not None else 'tidak ada'}",
        (f"Katalog: {cat['path']} (ada={cat['exists']}, "
         f"ukuran={cat['size']}, valid={cat['valid']})"),
        f"Hasil: {outcome}",
        "--- stdout ---",
        (stdout or "").strip(),
        "--- stderr ---",
        (stderr or "").strip(),
        "",
    ])


def _write_driver_log(text: str) -> Optional[Path]:
    try:
        folder = Path(default_data_dir())
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "driver-install.log"
        target.write_text(text, encoding="utf-8")
        return target
    except Exception:
        return None


def _install_result_for_code(code: Optional[int], cat: dict,
                             timed_out: bool = False) -> InstallResult:
    """Petakan exit code wdi-simple ke pesan yang akurat untuk pengguna."""
    if code is None:
        if timed_out:
            return InstallResult(
                False,
                "Waktu pemasangan driver habis. Tutup aplikasi SDR lain, "
                "lalu coba lagi.", needs_admin=True)
        return InstallResult(
            False,
            "Gagal menjalankan pemasang driver. Pastikan folder aplikasi "
            "lengkap, lalu pasang ulang YurLaps bila masalah berlanjut.")
    if code == 0:
        return InstallResult(
            True,
            "Driver WinUSB berhasil dipasang. Hubungkan kembali YurLaps "
            "Decoder, lalu tekan Periksa ulang.")
    if code == 1223:
        return InstallResult(
            False,
            "Pemasangan driver dibatalkan. Setujui dialog izin administrator "
            "(UAC), lalu coba lagi.", needs_admin=True)
    if code == -14:                          # WDI_ERROR_USER_CANCEL
        return InstallResult(
            False,
            "Pemasangan driver dibatalkan sebelum selesai. Setujui dialog izin "
            "administrator (UAC) dan konfirmasi pemasangan Windows, lalu coba lagi.",
            needs_admin=True)
    if code == -15:                          # WDI_ERROR_NEEDS_ADMIN
        return InstallResult(
            False,
            "Pemasangan driver memerlukan izin administrator (UAC), tetapi "
            "Windows belum menjalankannya dengan hak administrator. Setujui "
            "dialog UAC, lalu coba lagi.", needs_admin=True)
    if code == -3:                           # WDI_ERROR_ACCESS
        return InstallResult(
            False,
            "Pemasangan driver gagal karena Windows menolak akses ke folder "
            "kerja driver. Periksa izin folder sementara atau antivirus, lalu "
            "coba lagi.")
    if code == -18:                          # WDI_ERROR_CAT_MISSING
        return InstallResult(
            False,
            "File katalog driver (usb_device.cat) tidak ditemukan. Pastikan "
            "pemasangan berjalan dengan izin administrator (UAC), lalu coba lagi.")
    if code == -19:                          # WDI_ERROR_UNSIGNED
        # libwdi memetakan ERROR_NO_CATALOG_FOR_OEM_INF ke -19 dengan pesan
        # "system policy rejects unsigned drivers". Itu menyesatkan bila
        # katalog belum pernah dibuat (mis. wdi-simple berjalan non-admin).
        if not (cat.get("exists") and cat.get("valid")):
            return InstallResult(
                False,
                "Katalog driver (usb_device.cat) tidak ditemukan atau tidak "
                "valid, sehingga Windows tidak dapat memverifikasi driver. "
                "Setujui dialog izin administrator (UAC) saat pemasangan, lalu "
                "coba lagi.")
        return InstallResult(
            False,
            "Windows menolak katalog driver (usb_device.cat) yang sudah dibuat. "
            "Katalog mungkin belum dipercaya atau kebijakan driver sistem "
            "membatasi pemasangan. Periksa log pemasangan, lalu coba lagi.")
    if code == -17:                          # WDI_ERROR_INF_SYNTAX
        return InstallResult(
            False,
            "File konfigurasi driver (INF) tidak valid untuk Windows ini. "
            "Pasang ulang YurLaps agar paket driver bawaan lengkap, lalu coba lagi.")
    if code == -6:                           # WDI_ERROR_BUSY
        return InstallResult(
            False,
            "Pemasangan driver gagal karena proses lain sedang memakai perangkat "
            "atau pemasang Windows. Tutup aplikasi SDR lain, tunggu sebentar, "
            "lalu coba lagi.")
    if code == -4:                           # WDI_ERROR_NO_DEVICE
        return InstallResult(
            False,
            "YurLaps Decoder tidak ditemukan saat pemasangan. Pastikan decoder "
            "terhubung ke port USB, lalu coba lagi.")
    if code == -7:                           # WDI_ERROR_TIMEOUT
        return InstallResult(
            False,
            "Waktu pemasangan driver habis. Tutup aplikasi SDR lain, lalu coba lagi.",
            needs_admin=True)
    if code == -9:                           # WDI_ERROR_PENDING_INSTALLATION
        return InstallResult(
            False,
            "Masih ada pemasangan driver lain yang belum selesai. Tunggu hingga "
            "selesai, tutup aplikasi SDR lain, lalu coba lagi.")
    if code == -13:                          # WDI_ERROR_EXISTS
        return InstallResult(
            False,
            "Driver yang sama atau versi lebih baru sudah ada di Windows. Lepas "
            "lalu hubungkan kembali YurLaps Decoder, lalu tekan Periksa ulang.")
    if code == -16:                          # WDI_ERROR_WOW64
        return InstallResult(
            False,
            "Pemasang driver 32-bit tidak dapat dipakai di Windows 64-bit. "
            "Pasang ulang YurLaps versi 64-bit.")
    if code == -1:                           # WDI_ERROR_IO
        return InstallResult(
            False,
            "Terjadi kesalahan baca/tulis saat memasang driver. Pastikan ruang "
            "disk cukup dan folder sementara dapat ditulis, lalu coba lagi.")
    if code == -2:                           # WDI_ERROR_INVALID_PARAM
        return InstallResult(
            False,
            "Argumen pemasangan driver tidak valid. Pasang ulang YurLaps agar "
            "alat driver bawaan lengkap, lalu coba lagi.")
    if code == -5:                           # WDI_ERROR_NOT_FOUND
        return InstallResult(
            False,
            "File pendukung driver tidak ditemukan. Pasang ulang YurLaps agar "
            "paket driver bawaan lengkap, lalu coba lagi.")
    return InstallResult(
        False,
        f"Pemasangan driver gagal (kode {code}). Tutup aplikasi SDR lain, "
        "pastikan decoder terhubung, lalu coba lagi.")


def install_driver(vid: Optional[str] = None, pid: Optional[str] = None,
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

    vid_hex = _norm_hex(vid, "0x0bda")
    pid_hex = _norm_hex(pid, "0x2838")
    dest = _unique_driver_dest()
    cmd = [
        str(exe),
        "--type", "0",                      # 0 = WinUSB
        # Satu kata, tanpa spasi: nama perangkat muncul di Device Manager/registry.
        "--name", "YurLapsDecoder",
        "--manufacturer", "Realtek",
        "--vid", vid_hex,
        "--pid", pid_hex,
    ]
    if interface_id is not None:
        # RTL2832U adalah perangkat composite; decoder memakai interface 0.
        cmd.extend(["--iid", str(int(interface_id))])
    # --dest wajib absolut dan unik: tanpa ini wdi-simple menulis relatif ke
    # System32 saat elevated dan gagal dengan -3. Jangan dibuat lebih dulu;
    # libwdi yang membuat foldernya. --log 0 menampilkan detail kegagalan;
    # --silent justru mematikan log dan menyembunyikan penyebab error.
    cmd.extend(["--dest", str(dest), "--log", "0"])

    elevated = not _is_admin()
    started = time.time()
    try:
        code, stdout, stderr = _run_wdi_process(cmd, elevated, timeout)
    except Exception as exc:
        code, stdout, stderr = None, "", f"__error__ {exc}"
    combined = "\n".join(part for part in (stdout, stderr) if part)
    timed_out = code is None and "__timeout__" in combined
    cat = _inspect_catalog(dest)
    result = _install_result_for_code(code, cat, timed_out=timed_out)
    log = _format_install_log(started=started, cmd=cmd, elevated=elevated,
                              code=code, stdout=stdout, stderr=stderr,
                              cat=cat, outcome=result.message)
    result.log = log
    _write_driver_log(log)
    shutil.rmtree(dest, ignore_errors=True)
    return result


def windows_driver_help() -> list[str]:
    """Langkah manual kalau pemasangan otomatis tidak memungkinkan."""
    return [
        "Hubungkan YurLaps Decoder.",
        "Buka Device Manager → cari perangkat bertanda seru (Bulk-In, Interface 0).",
        "Klik kanan → Update driver → Browse → Let me pick → WinUSB (atau pakai Zadig).",
        "Hubungkan kembali YurLaps Decoder, lalu tekan Periksa ulang di YurLaps.",
    ]
