# Hosting installer YurLaps di Cloudflare R2

Tujuan: file `YurLaps-Setup-<versi>.exe` diunduh dari hosting milik sendiri
(Cloudflare R2 lewat domain sendiri `https://dl.yurlaps.com`), bukan dari GitHub
Releases. Link GitHub tidak muncul di tombol download, klik kanan,
`manifest.json`, `latest.yml`, maupun menu Pembaruan.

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
   baca, dan transfer keluar gratis. Installer YurLaps berukuran ratusan MB
   (rilis 1.0.4 sekitar 484 MB karena aset Supertonic 3 TTS ikut dibundel;
   rilis 2.0.0/2.0.1 lebih besar karena menyertakan FFmpeg GPL
   `ffmpeg.exe` di `resources/engine/ffmpeg/` serta bank suara TTS di
   `resources/engine/_internal/app/tts_voices/bank/`), jadi masih muat
   sekitar 20 versi sebelum melewati 10 GB.
3. Catat **Account ID** (biasa terlihat di URL dashboard
   `dash.cloudflare.com/<account-id>/r2/...` atau di halaman **R2 → Overview**
   sisi kanan).

## 3. Buat bucket

1. **R2 → Overview → Create bucket**.
2. Bucket name: `yurlaps-releases` → lokasi **Automatic** → **Create bucket**.
3. Buka bucket → tab **Settings**.

URL `https://pub-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx.r2.dev` (Public Development
URL) **hanya untuk sementara/pengembangan**. Di beberapa jaringan Indonesia
(mis. Telkomsel Internet Baik) DNS `*.r2.dev` diblokir sehingga browser
menampilkan **"Koneksi tidak pribadi"** (`ERR_CERT_AUTHORITY_INVALID`) dan file
tidak bisa diunduh. Untuk produksi, pakai custom domain `https://dl.yurlaps.com`
(langkah 5 dan 6). `r2.dev` boleh tetap aktif dulu sebagai cadangan sampai
custom domain terverifikasi, lalu dimatikan.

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
file di repository. Jika Secret Access Key pernah terkirim ke chat/screenshot,
roll atau revoke token itu lalu buat token baru (**R2 → Overview → Account
Details → API Tokens → Manage → Roll/Revoke**), lalu perbarui secret GitHub
`R2_ACCESS_KEY_ID` dan `R2_SECRET_ACCESS_KEY`.

## 5. Pindahkan DNS `yurlaps.com` ke Cloudflare (sekali saja)

Custom domain R2 harus berada di akun Cloudflare yang sama dengan zone
`yurlaps.com`. Dengan paket Free, DNS domain harus memakai nameserver
Cloudflare (setup penuh), bukan nameserver Vercel.

### 5a. Tambahkan domain ke Cloudflare

1. Cloudflare Dashboard → **Add a domain** → isi `yurlaps.com` → pilih plan
   **Free** → **Continue**.
2. Cloudflare memindai record DNS yang sekarang ada di Vercel. **Cocokkan
   dengan daftar di Vercel → Domains → `yurlaps.com` → DNS Records** (atau
   Project → Settings → Domains → DNS Records). Jangan lanjut sebelum yakin
   semua record penting ada; tambahkan manual yang belum terdeteksi.
3. Record yang harus ada (cek juga nilai persisnya di Vercel):

   | Type | Name | Nilai | Keterangan |
   | --- | --- | --- | --- |
   | A | `@` (apex) | IP Vercel, mis. `216.198.79.1` dan `64.29.17.1` | Website Vercel |
   | A | `www` | IP Vercel | Website Vercel |
   | A | `*` (wildcard) | IP Vercel | Scanner Cloudflare kadang tidak mengimpornya; tambahkan manual bila tidak ada |
   | CNAME | `_domainconnect` | `_domainconnect.vercel-dns.com` | Domain Connect Vercel |
   | CAA | `@` | `0 issue "letsencrypt.org"`, `0 issue "pki.goog"`, `0 issue "sectigo.com"` | Izin penerbitan SSL |
   | MX | `send` | `feedback-smtp.ap-northeast-1.amazonses.com` prioritas 10 | Email Resend (jangan hilang) |
   | TXT | `send` | `v=spf1 include:amazonses.com ~all` | Email Resend (jangan hilang) |
   | TXT | `resend._domainkey` | `p=MIGf...` (salin persis dari Vercel) | DKIM email Resend (jangan hilang) |

   Record lain (TXT/MX/subdomain) yang terlihat di dashboard Vercel juga harus
   ikut disalin. Jika ragu, screenshot daftar Vercel sebelum mengganti
   nameserver.
