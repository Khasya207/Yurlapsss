# YurLaps Event Specification

Status: draft implementasi M0/M1. Dokumen ini adalah kontrak bersama untuk
aplikasi dan website. Perubahan aturan wajib mengubah versi format dan
menambah test vector.

## 1. Konsep

```
Kejuaraan (nanti)
  └─ Event
       ├─ Kelas
       ├─ Peserta
       ├─ Format Lomba
       └─ Babak
            ├─ Kualifikasi
            ├─ Heat
            └─ Final
```

- **Event** adalah satu hari lomba. Boleh berdiri sendiri. `championship_id`
  disimpan sebagai `null` sampai fitur kejuaraan dibuat.
- **Babak** adalah satu race yang dijalankan `RaceEngine`.
- **Format Lomba** adalah template aturan yang bisa dipakai ulang.
- **Snapshot** format disimpan di Event. Perubahan template tidak mengubah
  Event lama.
- Hasil Event **tidak** masuk Riwayat Quick Race dan tidak memakai tabel
  `race`/`race_driver`/`race_lap`.

## 2. Dokumen Event

```json
{
  "schema_version": 1,
  "id": "uuid",
  "club_id": "uuid",
  "name": "Club Race #4",
  "date": "2026-12-08",
  "status": "draft|registration|running|completed",
  "track": {
    "local_id": "uuid-lokal-atau-null",
    "remote_id": "uuid-website-atau-null",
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
    {"id": "uuid", "name": "1/10 Buggy"}
  ],
  "entries": [
    {
      "id": "uuid",
      "class_id": "uuid",
      "member_id": "id-lokal",
      "account_id": "uuid-akun-atau-null",
      "name": "Nama",
      "nick": "Panggilan",
      "tts_name": "",
      "transponder": "12345",
      "car_class": "",
      "car_brand": "",
      "status": "registered|approved|checked_in|withdrawn",
      "source": "cloud|local|guest",
      "seed": null
    }
  ],
  "format": {},
  "stages": [],
  "standings": [],
  "published_standings": [],
  "published_at": null,
  "revision": 1,
  "audit": []
}
```

`track.local_id` dan `track.remote_id` disimpan berpasangan. Event dari
website boleh memakai track yang belum ada di aplikasi; Event dari aplikasi
boleh memakai track lokal yang belum ada di website.

## 3. Format Lomba

Format berisi daftar fase. Fase yang didukung: `qualifying`, `heat`, `final`.
Fase boleh tidak ada, tetapi minimal satu fase aktif. `final` harus menjadi
fase terakhir.

```json
{
  "id": "3q3f",
  "name": "3 Kualifikasi + 3 Final",
  "version": 1,
  "phases": [
    {
      "id": "qualifying",
      "kind": "qualifying",
      "enabled": true,
      "sessions": 3,
      "target": "time",
      "value": 300,
      "rank": "best",
      "points": {
        "mode": "none",
        "table": [],
        "tq_bonus": 0,
        "count": false,
        "final_order": "overall"
      },
      "groups": {
        "mode": "auto",
        "min": 4,
        "max": 8,
        "count": null,
        "distribution": "snake"
      },
      "seed": {
        "mode": "best_n",
        "best_of": 2,
        "tiebreak": ["best_lap", "second_best_lap", "third_best_lap"]
      },
      "drop": {
        "worst": 0,
        "dns": true,
        "dnf": true,
        "dsq": false
      },
      "advance": {"mode": "rank"}
    }
  ]
}
```

### Poin

Setiap fase punya tiga keputusan terpisah:

- `points.mode`: `none`, `position`, atau `tq`.
- `points.count`: apakah poin fase ini masuk klasemen Event.
- `seed.mode`: apakah hasil fase ini dipakai untuk seeding.

Default:

| Fase | Poin | Seeding | Klasemen |
|---|---|---|---|
| Kualifikasi | Tidak ada; TQ +1 nonaktif | Best 2 dari 3 | Tidak |
| Heat | Poin posisi | Untuk advancement | Tidak, kecuali diaktifkan |
| Final | Poin posisi | Tidak | Ya |

