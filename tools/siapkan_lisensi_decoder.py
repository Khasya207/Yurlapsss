"""Salin dan verifikasi lisensi/sumber YurLapsDecoder ke ``vendor/decoder``.

Release decoder hanya membawa ``YurLapsDecoder.exe``, DLL pihak ketiga, dan
``NOTICES.txt``. Kewajiban lisensi (GPL/LGPL/MPL) tetap harus ikut ke paket
aplikasi: pohon ``decoder/LICENSE``, ``decoder/NOTICES.txt``, dan
``decoder/licenses/`` (teks lisensi + arsip source terpin) disalin ke
``vendor/decoder`` sebelum PyInstaller, lalu diperiksa ulang setelah bundel
dibuat.

Pemakaian:
    python tools/siapkan_lisensi_decoder.py
    python tools/siapkan_lisensi_decoder.py --verify-only \
        --vendor desktop/engine/_internal/vendor/decoder
    python tools/siapkan_lisensi_decoder.py --check-source

Hanya memakai standard library supaya bisa jalan sebelum ``pip install``.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

try:                     # konsol Windows (cp1252) tidak bisa cetak karakter khusus
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DECODER_DIR = ROOT / "decoder"
DEFAULT_VENDOR = ROOT / "vendor" / "decoder"

# SHA-256 arsip source (berkas biner; tidak berubah oleh autocrlf).
ARCHIVE_SHA256 = {
    "librtlsdr-source.tar.gz":
        "bd3552b61b917727980a6556a5d5ac23737225f98e87f5b4053fc33278c067d5",
    "libusb-1.0.30-source.tar.gz":
        "2ae28adb0bb9558c86135c4e1c11b320b0805461e207a64a6e520a114094bf07",
    "libzmq-4.3.5-source.tar.gz":
        "6c972d1e6a91a0ecd79c3236f04cf0126f2f4dfbbad407d72b4606a7ba93f9c6",
}

# Berkas lisensi/metadata wajib ada di decoder/licenses/.
LICENSE_FILES = (
    "GCC-RUNTIME-LIBRARY-EXCEPTION.txt",
    "GPL-3.0.txt",
    "SOURCES.md",
    "librtlsdr-COMMIT.txt",
    "librtlsdr-COPYING.txt",
    "librtlsdr-source.tar.gz",
    "libsodium-LICENSE.txt",
    "libusb-1.0.30-source.tar.gz",
    "libusb-COPYING.txt",
    "libzmq-4.3.5-source.tar.gz",
    "libzmq-LICENSE.txt",
    "mingw-w64-COPYING.txt",
    "winpthreads-COPYING.txt",
)

# Penanda isi lisensi agar berkas kosong/salah tidak lolos.
LICENSE_MARKERS = {
    "GCC-RUNTIME-LIBRARY-EXCEPTION.txt": "GCC RUNTIME LIBRARY EXCEPTION",
    "GPL-3.0.txt": "GNU GENERAL PUBLIC LICENSE",
    "librtlsdr-COPYING.txt": "GNU GENERAL PUBLIC LICENSE",
    "libsodium-LICENSE.txt": "ISC License",
    "libusb-COPYING.txt": "GNU LESSER GENERAL PUBLIC LICENSE",
    "libzmq-LICENSE.txt": "Mozilla Public License Version 2.0",
    "mingw-w64-COPYING.txt": "Zope Public License",
    "winpthreads-COPYING.txt": "Permission is hereby granted",
}

# Penanda NOTICES.txt yang wajib ada setelah penyalinan.
NOTICE_MARKERS = (
    "YurLapsDecoder.exe",
    "rtlsdr.dll",
    "librtlsdr",
    "GPL-2.0-or-later",
    "libusb-1.0.dll",
    "LGPL-2.1-or-later",
    "libzmq.dll",
    "MPL-2.0",
    "libsodium-26.dll",
    "ISC",
    "libgcc_s_seh-1.dll",
    "libstdc++-6.dll",
    "GCC Runtime Library Exception",
    "libwinpthread-1.dll",
    "licenses/librtlsdr-source.tar.gz",
    "licenses/libusb-1.0.30-source.tar.gz",
    "licenses/libzmq-4.3.5-source.tar.gz",
)

DECODER_LICENSE_MARKERS = (
    "Copyright (c) 2026 YurLaps contributors.",
    "Permission is granted",
    "THE SOFTWARE IS PROVIDED \"AS IS\"",
)

REQUIRED_BINARIES = (
    "YurLapsDecoder.exe",
    "rtlsdr.dll",
    "libusb-1.0.dll",
    "libzmq.dll",
    "libsodium-26.dll",
    "libgcc_s_seh-1.dll",
    "libstdc++-6.dll",
    "libwinpthread-1.dll",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fail(message: str) -> None:
    raise SystemExit(f"GAGAL lisensi decoder: {message}")


def verify_license_tree(base: Path) -> None:
    """Periksa LICENSE, NOTICES.txt, licenses/ pada ``base`` (decoder/)."""
    license_file = base / "LICENSE"
    notices_file = base / "NOTICES.txt"
    licenses_dir = base / "licenses"
    if not license_file.is_file():
        _fail(f"{license_file} tidak ada")
    license_text = license_file.read_text(encoding="utf-8", errors="replace")
    for marker in DECODER_LICENSE_MARKERS:
        if marker not in license_text:
            _fail(f"{license_file} tidak memuat penanda lisensi: {marker!r}")
    if not notices_file.is_file():
        _fail(f"{notices_file} tidak ada")
    notices_text = notices_file.read_text(encoding="utf-8", errors="replace")
    for marker in NOTICE_MARKERS:
        if marker not in notices_text:
            _fail(f"{notices_file} tidak memuat: {marker!r}")
    if not licenses_dir.is_dir():
        _fail(f"{licenses_dir} tidak ada")
    for name in LICENSE_FILES:
        path = licenses_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            _fail(f"berkas lisensi wajib hilang/kosong: licenses/{name}")
    for name, marker in LICENSE_MARKERS.items():
        text = (licenses_dir / name).read_text(
            encoding="utf-8", errors="replace")
        if marker not in text:
            _fail(f"licenses/{name} tidak memuat penanda lisensi: {marker!r}")
    for name, expected in ARCHIVE_SHA256.items():
        actual = sha256_file(licenses_dir / name)
        if actual != expected:
            _fail(f"SHA-256 licenses/{name} tidak cocok: {actual} != {expected}")
    commit = (licenses_dir / "librtlsdr-COMMIT.txt").read_text(
        encoding="utf-8", errors="replace")
    if "81c394da3c97542734d16899d8b34c2fb62d76ba" not in commit:
        _fail("licenses/librtlsdr-COMMIT.txt tidak memuat commit librtlsdr")


def copy_license_tree(src_base: Path, vendor: Path) -> list[str]:
    """Salin LICENSE, NOTICES.txt, licenses/* ke ``vendor``."""
    vendor.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in ("LICENSE", "NOTICES.txt"):
        src = src_base / name
        shutil.copyfile(src, vendor / name)
        copied.append(name)
    dest_licenses = vendor / "licenses"
    if dest_licenses.exists():
        shutil.rmtree(dest_licenses)
    dest_licenses.mkdir(parents=True, exist_ok=True)
    for src in sorted((src_base / "licenses").iterdir()):
        if not src.is_file() or src.name.startswith("."):
            continue
        shutil.copyfile(src, dest_licenses / src.name)
        copied.append(f"licenses/{src.name}")
    return copied


def verify_vendor(vendor: Path, *, require_binaries: bool = True) -> None:
    """Periksa folder vendor/decoder setelah penyalinan/bundling."""
    if not vendor.is_dir():
        _fail(f"folder tujuan tidak ada: {vendor}")
    verify_license_tree(vendor)
    src = DECODER_DIR
    for name in ("LICENSE", "NOTICES.txt"):
        left = (src / name).read_bytes()
        right = (vendor / name).read_bytes()
        if left != right:
            _fail(f"{vendor / name} berbeda dari decoder/{name}")
    for name in LICENSE_FILES:
        left = sha256_file(src / "licenses" / name)
        right = sha256_file(vendor / "licenses" / name)
        if left != right:
            _fail(f"{vendor / 'licenses' / name} berbeda dari decoder/licenses/{name}")
    if require_binaries:
        missing = [name for name in REQUIRED_BINARIES
                   if not (vendor / name).is_file()]
        if missing:
            _fail(f"biner decoder tidak ada di {vendor}: {', '.join(missing)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vendor", type=Path, default=DEFAULT_VENDOR,
                        help="folder vendor/decoder tujuan (default: vendor/decoder)")
    parser.add_argument("--verify-only", action="store_true",
                        help="hanya verifikasi folder vendor, tanpa menyalin")
    parser.add_argument("--check-source", action="store_true",
                        help="hanya verifikasi pohon lisensi decoder/ di repo")
    args = parser.parse_args(argv)

    verify_license_tree(DECODER_DIR)
    if args.check_source:
        print(f"ok: lisensi & sumber decoder lengkap di {DECODER_DIR}")
        return 0
    vendor = args.vendor if args.vendor.is_absolute() else (ROOT / args.vendor)
    if not args.verify_only:
        vendor.mkdir(parents=True, exist_ok=True)
        copied = copy_license_tree(DECODER_DIR, vendor)
        verify_vendor(vendor, require_binaries=True)
        print(f"ok: {len(copied)} berkas lisensi/sumber decoder disalin ke {vendor}")
        return 0
    verify_vendor(vendor, require_binaries=True)
    print(f"ok: lisensi/sumber/biner decoder terverifikasi di {vendor}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
