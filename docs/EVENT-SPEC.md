# YurLaps Event Specification

Status: kontrak implementasi v1.1. Aplikasi desktop tetap otoritas penuh atas
setup, timing, skor, dan koreksi Event. Website hanya menangani pendaftaran
online dan tampilan publik. Hasil live diproyeksikan otomatis tanpa tombol
publikasi.

## 1. Konsep

```
Event
  ├─ Kelas (referensi katalog class club)
  ├─ Peserta
  ├─ Format Lomba (kualifikasi + final)
  └─ Sesi (satu race per kartu)
```

- **Event** adalah satu hari lomba milik satu club. Event boleh berdiri
  sendiri; kejuaraan belum didukung (`championship_id` selalu `null`).
- **Kelas** diambil dari katalog class club. Event menyimpan `id`, `name`,
  dan `checkin_sensor`; katalog tetap sumber kebenaran.
- **Preset** adalah katalog bersama club. Fase Event menyimpan snapshot nilai
  preset agar hasil lama tidak berubah saat preset diedit.
- **Sesi** adalah satu race yang dijalankan `RaceEngine`. Event memakai
  engine dan tampilan timing yang sama dengan Quick Race, tetapi hasilnya
  tidak masuk Riwayat Quick Race.
- Tab Event: **Setup**, **Peserta**, **Sesi**, **Timing**, **Klasemen**.

## 2. Dokumen Event

```json
{
  "schema_version": 3,
  "id": "event-...",
  "club_id": "club-...",
  "name": "Club Race #4",
  "date": "2026-12-10",
  "status": "draft|registration|registration_closed|scheduled|running|completed",
  "track": {
    "local_id": "track-lokal-atau-null",
    "remote_id": null,
    "name": "Track Name",
    "location": {
      "country_code": "ID",
      "province": "Jawa Barat",
      "city": "Bandung",
      "address": "Alamat jalan",
      "postal_code": ""
    }
  },
  "championship_id": null,
  "classes": [
    {"id": "cls-...", "name": "1/10 Buggy", "checkin_sensor": true}
  ],
  "entries": [
    {
      "id": "entry-...",
      "class_id": "cls-...",
      "member_id": "member-...",
      "account_id": null,
      "name": "Nama",
      "nick": "Panggilan",
      "tts_name": "",
      "transponder": "12345",
      "car_id": "",
      "car_class": "",
      "car_brand": "",
      "car_model": "",
      "status": "registered|approved|checked_in|withdrawn|rejected",
      "source": "online|local",
      "checked_in_at": null,
      "checkin_source": "",
      "race_checkin_at": null,
      "seed": null
    }
  ],
  "entry_conflicts": [],
  "format": {},
  "stages": [],
  "settings": {
    "online_registration": false
  },
  "standings": [],
  "published_qualifying": [],
  "published_standings": [],
  "published_stages": [],
  "published_best_laps": [],
  "published_at": null,
  "results_state": null,
  "results_updated_at": null,
  "registration_closed_at": null,
  "revision": 1
}
```

- Draft boleh belum punya track, kelas, atau peserta. Validasi baru dilakukan
  saat jadwal dibuat dan saat sesi dimulai.
- Siklus status Event: `draft` → `registration` → `registration_closed` →
  `scheduled` → `running` → `completed`. `registration_closed_at` menutup
  pendaftaran online lebih awal tanpa mengubah status.
- `published_qualifying`, `published_standings`, `published_stages`, dan
  `published_best_laps` adalah proyeksi publik yang dihitung ulang otomatis
  dari hasil sesi dan lap valid. `results_state` bernilai `live` atau `final`;
  nilainya `null` selama jadwal sudah ada tetapi belum ada hasil sesi.
  `results_updated_at` mencatat waktu proyeksi terakhir diperbarui.
- `published_at` hanya dipertahankan untuk Event lama. Event baru tidak
  memerlukan publikasi dan tidak pernah dikunci oleh `published_at`.
- `track.local_id` dan `track.remote_id` disimpan berpasangan. Event boleh
  memakai track yang belum ada di katalog website.
- `entries[].status`:
  - `registered` — baru mendaftar / menunggu approve.
  - `approved` — diterima, belum check-in.
  - `checked_in` — sudah check-in dan boleh masuk jadwal.
  - `withdrawn` — mundur; tidak masuk jadwal baru.
  - `rejected` — pendaftaran ditolak.
