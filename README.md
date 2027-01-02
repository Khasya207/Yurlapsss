# YurLaps 2.0.1

YurLaps mencatat passing dari YurLapsDecoder YLP-1 (juga AMB/RC Hourglass),
menjalankan Practice dan Quick Race, menyimpan hasil lokal, lalu
menyinkronkannya ke website YurLaps.
Target installer: Windows 10/11 x64. Source Python juga dapat dijalankan sebagai
server web lokal; dukungan hardware ARM memerlukan build dan pengujian tersendiri.
Panduan appliance offline Orange Pi 4 Pro (backend + Chromium kiosk + Supertonic 3
TTS Indonesia/Inggris) ada di [docs/ORANGE-PI-4-PRO.md](docs/ORANGE-PI-4-PRO.md);
dukungan ARM64 masih ditunda dan belum diverifikasi.

## Paket yang benar

ZIP ini berisi **source untuk repository aplikasi**, bukan installer Windows.
Upload seluruh isinya ke repository `Khasya207/Yurlapsss`, termasuk `.github`.
Jangan memakai folder aplikasi lama di luar paket ini, dan jangan menjalankan
HTML dokumentasi sebagai aplikasi. Semua launcher memakai UI produksi yang sama.

Installer dibangun oleh workflow **Build Windows**. Pilih
`YurLaps-Setup-2.0.1.exe` dari artifact `YurLaps-Windows`. File `*-full.exe`
adalah installer jalur pembaruan lama, bukan installer utama. Nama ZIP portable
mengikuti `desktop/package.json` (pola `YurLaps-Setup-<versi>.zip`).

Lihat [panduan build](PANDUAN-BUILD-EXE.md) dan
[checklist penerimaan](docs/PRODUCTION-CHECKLIST.md) untuk batas verifikasi.

## Menu aplikasi

- **Practice**: aktif ketika tidak ada race; leaderboard, session log per member,
  detail per sesi/per lap, penutupan sesi setelah idle, dan antrean sinkronisasi.
- **Quick Race**: track aktif, preset, peserta, countdown 5–15 dengan Random GO,
  Grid/Staggered, Pemicu start manual/otomatis, target lap/waktu, finis lap
  berjalan atau semua lap, ranking Result, leaderboard, detail driver, dan
  passing log.
- **Event**: setup kelas dan peserta, template format lomba, jadwal sesi,
  timing race day, klasemen, regulasi siap cetak, dan final bertingkat
  (bump-up). Satu Event berisi beberapa sesi dan tidak masuk Riwayat Quick Race.
- **History Race**: hasil tersimpan, status sinkronisasi otomatis, PDF, dan hapus.
- **Member**: cache member club, nama/nick/TTS/foto/mobil/transponder dan driver offline.
- **Track**: tambah/edit/hapus, track aktif, lebar loop dalam meter, minimum lap
  time dalam detik. Hasil lama memakai snapshot track dan peserta.
- **Decoder**: status driver WinUSB dengan tombol **Pasang driver** dan
  **Periksa ulang**, nilai sinyal dalam satuan fisik: MER/SNR dalam dB dan
  RSSI/noise dalam dBFS (tanpa persen), noise decoder realtime, gain decoder
  0–49 dB (default 20 dB) yang dapat diatur perangkat lewat slider **Gain
  tuner** dengan konfirmasi dan restart decoder, status koneksi yang jujur
  (aktif hanya setelah decoder benar-benar mengirim data), dan passing log.
- **Pengaturan**: halaman pengaturan global dengan empat tab: **Umum**
  (bahasa antarmuka Indonesia/English dan kontrol **Layar Live**), **Overlay**
  (template, kolom, warna, header/branding, pratinjau 16:9, dan pengaturan
  global video overlay), **Suara**, dan **Aplikasi** (versi serta tombol
  **Pembaruan aplikasi**). Tidak ada lagi tab Suara mandiri, pemilih bahasa di
  topbar, atau tombol pembaruan di footer sidebar.
