# Build YurLaps Windows 2.0.1

Paket ini adalah source repository. Installer Windows belum terbentuk hanya
karena ZIP source sudah dibuat. Gunakan repository yang sudah ada:
`https://github.com/Khasya207/Yurlapsss`.

## Build lewat GitHub Actions

1. Ekstrak ZIP sumber terbaru, lalu salin **seluruh isi** ke checkout repository
   aplikasi. Pastikan `.github/workflows/build-windows.yml` ikut.
2. Commit dan push perubahan melalui GitHub Desktop atau Git. Jangan menambahkan
   `node_modules`, `.venv`, database pribadi, atau hasil build.
3. Buka **Actions -> Build Windows -> Run workflow**. Push ke `main` juga memicu build.
4. Workflow menjalankan tes, mengunduh release YurLaps Decoder beserta DLL-nya
   yang dipin, mengunduh 11 aset Supertonic 3 lewat
   `tools/fetch_tts_assets.py`, membangun bank suara TTS 8 paket lewat
   `tools/build_tts_bank.py`, membundel mesin Python beserta UI, lalu
   mengunduh FFmpeg GPL lewat `tools/fetch_ffmpeg.py` sesudah PyInstaller (ke
   `desktop/engine/ffmpeg/`), baru kemudian membangun installer Electron.
   Workflow memverifikasi bank ada di
   `desktop/engine/_internal/app/tts_voices/bank/`, dan langkah FFmpeg
   memverifikasi `ffmpeg.exe -version`, dukungan `libx264`, serta keberadaan
   `ffmpeg.exe`, `LICENSE.txt`, dan `SOURCE.txt` di paket
   `dist-electron/win-unpacked/resources/engine/ffmpeg/`.
5. Setelah semua job hijau, unduh artifact `YurLaps-Windows`.
6. Jalankan **YurLaps-Setup-2.0.1.exe**. Jangan memilih file `*-full.exe` sebagai
   installer utama. ZIP portable, bila dibutuhkan, harus diekstrak seluruhnya.

Jika build merah, installer belum siap. Baca langkah yang gagal; jangan mengambil
artifact versi sebelumnya lalu menamainya sebagai versi baru.

## Build lokal pada Windows

Prasyarat: Python 3.12 x64, Node.js 22, npm, dan binary decoder beserta DLL.
Cara paling mudah memperoleh decoder adalah artifact `yurlaps-decoder` dari
workflow yang sama. Salin isi `decoder-out` ke `vendor/decoder`, lalu jalankan
`python tools\siapkan_lisensi_decoder.py` supaya `LICENSE`, `NOTICES.txt`, dan
`licenses/` (teks lisensi + arsip source terpin) ikut tersalin dan
terverifikasi SHA-256. Tanpa langkah ini build lokal tidak memenuhi kewajiban
lisensi/atribusi decoder.

