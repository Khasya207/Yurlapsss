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
- Setiap fase hasil normalisasi memiliki `classification.mode`. Default dan
  dokumen lama memakai `points_drop` (Poin + drop terburuk). Hanya
  kualifikasi yang dapat memilih mode 1 hasil terbaik: `best_lap` (Best lap)
  atau `best_round` (Waktu ronde terbaik); final dan heat arsip selalu
  dipaksa `points_drop`.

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
      "advance": {"mode": "rank"},
      "classification": {"mode": "points_drop"}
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
      "advance": null,
      "classification": {"mode": "points_drop"}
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

Langkah **Scoring** kualifikasi memuat pilihan **Mode klasifikasi**:
`Poin + drop terburuk` (default), atau grup `1 hasil terbaik` berisi
`Best lap` dan `Waktu ronde terbaik`. Pada mode 1 hasil terbaik, kontrol
poin, basis poin, dan drop tidak dipakai di tampilan; nilainya tetap tersimpan
bila operator kembali ke mode poin. Final selalu menampilkan mode klasifikasi
read-only `Poin + drop terburuk`.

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
- Ronde kualifikasi mode `points_drop` secara default menggabungkan seluruh
  grup dalam satu klasemen ronde sebelum memberi poin. `points.basis = group`
  menilai tiap grup sendiri (juara setiap grup mendapat poin juara). Mode
  `best_lap`/`best_round` tidak memakai poin.
- Final memakai `distribution = block` dari klasemen kualifikasi. Tidak ada
  undian acak dan tidak ada re-seed antar leg.
- Satu peserta hanya boleh berada di satu grup dalam satu ronde. Aturan ini
  dijaga saat start sesi (ID ganda atau irisan dengan sesi saudara satu
  kelas/fase/ronde ditolak) dan saat memindahkan peserta manual
  (`POST /api/event/stage-entries` otomatis mencabut peserta dari grup asal
  pada ronde yang sama).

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
- Mode klasifikasi kualifikasi tercermin di lembar: `best_lap`/`best_round`
  menulis klasifikasi 1 hasil terbaik, drop diabaikan, poin tidak dipakai,
  dan tie-breaker sesuai mode, tanpa klausul poin/DNQ kualifikasi. Catatan
  race day menyebut peserta manual hanya untuk kualifikasi dan satu grup per
  ronde, serta peserta yang melewatkan ronde kualifikasi dihitung DNS di
  belakang.

### Scoring

- `classification.mode` hanya berlaku untuk kualifikasi:
  - `points_drop` (default, juga dokumen lama; final/heat selalu dipaksa
    ini) — total poin ronde yang dihitung setelah drop terburuk.
  - `best_lap` — satu lap tercepat sah dari semua ronde kualifikasi
    (`best_ms > 0`, status bukan DNS). Ronde tanpa lap sah tidak dihitung.
    Seri dipecah oleh lap tercepat kedua, lalu urutan seeding.
  - `best_round` — satu ronde penuh tercepat dari semua ronde kualifikasi
    dengan kunci waktu ronde (lap terbanyak, lalu total waktu, lalu lap
    tercepat). Ronde sah bila `total_ms` ada, atau `laps > 0` dan `best_ms`
    ada; ronde tidak sah tidak dihitung. Seri dipecah oleh lap tercepat,
    lalu urutan seeding.
  - Nilai mode tak dikenal ditolak saat normalisasi.
- Mode `best_lap`/`best_round` tidak memakai poin maupun drop: poin selalu
  `0` dan `dropped` selalu `0`. Ringkasan menyertakan `classification_mode`,
  `best_round_stage_id`, serta penanda per ronde `counted` (ronde yang masuk
  perhitungan) dan `best_round` (ronde pemenang). Ringkasan mode poin juga
  menyertakan `classification_mode = "points_drop"`.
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
- `points.basis` hanya untuk kualifikasi mode poin:
  - `round` (default): semua grup dalam satu ronde digabung, lalu diberi poin.
  - `group`: setiap grup diberi poin sendiri.