- **Suara** (di dalam Pengaturan): lima tombol tes terpisah (beep passing, beep
  diabaikan, countdown, horn, pengumuman TTS); Supertonic 3 TTS lokal offline
  untuk bahasa Indonesia (`id-ID`) dan Inggris (`en-US`) dengan empat suara
  bawaan (`F1`–`F2` wanita dan `M1`–`M2` pria). Pilihan suara tidak bergantung
  pada bahasa TTS dan seluruh pengumuman (termasuk countdown, lap, best lap,
  posisi, sisa waktu, finish, dan hasil) mengikuti bahasa TTS yang dipilih.
  Kalimat pengumuman tetap, kata bilangan, dan angka countdown 0–15 dirender
  sekali ke bank suara per bahasa/suara (8 paket, 480 klip) lalu dipakai ulang;
  hanya nama pembalap yang disintesis saat pertama dipakai dan disimpan di
  cache. Bank disiapkan di latar belakang saat aplikasi mulai tanpa memblokir
  race, dan klip yang belum ada diisi malas saat dibutuhkan. Kecepatan bicara
  0.7–1.0 dirender pada kecepatan normal di bank lalu diterapkan saat
  pemutaran dengan nada tetap terjaga. Angka dan waktu lap dieja menjadi kata;
  desimal dibaca "koma"/"point" digit per digit. Countdown 5–15 berjalan tetap
  1,5 detik per angka, memakai kanal khusus (nada lalu angka dengan jeda
  140 ms, angka sudah di-prewarm/didekode, antrean ditahan sampai GO), dan
  status/countdown UI disinkronkan lewat SSE `race_event` dengan polling
  sebagai cadangan. Build Windows menyertakan runtime Supertonic 3, aset
  model/suara terpin, dan bank suara siap pakai; bila runtime atau aset tidak
  tersedia/gagal (mis. source non-Windows tanpa Supertonic), aplikasi hanya
  memakai cadangan suara browser dengan locale yang persis sama, dan melewati
  pengumuman bila tidak ada suara browser dengan locale tersebut. Bahasa
  antarmuka dan pengaturan TTS tetap terpisah, dan tidak ada teks atau suara
  yang dikirim ke internet.
- **Layar Live**: jendela Electron kedua di monitor eksternal (proyektor/HDMI)
  yang menampilkan klasemen, clock, dan status sesi secara realtime lewat SSE
  `live_state`, memakai kanvas overlay yang sama dengan pratinjau/video.
  Operator memilih monitor tujuan, mode layar penuh, lalu **Buka Layar Live** /
  **Tutup Layar Live** dari **Pengaturan → Umum**; pilihan monitor disimpan di
  `live-display.json` (preferensi bawaan: monitor non-utama non-internal),
  mengikuti perubahan hotplug, dan jendela utama tetap dipakai operator. Di
  browser tanpa Electron, Layar Live dibuka sebagai popup.
- **Overlay MP4**: video overlay dibuat setelah sesi selesai dari data
  tersimpan (bukan saat race berjalan) memakai pengaturan **Overlay** dan
  **Suara** global saat render. Tombol **Simpan overlay** hanya muncul di
  halaman sesi Quick Race setelah simpan, footer modal detail di **Hasil Quick
  Race**, dan tab **Timing** Event untuk sesi tersimpan; alurnya **Simpan
  overlay** → progres → **Unduh MP4** + **Render ulang**. Hasil selalu MP4
  H.264 1920×1080 30 fps dengan latar kroma hijau `#00b140`, plus audio AAC
  TTS opsional; tidak ada WebM transparan/ProRes.

Aplikasi baru tidak mengisi track, peserta, atau hasil contoh. Simulator berada
hanya di `tests/` dan tidak dipanggil oleh aplikasi. HTML mockup lama tidak
termasuk dalam ZIP produksi.

## Event dan format lomba

Event adalah satu hari lomba untuk satu club. Alurnya lima tab: **Setup**,
**Peserta**, **Sesi**, **Timing**, dan **Klasemen**.

1. Buat Event, pilih track dan kelas, lalu tambahkan peserta dari member atau
   guest.
2. Di Setup, pilih template format: **3Q + 3 Final**, **IFMAR**, atau
   **Bump-Up**. Setiap template menampilkan perkiraan jumlah grup, final, dan
   sesi per kelas dari peserta yang sudah ada. Dokumen Event lama yang masih
   memakai fase `heat`/`2h-final` ditolak dengan pesan jelas.
3. Periksa dan sesuaikan tiap fase: jumlah ronde/leg, drop, preset, grup,
   seeding, poin, dan tie-breaker. Tombol **Regulasi** menghasilkan lembar
   aturan siap cetak/PDF dari setup yang sama.
4. Tekan **Buat jadwal** setelah peserta check-in dan transponder unik.
5. Jalankan sesi dari tab Sesi/Timing. Menyimpan hasil otomatis menyiapkan
   ronde atau final berikutnya.
6. Klasemen Event dihitung dari hasil final dan diperbarui otomatis.

Format dikunci setelah jadwal dibuat. Menambah peserta tidak mengosongkan
jadwal: peserta baru boleh ditambahkan kapan saja dan yang terlambat tampil di
belakang dengan ronde terlewat tercatat DNS. Setelah semua sesi tersimpan,
tombol **Finalisasi Event** mengirim hasil final ke website dan mengunci
seluruh koreksi.

