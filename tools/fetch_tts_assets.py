"""Unduh dan verifikasi aset Supertonic 3 TTS bawaan untuk build Windows.

Aset tidak disimpan di repo ini karena ukurannya besar (± 400 MB). Build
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
MODEL_REPO = "Supertone/supertonic-3"
REVISION = "724fb5abbf5502583fb520898d45929e62f02c0b"
RELEASE_URL = (
    f"https://huggingface.co/{MODEL_REPO}/resolve/{REVISION}/"
)
CHUNK_SIZE = 1024 * 1024

# Dipin ke revisi Hugging Face Supertonic 3. Ukuran dan SHA-256 sudah
# diverifikasi dari aset resmi; jangan diubah tanpa memperbarui
# tests/test_tts_assets.py.
TTS_ASSETS = (
    {
        "name": "LICENSE",
        "url": RELEASE_URL + "LICENSE",
        "size": 15007,
        "sha256": "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f",
    },
    {
        "name": "onnx/duration_predictor.onnx",
        "url": RELEASE_URL + "onnx/duration_predictor.onnx",
        "size": 3700147,
        "sha256": "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
    },
    {
        "name": "onnx/text_encoder.onnx",
        "url": RELEASE_URL + "onnx/text_encoder.onnx",
        "size": 36416150,
        "sha256": "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
    },
    {
        "name": "onnx/tts.json",
        "url": RELEASE_URL + "onnx/tts.json",
        "size": 8253,
        "sha256": "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
    },
    {
        "name": "onnx/unicode_indexer.json",
        "url": RELEASE_URL + "onnx/unicode_indexer.json",
        "size": 277676,
        "sha256": "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
    },
    {
        "name": "onnx/vector_estimator.onnx",
        "url": RELEASE_URL + "onnx/vector_estimator.onnx",
        "size": 256534781,
        "sha256": "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
    },
    {
        "name": "onnx/vocoder.onnx",
        "url": RELEASE_URL + "onnx/vocoder.onnx",
        "size": 101424195,
        "sha256": "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
    },
    {
        "name": "voice_styles/F1.json",
        "url": RELEASE_URL + "voice_styles/F1.json",
        "size": 292046,
        "sha256": "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
    },
    {
        "name": "voice_styles/F2.json",
        "url": RELEASE_URL + "voice_styles/F2.json",
        "size": 292423,
        "sha256": "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6",
    },
    {
        "name": "voice_styles/F3.json",
        "url": RELEASE_URL + "voice_styles/F3.json",
        "size": 290794,
        "sha256": "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab",
    },
    {
        "name": "voice_styles/F4.json",
        "url": RELEASE_URL + "voice_styles/F4.json",
        "size": 291808,
        "sha256": "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b",
    },
    {
        "name": "voice_styles/F5.json",
        "url": RELEASE_URL + "voice_styles/F5.json",
        "size": 291479,
        "sha256": "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d",
    },
    {
        "name": "voice_styles/M1.json",
        "url": RELEASE_URL + "voice_styles/M1.json",
        "size": 291748,
        "sha256": "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b",
    },
    {
        "name": "voice_styles/M2.json",
        "url": RELEASE_URL + "voice_styles/M2.json",
        "size": 292055,
        "sha256": "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50",
    },
    {
        "name": "voice_styles/M3.json",
        "url": RELEASE_URL + "voice_styles/M3.json",
        "size": 290198,
        "sha256": "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b",
    },
    {
        "name": "voice_styles/M4.json",
        "url": RELEASE_URL + "voice_styles/M4.json",
        "size": 291522,
        "sha256": "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303",
    },
    {
        "name": "voice_styles/M5.json",
        "url": RELEASE_URL + "voice_styles/M5.json",
        "size": 291469,
        "sha256": "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2",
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
    size_mb = spec["size"] / (1024 * 1024)
    print(f"  ..   mengunduh {spec['name']} ({size_mb:.1f} MB) ...")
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
            raise RuntimeError(f"Gagal menyiapkan aset Supertonic {spec['name']}: "
                               f"{exc}") from exc
    return downloaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Unduh dan verifikasi aset Supertonic 3 TTS untuk build Windows")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST,
                        help="folder tujuan (default: app/tts_voices)")
    parser.add_argument("--force", action="store_true",
                        help="unduh ulang walau berkas sudah cocok")
    parser.add_argument("--verify-only", action="store_true",
                        help="hanya verifikasi berkas yang ada, tanpa unduh")
    args = parser.parse_args(argv)
    print("Menyiapkan aset Supertonic 3 TTS ...")
    try:
        fetch_all(args.dest, force=args.force, verify_only=args.verify_only)
    except Exception as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        return 1
    print("OK: semua aset Supertonic siap dibundel.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
