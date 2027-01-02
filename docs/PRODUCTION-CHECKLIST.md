# Checklist produksi YurLaps 2.0.1

Dokumen ini adalah kontrak penerimaan paket terbaru. Status "kode tersedia"
menunjukkan implementasi dapat diperiksa di source; bukan bukti bahwa hardware,
Windows, Supabase produksi, atau release website sudah diuji dan dipublikasikan.
Tes otomatis dijalankan oleh workflow Build Windows dan harus hijau sebelum rilis.

## Kontrak yang harus dipenuhi

| Area | Perilaku yang harus diverifikasi | Sumber utama |
|---|---|---|
| Startup | Logo, UI lengkap, Practice paling atas, tanpa data atau login demo | app/static/quickrace.html, app/main.py |
| Akun | Login email/password nyata, nama akun, pilihan club, logout | app/cloud.py, app/webapp.py |
| Login lokal | Validasi Host/DNS-rebinding dan Origin untuk GET/POST/OPTIONS, penolakan `Sec-Fetch-Site: cross-site`, token bootstrap lewat fragmen `#t=` yang dihapus dari URL, cookie sesi HttpOnly + SameSite=Lax, perbandingan token `secrets.compare_digest`; kompatibilitas server untuk tautan lama `?t=` dan header `X-YurLaps-Token`; Electron membatasi navigasi ke origin mesin | app/webapp.py, app/static/auth.js, desktop/src/main/index.js |
| Practice | Otomatis ketika tidak ada race; sesi per driver; log dikelompokkan per member; detail lap dan statistik lengkap | app/practice.py, app/static/quickrace.js |
| Practice cloud | Sesi selesai masuk antrean, dikirim ke dashboard pribadi; privasi di website | app/race_upload.py, website |
| Preset | CRUD/duplikat; countdown 5–15 dengan jeda tetap 1,5 detik; GO acak; target jumlah lap/batas waktu; aturan finis lap berjalan atau semua lap; Panggilan driver manual/otomatis dan jeda panggilan; peringkat Total waktu/Lap tercepat/Rata-rata 3 lap tercepat/Rata-rata 5 lap tercepat/3 lap berurutan terbaik/5 lap berurutan terbaik dengan minimum lap nyata; bantuan singkat di balik tombol ? untuk setiap opsi | app/race_config.py, app/static/quickrace.js |
| Preset lama | `rank=position`/`lapsTime`, `random_delay_min/max`, `finish_current_lap`, dan `countdown_step_ms` tetap dapat dibaca; preset baru tidak menawarkan Posisi lintasan | app/race_config.py, app/club.py |
| Timing | Passing pertama baseline dan bukan lap 1; lap pertama adalah passing kedua; Grid memakai clock dan batas waktu global dari GO; Bergiliran memakai clock dan batas waktu pribadi dari passing pertama tanpa horn | app/race.py |
| Countdown | Angka 5–15 berjarak tetap 1,5 detik. Loop server memakai deadline `next_tick_delay()` agar cek countdown, GO, dan panggilan stagger otomatis bangun tepat waktu. Tanpa GO acak horn/clock mulai tepat 1,5 detik setelah angka 1; dengan GO acak 1,5–3 detik setelah angka 1. Klien melakukan prewarm 15 angka, memutar nada lalu angka dengan jeda 140 ms di kanal khusus yang memotong pengumuman biasa, menahan antrean sampai GO, dan fallback tetap menunggu sisa jeda nada | app/race.py, app/main.py, app/static/sounds.js, app/static/quickrace.js, tests/test_ui.js |
| Target waktu | Tidak ada pilihan berhenti tepat pada batas waktu; waktu habis selalu menyelesaikan lap yang sedang berjalan. Grid dengan driver yang sudah start tetap LIVE sampai crossing terakhir; non-starter menjadi DNS saat waktu habis jika ada driver yang sudah start. Tanpa driver start, race tidak menutup otomatis; operator menekan Stop dan semua menjadi DNS. Bergiliran tidak men-DNS non-starter secara otomatis; Stop operator yang menutup sesi. Saat sesi ditutup (waktu habis atau Stop), starter menjadi FIN bila memenuhi minimum lap ranking atau DNQ bila kurang; tidak ada DNF | app/race.py, app/race_results.py |
| Target lap | Finis di lap berjalan hanya untuk Grid: driver pertama yang mencapai target memicu driver lain menyelesaikan lap mereka saat itu, dan non-starter menjadi DNS. Alternatif Selesaikan semua lap mewajibkan setiap driver mencapai jumlah lap target; non-starter menahan auto-end sampai Stop. Bergiliran dengan target lap selalu dipaksa Selesaikan semua lap; tidak ada pemicu finis lap berjalan | app/race.py, app/race_config.py, app/cloud_entities.py |
| Preset | Nama, target, countdown 5–15, GO acak, aturan finis, format start, panggilan driver, jeda, peringkat, dan sakelar suara per preset. Preset aktif dikenali lewat id, bukan nama; preset yang dihapus dapat dihidupkan lagi oleh sinkronisasi. Pilihan preset belum disimpan setelah aplikasi ditutup | app/race_config.py, app/club.py, app/static/quickrace.js, app/cloud_entities.py |
| Stop manual | Mengakhiri seluruh race. Pada target waktu, starter yang memenuhi minimum lap ranking menjadi FIN dan yang kurang menjadi DNQ (tanpa DNF); non-starter menjadi DNS. Pada target jumlah lap, starter yang belum selesai menjadi DNF (atau DNQ bila lap kurang) dan yang belum pernah start menjadi DNS. Tidak ada timer DNS/timeout otomatis; race hanya menutup sendiri saat semua driver final FIN/DNS dan minimal satu driver benar-benar finis. Tidak ada tombol DNF per driver | app/race.py, app/race_results.py, app/static/quickrace.js |
| Finish | Dialog tidak menghentikan race sebelum keputusan; Batal lanjut; Simpan/Buang lalu Reset | app/race.py, app/static/quickrace.js |
| Leaderboard | Timing tower, bukan tabel: badge emas/perak/perunggu untuk posisi 1–3 dan angka biasa untuk 4+, perubahan posisi dianimasikan dari snapshot sebelumnya. Menampilkan lap, lap terakhir, total, gap ke leader, interval ke driver di depan, lap tercepat, dan konsistensi persentase. Default Rata3 + 3 berurutan; peringkat top5/consecutive5 memakai Rata5 + 5 berurutan. Enam peringkat: Total waktu, Lap tercepat, Rata-rata 3 lap tercepat, Rata-rata 5 lap tercepat, 3 lap berurutan terbaik, 5 lap berurutan terbaik; minimum lap nyata 1/1/3/5/3/5. Total waktu mengurutkan lap lalu total waktu race sampai crossing/finish terakhir; Grid dihitung dari GO, Bergiliran dari passing pertama masing-masing driver. DNS tampil sebagai NC di bawah tanpa medali; starter dengan lap nyata kurang dari minimum berstatus DNQ dan tidak diklasifikasikan. Detail driver full-width berisi koreksi lap di header, distribusi lap, dan tabel lap; ditutup lewat Tutup detail, Escape, atau klik baris yang sama. Status live: belum start tanpa label, sudah start belum finis LIVE, sudah finis FIN. Setelah sesi ditutup: non-starter DNS; target waktu memberi starter FIN bila memenuhi minimum lap ranking atau DNQ bila kurang (tanpa DNF); target jumlah lap memberi starter tanpa finis DNF atau DNQ bila lap kurang. Tooltip `?` menjelaskan FIN/LIVE/DNS/DNF/DNQ/NC | app/race_config.py, app/race_results.py, app/static/quickrace.js, app/static/quickrace.html |
| Koreksi lap | +1 membagi lap panjang menjadi lap estimasi dan sisa lap nyata; −1 menghapus lintasan salah dan menggabungkannya ke lap berikutnya atau menghapus lap terakhir; Reset start menghapus data satu driver menjadi DNS; Undo membatalkan koreksi terakhir. Lap estimasi menambah jumlah lap/target tetapi tidak dihitung untuk best/top3/top5/consecutive; lap gabungan tetap nyata. Koreksi tersedia live/paused/done sebelum simpan atau buang | app/race.py, app/static/quickrace.js, app/webapp.py |
| Notifikasi lap | Lap yang jauh lebih panjang/pendek dari median driver ditandai pada strip peringatan yang bertahan; operator memilih “Lap benar” (tersimpan, tidak muncul lagi setiap polling) atau mengoreksi. Tidak ada koreksi otomatis. Modal simpan tidak terbuka otomatis selama warning belum ditinjau | app/race.py, app/static/quickrace.js |
| Passing simultan | Tidak ada kunci driver. Beberapa driver boleh berada di lintasan dan clock staggered berjalan sendiri-sendiri; setiap crossing dihitung untuk transponder yang melintas. Crossing yang terlalu cepat atau di bawah minimum lap tetap dicatat di log tanpa menggeser acuan. Mobil rusak dapat ditinggal saat Stop (DNF pada target lap bila lap cukup; FIN/DNQ pada target waktu) atau di-Reset menjadi DNS; tidak ada status baru | app/race.py, app/race_results.py, app/static/quickrace.js, app/webapp.py |
| Hasil lama | Race lama tanpa `result_origin_ts` atau dengan ranking position memakai fallback posisi lintasan dan jumlah lap agar angka historis tidak berubah | app/race_results.py |
| Impor eksternal dihapus | Halaman Hasil Quick Race tidak memiliki tombol/input impor; tidak ada endpoint API, handler impor di UI, maupun modul impor hasil eksternal. Hasil hanya berasal dari sesi yang dijalankan di aplikasi | app/static/quickrace.html, app/static/quickrace.js, app/webapp.py |
| Lisensi decoder | `decoder/LICENSE` (MIT), `decoder/NOTICES.txt` (komponen + lisensi `rtlsdr.dll`, `libusb-1.0.dll`, `libzmq.dll`, `libsodium-26.dll`, runtime MinGW-w64), `decoder/licenses/` (teks lisensi lengkap + arsip source terpin + `SOURCES.md`); `tools/siapkan_lisensi_decoder.py` menyalin dan memverifikasi SHA-256 ke `vendor/decoder/` sebelum/sesudah PyInstaller; `LICENSE` dan `THIRD-PARTY.md` dibundel ke `_internal/licenses/` | decoder/NOTICES.txt, decoder/licenses/SOURCES.md, tools/siapkan_lisensi_decoder.py, tools/engine.spec, .github/workflows/build-windows.yml |
| Event | Satu Event per club berisi Setup, Peserta, Sesi, Timing, dan Klasemen. Setup memilih track/kelas, template format, dan peserta; jadwal dibuat per kelas setelah check-in dan validasi transponder. Format terkunci setelah jadwal dibuat; menambah peserta tidak mengosongkan jadwal dan peserta baru boleh ditambahkan kapan saja (tampil di belakang dengan ronde terlewat DNS). Perubahan setup yang dilarang setelah sesi mulai ditolak `409`. Tombol **Finalisasi Event** (`POST /api/event/publish`) mengirim hasil final ke website dan mengunci koreksi setelah semua sesi tersimpan | app/events.py, app/webapp.py, app/static/quickrace.js |
| Detail lap Event | Hasil per driver di desktop (chip driver tab Sesi, baris timing tower tersimpan, baris klasemen ronde tersimpan) dan baris hasil website dapat dibuka untuk modal/tabel detail lap dan statistik lengkap (klasifikasi, status, poin, best round, Best/Total/Rata-rata/Top 3/Top 5/3-5 lap berurutan/Konsistensi, selisih terhadap best, sumber lap). Payload publik tetap menyimpan jumlah lap integer `laps` dan menambah `lap_details` hanya lap terukur valid serta `top3_ms`/`top5_ms`/`consecutive_ms`/`consecutive5_ms`; lap estimasi/sintetis dan metadata privat tidak ikut | app/events.py, app/event_laps.py, app/static/quickrace.js, app/static/quickrace.html, website `src/components/EventPublic.jsx`, `src/lib/eventLaps.js` |
| Backfill Event final | Event final yang dipublikasikan sebelum v1.0.3 dapat dilengkapi `lap_details` dan statistiknya lewat migrasi website `20261226090000_event_lap_details_backfill.sql`: RPC hanya untuk `service_role`, audit table, guard dokumen tetap immutable di luar lima field hasil, validasi patch ketat, idempoten. Patch diekspor dari SQLite lokal hanya-baca oleh `tools/export_event_lap_backfill.py`; penerapan manual dengan service-role key sesuai runbook website `DEPLOY-EVENT-LAP-BACKFILL.md`. Backfill tidak berjalan otomatis | app/event_lap_backfill.py, tools/export_event_lap_backfill.py, website `supabase/migrations/20261226090000_event_lap_details_backfill.sql`, `scripts/apply-event-lap-backfill.mjs` |
| Format Event | Event hanya mengenal fase `qualifying` dan `final`; template 3Q+3F, IFMAR, dan bump-up; dokumen lama dengan `heat`/`2h-final` ditolak dengan pesan jelas. Pratinjau lapangan per kelas dihitung dari peserta aktif. Kualifikasi `ronde → drop → preset → seeding → scoring → tie-break`; final `leg → drop → preset → pembagian grup → scoring → tie-break`. Klasifikasi kualifikasi `points_drop` atau `best_result` (satu hasil terbaik mengikuti rank fase). Final selalu dihasilkan dari kualifikasi, tanpa override manual. Template terkunci setelah jadwal dibuat; pengaturan fase terkunci setelah fase itu aktif atau memiliki hasil | app/events.py, app/static/quickrace.js |
| Bump-up | Format final bertingkat yang terlihat: default 2 driver FIN/DNF teratas naik ke final di atasnya dan start di belakang. Final dijalankan C→B→A; hanya final terbawah yang langsung siap, final atas menunggu feeder. Klasemen A → non-bumper B → non-bumper C, setiap driver sekali. Reset final bawah menghapus bumper dan mengembalikan final atas yang belum dimulai ke `planned`. DNS/DNQ tidak naik | app/events.py, tests/test_events.py |
| Regulasi | Tombol header dan Setup membuka lembar regulasi dari format tersimpan: ringkasan, format/penilaian, kapasitas per kelas, aturan bump-up, dan catatan race day. Cetak/PDF hanya menampilkan lembar regulasi | app/events.py, app/webapp.py, app/static/quickrace.js, app/static/yurlaps-ui.css |
| Publish Event | Tombol **Finalisasi Event** di UI muncul setelah semua sesi tersimpan dan memanggil `POST /api/event/publish`. Backend menolak finalisasi bila ada sesi belum `saved`/`locked`/`published`, sesi tanpa hasil, atau kelas aktif tanpa klasemen. Proyeksi publik live tetap diperbarui otomatis; finalisasi mengisi `published_at`, `results_state="final"`, status `completed`, menandai sesi `published`, dan mengunci semua koreksi | app/events.py, app/webapp.py, app/static/quickrace.js |
| Member | Nama/nick/TTS wajib, foto, mobil/class/transponder; driver offline; konflik transponder ditolak | app/club.py, app/member_sync.py |
| Track | Tambah/edit/hapus, satu track aktif, lebar loop dan min lap detik berlaku race/practice | app/club.py, app/webapp.py |
| Decoder | Biner dibundel, mulai otomatis, backoff 5–60 detik saat decoder gagal/tidak tersedia (bukan restart tiap 5 detik), status aktif/hijau hanya setelah decoder benar-benar mengirim data, sinyal dalam satuan fisik: MER/SNR dB dan RSSI/noise dBFS (tanpa persen), noise decoder realtime dari `noise_power`, gain decoder dapat diatur 0–49 dB (default 20 dB) lewat slider **Gain tuner** dengan konfirmasi, restart decoder terkelola, dan kunci saat sesi berjalan; `/api/decoder/gain` aktif, `/api/settings` menerima `decoder_gain`/`gain`, profil perangkat `{enabled, gain}` dengan migrasi `-g` lama, nilai di luar 0–49 ditolak `400`; log ID/nama/sinyal/hit/passing time, kolom Lintasan terakhir **Kekuatan sinyal** memakai RSSI mentah (`rssi_dbfs`, fallback `rssi`) | app/decoder_manager.py, app/signal_quality.py, app/config.py, app/main.py, app/webapp.py, app/static/quickrace.js |
| Driver WinUSB | Kartu status di halaman Decoder mendeteksi otomatis dua ID decoder yang didukung (`0BDA:2838` dan `0BDA:2832`), memakai VID/PID dan interface yang benar-benar terdeteksi, lalu menunjukkan siap/belum terpasang/decoder belum terhubung. Tombol **Pasang driver** menjalankan seluruh proses `wdi-simple.exe` elevated lewat UAC (dari aplikasi per-user biasa) dengan `--dest` folder sementara unik yang absolut dan `--log 0`, menjeda decoder lalu memeriksa ulang; stdout/stderr dan hasilnya disimpan di `%APPDATA%\YurLaps\driver-install.log`. Pesan dibedakan per kode (UAC batal/timeout/perlu admin, akses folder, katalog hilang/tidak valid `-19` vs katalog valid ditolak, INF, perangkat sibuk, dll). Tanpa wdi-simple, tombol tidak aktif dan Zadig menjadi fallback manual. Driver hanya dapat dihapus lewat Device Manager/pnputil | app/devices.py, app/webapp.py, app/static/quickrace.js, app/static/quickrace.html |
| Installer driver | Installer utama memeriksa driver setelah file disalin: bila decoder belum terhubung pengguna dapat menghubungkan decoder lalu memilih Coba Lagi; bila decoder terdeteksi installer menawarkan pemasangan driver (UAC), membedakan kode 5 (UAC diperlukan/batal/timeout) dari gagal biasa, menyebut lokasi log, dan memeriksa ulang. Langkah ini dilewati pada pembaruan senyap. Installer Inno `-full` memakai mesin YurLaps, membedakan kode keluar yang sama, dan menyebut log yang sama | desktop/build/driver.nsh, installer/stintlab.iss, app/devices.py, app/main.py |
| Gangguan | Setelah 5 detik putus: timing pause/terganggu; clock restart tidak membuat lap palsu | app/race.py |
| Audio | Satu passing satu beep langsung, ignore punya tone berbeda, TTS antre; nama TTS; countdown angka dan horn hanya untuk Grid. Sakelar suara per preset mematikan beep, horn, dan TTS untuk race itu tanpa mengubah setelan jenis pengumuman global. Pengaturan suara memiliki lima tombol tes terpisah: beep passing, beep diabaikan, countdown, horn, dan pengumuman TTS (tanpa tombol Tes suara gabungan). Supertonic 3 lokal offline mendukung Indonesia (`id-ID`) dan Inggris (`en-US`) saja, dengan empat suara bawaan (`F1`–`F2` wanita, `M1`–`M2` pria) yang tidak bergantung pada bahasa TTS; seluruh pengumuman mengikuti bahasa TTS. Kalimat pengumuman tetap, kata bilangan, dan angka countdown 0–15 dirender sekali ke bank suara per versi aset/bahasa/suara (8 paket, 480 klip), dipakai ulang, dan klip yang belum ada diisi malas; hanya nama pembalap yang disintesis saat pertama dipakai (cache). Bank bawaan `app/tts_voices/bank` dicari lebih dulu, lalu bank runtime; pemanasan berjalan di latar belakang saat aplikasi mulai. `tts_rate` 0.7–1.0 dirender pada kecepatan normal di bank lalu diterapkan saat pemutaran dengan nada terjaga (WSOLA untuk audio overlay, `playbackRate` + `preservesPitch` di browser), bukan bagian dari kunci bank/cache. Angka dan waktu lap dieja menjadi kata dalam bahasa tersebut; desimal memakai "koma"/"point" dengan digit pecahan satu per satu dan nama driver tidak diubah. Bila runtime/aset gagal atau tidak tersedia, fallback hanya ke suara browser dengan locale yang persis sama; tanpa suara yang cocok pengumuman dilewati dan tidak memakai suara beraksen lain. Build Windows menyertakan runtime `supertonic==1.3.1` + ONNX Runtime, 11 aset model/voice terpin ukuran + SHA-256, dan bank suara hasil `tools/build_tts_bank.py`; non-Windows tanpa runtime/aset memakai fallback tersebut | app/static/sounds.js, app/static/quickrace.html, app/tts.py, app/overlay_tts.py, app/config.py, tools/fetch_tts_assets.py, tools/build_tts_bank.py, tools/smoke_supertonic.py, tools/engine.spec, .github/workflows/build-windows.yml |
| Konfigurasi TTS | `tts_language` hanya `id-ID`/`en-US` (nilai lain jatuh ke `id-ID`), `tts_voice` dari 4 suara Supertonic (default `M1`; `F3`–`F5` dimigrasi ke `F1`, `M3`–`M5` ke `M1`), `tts_rate` 0.7–1.0 hanya untuk pemutaran (di atas 1.0 membuat pelafalan Supertonic kurang jelas, tidak masuk kunci bank/cache); `tts_voice_map` lama dihapus dan ID suara Piper/Kokoro/asing dimigrasi ke `M1` lalu disimpan sekali | app/config.py, app/tts.py, tests/test_tts.py |
| Teks TTS | `sanitize_tts_text()` menormalisasi NFKD, mengganti simbol umum, membuang karakter kontrol, dan hanya meloloskan karakter yang didukung `unicode_indexer.json` model Supertonic (fallback kategori huruf/angka/tanda diakritik Unicode bila indexer tidak ada/tidak valid/kosong); teks bersih dipakai sebelum cek panjang dan kunci cache sintesis | app/tts.py, tests/test_tts.py |
| Sinkron UI SSE | Server menyiarkan `race_event` (session_id, status, cfg, practice, event) lewat EventBus. Klien menerapkan event berurutan, buffer sebelum baseline polling pertama, memicu polling saat ada gap, mereset watermark/buffer/playback saat sesi baru, dan mengabaikan event basi. UI menerapkan countdown/status/cfg langsung dan merekonsiliasi snapshot HTTP basi (`snapshotMax < eventId`) tanpa memundurkan countdown; polling tetap cadangan; notifikasi selesai hanya sekali | app/race.py, app/webapp.py, app/static/sounds.js, app/static/quickrace.js, tests/test_ui.js |
| Passing pertama | Grid hanya beep. Bergiliran manual menyebut nama. Bergiliran otomatis hanya beep karena nama sudah dipanggil sistem | app/static/sounds.js |
| Announce | Posisi live hanya untuk Grid dan dapat dimatikan; pada Bergiliran posisi live tidak diumumkan dan klasemen akhir tetap diumumkan. Lap/last/finish dan best lap global mengikuti setelan | app/static/sounds.js |
| Waktu suara | Suara waktu habis dan sisa waktu 5 menit, 1 menit, 30 detik, 10 detik. Cakupan sisa waktu: tidak ada, driver pertama, atau semua driver; pada Bergiliran "driver pertama" berarti driver yang paling awal start | app/race.py, app/static/sounds.js, app/static/quickrace.html |
| Hasil | Otomatis sync, offline queue, status tersinkron hanya setelah server; hapus app dan web. Payload hasil memakai total waktu race bila tersedia | app/cloud.py, app/race_upload.py |
| Identitas | Nama/akun snapshot tidak mengikuti pemilik transponder baru | app/club.py, app/race_upload.py |
| PDF | Download PDF asli, leaderboard/data yang sama, header/tabel tidak terpotong, total memakai total waktu race | app/race_report.py |
| Website | Community publik tanpa login, card dapat dibuka, foto club, personal dashboard, top 10 race-only per track, baris hasil Event dapat diperluas untuk detail lap/statistik | repository website |
| Update | Download via website, unduh di aplikasi, larang install saat race aktif/belum disimpan, data dipertahankan; `publish.url` harus `https://www.yurlaps.com/releases/`, bukan URL deployment Vercel | desktop/src/main/updates.js, desktop/package.json |
| Hosting rilis R2 | Installer + blockmap diunggah ke Cloudflare R2; `latest.yml` dan `manifest.json` tetap di `https://www.yurlaps.com/releases/` dan URL installer menunjuk R2, tanpa tautan GitHub | tools/publish_release.mjs, .github/workflows/build-windows.yml, docs/DEPLOY-CLOUDFLARE-R2.md |
| Pengaturan global | Satu halaman Pengaturan dengan empat tab: Umum (bahasa antarmuka ID/EN + Layar Live), Overlay, Suara (pengaturan suara/TTS dipindahkan ke sini), dan Aplikasi (versi + tombol Pembaruan aplikasi). Tidak ada tab Suara mandiri, pemilih bahasa di topbar, atau tombol pembaruan di footer sidebar; overlay bukan pengaturan per sesi | app/static/quickrace.html, app/static/quickrace.js, app/static/i18n.js |
| Layar Live | Jendela Electron kedua di monitor eksternal menampilkan klasemen, clock, dan status sesi realtime lewat SSE `live_state` + `overlay_config` memakai kanvas overlay yang sama dengan pratinjau/video. Operator memilih monitor tujuan, layar penuh, lalu Buka/Tutup Layar Live dari Pengaturan → Umum; jendela utama tetap dipakai operator. Pilihan monitor disimpan di `userData/live-display.json` (preferensi bawaan monitor non-utama non-internal), mengikuti hotplug dan jatuh kembali ke monitor tersedia; menutup jendela utama menutup jendela live dan worker render. Di browser tanpa Electron, Layar Live dibuka sebagai popup | app/live.py, app/static/live.html, app/static/live.js, desktop/src/main/index.js, desktop/src/preload/index.js |
| Overlay MP4 | Hanya dibuat setelah sesi selesai dari timeline tersimpan memakai pengaturan Overlay + Suara global saat render: MP4 H.264 + AAC opsional, 1920×1080, 30 fps, latar kroma hijau `#00b140`, `+faststart`; tanpa WebM transparan/ProRes. Tiga template bawaan (`broadcast`, `minimal`, `motorsport`), pilihan kolom/header/warna/opacity/radius/branding, pratinjau 16:9 memakai renderer kanvas bersama. TTS video mengikuti bahasa, suara, kecepatan, mode posisi, lap, mode/interval best lap, last lap, finish, dan sisa waktu; mencerminkan pengumuman live tanpa beep/horn. Video memuat klasemen berjalan sepanjang sesi dan jeda klasemen akhir singkat tanpa klip rekap terpisah | app/overlay.py, app/overlay_tts.py, app/static/overlay-canvas.js, app/static/overlay-render.html, app/static/overlay-render.js, app/static/overlay-client.js |
| Aksi Simpan overlay | Tombol **Simpan overlay** hanya muncul di halaman sesi Quick Race setelah simpan, footer modal detail di Hasil Quick Race, dan tab Timing Event untuk sesi tersimpan (`data-scope="event_stage"`); tidak ada di Setup/Peserta/Sesi/Klasemen maupun timing aktif/review. Alurnya Simpan overlay → progres → Unduh MP4 + Render ulang; tidak ada popup gaya/TTS di lokasi hasil. Sesi lama tanpa timeline ditolak/dinonaktifkan dengan penjelasan. Tidak ada unggahan video ke website/Supabase | app/static/quickrace.html, app/static/quickrace.js, app/static/overlay-client.js, app/webapp.py, app/timeline.py |
| Timeline & pembersihan | Recorder menyimpan snapshot payload live dan event race dengan offset milidetik selama timing di SQLite skema 22 (tabel timeline + metadata video overlay); migrasi dari skema 21 otomatis dan data lama dipertahankan. Menghapus sesi/Event ikut membersihkan timeline dan berkas overlay. Data tetap lokal | app/timeline.py, app/club.py, app/overlay.py, app/webapp.py |
| Pipeline render & FFmpeg | Jendela renderer Electron tersembunyi (fallback iframe browser) menggambar bingkai 1920×1080 dengan `overlay-canvas.js` bersama, meng-encode H.264 Annex-B lewat WebCodecs `VideoEncoder`, lalu mengirim chunk ke backend lokal; backend menyintesis TTS dan me-mux MP4 dengan FFmpeg (`-c:v copy` + AAC, fallback `libx264`). FFmpeg GPL BtbN diunduh `tools/fetch_ffmpeg.py` sesudah PyInstaller dan sebelum electron-builder ke `desktop/engine/ffmpeg/` bersama `LICENSE.txt` + `SOURCE.txt`, dibundel ke `resources/engine/ffmpeg/`; workflow memeriksa `ffmpeg -version`, `libx264`, dan keberadaan berkas di paket. Tanpa FFmpeg, render ditolak dengan pesan encoder tidak tersedia; source non-Windows memakai `PATH` atau `YURLAPS_FFMPEG` | tools/fetch_ffmpeg.py, app/overlay.py, desktop/src/main/index.js, tools/engine.spec, .github/workflows/build-windows.yml, THIRD-PARTY.md |

