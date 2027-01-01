"""Penyimpanan data club untuk YurLaps mode offline.

Modul ini sengaja **tidak menyentuh jaringan sama sekali**. Semua data club
(track, member, preset) dan semua hasil balapan tersimpan di SQLite lokal.
Saat fitur daring dinyalakan nanti, modul ini tetap menjadi sumber kebenaran
untuk lap mentah; yang ditambahkan hanya lapisan pengunggah.

Kenapa berkas sendiri (``yurlaps_club.sqlite3``), bukan menyatu dengan
``yurlaps.sqlite3`` milik mesin timing? Supaya kerangka club bisa dipakai dan
diuji tanpa menyalakan decoder, dan supaya migrasi bentuk tabel club tidak
pernah berisiko ke data lap mesin lama.

Aturan yang dipegang:
  * ``SCHEMA_VERSION`` dinaikkan setiap bentuk tabel berubah.
  * Migrasi memakai ``BEGIN IMMEDIATE`` + ``ROLLBACK`` eksplisit (lihat
    catatan di ``migrate()``: pola ``with conn:`` meninggalkan kolom setengah
    jadi kalau proses mati di tengah jalan).
  * Hanya ``ADD COLUMN``; tidak ada DROP/RENAME tanpa persetujuan.
"""
from __future__ import annotations

import copy
import json
import datetime
import functools
import math
import uuid
import threading
import sqlite3
import time
from pathlib import Path
from typing import Optional

from .config import default_data_dir