Hasil per driver dapat dibuka untuk detail lap dan statistik lengkap: klik/chip
driver di tab Sesi, baris timing tower tersimpan, atau baris klasemen ronde di
desktop (tombol Enter/Space juga bekerja), serta baris hasil di halaman Event
website. Payload publik tetap menyimpan jumlah lap integer `laps` dan menambah
`lap_details` (hanya lap terukur valid, tanpa lap estimasi/sintetis) serta
`top3_ms`, `top5_ms`, `consecutive_ms`, dan `consecutive5_ms`.

Event final yang dipublikasikan sebelum v1.0.3 belum memiliki `lap_details`.
Untuk melengkapinya tanpa menulis ulang snapshot final, ekspor patch dari
database lokal yang berisi Event tersebut:

```bash
python3 tools/export_event_lap_backfill.py --event "GS Autowork" \
  --output gs-autowork-lap-backfill.json
```

Skrip membuka SQLite hanya-baca, menolak Event non-final/archived, dan menulis
JSON yang tervalidasi. Penerapan dilakukan terpisah oleh operator dengan
service-role key melalui RPC `backfill_event_lap_details` setelah migrasi
website `20261226090000_event_lap_details_backfill.sql` diterapkan; langkah
lengkap dan verifikasi audit ada di `DEPLOY-EVENT-LAP-BACKFILL.md` repository
website. Backfill tidak berjalan otomatis.

### Final bertingkat (bump-up)

Template **Bump-Up** menjalankan 3 ronde kualifikasi lalu final dari tingkat
terbawah ke A. Default 2 driver teratas dari setiap final naik ke final di
atasnya dan start di belakang finalis langsung. Hanya status **FIN** dan
**DNF** yang dapat naik; DNS dan DNQ tidak. Klasemen akhir berurutan:
seluruh finalis A, lalu non-bumper B, lalu non-bumper C.

Contoh 24 peserta dengan maksimal 8 driver per final dan bump 2: final C 8,
B 8, A 8. Setelah C selesai, 2 bumper masuk ke B sehingga B berisi 10 driver;
setelah B selesai, 2 bumper masuk ke A. Kartu sesi menampilkan nama bumper dan
final yang sedang ditunggu. Reset final bawah menghapus bumper yang sudah
masuk dan mengembalikan final atas yang belum dimulai ke status menunggu.
Jumlah bump, batas grid, dan urutan lomba juga tertulis di lembar Regulasi.

## Perubahan 2.0.1

- **Bank suara TTS**: kalimat pengumuman tetap, kata bilangan, dan angka
  countdown 0–15 dirender sekali ke bank WAV per versi aset, bahasa, dan suara
  (8 paket: 4 suara × `id-ID`/`en-US`; 480 klip) lalu dipakai ulang. Aplikasi
  mencari bank bawaan `app/tts_voices/bank` lebih dulu, lalu bank runtime
  `~/.yurlaps/bank`; klip yang belum ada diisi malas saat dibutuhkan. Hanya nama
  pembalap yang disintesis saat pertama dipakai (cache per bank/bahasa/suara).
  Pemanasan bank berjalan di latar belakang saat aplikasi dimulai tanpa
  memblokir race. Build Windows menjalankan `tools/build_tts_bank.py` untuk
  membuat bank dan memverifikasinya di paket Electron.
- **Empat suara Supertonic 3**: katalog suara menjadi `F1`–`F2` wanita dan
  `M1`–`M2` pria, masing-masing mendukung `id-ID` dan `en-US`. Konfigurasi lama
  `F3`–`F5` dimigrasikan ke `F1` dan `M3`–`M5` ke `M1`.
- **Kecepatan bicara saat pemutaran**: `tts_rate` 0.7–1.0 tidak lagi masuk ke
  kunci bank/cache; klip dirender pada 1.0 lalu diregangkan secara offline
  (WSOLA, nada terjaga) atau diputar dengan `playbackRate` + `preservesPitch`
  di browser. Kecepatan di atas 1.0 tetap tidak disarankan.
- **Fallback TTS ketat**: bila runtime Supertonic gagal, cadangan browser hanya
  dipakai untuk locale yang persis sama; tanpa suara yang cocok, pengumuman
  dilewati (tidak memakai suara beraksen lain). Permintaan Supertonic yang
  lambat tidak lagi memicu fallback browser lebih awal.
