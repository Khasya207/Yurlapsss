# Komponen pihak ketiga dan lisensi

YurLaps memakai decoder native sendiri (sumber rujukan di `decoder/native/`,
lisensi MIT di `decoder/LICENSE`). Biner `YurLapsDecoder.exe` dari release
`Khasya207/Yurlaps-Decoder` membawa DLL pihak ketiga yang tercantum di bawah;
`THIRD-PARTY.md` ini dan `decoder/NOTICES.txt` mencatat komponen tersebut
beserta lisensi dan sumbernya.

Dukungan AMB / RC Hourglass ditulis ulang di decoder dari fakta protokol yang
publik; tidak ada sumber atau berkas lisensi OpenStint maupun RC Hourglass yang
disalin atau dibundel. Catatan provenance decoder ada di repo decoder
(`PROVENANCE.md`) dan `decoder/docs/RC3-AMB-NOTES.md`.

| Komponen | Berkas terpasang / sumber | Versi | Lisensi | Penggunaan |
|---|---|---|---|---|
| **YurLapsDecoder YLP-1** | `decoder/native/`; biner dari release `Khasya207/Yurlaps-Decoder` (`decoder-v0.2.1`), `decoder/LICENSE` | 0.2.1 | MIT proyek YurLaps | Decoder protokol YLP-1 dan AMB/RC3, dipanggil sebagai proses terpisah. |
| **librtlsdr** (fork RTL-SDR Blog, dukungan Blog V4) | `rtlsdr.dll`; https://github.com/rtlsdrblog/rtl-sdr-blog commit `81c394da3c97542734d16899d8b34c2fb62d76ba`; sumber di `decoder/licenses/librtlsdr-source.tar.gz` | commit `81c394da3c97542734d16899d8b34c2fb62d76ba` | GPL-2.0-or-later | Backend penerima USB pada decoder. |
| **libusb** | `libusb-1.0.dll`; https://libusb.info/ (tag `v1.0.30`); sumber di `decoder/licenses/libusb-1.0.30-source.tar.gz` | 1.0.30 | LGPL-2.1-or-later | Akses USB untuk librtlsdr. |
| **ZeroMQ / libzmq** | `libzmq.dll`; https://zeromq.org/ (tag `v4.3.5`); sumber di `decoder/licenses/libzmq-4.3.5-source.tar.gz` | 4.3.5 | MPL-2.0 | Kanal data decoder ke engine pada `tcp://127.0.0.1:5556`. |
| **libsodium** | `libsodium-26.dll`; https://libsodium.org/ (tag `1.0.22-RELEASE`); teks lisensi di `decoder/licenses/libsodium-LICENSE.txt` | 1.0.22 | ISC | Kriptografi yang dipakai libzmq. |
| **Runtime GCC (MSYS2 UCRT64)** | `libgcc_s_seh-1.dll`, `libstdc++-6.dll`; teks di `decoder/licenses/GPL-3.0.txt` dan `decoder/licenses/GCC-RUNTIME-LIBRARY-EXCEPTION.txt` | GCC 16.2.0 | GPL-3.0-or-later dengan GCC Runtime Library Exception | Runtime C/C++ yang dibutuhkan biner decoder. |
| **winpthreads (mingw-w64)** | `libwinpthread-1.dll`; teks di `decoder/licenses/winpthreads-COPYING.txt` dan `decoder/licenses/mingw-w64-COPYING.txt` | MSYS2 UCRT64 | MIT/ZPL (lihat `COPYING`) | Runtime thread yang dibutuhkan biner decoder. |
| **Zadig** (opsional) | https://github.com/pbatard/libwdi | v1.5.1 | GPL-3.0 | Alat GUI manual untuk memasang driver WinUSB, hanya dibundel bila `tools/fetch_vendor.py` dijalankan. |
| **wdi-simple / libwdi** | https://github.com/pbatard/libwdi (tag `v1.5.1`) | v1.5.1 | LGPL-3.0 | CLI pemasang driver WinUSB. Dibangun CI dari libwdi v1.5.1 dan dibundel sebagai `vendor/win/wdi-simple.exe`. |
| **Supertonic 3 SDK Python (`supertonic`)** | https://github.com/supertone-inc/supertonic-py (paket `supertonic==1.3.1`) | 1.3.1 | MIT | Runtime TTS lokal dan offline untuk pengumuman Indonesia (`id-ID`) dan Inggris (`en-US`). Dipin di `requirements.txt` untuk Windows Python ≥3.12; menarik `onnxruntime`, `numpy`, `soundfile`, dan `huggingface-hub`. |
| **Model dan voice Supertonic 3** | https://huggingface.co/Supertone/supertonic-3 (revisi `724fb5abbf5502583fb520898d45929e62f02c0b`) | revisi `724fb5abbf5502583fb520898d45929e62f02c0b` | BigScience Open RAIL-M | 11 berkas aset: `LICENSE`, enam berkas di `onnx/` (empat model ONNX, `tts.json`, `unicode_indexer.json`), dan empat `voice_styles/*.json` untuk suara `F1`/`F2`/`M1`/`M2`. Tidak disimpan di repo; diunduh dan diverifikasi ukuran + SHA-256 oleh `tools/fetch_tts_assets.py` sebelum PyInstaller; bank pengumuman pra-render dibangun dari aset ini oleh `tools/build_tts_bank.py`. |
| **ONNX Runtime** | https://onnxruntime.ai/ dan https://github.com/microsoft/onnxruntime (paket `onnxruntime==1.21.1`) | 1.21.1 | MIT | Eksekusi model ONNX Supertonic 3 di build Windows. |
| **NumPy** | https://numpy.org (paket `numpy==2.5.5`) | 2.5.5 | BSD-3-Clause | Array sampel audio untuk runtime Supertonic. |
| **python-soundfile (`soundfile`)** | https://github.com/bastibe/python-soundfile (paket `soundfile==0.14.0`) | 0.14.0 | BSD-3-Clause | Dependensi audio runtime Supertonic yang dipin di build Windows. |
| **Hugging Face Hub (`huggingface-hub`)** | https://github.com/huggingface/huggingface_hub (paket `huggingface-hub==2.8.0`) | 2.8.0 | Apache-2.0 | Dependensi runtime Supertonic; aplikasi memuat aset lokal (`model_dir`, `auto_download=False`) sehingga tidak mengunduh model saat berjalan. |
| **FFmpeg (build GPL BtbN)** | `ffmpeg.exe` dari arsip `ffmpeg-master-latest-win64-gpl.zip` (https://github.com/BtbN/FFmpeg-Builds/releases/tag/latest); dibundel di `resources/engine/ffmpeg/` bersama `LICENSE.txt` dan `SOURCE.txt`; diunduh `tools/fetch_ffmpeg.py` saat build | `master-latest` win64 GPL (SHA-256 dicatat di `SOURCE.txt` saat build) | GPL-3.0-or-later (teks lengkap dari `LICENSE.txt` arsip) | Eksekusi terpisah (subprocess) untuk me-mux stream video H.264 + audio AAC menjadi MP4 overlay; tidak ditautkan ke kode YurLaps. |

## Pemberitahuan distribusi

Aset Supertonic 3 tidak dibundel di repositori ini. Build Windows mengunduh
11 berkas yang dipin ke revisi Hugging Face di atas ke `app/tts_voices/`,
membangun bank pengumuman pra-render dengan `tools/build_tts_bank.py`, lalu
membundel aset dan bank tersebut ke `YurLapsEngine.exe`. Paket rilis yang
membawa aset tersebut wajib menyertakan berkas `LICENSE` (BigScience Open
RAIL-M) yang ikut diunduh dan mematuhi batasan penggunaan lisensi model
tersebut. Paket Python `supertonic` memakai lisensi MIT; lisensi `onnxruntime`,
`numpy`, `soundfile`, `huggingface-hub`, dan dependensi transitif yang dipin di
`requirements.txt` tercantum pada tabel di atas atau dokumentasi paketnya, dan
harus ditinjau ulang terhadap versi yang dipin sebelum distribusi
komersial/tertutup. Tanpa runtime atau aset tersebut, UI hanya memakai fallback
suara browser dengan locale yang persis sama (`id-ID`/`en-US`) dan melewati
pengumuman bila tidak ada suara yang cocok.

### FFmpeg untuk overlay MP4 (v2)

Ekspor video overlay MP4 memakai **FFmpeg** build GPL untuk Windows x64 dari
[BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds)
(`ffmpeg-master-latest-win64-gpl.zip`, rilis `latest`). Build Windows
menjalankan `tools/fetch_ffmpeg.py` setelah PyInstaller: skrip mengunduh arsip
tersebut, mengekstrak `ffmpeg.exe` dan `LICENSE.txt` tanpa modifikasi ke
`desktop/engine/ffmpeg/`, lalu menulis `SOURCE.txt` berisi URL arsip, nama
arsip, ukuran, dan SHA-256 `ffmpeg.exe` serta `LICENSE.txt`. Folder
`desktop/engine/` dibundel electron-builder ke
`resources/engine/ffmpeg/` di aplikasi terpasang.

FFmpeg dipanggil sebagai proses terpisah oleh `app/overlay.py` untuk me-mux
stream H.264 hasil render (WebCodecs) dan audio AAC opsional menjadi berkas
MP4 (`-c:v copy`, fallback `libx264`, `-movflags +faststart`). Biner tidak
ditautkan ke kode YurLaps dan tidak diubah; karena berlisensi GPL, teks
lisensi lengkap disertakan di `LICENSE.txt` pada folder yang sama, dan kode
sumber FFmpeg tersedia di https://ffmpeg.org/download.html serta resep build
di https://github.com/BtbN/FFmpeg-Builds. Pengguna dapat mengganti
`ffmpeg.exe` dengan build FFmpeg sendiri. Untuk pengembangan dari source,
lokasi FFmpeg dapat diarahkan lewat variabel lingkungan `YURLAPS_FFMPEG`.

### Decoder dan DLL pihak ketiga

Workflow Windows mengunduh `YurLapsDecoder.exe` beserta DLL-nya dari release
decoder yang dipin (`DECODER_RELEASE_TAG: decoder-v0.2.1`). Setelah artifact
diunduh, `tools/siapkan_lisensi_decoder.py` menyalin `decoder/LICENSE`,
`decoder/NOTICES.txt`, dan seluruh `decoder/licenses/` (teks lisensi lengkap
serta arsip source terpin) ke `vendor/decoder/`. Skrip yang sama memverifikasi
SHA-256 arsip `librtlsdr-source.tar.gz`, `libusb-1.0.30-source.tar.gz`, dan
`libzmq-4.3.5-source.tar.gz` sebelum dan sesudah PyInstaller, sehingga paket
yang dibundel selalu membawa teks lisensi dan sumber yang cocok.

Karena librtlsdr berlisensi GPL-2.0-or-later, distribusi `rtlsdr.dll` disertai
teks lisensi (`decoder/licenses/librtlsdr-COPYING.txt` dan `GPL-3.0.txt`) dan
arsip source lengkap pada commit yang tercatat
(`decoder/licenses/librtlsdr-source.tar.gz`, commit
`81c394da3c97542734d16899d8b34c2fb62d76ba`). Source `libusb` 1.0.30
(LGPL-2.1-or-later) dan `libzmq` 4.3.5 (MPL-2.0) juga disertakan sebagai arsip
source; lisensi ISC libsodium, GPL-3.0 + GCC Runtime Library Exception untuk
runtime GCC, dan lisensi winpthreads disertakan sebagai teks. Rincian tautan
sumber dan SHA-256 ada di `decoder/licenses/SOURCES.md`. DLL-dll tersebut
berdiri sebagai berkas terpisah di folder aplikasi sehingga dapat diganti
dengan hasil build sendiri; source decoder sendiri tersedia di repo
`Khasya207/Yurlaps-Decoder` dan salinan rujukan `decoder/native/` di repo ini.

Aplikasi juga membundel `LICENSE` dan `THIRD-PARTY.md` ke
`_internal/licenses/` di dalam bundel mesin (`tools/engine.spec`). Dengan
demikian paket Windows membawa lisensi aplikasi, lisensi decoder, dan lisensi
pihak ketiga di dalam folder aplikasi.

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