- Check-in Event (`status = checked_in`) berbeda dari check-in race
  (`race_checkin_at`). Check-in race diisi otomatis saat transponder terdeteksi
  sebelum Start, atau manual dari tab Timing/Peserta.
- `entry_conflicts` berisi bentrok transponder pendaftar online yang harus
  diselesaikan di tab Peserta.
- `source` disimpan sebagai `online` untuk semua pendaftaran dari website.
  Dokumen lama yang masih menulis `guest`, `cloud`, atau `website` dibaca
  ulang sebagai `online`, sehingga badge pending dan approval tetap bekerja.

## 3. Format Lomba

Format berisi daftar fase. Fase yang didukung: `qualifying`, `final`, dan
`heat` (khusus template arsip `2h-final`). Setiap jenis fase hanya boleh
muncul sekali. Final harus menjadi fase terakhir. Minimal satu fase aktif.

### Template format

UI Setup menampilkan template sebagai pilihan utama, bukan menu tersembunyi:

- `3q3f` — 3 ronde kualifikasi + 3 leg final; pilihan aman untuk lomba club.
- `ifmar` — 3 kualifikasi + 3 final dengan drop hasil terburuk.
- `2h-final` — format heat lama + final A/B; disediakan untuk arsip dan
  kompatibilitas, bukan pilihan yang disarankan untuk Event baru.
- `bump-up` — 3 kualifikasi + final bertingkat satu leg; 2 driver teratas
  dari setiap final naik ke final di atasnya.

Template hanya dapat diganti selama Event belum memiliki sesi. Setelah jadwal
dibuat, pilihan format dikunci agar sesi dan hasil yang sudah ada tidak
berubah; operator harus menghapus jadwal lebih dulu. Template juga terkunci
saat Event sedang aktif atau sudah selesai.

Di bawah template, UI menampilkan **perkiraan lapangan** per kelas yang
dihitung langsung dari peserta aktif: jumlah grup/ronde, jumlah final
bertingkat, ukuran grid setelah bumper masuk, dan total sesi. Angka ini
mengikuti fungsi layout yang sama dengan server.

### Bump-up

Bump-up adalah format final yang terlihat, bukan opsi tersembunyi. Template
`bump-up` mengaktifkan `bump_up` pada fase final:

```json
{"enabled": true, "count": 2, "grid": "rear"}
```

Aturan normalisasi:

- `bump_up` hanya sah pada fase `final`.
- Bump-up mewajibkan `sessions = 1` dan `drop.worst = 0`; final bertingkat
  tidak memakai leg ganda atau drop.
- `1 <= count < groups.max`.
- Final bertingkat maksimal 26 tingkat (label A–Z).
- Jumlah final dihitung dari kapasitas:
  `tiers × max - (tiers - 1) × bump >= peserta`.
  Dengan max 8 dan bump 2, kapasitasnya 8/14/20/26 untuk 1/2/3/4 final.
- Setiap final A/B/C menerima `max - bump` finalis langsung. Final terbawah
  menerima sisanya, sehingga grid final bawah + bumper tepat memenuhi `max`.
  Contoh 24 peserta, max 8, bump 2 → C 8, B 8, A 8; setelah bump, B dan A
  masing-masing berisi 10 driver (8 langsung + 2 bumper).
- Layout harus memenuhi `min` di final terbawah. Bila tidak, jadwal ditolak
  dengan pesan yang meminta menambah peserta, menaikkan max, atau mengurangi
  bump.

Urutan lomba dan hasil:

- Final dijalankan dari tingkat terbawah ke A: C → B → A. Final di atas
  berstatus `planned` dan menunggu hasil final bawahnya.
- Setelah hasil final disimpan, `count` driver teratas dengan status `FIN`
  atau `DNF` dipindahkan ke final di atasnya. `DNS`, `DNQ`, dan `DSQ` tidak
  pernah naik.
- Bumper selalu start di belakang finalis langsung. Urutan finalis langsung
  tetap mengikuti klasemen kualifikasi; bumper diurutkan menurut posisi di
  final asalnya.
- Metadata sesi menyimpan `direct_entry_ids` dan `bumpers[]`
  (`entry_id`, `from_stage_id`, `from_group`, `position`). `entry_ids` dan
  `grid` adalah gabungan finalis langsung + bumper.
