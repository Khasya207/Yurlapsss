# Komponen pihak ketiga dan lisensi

YurLaps membangun decoder native dari `decoder/native/` dan tidak membundel
biner OpenStint atau RC Hourglass.

| Komponen | Sumber | Lisensi | Penggunaan |
|---|---|---|---|
| **YurLapsDecoder YLP-1** | `decoder/native/` | MIT proyek YurLaps | Decoder protokol transponder YurLaps, dipanggil sebagai proses terpisah. |
| **librtlsdr** (fork RTL-SDR Blog, dukungan Blog V4) | https://github.com/rtlsdrblog/rtl-sdr-blog | GPL-2.0-or-later | Backend dongle RTL-SDR yang ditautkan ke decoder. |
| **libusb** | https://libusb.info/ | LGPL-2.1-or-later | Akses USB RTL-SDR. |
| **ZeroMQ / libzmq** | https://zeromq.org/ | MPL-2.0 | Kanal data decoder ke engine pada `tcp://127.0.0.1:5556`. |
| **Zadig** (opsional) | https://github.com/pbatard/libwdi | GPL-3.0 | Alat GUI manual untuk memasang driver WinUSB, hanya dibundel bila `tools/fetch_vendor.py` dijalankan. |
| **wdi-simple / libwdi** | https://github.com/pbatard/libwdi | LGPL-3.0 | CLI pemasang driver WinUSB. Dibangun CI dari libwdi v1.5.1 dan dibundel sebagai `vendor/win/wdi-simple.exe`. |

## Pemberitahuan distribusi

Workflow Windows membangun `YurLapsDecoder.exe` dari `decoder/native/` dan
membawa `librtlsdr.dll` dari fork RTL-SDR Blog. Karena librtlsdr adalah GPL,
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
