# Aset Supertonic 3 bawaan (Indonesia + Inggris)

YurLaps memakai [Supertonic 3](https://huggingface.co/Supertone/supertonic-3)
sebagai mesin TTS lokal dan offline melalui paket Python resmi
`supertonic==1.3.1`. Dua bahasa didukung: Indonesia (`id-ID`) dan Inggris
(`en-US`), dengan 4 suara bawaan (`F1`–`F2` wanita dan `M1`–`M2` pria).
Sebelas berkas model/voice tidak disimpan di repositori ini karena ukurannya
besar (± 400 MB); build Windows mengunduh dan memverifikasinya lebih dulu,
lalu merender bank pengumuman pra-render.

## Pin rilis dan integritas

Sumber: [Supertone/supertonic-3 — revisi
`724fb5abbf5502583fb520898d45929e62f02c0b`](https://huggingface.co/Supertone/supertonic-3/tree/724fb5abbf5502583fb520898d45929e62f02c0b).

URL unduhan:

`https://huggingface.co/Supertone/supertonic-3/resolve/724fb5abbf5502583fb520898d45929e62f02c0b/<berkas>`

| File | Ukuran (byte) | SHA-256 |
|---|---:|---|
| `LICENSE` | `15007` | `0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f` |
| `onnx/duration_predictor.onnx` | `3700147` | `c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db` |
| `onnx/text_encoder.onnx` | `36416150` | `c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff` |
| `onnx/tts.json` | `8253` | `42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09` |
| `onnx/unicode_indexer.json` | `277676` | `9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f` |
| `onnx/vector_estimator.onnx` | `256534781` | `883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c` |
| `onnx/vocoder.onnx` | `101424195` | `085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba` |
| `voice_styles/F1.json` | `292046` | `bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2` |
| `voice_styles/F2.json` | `292423` | `7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6` |
| `voice_styles/M1.json` | `291748` | `e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b` |
| `voice_styles/M2.json` | `292055` | `b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50` |

## Mengunduh dan memverifikasi

```bash
# Unduh yang belum ada / belum cocok, verifikasi SHA-256 dan ukuran.
python tools/fetch_tts_assets.py

# Hanya periksa file yang sudah ada (tanpa jaringan).
python tools/fetch_tts_assets.py --verify-only

# Paksa unduh ulang.
python tools/fetch_tts_assets.py --force
```

Skrip menulis ke `app/tts_voices/`, memakai file sementara `.part`, dan gagal
dengan exit code nonzero bila ukuran/hash tidak cocok. `LICENSE`, folder
`onnx/`, folder `voice_styles/`, dan berkas `.part` sudah diabaikan oleh
`.gitignore`; jangan commit aset model.

## Build Windows

`.github/workflows/build-windows.yml` menjalankan
`python tools/fetch_tts_assets.py` lalu `python tools/build_tts_bank.py`
sebelum PyInstaller, memeriksa bahwa ke-11 aset, bank pengumuman, runtime ONNX
Runtime, dan metadata paket ikut terbundel ke `YurLapsEngine.exe`, lalu
menjalankan `python tools/smoke_supertonic.py` untuk menguji sintesis
Supertonic nyata (Indonesia `M1` dan Inggris `F1`) serta `/api/tts/assemble`
di mesin hasil build.

Paket Python dipin di `requirements.txt` dengan penanda platform Windows:
`supertonic==1.3.1`, `onnxruntime==1.21.1`, `numpy==2.5.5`,
`soundfile==0.14.0`, `huggingface-hub==2.8.0`, dan dependensi transitifnya.

`onnxruntime` dipin ke `1.21.1`, rilis terakhir sebelum auto-EP 1.22
memperkenalkan device discovery Windows (SETUPAPI/DXGI). Pin `1.32.0` sempat
dicurigai sebagai penyebab timeout di runner CI Windows tanpa layar, tetapi
trace bertahap dan dump stack menunjukkan penyebab sebenarnya adalah deadlock
loader lock Windows: thread `stdin-watch` mode `--electron` menahan kunci fd 0
UCRT lewat `sys.stdin.readline()` yang blocking pada pipa stdin induk, sementara
DLL OpenBLAS/libgfortran bawaan `numpy` memanggil `fstat(0)` saat inisialisasi
di dalam loader lock ketika `import numpy` pertama dijalankan dari thread HTTP.
Di Windows, `app/main.py` kini memakai duplikat fd 0 untuk `stdin-watch` dan
mengarahkan fd 0 asli ke NUL sehingga kunci fd 0 tidak pernah ditahan. Pin
`1.21.1` tetap dipakai karena mendukung model Supertonic 3 (opset ONNX 19) dan
sudah diuji bersama stack ini.

## Lokasi saat aplikasi berjalan

Aset dibaca langsung dari folder bawaan (`app/tts_voices/` di repo atau di
dalam bundel PyInstaller); aplikasi tidak menyalin ± 400 MB ke folder data
pengguna. Untuk pengembangan, variabel lingkungan berikut tersedia:

- `YURLAPS_TTS_ASSETS` — folder aset Supertonic pengguna (prioritas pertama).
- `YURLAPS_TTS_BUNDLED` — folder sumber aset bawaan pengganti.
- `YURLAPS_TTS_DIR` — folder data TTS (default `tts/` di folder data
  aplikasi); aset cadangan di `tts/supertonic/`.
- `YURLAPS_TTS_CACHE` — folder cache WAV (default `tts/cache/`).
- `YURLAPS_TTS_WARMUP_SYNC` — isi `1` untuk menjalankan pemanasan bank TTS
  secara sinkron (default: thread latar belakang `tts-warmup`).
- `YURLAPS_TTS_TRACE` — isi `1` untuk menulis tahapan runtime TTS ke stderr
  (lingkungan, kandidat DLL, impor `numpy`/`onnxruntime`/`supertonic` secara
  bertahap, inisialisasi, sintesis, konversi WAV) dan membuang stack thread
  tiap 15 detik bila engine belum selesai; dipakai smoke test CI dan nonaktif
  secara default.

## Lisensi dan atribusi

- Paket Python `supertonic` memakai lisensi MIT.
- Berkas model dan suara Supertonic 3 (`Supertone/supertonic-3`) memakai
  lisensi **BigScience Open RAIL-M** beserta `LICENSE` yang diunduh bersama
  aset. Tinjau kewajiban dan batasan penggunaan lisensi tersebut sebelum
  mendistribusikan aplikasi secara komersial/tertutup.
- Atribusi lengkap ada di `THIRD-PARTY.md`.

## Suara bawaan

Katalog suara ada di `app/tts.py`. Pilihan suara tidak bergantung pada bahasa.

| ID | Nama (Indonesia) | Nama (Inggris) | Gender | Default |
|---|---|---|---|---|
| `F1` | Wanita 1 | Female 1 | female | |
| `F2` | Wanita 2 | Female 2 | female | |
| `M1` | Pria 1 | Male 1 | male | ya |
| `M2` | Pria 2 | Male 2 | male | |

Konfigurasi lama yang menyimpan `F3`–`F5` dimigrasikan ke `F1`, dan `M3`–`M5`
ke `M1`.

Jika modul `supertonic` belum terpasang, aset model/suara belum tersedia,
atau sintesis gagal, UI menampilkan status. Cadangan terakhir adalah suara
browser yang lokasinya persis sama (`id-ID` atau `en-US`, atau kode bahasa
polos `id`/`en`); jika tidak ada suara yang cocok, pengumuman dilewati tanpa
memakai suara beraksen lain (misalnya suara Inggris untuk teks Indonesia).
Tidak ada teks atau suara yang dikirim ke internet.

## Bank pengumuman pra-render

Kalimat pengumuman tetap, kata bilangan, dan angka countdown dirender sekali
ke bank berversi dan dipakai ulang; hanya nama pembalap yang disintesis saat
pertama dipakai lalu disimpan di cache. Semua klip bank dirender pada
kecepatan normal (`1.0`); kecepatan bicara `tts_rate` (0.7–1.0) diterapkan
saat pemutaran dengan nada tetap terjaga dan tidak pernah menjadi bagian dari
kunci bank/cache.

- Versi bank: `bank_version()` = `supertonic-3-<sha256(model|revisi HF|bank-v1)[:12]>`
  sehingga bank otomatis tidak dipakai lagi bila model, revisi aset, atau
  format bank berubah.
- Lokasi: `bank/<versi>/<bahasa>/<suara>/phrase/<kunci>.wav`,
  `word/<token>.wav`, dan `countdown/<n>.wav`.
- Bank bawaan berada di `app/tts_voices/bank/` dan ikut dibundel ke
  `YurLapsEngine.exe`; bank runtime (hasil sintesis malas bila ada klip yang
  belum tersedia) ditulis ke folder data aplikasi `bank/<versi>/...`.
- Pencarian membaca bank bawaan lebih dulu, lalu bank runtime.
- Render bank bawaan untuk 8 paket (2 bahasa × 4 suara):

```bash
python tools/build_tts_bank.py
python tools/build_tts_bank.py --verify-only
python tools/build_tts_bank.py --language id-ID --voice M1 --force
```

Saat aplikasi mulai, `tts.warmup()` memuat mesin dan melengkapi bank untuk
bahasa/suara terpilih di thread latar belakang `tts-warmup` tanpa memblokir
jalannya race. Bank bawaan untuk kedua bahasa dan keempat suara sudah lengkap
sehingga normalnya tidak ada klip yang perlu disintesis saat runtime.