## Gerbang tes otomatis

Jalankan `python3 tools/verifikasi_file.py`, `node --check app/static/auth.js`,
`node --check app/static/i18n.js`, `node --check app/static/quickrace.js`,
`node --check app/static/sounds.js`, `node --check app/static/updates.js`,
`node --check app/static/live.js`, `node --check app/static/overlay-canvas.js`,
`node --check app/static/overlay-client.js`, `node --check app/static/overlay-render.js`,
`node --check desktop/src/main/index.js`, `node --check desktop/src/preload/index.js`,
`node tests/test_ui.js`, kemudian seluruh unittest di `tests/` (termasuk
`tests/test_overlay.py` dan `tests/test_ffmpeg_assets.py`). Di repository
website jalankan juga `npm test`, `npm run test:events`, dan `npm run build`.
`verifikasi_file.py` menolak `publish.url` yang bukan `https://www.yurlaps.com/releases/`
atau yang masih memakai domain deployment Vercel, agar rilis tidak kehilangan jalur update.
Script legacy `test_smoke.py`, `test_integration.py`, dan `test_manager.py` juga
harus dijalankan langsung karena sebagian pengujiannya bukan kelas unittest.
CI memeriksa sintaks JavaScript, membangun mesin, mengunduh serta memverifikasi
FFmpeg GPL (termasuk `libx264` dan berkas di paket Electron), memuat UI melalui
Electron (termasuk menu Pengaturan, jembatan preload Layar Live + overlay, dan
API overlay/live lokal), dan memeriksa decoder bisa dieksekusi. Simulator hanya
ada di folder test.