- Klasemen akhir memakai urutan tingkat: seluruh finalis A, lalu non-bumper
  B, lalu non-bumper C, dan seterusnya. Driver yang naik hanya muncul sekali
  di posisi tertingginya.
- Reset final bawah menghapus bumper yang berasal dari final itu pada final
  di atasnya. Final tujuan yang belum dimulai kembali menjadi `planned` dan
  harus diisi ulang setelah final bawah dijalankan kembali. Reset ditolak
  setelah final di atasnya dimulai.

```json
{
  "id": "ifmar",
  "name": "IFMAR Electric — 3Q + 3 Final",
  "version": 2,
  "phases": [
    {
      "id": "qualifying",
      "name": "Kualifikasi",
      "kind": "qualifying",
      "enabled": true,
      "sessions": 3,
      "target": "time",
      "value": 300,
      "rank": "result",
      "start_mode": "grid",
      "cd": 5,
      "sound": true,
      "random_go": false,
      "stagger_mode": "manual",
      "stagger_gap_ms": 10000,
      "lap_finish_mode": "current_lap",
      "preset_id": null,
      "preset_name": "",
      "points": {"winner": 0, "basis": "round", "table": [],
                 "dnq_mode": "last", "dnq_points": null},
      "groups": {},
      "seed": {"mode": "registration", "best_of": null, "tiebreak": []},
      "drop": {"worst": 1},
      "advance": {"mode": "rank"}
    },
    {
      "id": "final",
      "name": "Final",
      "kind": "final",
      "enabled": true,
      "sessions": 3,
      "target": "time",
      "value": 480,
      "rank": "result",
      "start_mode": "grid",
      "cd": 5,
      "sound": true,
      "random_go": false,
      "stagger_mode": "manual",
      "stagger_gap_ms": 10000,
      "lap_finish_mode": "current_lap",
      "preset_id": null,
      "preset_name": "",
      "points": {"winner": 0, "basis": "round", "table": [],
                 "dnq_mode": "last", "dnq_points": null},
      "groups": {},
      "seed": {"mode": "standings", "best_of": null, "tiebreak": []},
      "drop": {"worst": 1},
      "advance": null
    }
  ]
}
```

`groups` pada contoh di atas hanya placeholder; bentuk sebenarnya ada di
bagian **Grup**.

### Urutan Setup

Kualifikasi:

1. Jumlah ronde
2. Drop worst
3. Preset
4. Seeding
5. Scoring
6. Tie-breaker

Final:

1. Jumlah leg
2. Drop worst
3. Preset
4. Pembagian grup
5. Scoring
6. Tie-breaker

Tidak ada panel `Pengaturan lanjutan`. Field milik preset bersifat read-only
per fase: target, value, rank, finish mode, start mode, stagger mode/gap,
countdown, random GO, dan sound.

### Preset

- Preset dipilih dan diedit dari fase Event (kualifikasi maupun final).
- Preset adalah katalog bersama club. Menyimpan preset dari Event memperbarui
  katalog dan semua fase Event yang memakai preset itu.
- Fase yang sudah punya hasil tidak ikut diubah; snapshot lamanya dipertahankan.
- Preset baru yang dibuat dari sebuah fase Event langsung dipakai oleh fase
  tersebut, kecuali fase itu sudah punya hasil.
- `class_id`/`class_name` milik preset diabaikan di Event.

### Grup

- `min` dan `max` adalah satu pasangan untuk semua ronde dalam fase.
- `max` adalah batas keras; `min` harus terpenuhi agar sesi boleh dimulai.
- Mode `auto`: jumlah grup = `ceil(peserta / max)`.
- Mode `manual`: jumlah grup 1–26.
- `groups.sizing` menentukan pembagian ukuran, terpisah dari distribusi
  urutan peserta:
  - `fill` (default kualifikasi/final): isi grup awal mendekati `max`,
    sisakan `min` untuk grup berikutnya.
  - `even`: bagi rata jumlah peserta ke semua grup.
  - 12 peserta, max 8, min 4 → `fill` 8/4, `even` 6/6.
  - 23 peserta, max 10, min 4 → `fill` 10/9/4, `even` 8/8/7.
- Dokumen lama tanpa `sizing` memakai perilaku lamanya: kualifikasi dan final
  `fill`, heat arsip `even`.
- Distribusi `snake` dan `random` mengatur urutan peserta; `block` memakai
  urutan berurutan. Q1 selalu dibagi berurutan dari urutan seeding awal.