- Arah poin mengikuti tabel: tanpa tabel selalu low point (total terkecil
  menang); tabel kustom naik (mis. 0, 2, 3) low point, tabel turun
  (mis. 100, 90, 80) high point (total terbesar menang).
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
- Drop worst: `0..(sessions - 1)`.
  - Kualifikasi mode poin: ronde DNS (termasuk ronde yang terlewat karena
    masuk terlambat) tidak pernah dibuang. Hanya ronde yang benar-benar
    diikuti yang dapat dibuang, dan minimal satu hasil yang diikuti harus
    tetap dihitung. Jika semua ronde yang diikuti tidak dapat dibuang,
    drop efektif lebih kecil dari `drop.worst`.
  - Final dan heat arsip: semua baris boleh menjadi hasil terburuk yang
    dibuang, termasuk DNQ dan DNS (perilaku lama).
  - Mode `best_lap`/`best_round`: drop diabaikan.
- Tie-breaker kualifikasi default:
  `points`, `second_points`, `third_points`, `best_round_time`,
  `second_round_time`, `best_lap`, `second_best_lap`, `third_best_lap`,
  `seed`. Daftar default ini milik mode poin; mode waktu memakai aturan seri
  di atas.
- Tie-breaker final default:
  `best_finish`, `best_finish_time`, `second_finish_time`, `wins`, `seed`.
- Urutan tie-breaker bisa diubah operator. Aturan IFMAR: bandingkan poin
  ronde yang dihitung dari yang terbaik, lalu ronde terbaik kedua/ketiga,
  lalu lap/waktu dari ronde dengan poin terbaik, lalu lap tercepat.

### Klasemen

- Kualifikasi memakai daftar peserta aktif kelas (`entries` berstatus bukan
  `withdrawn`/`rejected`) sebagai roster; peserta nonaktif tidak pernah
  muncul di klasemen kualifikasi.
- `qualifying_standings` hanya mengembalikan kelas yang sudah memiliki
  minimal satu hasil sesi tersimpan.
- Peserta aktif yang terlambat masuk atau belum check-in tetap tampil di
  klasemen kualifikasi di belakang peserta yang sudah memiliki ronde.
- Ronde kualifikasi yang sudah selesai (punya hasil tersimpan) tetapi tidak
  diikuti peserta menghasilkan baris `DNS` berpoin posisi terakhir untuk
  peserta tersebut. Ronde yang belum dimulai tidak pernah dikarang DNS.
  Jika peserta masih terdaftar di sesi ronde itu yang belum disimpan, ia
  dianggap menunggu, bukan DNS.
- Jika seorang peserta muncul di lebih dari satu sesi/baris pada ronde yang
  sama, klasemen memilih satu baris terbaik menurut metrik ronde (lalu
  urutan sesi/ID sesi); baris ganda tidak dijumlahkan.
- Mode poin: poin ronde, drop terburuk (hanya ronde yang diikuti; DNS tidak
  pernah dibuang; minimal satu hasil diikuti tetap dihitung), dan
  tie-breaker menghasilkan `qualifying_standings` sementara.
- Mode `best_lap`/`best_round`: peringkat dari satu hasil terbaik sesuai
  aturan seri mode; poin, drop, dan basis grup tidak dipakai.
- Klasemen Event hanya berasal dari fase final dan diurutkan berdasarkan
  posisi finis final, bukan poin kualifikasi. Final/heat selalu mode poin dan
  tidak memakai roster kualifikasi.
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
- Check-in manual per peserta dan `Check-in semua`. Check-in manual
  (`/api/event/entry-status` action `checkin` atau `/api/event/checkin`)
  mengisi `race_checkin_at`, status `checked_in`, dan `checkin_source`.