- **Gain decoder dapat diatur lagi (0–49 dB, default 20 dB)**: menggantikan
  kontrak 2.0.0 yang mengunci gain di 49 dB. `/api/decoder/gain` aktif kembali,
  `/api/settings` menerima `decoder_gain` (alias `gain`), dan setiap perangkat
  decoder menyimpan profil `{enabled, gain}`. Profil lama dengan `-g` dimigrasi
  otomatis. UI Decoder kembali menampilkan slider **Gain tuner** 0–49 dB dengan
  konfirmasi sebelum menyimpan dan restart decoder terkelola; perubahan tetap
  dikunci saat sesi berjalan. Nilai di luar 0–49 ditolak `400`.
- **Terjemahan & dokumen**: pesan baru diterjemahkan ke Inggris; versi naik ke
  **2.0.1** di `app/config.py`, Electron, lockfile, installer, dan dokumen.
  Skema SQLite tetap 22.

## Perubahan 2.0.0

- **Layar Live** menjadi jendela Electron kedua di monitor eksternal untuk
  menampilkan klasemen dan clock realtime dari SSE (`live_state`,
  `overlay_config`). Operator memilih monitor, layar penuh, dan membuka/menutup
  layar dari **Pengaturan → Umum**; preferensi monitor disimpan di
  `userData/live-display.json`, dipindahkan otomatis saat hotplug, dan jendela
  ikut ditutup ketika aplikasi keluar. Jendela utama tetap dipakai operator.
  Di browser, Layar Live terbuka sebagai popup.
- **Pengaturan global** kini satu halaman dengan tab **Umum** (bahasa
  ID/EN + Layar Live), **Overlay**, **Suara** (pengaturan suara/TTS lama
  dipindahkan ke sini), dan **Aplikasi** (versi + pembaruan). Pemilih bahasa
  di topbar dan tombol pembaruan di footer dihapus; overlay bukan pengaturan
  per sesi.
- **Overlay MP4 pasca-race** dibuat dari timeline sesi tersimpan: MP4 H.264 +
  AAC opsional, 1920×1080, 30 fps, latar kroma hijau `#00b140`, `+faststart`.
  Tersedia tiga template global (`broadcast`, `minimal`, `motorsport`), pilihan
  kolom/header/warna/opacity/radius/branding, dan pratinjau 16:9 yang memakai
  renderer kanvas bersama. Tidak ada keluaran WebM/ProRes transparan.
- **Aksi Simpan overlay** hanya ada di halaman sesi Quick Race setelah tersimpan,
  footer modal detail di **Hasil Quick Race**, dan tab **Timing** Event untuk
  sesi tersimpan. Alur tombol: **Simpan overlay** → progres → **Unduh MP4** +
  **Render ulang**; tidak ada popup gaya/TTS di lokasi hasil.
- **Audio TTS video** mengikuti pengaturan **Suara** saat render: bahasa, suara,
  kecepatan, mode posisi, lap, mode/interval best lap, last lap, finish, dan
  sisa waktu. Pengumuman mencerminkan pengumuman race live; beep dan horn tidak
  masuk ke video. Video memuat klasemen berjalan sepanjang sesi dan jeda
  klasemen akhir yang singkat, tanpa klip rekap terpisah.
- **Timeline ringan**: selama timing, recorder menyimpan snapshot payload live
  dan event race dengan offset milidetik. Timeline dan metadata video disimpan
  di SQLite skema 22 (`overlay_timeline`, `overlay_video`); sesi lama tanpa
  timeline tidak dapat dirender dan tombolnya dinonaktifkan dengan penjelasan.
  Menghapus sesi/Event ikut membersihkan timeline dan berkas MP4. Semua data
  tetap lokal, tidak diunggah ke website/Supabase.
- **Pipeline render**: jendela renderer Electron tersembunyi (fallback iframe
  browser) menggambar bingkai 1920×1080 dengan `overlay-canvas.js` bersama,
  meng-encode H.264 Annex-B lewat WebCodecs `VideoEncoder`, lalu mengirim chunk
  ke backend lokal. Backend menyintesis audio TTS dan me-mux MP4 dengan FFmpeg
  bawaan (`-c:v copy` + AAC, fallback `libx264`).
- **FFmpeg GPL** diunduh saat build Windows oleh `tools/fetch_ffmpeg.py`
  sesudah PyInstaller dan sebelum electron-builder dari arsip BtbN
  (`ffmpeg-master-latest-win64-gpl.zip`) ke `desktop/engine/ffmpeg/` bersama
  `LICENSE.txt` dan `SOURCE.txt`; workflow memverifikasi `ffmpeg.exe -version`
  dan `libx264`, serta memeriksa FFmpeg ikut di paket Electron. `THIRD-PARTY.md`
  memuat pemberitahuan GPL-nya. `tools/engine.spec` menyertakan modul
  `app.overlay`, `app.overlay_tts`, `app.timeline`, dan `app.live`.