Hasil verifikasi lokal terbaru dilaporkan terpisah oleh agen/CI. Dokumen ini
tidak mengklaim pengujian yang belum dijalankan.

## Penerimaan pada Windows + hardware (masih perlu dijalankan di perangkat)

- Pasang pada Windows 10/11 x64 bersih; buka dengan YurLaps Decoder belum terhubung.
- Hubungkan SDR yang drivernya benar; decoder harus mulai otomatis tanpa aplikasi tambahan.
- Uji driver WinUSB dari kondisi belum terpasang (Device Manager menunjukkan
  tanda seru): halaman Decoder harus menyatakan driver belum terpasang, tombol
  **Pasang driver** aktif, dan UAC muncul. Jalankan dari peluncuran aplikasi
  normal non-admin: seluruh proses `wdi-simple.exe` harus elevated, memakai
  folder `--dest` sementara unik yang absolut (bukan folder relatif bawaan),
  `--log 0`, tanpa `--silent`, serta memakai VID/PID dan interface hasil deteksi.
  Setujui, hubungkan ulang decoder, lalu **Periksa ulang** sampai status menjadi
  siap. Periksa `%APPDATA%\YurLaps\driver-install.log`: berisi perintah, exit
  code 0, status katalog (`ada`, `ukuran`, `valid`), stdout, dan stderr.
