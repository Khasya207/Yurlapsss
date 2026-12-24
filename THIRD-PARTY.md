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
| **Piper voice `id_ID-news_tts-medium`** | https://huggingface.co/rhasspy/piper-voices/tree/main/id/id_ID/news_tts/medium | CC BY-NC-SA 4.0 (non-komersial) | Voice TTS Indonesia bawaan di `app/tts_voices/`; atribusi & model card ikut disertakan. |
| **Piper voice `en_US-lessac-medium`** | https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium | Lisensi dataset Lessac Blizzard 2013 | Voice TTS Inggris AS bawaan di `app/tts_voices/`; atribusi & model card ikut disertakan. |

## Pemberitahuan distribusi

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