- Ronde kualifikasi secara default menggabungkan seluruh grup dalam satu
  klasemen ronde sebelum memberi poin. `points.basis = group` menilai tiap
  grup sendiri (juara setiap grup mendapat poin juara).
- Final memakai `distribution = block` dari klasemen kualifikasi. Tidak ada
  undian acak dan tidak ada re-seed antar leg.

### Seeding

Kontrol di tab Setup:

- Min/max driver per grup.
- Jumlah grup otomatis atau manual.
- Seeding awal: `urutan pendaftaran` atau `acak`.
- Re-seed: `none`, `second`, atau `all`.
- Seeding scope: `round` atau `group`.
- Round format: `snake`, `block`, atau `random`.
- Group format: `rank`, `reverse`, atau `random`.

Aturan:

- `second` berarti **Hanya ronde kedua**: Q1 → Q2 memakai re-seed, Q3 dan
  ronde berikutnya menyalin susunan Q2.
- `all` me-re-seed setiap ronde dari klasemen ronde sebelumnya.
- `none` menyalin susunan grup ronde sebelumnya.
- Scope `round` menyusun ulang seluruh peserta ke grup baru.
- Scope `group` mempertahankan grup dan hanya mengurutkan ulang isi grup.
- Random memakai seed deterministik dari Event, fase, kelas, dan ronde agar
  hasil undian bisa diulang.
- Kualifikasi selalu memajukan **semua** peserta ke final berdasarkan rank.
  Tidak ada Top N dan tidak ada pemotongan peserta.
- Format `heat` hanya berasal dari template arsip `2h-final` dan tetap boleh
  memakai `top_n_plus_fastest`; fase `qualifying` selalu
  `{"mode": "rank"}`.

Final dipaksa kanonik:

- `distribution = block`
- `reseed = none`, `reseed_scope = group`, `reseed_format = rank`
- `seed.mode = standings`
- `advance = null`

Saat bump-up aktif, `distribution = block` diganti layout final bertingkat di
atas. Final tetap tidak memakai re-seed dan tidak menerima peserta manual.

### Regulasi Event

- `GET /api/event/regulations?id=<event>` mengembalikan lembar regulasi
  dalam bahasa manusia yang diturunkan dari format, track, kelas, dan peserta
  aktif. Tidak ada dokumen regulasi terpisah yang disimpan.
- Lembar berisi: ringkasan Event, format dan penilaian per fase, peserta dan
  kapasitas per kelas, aturan bump-up bila aktif, dan catatan race day.
- UI membuka lembar yang sama dari tombol header **Regulasi** dan tombol
  **Lihat regulasi lengkap** di Setup.
- Tombol **Cetak / PDF** memakai `window.print()`; CSS print hanya
  menampilkan modal regulasi, tanpa tombol atau elemen aplikasi lain.
- Isi lembar selalu mengikuti format tersimpan. Setelah format diubah,
  operator harus menyimpan setup sebelum regulasi mencerminkan format baru.

### Scoring

- `points.table` kosong (default) memakai rumus IFMAR:
  - `points.winner = 0` → 0, 2, 3, 4, …
  - `points.winner = 1` → 1, 2, 3, 4, …
  - Posisi 1 memakai nilai winner; posisi berikutnya memakai nomor posisinya.
- `points.table` berisi daftar poin per posisi, maksimal 100 angka:
  - Contoh `[100, 90, 80, 70]` → P1 100, P2 90, P3 80, P4 70.
  - Posisi melebihi panjang tabel memakai nilai terakhir. DNQ/DNS mode
    `last` juga memakai nilai terakhir.
  - UI menyediakan `IFMAR 0`, `IFMAR 1`, dan `Kustom`, dengan tombol
    `+ 5 posisi`, `− 5 posisi`, dan `Isi ulang IFMAR`.
- `points.basis` hanya untuk kualifikasi:
  - `round` (default): semua grup dalam satu ronde digabung, lalu diberi poin.
  - `group`: setiap grup diberi poin sendiri.
- Kemenangan rendah (low point): total poin terkecil menang.
- DNQ/DNS:
  - `dnq_mode = last` → semua DNQ/DNS mendapat poin posisi terakhir.
  - `dnq_mode = penalty` → semua DNQ/DNS mendapat `dnq_points`.
  - Jika `dnq_points` kosong, fallback ke ukuran field (posisi terakhir).