- Ulangi deteksi dan pemasangan untuk kedua ID yang didukung (`0BDA:2838` dan
  `0BDA:2832`) tanpa mengubah `config.json`; nilai config lama `driver_pid`
  `0x2838`/`0x2832` juga harus tetap mendeteksi keduanya. Pastikan interface
  `MI_00` dipakai untuk pemasangan composite.
- Batalkan dialog UAC: aplikasi harus menampilkan pesan izin administrator
  (bukan pesan katalog/kebijakan palsu), tidak crash, dan pemasangan dapat
  dicoba lagi. Log harus menunjukkan kode batal/`-14` atau `1223` sesuai
  kejadian, dan decoder tidak boleh dianggap siap sebelum driver benar-benar
  terpasang. Ulangi dengan timeout proses untuk memastikan pesan waktu habis.
- Uji klasifikasi `-19`: bila `usb_device.cat` tidak ada/tidak valid, pesan harus
  menyebut katalog tidak ditemukan/tidak valid dan menyarankan persetujuan UAC;
  bila katalog valid tetapi ditolak Windows, pesan boleh menyebut katalog
  ditolak/kebijakan sistem. Jangan menampilkan klaim “kebijakan sistem menolak
  driver unsigned” untuk kasus katalog yang belum pernah dibuat.
