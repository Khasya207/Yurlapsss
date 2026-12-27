# Hosting installer YurLaps di Cloudflare R2

Tujuan: file `YurLaps-Setup-<versi>.exe` diunduh dari hosting milik sendiri
(Cloudflare R2), bukan dari GitHub Releases. Link GitHub tidak muncul di tombol
download, klik kanan, `manifest.json`, `latest.yml`, maupun menu Pembaruan.

## Yang berubah dan yang tidak

Tidak ada perubahan kode aplikasi. Aplikasi Electron dan mesin Python tetap
membaca alamat lama di domain YurLaps:

- Electron (`desktop/package.json` → `build.publish.url`):
  `https://www.yurlaps.com/releases/` → mengambil `latest.yml`
- Mesin Python (`app/updater.py`): `https://www.yurlaps.com/releases/manifest.json`

Yang berubah hanya isi `latest.yml` dan `manifest.json` saat publish: URL
installer di dalamnya menunjuk ke R2. Kedua file itu tetap disimpan di Supabase
bucket `yurlaps-releases` seperti sebelumnya (dibaca lewat proxy
`https://www.yurlaps.com/releases/...`). Skrip yang mengurusnya:
`tools/publish_release.mjs`.

## 1. Buat akun Cloudflare (gratis)

1. Buka https://dash.cloudflare.com/sign-up lalu daftar dengan email dan kata
   sandi. Verifikasi email.
2. Login ke dashboard Cloudflare.

## 2. Aktifkan R2 (masih dalam kuota gratis)

1. Di sidebar kiri pilih **Storage & databases → R2** (atau **R2 Object
   Storage**).
2. Klik untuk mengaktifkan langganan R2 dan ikuti checkout. Paket ini punya
   kuota gratis bulanan: 10 GB storage, 1 juta operasi tulis, 10 juta operasi
   baca, dan transfer keluar gratis. Installer YurLaps ±104 MB, jadi biayanya
   $0 selama masih di bawah kuota.
3. Catat **Account ID** (biasa terlihat di URL dashboard
   `dash.cloudflare.com/<account-id>/r2/...` atau di halaman **R2 → Overview**
   sisi kanan).

## 3. Buat bucket dan izin publik

1. **R2 → Overview → Create bucket**.
2. Bucket name: `yurlaps-releases` → lokasi **Automatic** → **Create bucket**.
3. Buka bucket → tab **Settings**.
4. Pada **Public Development URL** klik **Enable**, ketik `allow`, lalu
   **Allow**.
5. Salin URL yang muncul, bentuknya:
   `https://pub-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx.r2.dev`

Catatan: URL `r2.dev` adalah URL publik tanpa rate-limit tinggi. Untuk skala
kecil YurLaps sudah cukup dan aman untuk menyembunyikan GitHub. Jika nanti
pengunduhan ramai, lihat bagian [Custom domain](#custom-domain-opsional).

## 4. Buat API token R2 (khusus upload dari GitHub Actions)

1. **R2 → Overview → Manage R2 API Tokens** (atau **API Tokens → Create API
   token**).
2. Permission: **Object Read & Write**.
3. Specify bucket: pilih hanya **yurlaps-releases**.
4. TTL: **Forever** (atau sesuai keinginan; kalau kedaluwarsa, ganti secret
   GitHub).
5. Klik **Create API Token**.
6. Salin dan simpan tiga data:
   - **Access Key ID**
   - **Secret Access Key**
   - **Account ID** (sama dengan langkah 2)

Simpan baik-baik. Jangan pernah masukkan data ini ke website, aplikasi, atau
file di repository.

## 5. Tambahkan secrets di GitHub

Buka repository `Khasya207/Yurlapsss` → **Settings → Secrets and variables →
Actions → New repository secret**, lalu isi:

| Nama secret | Nilai |
| --- | --- |
| `R2_ACCOUNT_ID` | Account ID Cloudflare |
| `R2_ACCESS_KEY_ID` | Access Key ID dari API token |
| `R2_SECRET_ACCESS_KEY` | Secret Access Key dari API token |
| `R2_BUCKET` | `yurlaps-releases` |
| `R2_PUBLIC_BASE_URL` | `https://pub-xxxxxxxx.r2.dev` (tanpa `/` di akhir) |

Secret lama `YURLAPS_SUPABASE_URL` dan `YURLAPS_SUPABASE_SERVICE_ROLE_KEY` tetap
dipakai untuk menulis `latest.yml` dan `manifest.json`.

## 6. Menerbitkan rilis

1. Pastikan perubahan kode (termasuk `.github/workflows/build-windows.yml`)
   sudah di-push ke branch `v1.0`.
2. Buat/mindahkan tag versi (mis. `v1.0.4`) ke commit terbaru, lalu push tag.
   Push tag memicu build Windows.
3. Setelah build selesai dan diuji, jalankan **Actions → Build Windows → Run
   workflow**, pilih branch/tag `v1.0.4`, centang **publish_release**, lalu
   **Run workflow**.
4. Job publish akan:
   - mengunggah `YurLaps-Setup-<versi>.exe` dan `.blockmap` ke R2;
   - memeriksa URL publik R2 bisa diakses dan ukurannya cocok;
   - menulis `latest.yml` dan `manifest.json` dengan URL R2 ke Supabase.

## 7. Verifikasi

- `https://www.yurlaps.com/releases/manifest.json` → `installer.url` harus
  `https://pub-....r2.dev/YurLaps-Setup-<versi>.exe` (tidak ada `github.com`).
- `https://www.yurlaps.com/releases/latest.yml` → baris `url:` harus URL R2.
- Klik kanan tombol download di website → **Copy link address** harus URL R2.
- Uji update dari aplikasi versi sebelumnya di Windows.

## Custom domain (opsional)

Agar URL unduhan memakai domain sendiri, mis. `https://dl.yurlaps.com`:

1. Domain `yurlaps.com` harus dikelola DNS-nya di akun Cloudflare yang sama.
   Saat panduan ini dibuat, nameserver `yurlaps.com` masih di Vercel
   (`ns1.vercel-dns.com`, `ns2.vercel-dns.com`), jadi diperlukan pemindahan DNS
   (salin semua record Vercel ke Cloudflare lalu ganti nameserver di registrar).
   Ini berisiko mengganggu website bila record tidak lengkap — lakukan terpisah
   dengan hati-hati.
2. Di Cloudflare: **R2 → bucket → Settings → Custom Domains → Add**, isi
   `dl.yurlaps.com`, lalu **Connect Domain**.
3. Ganti secret `R2_PUBLIC_BASE_URL` menjadi `https://dl.yurlaps.com`.
4. Terbitkan ulang `latest.yml`/`manifest.json` (atau upload ulang + update
   manifest) supaya URL installer menunjuk ke domain baru. File di R2 tidak perlu
   diunggah ulang bila bucket sama.

## Menghapus jejak GitHub lama

Setelah manifest/latest.yml menunjuk ke R2, aset installer di GitHub Releases
lama (`v1.0.2` dan sebelumnya) masih bisa ditemukan lewat halaman GitHub atau API.
Jika ingin benar-benar tidak bisa ditemukan, hapus aset tersebut atau ubah repo
menjadi private. Jangan menghapus repo sebelum yakin karena source code ada di
sana.