- Versi naik ke **2.0.0** (`app/config.py`, Electron, lockfile, installer, dan
  dokumen); skema SQLite naik dari 21 ke **22** dengan migrasi otomatis. Kontrak
  v1.0.7 dipertahankan (Event qualifying/final, target waktu tanpa DNF, impor
  eksternal dihapus); penguncian gain decoder 49 dB saat itu kemudian diganti
  dengan gain 0–49 dB yang dapat diatur di 2.0.1.

## Perubahan 1.0.7

- Event hanya mengenal fase `qualifying` dan `final`. Template `2h-final`
  dan dokumen lama yang masih memuat fase `heat`/`2h-final` ditolak dengan
  pesan jelas (tanpa migrasi/arsip). Klasifikasi kualifikasi memakai
  `points_drop` atau `best_result` (satu hasil terbaik; mode lama `best_lap`/
  `best_round` dinormalisasi ke `best_result`).
- Publikasi hasil Event tetap manual lewat **Finalisasi Event**
  (`POST /api/event/publish`). Proyeksi live tetap `results_state="live"`
  sampai finalisasi eksplisit, meski semua sesi sudah tersimpan; finalisasi
  mengisi `published_at`, `results_state="final"`, status `completed`, dan
  mengunci koreksi.
- Gain decoder dikunci 49 dB di backend: kontrol, tampilan, dan endpoint gain
  dihapus (`/api/decoder/gain` → `410`; `decoder_gain`/`gain` di API → `400`).
  Penguncian ini dibuka kembali di 2.0.1 (gain 0–49 dB dapat diatur).
  Noise decoder ditampilkan realtime dari `noise_power` (SSE `decoder_noise`
  dengan fallback `/api/state`), dan kolom **Kekuatan sinyal** pada Lintasan
  terakhir memakai RSSI mentah (`rssi_dbfs`, fallback `rssi`).
- Target waktu tidak pernah menghasilkan DNF: starter yang memenuhi minimum
  lap ranking menjadi FIN, yang kurang menjadi DNQ, dan non-starter menjadi
  DNS; DNF hanya berlaku pada target jumlah lap. Status kanonik dipusatkan
  di `race_results.canonical_status()`, baris `DSQ`/`NC` lama di Event
  dilipat ke `DNQ`, dan aturan bump-up menjadi “DNS dan DNQ tidak naik”.
- Perbaikan hasil audit: nama fase pada regulasi tidak basi, reset mereset ID
  stage saudara, rekonsiliasi state tahan dokumen rusak, validasi `laps` pada
  `POST /api/event/result`, validasi dokumen legacy sebelum lock, teks
  regulasi bump-up ID/EN tanpa DSQ, dan dead toast `schedule_cleared` dihapus.
  Dokumentasi (`README`, `docs/EVENT-SPEC.md`, `docs/OFFLINE-TIMING.md`,
  `docs/PRODUCTION-CHECKLIST.md`) serta mockup disinkronkan dengan perilaku
  terbaru.
- Versi naik ke 1.0.7; skema SQLite tetap 21 tanpa migrasi baru. Kontrak
  v1.0.6 dipertahankan: impor hasil race eksternal dihapus dan
  lisensi/sumber decoder lengkap. Biner decoder tetap dari release
  `decoder-v0.2.1`; publikasi R2 tetap manual setelah build CI.

## Perubahan 1.0.6

- Fitur impor hasil race dari berkas JSON konversi eksternal dihapus total
  dari halaman Hasil Quick Race: tombol/input, handler JavaScript, endpoint
  API, modul Python, string terjemahan, dan tes impor. Hasil Quick Race hanya
  berisi sesi yang dijalankan dan disimpan dari aplikasi.
- Kepatuhan lisensi decoder dilengkapi: `decoder/LICENSE` (MIT),
  `decoder/NOTICES.txt` yang dikoreksi (nama `rtlsdr.dll`, librtlsdr
  GPL-2.0-or-later, libusb LGPL-2.1-or-later, libzmq MPL-2.0, libsodium ISC,
  runtime MinGW-w64), serta teks lisensi lengkap dan arsip source terpin di
  `decoder/licenses/` (`SOURCES.md` mencatat versi, tautan, dan SHA-256).
  `tools/siapkan_lisensi_decoder.py` menyalin dan memverifikasi berkas
  tersebut ke `vendor/decoder/` sebelum/sesudah PyInstaller; `THIRD-PARTY.md`
  diperbarui dan `LICENSE` + `THIRD-PARTY.md` ikut dibundel ke
  `_internal/licenses/`.