SCHEMA_VERSION = 22

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS club (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    club_id     TEXT,
    name        TEXT NOT NULL,
    role        TEXT DEFAULT 'leader',
    synced_at   REAL,
    country_code TEXT NOT NULL DEFAULT '',
    province    TEXT NOT NULL DEFAULT '',
    city        TEXT NOT NULL DEFAULT '',
    address     TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS track (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    addr        TEXT,
    country_code TEXT NOT NULL DEFAULT '',
    province    TEXT NOT NULL DEFAULT '',
    city        TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '',
    width_m     REAL,                 -- legacy track length; never used for speed
    note        TEXT,
    best_ms     INTEGER,
    holder      TEXT,
    min_lap_ms  INTEGER NOT NULL DEFAULT 1500,
    active      INTEGER NOT NULL DEFAULT 0,
    synced      INTEGER DEFAULT 0,    -- 0 belum sinkron ke web
    updated_at  REAL
);

CREATE TABLE IF NOT EXISTS member (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,        -- nama lengkap
    nick        TEXT,                 -- nama panggilan
    kelas       TEXT,
    mobil       TEXT,
    role        TEXT DEFAULT 'member',
    status      TEXT DEFAULT 'active',
    transponder TEXT,                 -- JSON array nomor transponder
    tts_name    TEXT,
    avatar_url  TEXT,
    updated_at  REAL
);

CREATE TABLE IF NOT EXISTS observed_transponder (
    transponder TEXT PRIMARY KEY,
    observed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS track_record (
    track_id    TEXT NOT NULL,
    class_id    TEXT NOT NULL DEFAULT '',
    class_name  TEXT NOT NULL DEFAULT '',
    best_ms     INTEGER NOT NULL,
    holder      TEXT,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (track_id, class_id)
);

CREATE TABLE IF NOT EXISTS rc_class (
    id          TEXT PRIMARY KEY,     -- stable class_id used by Events/garage
    key         TEXT NOT NULL,        -- human slug, optional global mapping
    name        TEXT NOT NULL,
    scale       TEXT NOT NULL DEFAULT '',
    surface     TEXT NOT NULL DEFAULT '',
    drive       TEXT NOT NULL DEFAULT '',
    power       TEXT NOT NULL DEFAULT '',
    motor       TEXT NOT NULL DEFAULT '',
    ruleset     TEXT NOT NULL DEFAULT '',
    scope       TEXT NOT NULL DEFAULT 'club',  -- club | global
    club_id     TEXT,
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    updated_at  REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_rc_class_key ON rc_class(key COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS preset (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    target      TEXT DEFAULT 'time',  -- time | laps
    value       INTEGER DEFAULT 180,
    rank        TEXT DEFAULT 'lapsTime',
    start_mode  TEXT DEFAULT 'grid',
    cd          INTEGER DEFAULT 5,
    sound       INTEGER DEFAULT 1,
    random_delay_min INTEGER NOT NULL DEFAULT 1,
    random_delay_max INTEGER NOT NULL DEFAULT 2,
    random_go INTEGER NOT NULL DEFAULT 0,
    target_time_ms INTEGER,
    finish_current_lap INTEGER NOT NULL DEFAULT 1,
    lap_finish_mode TEXT NOT NULL DEFAULT 'current_lap',
    stagger_mode TEXT NOT NULL DEFAULT 'manual',
    stagger_gap_ms INTEGER NOT NULL DEFAULT 10000,
    updated_at  REAL
);

CREATE TABLE IF NOT EXISTS race (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    track_id    TEXT,
    track_name  TEXT,
    track_width REAL,
    cfg         TEXT,                 -- JSON pengaturan sesi
    started_at  REAL NOT NULL,
    ended_at    REAL,
    status      TEXT DEFAULT 'saved', -- saved | live | discard
    sync        TEXT DEFAULT 'belum', -- belum | terkirim
    remote_id   TEXT
);

CREATE TABLE IF NOT EXISTS race_driver (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id     TEXT NOT NULL REFERENCES race(id) ON DELETE CASCADE,
    pos         INTEGER,
    uid         TEXT,
    name        TEXT,
    nick        TEXT,
    kelas       TEXT,
    transponder INTEGER,
    luar        INTEGER DEFAULT 0,
    best_ms     INTEGER,
    dur_us      INTEGER,
    kmh         INTEGER
);

CREATE TABLE IF NOT EXISTS race_lap (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id     TEXT NOT NULL REFERENCES race(id) ON DELETE CASCADE,
    transponder INTEGER NOT NULL,
    seq         INTEGER,
    lap_ms      INTEGER NOT NULL,
    at          REAL NOT NULL,
    rssi        REAL,
    dur_us      INTEGER,
    skip        INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS practice_session (
    id          TEXT PRIMARY KEY,
    club_id     TEXT,
    track_id    TEXT,
    track_name  TEXT NOT NULL DEFAULT '',
    started_at  REAL NOT NULL,
    ended_at    REAL,
    sync        TEXT NOT NULL DEFAULT 'belum',
    result_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_lap_race ON race_lap (race_id, transponder);
CREATE INDEX IF NOT EXISTS idx_rd_race  ON race_driver (race_id);
CREATE TABLE IF NOT EXISTS race_deletion (
    id TEXT PRIMARY KEY,
    club_id TEXT NOT NULL,
    remote_id TEXT,
    deleted_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS event_meet (
    id TEXT PRIMARY KEY,
    club_id TEXT,
    document_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    remote_revision INTEGER NOT NULL DEFAULT 0,
    synced_revision INTEGER NOT NULL DEFAULT 0,
    sync_error TEXT,
    archived_at REAL,
    archived_by TEXT,
    archive_dirty INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_event_meet_club ON event_meet(club_id, updated_at);

CREATE TABLE IF NOT EXISTS championship_meet (
    id TEXT PRIMARY KEY,
    club_id TEXT,
    document_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    remote_revision INTEGER NOT NULL DEFAULT 0,
    synced_revision INTEGER NOT NULL DEFAULT 0,
    sync_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_championship_meet_club ON championship_meet(club_id, updated_at);

CREATE TABLE IF NOT EXISTS championship_delete (
    id TEXT PRIMARY KEY,
    club_id TEXT,
    remote_id TEXT,
    deleted_at REAL NOT NULL,
    sync_error TEXT
);

CREATE TABLE IF NOT EXISTS event_stage_result (
    id          TEXT PRIMARY KEY,
    event_id    TEXT NOT NULL,
    stage_id    TEXT NOT NULL,
    class_id    TEXT NOT NULL,
    result_json TEXT NOT NULL,
    saved_at    REAL NOT NULL,
    sync        TEXT NOT NULL DEFAULT 'belum',
    UNIQUE(event_id, stage_id)
);
CREATE INDEX IF NOT EXISTS idx_event_result_event
    ON event_stage_result(event_id, saved_at);

CREATE TABLE IF NOT EXISTS event_lap (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    TEXT NOT NULL,
    stage_id    TEXT NOT NULL,
    class_id    TEXT NOT NULL,
    entry_id    TEXT NOT NULL,
    account_id  TEXT,
    track_id    TEXT,
    lap_no      INTEGER,
    lap_ms      INTEGER NOT NULL,
    source      TEXT NOT NULL DEFAULT 'decoder',
    valid       INTEGER NOT NULL DEFAULT 1,
    reviewed    INTEGER NOT NULL DEFAULT 0,
    recorded_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_lap_best
    ON event_lap(event_id, track_id, entry_id, valid, lap_ms);
CREATE INDEX IF NOT EXISTS idx_event_lap_stage
    ON event_lap(event_id, stage_id, entry_id, lap_no);

CREATE TABLE IF NOT EXISTS event_lap_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    TEXT NOT NULL,
    stage_id    TEXT NOT NULL,
    entry_id    TEXT,
    action      TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_lap_history_stage
    ON event_lap_history(event_id, stage_id, id);

-- v2.0.0: lightweight session timeline and post-race overlay MP4 metadata.
-- scope: 'race' (Quick Race, sub_id='') or 'event_stage' (ref_id=event id,
-- sub_id=stage id).  Files live in <data>/overlays.
CREATE TABLE IF NOT EXISTS overlay_timeline (
    scope         TEXT NOT NULL,
    ref_id        TEXT NOT NULL,
    sub_id        TEXT NOT NULL DEFAULT '',
    payload_json  TEXT NOT NULL,
    summary_json  TEXT,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    PRIMARY KEY (scope, ref_id, sub_id)
);

CREATE TABLE IF NOT EXISTS overlay_video (
    scope         TEXT NOT NULL,
    ref_id        TEXT NOT NULL,
    sub_id        TEXT NOT NULL DEFAULT '',
    file_name     TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    has_audio     INTEGER NOT NULL DEFAULT 0,
    frames        INTEGER NOT NULL DEFAULT 0,
    settings_json TEXT,
    warnings_json TEXT,
    rendered_at   REAL NOT NULL,
    PRIMARY KEY (scope, ref_id, sub_id)
);
"""

def locked(method):
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return call


class ClubStore:
    """Akses SQLite untuk club, track, member, preset, dan hasil balapan."""

    def __init__(self, path: Optional[Path] = None):
        self.lock = threading.RLock()
        self.path = Path(path) if path else default_data_dir() / "yurlaps_club.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(SCHEMA)
        self.migrate()
        self._seed()

    # -- migrasi ---------------------------------------------------------
    @locked
    def migrate(self) -> int:
        conn = self._conn
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        if v >= SCHEMA_VERSION:
            return 0

        # "with conn:" TIDAK cukup: dengan isolation_level bawaan, sqlite3 hanya
        # membuka transaksi untuk DML, sedangkan ALTER TABLE berjalan di
        # autocommit -> kalau proses mati di tengah migrasi, kolom setengah
        # jadi tertinggal. Karena itu transaksi dikendalikan manual.
        lama = conn.isolation_level
        conn.isolation_level = None
        dibuat = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            if v < 1:
                # bentuk awal; tabel sudah dibuat oleh SCHEMA
                pass
            # PR #2 and older cloud prototypes both used version 2 differently.
            # Inspect columns rather than assuming what a version number means.
            additions = {
                "club": {"country_code": "TEXT NOT NULL DEFAULT ''",
                         "province": "TEXT NOT NULL DEFAULT ''",
                         "city": "TEXT NOT NULL DEFAULT ''",
                         "address": "TEXT NOT NULL DEFAULT ''",
                         "postal_code": "TEXT NOT NULL DEFAULT ''"},
                "track": {"loop_width_m": "REAL", "min_lap_ms": "INTEGER NOT NULL DEFAULT 1500",
                          "country_code": "TEXT NOT NULL DEFAULT ''",
                          "province": "TEXT NOT NULL DEFAULT ''",
                          "city": "TEXT NOT NULL DEFAULT ''",
                          "postal_code": "TEXT NOT NULL DEFAULT ''",
                          "track_id": "TEXT",
                          "active": "INTEGER NOT NULL DEFAULT 0", "remote_revision": "INTEGER DEFAULT 0",
                          "mutation_id": "TEXT", "deleted": "INTEGER DEFAULT 0", "sync_error": "TEXT"},
                "rc_class": {"source": "TEXT NOT NULL DEFAULT 'local'"},
                "race": {"club_id": "TEXT", "result_json": "TEXT"},
                "preset": {"remote_revision": "INTEGER DEFAULT 0", "mutation_id": "TEXT",
                           "deleted": "INTEGER DEFAULT 0", "sync_error": "TEXT", "synced": "INTEGER DEFAULT 0",
                           "random_delay_min": "INTEGER NOT NULL DEFAULT 1",
                           "random_delay_max": "INTEGER NOT NULL DEFAULT 2",
                           "random_go": "INTEGER NOT NULL DEFAULT 0", "target_time_ms": "INTEGER",
                           "finish_current_lap": "INTEGER NOT NULL DEFAULT 1",
                           "lap_finish_mode": "TEXT NOT NULL DEFAULT 'current_lap'",
                           "stagger_mode": "TEXT NOT NULL DEFAULT 'manual'",
                           "stagger_gap_ms": "INTEGER NOT NULL DEFAULT 10000"},
                "member": {"source": "TEXT DEFAULT 'local'", "tts_name": "TEXT", "avatar_url": "TEXT",
                           "transponder_details": "TEXT DEFAULT '[]'"},
                "practice_session": {"club_id": "TEXT", "track_id": "TEXT",
                           "track_name": "TEXT NOT NULL DEFAULT ''", "started_at": "REAL",
                           "ended_at": "REAL",
                           "sync": "TEXT NOT NULL DEFAULT 'belum'", "result_json": "TEXT NOT NULL DEFAULT '{}'",
                           "revision": "INTEGER NOT NULL DEFAULT 1"},
                "event_meet": {"remote_revision": "INTEGER NOT NULL DEFAULT 0",
                               "synced_revision": "INTEGER NOT NULL DEFAULT 0",
                               "sync_error": "TEXT",
                               "archived_at": "REAL",
                               "archived_by": "TEXT",
                               "archive_dirty": "INTEGER NOT NULL DEFAULT 0"},
                "event_lap": {"reviewed": "INTEGER NOT NULL DEFAULT 0"},
                "championship_meet": {"remote_revision": "INTEGER NOT NULL DEFAULT 0",
                                      "synced_revision": "INTEGER NOT NULL DEFAULT 0",
                                      "sync_error": "TEXT"},
            }
            for table, columns in additions.items():
                present = {r[1] for r in conn.execute("PRAGMA table_info(" + table + ")")}
                for column, definition in columns.items():
                    if column not in present:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            if v < 12:
                # Preserve the old random GO behaviour as one switch, move all
                # presets to the only supported result ranking, and apply the
                # final countdown/lap-finish contract.
                conn.execute("UPDATE preset SET random_delay_min=1 WHERE random_delay_min IS NULL OR random_delay_min < 0")
                conn.execute("UPDATE preset SET random_delay_max=random_delay_min+1 "
                             "WHERE random_delay_max IS NULL OR random_delay_max <= random_delay_min")
                conn.execute("UPDATE preset SET random_go=1 WHERE COALESCE(random_delay_max,0) > 0")
                conn.execute("UPDATE preset SET rank='result' WHERE rank IN ('position','lapsTime')")
                conn.execute("UPDATE preset SET lap_finish_mode='current_lap' "
                             "WHERE lap_finish_mode NOT IN ('current_lap','all_laps')")
                conn.execute("UPDATE preset SET cd=5 WHERE cd IS NULL OR cd < 5")
                conn.execute("UPDATE preset SET cd=15 WHERE cd > 15")
                conn.execute("UPDATE preset SET finish_current_lap=1 "
                             "WHERE finish_current_lap IS NULL OR finish_current_lap != 1")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_race_pending ON race(club_id, sync, status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_practice_pending ON practice_session(club_id, sync, started_at)")
            if conn.execute("SELECT COUNT(*) FROM track WHERE deleted=0 AND active=1").fetchone()[0] == 0:
                conn.execute("UPDATE track SET active=1 WHERE id=(SELECT id FROM track WHERE deleted=0 ORDER BY name COLLATE NOCASE LIMIT 1)")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.isolation_level = lama
        return dibuat

    @locked
    def _seed(self) -> None:
        """Initialize only the local club metadata.

        Tracks, members, and presets are real user data and must never be
        fabricated on first launch. A blank local club row keeps the offline
        store usable until the operator signs in or creates a track.
        """
        c = self._conn
        if not c.execute("SELECT 1 FROM club WHERE id = 1").fetchone():
            c.execute("INSERT INTO club (id, club_id, name, role, synced_at) "
                      "VALUES (1, NULL, 'Belum terhubung', 'operator', NULL)")
        c.commit()

    # -- club ------------------------------------------------------------
    @locked
    def club(self) -> dict:
        r = self._conn.execute("SELECT * FROM club WHERE id = 1").fetchone()
        return dict(r) if r else {}

    @locked
    def set_club(self, **kw) -> None:
        kolom = [k for k in ("club_id", "name", "role", "synced_at", "country_code",
                             "province", "city", "address", "postal_code") if k in kw]
        if not kolom:
            return
        sets = ", ".join(f"{k} = ?" for k in kolom)
        self._conn.execute(f"UPDATE club SET {sets} WHERE id = 1",
                           [kw[k] for k in kolom])
        self._conn.commit()

    # -- track -----------------------------------------------------------
    def _track_records(self, track_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM track_record WHERE track_id=? "
            "ORDER BY best_ms ASC, class_name COLLATE NOCASE", (track_id,)).fetchall()
        return [dict(row) for row in rows]

    @locked
    def tracks(self) -> list[dict]:
        """Daftar track + jumlah sesi per track.

        ``n_race`` dihitung di sini (bukan di UI) supaya angka "0 sesi di track
        ini" tidak pernah salah walaupun daftar riwayat belum dimuat.  Records
        are grouped by class; the legacy ``best_ms``/``holder`` columns keep the
        overall best for older clients.
        """
        rows = self._conn.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM race r WHERE r.track_id = t.id)"
            " AS n_race FROM track t WHERE t.deleted=0"
            " ORDER BY t.active DESC, t.synced ASC, t.name COLLATE NOCASE").fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["records"] = self._track_records(str(item.get("id") or ""))
            output.append(item)
        return output

    @locked
    def track(self, track_id: str) -> Optional[dict]:
        r = self._conn.execute(
            "SELECT t.*, (SELECT COUNT(*) FROM race r WHERE r.track_id = t.id)"
            " AS n_race FROM track t WHERE t.deleted=0 AND t.id = ?", (track_id,)).fetchone()
        if not r:
            return None
        item = dict(r)
        item["records"] = self._track_records(track_id)
        return item

    @locked
    def save_track(self, data: dict) -> dict:
        """Tambah atau ubah track. ``id`` kosong -> buat baru."""
        now = time.time()
        tid = (data.get("id") or "").strip()
        nama = (data.get("name") or "").strip()
        if not nama:
            raise ValueError("Nama track wajib diisi")
        try:
            lebar = float(data["width_m"]) if data.get("width_m") not in (None, "") else None
        except (TypeError, ValueError):
            raise ValueError("Lebar loop harus angka")
        if lebar is not None and lebar <= 0:
            raise ValueError("Lebar loop harus lebih dari 0")
        raw_min = data.get("min_lap_ms")
        if raw_min in (None, "") and data.get("min_lap_s") not in (None, ""):
            raw_min = float(data.get("min_lap_s")) * 1000
        try:
            min_lap_ms = int(round(float(raw_min))) if raw_min not in (None, "") else 1500
        except (TypeError, ValueError):
            raise ValueError("Minimum waktu lap harus angka dalam detik")
        if min_lap_ms < 100:
            raise ValueError("Minimum waktu lap harus minimal 0,1 detik")
        active = 1 if data.get("active") in (True, 1, "1", "true", "on") else 0
        location = data.get("location") if isinstance(data.get("location"), dict) else {}
        country_code = str(location.get("country_code") or data.get("country_code") or "").strip().upper()[:2]
        province = str(location.get("province") or data.get("province") or "").strip()[:80]
        city = str(location.get("city") or data.get("city") or "").strip()[:80]
        postal_code = str(location.get("postal_code") or data.get("postal_code") or "").strip()[:16]
        address = str(location.get("address") or data.get("address") or data.get("addr") or "").strip()[:240]

        if tid and self.track(tid):
            existing = self.track(tid) or {}
            if existing.get("track_id"):
                # Website-authored master data. The desktop owns timing fields
                # (loop width, minimum lap time, active selection) but never
                # renames or relocates a canonical track.
                nama = existing.get("name") or nama
                address = existing.get("addr") or ""
                country_code = existing.get("country_code") or ""
                province = existing.get("province") or ""
                city = existing.get("city") or ""
                postal_code = existing.get("postal_code") or ""
                note = existing.get("note") or ""
            else:
                note = data.get("note") or ""
            self._conn.execute(
                "UPDATE track SET name=?, addr=?, country_code=?, province=?, city=?, postal_code=?,"
                " width_m=?, note=?, min_lap_ms=?, active=?, synced=0,"
                " updated_at=? WHERE id=?",
                (nama, address, country_code, province, city, postal_code,
                 lebar, note, min_lap_ms, active, now, tid))
        else:
            tid = tid or str(uuid.uuid4())
            self._conn.execute(
                "INSERT INTO track (id, name, addr, country_code, province, city, postal_code,"
                " width_m, note, best_ms, holder, synced, updated_at, min_lap_ms, active)"
                " VALUES (?,?,?,?,?,?,?,?,?,NULL,NULL,0,?,?,?)",
                (tid, nama, address, country_code, province, city, postal_code,
                 lebar, data.get("note") or "", now, min_lap_ms, active))
        width = data.get("loop_width_m")
        try:
            width = float(width) if width not in (None, "") else None
        except (TypeError, ValueError):
            self._conn.rollback()
            raise ValueError("Jarak antarkabel loop harus angka dalam meter")
        if width is not None and (not math.isfinite(width) or width <= 0):
            self._conn.rollback()
            raise ValueError("Jarak antarkabel loop harus lebih dari nol")
        self._conn.execute("UPDATE track SET loop_width_m=? WHERE id=?", (width, tid))
        if active:
            self._conn.execute("UPDATE track SET active=0 WHERE id<>?", (tid,))
        elif self._conn.execute("SELECT COUNT(*) FROM track WHERE deleted=0 AND active=1").fetchone()[0] == 0:
            self._conn.execute("UPDATE track SET active=1 WHERE id=?", (tid,))
        self._conn.execute("UPDATE track SET mutation_id=?, sync_error=NULL WHERE id=?",
                           (str(uuid.uuid4()), tid))
        self._conn.commit()
        return self.track(tid) or {}

    @locked
    def delete_track(self, track_id: str) -> bool:
        existing = self._conn.execute("SELECT active, track_id FROM track WHERE id=?", (track_id,)).fetchone()
        if existing and existing["track_id"]:
            raise ValueError("Track dari website tidak dapat dihapus di aplikasi; arsipkan dari website")
        was_active = existing
        cur = self._conn.execute("UPDATE track SET deleted=1, active=0, synced=0, mutation_id=?, "
                                 "sync_error=NULL WHERE id=?", (str(uuid.uuid4()), track_id))
        if was_active and was_active[0]:
            self._conn.execute("UPDATE track SET active=1 WHERE id=(SELECT id FROM track WHERE deleted=0 ORDER BY name COLLATE NOCASE LIMIT 1)")
        self._conn.commit()
        return cur.rowcount > 0

    @locked
    def mark_tracks_synced(self) -> int:
        cur = self._conn.execute("UPDATE track SET synced = 1 WHERE synced = 0")
        self._conn.commit()
        return cur.rowcount

    @locked
    def perbarui_rekor(self, track_id: str, best_ms: Optional[int], holder: str,
                       class_id: str = "", class_name: str = "") -> None:
        """Update the overall and per-class track record.

        Official records group by track + class.  ``class_id`` empty is the
        legacy "Tanpa kelas" bucket, shown for old races that predate classes.
        """
        if best_ms is None:
            return
        t = self.track(track_id)
        if not t:
            return
        now = time.time()
        cid = str(class_id or "")
        current = self._conn.execute(
            "SELECT * FROM track_record WHERE track_id=? AND class_id=?",
            (track_id, cid)).fetchone()
        if not current or best_ms < int(current["best_ms"] or 0):
            name = str(class_name or "")
            if not name and cid:
                row = self._conn.execute(
                    "SELECT name FROM rc_class WHERE id=?", (cid,)).fetchone()
                name = str(row[0] or "") if row else ""
            self._conn.execute(
                "INSERT INTO track_record(track_id,class_id,class_name,best_ms,holder,updated_at)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT(track_id,class_id) DO UPDATE SET"
                " class_name=excluded.class_name, best_ms=excluded.best_ms,"
                " holder=excluded.holder, updated_at=excluded.updated_at",
                (track_id, cid, name, int(best_ms), holder, now))
        if not t.get("best_ms") or best_ms < t["best_ms"]:
            self._conn.execute("UPDATE track SET best_ms = ?, holder = ?, synced=0, mutation_id=? WHERE id = ?",
                               (best_ms, holder, str(uuid.uuid4()), track_id))
        self._conn.commit()

    @locked
    def recompute_track_records(self, track_id: str) -> None:
        """Rebuild records from saved Quick Races + published Events.

        Rows whose non-empty class id no longer exists in the class catalog are
        ignored so a deleted class cannot keep leaking into track records.
        """
        track = self._conn.execute(
            "SELECT * FROM track WHERE id=?", (track_id,)).fetchone()
        if not track:
            return
        known_classes = {str(row["id"]) for row in self._conn.execute(
            "SELECT id FROM rc_class")}
        best = {}

        def offer(class_id, class_name, best_ms, holder):
            if best_ms in (None, ""):
                return
            try:
                value = int(round(float(best_ms)))
            except (TypeError, ValueError, OverflowError):
                return
            if value <= 0:
                return
            cid = str(class_id or "")
            if cid and cid not in known_classes:
                return
            current = best.get(cid)
            if current is None or value < current["best_ms"]:
                best[cid] = {"class_id": cid,
                             "class_name": str(class_name or ""),
                             "best_ms": value,
                             "holder": str(holder or "")}

        for row in self._conn.execute(
                "SELECT result_json FROM race WHERE track_id=?", (track_id,)):
            try:
                saved = json.loads(row["result_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(saved, dict) or saved.get("timing_interrupted"):
                continue
            cfg = saved.get("cfg") if isinstance(saved.get("cfg"), dict) else {}
            for driver in saved.get("drivers") or []:
                offer(cfg.get("class_id"), cfg.get("class_name"),
                      driver.get("best_ms"),
                      driver.get("nick") or driver.get("name"))
        for row in self._conn.execute(
                "SELECT document_json, archived_at FROM event_meet"):
            if row["archived_at"] is not None:
                continue
            try:
                document = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(document, dict):
                continue
            if not (document.get("published_at")
                    or str(document.get("results_state") or "") == "final"):
                continue
            event_track = document.get("track") if isinstance(document.get("track"), dict) else {}
            if str(event_track.get("local_id") or "") != str(track_id):
                continue
            for lap in document.get("published_best_laps") or []:
                offer(lap.get("class_id"), lap.get("class_name"),
                      lap.get("best_ms"),
                      lap.get("nick") or lap.get("name"))
        now = time.time()
        self._conn.execute("DELETE FROM track_record WHERE track_id=?", (track_id,))
        for item in best.values():
            self._conn.execute(
                "INSERT INTO track_record(track_id,class_id,class_name,best_ms,holder,updated_at)"
                " VALUES (?,?,?,?,?,?)",
                (track_id, item["class_id"], item["class_name"],
                 item["best_ms"], item["holder"], now))
        overall = min(best.values(), key=lambda item: item["best_ms"], default=None)
        self._conn.execute(
            "UPDATE track SET best_ms=?, holder=?, synced=0, mutation_id=? WHERE id=?",
            (overall["best_ms"] if overall else None,
             overall["holder"] if overall else None,
             str(uuid.uuid4()), track_id))
        self._conn.commit()

    # -- overlay timeline & video (v2) -----------------------------------
    @staticmethod
    def _overlay_file_unlink(file_name: str) -> None:
        name = Path(str(file_name or "")).name
        if not name:
            return
        try:
            from .overlay import overlay_dir
            target = overlay_dir() / name
            if target.is_file():
                target.unlink()
        except Exception:
            # A missing/locked file must never fail local result cleanup.
            pass

    def _overlay_purge(self, scope: str, ref_id: str,
                       sub_id: Optional[str] = None) -> list[str]:
        """Delete overlay rows for a target; returns video file names to unlink.

        Caller holds ``self.lock`` and owns the transaction/commit.
        """
        where = "scope=? AND ref_id=?"
        args: list = [str(scope), str(ref_id)]
        if sub_id is not None:
            where += " AND sub_id=?"
            args.append(str(sub_id))
        files: list[str] = []
        for row in self._conn.execute(
                "SELECT file_name FROM overlay_video WHERE " + where, args):
            name = str(row["file_name"] or "").strip()
            if name:
                files.append(name)
        self._conn.execute("DELETE FROM overlay_video WHERE " + where, args)
        self._conn.execute("DELETE FROM overlay_timeline WHERE " + where, args)
        return files

    @locked
    def save_timeline(self, scope: str, ref_id: str, sub_id: str = "",
                      payload: Optional[dict] = None) -> Optional[dict]:
        """Store (or replace) the lightweight timeline of one saved session."""
        from .timeline import timeline_summary
        if not isinstance(payload, dict):
            raise ValueError("Timeline harus berupa objek")
        summary = timeline_summary(payload)
        if not summary:
            raise ValueError("Timeline tidak memiliki frame")
        now = time.time()
        self._conn.execute(
            "INSERT INTO overlay_timeline(scope, ref_id, sub_id, payload_json,"
            " summary_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(scope, ref_id, sub_id) DO UPDATE SET"
            " payload_json=excluded.payload_json, summary_json=excluded.summary_json,"
            " updated_at=excluded.updated_at",
            (str(scope), str(ref_id), str(sub_id or ""),
             json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
             json.dumps(summary, ensure_ascii=False), now, now))
        self._conn.commit()
        return summary

    @locked
    def timeline(self, scope: str, ref_id: str, sub_id: str = "") -> Optional[dict]:
        row = self._conn.execute(
            "SELECT payload_json FROM overlay_timeline"
            " WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or ""))).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["payload_json"] or "null")
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    @locked
    def delete_timeline(self, scope: str, ref_id: str,
                        sub_id: str = "") -> bool:
        cur = self._conn.execute(
            "DELETE FROM overlay_timeline WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or "")))
        self._conn.commit()
        return cur.rowcount > 0

    @locked
    def overlay_video(self, scope: str, ref_id: str,
                      sub_id: str = "") -> Optional[dict]:
        row = self._conn.execute(
            "SELECT file_name, size_bytes, duration_ms, has_audio, frames,"
            " settings_json, warnings_json, rendered_at FROM overlay_video"
            " WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or ""))).fetchone()
        if not row:
            return None
        data = dict(row)
        try:
            data["settings"] = json.loads(data.pop("settings_json", "") or "null") or {}
        except (TypeError, ValueError):
            data["settings"] = {}
            data.pop("settings_json", None)
        try:
            data["warnings"] = json.loads(data.pop("warnings_json", "") or "null") or []
        except (TypeError, ValueError):
            data["warnings"] = []
            data.pop("warnings_json", None)
        data["has_audio"] = bool(data.get("has_audio"))
        return data

    @locked
    def save_overlay_video(self, scope: str, ref_id: str, sub_id: str = "",
                           record: Optional[dict] = None) -> Optional[str]:
        """Persist rendered MP4 metadata; returns the previous file name."""
        record = record if isinstance(record, dict) else {}
        raw_name = str(record.get("file_name") or "").strip()
        file_name = Path(raw_name).name if raw_name else ""
        if file_name in ("", ".", ".."):
            raise ValueError("Nama file overlay wajib diisi")
        row = self._conn.execute(
            "SELECT file_name FROM overlay_video"
            " WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or ""))).fetchone()
        old_name = str(row["file_name"] or "") if row else None
        self._conn.execute(
            "INSERT INTO overlay_video(scope, ref_id, sub_id, file_name, size_bytes,"
            " duration_ms, has_audio, frames, settings_json, warnings_json, rendered_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(scope, ref_id, sub_id) DO UPDATE SET"
            " file_name=excluded.file_name, size_bytes=excluded.size_bytes,"
            " duration_ms=excluded.duration_ms, has_audio=excluded.has_audio,"
            " frames=excluded.frames, settings_json=excluded.settings_json,"
            " warnings_json=excluded.warnings_json, rendered_at=excluded.rendered_at",
            (str(scope), str(ref_id), str(sub_id or ""), file_name,
             int(record.get("size_bytes") or 0),
             int(record.get("duration_ms") or 0),
             1 if record.get("has_audio") else 0,
             int(record.get("frames") or 0),
             json.dumps(record.get("settings") or {}, ensure_ascii=False),
             json.dumps(record.get("warnings") or [], ensure_ascii=False),
             float(record.get("rendered_at") or time.time())))
        self._conn.commit()
        return old_name or None

    @locked
    def delete_overlay_video(self, scope: str, ref_id: str, sub_id: str = "",
                             *, remove_file: bool = True) -> bool:
        row = self._conn.execute(
            "SELECT file_name FROM overlay_video"
            " WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or ""))).fetchone()
        self._conn.execute(
            "DELETE FROM overlay_video WHERE scope=? AND ref_id=? AND sub_id=?",
            (str(scope), str(ref_id), str(sub_id or "")))
        self._conn.commit()
        if row and remove_file:
            self._overlay_file_unlink(str(row["file_name"] or ""))
        return bool(row)

    @locked
    def delete_overlay_data(self, scope: str, ref_id: str,
                            sub_id: str = "") -> None:
        """Remove timeline, video row and MP4 file for one session target."""
        files = self._overlay_purge(scope, ref_id, sub_id)
        self._conn.commit()
        for name in files:
            self._overlay_file_unlink(name)

    # -- event -----------------------------------------------------------
    @locked
    def save_event(self, document: dict) -> dict:
        """Create or update an Event document.

        Event results live in ``event_stage_result``/``event_lap`` and never
        enter the Quick Race ``race`` tables.  Revision increments here are
        local; the cloud sync layer remains responsible for remote revisions.
        """
        from .events import normalize_format
        if not isinstance(document, dict):
            raise ValueError("Dokumen Event harus objek")
        event_id = str(document.get("id") or "").strip()
        if not event_id:
            raise ValueError("ID Event wajib diisi")
        doc = copy.deepcopy(document)
        doc["id"] = event_id
        doc["format"] = normalize_format(doc.get("format"))
        doc.setdefault("schema_version", 1)
        doc.setdefault("championship_id", None)
        for key in ("archived_at", "archived_by", "archived", "archive_dirty"):
            doc.pop(key, None)
        now = time.time()
        row = self._conn.execute(
            "SELECT document_json FROM event_meet WHERE id=?", (event_id,)
        ).fetchone()
        old = {}
        if row:
            try:
                old = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                old = {}
        old_revision = int(old.get("revision") or 0)
        doc["revision"] = max(int(doc.get("revision") or 0), old_revision + 1)
        doc["updated_at"] = now
        club_id = doc.get("club_id") or self.club().get("club_id")
        self._conn.execute(
            "INSERT INTO event_meet (id, club_id, document_json, updated_at,"
            " remote_revision, synced_revision, sync_error)"
            " VALUES (?,?,?,?,COALESCE((SELECT remote_revision FROM event_meet WHERE id=?),0),"
            " COALESCE((SELECT synced_revision FROM event_meet WHERE id=?),0),NULL)"
            " ON CONFLICT(id) DO UPDATE SET club_id=excluded.club_id,"
            " document_json=excluded.document_json, updated_at=excluded.updated_at,"
            " sync_error=NULL",
            (event_id, club_id, json.dumps(doc, ensure_ascii=False),
             now, event_id, event_id),
        )
        self._conn.commit()
        return self.event(event_id) or doc

    @locked
    def events(self, limit: int = 200, *,
               archived: Optional[bool] = None) -> list[dict]:
        where = ""
        if archived is True:
            where = " WHERE archived_at IS NOT NULL"
        elif archived is False:
            where = " WHERE archived_at IS NULL"
        rows = self._conn.execute(
            "SELECT document_json, archived_at, archived_by, archive_dirty"
            " FROM event_meet" + where + " ORDER BY updated_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        output = []
        for row in rows:
            try:
                doc = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if isinstance(doc, dict):
                doc["archived_at"] = row["archived_at"]
                doc["archived_by"] = row["archived_by"]
                doc["archive_dirty"] = bool(row["archive_dirty"])
                output.append(doc)
        return output

    @locked
    def event(self, event_id: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT document_json, archived_at, archived_by, archive_dirty"
            " FROM event_meet WHERE id=?", (str(event_id),)
        ).fetchone()
        if not row:
            return None
        try:
            doc = json.loads(row["document_json"] or "{}")
        except (TypeError, ValueError):
            return None
        if isinstance(doc, dict):
            doc["archived_at"] = row["archived_at"]
            doc["archived_by"] = row["archived_by"]
            doc["archive_dirty"] = bool(row["archive_dirty"])
        return doc if isinstance(doc, dict) else None

    def _event_track_ids(self, event_id: str, document: Optional[dict] = None) -> list:
        """Every local track an Event can contribute records/laps to."""
        track_ids = []
        if isinstance(document, dict):
            track = document.get("track")
            local_id = str((track or {}).get("local_id") or "") \
                if isinstance(track, dict) else ""
            if local_id:
                track_ids.append(local_id)
        for row in self._conn.execute(
                "SELECT DISTINCT track_id FROM event_lap"
                " WHERE event_id=? AND track_id IS NOT NULL AND track_id<>''",
                (str(event_id),)).fetchall():
            value = str(row["track_id"] or "")
            if value and value not in track_ids:
                track_ids.append(value)
        return track_ids

    @locked
    def archive_event(self, event_id: str, archived: bool = True,
                      archived_by: Optional[str] = None) -> bool:
        """Archive or restore an Event; documents stay immutable."""
        event_id = str(event_id)
        row = self._conn.execute(
            "SELECT document_json FROM event_meet WHERE id=?", (event_id,)
        ).fetchone()
        if not row:
            return False
        now = time.time()
        self._conn.execute(
            "UPDATE event_meet SET archived_at=?, archived_by=?, archive_dirty=1,"
            " updated_at=? WHERE id=?",
            (now if archived else None,
             str(archived_by or "") if archived else None, now, event_id))
        self._conn.commit()
        try:
            document = json.loads(row["document_json"] or "{}")
        except (TypeError, ValueError):
            document = {}
        for track_id in self._event_track_ids(event_id, document):
            self.recompute_track_records(track_id)
        try:
            from .championships import refresh_published_standings
            refresh_published_standings(self)
        except Exception:
            # A broken Championship must never block Event archive/restore.
            pass
        return True

    @locked
    def save_championship(self, document: dict) -> dict:
        """Create or update a Championship document (local revision)."""
        from .championships import normalize_championship
        if not isinstance(document, dict):
            raise ValueError("Dokumen Championship harus objek")
        championship_id = str(document.get("id") or "").strip()
        if not championship_id:
            raise ValueError("ID Championship wajib diisi")
        doc = normalize_championship(dict(document, id=championship_id))
        now = time.time()
        row = self._conn.execute(
            "SELECT document_json FROM championship_meet WHERE id=?",
            (championship_id,)).fetchone()
        old = {}
        if row:
            try:
                old = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                old = {}
        current_class_ids = {str(item.get("id") or "")
                             for item in (doc.get("classes") or [])}
        if row and isinstance(old, dict):
            publication_keys = ("published_standings", "published_classes")
            explicit_empty = any(
                key in document
                and isinstance(document.get(key), (dict, list, tuple))
                and not document.get(key)
                for key in publication_keys)
            if explicit_empty:
                doc["published_standings"] = {}
                doc["published_classes"] = {}
                doc["published_at"] = None
            elif not any(key in document for key in publication_keys):
                # A normal editor save omits publication fields: keep the
                # already-published per-class snapshots and timestamp intact.
                for key in publication_keys:
                    if key in old:
                        preserved = copy.deepcopy(old.get(key))
                        if isinstance(preserved, dict):
                            preserved = {
                                class_id: value
                                for class_id, value in preserved.items()
                                if str(class_id) in current_class_ids}
                        doc[key] = preserved
                if "published_at" in old:
                    doc["published_at"] = old.get("published_at")
                doc["status"] = ("published"
                                 if doc.get("published_standings") else "draft")
            else:
                for key in publication_keys:
                    if key not in document and key in old:
                        preserved = copy.deepcopy(old.get(key))
                        if isinstance(preserved, dict):
                            preserved = {
                                class_id: value
                                for class_id, value in preserved.items()
                                if str(class_id) in current_class_ids}
                        doc[key] = preserved
        if not doc.get("published_standings"):
            doc["published_standings"] = {}
            doc["published_classes"] = {}
            doc["published_at"] = None
            doc["status"] = "draft"
        else:
            doc["published_classes"] = {
                str(class_id): True
                for class_id in doc["published_standings"]}
            if not doc.get("published_at"):
                doc["published_at"] = float(old.get("published_at") or 0) or now
            doc["status"] = "published"
        old_revision = int(old.get("revision") or 0) if isinstance(old, dict) else 0
        doc["revision"] = max(int(doc.get("revision") or 0), old_revision + 1)
        doc["updated_at"] = now
        doc["created_at"] = doc.get("created_at") or (old.get("created_at") if isinstance(old, dict) else None) or now
        club_id = doc.get("club_id") or self.club().get("club_id")
        doc["club_id"] = club_id
        self._conn.execute(
            "INSERT INTO championship_meet (id, club_id, document_json, updated_at,"
            " remote_revision, synced_revision, sync_error)"
            " VALUES (?,?,?,?,COALESCE((SELECT remote_revision FROM championship_meet WHERE id=?),0),"
            " COALESCE((SELECT synced_revision FROM championship_meet WHERE id=?),0),NULL)"
            " ON CONFLICT(id) DO UPDATE SET club_id=excluded.club_id,"
            " document_json=excluded.document_json, updated_at=excluded.updated_at,"
            " sync_error=NULL",
            (championship_id, club_id, json.dumps(doc, ensure_ascii=False),
             now, championship_id, championship_id),
        )
        self._conn.execute("DELETE FROM championship_delete WHERE id=?",
                           (championship_id,))
        self._conn.commit()
        return self.championship(championship_id) or doc

    @locked
    def championships(self, limit: int = 200) -> list[dict]:
        rows = self._conn.execute(
            "SELECT document_json FROM championship_meet"
            " ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
        output = []
        for row in rows:
            try:
                doc = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if isinstance(doc, dict):
                output.append(doc)
        return output

    @locked
    def championship(self, championship_id: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT document_json FROM championship_meet WHERE id=?",
            (str(championship_id),)).fetchone()
        if not row:
            return None
        try:
            doc = json.loads(row["document_json"] or "{}")
        except (TypeError, ValueError):
            return None
        return doc if isinstance(doc, dict) else None

    @locked
    def delete_championship(self, championship_id: str) -> bool:
        championship_id = str(championship_id)
        row = self._conn.execute(
            "SELECT document_json FROM championship_meet WHERE id=?",
            (championship_id,)).fetchone()
        if not row:
            return False
        club_id = self.club().get("club_id")
        try:
            doc = json.loads(row["document_json"] or "{}")
            if isinstance(doc, dict) and doc.get("club_id"):
                club_id = doc.get("club_id")
        except (TypeError, ValueError):
            pass
        self._conn.execute(
            "DELETE FROM championship_meet WHERE id=?", (championship_id,))
        self._conn.execute(
            "INSERT INTO championship_delete (id, club_id, remote_id,"
            " deleted_at, sync_error) VALUES (?,?,?,?,NULL)"
            " ON CONFLICT(id) DO UPDATE SET club_id=excluded.club_id,"
            " remote_id=excluded.remote_id, deleted_at=excluded.deleted_at,"
            " sync_error=NULL",
            (championship_id, club_id, None, time.time()))
        self._conn.commit()
        return True

    @locked
    def delete_event(self, event_id: str) -> bool:
        event_id = str(event_id)
        row = self._conn.execute(
            "SELECT document_json FROM event_meet WHERE id=?", (event_id,)
        ).fetchone()
        document = None
        if row:
            try:
                document = json.loads(row["document_json"] or "{}")
            except (TypeError, ValueError):
                document = None
        track_ids = self._event_track_ids(event_id, document)
        cur = self._conn.execute("DELETE FROM event_meet WHERE id=?", (event_id,))
        self._conn.execute("DELETE FROM event_stage_result WHERE event_id=?", (event_id,))
        self._conn.execute("DELETE FROM event_lap WHERE event_id=?", (event_id,))
        self._conn.execute("DELETE FROM event_lap_history WHERE event_id=?", (event_id,))
        overlay_files = self._overlay_purge("event_stage", event_id)
        self._conn.commit()
        for name in overlay_files:
            self._overlay_file_unlink(name)
        if cur.rowcount > 0:
            for track_id in track_ids:
                self.recompute_track_records(track_id)
            try:
                from .championships import refresh_published_standings
                refresh_published_standings(self)
            except Exception:
                pass
        return cur.rowcount > 0

    @locked
    def delete_event_stage_result(self, event_id: str, stage_id: str) -> bool:
        event_id = str(event_id)
        stage_id = str(stage_id)
        cur = self._conn.execute(
            "DELETE FROM event_stage_result WHERE event_id=? AND stage_id=?",
            (event_id, stage_id),
        )
        self._conn.execute(
            "DELETE FROM event_lap WHERE event_id=? AND stage_id=?",
            (event_id, stage_id),
        )
        self._conn.execute(
            "DELETE FROM event_lap_history WHERE event_id=? AND stage_id=?",
            (event_id, stage_id),
        )
        overlay_files = self._overlay_purge("event_stage", event_id, stage_id)
        self._conn.commit()
        for name in overlay_files:
            self._overlay_file_unlink(name)
        return cur.rowcount > 0

    @locked
    def update_event_stage_result_rows(self, event_id: str, stage_id: str,
                                       rows: list[dict]) -> bool:
        """Replace only the row block of an existing stage result.

        Combined qualifying re-scores earlier groups of the same round when a
        later group is saved.  Their stored laps must survive that update, so
        this method never touches ``event_lap``.
        """
        row = self._conn.execute(
            "SELECT id, result_json FROM event_stage_result"
            " WHERE event_id=? AND stage_id=?",
            (str(event_id), str(stage_id)),
        ).fetchone()
        if not row:
            return False
        try:
            payload = json.loads(row["result_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        payload["rows"] = [copy.deepcopy(item) for item in (rows or [])]
        self._conn.execute(
            "UPDATE event_stage_result SET result_json=?, sync='belum'"
            " WHERE event_id=? AND stage_id=?",
            (json.dumps(payload, ensure_ascii=False), str(event_id), str(stage_id)),
        )
        self._conn.commit()
        return True

    @locked
    def save_event_stage_result(self, event_id: str, stage_id: str, class_id: str,
                                rows: list[dict], *, track_id: Optional[str] = None,
                                laps: Optional[list[dict]] = None,
                                saved_at: Optional[float] = None) -> dict:
        """Persist one Event stage result, never a Quick Race archive."""
        event_id = str(event_id)
        stage_id = str(stage_id)
        class_id = str(class_id)
        if not self.event(event_id):
            raise ValueError("Event tidak ditemukan")
        rows = [copy.deepcopy(row) for row in (rows or [])]
        now = float(saved_at if saved_at is not None else time.time())
        encoded = json.dumps({"rows": rows, "track_id": track_id,
                              "saved_at": now}, ensure_ascii=False)
        old = self._conn.execute(
            "SELECT id FROM event_stage_result WHERE event_id=? AND stage_id=?",
            (event_id, stage_id),
        ).fetchone()
        result_id = old["id"] if old else str(uuid.uuid4())
        self._conn.execute(
            "INSERT INTO event_stage_result"
            " (id,event_id,stage_id,class_id,result_json,saved_at,sync)"
            " VALUES (?,?,?,?,?,?,'belum')"
            " ON CONFLICT(event_id,stage_id) DO UPDATE SET"
            " class_id=excluded.class_id, result_json=excluded.result_json,"
            " saved_at=excluded.saved_at, sync='belum'",
            (result_id, event_id, stage_id, class_id, encoded, now),
        )
        self._conn.execute(
            "DELETE FROM event_lap WHERE event_id=? AND stage_id=?",
            (event_id, stage_id),
        )
        for lap in laps or []:
            entry_id = str(lap.get("entry_id") or "").strip()
            if not entry_id:
                continue
            try:
                lap_ms = int(round(float(lap.get("lap_ms"))))
            except (TypeError, ValueError, OverflowError):
                continue
            if lap_ms <= 0:
                continue
            source = str(lap.get("source") or "decoder")
            valid = lap.get("valid")
            if valid is None:
                valid = source not in ("estimated", "synthetic")
            self._conn.execute(
                "INSERT INTO event_lap (event_id,stage_id,class_id,entry_id,"
                " account_id,track_id,lap_no,lap_ms,source,valid,reviewed,recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (event_id, stage_id, class_id, entry_id,
                 lap.get("account_id") or None,
                 lap.get("track_id") or track_id or None,
                 lap.get("lap_no"), lap_ms, source, 1 if valid else 0,
                 1 if lap.get("reviewed") else 0, now),
            )
        self._conn.commit()
        return self.event_stage_result(event_id, stage_id) or {}

    @locked
    def event_stage_result(self, event_id: str, stage_id: str) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM event_stage_result WHERE event_id=? AND stage_id=?",
            (str(event_id), str(stage_id)),
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        try:
            payload = json.loads(result.pop("result_json") or "{}")
        except (TypeError, ValueError):
            payload = {}
        result.update(payload)
        return result

    @locked
    def event_stage_results(self, event_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT stage_id FROM event_stage_result WHERE event_id=?"
            " ORDER BY saved_at", (str(event_id),),
        ).fetchall()
        output = []
        for row in rows:
            result = self.event_stage_result(event_id, row["stage_id"])
            if result:
                output.append(result)
        return output

    @locked
    def event_laps(self, event_id: str, *, track_id: Optional[str] = None,
                   account_id: Optional[str] = None, entry_id: Optional[str] = None,
                   valid_only: bool = True, limit: int = 5000) -> list[dict]:
        query = "SELECT * FROM event_lap WHERE event_id=?"
        args = [str(event_id)]
        if track_id is not None:
            query += " AND track_id=?"
            args.append(str(track_id))
        if account_id is not None:
            query += " AND account_id=?"
            args.append(str(account_id))
        if entry_id is not None:
            query += " AND entry_id=?"
            args.append(str(entry_id))
        if valid_only:
            query += " AND valid=1"
        query += " ORDER BY lap_ms ASC, recorded_at ASC LIMIT ?"
        args.append(int(limit))
        return [dict(row) for row in self._conn.execute(query, args).fetchall()]

    @locked
    def event_stage_laps(self, event_id: str, stage_id: str) -> list[dict]:
        """Return every lap of one stage in running order, including reviews."""
        rows = self._conn.execute(
            "SELECT * FROM event_lap WHERE event_id=? AND stage_id=?"
            " ORDER BY entry_id ASC, lap_no ASC, id ASC",
            (str(event_id), str(stage_id)),
        ).fetchall()
        return [dict(row) for row in rows]

    @locked
    def mark_event_lap_reviewed(self, event_id: str, stage_id: str,
                                lap_ids: list, reviewed: bool = True) -> int:
        """Mark suspicious laps as reviewed without touching their times."""
        ids = []
        for value in lap_ids or []:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        cur = self._conn.execute(
            f"UPDATE event_lap SET reviewed=? WHERE event_id=? AND stage_id=?"
            f" AND id IN ({marks})",
            (1 if reviewed else 0, str(event_id), str(stage_id), *ids),
        )
        self._conn.commit()
        return cur.rowcount

    @locked
    def push_event_lap_history(self, event_id: str, stage_id: str,
                               entry_id: Optional[str], action: str,
                               payload: dict) -> None:
        """Remember the state before a saved-lap correction, keeping 20."""
        event_id = str(event_id)
        stage_id = str(stage_id)
        self._conn.execute(
            "INSERT INTO event_lap_history"
            " (event_id,stage_id,entry_id,action,payload_json,created_at)"
            " VALUES (?,?,?,?,?,?)",
            (event_id, stage_id, str(entry_id or ""), str(action or ""),
             json.dumps(payload or {}, ensure_ascii=False), time.time()),
        )
        self._conn.execute(
            "DELETE FROM event_lap_history WHERE event_id=? AND stage_id=?"
            " AND id NOT IN (SELECT id FROM event_lap_history"
            " WHERE event_id=? AND stage_id=? ORDER BY id DESC LIMIT 20)",
            (event_id, stage_id, event_id, stage_id),
        )
        self._conn.commit()

    @locked
    def pop_event_lap_history(self, event_id: str, stage_id: str) -> Optional[dict]:
        """Remove and return the newest saved-lap correction snapshot."""
        row = self._conn.execute(
            "SELECT id, payload_json FROM event_lap_history"
            " WHERE event_id=? AND stage_id=? ORDER BY id DESC LIMIT 1",
            (str(event_id), str(stage_id)),
        ).fetchone()
        if not row:
            return None
        self._conn.execute("DELETE FROM event_lap_history WHERE id=?", (row["id"],))
        self._conn.commit()
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        return payload if isinstance(payload, dict) else {}

    @locked
    def event_lap_history_count(self, event_id: str, stage_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM event_lap_history"
            " WHERE event_id=? AND stage_id=?",
            (str(event_id), str(stage_id)),
        ).fetchone()
        return int(row["n"] or 0) if row else 0

    # -- member ----------------------------------------------------------
    def member_for_transponder(self, transponder):
        priority = {"cloud": 0, "website": 0, "local_guest": 1, "local": 1, "guest": 2}
        return next((m for m in sorted(self.members(), key=lambda m: priority.get(m.get("source"), 3)) if m.get("status") == "active"
                     and str(transponder) in {str(t) for t in m.get("transponder", [])}), None)

    @locked
    def save_local_guest(self, transponder, name: str, tts_name: str,
                         nick: str = "", kelas: str = "", mobil: str = "") -> dict:
        """An observed transponder gets a local guest identity, never an account link."""
        tp = str(int(transponder))
        if tp not in self.observed_transponders():
            raise ValueError("Transponder belum terbaca. Gunakan Tangkap transponder.")
        name, tts_name = str(name or "").strip(), str(tts_name or "").strip()
        if not name or not tts_name:
            raise ValueError("Nama dan nama TTS wajib diisi")
        current = next((m for m in self.members() if tp in {str(x) for x in m["transponder"]}
                        and m.get("source") in ("cloud", "website")), None)
        if current:
            raise ValueError("Transponder sudah terdaftar pada member club")
        old = next((m for m in self.members() if tp in {str(x) for x in m["transponder"]}
                    and m.get("source") in ("local_guest", "local")), None)
        mid = old["id"] if old else "local-guest-" + uuid.uuid4().hex
        self._conn.execute(
            "INSERT INTO member (id,name,nick,kelas,mobil,role,status,transponder,updated_at,source,tts_name)"
            " VALUES (?,?,?,?,?,'guest','active',?,?,'local_guest',?)"
            " ON CONFLICT(id) DO UPDATE SET name=excluded.name,nick=excluded.nick,"
            " kelas=excluded.kelas,mobil=excluded.mobil,transponder=excluded.transponder,"
            " updated_at=excluded.updated_at,source='local_guest',tts_name=excluded.tts_name",
            (mid, name, str(nick or ""), str(kelas or ""), str(mobil or ""),
             json.dumps([int(tp)]), time.time(), tts_name))
        self._conn.commit()
        return next(m for m in self.members() if m["id"] == mid)

    @locked
    def resolve_local_guest(self, transponder, account_id: str) -> bool:
        """Remove a local alias only after operator accepts the account profile."""
        tp = str(int(transponder))
        candidate = next((m for m in self.members() if m["id"] == account_id
                          and m.get("source") in ("guest", "cloud")
                          and tp in {str(x) for x in m["transponder"]}), None)
        if not candidate:
            raise ValueError("Profil akun belum tersedia untuk transponder ini")
        aliases = [m["id"] for m in self.members() if m.get("source") in ("local_guest", "local")
                   and tp in {str(x) for x in m["transponder"]}]
        for mid in aliases:
            self._conn.execute("DELETE FROM member WHERE id=?", (mid,))
        self._conn.commit()
        return bool(aliases)

    @locked
    def delete_local_guest(self, member_id: str) -> bool:
        """Remove an operator-created guest without touching cloud identities."""
        row = self._conn.execute("SELECT source FROM member WHERE id=?", (member_id,)).fetchone()
        if not row or row[0] != "local_guest":
            return False
        self._conn.execute("DELETE FROM member WHERE id=?", (member_id,))
        self._conn.commit()
        return True

    @locked
    def delete_member(self, member_id: str) -> bool:
        """Delete only locally-created offline drivers.

        Website members are authoritative and are refreshed by member sync.
        """
        row = self._conn.execute("SELECT source FROM member WHERE id=?", (member_id,)).fetchone()
        if not row or row[0] in ("cloud", "website", "guest"):
            return False
        cur = self._conn.execute("DELETE FROM member WHERE id=?", (member_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def observe_transponder(self, transponder):
        self._conn.execute("INSERT INTO observed_transponder(transponder,observed_at) VALUES (?,?) "
                           "ON CONFLICT(transponder) DO UPDATE SET observed_at=excluded.observed_at",
                           (str(int(transponder)), time.time()))
        self._conn.commit()

    def observed_transponders(self):
        recent = [row[0] for row in self._conn.execute(
            "SELECT transponder FROM observed_transponder WHERE observed_at>? ORDER BY observed_at DESC LIMIT 100",
            (time.time()-86400,))]
        # An offline guest may reconnect days later. Keep its ID eligible for
        # account lookup even after the observation window has elapsed.
        guests = [str(tp) for row in self._conn.execute(
            "SELECT transponder FROM member WHERE source='local_guest'")
            for tp in json.loads(row[0] or "[]")]
        return list(dict.fromkeys(recent + guests))

    def save_member(self, data, *, _commit=True, _source=None):
        with self.lock:
            name = str(data.get("name") or "").strip()
            if not name:
                raise ValueError("Nama pembalap wajib diisi")
            mid = str(data.get("id") or "m-" + uuid.uuid4().hex)
            raw = data.get("transponder", [])
            if isinstance(raw, str):
                raw = raw.replace(",", " ").split()
            try:
                ids = [int(x) for x in raw]
            except (TypeError, ValueError):
                raise ValueError("ID transponder harus bilangan bulat")
            if any(x < 0 or x > 4294967295 for x in ids) or len(ids) != len(set(ids)):
                raise ValueError("ID transponder tidak sah atau ganda")
            members = self.members()
            for m in members:
                if m["id"] != mid and set(m["transponder"]) & set(ids):
                    raise ValueError("Transponder sudah terdaftar pada " + m["name"])
            old = next((m for m in members if m["id"] == mid), {})
            if old.get("source") in ("cloud", "guest"):
                raise ValueError("Modifikasi member akun dan transponder melalui website")
            source = old.get("source") or _source or "local"
            self._conn.execute(
                "INSERT INTO member (id,name,nick,kelas,mobil,role,status,transponder,updated_at,source,tts_name,avatar_url) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "name=excluded.name,nick=excluded.nick,kelas=excluded.kelas,mobil=excluded.mobil,"
                "transponder=excluded.transponder,updated_at=excluded.updated_at,"
                "tts_name=excluded.tts_name,avatar_url=excluded.avatar_url",
                (mid,name,str(data.get("nick") or ""),str(data.get("kelas") or ""),
                 str(data.get("mobil") or ""),old.get("role", "member"),
                 old.get("status", "active"),json.dumps(ids),time.time(),source,
                 str(data.get("tts_name") or old.get("tts_name") or ""),
                 str(data.get("avatar_url") or old.get("avatar_url") or "")))
            if _commit:
                self._conn.commit()
            return next(m for m in self.members() if m["id"] == mid)

    def import_members(self, rows):
        if not isinstance(rows, list) or len(rows) > 2000:
            raise ValueError("Gunakan array JSON member, maksimal 2000 baris")
        identifiers = set()
        with self.lock, self._conn:
            for row in rows:
                if not isinstance(row, dict) or not row.get("id"):
                    raise ValueError("Setiap member impor harus memiliki id dan name")
                mid = "web-" + str(row["id"])
                if mid in identifiers:
                    raise ValueError("ID member ganda dalam berkas impor")
                identifiers.add(mid)
                self.save_member(dict(row, id=mid), _commit=False, _source="website")
        return len(rows)

    @locked
    def members(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM member ORDER BY status ASC, name COLLATE NOCASE").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["transponder"] = json.loads(d.get("transponder") or "[]")
            d["transponder_details"] = json.loads(d.get("transponder_details") or "[]")
            out.append(d)
        return out

    # -- class catalog ---------------------------------------------------
    @locked
    def classes(self, *, include_inactive: bool = False) -> list[dict]:
        """Club-level class catalog used by Events and driver garages.

        ``id`` is the stable class_id.  ``key`` is a human slug that may later
        be mapped to a global class, but Events always store ``id`` so a
        renamed class never breaks historical results.
        """
        where = "" if include_inactive else " WHERE active=1"
        rows = self._conn.execute(
            "SELECT * FROM rc_class" + where +
            " ORDER BY sort_order, name COLLATE NOCASE").fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["active"] = bool(item.get("active"))
            output.append(item)
        return output

    @staticmethod
    def _class_key(name: str, key: str = "") -> str:
        raw = str(key or name or "").strip().lower()
        cleaned = "".join(ch if ch.isalnum() else "-" for ch in raw)
        while "--" in cleaned:
            cleaned = cleaned.replace("--", "-")
        return cleaned.strip("-") or "kelas"

    @locked
    def save_class(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Kelas harus objek")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Nama kelas wajib diisi")
        if len(name) > 80:
            raise ValueError("Nama kelas terlalu panjang")
        class_id = str(data.get("id") or "cls-" + uuid.uuid4().hex)
        existing = self._conn.execute("SELECT source FROM rc_class WHERE id=?", (class_id,)).fetchone()
        if existing and existing["source"] == "cloud":
            raise ValueError("Kelas dari website hanya dapat diubah di website")
        key = self._class_key(name, data.get("key"))
        duplicate = self._conn.execute(
            "SELECT id FROM rc_class WHERE name=? COLLATE NOCASE AND id<>?",
            (name, class_id)).fetchone()
        if duplicate:
            raise ValueError("Nama kelas sudah ada")
        duplicate = self._conn.execute(
            "SELECT id FROM rc_class WHERE key=? COLLATE NOCASE AND id<>?",
            (key, class_id)).fetchone()
        if duplicate:
            raise ValueError("Kunci kelas sudah dipakai kelas lain")
        scope = str(data.get("scope") or "club").lower()
        if scope != "club":
            raise ValueError("Katalog kelas dimulai dari scope club")
        try:
            sort_order = int(data.get("sort_order") or 0)
        except (TypeError, ValueError):
            sort_order = 0
        self._conn.execute(
            "INSERT INTO rc_class (id,key,name,scale,surface,drive,power,motor,"
            " ruleset,scope,club_id,active,sort_order,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET key=excluded.key, name=excluded.name,"
            " scale=excluded.scale, surface=excluded.surface, drive=excluded.drive,"
            " power=excluded.power, motor=excluded.motor, ruleset=excluded.ruleset,"
            " scope=excluded.scope, active=excluded.active,"
            " sort_order=excluded.sort_order, updated_at=excluded.updated_at",
            (class_id, key, name,
             str(data.get("scale") or "").strip()[:40],
             str(data.get("surface") or "").strip()[:40],
             str(data.get("drive") or "").strip()[:40],
             str(data.get("power") or "").strip()[:40],
             str(data.get("motor") or "").strip()[:60],
             str(data.get("ruleset") or "").strip()[:80],
             scope, self.club().get("club_id"),
             1 if data.get("active", True) else 0,
             sort_order, time.time()))
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM rc_class WHERE id=?", (class_id,)).fetchone()
        item = dict(row)
        item["active"] = bool(item.get("active"))
        return item

    @locked
    def delete_class(self, class_id: str) -> bool:
        class_id = str(class_id)
        existing = self._conn.execute("SELECT source FROM rc_class WHERE id=?", (class_id,)).fetchone()
        if existing and existing["source"] == "cloud":
            raise ValueError("Kelas dari website hanya dapat diarsipkan di website")
        for event in self.events():
            if any(str(item.get("id")) == class_id
                   for item in (event.get("classes") or [])):
                raise ValueError("Kelas dipakai Event dan tidak dapat dihapus")
        for member in self.members():
            for detail in member.get("transponder_details") or []:
                if str(detail.get("class_id") or "") == class_id:
                    raise ValueError("Kelas dipakai garage pembalap dan tidak dapat dihapus")
        cur = self._conn.execute("DELETE FROM rc_class WHERE id=?", (class_id,))
        self._conn.execute("DELETE FROM track_record WHERE class_id=?", (class_id,))
        self._conn.commit()
        if cur.rowcount > 0:
            track_ids = [str(row["id"]) for row in self._conn.execute(
                "SELECT id FROM track").fetchall()]
            for track_id in track_ids:
                self.recompute_track_records(track_id)
        return cur.rowcount > 0

    # -- preset ----------------------------------------------------------
    @locked
    def presets(self) -> list[dict]:
        rows = self._conn.execute("SELECT * FROM preset WHERE deleted=0 ORDER BY rowid").fetchall()
        return [dict(r) for r in rows]

    @locked
    def preset(self, pid: str) -> Optional[dict]:
        r = self._conn.execute("SELECT * FROM preset WHERE deleted=0 AND id = ?", (pid,)).fetchone()
        return dict(r) if r else None

    @locked
    def save_preset(self, data: dict) -> dict:
        from .race_config import normalize
        now = time.time()
        pid = (data.get("id") or "").strip()
        existing = None
        if pid:
            row = self._conn.execute("SELECT * FROM preset WHERE id = ?", (pid,)).fetchone()
            existing = dict(row) if row else None
        cfg = normalize(data, existing or None)
        nama, target, nilai = cfg["name"], cfg["target"], cfg["value"]
        start, rank = cfg["start_mode"], cfg["rank"]
        cd, sound = cfg["cd"], int(cfg["sound"])
        random_go = int(cfg["random_go"])
        target_time_ms = cfg["target_time_ms"]
        lap_finish_mode = cfg["lap_finish_mode"]
        stagger_mode = cfg["stagger_mode"]
        stagger_gap_ms = cfg["stagger_gap_ms"]
        # The website still reads the old random-delay window. Keep it aligned
        # with the single Random GO switch instead of leaving the legacy
        # column at its stale default for every preset.
        random_delay_max = 3 if random_go else 2

        if existing:
            self._conn.execute(
                "UPDATE preset SET name=?, target=?, value=?, rank=?, start_mode=?,"
                " cd=?, sound=?, random_go=?, target_time_ms=?, finish_current_lap=1,"
                " lap_finish_mode=?, stagger_mode=?, stagger_gap_ms=?,"
                " random_delay_min=1, random_delay_max=?, updated_at=?, deleted=0 WHERE id=?",
                (nama, target, nilai, rank, start, cd, sound, random_go, target_time_ms,
                 lap_finish_mode, stagger_mode, stagger_gap_ms, random_delay_max, now, pid))
        else:
            pid = pid or str(uuid.uuid4())
            self._conn.execute(
                "INSERT INTO preset (id, name, target, value, rank, start_mode, cd,"
                " sound, random_go, target_time_ms, finish_current_lap, lap_finish_mode,"
                " stagger_mode, stagger_gap_ms, random_delay_min, random_delay_max,"
                " updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,1,?,?,?,1,?,?)",
                (pid, nama, target, nilai, rank, start, cd, sound, random_go, target_time_ms,
                 lap_finish_mode, stagger_mode, stagger_gap_ms, random_delay_max, now))
        self._conn.execute("UPDATE preset SET synced=0, mutation_id=?, sync_error=NULL WHERE id=?",
                           (str(uuid.uuid4()), pid))
        self._conn.commit()
        return self.preset(pid) or {}

    @locked
    def delete_preset(self, pid: str) -> bool:
        if self._conn.execute("SELECT COUNT(*) FROM preset WHERE deleted=0").fetchone()[0] <= 1:
            raise ValueError("Minimal satu preset harus ada")
        cur = self._conn.execute("UPDATE preset SET deleted=1, synced=0, mutation_id=?, "
                                 "sync_error=NULL WHERE id=?", (str(uuid.uuid4()), pid))
        self._conn.commit()
        return cur.rowcount > 0

    # -- practice -------------------------------------------------------
    @locked
    def simpan_practice(self, session: dict, *, club_id: Optional[str] = None) -> str:
        """Persist an automatic idle-practice session and its lap grouping.

        The payload keeps transponder identity and driver metadata together so
        an account link can be resolved later without changing old history.
        """
        sid = str(session.get("id") or uuid.uuid4())
        data = dict(session)
        data.pop("revision", None)
        data.pop("result_json", None)
        data.pop("sync", None)
        data.pop("visibility", None)
        data.setdefault("schema_version", 1)
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
        old = self._conn.execute("SELECT result_json FROM practice_session WHERE id=?", (sid,)).fetchone()
        if old and old[0] == encoded:
            return sid
        self._conn.execute(
            "INSERT INTO practice_session"
            "(id,club_id,track_id,track_name,started_at,ended_at,sync,result_json)"
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "track_name=excluded.track_name, ended_at=excluded.ended_at, "
            "sync='belum', result_json=excluded.result_json, revision=practice_session.revision+1",
            (sid, club_id or self.club().get("club_id"), data.get("track_id"),
             data.get("track_name") or "", float(data.get("started_at") or time.time()),
             data.get("ended_at"), "belum", encoded),
        )
        self._conn.commit()
        return sid

    @locked
    def practice_sessions(self, limit: int = 200, *, pending_only: bool = False) -> list[dict]:
        where = " WHERE sync != 'terkirim'" if pending_only else ""
        rows = self._conn.execute(
            f"SELECT * FROM practice_session{where} ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for row in rows:
            value = dict(row)
            try:
                payload = json.loads(value.get("result_json") or "{}")
            except (TypeError, ValueError):
                payload = {}
            value.update(payload)
            value.pop("visibility", None)
            value["sync"] = row["sync"]
            out.append(value)
        return out

    @locked
    def practice(self, sid: str) -> Optional[dict]:
        rows = self.practice_sessions(1000)
        return next((row for row in rows if row.get("id") == sid), None)

    @locked
    def hapus_practice_lokal(self, sid: str) -> bool:
        cur = self._conn.execute("DELETE FROM practice_session WHERE id=?", (sid,))
        self._conn.commit()
        return cur.rowcount > 0

    @locked
    def tandai_practice_terkirim(self, sid: str, remote_id: Optional[str] = None,
                                *, revision: Optional[int] = None) -> bool:
        cur = self._conn.execute(
            "UPDATE practice_session SET sync='terkirim' WHERE id=?" +
            (" AND revision=?" if revision is not None else ""),
            (sid, revision) if revision is not None else (sid,))
        self._conn.commit()
        return cur.rowcount > 0

    # Practice is personal owner-only history. There is no public/private
    # toggle to sync; deleting a local copy leaves the owner's cloud history.

    # -- race ------------------------------------------------------------
    @locked
    def simpan_race(self, race: dict) -> str:
        """Simpan sesi selesai beserta pembalap dan lap. Idempoten per id."""
        c = self._conn
        rid = race["id"]
        existing = c.execute("SELECT club_id FROM race WHERE id=?", (rid,)).fetchone()
        club_id = existing["club_id"] if existing else self.club().get("club_id")
        try:
            club_id = str(uuid.UUID(club_id)) if club_id else None
        except (ValueError, TypeError, AttributeError):
            club_id = None
        c.execute(
            "INSERT OR REPLACE INTO race (id, name, track_id, track_name, track_width,"
            " cfg, started_at, ended_at, status, sync, remote_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (rid, race["name"], race.get("track_id"), race.get("track_name"),
             race.get("track_width"), json.dumps(race.get("cfg") or {}),
             race["started_at"], race.get("ended_at"),
             race.get("status", "saved"), race.get("sync", "belum"),
             race.get("remote_id")))
        c.execute("DELETE FROM race_driver WHERE race_id = ?", (rid,))
        c.execute("DELETE FROM race_lap WHERE race_id = ?", (rid,))
        for d in race.get("drivers") or []:
            c.execute(
                "INSERT INTO race_driver (race_id, pos, uid, name, nick, kelas,"
                " transponder, luar, best_ms, dur_us, kmh)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (rid, d.get("pos"), d.get("uid"), d.get("name"), d.get("nick"),
                 d.get("kelas"), d.get("transponder"), 1 if d.get("luar") else 0,
                 d.get("best_ms"), d.get("dur_us"), d.get("kmh")))
            for seq, lap in enumerate(d.get("laps") or [], 1):
                c.execute(
                    "INSERT INTO race_lap (race_id, transponder, seq, lap_ms, at,"
                    " rssi, dur_us, skip) VALUES (?,?,?,?,?,?,?,0)",
                    (rid, d.get("transponder"), seq, int(lap),
                     race.get("ended_at") or race["started_at"], None, None))
        c.execute("UPDATE race SET result_json=?, club_id=? WHERE id=?", (json.dumps(race, ensure_ascii=False), club_id, rid))
        c.commit()
        return rid

    @locked
    def races(self, track_id: Optional[str] = None, limit: int = 200) -> list[dict]:
        q = ("SELECT r.*, (SELECT COUNT(*) FROM race_driver d WHERE d.race_id = r.id)"
             " AS n_driver, (SELECT COUNT(*) FROM race_lap l WHERE l.race_id = r.id)"
             " AS n_lap, (SELECT MIN(best_ms) FROM race_driver d WHERE d.race_id = r.id)"
             " AS best FROM race r")
        args: list = []
        if track_id:
            q += " WHERE r.track_id = ?"
            args.append(track_id)
        q += " ORDER BY r.started_at DESC LIMIT ?"
        args.append(limit)
        out = []
        for row in self._conn.execute(q, args).fetchall():
            d = dict(row)
            # cfg disimpan sebagai JSON; UI butuh objek, bukan string
            try:
                d["cfg"] = json.loads(d.get("cfg") or "{}")
            except ValueError:
                d["cfg"] = {}
            saved = json.loads(d.get("result_json") or "null")
            d.pop("result_json", None)
            if saved:
                d["elapsed_ms"] = max(0, (saved.get("end_decoder_ts") or 0) - (saved.get("start_decoder_ts") or 0))
            out.append(d)
        return out

    @locked
    def race(self, rid: str) -> Optional[dict]:
        r = self._conn.execute("SELECT * FROM race WHERE id = ?", (rid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        if d.get("result_json"):
            saved = json.loads(d["result_json"])
            saved.update({k: d[k] for k in ("club_id", "sync", "remote_id")})
            return saved
        d["cfg"] = json.loads(d.get("cfg") or "{}")
        d["drivers"] = []
        for row in self._conn.execute(
                "SELECT * FROM race_driver WHERE race_id = ? ORDER BY pos", (rid,)):
            dd = dict(row)
            dd["laps"] = [x[0] for x in self._conn.execute(
                "SELECT lap_ms FROM race_lap WHERE race_id = ? AND transponder = ?"
                " ORDER BY seq", (rid, dd["transponder"]))]
            dd["kmh"] = None
            d["drivers"].append(dd)
        from .race_results import result_rows
        d["drivers"] = result_rows(d["drivers"], d["cfg"])
        return d

    @locked
    def import_remote_races(self, rows: list[dict], club_id: str) -> int:
        """Merge shared races from Supabase without replacing local pending work."""
        imported = 0
        for remote in rows or []:
            rid = str(remote.get("source_race_id") or remote.get("id") or "").strip()
            if not rid:
                continue
            old = self._conn.execute("SELECT sync, remote_id FROM race WHERE id=?", (rid,)).fetchone()
            if old and old["sync"] != "terkirim":
                # A local/offline result always wins until its upload is acknowledged.
                continue
            session = remote.get("session_data") or {}
            results = remote.get("results") or []
            drivers = []
            for i, row in enumerate(results, 1):
                laps = list(row.get("laps_ms") or row.get("laps") or [])
                drivers.append({
                    "uid": row.get("uid") or str(uuid.uuid4()),
                    "no": row.get("no") or i, "name": row.get("name") or row.get("driver") or "",
                    "nick": row.get("nickname") or "", "kelas": row.get("class") or row.get("kelas") or "",
                    "account_id": row.get("user_id") or row.get("driver_id"),
                    "member_id": row.get("user_id") or row.get("driver_id"),
                    "transponder": row.get("transponder") if row.get("transponder") is not None else -i, "laps": laps,
                    "passings": row.get("passings") or [], "pos": row.get("position"),
                    "best_ms": row.get("best_ms"), "top3_ms": row.get("top3_ms"),
                    "top5_ms": row.get("top5_ms"),
                    "consecutive_ms": row.get("consecutive_ms"),
                    "consecutive5_ms": row.get("consecutive5_ms"),
                    "p80_ms": row.get("p80_ms"),
                    "consistency": row.get("consistency"), "top_speed_kmh": row.get("top_speed_kmh"),
                    "average_speed_kmh": row.get("average_speed_kmh"),
                    "lap_meta": row.get("lap_meta") or [],
                    "result_status": row.get("result_status"),
                    "classification": row.get("classification"),
                    "real_laps": row.get("real_laps"),
                })
            raced_at = remote.get("raced_at")
            try:
                started = datetime.datetime.fromisoformat(str(raced_at).replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError, OverflowError):
                started = time.time()
            data = {
                "id": rid, "club_id": club_id, "remote_id": remote.get("id"),
                "name": remote.get("name") or "Race", "track_id": session.get("track_id"),
                "track_name": remote.get("track_name") or "", "started_at": started,
                "ended_at": session.get("ended_at") or started, "status": "saved", "sync": "terkirim",
                "cfg": session.get("configuration") or {}, "loop_width_m": session.get("loop_width_m"),
                "start_decoder_ts": session.get("start_decoder_ts"), "end_decoder_ts": session.get("end_decoder_ts"),
                "finish_reason": session.get("finish_reason"), "timing_interrupted": session.get("timing_interrupted"),
                "drivers": drivers, "log": [],
                "source": session.get("source"),
            }
            self.simpan_race(data)
            self._conn.execute("UPDATE race SET sync='terkirim', remote_id=?, club_id=? WHERE id=?",
                               (remote.get("id"), club_id, rid))
            imported += 1
        self._conn.commit()
        return imported

    @locked
    def remove_missing_remote_races(self, remote_ids: set[str], club_id: str) -> int:
        """Reflect deletions made by another logged-in application."""
        rows = self._conn.execute(
            "SELECT id, remote_id FROM race WHERE club_id=? AND sync='terkirim' AND remote_id IS NOT NULL",
            (club_id,)).fetchall()
        removed = 0
        for row in rows:
            if row["remote_id"] not in remote_ids:
                self._conn.execute("DELETE FROM race WHERE id=?", (row["id"],))
                removed += 1
        if removed:
            self._conn.commit()
        return removed

    @locked
    def tandai_terkirim(self, rid: str, remote_id: Optional[str] = None) -> bool:
        cur = self._conn.execute(
            "UPDATE race SET sync = 'terkirim', remote_id = COALESCE(?, remote_id)"
            " WHERE id = ?", (remote_id, rid))
        self._conn.commit()
        return cur.rowcount > 0

    @locked
    def hapus_race(self, rid: str) -> bool:
        row = self._conn.execute("SELECT club_id, remote_id, track_id FROM race WHERE id=?", (rid,)).fetchone()
        if not row:
            return False
        with self._conn:
            if row["club_id"]:
                self._conn.execute("INSERT OR IGNORE INTO race_deletion(id,club_id,remote_id,deleted_at) VALUES (?,?,?,?)",
                                   (rid, row["club_id"], row["remote_id"], time.time()))
            self._conn.execute("DELETE FROM race WHERE id=?", (rid,))
            overlay_files = self._overlay_purge("race", str(rid))
        for name in overlay_files:
            self._overlay_file_unlink(name)
        # Recompute overall + per-class records from remaining saved results.
        self.recompute_track_records(str(row["track_id"] or ""))
        return True

    @locked
    def pending_race_deletions(self, club_id: str) -> list[dict]:
        return [dict(row) for row in self._conn.execute(
            "SELECT * FROM race_deletion WHERE club_id=? ORDER BY deleted_at", (club_id,))]

    @locked
    def acknowledge_race_deletion(self, rid: str) -> None:
        self._conn.execute("DELETE FROM race_deletion WHERE id=?", (rid,))
        self._conn.commit()

    @locked
    def ringkasan(self) -> dict:
        c = self._conn
        return {
            "races": c.execute("SELECT COUNT(*) FROM race").fetchone()[0],
            "belum_terkirim": c.execute(
                "SELECT COUNT(*) FROM race WHERE sync != 'terkirim'").fetchone()[0],
            "total_lap": c.execute("SELECT COUNT(*) FROM race_lap").fetchone()[0],
            "tracks": c.execute("SELECT COUNT(*) FROM track WHERE deleted=0").fetchone()[0],
            "members": c.execute("SELECT COUNT(*) FROM member").fetchone()[0],
            "track_belum_sinkron": c.execute(
                "SELECT COUNT(*) FROM track WHERE synced = 0").fetchone()[0],
        }

    @locked
    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass


# The decoder callback and ThreadingHTTPServer share this connection.
from functools import wraps as _wraps

def _locked(method):
    @_wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapped

for _name, _method in list(vars(ClubStore).items()):
    if callable(_method) and not _name.startswith("_"):
        setattr(ClubStore, _name, _locked(_method))