- Jalankan installer utama tanpa decoder terhubung: installer harus
  menampilkan pilihan Coba Lagi/Batal. Hubungkan decoder saat installer masih
  terbuka lalu klik Coba Lagi: installer harus mendeteksi decoder dan
  menawarkan pemasangan driver sampai statusnya siap. Memilih Batal harus
  melewati langkah driver tanpa menggagalkan instalasi.
- Ulangi dengan decoder terhubung tetapi driver belum ada: installer
  menawarkan pemasangan dan statusnya menjadi siap setelah selesai. Batalkan
  dialog UAC: installer harus menampilkan pilihan Coba Lagi/Batal dengan pesan
  izin administrator (kode keluar 5), tidak crash, dan pemasangan dapat dicoba
  lagi tanpa membuka aplikasi lebih dulu; kegagalan biasa (kode 1) harus
  menyebut `%APPDATA%\YurLaps\driver-install.log`.
- Jalankan installer saat driver sudah siap: tidak boleh ada dialog driver dan
  instalasi langsung selesai. Langkah driver tidak boleh menyentuh data pengguna.
- Jalankan pembaruan senyap (mode update): langkah driver harus dilewati tanpa
  dialog. Uji juga installer Inno `-full` pada Windows bersih; langkah driver
  memakai mesin YurLaps dan memberi pesan yang sama.