- Istilah insidental dibersihkan: pesan UI decoder memakai `YurLaps Decoder`,
  `jalankan.bat`, komentar workflow, dan checklist produksi. Istilah
  teknis/lisensi tetap dipertahankan di dokumen lisensi/provenance.
- Versi naik ke 1.0.6; skema SQLite tetap 21 tanpa migrasi baru. Biner decoder
  tetap dari release `decoder-v0.2.1`; penulisan ulang clean-room decoder dan
  pembersihan riwayat repo decoder dikerjakan terpisah.

## Perubahan 1.0.5

- Countdown 5–15 berjalan tetap 1,5 detik per angka; loop server bangun tepat
  di batas angka, GO, dan panggilan stagger otomatis. Klien melakukan prewarm
  serta decode 15 angka countdown per bahasa/suara/rate, memutar nada lalu
  angka dengan jeda 140 ms di kanal khusus yang memotong pengumuman biasa, dan
  menahan antrean sampai GO. Fallback tetap menunggu sisa jeda nada.
- Angka pengumuman (countdown, posisi, lap, sisa waktu, waktu lap) dieja
  menjadi kata dalam bahasa Indonesia/Inggris; desimal memakai "koma"/"point"
  digit per digit. Nama driver tidak diubah.
- Teks TTS disaring dengan allowlist karakter model Supertonic sehingga simbol
  atau tanda baca tak didukung tidak menjadi suara aneh; teks bersih dipakai
  juga untuk kunci cache.
- Status race, countdown, dan konfigurasi tampil di UI lewat SSE `race_event`
  dengan polling sebagai cadangan; snapshot HTTP yang lebih lama tidak menimpa
  countdown/status yang lebih baru, dan pemberitahuan selesai hanya muncul
  sekali.
- Kontrak v1.0.4 dipertahankan (Supertonic 3 lokal offline `id-ID`/`en-US`
  dengan 10 suara bawaan dan 17 aset terpin, sinyal dB fisik, lima tombol tes
  suara, login lokal aman, detail lap Event, `decoder-v0.2.1`, dan publikasi
  R2 manual). Skema SQLite tetap 21 tanpa migrasi baru. Verifikasi
  Windows/audio nyata dan publikasi R2 tetap dilakukan terpisah setelah build
  CI, bukan diklaim oleh perubahan source ini.

## Mulai menggunakan

1. Pasang installer Windows dan buka YurLaps.
2. Hubungkan YurLaps Decoder ke port USB. Decoder yang dibundel dijalankan
   otomatis dan supervisor mencoba lagi dengan jeda bertambah (mulai 5 detik
   hingga maksimal 60 detik) saat perangkat terputus/belum tersedia. Status
   decoder aktif hanya setelah decoder benar-benar mengirim data.
3. Windows memerlukan driver WinUSB yang benar. Installer utama memeriksa
   driver setelah file disalin: bila decoder belum terhubung, hubungkan
   YurLaps Decoder lalu klik **Coba Lagi** di installer; bila decoder
   terdeteksi, installer menawarkan **Pasang driver** dan Windows meminta
   izin administrator (UAC). Langkah ini bisa dilewati; halaman **Decoder**
   di aplikasi tetap dapat dipakai untuk memasang atau memeriksa ulang driver.
4. Buat track, isi lebar loop dan minimum lap time, lalu tandai aktif.
5. Tambahkan driver offline atau login menggunakan akun leader club, lalu pilih club.
6. Practice mencatat passing secara otomatis. Untuk race, buat preset, pilih
   peserta, lalu Start. Finish membuka pilihan Simpan/Buang/Batal; Batal tidak
   menghentikan race. Reset tersedia setelah sesi diputuskan.

Passing pertama menjadi titik awal waktu driver, bukan lap 1. Passing berikutnya
menghasilkan lap. Grid memakai clock global dari GO; Staggered memakai clock
pribadi dari passing pertama. Pada target waktu, driver yang sudah start dan
memenuhi minimum lap ranking menjadi FIN (termasuk saat Stop operator), yang
kurang menjadi DNQ, dan yang belum start menjadi DNS; tidak ada DNF. Pada target
jumlah lap, starter yang tidak finis menjadi DNF (atau DNQ bila lap kurang) dan
non-starter menjadi DNS. Passing terlalu cepat tidak menjadi lap tetapi tetap
tercatat di log dan berbunyi ignore. Gangguan timing tidak boleh menghasilkan lap
yang melintasi restart decoder; lihat checklist untuk skenario pengujian
perangkat.

