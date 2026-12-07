# Checklist produksi YurLaps 0.6.1

Dokumen ini adalah kontrak penerimaan paket terbaru. Status "kode tersedia"
menunjukkan implementasi dapat diperiksa di source; bukan bukti bahwa hardware,
Windows, Supabase produksi, atau release website sudah diuji dan dipublikasikan.
Tes otomatis dijalankan oleh workflow Build Windows dan harus hijau sebelum rilis.

## Kontrak yang harus dipenuhi

| Area | Perilaku yang harus diverifikasi | Sumber utama |
|---|---|---|
| Startup | Logo, UI lengkap, Practice paling atas, tanpa data atau login demo | app/static/quickrace.html, app/main.py |
| Akun | Login email/password nyata, nama akun, pilihan club, logout | app/cloud.py, app/webapp.py |
| Practice | Otomatis ketika tidak ada race; sesi per driver; log dikelompokkan per member; detail lap dan statistik lengkap | app/practice.py, app/static/quickrace.js |
| Practice cloud | Sesi selesai masuk antrean, dikirim ke dashboard pribadi; privasi di website | app/race_upload.py, website |
| Preset | CRUD/duplikat; countdown 5–15 dengan jeda tetap 1,5 detik; Random GO; target lap/waktu; finis lap berjalan atau semua lap; Pemicu start manual/otomatis dan jeda panggilan; ranking Result/Best lap/Top 3 average/Top 3 consecutive; penjelasan di form | app/race_config.py, app/static/quickrace.js |
| Preset lama | `rank=position`/`lapsTime`, `random_delay_min/max`, `finish_current_lap`, dan `countdown_step_ms` tetap dapat dibaca; preset baru tidak menawarkan Posisi lintasan | app/race_config.py, app/club.py |
| Timing | Passing pertama baseline dan bukan lap 1; lap pertama adalah passing kedua; Grid memakai clock dan batas waktu global dari GO; Staggered memakai clock dan batas waktu pribadi dari passing pertama tanpa horn | app/race.py |
| Countdown | Angka 5–15 berjarak 1,5 detik. Tanpa Random GO horn/clock mulai tepat 1,5 detik setelah angka 1; dengan Random GO 1,5–3 detik setelah angka 1 | app/race.py, app/static/quickrace.js |
| Target waktu | Tidak ada pilihan berhenti tepat pada batas waktu; waktu habis selalu menyelesaikan lap yang sedang berjalan. Race tetap LIVE sampai setiap driver yang sudah start menyelesaikan lap berjalan; yang belum pernah start menjadi DNS | app/race.py |
| Target lap | Finis di lap berjalan adalah default: driver pertama yang mencapai target memicu driver lain menyelesaikan lap mereka saat itu, sehingga selisih bisa +1/+2 lap. Alternatif Selesaikan semua lap mewajibkan setiap driver mencapai jumlah lap target. Pada Staggered, driver yang belum dipanggil tetap mendapat start dan cukup menyelesaikan lap pertamanya; DNS hanya berlaku untuk Grid yang tidak pernah start | app/race.py |
| Preset | Nama, target, countdown 5–15, Random GO, finis lap, start, pemicu, jeda, ranking, dan sakelar suara per preset. Preset aktif dikenali lewat id, bukan nama; preset yang dihapus dapat dihidupkan lagi oleh sinkronisasi. Pilihan preset belum disimpan setelah aplikasi ditutup | app/race_config.py, app/club.py, app/static/quickrace.js, app/cloud_entities.py |
| Stop manual | Mengakhiri seluruh race. Driver yang sudah start tetapi belum selesai menjadi DNF; driver yang belum pernah start menjadi DNS. Tidak ada tombol DNF per driver | app/race.py, app/static/quickrace.js |
| Finish | Dialog tidak menghentikan race sebelum keputusan; Batal lanjut; Simpan/Buang lalu Reset | app/race.py, app/static/quickrace.js |
| Leaderboard | Result mengurutkan lap lalu total waktu race sampai crossing/finish terakhir; Grid dihitung dari GO, Staggered dari passing pertama masing-masing driver. Posisi emas/perak/perunggu, animasi passing, detail driver, passing log | app/race_results.py, app/static/quickrace.js |
| Hasil lama | Race lama tanpa `result_origin_ts` atau dengan ranking position memakai fallback posisi lintasan dan jumlah lap agar angka historis tidak berubah | app/race_results.py, app/race_import.py |
| Event | Menu, route, dan sinkronisasi Event dihapus dari desktop. Tabel `event_meet` dan data lama dipertahankan; data itu tidak boleh memblokir Quick Race | app/webapp.py, app/cloud.py, app/club.py |
| Member | Nama/nick/TTS wajib, foto, mobil/class/transponder; driver offline; konflik transponder ditolak | app/club.py, app/member_sync.py |
| Track | Tambah/edit/hapus, satu track aktif, lebar loop dan min lap detik berlaku race/practice | app/club.py, app/webapp.py |
| Decoder | Biner dibundel, mulai otomatis, cek/retry 5 detik, noise dBFS, gain, log ID/nama/RSSI/hit/passing time | app/decoder_manager.py, app/main.py |
| Gangguan | Setelah 5 detik putus: timing pause/terganggu; clock restart tidak membuat lap palsu | app/race.py |
| Audio | Satu passing satu beep langsung, ignore punya tone berbeda, TTS antre; nama TTS; countdown angka dan horn hanya untuk Grid. Sakelar suara per preset mematikan beep, horn, dan TTS untuk race itu tanpa mengubah setelan jenis pengumuman global | app/static/sounds.js |
| Passing pertama | Grid hanya beep. Staggered manual menyebut nama. Staggered otomatis hanya beep karena nama sudah dipanggil pemicu | app/static/sounds.js |
| Announce | Posisi live hanya untuk Grid dan dapat dimatikan; pada Staggered posisi live tidak diumumkan dan klasemen akhir tetap diumumkan. Lap/last/finish dan best lap global mengikuti setelan | app/static/sounds.js |
| Waktu suara | Suara waktu habis dan sisa waktu 5 menit, 1 menit, 30 detik, 10 detik. Cakupan sisa waktu: tidak ada, driver pertama, atau semua driver; pada Staggered "driver pertama" berarti driver aktif yang paling awal start | app/race.py, app/static/sounds.js, app/static/quickrace.html |
| Hasil | Otomatis sync, offline queue, status tersinkron hanya setelah server; hapus app dan web. Payload hasil memakai total waktu race bila tersedia | app/cloud.py, app/race_upload.py |
| Identitas | Nama/akun snapshot tidak mengikuti pemilik transponder baru | app/club.py, app/race_upload.py |
| PDF | Download PDF asli, leaderboard/data yang sama, header/tabel tidak terpotong, total memakai total waktu race | app/race_report.py |
| Website | Community publik tanpa login, card dapat dibuka, foto club, personal dashboard, top 10 race-only per track | repository website |
| Update | Download via website, unduh di aplikasi, larang install saat race aktif/belum disimpan, data dipertahankan; `publish.url` harus `https://www.yurlaps.com/releases/`, bukan URL deployment Vercel | desktop/src/main/updates.js, desktop/package.json |

