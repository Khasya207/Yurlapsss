# Sumber dan lisensi komponen biner decoder

Berkas di folder ini disertakan bersama `YurLapsDecoder.exe` dan DLL-nya.
Biner Windows diambil dari release `decoder-v0.2.1` milik
`Khasya207/Yurlaps-Decoder`; repo aplikasi ini tidak menyimpan DLL/EXE hasil
build. Saat build, `tools/siapkan_lisensi_decoder.py` menyalin `LICENSE`,
`NOTICES.txt`, dan folder `licenses/` ini ke `vendor/decoder/`, lalu
PyInstaller membundelnya ke mesin aplikasi.

## Komponen

| Berkas biner | Komponen | Versi | Lisensi | Berkas lisensi | Sumber |
|---|---|---|---|---|---|
| `YurLapsDecoder.exe` | YurLapsDecoder (proyek YurLaps) | 0.2.1 | MIT | `../LICENSE` | https://github.com/Khasya207/Yurlaps-Decoder (tag `decoder-v0.2.1`, commit `8c2d4cb822420f972a61d3b0a06885707c2aa2da`); salinan rujukan di `decoder/native/` |
| `rtlsdr.dll` | librtlsdr, fork RTL-SDR Blog (dukungan Blog V4) | commit `81c394da3c97542734d16899d8b34c2fb62d76ba` | GPL-2.0-or-later | `librtlsdr-COPYING.txt`, `GPL-3.0.txt` | https://github.com/rtlsdrblog/rtl-sdr-blog — arsip `librtlsdr-source.tar.gz` |
| `libusb-1.0.dll` | libusb | 1.0.30 | LGPL-2.1-or-later | `libusb-COPYING.txt` | https://github.com/libusb/libusb/tree/v1.0.30 — arsip `libusb-1.0.30-source.tar.gz` |
| `libzmq.dll` | ZeroMQ / libzmq | 4.3.5 | MPL-2.0 | `libzmq-LICENSE.txt` | https://github.com/zeromq/libzmq/tree/v4.3.5 — arsip `libzmq-4.3.5-source.tar.gz` |
| `libsodium-26.dll` | libsodium | 1.0.22 | ISC | `libsodium-LICENSE.txt` | https://github.com/jedisct1/libsodium/tree/1.0.22-RELEASE |
| `libgcc_s_seh-1.dll`, `libstdc++-6.dll` | runtime GCC (MSYS2 UCRT64) | GCC 16.2.0 | GPL-3.0-or-later dengan GCC Runtime Library Exception | `GPL-3.0.txt`, `GCC-RUNTIME-LIBRARY-EXCEPTION.txt` | https://github.com/gcc-mirror/gcc dan paket MSYS2 UCRT64 |
| `libwinpthread-1.dll` | winpthreads (mingw-w64) | MSYS2 UCRT64 | MIT/ZPL sesuai `COPYING` | `winpthreads-COPYING.txt`, `mingw-w64-COPYING.txt` | https://github.com/mingw-w64/mingw-w64 |

Catatan versi: string versi pada DLL (`strings`) menunjukkan libsodium
1.0.22, libusb 1.0.30, libzmq 4.3.5, dan runtime GCC/MSYS2 16.2.0; nama berkas
mengikuti isi release decoder `decoder-v0.2.1` (`rtlsdr.dll`,
`libusb-1.0.dll`, `libzmq.dll`, `libsodium-26.dll`, `libgcc_s_seh-1.dll`,
`libstdc++-6.dll`, `libwinpthread-1.dll`).

## Arsip source terpin

| Arsip | SHA-256 |
|---|---|
| `librtlsdr-source.tar.gz` | `bd3552b61b917727980a6556a5d5ac23737225f98e87f5b4053fc33278c067d5` |
| `libusb-1.0.30-source.tar.gz` | `2ae28adb0bb9558c86135c4e1c11b320b0805461e207a64a6e520a114094bf07` |
| `libzmq-4.3.5-source.tar.gz` | `6c972d1e6a91a0ecd79c3236f04cf0126f2f4dfbbad407d72b4606a7ba93f9c6` |

Arsip source `librtlsdr`, `libusb`, dan `libzmq` cukup untuk memenuhi
kewajiban penyediaan source GPL/LGPL/MPL atas pustaka yang dibundel. Untuk
libsodium (ISC) dan komponen runtime mingw-w64/GCC, teks lisensi dicantumkan
dan tautan source resmi tersedia di tabel di atas.

## Memeriksa ulang

```sh
shasum -a 256 decoder/licenses/*.tar.gz
python tools/siapkan_lisensi_decoder.py
```

`tools/siapkan_lisensi_decoder.py` menolak arsip yang SHA-256-nya tidak cocok
dan memeriksa semua berkas lisensi wajib sebelum menyalinnya ke
`vendor/decoder/`.