### Driver WinUSB

Pemasangan satu klik tersedia untuk dua ID decoder yang didukung, `0BDA:2838`
dan `0BDA:2832`. Keduanya dideteksi otomatis tanpa mengubah `config.json`
(nilai lama `driver_pid` tetap diluaskan ke semua ID), dan pemasangan memakai
VID/PID serta interface yang benar-benar terdeteksi. YurLaps menjalankan
`wdi-simple.exe` dari libwdi (LGPL-3.0) yang dibangun CI lewat
`tools/build_wdi_simple.ps1` dan dibundel di paket; seluruh proses `wdi-simple`
dijalankan elevated lewat UAC walaupun aplikasi dibuka dari akun biasa. Folder
kerja memakai `--dest` sementara yang unik dan absolut, log (`--log 0`)
menampilkan detail kegagalan, dan stdout/stderr disimpan di
`%APPDATA%\YurLaps\driver-install.log`. Pesan kesalahan membedakan UAC
batal/timeout, akses folder, katalog `usb_device.cat` hilang/tidak valid atau
ditolak, INF tidak valid, perangkat sibuk, dan kode lain.

Installer utama menawarkan pemasangan driver saat proses instalasi: pembeli
tidak perlu membuka aplikasi lebih dulu, dan dapat menghubungkan decoder saat
installer masih terbuka lalu memilih **Coba Lagi**. Jika pemasangan otomatis
tidak tersedia, Zadig dapat dipakai manual. Untuk build lokal, unduh Zadig ke
`vendor\win` dengan `python tools/fetch_vendor.py`; buka Zadig, pilih
**YurLaps Decoder**, target **WinUSB**, lalu **Install Driver**. Untuk melepas
driver, gunakan Device Manager Windows (**Delete the driver software**) atau
`pnputil`; YurLaps belum menyediakan tombol hapus driver.

## Akun, data, dan sinkronisasi

Login memakai Supabase asli. Setelah login leader dan memilih club, hasil yang
tersimpan masuk antrean SQLite. Untuk keamanan lokal, server memeriksa Host
(DNS-rebinding) dan Origin pada GET/POST/OPTIONS, menolak `Sec-Fetch-Site:
cross-site`, dan UI menukar token dari fragmen `#t=` menjadi cookie sesi
HttpOnly + SameSite=Lax lalu menghapus token dari URL. Electron membatasi
navigasi ke origin mesin; tautan lama `?t=` dan header `X-YurLaps-Token` tetap
didukung untuk kompatibilitas. Saat offline data tetap lokal; worker mengirim
ulang otomatis ketika koneksi pulih. Status tersinkron baru muncul setelah server
mengonfirmasi. Tidak perlu menekan upload manual.

Identitas peserta disimpan sebagai snapshot akun/nama saat sesi dibuat. Pengalihan
kepemilikan transponder tidak boleh mengganti nama hasil lama. Practice pribadi
masuk dashboard akun pemilik; pilihan publik/private diatur pemilik di website.
Top 10 lap record track hanya mengambil hasil race.

Konfigurasi proyek default berada di `app/cloud.py` dan dapat diganti lewat
`YURLAPS_SUPABASE_URL`, `YURLAPS_SUPABASE_KEY`, dan `YURLAPS_WEBSITE_URL`.
Kunci aplikasi adalah publishable key, bukan service-role key.

Data Windows berada di `%APPDATA%\YurLaps`; Linux/macOS memakai `~/.yurlaps`.
`YURLAPS_DATA` dapat menentukan lokasi lain. Backup folder data sebelum perubahan
besar. Installer/update mengganti program, bukan menghapus database SQLite.
Token Windows dilindungi DPAPI. Migrasi database lokal dijalankan saat aplikasi
dibuka; SQL server dikelola terpisah. Skema SQLite 22 menambah tabel timeline
dan video overlay (v2.0.0); migrasi dari skema 21 berjalan otomatis dan data
lama dipertahankan. Sesi lama tanpa timeline tetap dapat dibuka, tetapi belum
bisa dirender menjadi overlay.

## Website dan pembaruan

Website dan Supabase harus diperbarui bersama agar kontrak sinkronisasi cocok.
Migration tambahan:
`repo Yurlaps website: supabase/migrations/20261107180000_production_timing_contract.sql`
untuk kontrak sinkronisasi, dan
`supabase/migrations/20261226090000_event_lap_details_backfill.sql` (bundle
`supabase/APPLY-EVENT-LAP-BACKFILL.sql`) untuk RPC backfill detail lap Event
final. File tersebut harus diterapkan pada proyek Supabase yang digunakan;
keberadaan file dalam paket tidak berarti migration sudah dijalankan di server.