- Status hasil:
  - `FIN` — finis dan memenuhi ranking.
  - `DNF` — mulai, lap cukup, tetapi ditandai tidak finis.
  - `DNQ` — mulai, tetapi lap kurang dari minimum ranking.
  - `DNS` — tidak pernah mulai.
  - `DSQ`/`NC` lama dilipat menjadi `DNQ`.
- DNQ/DNS tidak dihitung sebagai kemenangan atau best finish.
- Drop worst: `0..(sessions - 1)`. Semua baris boleh menjadi hasil terburuk
  yang dibuang, termasuk DNQ dan DNS.
- Tie-breaker kualifikasi default:
  `points`, `second_points`, `third_points`, `best_round_time`,
  `second_round_time`, `best_lap`, `second_best_lap`, `third_best_lap`,
  `seed`.
- Tie-breaker final default:
  `best_finish`, `best_finish_time`, `second_finish_time`, `wins`, `seed`.
- Urutan tie-breaker bisa diubah operator. Aturan IFMAR: bandingkan poin
  ronde yang dihitung dari yang terbaik, lalu ronde terbaik kedua/ketiga,
  lalu lap/waktu dari ronde dengan poin terbaik, lalu lap tercepat.

### Klasemen

- Kualifikasi: setiap ronde menggabungkan semua grup menjadi satu klasemen
  kelas. Poin ronde, drop worst, dan tie-breaker menghasilkan
  `qualifying_standings` sementara.
- Klasemen Event hanya berasal dari fase final dan diurutkan berdasarkan
  posisi finis final, bukan poin kualifikasi.
- Poin kualifikasi tidak pernah masuk klasemen Event.
- Sebelum ada hasil final, klasemen Event kosong; tab Klasemen menampilkan
  kualifikasi sementara dan pesan bahwa klasemen menunggu hasil final.
- Final A/B/C memakai offset keseluruhan: A1…A8, lalu B1…, lalu C1…
- Jika format tidak punya final, fase terakhir yang punya hasil dipakai
  sebagai klasemen Event.

## 4. Alur Race Day

### Peserta

- Pendaftaran online ON/OFF per Event. ON mengubah status Event menjadi
  `registration`; OFF menjadi `registration_closed`.
- Pendaftar website boleh mendaftar lebih dari satu kelas dalam Event yang
  sama. Form tetap tersedia setelah pendaftaran pertama dan kelas yang sudah
  terdaftar tidak muncul lagi di pilihan.
- Event yang sedang terbuka di aplikasi menyegarkan daftar peserta otomatis
  setiap ~10 detik dan saat jendela kembali aktif, tanpa menutup Event.
  Refresh dilewati saat ada perubahan belum disimpan, dialog terbuka, tab
  Timing aktif, atau operator sedang mengetik di panel detail.
- Tabel peserta per kelas.
- Tambah peserta dari member club atau guest.
- Approve/reject pendaftar online.
- Tampilkan bentrok transponder.
- Check-in sensor per kelas ON/OFF dengan countdown.
- Check-in manual per peserta dan `Check-in semua`.
- Menambah peserta selama jadwal belum dimulai akan mengosongkan jadwal
  lama dan menutup pendaftaran online; UI menampilkan pesan bahwa jadwal
  perlu dibuat ulang. Setelah ada sesi yang dimulai, peserta baru ditolak
  `409` agar hasil lama tidak berubah. Kelas peserta yang sudah masuk jadwal
  juga tidak dapat diubah.

### Sesi

- Kartu sesi hanya menampilkan nama sesi, kelas, ronde/grup, jumlah peserta,
  status, dan tombol Aktifkan/Nonaktifkan.
- Filter kelas tersedia.
- `Buat jadwal` ada di header:
  - pilih semua atau sebagian kelas,
  - peringatkan kelas yang tidak dicentang,
  - jalankan Check-in All,
  - validasi peserta aktif, approval online, check-in, dan duplikat
    transponder sebelum membuat kartu.
- Status sesi:
  `planned → ready → active → live → review → saved → locked → published`.
- `active` berarti sesi dipilih di tab Timing tetapi race belum dimulai.
- Start hanya boleh dari sesi `active`; sesi sebelumnya satu kelas harus
  sudah `saved`/`locked`/`published`.
- Memulai sesi berikutnya mengunci hasil sesi sebelumnya satu kelas.

