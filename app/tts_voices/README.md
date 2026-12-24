# Aset Kokoro bawaan (English-only)

YurLaps memakai [Kokoro ONNX](https://github.com/thewh1teagle/kokoro-onnx)
sebagai mesin TTS lokal dan offline. Hanya bahasa Inggris (`en-US`) yang
didukung. Letakkan dua file berikut di folder ini agar ikut tersalin ke folder
data pengguna (`tts/kokoro/`) saat aplikasi mulai; salinan tidak pernah menimpa
file pengguna yang sudah ada:

| File | Ukuran perkiraan | Sumber |
|---|---|---|
| `kokoro-v1.0.int8.onnx` | ± 90 MB | [Kokoro-82M v1.0 ONNX (quantized int8)](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) |
| `voices-v1.0.bin` | ± 27 MB | [Voice pack Kokoro v1.0](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) |

File model/voice tidak disimpan di repositori ini. Untuk pengembangan, unduh
keduanya ke folder ini atau arahkan variabel lingkungan berikut:

- `YURLAPS_TTS_BUNDLED` — folder sumber aset bawaan.
- `YURLAPS_TTS_ASSETS` — folder aset Kokoro pengguna (default `tts/kokoro/` di
  folder data aplikasi).
- `YURLAPS_TTS_CACHE` — folder cache WAV (default `tts/cache/`).

## Dependensi Python

- Paket `kokoro_onnx` (butuh Python 3.10 atau lebih baru).
- `kokoro_onnx` bergantung pada `phonemizer`/eSpeak NG (GPLv3+) untuk
  konversi teks ke fonem. Tinjau kewajiban lisensinya sebelum mendistribusikan
  aplikasi secara komersial/tertutup.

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
