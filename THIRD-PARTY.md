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
| **Kokoro ONNX (`kokoro_onnx`)** | https://github.com/thewh1teagle/kokoro-onnx | MIT | Runtime TTS lokal opsional (Python ≥3.10,<3.14). Tidak diunduh otomatis dan tidak tercantum di `requirements.txt`; menarik dependensi `onnxruntime`, `espeakng-loader`, `phonemizer`, dan `numpy`. |
| **Kokoro-82M v1.0 (model + voice pack)** | https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0 | Apache-2.0 (Kokoro-82M) | Berkas `kokoro-v1.0.int8.onnx` dan `voices-v1.0.bin` tidak disimpan di repo; operator atau paket distribusi menyediakannya terpisah di `app/tts_voices/` atau `YURLAPS_TTS_BUNDLED`. Hanya voice Inggris (`en-US`). |
| **phonemizer / eSpeak NG** | https://github.com/bootphon/phonemizer dan https://github.com/espeak-ng/espeak-ng | GPL-3.0 / GPL-3.0 | Dependensi transitif `kokoro_onnx` untuk konversi teks ke fonem. Tidak disalin ke repo; distribusi biner yang membawanya wajib memenuhi kewajiban GPL dan ditinjau sebelum rilis komersial. |

## Pemberitahuan distribusi

Aset TTS Kokoro tidak dibundel di repositori ini. Bila runtime `kokoro_onnx`
dan aset model/voice disertakan dalam paket rilis, pemelihara harus memeriksa
ulang lisensi versi yang diunduh (termasuk lisensi `Kokoro-82M`, `phonemizer`,
eSpeak NG, `onnxruntime`, `espeakng-loader`, dan `numpy`) serta memenuhi
kewajiban GPL-3.0 dari `phonemizer`/eSpeak NG sebelum distribusi komersial
tertutup. Tanpa runtime tersebut, YurLaps memakai suara browser berbahasa
Inggris sebagai cadangan.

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