4. Untuk semua record yang mengarah ke Vercel (`@`, `www`, `*`,
   `_domainconnect`), atur **Proxy status = DNS only (awan abu-abu)**. Jangan
   diproxy oranye: Vercel perlu menerbitkan/memperpanjang sertifikat SSL dan
   CNAME `_domainconnect` harus mengarah langsung ke Vercel.
5. Lanjutkan sampai Cloudflare menampilkan **dua nameserver** yang diberikan,
   misalnya `xxxx.ns.cloudflare.com` dan `yyyy.ns.cloudflare.com`.

### 5b. Ganti nameserver di registrar (Hostinger)

1. Login Hostinger **hPanel → Domains → `yurlaps.com` → DNS / Nameservers →
   Nameservers → Change nameservers** → pilih custom nameservers.
2. Isi dua nameserver Cloudflare dari langkah 5a, lalu **Save**.
3. Tunggu propagasi (biasanya 5–30 menit, maksimal 48 jam) sampai zone di
   Cloudflare berstatus **Active**. Jangan hapus record apa pun di Vercel
   selama masa transisi.
4. Setelah Active, pastikan `https://www.yurlaps.com` tetap bisa dibuka dan
   record email (`send` MX/TXT, `resend._domainkey` TXT) masih ada. Cek juga
   halaman login/reset password website.
5. Setelah yakin semuanya normal, perubahan DNS berikutnya dilakukan di
   Cloudflare, bukan di Vercel. Jika Hostinger punya DNSSEC aktif, nonaktifkan
   dulu sebelum mengganti nameserver (saat panduan ini dibuat tidak ada DS
   record).

## 6. Sambungkan custom domain `dl.yurlaps.com` ke bucket R2

1. Cloudflare Dashboard → **R2 Object Storage → bucket `yurlaps-releases` →
   Settings → Custom Domains → Add**.
2. Isi `dl.yurlaps.com` → **Connect Domain**.
3. Cloudflare otomatis membuat record DNS `dl` (proxied) dan sertifikat SSL.
   Tunggu statusnya **Active** (beberapa menit). Record `dl` ini otomatis
   mengalahkan wildcard `*`; kalau diminta menghapus record `dl` lama, hapus
   hanya record `dl` tersebut, bukan `*`.
4. Uji dari jaringan biasa (termasuk jaringan yang sebelumnya memblokir
   `r2.dev`):
   - `curl -I https://dl.yurlaps.com/YurLaps-Setup-2.0.1.exe` → harus
     `HTTP/1.1 200 OK` dengan `Content-Length` sama dengan ukuran file
     installer di artifact CI/manifest rilis, atau
   - buka di browser → unduhan langsung berjalan tanpa peringatan
     "Koneksi tidak pribadi".

## 7. Tambahkan/perbarui secrets di GitHub

Buka repository `Khasya207/Yurlapsss` → **Settings → Secrets and variables →
Actions**, lalu isi:

| Nama secret | Nilai |
| --- | --- |
| `R2_ACCOUNT_ID` | Account ID Cloudflare |
| `R2_ACCESS_KEY_ID` | Access Key ID dari API token |
| `R2_SECRET_ACCESS_KEY` | Secret Access Key dari API token |
| `R2_BUCKET` | `yurlaps-releases` |
| `R2_PUBLIC_BASE_URL` | `https://dl.yurlaps.com` (tanpa `/` di akhir) |