- Menambah peserta tidak mengosongkan jadwal lama maupun menutup pendaftaran
  online: jadwal yang ada dipertahankan dan `/api/event/save` mengembalikan
  `schedule_cleared: false`. Peserta baru boleh ditambahkan kapan saja,
  termasuk setelah jadwal dibuat atau race dimulai; peserta baru masuk roster
  kualifikasi aktif, dan bila ditambahkan setelah ronde lewat ia tampil di
  belakang dengan ronde yang terlewat sebagai DNS.
- Kelas peserta yang sudah masuk jadwal tidak dapat diubah (`409`), dan
  status/check-in peserta lama dipertahankan saat Setup disimpan.
- `Atur peserta` manual hanya tersedia untuk kualifikasi sebelum sesi
  dimulai: sesi `planned`/`ready`, atau `active` selama `race_started_at`
  belum terisi. Final ditolak (`Peserta Final dihasilkan otomatis dari
  kualifikasi`), heat arsip ditolak (`Atur peserta manual hanya tersedia
  untuk kualifikasi`), dan sesi `saved`/`locked`/`published`/`review`/`live`
  ditolak (`Peserta hanya dapat diubah sebelum sesi dimulai`). Event
  read-only, race live, sesi lain yang live, dan ronde yang lebih akhir
  sudah dimulai juga menolak perubahan.
- `POST /api/event/stage-entries` mengganti daftar peserta satu sesi
  kualifikasi. ID ganda ditolak; peserta harus aktif dan sekelas; kapasitas
  maksimum grup ditegakkan. Peserta yang masih tercantum di grup saudara
  pada ronde yang sama otomatis dicabut dari grup asal (satu peserta satu
  grup per ronde). Grup asal `live`/`review` ditolak. Jika peserta punya
  hasil nyata (status bukan DNS/NC, lap > 0, atau field timing terisi) atau
  lap tersimpan di grup asal, perpindahan ditolak `409` agar hasil/waktu
  manual tidak hilang; baris DNS placeholder di grup asal yang sudah
  tersimpan dibersihkan. Grup asal `active` yang masih berisi peserta tetap
  `active` (`active_at` dipertahankan); yang kosong kembali `planned` dan
  `active_at` dibersihkan. Respons berisi `event`, `results`, `standings`,
  dan `qualifying`.
- Setelah semua ronde kualifikasi selesai/disimpan, tidak ada sesi
  kualifikasi yang masih dapat diedit manual sehingga peserta baru tidak
  dapat dimasukkan ke grup kualifikasi yang sudah selesai.
- Peserta baru tetap dapat didaftarkan ke Event setelah semua sesi selesai;
  ia tampil di klasemen kualifikasi di posisi belakang (semua ronde terlewat
  sebagai DNS) tanpa mengubah hasil sesi yang sudah tersimpan.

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
- Sebelum Start, passing hanya menandai check-in race (mengisi
  `race_checkin_at`).
- Start memeriksa check-in race semua peserta sesi (`race_checkin_at`).
  Tanpa `force`, Start ditolak `409` dengan pesan
  `Belum check-in race: Nama, ...` dan daftar `missing`; setelah konfirmasi
  operator dapat mengirim `force`. Check-in manual mengisi `race_checkin_at`
  sehingga peserta siap race.
- Start menolak ID peserta ganda dalam satu sesi dan peserta yang juga
  terdaftar di sesi saudara satu kelas/fase/ronde.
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

### Rekor track

- `recompute_track_records(track_id)` membangun ulang rekor track dari
  Quick Race tersimpan dan Event yang dipublikasikan/final. Baris dengan
  `class_id` tidak kosong yang tidak ada lagi di katalog `rc_class`
  diabaikan, sehingga kelas yang sudah dihapus tidak bocor ke rekor.
- `archive_event` dan `delete_event` menghitung ulang semua track yang
  disentuh: `document.track.local_id` dan setiap `track_id` berbeda pada
  `event_lap` milik Event tersebut. Event yang diarsipkan tidak lagi
  menyumbang rekor; restore memasukkannya kembali.