- Uji paket tanpa wdi-simple: tombol **Pasang driver** tidak aktif dan instruksi
  Zadig manual tampil. Penghapusan driver lewat Device Manager/pnputil tetap
  berfungsi; aplikasi belum menyediakan tombol hapus driver.
- Cabut/pasang saat idle, Practice, dan race; periksa backoff supervisor
  5–60 detik, status decoder jujur (tidak aktif tanpa data), dan penanda
  gangguan. Tidak boleh muncul lap melintasi reset timestamp.
- Uji dua transponder lewat hampir bersamaan, passing terlalu cepat, driver
  bukan peserta, dan driver yang sudah finish: masing-masing bunyi beep; TTS
  tidak saling menimpa. Pada installer Windows, uji lima tombol tes suara
  terpisah dan pastikan Supertonic 3 bawaan benar-benar menghasilkan suara
  untuk pengumuman Indonesia (`id-ID`) dan Inggris (`en-US`) tanpa fallback
  browser; ganti suara `F1`/`F2`/`M1`/`M2` dan pastikan pilihan suara tetap
  berlaku saat bahasa TTS diganti. Uji pengumuman yang mengikuti bahasa TTS
  (bukan hanya label UI). Matikan runtime/aset Supertonic untuk memastikan
  fallback hanya memakai suara browser berlocale sama (`id-ID`/`en-US`), tidak
  pernah locale lain; tanpa suara browser yang cocok, pengumuman dilewati.
- Pasang installer pada Windows 10/11 x64 bersih (tanpa Python/Node/VC++
  runtime terpasang sebelumnya, dan dalam kondisi offline untuk TTS): mesin
  YurLapsEngine.exe harus start, UI memuat `auth.js`/`i18n.js`, 11 aset
  Supertonic terpin dan bank 8 paket ada di bundel, dan Supertonic bersintesis
  lokal untuk `M1`/`id-ID` serta `F1`/`en-US`. Ini belum diverifikasi hanya
  dari tes macOS/Linux.
- Uji migrasi konfigurasi v1.0.3/lebih lama: konfigurasi `en-US` tetap
  berbahasa Inggris; `tts_voice_map` hilang; ID suara Piper/Kokoro/asing
  menjadi `M1`; `F3`–`F5` menjadi `F1` dan `M3`–`M5` menjadi `M1`; bahasa
  tidak valid menjadi `id-ID`; `tts_rate` di luar 0.7–1.0 dijepit dan nilai
  tersimpan bertipe float.
- Uji login lokal: buka UI dengan token di fragmen `#t=` (token hilang dari
  address bar setelah sesi dibuat), periksa cookie `yurlaps_token` HttpOnly +
  SameSite=Lax, tolak Host/Origin asing dan `Sec-Fetch-Site: cross-site`,
  pastikan tautan lama `?t=` dan header `X-YurLaps-Token` tetap bekerja, dan
  Electron tidak dapat dinavigasi ke origin lain.
- Uji detail lap Event di desktop dan website: hasil per driver dapat dibuka
  dari tab Sesi/timing tower/klasemen ronde dan baris website; modal hanya-baca
  menampilkan klasifikasi, status, poin, best round, statistik, dan daftar lap
  dengan selisih best. Event lama tanpa `lap_details` harus tetap terbuka tanpa
  error; setelah backfill terkendali, detail lap muncul dan jumlah lap integer
  tidak berubah. Periksa audit row dan pastikan klien biasa tidak dapat
  memanggil RPC backfill atau membaca tabel audit.
- Uji GO acak aktif/nonaktif, Grid/Bergiliran, Panggilan driver manual/otomatis,
  target jumlah lap/batas waktu, aturan finis lap berjalan/semua lap, Stop manual,
  enam peringkat, Batal Finish, Simpan, Buang, Reset, dan buka ulang aplikasi.
- Uji waktu habis (target waktu): driver yang sudah start tetap LIVE sampai
  crossing terakhir; driver Grid yang belum start menjadi DNS hanya setelah ada
  driver start; tanpa driver start, race menunggu Stop dan semua menjadi DNS;
  Bergiliran non-starter menahan auto-end sampai Stop. Saat waktu habis atau
  Stop manual, starter menjadi FIN bila memenuhi minimum lap ranking atau DNQ
  bila kurang; tidak ada DNF. Pada target jumlah lap, Stop manual membuat starter
  yang belum selesai menjadi DNF atau DNQ bila lap kurang.
- Uji batas ranking dan NC: Best 1 lap, Top3/consecutive 3 lap, Top5/consecutive5
  5 lap; lap estimasi menambah jumlah lap tetapi tidak dipakai untuk pace dan
  memutus rangkaian consecutive; DNF/FIN dengan lap cukup tetap masuk ranking,
  sedangkan DNS tampil sebagai NC di bawah tanpa medali dan starter dengan lap
  nyata kurang berstatus DNQ tanpa klasifikasi.
- Uji status live per driver: driver yang sudah menyelesaikan lap tetapi belum
  melewati garis finis harus tetap LIVE, bukan FIN; FIN baru muncul setelah
  crossing finis (atau penilaian target waktu saat sesi ditutup). Satu driver FIN
  tidak mengubah driver lain yang masih LIVE. Setelah Stop: non-starter DNS;
  target waktu memberi starter FIN/DNQ tanpa DNF; target jumlah lap memberi
  starter tanpa finis DNF atau DNQ bila lap kurang. Buka tooltip `?` di klasemen
  dan detail untuk memastikan penjelasan FIN/LIVE/DNS/DNF/DNQ/NC.
- Uji Bergiliran + target lap dipaksa Selesaikan semua lap; Grid + target lap
  menyediakan kedua mode; non-starter Grid all_laps menahan auto-end.
- Uji koreksi +1/−1, Reset start, Undo, “Lap benar”, warning strip yang tetap
  sampai ditinjau, dan modal simpan yang tidak terbuka otomatis saat warning
  belum selesai. Uji Bergiliran manual dengan dua driver di lintasan: kedua
  clock berjalan dari passing pertama masing-masing, crossing tidak saling
  menolak, dan setiap lap masuk ke transponder yang benar. Buka detail lewat
  baris klasemen, lalu tutup dengan Tutup detail, Escape, dan klik baris yang
  sama. Pastikan passing log tetap mencatat crossing yang diabaikan.