## Gerbang tes otomatis

Jalankan `python3 tools/verifikasi_file.py`, `node --check app/static/quickrace.js`,
`node --check app/static/sounds.js`, kemudian seluruh unittest di `tests/`.
`verifikasi_file.py` menolak `publish.url` yang bukan `https://www.yurlaps.com/releases/`
atau yang masih memakai domain deployment Vercel, agar rilis tidak kehilangan jalur update.
Script legacy `test_smoke.py`, `test_integration.py`, dan `test_manager.py` juga
harus dijalankan langsung karena sebagian pengujiannya bukan kelas unittest.
CI memeriksa sintaks JavaScript, membangun mesin, memuat UI melalui Electron,
dan memeriksa decoder bisa dieksekusi. Simulator hanya ada di folder test.

Hasil verifikasi lokal terbaru dilaporkan terpisah oleh agen/CI. Dokumen ini
tidak mengklaim pengujian yang belum dijalankan.

## Penerimaan pada Windows + hardware (masih perlu dijalankan di perangkat)

- Pasang pada Windows 10/11 x64 bersih; buka dengan SDR belum dicolok.
- Colok SDR yang drivernya benar; decoder harus mulai tanpa openstint.exe manual.
- Cabut/pasang saat idle, Practice, dan race; periksa retry 5 detik dan penanda
  gangguan. Tidak boleh muncul lap melintasi reset timestamp.
- Uji dua transponder lewat hampir bersamaan, passing terlalu cepat, driver
  bukan peserta, dan driver yang sudah finish: masing-masing bunyi beep; TTS
  tidak saling menimpa. Uji voice bahasa Indonesia yang terpasang di Windows.
- Uji Random GO aktif/nonaktif, Grid/Staggered, Pemicu start manual/otomatis,
  target lap/time, finis lap berjalan/semua lap, Stop manual, semua ranking,
  Batal Finish, Simpan, Buang, Reset, dan buka ulang aplikasi.
- Uji waktu habis: driver yang sudah start tetap LIVE sampai crossing terakhir;
  driver yang belum start menjadi DNS; driver yang belum selesai saat Stop
  manual menjadi DNF.
- Uji suara waktu habis dan sisa waktu pada batas 5 menit, 1 menit, 30 detik,
  10 detik, serta cakupan driver pertama/semua driver pada Staggered.
- Putus internet, simpan race/practice, sambungkan kembali, pastikan tidak ganda.
  Hapus hasil dan verifikasi hilang juga pada web setelah sinkronisasi.
- Login sebagai pemilik akun untuk memeriksa dashboard pribadi dan privacy.
  Buka club publik dalam browser tanpa login.
- Periksa PDF dengan nama panjang, banyak peserta, banyak lap, dan beberapa
  halaman. Nama peserta tidak boleh berubah ketika transponder dipindah akun.
- Uji update dari versi Windows sebelumnya, dengan database berisi data dan
  antrean offline; setelah restart pastikan data tetap tersedia.

## Data dan deployment

Backup `%APPDATA%\YurLaps` sebelum uji update. Data SQLite lokal memakai migrasi
`user_version` transaksional (BEGIN IMMEDIATE/ROLLBACK); versi v0.6.1 memakai
skema 12. Token Windows memakai DPAPI. Installer tidak boleh menghapus folder
data untuk melakukan update.

v0.6.x tidak menambah kolom cloud untuk `random_go` atau `lap_finish_mode`;
sinkronisasi preset tetap memakai kontrak website lama. Tidak ada migration
Supabase baru yang diwajibkan oleh rilis desktop ini. Migration website yang
sudah ada hanya diterapkan jika release website terkait memang memerlukannya;
file source bukan bukti SQL sudah diterapkan. Jangan mereset database lama.

Release website memerlukan installer hasil build Windows, secrets CI yang benar,
bucket release, dan deploy website. ZIP source bukan installer dan belum menjadi
release hanya dengan disalin ke folder lokal.