Installer Electron membaca rilis dari `https://www.yurlaps.com/releases/`
(`latest.yml`/`manifest.json` tetap di domain website). Berkas installer dan
blockmap diunggah ke Cloudflare R2 sehingga URL unduhan di manifest menunjuk ke
R2, bukan GitHub; lihat [docs/DEPLOY-CLOUDFLARE-R2.md](docs/DEPLOY-CLOUDFLARE-R2.md).
Pembaruan diunduh dari tautan rilis tersebut lalu dipasang dengan restart tanpa
uninstall. Diperlukan secrets CI Cloudflare R2 dan Supabase service-role.
Gunakan **Pengaturan → Aplikasi → Pembaruan aplikasi**. Source/browser mode
tidak memasang update Windows.
Rilis baru baru tersedia setelah build dan publikasi berhasil.

## Menjalankan source

Windows: `jalankan.bat` membuat virtual environment, memasang `requirements.txt`,
lalu membuka UI lengkap. Decoder `.exe` dan DLL harus ada di `vendor/decoder`
untuk menjalankan SDR otomatis; source ZIP tidak berisi binary hasil build.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app --web --host 0.0.0.0 --port 8080 --no-browser
```

Build Windows menyertakan runtime Supertonic 3 (`supertonic==1.3.1` beserta
`onnxruntime`, `numpy`, `soundfile`, `huggingface-hub`, dan dependensi
transitifnya yang dipin di `requirements.txt` dengan marker
`sys_platform == "win32"` untuk Python ≥3.12) serta 11 aset model/suara
(`LICENSE`, enam berkas `onnx/`, dan empat `voice_styles/*.json`) yang diunduh
dan diverifikasi ukuran + SHA-256 dari revisi Hugging Face terpin oleh
`tools/fetch_tts_assets.py` sebelum PyInstaller, lalu bank pengumuman 8 paket
dibangun dengan `tools/build_tts_bank.py` dan ikut dibundel. Aset tersebut
tidak disimpan di repo ini (lihat [app/tts_voices/README.md](app/tts_voices/README.md)).
Untuk source non-Windows (mis. appliance Orange Pi), pasang runtime dan aset
Supertonic secara manual lalu bangun bank dengan `tools/build_tts_bank.py`;
tanpa runtime/aset/bank tersebut pengumuman hanya memakai fallback suara
browser dengan locale yang persis sama (`id-ID`/`en-US`) dan tidak ada teks
atau suara yang dikirim ke internet.

Buka `http://IP-KOMPUTER:8080` dari LAN. Untuk desktop source di Windows,
`python run_stintlab.py` membuka UI melalui Edge/Chrome mode aplikasi. Argumen
`--native` lama menjadi alias UI lengkap; tidak membuka UI Tk tiga menu.

Ekspor overlay MP4 memerlukan FFmpeg. Build Windows mengunduh dan membundel
FFmpeg GPL lewat `python tools/fetch_ffmpeg.py` sesudah PyInstaller (lihat
[PANDUAN-BUILD-EXE.md](PANDUAN-BUILD-EXE.md)); source non-Windows dapat memakai
`ffmpeg` dari `PATH` atau menunjuk biner sendiri lewat variabel lingkungan
`YURLAPS_FFMPEG`. Tanpa FFmpeg aplikasi tetap berjalan, tetapi render overlay
melaporkan encoder tidak tersedia.

## Verifikasi source

```bash
python tools/verifikasi_file.py
python -m unittest discover -s tests -p 'test_*.py'
python tests/test_smoke.py
python tests/test_integration.py
python tests/test_manager.py
node --check app/static/auth.js
node --check app/static/i18n.js
node --check app/static/quickrace.js
node --check app/static/sounds.js
node --check app/static/updates.js
node --check app/static/live.js
node --check app/static/overlay-canvas.js
node --check app/static/overlay-client.js
node --check app/static/overlay-render.js
node --check desktop/src/main/index.js
node --check desktop/src/preload/index.js
node tests/test_ui.js
```

Di repository website, verifikasi UI dan database dijalankan dengan
`npm test`, `npm run test:events`, dan `npm run build`.

Tes memakai data terisolasi dan simulator khusus test. Hasil tes software tidak
menggantikan pengujian decoder, audio, installer, dan update pada Windows nyata.
Untuk membuat ulang ZIP sumber dari checkout ini:

```bash
python tools/package_source.py --output ../YurLaps-application-production.zip
```
