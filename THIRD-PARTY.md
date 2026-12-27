# Komponen pihak ketiga dan lisensi

YurLaps memakai decoder native sendiri (sumber rujukan di `decoder/native/`)
dan tidak membundel biner pihak lain. Dukungan AMB / RC Hourglass ditulis
ulang di decoder itu dari fakta protokol yang publik; tidak ada sumber atau
berkas lisensi OpenStint maupun RC Hourglass yang disalin.

| Komponen | Sumber | Lisensi | Penggunaan |
|---|---|---|---|
| **YurLapsDecoder YLP-1** | `decoder/native/`, biner dari release `Khasya207/Yurlaps-Decoder` | MIT proyek YurLaps | Decoder protokol YLP-1 dan AMB/RC3, dipanggil sebagai proses terpisah. |
| **librtlsdr** (fork RTL-SDR Blog, dukungan Blog V4) | https://github.com/rtlsdrblog/rtl-sdr-blog | GPL-2.0-or-later | Backend dongle RTL-SDR yang ditautkan ke decoder. |
| **libusb** | https://libusb.info/ | LGPL-2.1-or-later | Akses USB RTL-SDR. |
| **ZeroMQ / libzmq** | https://zeromq.org/ | MPL-2.0 | Kanal data decoder ke engine pada `tcp://127.0.0.1:5556`. |
| **Zadig** (opsional) | https://github.com/pbatard/libwdi | GPL-3.0 | Alat GUI manual untuk memasang driver WinUSB, hanya dibundel bila `tools/fetch_vendor.py` dijalankan. |
| **wdi-simple / libwdi** | https://github.com/pbatard/libwdi | LGPL-3.0 | CLI pemasang driver WinUSB. Dibangun CI dari libwdi v1.5.1 dan dibundel sebagai `vendor/win/wdi-simple.exe`. |
| **Supertonic 3 SDK Python (`supertonic`)** | https://github.com/supertone-inc/supertonic-py (paket `supertonic==1.3.1`) | MIT | Runtime TTS lokal dan offline untuk pengumuman Indonesia (`id-ID`) dan Inggris (`en-US`). Dipin di `requirements.txt` untuk Windows Python ≥3.12; menarik `onnxruntime`, `numpy`, `soundfile`, dan `huggingface-hub`. |
| **Model dan voice Supertonic 3** | https://huggingface.co/Supertone/supertonic-3 (revisi `724fb5abbf5502583fb520898d45929e62f02c0b`) | BigScience Open RAIL-M | 17 berkas aset: `LICENSE`, enam berkas di `onnx/` (empat model ONNX, `tts.json`, `unicode_indexer.json`), dan sepuluh `voice_styles/*.json` untuk suara `F1`–`F5`/`M1`–`M5`. Tidak disimpan di repo; diunduh dan diverifikasi ukuran + SHA-256 oleh `tools/fetch_tts_assets.py` sebelum PyInstaller. |
| **ONNX Runtime** | https://onnxruntime.ai/ dan https://github.com/microsoft/onnxruntime (paket `onnxruntime==1.32.0`) | MIT | Eksekusi model ONNX Supertonic 3 di build Windows. |
| **NumPy** | https://numpy.org (paket `numpy==2.5.5`) | BSD-3-Clause | Array sampel audio untuk runtime Supertonic. |
| **python-soundfile (`soundfile`)** | https://github.com/bastibe/python-soundfile (paket `soundfile==0.14.0`) | BSD-3-Clause | Dependensi audio runtime Supertonic yang dipin di build Windows. |
| **Hugging Face Hub (`huggingface-hub`)** | https://github.com/huggingface/huggingface_hub (paket `huggingface-hub==2.8.0`) | Apache-2.0 | Dependensi runtime Supertonic; aplikasi memuat aset lokal (`model_dir`, `auto_download=False`) sehingga tidak mengunduh model saat berjalan. |

## Pemberitahuan distribusi

Aset Supertonic 3 tidak dibundel di repositori ini. Build Windows mengunduh
17 berkas yang dipin ke revisi Hugging Face di atas ke `app/tts_voices/` lalu
membundelnya ke `YurLapsEngine.exe`. Paket rilis yang membawa aset tersebut
wajib menyertakan berkas `LICENSE` (BigScience Open RAIL-M) yang ikut diunduh
dan mematuhi batasan penggunaan lisensi model tersebut. Paket Python
`supertonic` memakai lisensi MIT; lisensi `onnxruntime`, `numpy`, `soundfile`,
`huggingface-hub`, dan dependensi transitif yang dipin di `requirements.txt`
tercantum pada tabel di atas atau dokumentasi paketnya, dan harus ditinjau
ulang terhadap versi yang dipin sebelum distribusi komersial/tertutup. Tanpa
runtime atau aset tersebut, UI hanya memakai fallback suara browser dengan
locale yang sama (`id-ID`/`en-US`).

Workflow Windows mengunduh `YurLapsDecoder.exe` dari release decoder yang dipin
(`DECODER_RELEASE_TAG`) dan membawa `librtlsdr.dll` dari fork RTL-SDR Blog. Karena librtlsdr adalah GPL,
paket rilis yang membawa DLL itu harus menyediakan teks lisensi dan akses ke
sumber sesuai GPL. Pemberitahuan paket ada di `decoder/NOTICES.txt`; workflow
juga menyalinnya ke artifact decoder.

Sumber native YurLaps dan draft protokol tersedia di repo ini. Aplikasi dan
kode YurLaps lainnya memakai lisensi yang tercantum di `LICENSE`.

Paket Windows juga membawa `wdi-simple.exe`, contoh CLI resmi dari libwdi
v1.5.1 (LGPL-3.0), yang dibangun oleh `tools/build_wdi_simple.ps1` tanpa
modifikasi. Teks LGPL disertakan di `vendor/win/LICENSE-libwdi.txt` dan asal
build dicatat di `vendor/win/WDI-SIMPLE-SOURCE.txt`. Kode sumber tersedia di
https://github.com/pbatard/libwdi/tree/v1.5.1. `wdi-simple` berdiri sendiri
(tidak ditautkan ke kode YurLaps), sehingga pengguna dapat menggantinya dengan
hasil build sendiri.

Zadig hanya dibundel bila `tools/fetch_vendor.py` dijalankan. Karena
Zadig adalah aplikasi GPL-3.0, paket yang membawanya juga menyertakan
`vendor/win/LICENSE-zadig.txt` dan `vendor/win/ZADIG-SOURCE.txt`.
