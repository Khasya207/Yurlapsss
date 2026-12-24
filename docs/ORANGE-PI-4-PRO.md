# YurLaps di Orange Pi 4 Pro (all-in-one, offline)

Panduan ini memasang YurLaps sebagai appliance lokal di **Orange Pi 4 Pro
(4 GB RAM)**: backend Python + UI Chromium kiosk + speaker + Piper TTS lokal.
Semua data lomba, hasil, regulasi, dan suara tetap berjalan tanpa internet.
Cloud sync ke website bersifat opsional dan tidak dipakai untuk TTS.

> Catatan decoder: repo ini membundel `YurLapsDecoder.exe` (Windows x64).
> Backend, layar, speaker, dan Piper di Orange Pi berjalan penuh tanpa cloud,
> tetapi sumber passing RF tetap membutuhkan decoder: sambungkan
> YurLapsDecoder eksternal lewat ZeroMQ atau sediakan biner ARM64 bernama
> `YurLapsDecoder` (lihat bagian [Decoder dan USB](#decoder-dan-usb)).

## Target dan batasan

- Perangkat: Orange Pi 4 Pro 4 GB, Armbian 64-bit (aarch64) dengan desktop
  XFCE/LightDM, Chromium, layar HDMI, dan speaker 3.5 mm/HDMI/USB.
- Runtime: Python virtualenv (`pyzmq==27.2.0`, `reportlab==4.4.9`), Piper
  lokal (`piper_tts`/`piper` Python atau biner `piper`), dan Chromium kiosk.
- Offline: tidak memerlukan akun, token, atau API cloud. `online_enabled` dan
  `auto_check_updates` dimatikan saat instalasi awal.
- Jangan memakai Raspberry Pi OS / image 32-bit; gunakan Armbian 64-bit.
- Jangan melatih atau melakukan voice cloning model Piper di Orange Pi.
  Gunakan voice Piper siap pakai (`.onnx` + `.onnx.json`) untuk `id-ID` dan
  `en-US`.

## Instalasi cepat

Jalankan dari root repo (salin repo ke perangkat lebih dulu jika perlu):

```bash
cd ~/Yurlapsss
sudo YURLAPS_USER=orangepi bash docs/orange-pi/setup.sh
sudo reboot
```

Ganti `YURLAPS_USER` dengan user desktop yang benar bila bukan `orangepi`.
Script dapat diulang untuk perbaikan/upgrade dan **tidak menimpa data** di
`/var/lib/yurlaps`.

Variabel opsional:

```bash
sudo YURLAPS_USER=orangepi \
  YURLAPS_APP_DIR=/opt/yurlaps \
  YURLAPS_DATA_DIR=/var/lib/yurlaps \
  YURLAPS_VENV_DIR=/opt/yurlaps/.venv \
  YURLAPS_PORT=8080 \
  YURLAPS_INSTALL_PIPER=1 \
  bash docs/orange-pi/setup.sh
```

Yang dilakukan `docs/orange-pi/setup.sh`:

1. Memasang `python3-venv`, `python3-pip`, `curl`, `rsync`, `alsa-utils`,
   `usbutils`, dan Chromium (bila belum ada).
2. Menyalin repo ke `/opt/yurlaps` (kecuali `.git`, `node_modules`, cache).
3. Membuat venv `/opt/yurlaps/.venv` dan memasang `requirements.txt`;
   mencoba `pip install piper-tts` bila `YURLAPS_INSTALL_PIPER=1`.
4. Menyiapkan `/var/lib/yurlaps`, folder voice Piper
   `/var/lib/yurlaps/tts/voices`, cache `/var/lib/yurlaps/tts/cache`, serta
   `config.json` awal dengan `online_enabled=false` dan
   `auto_check_updates=false`.
5. Memasang aturan udev RTL-SDR, menambahkan user ke grup `plugdev`, dan
   memasang blacklist modul DVB-T agar dongle tidak diklaim driver TV.
6. Memasang dua unit systemd dari `docs/orange-pi/`:
   `yurlaps.service` (backend, bind `0.0.0.0:8080`) dan
   `yurlaps-kiosk.service` (Chromium kiosk).
7. Mengaktifkan kedua layanan dan menjalankan backend. Kiosk akan muncul
   otomatis setelah sesi desktop/autologin siap.

Setelah reboot, periksa:

```bash
systemctl status yurlaps.service yurlaps-kiosk.service
curl -fsS http://127.0.0.1:8080/api/health
journalctl -u yurlaps.service -f
journalctl -u yurlaps-kiosk.service -f
```

Buka `http://IP-ORANGE-PI:8080/` dari HP/tablet di LAN bila diinginkan. Bila
jaringan tidak dipercaya, isi `access_token` di Pengaturan dan buka URL dengan
`?t=<token>`; sesuaikan juga `YURLAPS_URL` pada unit kiosk.

## Autologin desktop dan layar

Kiosk membutuhkan sesi grafis aktif. Aktifkan autologin user desktop di
Armbian (LightDM: `sudo raspi-config` tidak tersedia; gunakan
`sudo armbian-config` → System → Desktop login/autologin atau konfigurasi
LightDM), lalu reboot. Unit kiosk memakai default:

- `DISPLAY=:0`
- `XAUTHORITY=/home/orangepi/.Xauthority`
- layar penuh Chromium dengan `--kiosk` dan
  `--autoplay-policy=no-user-gesture-required` (supaya WAV TTS/beep dapat
  diputar tanpa klik).

Bila display Anda `:1` atau Wayland/XWayland memakai path lain, edit
`/etc/systemd/system/yurlaps-kiosk.service`, jalankan
`sudo systemctl daemon-reload`, lalu restart layanan. Matikan screen blanking
di Pengaturan Desktop/XFCE (Power Manager) agar layar tidak tidur saat lomba.

## Piper TTS lokal

TTS hanya memakai Piper lokal; tidak ada ElevenLabs/cloud TTS/API key.

### Runtime Piper

Pilih salah satu:

1. **Paket Python di venv** (dicoba otomatis oleh `setup.sh`):
   ```bash
   sudo -u orangepi /opt/yurlaps/.venv/bin/pip install piper-tts
   ```
   Runtime mencari modul `piper_tts` atau `piper` di interpreter service.
2. **Biner Piper aarch64**: ekstrak rilis Piper Linux aarch64 ke
   `/opt/yurlaps/bin/piper` (beserta library pendampingnya) dan pastikan
   executable:
   ```bash
   sudo install -d -o orangepi -g orangepi /opt/yurlaps/bin
   # ekstrak piper + library ke /opt/yurlaps/bin
   sudo -u orangepi chmod +x /opt/yurlaps/bin/piper
   ```
   Unit backend sudah mengisi `YURLAPS_PIPER_BIN=/opt/yurlaps/bin/piper`
   dan `LD_LIBRARY_PATH=/opt/yurlaps/bin:/var/lib/yurlaps/bin`. Alternatif
   lain, set `YURLAPS_PIPER_BIN` ke path biner yang Anda pasang.

Setelah memasang runtime, restart backend:

```bash
sudo systemctl restart yurlaps.service
curl -fsS http://127.0.0.1:8080/api/tts/status
```

Respons status harus menunjukkan `runtime.available=true` dan engine
`python:...` atau `cli:piper`.

### Voice Indonesia dan Inggris

- Dua voice bawaan sudah dibundel di `app/tts_voices/`:
  `id_ID-news_tts-medium` (`id-ID`) dan `en_US-lessac-medium` (`en-US`).
  Saat backend mulai, pasangan `.onnx` + `.onnx.json` yang belum ada disalin
  otomatis ke `/var/lib/yurlaps/tts/voices/` tanpa menimpa file pengguna.
- Voice tambahan (opsional) dapat diunggah lewat menu **Suara** → bagian
  **Voice Piper lokal** (tombol unggah memvalidasi nama file, bahasa, sample
  rate, dan ukuran), atau disalin langsung ke `/var/lib/yurlaps/tts/voices/`.
- Nama file harus diawali `id_`/`id-` untuk Indonesia atau `en_`/`en-` untuk
  Inggris dan harus cocok dengan konfigurasi JSON-nya.
- Pilih voice per bahasa TTS (`tts_voice_map`). Jika belum dipilih, aplikasi
  memakai voice bawaan masing-masing bahasa. Bahasa antarmuka
  (`ui_language`) dan bahasa TTS (`tts_language`) adalah pengaturan terpisah.
- Tombol **Tes** memutar contoh singkat; bila Piper gagal, browser hanya
  memakai fallback suara browser yang locale-nya cocok. Untuk operasi penuh
  offline, pastikan Piper tersedia dan voice kedua bahasa terpasang.

Contoh path cache suara: `/var/lib/yurlaps/tts/cache`. Anda boleh menghapus
isi cache saat service berhenti; file voice di `voices/` jangan dihapus.

## Audio dan speaker

Pastikan output audio default mengarah ke speaker yang terpasang (3.5 mm,
HDMI, atau USB), bukan HDMI yang tidak dipakai. Di sesi desktop:

```bash
pactl list short sinks        # PipeWire/PulseAudio
# atau
wpctl status                  # jika memakai WirePlumber
aplay -l
speaker-test -t sine -f 440 -c 2 -l 1
```

Set sink default, misalnya:

```bash
pactl set-default-sink <nama-sink>
# atau
wpctl set-default <id-sink>
```

Uji dari UI: **Suara → Tes suara YurLaps** dan **Tes** pada voice Piper.
Kiosk dijalankan dengan flag autoplay sehingga pengumuman/beep tidak
memerlukan interaksi terlebih dahulu. Jika audio hilang setelah HDMI
dicolok ulang, cek ulang default sink dan restart `yurlaps-kiosk.service`.

## Decoder dan USB

Backend mendengarkan ZeroMQ pada `zmq_endpoint` (default
`tcp://127.0.0.1:5556`). Ada dua pilihan:

1. **Decoder eksternal di LAN** (paling sederhana bila Orange Pi hanya untuk
   backend + display + speaker): jalankan YurLapsDecoder di komputer lain,
   arahkan ke Orange Pi atau jadikan endpoint TCP decoder dapat dijangkau,
   lalu di Orange Pi set:
   - `zmq_endpoint`: `tcp://IP-DECODER:5556`
   - `manage_decoder`: `false`

   Edit `/var/lib/yurlaps/config.json` saat service berhenti, contoh:

   ```bash
   sudo systemctl stop yurlaps.service
   sudo -u orangepi python3 - <<'PY'
   import json
   from pathlib import Path
   path = Path('/var/lib/yurlaps/config.json')
   cfg = json.loads(path.read_text()) if path.exists() else {}
   cfg['zmq_endpoint'] = 'tcp://192.168.1.50:5556'
   cfg['manage_decoder'] = False
   path.write_text(json.dumps(cfg, indent=2))
   PY
   sudo systemctl start yurlaps.service
   ```

2. **Decoder lokal ARM64**: sediakan biner Linux/ARM64 `YurLapsDecoder`
   (bukan `.exe`) di `/var/lib/yurlaps/bin/YurLapsDecoder` dan pastikan
   executable, atau set `decoder_exe` di config. Manager decoder akan
   mencarinya di folder `bin` data dan `vendor/decoder`. Repo ini belum
   menyertakan build ARM64 decoder; tanpa biner tersebut, gunakan opsi 1.
   Untuk dongle RTL-SDR USB lokal, pastikan aturan udev dan blacklist modul
   sudah terpasang (dilakukan `setup.sh`), lalu reboot:

   ```bash
   lsusb | grep -i 0bda
   ls -l /dev/bus/usb/*/* | head
   groups orangepi   # harus memuat plugdev
   ```

   Aturan udev ada di `docs/orange-pi/99-yurlaps-decoder.rules`; sesuaikan
   `idProduct` dengan `lsusb` bila berbeda. Blacklist modul DVB-T ada di
   `docs/orange-pi/yurlaps-rtl-sdr.conf`. Setelah reboot, cek status decoder
   di menu Decoder dan log `journalctl -u yurlaps.service -f`.

## Offline, cloud sync opsional, dan pembaruan

- Default instalasi: `online_enabled=false`, `auto_check_updates=false`.
  Tidak ada akun atau koneksi cloud yang diperlukan untuk timing, hasil,
  regulasi/PDF, atau TTS Piper.
- Cloud sync hanya bila diinginkan: aktifkan `online_enabled`, login akun
  melalui menu **Akun → Login melalui website**, dan ikuti
  [docs/CLOUD-SYNC.md](CLOUD-SYNC.md). Login/upload membutuhkan internet dan
  server website yang siap; setelah data awal tersedia, timing tetap offline
  dan antrean sinkronisasi dicoba ulang saat koneksi kembali.
- Jangan menyimpan API key cloud TTS di perangkat; TTS selalu Piper lokal.

## Backup, restore, dan upgrade

Data runtime ada di `/var/lib/yurlaps` (SQLite, `config.json`, voice Piper,
horn kustom, cache club, sesi cloud bila login). Backup yang konsisten:

```bash
sudo systemctl stop yurlaps.service
sudo install -d -m 0700 /root/yurlaps-backup
sudo tar -C /var/lib -czf "/root/yurlaps-backup/yurlaps-$(date +%F-%H%M).tgz" yurlaps
sudo systemctl start yurlaps.service
```

Salin arsip ke USB/komputer lain secara berkala. Cache TTS
(`/var/lib/yurlaps/tts/cache`) boleh dikecualikan dari backup untuk menghemat
ruang; voice di `tts/voices` sebaiknya disertakan atau disimpan terpisah.
Restore dilakukan saat service berhenti: ekstrak arsip kembali ke `/var/lib`
dan pastikan kepemilikan `orangepi:orangepi`.

Upgrade aplikasi:

```bash
sudo systemctl stop yurlaps-kiosk.service yurlaps.service
# perbarui source repo, lalu
sudo YURLAPS_USER=orangepi bash docs/orange-pi/setup.sh
sudo reboot
```

Script menyalin ulang aplikasi ke `/opt/yurlaps`, memperbarui venv/unit, dan
mempertahankan `/var/lib/yurlaps`.

## Pemecahan masalah

- **Kiosk hitam/restart terus**: pastikan autologin desktop aktif, cek
  `journalctl -u yurlaps-kiosk.service -n 80`; bila display bukan `:0`, edit
  `DISPLAY`/`XAUTHORITY` di unit kiosk.
- **Chromium tidak ditemukan**: pasang paket `chromium` dari repo Armbian atau
  set `YURLAPS_BROWSER_BIN` di unit kiosk.
- **Tidak ada suara**: cek default sink (`pactl`/`wpctl`), `speaker-test`,
  volume ALSA, dan tes dari menu Suara. Pastikan kiosk dijalankan lewat
  `kiosk.sh` agar flag autoplay aktif.
- **Piper belum terpasang/gagal**: cek `curl /api/tts/status` dan
  `journalctl -u yurlaps.service`; pastikan biner/modul Piper ada dan dapat
  dieksekusi user `orangepi`. Ingat fallback browser bukan Piper.
- **Voice ditolak**: periksa ekstensi `.onnx` + `.onnx.json`, prefix bahasa
  nama file, konfigurasi `audio.sample_rate`, dan ukuran berkas.
- **Decoder tidak terdeteksi**: cek `lsusb`, izin `/dev/bus/usb`, grup
  `plugdev`, dan blacklist DVB-T; untuk decoder LAN cek `zmq_endpoint`,
  `manage_decoder=false`, dan firewall port 5556.
- **RAM/CPU**: 4 GB cukup untuk backend + Chromium kiosk + Piper low/medium;
  pantau `free -h` dan `journalctl` bila lag. Jangan jalankan dua instance
  Chromium dengan profil kiosk yang sama.

## Checklist verifikasi manual

- [ ] `systemctl is-active yurlaps.service` = `active`, health endpoint OK.
- [ ] Setelah reboot otomatis login desktop, Chromium kiosk terbuka penuh dan
      UI dapat digunakan dengan keyboard/touch.
- [ ] Ganti bahasa antarmuka `id`/`en`: label, dialog, toast, regulasi, dan
      pesan error API mengikuti bahasa tanpa campuran; bahasa TTS tetap
      pengaturan terpisah.
- [ ] Speaker default benar; tes nada/beep dan pengumuman TTS terdengar.
- [ ] Runtime Piper tersedia (`runtime.available=true`); voice `id-ID` dan
      `en-US` terpasang, bisa diuji, dan mapping per bahasa benar.
- [ ] Putuskan internet/LAN, reboot: backend, kiosk, timing lokal, simpan
      hasil, regulasi PDF, dan Piper tetap berjalan; tidak ada error cloud
      yang menghalangi lomba.
- [ ] Simpan satu sesi latihan/race, buat PDF regulasi, lalu backup dan
      restore data ke folder uji.
- [ ] Sumber decoder (LAN atau biner ARM64 lokal) mengirim passing dan
      tampil di UI; status decoder dan sinyal terlihat.
- [ ] Cloud sync (opsional) diuji terpisah hanya bila fitur itu memang
      diaktifkan; jangan dijadikan syarat operasi offline.