### Timing

- Tampilan timing Event memakai konsol, clock, klasemen, dan log yang sama
  dengan Quick Race.
- Tidak ada pemilih track/class/preset/peserta di tab Timing.
- Tombol: Start, Stop, Reset, Simpan hasil.
- Sebelum Start, passing hanya menandai check-in race.
- Start menampilkan nama peserta yang belum check-in race dan mendukung
  `force` setelah konfirmasi.
- Stop mengubah sesi menjadi `review`; hasil belum tersimpan.
- Race yang selesai otomatis karena target waktu/lap juga menjadi `review`;
  `Simpan hasil` tetap aktif tanpa menekan Stop.
- Simpan hasil menyimpan `event_stage_result`, menghitung ulang klasemen, dan
  auto-seed ronde/fase berikutnya.
- Sesi `saved`/`locked`/`published` dapat dibuka lagi dari tab Sesi
  (`Lihat hasil`) beserta klasemen dan log lap yang tersimpan.
- Reset hanya tersedia untuk sesi `review`/`saved`, tidak saat ada race lain
  live, dan ditolak setelah ronde berikutnya dimulai.
- Reset paksa mengosongkan hasil sesi dan sesi lanjutan satu kelas yang belum
  dimulai. Final yang sudah dimulai tidak bisa direset dari sesi sebelumnya.
- Quick Race tetap murni Quick Race: tidak ada aksi Event atau live bar. Saat
  Event berjalan, Quick Race hanya menampilkan status terkunci.

### Klasemen

- Tab Klasemen menampilkan klasemen final per kelas.
- Filter kelas tersedia bila Event punya lebih dari satu kelas.
- Kualifikasi sementara ditampilkan terpisah selama final belum selesai.

## 5. Penyimpanan dan Sinkronisasi

Jalur Quick Race:

```
RaceEngine → race/race_driver/race_lap → Riwayat
```

Jalur Event:

```
RaceEngine → event_stage_result/event_lap → kartu Event
```

- `event_stage_result` menyimpan snapshot hasil satu sesi.
- `event_lap` menyimpan lap valid untuk best lap per track.
- Keduanya tidak masuk Riwayat Quick Race.
- Klasemen selalu dihitung ulang dari hasil sesi; tidak ada dokumen klasemen
  terpisah.
- Proyeksi publik diperbarui otomatis setiap kali sesi disimpan, direset,
  dibatalkan, atau dokumen Event disimpan. Tidak ada tombol publikasi.
- `project_public_results()` membangun `published_standings`,
  `published_qualifying`, `published_stages`, dan `published_best_laps` dari
  hasil sesi dan lap valid.
- `results_state` bernilai `live` selama sudah ada hasil tetapi belum semua
  sesi selesai, lalu menjadi `final` otomatis ketika semua sesi tersimpan dan
  memiliki hasil. Saat final, status Event menjadi `completed`.
- `publish_event()` dan `published_at` hanya dipertahankan untuk kompatibilitas
  Event lama; alur baru tidak memanggilnya.
- Entri publik hanya mencakup `registered`, `approved`, dan `checked_in`.
  Entri `withdrawn` dan `rejected` tidak pernah muncul di proyeksi, detail,
  maupun feed.
- Proyeksi membuang transponder, account ID, dan data pribadi lain sebelum
  dokumen dikirim ke website.

### Kontrak website

- Website memakai RPC `list_visible_club_events`,
  `list_public_club_events`, `get_public_club_event`, `apply_club_event`, dan
  `withdraw_club_event_entry`. `save_club_event` hanya dipakai desktop.
- `apply_club_event` menerima `p_class_id text`, sehingga ID kelas desktop
  seperti `cls-...` valid.
- Status Event di website sama dengan desktop: `draft`, `registration`,
  `registration_closed`, `scheduled`, `running`, `completed`.
- Draft dan Event milik club privat tidak muncul di feed global.
- Feed publik membagi Event menjadi bagian pendaftaran dibuka, akan datang,
  live, dan selesai. Lokasi hanya ditampilkan bila tersedia; Event tidak
  dikelompokkan berdasarkan lokasi.
- Website menyediakan ekspor PDF dan CSV peserta, hasil, serta klasemen. CSV
  memakai BOM UTF-8, pemisah titik koma, dan CRLF agar terbuka rapi di Excel.