Secret lama `YURLAPS_SUPABASE_URL` dan `YURLAPS_SUPABASE_SERVICE_ROLE_KEY` tetap
dipakai untuk menulis `latest.yml` dan `manifest.json`.

## 8. Menerbitkan rilis

1. Pastikan perubahan kode (termasuk `.github/workflows/build-windows.yml`)
   sudah di-push ke branch `v1.0`.
2. Buat/mindahkan tag versi (mis. `v2.0.1`) ke commit terbaru, lalu push tag.
   Push tag memicu build Windows; artifact belum dipublikasikan.
3. Setelah build selesai dan diuji, jalankan **Actions → Build Windows → Run
   workflow**, pilih tag `v2.0.1` (bukan branch), centang **publish_release**,
   lalu **Run workflow**.
4. Job publish akan:
   - mengunggah `YurLaps-Setup-<versi>.exe` dan `.blockmap` ke R2;
   - memeriksa URL publik `https://dl.yurlaps.com/YurLaps-Setup-<versi>.exe`
     bisa diakses dan ukurannya cocok (jika gagal, publish berhenti dan
     `latest.yml`/`manifest.json` lama tidak diubah);
   - menulis `latest.yml` dan `manifest.json` dengan URL R2 ke Supabase.
5. Untuk memindahkan manifest yang sudah ada ke domain baru tanpa menaikkan
   versi, jalankan ulang **Run workflow** pada tag versi yang sedang aktif
   (mis. `v2.0.1`) dengan **publish_release** dicentang setelah secret
   `R2_PUBLIC_BASE_URL` diperbarui.

## 9. Verifikasi

- `https://www.yurlaps.com/releases/manifest.json` → `installer.url` harus
  `https://dl.yurlaps.com/YurLaps-Setup-<versi>.exe` (tidak ada `github.com`
  maupun `r2.dev`).
- `https://www.yurlaps.com/releases/latest.yml` → baris `url:` harus URL
  `dl.yurlaps.com`.
- Klik kanan tombol download di halaman `/app`, `/download`, `/timing` → **Copy
  link address** harus URL `dl.yurlaps.com`.
- Unduh installer dari jaringan yang sebelumnya terkena blokir `r2.dev`:
  unduhan harus berjalan dan ukuran file sama dengan artifact CI/manifest
  rilis (ratusan MB).
- Uji update dari aplikasi versi sebelumnya di Windows.

## 10. Setelah custom domain aktif

- Matikan `r2.dev`: **R2 → bucket `yurlaps-releases` → Settings → Public
  access → r2.dev subdomain → Disable**. Lakukan hanya setelah
  `dl.yurlaps.com` terverifikasi dan manifest sudah menunjuk ke sana.
- Roll token R2 jika pernah bocor, lalu perbarui `R2_ACCESS_KEY_ID` dan
  `R2_SECRET_ACCESS_KEY` di GitHub. Publish berikutnya akan memakai token baru.

## Troubleshooting: "Koneksi tidak pribadi" saat klik download

Jika browser menampilkan **"Koneksi tidak pribadi"** /
`ERR_CERT_AUTHORITY_INVALID` saat mengunduh dari `*.r2.dev`, penyebabnya
biasanya DNS `r2.dev` diblokir ISP (mis. Telkomsel Internet Baik mengarahkan
`*.r2.dev` ke IP blokir dengan sertifikat kedaluwarsa), bukan file atau R2-nya.
Bukti cepat: `curl -I https://dl.yurlaps.com/YurLaps-Setup-<versi>.exe` dari
jaringan yang sama harus 200 dan ukurannya benar. Solusi permanennya memakai
custom domain `dl.yurlaps.com` (langkah 5–6) dan memastikan manifest/latest.yml
menunjuk ke sana.

## Menghapus jejak GitHub lama

Aset installer di GitHub Releases lama (`v1.0.2` dan sebelumnya) sudah dihapus
sehingga link `github.com/.../releases/download/...` mengembalikan 404. Untuk
rilis baru, workflow hanya mengunggah installer ke R2. Jangan menghapus
repository karena source code ada di sana.
