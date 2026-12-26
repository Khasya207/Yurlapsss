"""Unduh dan verifikasi aset Kokoro TTS bawaan untuk build Windows.

Aset tidak disimpan di repo ini karena ukurannya besar (± 115 MB). Build
Windows menjalankan skrip ini sebelum PyInstaller:

    python tools/fetch_tts_assets.py

Berkas ditulis ke ``app/tts_voices/`` lalu ikut dibundel ke
``YurLapsEngine.exe``. Setiap berkas diverifikasi ukuran dan SHA-256; build
gagal jika berkas salah/terpotong. ``--verify-only`` hanya memeriksa berkas
yang sudah ada tanpa mengunduh, ``--force`` mengunduh ulang walau cocok.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

try:                     # konsol Windows (cp1252) tidak bisa cetak karakter khusus
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = ROOT / "app" / "tts_voices"
RELEASE_TAG = "model-files-v1.0"
RELEASE_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    + RELEASE_TAG + "/"
)
CHUNK_SIZE = 1024 * 1024

# Dipin ke rilis model-files-v1.0. Ukuran dan SHA-256 sudah diverifikasi dari
# aset rilis resmi; jangan diubah tanpa memperbarui test_tts_assets.py.
TTS_ASSETS = (
    {
        "name": "kokoro-v1.0.int8.onnx",
        "url": RELEASE_URL + "kokoro-v1.0.int8.onnx",
        "size": 92361271,
        "sha256": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    },
    {
        "name": "voices-v1.0.bin",
        "url": RELEASE_URL + "voices-v1.0.bin",
        "size": 28214398,
        "sha256": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    },
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_asset(path: Path, spec: dict) -> str | None:
    """Return an error message when ``path`` does not match ``spec``."""
    path = Path(path)
    if not path.is_file():
        return f"{spec['name']} tidak ada"
    actual_size = path.stat().st_size
    if actual_size != spec["size"]:
        return (f"{spec['name']} ukuran salah: {actual_size} bytes, "
                f"harus {spec['size']}")
    actual_hash = sha256_file(path)
    if actual_hash != spec["sha256"]:
        return (f"{spec['name']} SHA-256 salah: {actual_hash}, "
                f"harus {spec['sha256']}")
    return None


def _download_to(url: str, temp: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "YurLaps-build"})
    with urllib.request.urlopen(request, timeout=180) as response, \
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


def fetch_asset(spec: dict, dest_dir: Path, *, force: bool = False,
                verify_only: bool = False) -> bool:
    """Ensure one asset exists and matches its pinned hash/size.

    Returns True when the file was downloaded, False when it already existed
    and verified. Raises RuntimeError on any download/verification failure.
    """
    target = Path(dest_dir) / spec["name"]
    if not force and target.is_file() and verify_asset(target, spec) is None:
        print(f"  ok   {spec['name']} sudah cocok (SHA-256 terverifikasi)")
        return False
    if verify_only:
        error = verify_asset(target, spec) or f"{spec['name']} tidak cocok"
        raise RuntimeError(error)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    print(f"  ..   mengunduh {spec['name']} ({spec['size'] // 1024 // 1024} MB) ...")
    try:
        _download_to(spec["url"], temp)
        error = verify_asset(temp, spec)
        if error:
            raise RuntimeError(error)
        temp.replace(target)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    print(f"  +    {spec['name']} -> {target} (SHA-256 terverifikasi)")
    return True


def fetch_all(dest_dir: Path = DEFAULT_DEST, *, force: bool = False,
              verify_only: bool = False) -> list[str]:
    """Fetch/verify every pinned asset; returns names actually downloaded."""
    downloaded: list[str] = []
    for spec in TTS_ASSETS:
        try:
            if fetch_asset(spec, dest_dir, force=force,
                           verify_only=verify_only):
                downloaded.append(spec["name"])
        except Exception as exc:
            raise RuntimeError(f"Gagal menyiapkan aset Kokoro {spec['name']}: "
                               f"{exc}") from exc
    return downloaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Unduh dan verifikasi aset Kokoro TTS untuk build Windows")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST,
                        help="folder tujuan (default: app/tts_voices)")
    parser.add_argument("--force", action="store_true",
                        help="unduh ulang walau berkas sudah cocok")
    parser.add_argument("--verify-only", action="store_true",
                        help="hanya verifikasi berkas yang ada, tanpa unduh")
    args = parser.parse_args(argv)
    print("Menyiapkan aset Kokoro TTS ...")
    try:
        fetch_all(args.dest, force=args.force, verify_only=args.verify_only)
    except Exception as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        return 1
    print("OK: semua aset Kokoro siap dibundel.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
