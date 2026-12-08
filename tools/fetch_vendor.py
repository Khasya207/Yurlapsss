"""Unduh komponen pihak ketiga ke folder `vendor/` (dipakai saat build).

Yang diunduh:

1. **Zadig** (aplikasi GUI pihak ketiga, GPL-3.0) ke `vendor/win/`.
   Dipakai YurLaps hanya sebagai *fallback* manual bila `wdi-simple.exe`
   tidak tersedia. Diunduh dari rilis resmi GitHub pbatard/libwdi, tidak
   dimodifikasi. Teks GPL dan asal berkas ikut ditulis.

`wdi-simple.exe` (LGPL-3.0) tidak diunduh di sini karena tidak tersedia sebagai
aset rilis; berkas itu dibangun CI lewat `tools/build_wdi_simple.ps1` dari
libwdi v1.5.1 dan dibundel bersama aplikasi.

Contoh:

    python tools/fetch_vendor.py                # zadig
    python tools/fetch_vendor.py --zadig        # zadig
    python tools/fetch_vendor.py --if-windows   # lewati kalau bukan Windows

Semua kegagalan bersifat *non-fatal*: aplikasi tetap bisa dibangun dan tetap
jalan (hanya tanpa driver-installer bawaan).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

try:                     # konsol Windows (cp1252) tidak bisa cetak karakter khusus
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"

# Dipin supaya teks lisensi dan provenance cocok dengan biner yang diunduh.
LIBWDI_TAG = "v1.5.1"
ZADIG_API = f"https://api.github.com/repos/pbatard/libwdi/releases/tags/{LIBWDI_TAG}"
ZADIG_ASSET = "zadig"


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "YurLaps-build"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def _download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "YurLaps-build"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as fh:
        shutil.copyfileobj(r, fh)
    return dest


def _write_zadig_notices(version: str) -> None:
    """Tulis teks GPL-3.0 dan asal Zadig; jangan pakai nama lisensi libwdi."""
    out_dir = VENDOR / "win"
    out_dir.mkdir(parents=True, exist_ok=True)
    license_path = out_dir / "LICENSE-zadig.txt"
    if not license_path.is_file():
        tmp = out_dir / "LICENSE-zadig.txt.part"
        try:
            _download(
                f"https://raw.githubusercontent.com/pbatard/libwdi/{version}/COPYING",
                tmp)
            tmp.replace(license_path)
        except Exception as exc:
            print(f"  ! teks lisensi Zadig gagal diunduh: {exc}")
    provenance = (
        "Zadig — aplikasi GUI pemasang driver USB dari proyek libwdi\n"
        "Sumber: https://github.com/pbatard/libwdi\n"
        f"Tag: {version}\n"
        "Lisensi: GPL-3.0 (lihat LICENSE-zadig.txt)\n"
        "Berkas tidak dimodifikasi; diunduh dari aset rilis resmi GitHub.\n"
        "Library libwdi memakai LGPL-3.0, tetapi aplikasi Zadig memakai GPL-3.0.\n"
    )
    (out_dir / "ZADIG-SOURCE.txt").write_text(provenance, encoding="utf-8")


def fetch_zadig() -> bool:
    out_dir = VENDOR / "win"
    target = out_dir / "zadig.exe"
    if target.is_file():
        _write_zadig_notices(LIBWDI_TAG)
        print(f"  zadig sudah ada: {target.relative_to(ROOT)}")
        return True
    try:
        rel = _get_json(ZADIG_API)
        asset = next((a for a in rel.get("assets", []) if ZADIG_ASSET in a["name"]), None)
        if not asset:
            print("  ! aset zadig tidak ditemukan di rilis libwdi")
            return False
        tmp = out_dir / "zadig-download.exe"
        _download(asset["browser_download_url"], tmp)
        tmp.replace(target)
        print(f"  + zadig {asset['name']} -> {target.relative_to(ROOT)} "
              f"({asset['size'] // 1024 // 1024} MB)")
        _write_zadig_notices(rel.get("tag_name") or LIBWDI_TAG)
        return True
    except Exception as exc:
        print(f"  ! gagal mengunduh zadig: {exc}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zadig", action="store_true")
    ap.add_argument("--if-windows", action="store_true",
                    help="hanya jalankan bila platform Windows (untuk CI)")
    args = ap.parse_args()

    if args.if_windows and os.name != "nt":
        print("Lewati: bukan Windows")
        return 0

    print("Menyiapkan komponen pihak ketiga di vendor/ ...")
    ok = fetch_zadig()
    print("Selesai." if ok else "Selesai dengan peringatan (aplikasi tetap bisa dibangun).")
    return 0          # selalu 0: build tidak boleh gagal karena ini


if __name__ == "__main__":
    sys.exit(main())