- Uji mobil rusak: pada target jumlah lap biarkan DNF lalu Stop; pada target
  waktu Stop memberi FIN/DNQ sesuai minimum lap; atau Reset start menjadi DNS.
  Pastikan tidak ada status baru dan hasil tersimpan tidak dapat dikoreksi lagi.
- Uji suara waktu habis dan sisa waktu pada batas 5 menit, 1 menit, 30 detik,
  10 detik, serta cakupan driver pertama/semua driver pada Bergiliran.
- Uji countdown nyata di Windows dengan audio aktif: angka 5–15 (termasuk cd=15
  dan cd=5) berjarak tetap 1,5 detik; nada countdown lalu angka dengan jeda
  ±140 ms; angka sudah tersedia dari prewarm/decode sehingga tidak terlambat;
  pengumuman biasa yang sedang berjalan terpotong dan antrean ditahan sampai
  GO; tanpa GO acak horn/clock mulai 1,5 detik setelah angka 1, dengan GO acak
  1,5–3 detik; kegagalan fetch/fallback browser tetap menunggu sisa jeda nada.
  Matikan TTS lokal untuk memastikan fallback yang sama tidak menghilangkan
  jeda nada.
- Uji sinkronisasi SSE di UI: perubahan countdown/status/config muncul tanpa
  menunggu polling 250 ms; snapshot HTTP basi tidak memundurkan countdown atau
  mengembalikan status lama; event replay/basi diabaikan; saat SSE terputus
  polling mengambil alih; sesi baru mereset watermark dan audio; pemberitahuan
  selesai hanya tampil sekali dan membuka ulang sesi done tetap tenang.
- Uji ejaan angka dan waktu di kedua bahasa: countdown 10.500 -> "sepuluh koma
  lima"/"ten point five", 10.505 -> "sepuluh koma lima nol lima"/"ten point
  five zero five", detik bulat tanpa kata desimal; posisi, nomor lap, sisa
  waktu, dan waktu lap dieja; nama driver dengan tanda baca/simbol tidak
  menghasilkan suara aneh. Uji juga teks dengan simbol (mis. `#`, `+`, `×`,
  tanda kutip/tanda hubung) agar tersanitasi sebelum sintesis.
- Putus internet, simpan race/practice, sambungkan kembali, pastikan tidak ganda.
  Hapus hasil dan verifikasi hilang juga pada web setelah sinkronisasi.
- Login sebagai pemilik akun untuk memeriksa dashboard pribadi dan privacy.
  Buka club publik dalam browser tanpa login.
- Periksa PDF dengan nama panjang, banyak peserta, banyak lap, dan beberapa
  halaman. Nama peserta tidak boleh berubah ketika transponder dipindah akun.
- Uji Layar Live di Windows dengan dua monitor (satu internal + satu eksternal/HDMI):
  buka **Pengaturan → Umum**, pilih monitor eksternal, centang layar penuh, lalu
  **Buka Layar Live**. Jendela kedua harus muncul di monitor tujuan menampilkan
  klasemen dan clock realtime saat practice/race berjalan; jendela utama tetap
  dapat dioperasikan. Ganti pilihan monitor saat jendela hidup, cabut/pasang
  kabel monitor (hotplug), dan pastikan jendela berpindah atau jatuh ke monitor
  tersedia. Tutup lalu buka ulang aplikasi: pilihan monitor tetap tersimpan di
  `%APPDATA%\YurLaps\live-display.json`. Tanpa monitor eksternal, pastikan
  fallback monitor tersedia dan tidak crash. Di browser biasa, tombol membuka
  popup Layar Live. Tutup jendela utama: jendela live dan worker render ikut
  tertutup tanpa proses yatim.
- Uji pengaturan global di Windows: empat tab **Umum/Overlay/Suara/Aplikasi**
  tampil; bahasa ID/EN di tab Umum mengganti bahasa antarmuka; tab Suara berisi
  lima tombol tes terpisah dan pengaturan TTS; tab Aplikasi menampilkan versi
  2.0.1 dan tombol **Pembaruan aplikasi**. Pastikan tidak ada tab Suara mandiri,
  pemilih bahasa di topbar, atau tombol pembaruan di footer sidebar.
- Uji TTS v2.0.1 di Windows: tab Suara menampilkan empat suara (`F1`–`F2`
  wanita, `M1`–`M2` pria) dan kecepatan bicara 0.7–1.0. Setelah aplikasi
  dibuka, status Supertonic/bank untuk bahasa dan suara terpilih siap tanpa
  memblokir UI; folder
  `resources\engine\_internal\app\tts_voices\bank\supertonic-3-bc1ccad98fce\`
  memuat paket `id-ID`/`en-US` untuk `F1`/`F2`/`M1`/`M2` (8 paket, 480 klip).
  Putar pengumuman tetap, angka, dan countdown dari bank (tanpa sintesis ulang);
  ubah kecepatan ke 0.8 dan pastikan suara melambat dengan nada terjaga tanpa
  mengubah permintaan bank. Uji nama pembalap baru: disintesis sekali lalu
  dipakai ulang dari cache.
- Uji gain decoder v2.0.1 di Windows: halaman Decoder menampilkan kartu **Gain
  penerima** dengan slider **Gain tuner** 0–49 dB (default 20.0 dB). Geser ke
  nilai baru, pastikan konfirmasi muncul, setujui, lalu pastikan decoder
  dijalankan ulang dengan `-g <nilai>` dan nilai tersimpan setelah aplikasi
  dibuka ulang. Coba nilai di luar 0–49 lewat API (`/api/decoder/gain`,
  `/api/settings`): harus ditolak `400`. Saat sesi berjalan, slider nonaktif dan
  endpoint mengembalikan `409`.
- Uji overlay MP4 di Windows: selesaikan satu sesi Quick Race dan simpan, lalu
  pastikan tombol **Simpan overlay** muncul di halaman sesi; ulangi dari footer
  modal detail **Hasil Quick Race** dan tab **Timing** Event untuk sesi
  tersimpan. Pastikan tombol yang sama tidak muncul di Setup/Peserta/Sesi/
  Klasemen maupun timing aktif/review. Klik **Simpan overlay**: progres berjalan,
  lalu muncul **Unduh MP4** + **Render ulang** (tanpa popup gaya/TTS). Periksa
  berkas hasil: MP4 H.264 + AAC (bila TTS aktif), 1920×1080, 30 fps, latar kroma
  hijau `#00b140` (mudah di-chroma-key), `+faststart`, klasemen berjalan
  sepanjang sesi dan jeda klasemen akhir singkat tanpa klip rekap terpisah.
  Putar di pemutar Windows dan pastikan audio TTS mengikuti pengaturan Suara
  (bahasa, suara, kecepatan, posisi, lap, best lap, last lap, finish, sisa
  waktu) tanpa beep/horn. Uji ketiga template (`broadcast`, `minimal`,
  `motorsport`) dan pratinjau 16:9 di tab Overlay.