- `delete_class` menghapus baris `track_record` untuk kelas itu dan
  menghitung ulang seluruh track.
- Rekor kelas kosong (`""` / "Tanpa kelas") tetap dipertahankan untuk Event
  lama tanpa kelas.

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
- Proyeksi publik menyertakan `classification_mode`, `counted`,
  `best_round`, dan `best_round_stage_id` pada baris klasemen/sesi. Website
  membaca mode kualifikasi dari `phase.classification.mode`: pada mode
  1 hasil terbaik (`best_lap`/`best_round`), UI menyembunyikan poin/drop dan
  menampilkan label Best lap / Waktu ronde terbaik serta penanda ronde yang
  dihitung dan ronde pemenang. Mode poin tetap menampilkan poin/drop.
- CTA unduh aplikasi desktop di website sementara disembunyikan lewat
  `DOWNLOAD_ENABLED = false` di `src/AppPage.jsx`; ubah ke `true` untuk
  menampilkannya kembali.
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
11. Kualifikasi mode poin: DNS/ronde terlewat tidak pernah dibuang; hanya
    ronde yang diikuti yang dapat dibuang dan minimal satu hasil diikuti
    tetap dihitung. Final/heat: DNS boleh menjadi leg terburuk yang dibuang.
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
30. Kualifikasi mode `best_lap`: lap tercepat sah menang; seri dipecah lap
    tercepat kedua lalu seeding; ronde tanpa lap sah tidak dihitung; poin 0.
31. Kualifikasi mode `best_round`: ronde penuh tercepat menang (lap terbanyak,
    total waktu, lap tercepat); seri dipecah lap tercepat lalu seeding; ronde
    tanpa total waktu dan tanpa lap+best tidak dihitung; poin 0.
32. `classification.mode` tak dikenal ditolak; final/heat dengan mode lain
    dinormalisasi menjadi `points_drop`.
33. Peserta terlambat masuk setelah Q1/Q2: ronde terlewat menjadi DNS berpoin
    posisi terakhir dan tampil di belakang; ronde yang diikuti tetap dihitung.
34. Peserta yang masih terdaftar di sesi ronde belum disimpan tidak mendapat
    DNS sintetis; ronde yang belum dimulai tidak dikarang DNS.
35. Dua baris peserta pada ronde yang sama tidak dijumlahkan; dipilih baris
    terbaik menurut metrik ronde lalu urutan sesi.
36. `seed_round` dan `advance_phase` memasukkan peserta aktif terlambat di
    urutan terakhir.
37. `Atur peserta` manual hanya untuk kualifikasi sebelum sesi dimulai;
    final, heat arsip, sesi tersimpan/locked/review/live, race live, dan
    ronde lebih akhir dimulai ditolak.
38. `POST /api/event/stage-entries`: satu peserta satu grup per ronde; ID
    ganda dan kapasitas lebih ditolak; peserta dicabut otomatis dari grup
    asal; grup asal `active` tetap `active` selama masih berisi peserta dan
    kembali `planned` saat kosong.
39. Perpindahan peserta dari grup asal yang punya hasil nyata atau lap
    tersimpan ditolak `409`; placeholder DNS boleh dipindahkan dan barisnya
    dibersihkan.
40. Menambah peserta tidak membersihkan jadwal (`schedule_cleared: false`);
    peserta baru boleh ditambahkan setelah jadwal/race dimulai; kelas
    peserta yang sudah masuk jadwal tetap terkunci.
41. Start tanpa check-in race ditolak `409` dengan `Belum check-in race: ...`;
    check-in manual mengisi `race_checkin_at` sehingga race siap dimulai.
42. Rekor track mengabaikan Event yang diarsipkan dan kelas yang sudah
    dihapus; archive/delete Event menghitung ulang track dokumen dan track
    `event_lap`; delete kelas menghapus rekor kelas itu di semua track.
