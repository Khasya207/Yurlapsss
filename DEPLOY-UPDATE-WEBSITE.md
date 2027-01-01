# Rilis aplikasi YurLaps dari website

Alur update langsung sudah disiapkan untuk Windows:

1. Jalankan migration `repo Yurlaps website: supabase/migrations/20261106180000_yurlaps_release_bucket.sql` dan `20261106193000_yurlaps_activity_and_club_avatar.sql` di Supabase.
2. Tambahkan secrets GitHub Actions `YURLAPS_SUPABASE_URL`, `YURLAPS_SUPABASE_SERVICE_ROLE_KEY`, dan R2 (`R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE_URL`). Service role key dan kredensial R2 hanya dipakai workflow, tidak pernah dimasukkan ke website atau aplikasi. Panduan Cloudflare R2 dari nol ada di `docs/DEPLOY-CLOUDFLARE-R2.md`.
3. Buat/mindahkan tag versi, misalnya `v2.0.0`, lalu push tag ke repository aplikasi. Push tag memicu workflow Windows membuat `YurLaps-Setup-2.0.0.exe`, `latest.yml`, dan `manifest.json`. Publikasi dilakukan manual setelah artifact diuji: jalankan **Actions → Build Windows → Run workflow** pada tag `v2.0.0`, centang `publish_release`. Installer + blockmap diunggah ke Cloudflare R2, sedangkan `latest.yml` + `manifest.json` (berisi URL R2) ditulis ke bucket Supabase `yurlaps-releases`.
4. Website membaca `/releases/manifest.json`, sehingga tombol download tetap berada di domain YurLaps dan file diunduh dari hosting sendiri (bukan GitHub). Aplikasi Electron memeriksa `/releases/latest.yml`, mengunduh installer dari URL R2 di dalamnya, menunggu race selesai, lalu memasang update dan restart tanpa uninstall. Kode aplikasi tidak perlu diubah saat pindah hosting installer.

Versi aplikasi lama yang belum memiliki Electron updater perlu dipasang sekali menggunakan installer terbaru. Setelah itu pembaruan berikutnya dapat dilakukan dari **Pengaturan → Aplikasi → Pembaruan aplikasi**.

## Sinkronisasi otomatis dan timing track

Race tersimpan dan sesi practice yang sudah memiliki lap masuk antrean SQLite. Cloud worker mencoba mengirim setiap 15 detik saat akun leader online; jika jaringan putus, antrean dibiarkan dan dicoba lagi saat koneksi pulih. Tidak perlu menekan tombol unggah.

Pengaturan track berada di aplikasi: satu track dapat ditandai aktif untuk decoder, Quick Race, dan Practice. `Lebar loop` dipakai untuk speed km/h, sedangkan `Minimum waktu lap` memakai detik sebagai satuan input dan berlaku untuk kedua mode.
