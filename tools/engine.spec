# -*- mode: python ; coding: utf-8 -*-
"""Spec PyInstaller untuk MESIN YurLaps (dipakai jendela Electron).

Beda dengan stintlab.spec (yang membangun aplikasi Tk lengkap):
  * tanpa Tkinter  -> tidak ada UI yang digambar proses ini
  * console=True   -> stdout dipakai untuk memberi tahu port ke Electron
  * nama YurLapsEngine.exe, ditaruh di desktop/engine/ lalu dibundel
    electron-builder ke resources/engine/
  * Supertonic 3 TTS lokal (supertonic + onnxruntime), aset model/voice
    (11 berkas: model + F1/F2/M1/M2) dan bank pengumuman pra-render
    (app/tts_voices/bank) ikut dibundel pada build Windows. Aset diunduh
    lebih dulu lewat tools/fetch_tts_assets.py lalu bank dirender lewat
    tools/build_tts_bank.py.
  * Lisensi aplikasi (LICENSE, THIRD-PARTY.md) dibundel ke _internal/licenses/;
    vendor/decoder sudah membawa LICENSE, NOTICES.txt, dan licenses/ decoder.
  * FFmpeg GPL untuk ekspor overlay MP4 TIDAK disalin di sini: spec ini
    menghapus lalu menulis ulang desktop/engine/, jadi tools/fetch_ffmpeg.py
    harus dijalankan SESUDAH PyInstaller dan SEBELUM electron-builder.

Build:  python -m PyInstaller tools/engine.spec
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve()          # .../tools
PROJECT = ROOT.parent                    # .../stintlab
ASSETS = PROJECT / "assets"
OUT = PROJECT / "desktop" / "engine"

SUPERTONIC_MODULES = ("supertonic", "onnxruntime")
SUPERTONIC_DISTRIBUTIONS = ("supertonic", "onnxruntime")
SUPERTONIC_ASSET_FILES = (
    "LICENSE",
    "onnx/duration_predictor.onnx",
    "onnx/text_encoder.onnx",
    "onnx/tts.json",
    "onnx/unicode_indexer.json",
    "onnx/vector_estimator.onnx",
    "onnx/vocoder.onnx",
    "voice_styles/F1.json",
    "voice_styles/F2.json",
    "voice_styles/M1.json",
    "voice_styles/M2.json",
)
BANK_DIR = PROJECT / "app" / "tts_voices" / "bank"


def _collect_supertonic():
    """Kumpulkan modul, DLL/binary, data, dan metadata Supertonic 3.

    Build Windows wajib memiliki paket Supertonic 3 (requirements.txt) dan
    aset model/voice; kalau tidak, build dihentikan dengan pesan jelas daripada
    menghasilkan installer yang diam-diam hanya memakai fallback browser.
    """
    datas, binaries, hidden = [], [], []
    if sys.platform == "win32":
        try:
            from PyInstaller.utils.hooks import collect_all, copy_metadata
        except Exception as exc:          # pragma: no cover - hanya build
            raise SystemExit(f"[engine] PyInstaller hooks tidak tersedia: {exc}")
        for module in SUPERTONIC_MODULES:
            if importlib.util.find_spec(module) is None:
                raise SystemExit(
                    f"[engine] paket Supertonic '{module}' belum terpasang. "
                    "Jalankan: pip install -r requirements.txt")
            module_datas, module_binaries, module_hidden = collect_all(module)
            datas += module_datas
            binaries += module_binaries
            hidden += module_hidden
        for dist in SUPERTONIC_DISTRIBUTIONS:
            try:
                datas += copy_metadata(dist)
            except Exception as exc:
                raise SystemExit(
                    f"[engine] metadata '{dist}' gagal dikumpulkan: {exc}")
    return datas, binaries, hidden


# --- berkas data yang ikut dibundel -----------------------------------------
def _datas():
    """UI web + aset + decoder/driver (vendor).

    Decoder dan alat driver ditaruh di "vendor/..." supaya saat dibundel berada
    di _internal/vendor/... — persis lokasi yang dicari app/decoder_manager.py
    (app_root() menunjuk folder _internal saat dibundel).
    """
    items = [
        (str(PROJECT / "app" / "static"), "app/static"),
        (str(PROJECT / "app" / "tts_voices"), "app/tts_voices"),
        (str(ASSETS / "yurlaps-logo.png"), "assets"),
        (str(PROJECT / "LICENSE"), "licenses"),
        (str(PROJECT / "THIRD-PARTY.md"), "licenses"),
    ]
    for extra in ("vendor/win", "vendor/decoder"):
        src = PROJECT / extra
        if src.is_dir():
            items.append((str(src), extra))
    return items


if sys.platform == "win32":
    for relative in SUPERTONIC_ASSET_FILES:
        asset = PROJECT / "app" / "tts_voices" / relative
        if not asset.is_file():
            raise SystemExit(
                f"[engine] aset Supertonic {relative} belum ada. "
                "Jalankan: python tools/fetch_tts_assets.py")
    if not BANK_DIR.is_dir() or not any(BANK_DIR.rglob("*.wav")):
        raise SystemExit(
            "[engine] bank pengumuman Supertonic belum ada. "
            "Jalankan: python tools/build_tts_bank.py")

supertonic_datas, supertonic_binaries, supertonic_hidden = _collect_supertonic()

a = Analysis(
    [str(ROOT / "engine_entry.py")],
    pathex=[str(PROJECT)],
    binaries=supertonic_binaries,
    # UI web (index.html + aset) HARUS ikut: jendela Electron memuatnya dari
    # server lokal. Tanpa ini aplikasi hasil build menampilkan 404.
    datas=_datas() + supertonic_datas,
    hiddenimports=[
        "app.webapp", "app.cloud", "app.cloud_credentials", "app.cloud_entities",
        "app.member_sync", "app.race_upload", "app.club", "app.race_report", "app.race_results",
        "app.native",          # diimpor oleh modul main walau tidak dipakai
        "app.devices",
        "app.updater",
        "app.tts",
        "app.live",            # v2: payload Layar Live + website
        "app.timeline",        # v2: perekam timeline sesi
        "app.overlay",         # v2: pengaturan overlay, job render, mux MP4
        "app.overlay_tts",     # v2: cue TTS + trek audio video overlay
        "zmq",
    ] + supertonic_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Jendela aplikasi ditangani Electron: Tk, webview, pythonnet dibuang.
    # numpy TIDAK dibuang karena dipakai Supertonic/onnxruntime.
    excludes=[
        "tkinter", "_tkinter",
        "webview", "clr", "pythonnet", "clr_loader", "System",
        "matplotlib", "pandas", "scipy",
        "test", "unittest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="YurLapsEngine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="YurLapsEngine",
)

# Salin hasil ke tempat yang dicari electron-builder (extraResources: engine/)
import shutil  # noqa: E402

target = OUT
if target.exists():
    shutil.rmtree(target)
shutil.copytree(Path(DISTPATH) / "YurLapsEngine", target)
print(f"[engine] mesin disalin ke {target}")
