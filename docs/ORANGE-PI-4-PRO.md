# YurLaps di Orange Pi 4 Pro (all-in-one, offline)

> **Status dukungan: ditunda dan belum diverifikasi.** Panduan ini hanya
> menyiapkan langkah appliance lokal di Orange Pi 4 Pro (ARM64) untuk backend
> Python + Chromium kiosk + speaker + TTS Supertonic 3 lokal. Repo ini belum
> menyertakan build ARM64 decoder, belum menguji runtime/aset Supertonic di
> ARM64, dan tidak mengklaim appliance ini siap produksi di perangkat tersebut.

Panduan ini memasang YurLaps sebagai appliance lokal di **Orange Pi 4 Pro
(4 GB RAM)**: backend Python + UI Chromium kiosk + speaker + TTS Supertonic 3
lokal untuk bahasa Indonesia (`id-ID`) dan Inggris (`en-US`). Semua data lomba,
hasil, regulasi, dan suara dirancang berjalan tanpa internet. Cloud sync ke
website bersifat opsional dan tidak dipakai untuk TTS.

> Catatan decoder: repo ini membundel `YurLapsDecoder.exe` (Windows x64).
> Backend, layar, speaker, dan TTS dirancang berjalan penuh tanpa cloud, tetapi
> sumber passing RF tetap membutuhkan decoder: sambungkan YurLapsDecoder
> eksternal lewat ZeroMQ atau sediakan biner ARM64 bernama `YurLapsDecoder`
> (lihat bagian [Decoder dan USB](#decoder-dan-usb)).

## Target dan batasan

- Perangkat: Orange Pi 4 Pro 4 GB, Armbian 64-bit (aarch64) dengan desktop
  XFCE/LightDM, Chromium, layar HDMI, dan speaker 3.5 mm/HDMI/USB.
- Runtime: Python virtualenv (`pyzmq==27.2.0`, `reportlab==4.4.9`), Supertonic 3
  lokal opsional untuk bahasa Indonesia/Inggris, dan Chromium kiosk.
  `requirements.txt` hanya memasang paket Supertonic (`supertonic`,
  `onnxruntime`, `numpy`, `soundfile`, `huggingface-hub`) pada Windows Python
  ≥3.12; di Linux/ARM64 tidak dipasang otomatis. Bila runtime, 11 aset, atau
  bank suara tidak tersedia/gagal, aplikasi hanya memakai suara browser dengan
  locale yang persis sama (`id-ID`/`en-US`) sebagai cadangan terakhir dan
  melewati pengumuman bila suara browser yang cocok tidak ada.
- Offline: tidak memerlukan akun, token, atau API cloud. `online_enabled` dan
  `auto_check_updates` dimatikan saat instalasi awal.
- Jangan memakai Raspberry Pi OS / image 32-bit; gunakan Armbian 64-bit.
- Jangan melatih atau melakukan voice cloning. Katalog Supertonic 3 di
  `app/tts.py` berisi 4 suara bawaan (`F1`–`F2` wanita, `M1`–`M2` pria); pilihan
  suara tidak bergantung pada bahasa TTS. Saat konfigurasi dimuat, `tts_voice_map`
  lama dihapus, ID suara Piper/Kokoro/asing menjadi `M1`, `F3`–`F5` menjadi
  `F1`, `M3`–`M5` menjadi `M1`, bahasa tidak valid menjadi `id-ID`, dan
  konfigurasi v1.0.3 dengan `en-US` tetap berbahasa Inggris.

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
  bash docs/orange-pi/setup.sh
```

Yang dilakukan `docs/orange-pi/setup.sh`:

1. Memasang `python3-venv`, `python3-pip`, `curl`, `rsync`, `alsa-utils`,
   `usbutils`, dan Chromium (bila belum ada).
2. Menyalin repo ke `/opt/yurlaps` (kecuali `.git`, `node_modules`, cache).
3. Membuat venv `/opt/yurlaps/.venv` dan memasang `requirements.txt`. Paket
   Supertonic tidak terpasang otomatis di Linux/ARM64; lihat bagian
   [Supertonic TTS lokal](#supertonic-tts-lokal-indonesia--inggris).
4. Menyiapkan `/var/lib/yurlaps`, folder aset Supertonic
   `/var/lib/yurlaps/tts/supertonic`, cache `/var/lib/yurlaps/tts/cache`, serta
   `config.json` awal dengan `online_enabled=false` dan
   `auto_check_updates=false`. Berkas model/voice tidak diunduh otomatis.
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

## Supertonic TTS lokal (Indonesia + Inggris)

TTS hanya memakai Supertonic 3 lokal; tidak ada ElevenLabs/cloud TTS/API key.
Pengumuman mengikuti `tts_language` (`id-ID` atau `en-US`), termasuk countdown,
lap, best lap, posisi, sisa waktu, finish, dan hasil. Katalog suara bawaan
adalah 4 suara (`F1`–`F2` wanita, `M1`–`M2` pria) dan tidak bergantung pada
bahasa TTS. Kalimat pengumuman tetap, kata bilangan, dan angka countdown 0–15
diambil dari bank suara pra-render per bahasa/suara (8 paket, 480 klip); hanya
nama pembalap dan klip bank yang belum ada yang disintesis saat dibutuhkan
(cache). Kecepatan bicara 0.7–1.0 dirender pada 1.0 di bank lalu diterapkan
saat pemutaran dengan nada terjaga. Saat aplikasi mulai, pemanasan bank
berjalan di latar belakang tanpa memblokir UI. Bahasa antarmuka (`ui_language`)
dan bahasa TTS (`tts_language`) tetap pengaturan terpisah. Dukungan ARM64
untuk runtime, aset, dan bank ini masih ditunda dan belum diverifikasi.

### Runtime Supertonic

Di Windows, workflow Build Windows memasang runtime Supertonic beserta
dependensinya, membundel 11 aset terpin, dan membangun bank 8 paket lewat
`tools/build_tts_bank.py`. Di Orange Pi, `pip install -r requirements.txt`
tidak memasang paket tersebut karena marker `sys_platform == "win32"`. Bila
ingin mencoba manual di venv (belum diverifikasi di ARM64), pasang
`supertonic==1.3.1` beserta dependensinya (`onnxruntime`, `numpy`,
`soundfile`, `huggingface-hub`) sesuai ketersediaan wheel untuk perangkat:

```bash
sudo -u orangepi /opt/yurlaps/.venv/bin/pip install "supertonic==1.3.1"
```

Pin versi di `requirements.txt` hanya berlaku untuk build Windows. Jika wheel
`onnxruntime` atau dependensi lain tidak tersedia untuk aarch64, biarkan runtime
tidak terpasang: UI tetap menampilkan status belum siap dan hanya memakai
cadangan suara browser dengan locale yang sama (`id-ID`/`en-US`). Tidak ada
fallback ke locale lain atau layanan cloud.

### Aset model dan suara

- Supertonic 3 membutuhkan 11 berkas yang dipin ke revisi Hugging Face
  `724fb5abbf5502583fb520898d45929e62f02c0b` (`Supertone/supertonic-3`):
  `LICENSE`, enam berkas di `onnx/` (`duration_predictor.onnx`,
  `text_encoder.onnx`, `tts.json`, `unicode_indexer.json`,
  `vector_estimator.onnx`, `vocoder.onnx`), dan empat berkas
  `voice_styles/F1.json`, `F2.json`, `M1.json`, dan `M2.json`. Ukuran dan
  SHA-256 ada di `app/tts_voices/README.md`.
- Berkas tersebut tidak disimpan di repo dan tidak diunduh otomatis oleh
  `setup.sh`. Untuk build Windows, `tools/fetch_tts_assets.py` mengunduh dan
  memverifikasi ukuran + SHA-256 sebelum PyInstaller, lalu
  `tools/build_tts_bank.py` merender bank pengumuman ke
  `app/tts_voices/bank/` agar ikut dibundel.
- Bila mencoba di Orange Pi, arahkan unduhan ke folder aset pengguna
  (`/var/lib/yurlaps/tts/supertonic`, sesuai `YURLAPS_TTS_ASSETS` pada unit
  `yurlaps.service`) lalu verifikasi ulang:

  ```bash
  sudo install -d -o orangepi -g orangepi -m 0750 /var/lib/yurlaps/tts/supertonic
  sudo -u orangepi python3 /opt/yurlaps/tools/fetch_tts_assets.py \
    --dest /var/lib/yurlaps/tts/supertonic
  sudo -u orangepi python3 /opt/yurlaps/tools/fetch_tts_assets.py \
    --dest /var/lib/yurlaps/tts/supertonic --verify-only
  ```

- Alternatif: letakkan aset di `/opt/yurlaps/app/tts_voices/` atau folder yang
  ditunjuk `YURLAPS_TTS_BUNDLED`; backend membaca folder bawaan secara langsung
  tanpa menyalin aset ke folder data pengguna.

### Bank suara pra-render

- Kalimat pengumuman tetap, kata bilangan, dan angka countdown 0–15 dirender
  sekali ke bank berversi `supertonic-3-bc1ccad98fce` (8 paket: `id-ID`/`en-US`
  × `F1`/`F2`/`M1`/`M2`; 480 klip). Kecepatan bicara tidak masuk kunci bank.
- Bank bawaan `app/tts_voices/bank/` dicari lebih dulu, lalu bank runtime
  `/var/lib/yurlaps/tts/bank/`. Klip yang belum tersedia disintesis malas saat
  dibutuhkan dan ditulis hanya ke bank runtime berizin user layanan.
- Setelah runtime dan aset terpasang di Orange Pi, bangun bank ke folder
  bawaan aplikasi (pastikan dapat ditulis user layanan) atau cukup biarkan
  pengisian malas berjalan saat pemakaian:

  ```bash
  sudo -u orangepi /opt/yurlaps/.venv/bin/python /opt/yurlaps/tools/build_tts_bank.py
  sudo -u orangepi /opt/yurlaps/.venv/bin/python /opt/yurlaps/tools/build_tts_bank.py --verify-only
  ```

- `tts.warmup()` menyiapkan mesin dan melengkapi bank untuk bahasa/suara
  terpilih di latar belakang saat backend mulai (`YURLAPS_TTS_WARMUP_SYNC=1`
  untuk menjalankannya sinkron saat diagnosis).

- Tombol **Tes** di kartu Suara memutar contoh singkat. Bila Supertonic belum
  terpasang, aset/bank belum tersedia, atau sintesis gagal, UI hanya memakai
  suara browser dengan locale yang persis sama (`id-ID` atau `en-US`); tanpa
  suara browser yang cocok, pengumuman dilewati.

Setelah memasang runtime dan aset, restart backend:

```bash
sudo systemctl restart yurlaps.service
curl -fsS http://127.0.0.1:8080/api/tts/status
```

Respons status harus menunjukkan bahasa aktif `id-ID` atau `en-US`,
`runtime.available: true`, 4 suara, `selected`, dan status bank
(`bank.present`/`bank.total`, `bank_ready`). Contoh path cache nama pembalap:
`/var/lib/yurlaps/tts/cache`; bank runtime di `/var/lib/yurlaps/tts/bank`.
Anda boleh menghapus isi cache dan bank runtime saat service berhenti (bank
akan diisi ulang); aset di `tts/supertonic/` jangan dihapus.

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

Uji dari UI: **Suara** → lima tombol tes terpisah (beep passing, beep
diabaikan, countdown, horn, pengumuman TTS) dan pilihan suara Supertonic. Jika
Supertonic gagal atau belum terpasang, tes hanya memakai fallback suara browser
dengan locale yang sama (`id-ID`/`en-US`). Kiosk dijalankan dengan flag autoplay
sehingga pengumuman/beep tidak memerlukan interaksi terlebih dahulu. Jika audio
hilang setelah HDMI dicolok ulang, cek ulang default sink dan restart
`yurlaps-kiosk.service`.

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
  regulasi/PDF, atau TTS Supertonic lokal.
- Cloud sync hanya bila diinginkan: aktifkan `online_enabled`, login akun
  melalui menu **Akun → Login melalui website**, dan ikuti
  [docs/CLOUD-SYNC.md](CLOUD-SYNC.md). Login/upload membutuhkan internet dan
  server website yang siap; setelah data awal tersedia, timing tetap offline
  dan antrean sinkronisasi dicoba ulang saat koneksi kembali.
- Jangan menyimpan API key cloud TTS di perangkat; TTS selalu memakai
  Supertonic lokal (atau fallback suara browser dengan locale yang sama), bukan
  layanan cloud.

## Backup, restore, dan upgrade

Data runtime ada di `/var/lib/yurlaps` (SQLite, `config.json`, aset Supertonic
di `tts/supertonic/`, horn kustom, cache club, sesi cloud bila login). Backup
yang konsisten:

```bash
sudo systemctl stop yurlaps.service
sudo install -d -m 0700 /root/yurlaps-backup
sudo tar -C /var/lib -czf "/root/yurlaps-backup/yurlaps-$(date +%F-%H%M).tgz" yurlaps
sudo systemctl start yurlaps.service
```

Salin arsip ke USB/komputer lain secara berkala. Cache TTS
(`/var/lib/yurlaps/tts/cache`) boleh dikecualikan dari backup untuk menghemat
ruang; aset Supertonic di `tts/supertonic/` (termasuk `LICENSE`) sebaiknya
disertakan atau disimpan terpisah agar tidak perlu diunduh ulang. Restore
dilakukan saat service berhenti: ekstrak arsip kembali ke `/var/lib` dan
pastikan kepemilikan `orangepi:orangepi`.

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
- **Supertonic belum terpasang/gagal**: cek `curl /api/tts/status` dan
  `journalctl -u yurlaps.service`; pastikan modul `supertonic` dapat diimpor
  oleh `/opt/yurlaps/.venv/bin/python` dan ke-11 aset ada di
  `/var/lib/yurlaps/tts/supertonic/` serta dapat dibaca user `orangepi`. Ingat
  fallback hanya suara browser dengan locale sama (tanpa suara yang cocok,
  pengumuman dilewati), dan dukungan ARM64 belum diverifikasi.
- **Aset atau suara Supertonic tidak ditemukan**: jalankan
  `python3 tools/fetch_tts_assets.py --dest /var/lib/yurlaps/tts/supertonic
  --verify-only` untuk mencocokkan ukuran + SHA-256; pilihan `tts_voice` harus
  salah satu dari `F1`/`F2`/`M1`/`M2`. Tidak ada unggah suara dari UI. Bila
  bank belum lengkap, jalankan `tools/build_tts_bank.py` atau biarkan klip
  diisi malas saat pemakaian.
- **Decoder tidak terdeteksi**: cek `lsusb`, izin `/dev/bus/usb`, grup
  `plugdev`, dan blacklist DVB-T; untuk decoder LAN cek `zmq_endpoint`,
  `manage_decoder=false`, dan firewall port 5556.
- **RAM/CPU**: 4 GB cukup untuk backend + Chromium kiosk; aset Supertonic
  memakai ruang disk ± 400 MB dan model dimuat saat sintesis pertama. Pantau
  `free -h` dan `journalctl` bila lag. Jangan jalankan dua instance Chromium
  dengan profil kiosk yang sama.

## Checklist verifikasi manual

- [ ] `systemctl is-active yurlaps.service` = `active`, health endpoint OK.
- [ ] Setelah reboot otomatis login desktop, Chromium kiosk terbuka penuh dan
      UI dapat digunakan dengan keyboard/touch.
- [ ] Ganti bahasa antarmuka `id`/`en`: label, dialog, toast, regulasi, dan
      pesan error API mengikuti bahasa tanpa campuran; bahasa TTS tetap
      pengaturan terpisah (`id-ID`/`en-US`) dan pengumuman mengikuti bahasa TTS.
- [ ] Speaker default benar; lima tombol tes suara dan pengumuman TTS terdengar.
- [ ] Runtime Supertonic tersedia (`runtime.available=true`) dengan 11 aset,
      sintesis `id-ID`/`en-US` serta 4 suara, dan bank 8 paket siap (atau klip
      diisi malas tanpa memblokir race); bila runtime/aset/bank gagal, fallback
      suara browser berlocale sama berjalan dan tanpa locale yang cocok
      pengumuman dilewati. Status ini belum diverifikasi di ARM64.
- [ ] Putuskan internet/LAN, reboot: backend, kiosk, timing lokal, simpan
      hasil, regulasi PDF, dan TTS Supertonic (atau fallback browser) tetap
      berjalan; tidak ada error cloud yang menghalangi lomba.
- [ ] Simpan satu sesi latihan/race, buat PDF regulasi, lalu backup dan
      restore data ke folder uji.
- [ ] Sumber decoder (LAN atau biner ARM64 lokal) mengirim passing dan
      tampil di UI; status decoder dan sinyal terlihat.
- [ ] Cloud sync (opsional) diuji terpisah hanya bila fitur itu memang
      diaktifkan; jangan dijadikan syarat operasi offline.