Jalankan `build_exe.bat`. Script memasang `requirements.txt`, memverifikasi file,
mengunduh dan memeriksa ukuran + SHA-256 atas 11 aset Supertonic 3 lewat
`python tools\fetch_tts_assets.py`, membangun bank pengumuman
`python tools\build_tts_bank.py`, membangun `YurLapsEngine.exe` lewat
`tools\engine.spec`, lalu menjalankan `python tools\fetch_ffmpeg.py` untuk
mengunduh arsip FFmpeg GPL BtbN dan mengekstrak `ffmpeg.exe` + `LICENSE.txt` +
`SOURCE.txt` ke `desktop\engine\ffmpeg\`, kemudian menjalankan `npm ci` dan
`npm run dist` di `desktop`. Hasil ada di `dist-electron`. Aset Supertonic
(`app/tts_voices/LICENSE`, `onnx/*.onnx`,
`onnx/*.json`, `voice_styles/*.json`) tidak disimpan di repo; workflow CI atau
build lokal yang mengunduhnya. Bank hasil build tersimpan di
`app/tts_voices/bank/<versi-bank>/<bahasa>/<suara>/` dan ikut dibundel ke
`_internal/app/tts_voices/bank/`; verifikasi tanpa sintesis memakai
`python tools\build_tts_bank.py --verify-only`. Setelah build lokal,
`python tools\smoke_supertonic.py --engine desktop\engine\YurLapsEngine.exe`
memeriksa sintesis Supertonic Indonesia (`M1`) dan Inggris (`F1`) pada mesin
hasil build.

Build lokal juga memerlukan `vendor\win\wdi-simple.exe`. Jalankan
`powershell -ExecutionPolicy Bypass -File tools\build_wdi_simple.ps1` sekali
(butuh Visual Studio Build Tools + 7-Zip), atau salin hasil build CI. Tanpa
wdi-simple, aplikasi tetap berjalan tetapi tombol **Pasang driver** tidak aktif.

Build lokal sengaja gagal jika binary decoder tidak tersedia, agar tidak
menghasilkan installer yang terlihat lengkap tetapi gagal memulai SDR.
Jalur `stintlab.spec` adalah fallback developer dan bukan installer utama.

## Menerbitkan ke website

1. Deploy website terbaru dan migration Supabase yang belum diterapkan. Patch
   kontrak terbaru adalah
   `repo Yurlaps website: supabase/migrations/20261107180000_production_timing_contract.sql`;
   untuk detail lap Event, terapkan juga
   `supabase/migrations/20261226090000_event_lap_details_backfill.sql` (atau
   bundle `supabase/APPLY-EVENT-LAP-BACKFILL.sql`). Ini perubahan tambahan pada
   schema lama; bukan perintah menghapus database. Backfill Event final lama
   dilakukan terpisah dan tidak otomatis; lihat `DEPLOY-EVENT-LAP-BACKFILL.md`
   di repository website.
2. Pastikan bucket release Supabase dan proxy `/releases/` website sudah
   dikonfigurasi sesuai `DEPLOY-UPDATE-WEBSITE.md`, serta bucket Cloudflare R2
   dan custom/r2.dev URL sesuai `docs/DEPLOY-CLOUDFLARE-R2.md`.
3. Tambahkan secrets repository `YURLAPS_SUPABASE_URL`,
   `YURLAPS_SUPABASE_SERVICE_ROLE_KEY`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, dan `R2_PUBLIC_BASE_URL`. Service-role
   key dan kredensial R2 hanya ada di CI.
4. Pastikan `app/config.py`, `desktop/package.json`, lockfile, dan
   `installer/stintlab.iss` memiliki versi yang sama (`2.0.1`). Buat tag
   `v2.0.1` pada commit tersebut, lalu push tag. Push tag memicu build Windows
   dan artifact `YurLaps-Windows`, belum mempublikasikan rilis.
5. Setelah artifact dan pengujian Windows lolos, jalankan **Actions → Build
   Windows → Run workflow**, pilih tag `v2.0.1` (bukan branch), centang
   `publish_release`, lalu **Run workflow**. Job publish mengunggah installer +
   blockmap ke Cloudflare R2, lalu menulis `latest.yml` dan `manifest.json`
   (berisi URL R2) ke storage release website.
6. Verifikasi halaman download website dan **Pengaturan → Aplikasi → Pembaruan
   aplikasi** di aplikasi Windows versi sebelumnya. Pengguna mengunduh dari
   hosting sendiri tanpa pindah GitHub.

Jangan menimpa binary untuk versi yang sudah terpasang di pengguna. Naikkan versi
jika memperbaiki release yang sudah dipublikasikan, karena updater membandingkan
versi aplikasi. Perubahan source lokal belum mengubah release yang ada di website.

## Data ketika memasang pembaruan

Data di `%APPDATA%\YurLaps` dipertahankan. Lakukan backup sebelum uji migrasi dan
uji dari instalasi lama yang mempunyai race/practice belum tersinkron. Instalasi
update harus ditolak saat race berjalan atau belum disimpan; setelah aman,
aplikasi menyimpan data, berhenti, memasang program baru, lalu dibuka kembali.

## Pemeriksaan sebelum rilis

Lihat `docs/PRODUCTION-CHECKLIST.md`. Jangan menyimpulkan decoder plug-and-play,
TTS, Layar Live di monitor eksternal, render MP4 dengan FFmpeg, atau update
Windows berhasil hanya dari tes Python/JavaScript pada macOS. Uji Layar Live
dan ekspor overlay MP4 juga harus dilakukan langsung di Windows hasil build.