- Uji sesi lama tanpa timeline: tombol overlay harus nonaktif/ditolak dengan
  penjelasan bahwa sesi lama belum memiliki timeline; sesi baru harus dapat
  dirender. Hapus sesi/Event yang memiliki overlay dan pastikan baris timeline,
  metadata, serta berkas MP4 di folder overlay ikut terhapus. Pastikan tidak ada
  unggahan video ke website/Supabase (data tetap lokal).
- Uji paket FFmpeg: `resources\engine\ffmpeg\` memuat `ffmpeg.exe`, `LICENSE.txt`,
  dan `SOURCE.txt`; `SOURCE.txt` mencantumkan URL BtbN, nama arsip, dan SHA-256.
  Jalankan `ffmpeg.exe -version` dan pastikan ada `libx264`. Uji dengan
  `YURLAPS_FFMPEG` diarahkan ke biner lain atau tanpa FFmpeg: aplikasi tetap
  berjalan dan render overlay menolak dengan pesan encoder tidak tersedia.
- Uji update dari versi Windows sebelumnya, dengan database berisi data dan
  antrean offline; setelah restart pastikan data tetap tersedia dan skema SQLite
  naik otomatis dari 21 ke 22 tanpa kehilangan data lama.
- Periksa folder aplikasi terpasang: `resources\engine\_internal\licenses\`
  memuat `LICENSE` dan `THIRD-PARTY.md` (dengan pemberitahuan FFmpeg GPL);
  `resources\engine\ffmpeg\` memuat `ffmpeg.exe`, `LICENSE.txt`, `SOURCE.txt`;
  `resources\engine\_internal\vendor\decoder\`
  memuat `LICENSE`, `NOTICES.txt`, `licenses\SOURCES.md`, dan tiga arsip
  source terpin. Halaman Hasil Quick Race tidak menampilkan tombol impor.

## Data dan deployment

Backup `%APPDATA%\YurLaps` sebelum uji update. Data SQLite lokal memakai migrasi
`user_version` transaksional (BEGIN IMMEDIATE/ROLLBACK); versi v2.0.0 dan
v2.0.1 memakai skema 22 (menambah tabel timeline dan metadata video overlay)
dan bermigrasi otomatis dari skema 21 yang dipakai v1.0.3–v1.0.7 tanpa
menghapus data lama.
Token Windows memakai DPAPI. Installer tidak
boleh menghapus folder data untuk melakukan update. Konfigurasi TTS lama
dimigrasi sekali saat dimuat: `tts_voice_map` dihapus, ID suara Piper/Kokoro
atau asing menjadi `M1`, `F3`–`F5` menjadi `F1`, `M3`–`M5` menjadi `M1`,
`tts_language` dinormalisasi ke `id-ID`/`en-US` (tidak valid menjadi `id-ID`),
dan `tts_rate` dijepit ke 0.7–1.0; konfigurasi v1.0.3 dengan `en-US` tetap
berbahasa Inggris. Profil decoder lama yang menyimpan `-g` dimigrasikan ke
`decoder_gain`/profil perangkat `{enabled, gain}` dan nilai di luar 0–49
dijepit ke rentang tersebut saat dimuat.

v0.6.x tidak menambah kolom cloud untuk `random_go` atau `lap_finish_mode`;
sinkronisasi preset tetap memakai kontrak website lama. v1.0.0 menambahkan
alur Event, format bump-up, dan lembar regulasi sepenuhnya di aplikasi; belum
ada migration Supabase baru yang diwajibkan oleh rilis desktop ini. Migration website yang
sudah ada hanya diterapkan jika release website terkait memang memerlukannya;
file source bukan bukti SQL sudah diterapkan. Jangan mereset database lama.

Rilis website yang menyertakan backfill Event (sejak v1.0.3) memerlukan migrasi
`20261226090000_event_lap_details_backfill.sql` (atau bundle
`supabase/APPLY-EVENT-LAP-BACKFILL.sql`) untuk RPC backfill dan tabel audit.
Backfill Event final lama — termasuk GS Autowork — tidak berjalan otomatis: ekspor patch dari database lokal yang berisi Event tersebut memakai
`tools/export_event_lap_backfill.py` (SQLite dibuka hanya-baca), lalu terapkan
dengan service-role key memakai `scripts/apply-event-lap-backfill.mjs` sesuai
`DEPLOY-EVENT-LAP-BACKFILL.md` di repository website. Service-role key tidak
boleh masuk ke aplikasi atau bundle website. Status backfill live belum dapat
diklaim dari tes lokal.

Desktop v2.0.0 menambah migrasi SQL lokal ke skema 22 (tabel timeline dan
metadata video overlay) dan tidak mewajibkan migrasi website baru; data tetap
lokal dan tidak ada video yang diunggah ke website/Supabase. Perubahan rilis
v2.0.0: **Layar Live** (jendela eksternal realtime), **Pengaturan** global empat
tab (Umum/Overlay/Suara/Aplikasi), **Overlay MP4** pasca-race dari timeline
tersimpan dengan aksi **Simpan overlay** di lokasi hasil yang ditentukan, serta
bundling FFmpeg GPL untuk mux H.264 + AAC.

Desktop v2.0.1 tidak menambah migrasi SQL maupun migrasi website; skema SQLite
tetap 22. Perubahan rilis v2.0.1: **bank suara TTS** pra-render untuk 4 suara ×
`id-ID`/`en-US` dengan pemanasan di latar belakang, kecepatan bicara diterapkan
saat pemutaran (bukan di kunci bank/cache), fallback browser hanya untuk locale
yang persis sama, serta **gain decoder 0–49 dB (default 20 dB)** yang dapat
diatur lagi lewat `/api/decoder/gain` dan `/api/settings` dengan profil
perangkat. Penguncian gain 49 dB dari v2.0.0 digantikan; kontrak v2.0.0 lain
(Event hanya `qualifying`/`final`, target waktu tanpa DNF, impor eksternal
dihapus, lisensi/sumber decoder lengkap, Layar Live, overlay MP4) tetap
dipertahankan.

Release website memerlukan installer hasil build Windows, secrets CI yang benar
(termasuk Cloudflare R2 dan Supabase service-role untuk manifest), bucket
release, dan deploy website. Push tag `v2.0.1` hanya membangun artifact;
publikasi ke R2 dan penulisan manifest dilakukan manual lewat workflow_dispatch
dengan `publish_release=true` pada tag `v*` setelah artifact diuji.
`latest.yml` dan `manifest.json` tetap berada di
`https://www.yurlaps.com/releases/` dan harus menunjuk URL installer di
Cloudflare R2, tanpa tautan GitHub. ZIP source bukan installer dan belum menjadi
release hanya dengan disalin ke folder lokal.
