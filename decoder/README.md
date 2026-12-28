# Decoder YurLaps (YLP-1, AMB / RC Hourglass)

`YurLapsDecoder.exe` adalah decoder YurLaps untuk protokol YLP-1
(`docs/YURLAPS-PROTOCOL-DRAFT.md`) yang juga mendekode transponder AMBrc dan
RC Hourglass ("RC3", lihat `docs/RC3-AMB-NOTES.md`). Keduanya dilaporkan
sebagai `YUL`. Tidak ada kode decoder pihak lain di dalamnya.

Biner **tidak dibangun di repo ini**. Sumber di `native/` adalah salinan
sinkron dari repo `Khasya207/Yurlaps-Decoder` dan dipakai sebagai rujukan,
sedangkan workflow mengambil biner siap pakai dari release yang dipin:

1. `.github/workflows/build-windows.yml` (job `decoder`) mengunduh
   `releases/download/<DECODER_RELEASE_TAG>/YurLapsDecoder-windows-x64.zip`
   milik `Khasya207/Yurlaps-Decoder`,
2. isinya diverifikasi (`--protocol-check`, `NOTICES.txt`) lalu diunggah
   sebagai artifact `yurlaps-decoder`,
3. job `build` menaruhnya di `vendor/decoder/`, lalu
   `tools/siapkan_lisensi_decoder.py` menyalin `LICENSE`, `NOTICES.txt`, dan
   `licenses/` dari folder ini ke `vendor/decoder/` sebelum aplikasi
   dipaketkan.

Untuk memperbarui decoder: buat tag baru di repo decoder, lalu ubah
`DECODER_RELEASE_TAG` di workflow aplikasi ini. Mengganti isi aset pada tag
lama tidak terpakai sampai aplikasi dibangun ulang.

## Lisensi dan sumber

- `LICENSE` — lisensi MIT untuk kode `YurLapsDecoder`.
- `NOTICES.txt` — atribusi lengkap `YurLapsDecoder.exe` dan DLL pihak ketiga
  (`rtlsdr.dll`, `libusb-1.0.dll`, `libzmq.dll`, `libsodium-26.dll`, runtime
  MinGW-w64) beserta lisensinya.
- `licenses/` — teks lisensi lengkap, arsip source terpin
  (`librtlsdr-source.tar.gz`, `libusb-1.0.30-source.tar.gz`,
  `libzmq-4.3.5-source.tar.gz`), dan `SOURCES.md` berisi versi, tautan, serta
  SHA-256.

File-file tersebut wajib ikut ke `vendor/decoder/` dan bundel mesin; workflow
memverifikasinya dengan `python tools/siapkan_lisensi_decoder.py`, termasuk
SHA-256 arsip source, sebelum dan sesudah PyInstaller.

## Keluaran decoder (ZeroMQ `tcp://127.0.0.1:5556`, juga stdout)

```text
P <ts_ms> YUL <id> <rssi_dbfs> <hits> <duration_us> <mer_db>
S <ts_ms> <noise_dbfs> <dc_offset> <frames_received> <frames_processed> <jitter_p95_ms>
```

Baris `H` (satu frame valid) hanya keluar dengan `--debug`. Tidak ada kolom
protokol; YLP-1 dan RC3 sama-sama tampil sebagai `YUL`.

## Argumen yang dipakai aplikasi

`-g <gain_db>`, `-d <serial>`, `-p <port>`, `-b` (bias tee), `-D` (direct
sampling paksa), `--quiet`, `--debug`, `--record file.iq`,
`--list-devices`, `--protocol-check`.

`--protocol-check` mencetak `YURLAPS_YLP1=1`; decoder yang mendukung AMB juga
mencetak `YURLAPS_RC3=1`. Pemeriksaan di `app/decoder_manager.py` hanya
mewajibkan token pertama, jadi decoder lama tetap diterima.

## Deteksi dongle RTL-SDR

RTL-SDR Blog V4 (tuner R828D) dan Blog V4 Lite (tuner R820T, product string
`Blog V4L`) dikenali lewat handle yang sudah dibuka `rtlsdr_open()`
(`rtlsdr_get_usb_strings`) dan dipakai tanpa direct sampling. Dongle RTL2832U
lain memakai direct sampling mode 2; `-D` tetap memaksa mode itu. Baris log
`YurLaps Decoder RX:` mencantumkan `tuner=`, `direct=`, dan `product="..."`
agar hasil deteksi mudah diverifikasi.

## Rekam IQ untuk analisis

`YurLapsDecoder.exe -g 28 --debug --record capture.iq` lalu putar ulang dengan
`YurLapsDecoder.exe --iq capture.iq --debug`. Simulasi IQ tanpa hardware:
`tools/yurlaps_iq_sim.py out.iq --protocol rc3 --ids 2504261`.
