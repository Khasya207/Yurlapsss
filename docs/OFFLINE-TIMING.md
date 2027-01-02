# YurLaps offline: decoder, race, member, dan hasil

## Data decoder

Menu Decoder mengambil data asli dari `/api/state` dan SSE `decoder_noise`, bukan
log simulasi di browser. Kartu ringkasan menampilkan status, kualitas sinyal
(MER/SNR), noise decoder realtime dari `noise_power`, dan jumlah passing diterima.
Tabel Lintasan terakhir memuat transponder, pembalap (atau "Belum terdaftar"),
dan **Kekuatan sinyal** berupa RSSI mentah (`rssi_dbfs`, fallback `rssi`, atau
`—`). Proses YurLapsDecoder yang berjalan dibedakan dari aliran data yang
benar-benar diterima. Gain decoder (penguatan tuner) dapat diatur 0–49 dB
(default 20 dB) lewat slider **Gain tuner** di menu Decoder atau endpoint
`/api/decoder/gain`; setiap perangkat menyimpan profil `{enabled, gain}`,
perubahan saat sesi berjalan ditolak, dan menyimpan gain menjalankan ulang
decoder terkelola. Restart decoder mengubah epoch timestamp decoder.

Protokol rujukan: [YurLapsDecoder v260830.1](https://github.com/zsellera/YurLapsDecoder/blob/v260830.1/docs/decoder-protocol.md).

## Waktu race

- Semua lap dan urutan hasil memakai timestamp `P` YurLapsDecoder. Tidak ada fallback
  ke jam kedatangan pesan di komputer.
- Grid: GO memakai jam decoder terakhir yang diterima, maksimal berumur 3 detik.
  Ini adalah anchor status/passing terbaru, bukan sinyal GO yang disinkronkan ke
  perangkat; ada ketidakpastian sebesar jeda pelaporan. Nilai anchor dicantumkan
  pada arsip dan PDF. GUI mengumumkan GO setelah API mengonfirmasi start.
- Bergiliran (`start_mode=staggered`): passing pertama setiap pembalap menjadi titik nol, tidak menjadi lap.
- Bergiliran manual dan otomatis memakai clock pribadi per driver. Tidak ada kunci
  driver: beberapa pembalap boleh berada di lintasan bersamaan, dan setiap crossing
  dihitung untuk transponder yang melintas. Panggilan manual/otomatis hanya mengatur
  siapa yang memanggil nama; clock tetap mulai dari passing pertama.
- Segmen start grid masuk lap count dan total waktu, tetapi dikecualikan dari
  statistik pace (best, top3, P80, consistency).
- Timestamp duplikat/lebih tua untuk peserta yang sama dan lintasan di bawah
  minimum lap (1,5 detik untuk race) tidak menggeser acuan.
- Timestamp status mundur menghentikan race; sesi baru diperlukan setelah restart.
- Target waktu: cutoff tetap berdasarkan timestamp decoder. Ada jendela 2 detik
  waktu decoder untuk menerima passing yang difinalisasi setelah cutoff namun
  timestamp-nya masih sebelum cutoff. Passing setelah cutoff tidak menambah lap.
- Data decoder terputus: timer penilaian ditahan; operator dapat menghentikan sesi.
  Timer tidak diteruskan memakai jam komputer.
- Peserta yang sudah mencapai target lap tidak menambah lap lagi.
- Urutan lap/time: jumlah lap menurun, total waktu meningkat, lalu timestamp akhir.
  Mode best/top3/top5/consecutive/consecutive5 memakai statistik yang bersangkutan;
  minimum lap nyata adalah 1/3/5/3/5. Lap estimasi hasil koreksi menambah jumlah
  lap/target tetapi tidak dipakai untuk statistik pace dan memutus rangkaian
  consecutive. Lap gabungan tetap dihitung sebagai lap nyata.

## Status dan klasifikasi

- Belum start: tidak ada label status. Saat sesi masih berjalan, selesai satu
  lap saja bukan bukti finis.
- Sudah start dan masih di lintasan: **LIVE**. **FIN** diberikan setelah
  `finish_decoder_ts` ada atau, pada target waktu, saat sesi ditutup bila lap
  nyata memenuhi minimum peringkat. Status dihitung per driver; pembalap yang
  sudah FIN tetap FIN ketika pembalap lain masih LIVE.
- Saat sesi ditutup (waktu habis, semua driver selesai, atau Stop operator):
  non-starter menjadi **DNS**. Pada target waktu, starter menjadi **FIN** bila
  memenuhi minimum lap ranking atau **DNQ** bila kurang; tidak ada **DNF**. Pada
  target jumlah lap, starter yang belum finis menjadi **DNF** (atau **DNQ** bila
  lap nyata kurang dari minimum ranking) dan starter yang finis menjadi FIN/DNQ.
- **NC** adalah klasifikasi tampilan untuk non-starter (DNS) di bawah tanpa
  medali; starter dengan lap nyata di bawah minimum peringkat berstatus DNQ dan
  tidak diklasifikasikan. NC baru ditampilkan setelah driver start atau race
  selesai.
- Klasemen memakai timing tower dengan badge emas/perak/perunggu untuk tiga
  posisi teratas, gap ke leader, interval ke driver di depan, lap tercepat,
  konsistensi persentase, serta pasangan Rata3 + 3 berurutan. Peringkat top5 dan
  consecutive5 mengganti pasangan itu menjadi Rata5 + 5 berurutan. Tombol `?`
  di klasemen dan detail menjelaskan FIN/LIVE/DNS/DNF/DNQ/NC.

## Kecepatan

Isi **jarak antarkabel loop** dalam meter pada Track: jarak dua kabel penerima
searah gerak mobil, bukan panjang lintasan. Contoh 0,30 m.

`km/h = loop_width_m × 3.600.000 / pass_duration_us`

Contoh 0,30 m dan 90.000 µs menghasilkan 12 km/h. Nilai nol/tidak tersedia tidak
menghasilkan kecepatan. Top speed adalah maksimum sampel passing sah, average
speed adalah rata-rata aritmetik sampel yang tersedia. Hanya tampil di detail
pembalap. Data RF mentah, speed per passing, dan snapshot lebar loop disimpan
bersama hasil agar pengeditan track berikutnya tidak mengubah arsip.

Migrasi v2 menambah `loop_width_m` kosong. Kolom lama `width_m` tetap disimpan
karena sebelumnya berarti keliling track. Isi ulang jarak kabel yang sebenarnya;
angka lama tidak otomatis digunakan untuk speed. Arsip lama yang tidak memiliki
passing duration tidak direkayasa ulang menjadi speed.

## Member tanpa website

Tambah/Edit member bekerja offline, termasuk beberapa ID per pembalap. ID 0 sah;
ID ganda antar-member ditolak. Database baru tidak diisi member/rekor contoh.
Data yang sudah ada di database lama tetap dipertahankan.

Impor member JSON menerima array atau objek `members`, misalnya ekspor yang
nantinya disediakan website. Tidak ada permintaan jaringan atau sinkron otomatis:

```json
{"members":[{"id":"web-123","name":"Budi Santoso","nick":"Budi","kelas":"Mod","mobil":"Xray","transponder":[1615544]}]}
```

ID sumber diarsipkan dengan prefix `web-` agar tidak berbenturan dengan ID lokal.
Impor bersifat transaksional: konflik satu baris membatalkan seluruh impor.
Member impor tetap bisa diedit manual. Kontrak API live www.yurlaps.com belum
tersedia/terverifikasi; tombol impor ini memakai berkas JSON lokal.

## Laporan

History membuka hasil, matriks lap, position progression (peringkat pada tiap
lap selesai), gap to leader, dan distribusi lap (min/max, Q1/Q3, median).
P80 avg adalah rata-rata 80% lap tercepat, jumlah sampel dibulatkan ke atas.
Consistency adalah `max(0, 1 - population_stddev / mean) × 100`.
Saat sesi live, DNS belum dipakai: non-starter tanpa label, starter yang belum
finis berstatus LIVE, dan FIN muncul setelah crossing finis. Setelah sesi
ditutup: non-starter DNS; target waktu memberi starter FIN bila memenuhi minimum
lap ranking atau DNQ bila kurang (tanpa DNF); target jumlah lap memberi starter
tanpa finis DNF atau DNQ bila lap kurang. DNS ditampilkan sebagai NC di bawah
tanpa medali; starter kurang lap berstatus DNQ tanpa klasifikasi, sedangkan
FIN/DNF dengan lap cukup dinilai menurut pace. Koreksi lap manual
(+1/−1/Reset/Undo) tersedia sebelum hasil disimpan atau dibuang.

Export PDF bekerja lokal melalui `/api/races/<id>/pdf`, dengan empat bagian yang
sama. Race panjang/banyak pembalap dapat memakai halaman tambahan. Semua status
sinkron tetap lokal; tombol sinkron tidak menandai sukses tanpa koneksi server.

## Validasi

- `python -m unittest tests.test_race_engine`
- `python tests/test_smoke.py`
- `python tests/test_integration.py`
- `python tests/test_manager.py`

Pengujian receiver memakai publisher ZeroMQ/proses decoder uji. Validasi radio
fisik, driver WinUSB, serta pembacaan transponder di track tetap perlu dilakukan
pada perangkat Windows dan SDR sesungguhnya.