- Batas lingkup: tanpa notifikasi, tanpa admin Event di web, tanpa
  kejuaraan/series, dan tanpa waitlist/kapasitas.

## 6. Kontrak Live

Payload publik minimal untuk halaman live club dan Event:

```json
{
  "server_time": 1760000000.0,
  "mode": "event|quick|practice",
  "status": "waiting|countdown|live|paused|done",
  "event": {"id": "", "name": ""},
  "stage": {"id": "", "name": "", "kind": "", "group": "", "class_name": ""},
  "track": {"id": "", "name": ""},
  "target": {"type": "time|laps", "value": 0},
  "countdown_ends_at": null,
  "elapsed_ms": 0,
  "remaining_ms": 0,
  "rows": []
}
```

Baris leaderboard:

```json
{
  "pos": 1,
  "name": "Budi",
  "laps": 12,
  "total_ms": 312301,
  "best_ms": 12101,
  "last_lap_ms": 12455,
  "gap_ms": 0,
  "status": "FIN|LIVE|DNF|DNS"
}
```

Tidak boleh ada transponder, account ID, atau log passing di payload publik.

## 7. Test Vector Wajib

1. 23 peserta, max 8, snake → 8/8/7.
2. `min > max` → ditolak.
3. 23 peserta, max 7, min 6 → grup 5 driver → start ditolak.
4. 12 finalis, 3 grup, min 4, max 8, block → 4/4/4.
5. 12 finalis, 4 grup, min 4 → ditolak.
6. 12 peserta, max 10, min 4, block → 8/4; min 2 → 10/2.
7. 23 peserta, max 10, min 4, block → 10/9/4.
8. Q1 12 peserta, max 10, min 4 → 8/4 berurutan dari urutan pendaftaran.
9. IFMAR winner 0 → 0/2/3/4; winner 1 → 1/2/3/4.
10. DNQ dan DNS fixed penalty 50 → keduanya 50.
11. DNS boleh menjadi ronde terburuk yang dibuang.
12. Final 3 leg, drop 1 → total memakai dua leg terbaik.
13. Tie-breaker kualifikasi memakai daftar IFMAR lengkap; final memakai lima
    kriteria final.
14. Re-seed `second`: Q2 berubah, Q3 menyalin Q2.
15. Final dipaksa block, tanpa re-seed, seeding dari klasemen.
16. Klasemen Event kosong sebelum hasil final; setelah final urutannya posisi
    finis final, bukan poin kualifikasi.
17. Q1 boleh direset sebelum Q2 mulai; setelah Q2 mulai Q1 terkunci.
18. Template `bump-up`: 24 peserta, max 8, bump 2 → final C 8, B 8, A 8;
    setelah kualifikasi hanya C yang `ready`, B dan A `planned`.
19. Hasil C disimpan: 2 teratas masuk B sebagai bumper di belakang 8 finalis
    langsung; B menjadi 10 driver dan `ready`. Setelah B disimpan, A menjadi
    `ready` dengan 10 driver.
20. Bump hanya mengambil status `FIN` dan `DNF`; `DNS`, `DNQ`, dan `DSQ`
    dilewati.
21. Klasemen bump-up berisi setiap driver tepat sekali: A, lalu non-bumper B,
    lalu non-bumper C.
22. Reset C menghapus bumper C dari B dan mengembalikan B yang belum dimulai
    menjadi `planned`; reset C ditolak setelah B dimulai.
23. `count >= max` atau kapasitas/min final yang tidak cukup ditolak sebelum
    jadwal dibuat.
24. Lembar regulasi bump-up memuat jumlah final, ukuran grid, aturan FIN/DNF,
    dan urutan klasemen A → B non-bumper → C non-bumper.
25. Satu sesi disimpan tanpa publikasi → `results_state = live`, klasemen live
    terisi, dan `published_at` tetap `null`.
26. Semua sesi tersimpan → `results_state = final` dan status Event menjadi
    `completed` otomatis.
27. Entri `withdrawn`/`rejected` tidak muncul di proyeksi publik; transponder
    dan account ID tidak pernah bocor ke payload anonim.
28. Reset atau pembatalan hasil mengembalikan proyeksi ke kondisi terbaru
    tanpa mengubah data Event lain.
29. Jadwal sudah diproyeksikan ke `published_stages` tetapi belum ada hasil →
    `results_state` tetap `null`; website menampilkan jadwal tanpa label live.
