# Aset Kokoro bawaan (English-only)

YurLaps memakai [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx)
sebagai mesin TTS lokal dan offline. Hanya bahasa Inggris (`en-US`) yang
didukung. Dua file model/voice tidak disimpan di repositori ini karena
ukurannya besar; build Windows mengunduh dan memverifikasinya lebih dulu.

## Pin rilis dan integritas

Sumber: [Kokoro-82M v1.0 ONNX — rilis `model-files-v1.0`](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0).

| File | Ukuran (byte) | SHA-256 |
|---|---:|---|
| `kokoro-v1.0.int8.onnx` | `92361271` | `6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb` |
| `voices-v1.0.bin` | `28214398` | `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d` |

URL unduhan:

- `https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx`
- `https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin`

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
dengan exit code nonzero bila ukuran/hash tidak cocok. File `.onnx`, `.bin`,
dan `.part` sudah diabaikan oleh `.gitignore`; jangan commit aset model.

## Build Windows

`.github/workflows/build-windows.yml` menjalankan
`python tools/fetch_tts_assets.py` sebelum PyInstaller, memeriksa bahwa aset,
DLL eSpeak NG, runtime ONNX Runtime, dan metadata paket ikut terbundel ke
`YurLapsEngine.exe`, lalu menjalankan `python tools/smoke_kokoro.py` untuk
menguji sintesis Kokoro nyata di mesin hasil build.

Paket Python dipin di `requirements.txt` dengan penanda platform Windows:
`kokoro-onnx==0.7.0`, `onnxruntime==1.32.0`, `numpy==2.5.5`,
`phonemizer==3.6.0`, `espeakng-loader==0.2.4`, dan dependensi transitifnya.

## Lokasi saat aplikasi berjalan

Saat aplikasi mulai, aset bawaan disalin ke folder data pengguna (`tts/kokoro/`)
tanpa menimpa file pengguna yang sudah ada. Untuk pengembangan, variabel
lingkungan berikut tersedia:

- `YURLAPS_TTS_BUNDLED` — folder sumber aset bawaan.
- `YURLAPS_TTS_ASSETS` — folder aset Kokoro pengguna (default `tts/kokoro/` di
  folder data aplikasi).
- `YURLAPS_TTS_CACHE` — folder cache WAV (default `tts/cache/`).

## Lisensi dan atribusi

- Model/voice Kokoro berasal dari proyek Kokoro-82M / `kokoro-onnx`; tinjau
  lisensi upstream sebelum mendistribusikan ulang.
- `kokoro-onnx` memakai `phonemizer` dan eSpeak NG (GPLv3+) untuk konversi teks
  ke fonem. `espeakng-loader` membundel `espeak-ng.dll` beserta data bahasanya.
- Tinjau kewajiban lisensi tersebut sebelum mendistribusikan aplikasi secara
  komersial/tertutup.

## Voice bawaan

Katalog voice ada di `app/tts.py`:

| ID | Nama | Gender | Default |
|---|---|---|---|
| `af_heart` | Heart | female | ya |
| `af_bella` | Bella | female | |
| `am_michael` | Michael | male | |
| `am_adam` | Adam | male | |
| `bf_emma` | Emma | female | |
| `bm_george` | George | male | |

Jika modul `kokoro_onnx` belum terpasang, file model/voice belum tersedia,
atau sintesis gagal, UI menampilkan status dan memakai suara browser berbahasa
Inggris sebagai cadangan terakhir. Tidak ada teks atau suara yang dikirim ke
internet.