Untuk klasemen utama, final A/B/C memakai urutan keseluruhan:

```
A1, A2, A3, ... lalu B1, B2, ...
```

Poin per grup tidak dipakai untuk klasemen utama karena B1 tidak boleh
mengalahkan A8. Jika club memakai poin per grup, tampilkan sebagai klasemen
grup terpisah.

### Grup

- `min` dan `max` wajib bilangan bulat.
- `min` tidak boleh lebih besar dari `max`.
- `max` adalah batas keras.
- `min` adalah batas yang harus dipenuhi sebelum babak boleh dimulai.
- Jika peserta tidak membagi habis, ukuran grup dibuat seimbang:
  - 23 peserta, max 8 -> 8/8/7.
- Final memakai `groups.count` dan `distribution = rank`.
- Jika ada grup kosong, di bawah min, atau melebihi max, babak tidak boleh
  dimulai sampai format/peserta diperbaiki.

### Seeding dan advancement

Mode advancement:

- `all`
- `rank`
- `top_n`
- `top_n_plus_fastest`
- `manual`

Mode seeding:

- `registration`
- `random`
- `manual`
- `best_n`
- `standings`

Default tie-breaker kualifikasi: best lap, second-best, third-best.
Default tie-breaker poin: poin, win, best finish, best lap, second-best.

### Drop worst

Drop dilakukan per fase, bukan per Event. Championship belum dibuat.

- `drop.worst`: jumlah hasil terburuk yang dibuang.
- `drop.dns`: DNS boleh dibuang.
- `drop.dnf`: DNF boleh dibuang.
- `drop.dsq`: DSQ boleh dibuang.

Default: DNS/DNF 0 poin dan boleh dibuang; DSQ 0 poin dan tidak boleh
dibuang. Driver yang tidak lolos ke final bukan DNS; dia tidak punya baris
hasil di final tersebut.

## 4. Babak dan kunci

Status babak:

```
planned -> ready -> live -> review -> saved -> locked -> published
```

Aturan:

1. Satu putaran boleh diulang selama putaran berikutnya belum dimulai.
2. Tidak boleh reset saat ada race lain live.
3. Babak pertama di putaran berikutnya memulai -> seluruh putaran sebelumnya
   terkunci.
4. Event yang sudah dipublikasikan terkunci.
5. Buka kunci hanya lewat konfirmasi dan mengosongkan hasil setelahnya.
6. Reset Event hanya di Pengaturan Event.

## 5. Penyimpanan hasil

Jalur Quick Race:

```
RaceEngine -> race/race_driver/race_lap -> Riwayat
```

Jalur Event:

```
RaceEngine -> event_stage_result/event_lap -> kartu Event
```

`event_stage_result` menyimpan snapshot hasil satu babak. `event_lap`
menyimpan lap valid untuk best lap per track. Keduanya tidak masuk Riwayat
Quick Race.

Lap valid untuk best lap publik:

- berasal dari decoder,
- bukan estimated/synthetic,
- tidak ditandai tidak valid,
- babak sudah disimpan,
- Event sudah dipublikasikan.

## 6. Kontrak Live

Payload publik minimal:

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

## 7. Test vector wajib

1. 23 peserta, max 8 -> 8/8/7.
2. min > max -> ditolak.
3. 23 peserta, max 7, min 4 -> grup terakhir 2 -> start ditolak.
4. 12 finalis, 3 grup, min 4, max 8 -> 4/4/4.
5. 12 finalis, 4 grup, min 4 -> ditolak.
6. Q best 2 dari 3 -> ranking memakai dua best lap.
7. Final 3 leg, drop 1 -> total poin memakai dua leg terbaik.
8. DNS/DNF 0 poin; DSQ tidak boleh di-drop.
9. Final A/B/C memakai offset urutan keseluruhan.
10. Q1A/Q1B bisa direset sebelum Q2A; setelah Q2A mulai terkunci.
