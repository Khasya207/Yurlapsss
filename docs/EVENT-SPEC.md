# YurLaps Event Specification

Status: kontrak implementasi app-first (v0.6). Dokumen ini adalah acuan
perilaku aplikasi. Redesign website dan sinkronisasi lintas perangkat
dikerjakan setelah alur Event di aplikasi stabil.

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
  "schema_version": 1,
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
      "source": "online|local|guest",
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
  "published_standings": [],
  "published_stages": [],
  "published_best_laps": [],
  "published_at": null,
  "registration_closed_at": null,
  "revision": 1
}
```

- Draft boleh belum punya track, kelas, atau peserta. Validasi baru dilakukan
  saat jadwal dibuat dan saat sesi dimulai.
- `track.local_id` dan `track.remote_id` disimpan berpasangan. Event dari
  website nanti boleh memakai track yang belum ada di aplikasi.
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

## 3. Format Lomba

Format berisi daftar fase. Fase yang didukung: `qualifying`, `final`, dan
`heat` (khusus dokumen lama, read-only). Setiap jenis fase hanya boleh muncul
sekali. Final harus menjadi fase terakhir. Minimal satu fase aktif.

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
      "points": {"winner": 0, "dnq_mode": "last", "dnq_points": null},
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
      "points": {"winner": 0, "dnq_mode": "last", "dnq_points": null},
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
- Distribusi `snake` dan `random` memakai ukuran seimbang.
- Distribusi `block` mengisi grup awal mendekati `max` sambil menyisakan
  `min` untuk grup berikutnya:
  - 12 peserta, max 10, min 4 → 8/4
  - 12 peserta, max 10, min 2 → 10/2
  - 23 peserta, max 10, min 4 → 10/9/4
- Q1 selalu dibagi berurutan (block) dari urutan seeding awal.
- Ronde kualifikasi menggabungkan seluruh grup dalam satu klasemen ronde
  sebelum memberi poin.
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
- Format `heat` lama tetap boleh memakai `top_n_plus_fastest` sampai
  dimigrasikan; Event baru selalu `{"mode": "rank"}`.

Final dipaksa kanonik:

- `distribution = block`
- `reseed = none`, `reseed_scope = group`, `reseed_format = rank`
- `seed.mode = standings`
- `advance = null`

### Scoring

- `points.winner = 0` → IFMAR 0, 2, 3, 4, …
- `points.winner = 1` → 1, 2, 3, 4, …
- Posisi 1 memakai nilai winner; posisi berikutnya memakai nomor posisinya.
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
- Tabel peserta per kelas.
- Tambah peserta dari member club atau guest.
- Approve/reject pendaftar online.
- Tampilkan bentrok transponder.
- Check-in sensor per kelas ON/OFF dengan countdown.
- Check-in manual per peserta dan `Check-in semua`.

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
- Rencana sinkronisasi: push hasil per sesi sebagai **provisional**; data
  resmi hanya dikirim saat Event dipublikasikan.
- `Publikasikan` disembunyikan dari UI sampai kontrak website siap.
- Endpoint publish dan proyeksi publik tetap ada di backend, tetapi belum
  dipakai alur aplikasi.
- Kendala website yang masih terbuka: RPC `apply_club_event` mengharapkan
  `class_id` UUID, sedangkan aplikasi memakai ID seperti `cls-...`; status
  website juga belum mengenal `registration_closed`/`scheduled`.

## 6. Kontrak Live

Payload publik minimal (untuk website nanti):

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
