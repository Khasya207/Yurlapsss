"""Unduh dan verifikasi FFmpeg GPL bawaan untuk ekspor overlay MP4 (v2).

FFmpeg tidak disimpan di repo karena ukurannya besar (± 80–160 MB). Build
Windows menjalankan skrip ini SETELAH PyInstaller (tools/engine.spec menghapus
lalu menulis ulang desktop/engine/) dan SEBELUM electron-builder:

    python tools/fetch_ffmpeg.py

Berkas diambil dari arsip rilis BtbN FFmpeg-Builds (build GPL, win64):
  * ffmpeg.exe  -> desktop/engine/ffmpeg/ffmpeg.exe
  * LICENSE.txt -> desktop/engine/ffmpeg/LICENSE.txt
  * SOURCE.txt  -> catatan URL, SHA-256, dan lisensi (ditulis skrip ini)

Folder desktop/engine ikut dibundel electron-builder ke resources/engine/,
tempat app/overlay.py mencari ffmpeg.exe. Tanpa FFmpeg, video overlay MP4
tidak dapat di-mux. ``--verify-only`` memeriksa hasil yang sudah ada tanpa
mengunduh; ``--archive <zip>`` memakai arsip lokal (build offline/uji).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:                     # konsol Windows (cp1252) tidak bisa cetak karakter khusus
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = ROOT / "desktop" / "engine" / "ffmpeg"
FFMPEG_URL = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
    "ffmpeg-master-latest-win64-gpl.zip"
)
CHUNK_SIZE = 1024 * 1024
MIN_EXE_BYTES = 1024 * 1024               # ffmpeg.exe asli puluhan MB; 1 MB = batas wajar
MAX_EXE_BYTES = 256 * 1024 * 1024
MIN_LICENSE_BYTES = 100                   # teks lisensi GPL jauh lebih panjang
MAX_LICENSE_BYTES = 2 * 1024 * 1024
SOURCE_MARKER = "BtbN/FFmpeg-Builds"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_to(url: str, temp: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "YurLaps-build"})
    with urllib.request.urlopen(request, timeout=600) as response, \
            open(temp, "wb") as handle:
        expected = response.headers.get("Content-Length")
        copied = 0
        while True:
            chunk = response.read(CHUNK_SIZE)
            if not chunk:
                break
            handle.write(chunk)
            copied += len(chunk)
        if expected is not None and copied != int(expected):
            raise OSError(f"unduhan terpotong: {copied} dari {expected} bytes")


def _find_member(infos, basename: str):
    """Pick the shallowest archive entry whose base name matches."""
    wanted = basename.lower()
    matches = [
        info for info in infos
        if not info.is_dir()
        and Path(info.filename.replace("\\", "/")).name.lower() == wanted
    ]
    if not matches:
        return None
    matches.sort(key=lambda info: (
        info.filename.replace("\\", "/").count("/"), len(info.filename)))
    return matches[0]


def _extract_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo,
                    target: Path, max_bytes: int) -> None:
    total = 0
    with archive.open(info) as src, open(target, "wb") as dst:
        while True:
            chunk = src.read(CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise RuntimeError(
                    f"Berkas {info.filename} terlalu besar (melebihi {max_bytes} bytes)")
            dst.write(chunk)


def verify_bundle(dest: Path) -> str | None:
    """Return an error message when ``dest`` lacks a usable FFmpeg bundle."""
    dest = Path(dest)
    exe = dest / "ffmpeg.exe"
    license_file = dest / "LICENSE.txt"
    source_file = dest / "SOURCE.txt"
    if not exe.is_file():
        return f"{exe} tidak ada"
    size = exe.stat().st_size
    if size < MIN_EXE_BYTES:
        return f"ffmpeg.exe terlalu kecil ({size} bytes)"
    if size > MAX_EXE_BYTES:
        return f"ffmpeg.exe terlalu besar ({size} bytes)"
    try:
        with open(exe, "rb") as handle:
            head = handle.read(2)
    except OSError as exc:
        return f"ffmpeg.exe tidak dapat dibaca: {exc}"
    if head != b"MZ":
        return "ffmpeg.exe bukan executable Windows (header MZ tidak ditemukan)"
    if not license_file.is_file():
        return f"{license_file} tidak ada"
    lic_size = license_file.stat().st_size
    if lic_size < MIN_LICENSE_BYTES:
        return f"LICENSE.txt terlalu kecil ({lic_size} bytes)"
    if not source_file.is_file():
        return f"{source_file} tidak ada"
    try:
        source = source_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"SOURCE.txt tidak dapat dibaca: {exc}"
    if SOURCE_MARKER not in source or "SHA-256" not in source:
        return "SOURCE.txt tidak memuat asal dan SHA-256 FFmpeg"
    return None


def extract_ffmpeg(archive: Path, dest: Path, *,
                   source_url: str = FFMPEG_URL) -> dict:
    """Extract unmodified ffmpeg.exe + LICENSE.txt and write SOURCE.txt."""
    archive = Path(archive)
    dest = Path(dest)
    parts = [dest / "ffmpeg.exe.part", dest / "LICENSE.txt.part",
             dest / "SOURCE.txt.part"]
    try:
        try:
            zf = zipfile.ZipFile(archive)
        except (zipfile.BadZipFile, OSError) as exc:
            raise RuntimeError(f"Arsip FFmpeg tidak dapat dibaca sebagai zip: {exc}") from exc
        with zf:
            infos = zf.infolist()
            ff_info = _find_member(infos, "ffmpeg.exe")
            if ff_info is None:
                raise RuntimeError("Arsip FFmpeg tidak memuat ffmpeg.exe")
            lic_info = _find_member(infos, "LICENSE.txt")
            if lic_info is None:
                raise RuntimeError(
                    "Arsip FFmpeg tidak memuat LICENSE.txt (teks lisensi GPL wajib)")
            if ff_info.file_size > MAX_EXE_BYTES:
                raise RuntimeError(
                    f"ffmpeg.exe di arsip terlalu besar ({ff_info.file_size} bytes)")
            if lic_info.file_size > MAX_LICENSE_BYTES:
                raise RuntimeError(
                    f"LICENSE.txt di arsip terlalu besar ({lic_info.file_size} bytes)")
            dest.mkdir(parents=True, exist_ok=True)
            _extract_member(zf, ff_info, parts[0], MAX_EXE_BYTES)
            _extract_member(zf, lic_info, parts[1], MAX_LICENSE_BYTES)
        exe_size = parts[0].stat().st_size
        if exe_size < MIN_EXE_BYTES:
            raise RuntimeError(f"ffmpeg.exe hasil ekstrak terlalu kecil ({exe_size} bytes)")
        with open(parts[0], "rb") as handle:
            if handle.read(2) != b"MZ":
                raise RuntimeError(
                    "ffmpeg.exe hasil ekstrak bukan executable Windows (header MZ tidak ditemukan)")
        lic_size = parts[1].stat().st_size
        if lic_size < MIN_LICENSE_BYTES:
            raise RuntimeError(f"LICENSE.txt hasil ekstrak terlalu kecil ({lic_size} bytes)")
        exe_hash = sha256_file(parts[0])
        lic_hash = sha256_file(parts[1])
        source_text = "\n".join([
            "FFmpeg GPL untuk ekspor overlay MP4 YurLaps",
            f"Sumber arsip : {source_url}",
            f"Nama arsip   : {archive.name}",
            f"ffmpeg.exe   : {exe_size} bytes, SHA-256 {exe_hash}",
            f"LICENSE.txt  : {lic_size} bytes, SHA-256 {lic_hash}",
            "Lisensi      : GPL (teks lengkap di LICENSE.txt dari arsip BtbN; "
            "biner disalin tanpa modifikasi)",
            f"Sumber       : https://github.com/{SOURCE_MARKER} dan "
            "https://ffmpeg.org/legal.html",
            "",
        ])
        parts[2].write_text(source_text, encoding="utf-8")
        parts[0].replace(dest / "ffmpeg.exe")
        parts[1].replace(dest / "LICENSE.txt")
        parts[2].replace(dest / "SOURCE.txt")
        return {"exe_sha256": exe_hash, "license_sha256": lic_hash,
                "exe_size": exe_size, "license_size": lic_size}
    finally:
        for part in parts:
            try:
                if part.exists():
                    part.unlink()
            except OSError:
                pass


def fetch_ffmpeg(dest: Path = DEFAULT_DEST, *, force: bool = False,
                 verify_only: bool = False, archive: Path | None = None,
                 url: str = FFMPEG_URL) -> bool:
    """Ensure a verified FFmpeg bundle exists in ``dest``.

    Returns True when files were extracted/downloaded, False when an existing
    bundle already passed verification. Raises RuntimeError on failure.
    """
    dest = Path(dest)
    problem = verify_bundle(dest) if not force else "dipaksa unduh ulang"
    if problem is None:
        print(f"  ok   FFmpeg sudah lengkap di {dest} (ffmpeg.exe + LICENSE.txt)")
        return False
    if verify_only:
        raise RuntimeError(problem or "FFmpeg belum lengkap")
    if archive is not None:
        archive_path = Path(archive)
        if not archive_path.is_file():
            raise RuntimeError(f"Arsip FFmpeg tidak ditemukan: {archive_path}")
        print(f"  ..   mengekstrak FFmpeg dari {archive_path.name} ...")
        extract_ffmpeg(archive_path, dest, source_url=url)
    else:
        with tempfile.TemporaryDirectory(prefix="yurlaps-ffmpeg-") as folder:
            archive_path = Path(folder) / "ffmpeg.zip"
            print("  ..   mengunduh FFmpeg GPL (BtbN, win64) ...")
            try:
                _download_to(url, archive_path)
            except Exception as exc:
                raise RuntimeError(f"Gagal mengunduh FFmpeg: {exc}") from exc
            if not zipfile.is_zipfile(archive_path):
                raise RuntimeError("Unduhan FFmpeg bukan arsip zip yang valid")
            print("  ..   mengekstrak ffmpeg.exe + LICENSE.txt ...")
            extract_ffmpeg(archive_path, dest, source_url=url)
    check = verify_bundle(dest)
    if check:
        raise RuntimeError(f"Hasil ekstraksi FFmpeg tidak valid: {check}")
    print(f"  +    FFmpeg -> {dest} (ffmpeg.exe + LICENSE.txt + SOURCE.txt)")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Unduh dan verifikasi FFmpeg GPL untuk overlay MP4 YurLaps")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST,
                        help="folder tujuan (default: desktop/engine/ffmpeg)")
    parser.add_argument("--archive", type=Path, default=None,
                        help="pakai arsip zip lokal tanpa mengunduh (offline/uji)")
    parser.add_argument("--force", action="store_true",
                        help="unduh/ekstrak ulang walau berkas sudah lengkap")
    parser.add_argument("--verify-only", action="store_true",
                        help="hanya verifikasi berkas yang ada, tanpa mengunduh")
    args = parser.parse_args(argv)
    print("Menyiapkan FFmpeg GPL untuk overlay MP4 ...")
    try:
        fetch_ffmpeg(args.dest, force=args.force, verify_only=args.verify_only,
                     archive=args.archive)
    except Exception as exc:
        print(f"GAGAL menyiapkan FFmpeg: {exc}", file=sys.stderr)
        return 1
    print("OK: FFmpeg siap dibundel.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
