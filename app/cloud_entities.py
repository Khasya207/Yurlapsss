"""Versioned track/preset synchronization; all network work runs off the timing thread."""
from __future__ import annotations

import json
import time
import uuid
from .member_sync import _read_all

KINDS = {
    "track": ("club_tracks", {"name": "name", "addr": "address", "width_m": "width_m",
                             "loop_width_m": "loop_width_m", "note": "note", "best_ms": "best_ms", "holder": "holder",
                             "country_code": "country_code", "province": "province", "city": "city",
                             "postal_code": "postal_code", "track_id": "track_id",
                             "min_lap_ms": "min_lap_ms", "active": "is_active"}),
    "preset": ("club_presets", {"name": "name", "target": "target", "value": "value",
                                "rank": "rank", "start_mode": "start_mode", "cd": "cd", "sound": "sound",
                                "random_delay_max": "random_delay_max", "target_time_ms": "target_time_ms",
                                "finish_current_lap": "finish_current_lap", "stagger_mode": "stagger_mode",
                                "stagger_gap_ms": "stagger_gap_ms"}),
}


def remote_id(club_id, kind, local_id):
    try:
        return str(uuid.UUID(local_id))
    except ValueError:
        return str(uuid.uuid5(uuid.UUID(club_id), kind + ":" + local_id))


def _data(row, kind):
    data = {remote: row.get(local) for local, remote in KINDS[kind][1].items()}
    if kind == "track":
        data["is_active"] = bool(row.get("active"))
    else:
        # Older website releases still store these fields. Keep sending a
        # valid fixed countdown step even though v0.6.0 no longer stores it,
        # and force current-lap time finishing as the only supported mode.
        data["finish_current_lap"] = True
        data["countdown_step_ms"] = 1500
        # The old site derives randomness from random_delay_max. Encode the
        # single Random GO switch so a desktop -> cloud -> desktop round trip
        # does not silently turn randomization on or off.
        data["random_delay_min"] = 1
        data["random_delay_max"] = 3 if row.get("random_go") else 2
    return data


def _preset_for_local(row):
    """Sanitize presets pulled from older website schema versions."""
    row = dict(row)
    if row.get("rank") in ("position", "lapsTime"):
        row["rank"] = "result"
    if row.get("rank") == "consecutive":
        row["rank"] = "consecutive3"
    if row.get("rank") not in ("result", "best", "top3", "top5",
                               "consecutive3", "consecutive5"):
        row["rank"] = "result"
    if row.get("target") not in ("time", "laps"):
        row["target"] = "time"
    try:
        row["value"] = max(1, min(86400, int(row.get("value") or 1)))
    except (TypeError, ValueError, OverflowError):
        row["value"] = 180
    try:
        cd = int(row.get("cd"))
    except (TypeError, ValueError, OverflowError):
        cd = 5
    row["cd"] = max(5, min(15, cd))
    # Prefer the explicit switch when the website has it; otherwise decode the
    # legacy window (2 s means the old fixed delay, above 2 s means random).
    if row.get("random_go") is None:
        try:
            row["random_go"] = 1 if int(row.get("random_delay_max") or 0) > 2 else 0
        except (TypeError, ValueError, OverflowError):
            row["random_go"] = 0
    else:
        row["random_go"] = 1 if row["random_go"] in (True, 1, "1", "true", "on") else 0
    row["lap_finish_mode"] = "all_laps" if row.get("lap_finish_mode") == "all_laps" else "current_lap"
    if row.get("target") == "laps" and row.get("start_mode") == "staggered":
        row["lap_finish_mode"] = "all_laps"
    if row.get("stagger_mode") not in ("manual", "auto"):
        row["stagger_mode"] = "manual"
    try:
        row["stagger_gap_ms"] = max(1000, min(600000, int(row.get("stagger_gap_ms") or 10000)))
    except (TypeError, ValueError, OverflowError):
        row["stagger_gap_ms"] = 10000
    row["sound"] = 0 if row.get("sound") in (0, False, "0", "false", "off") else 1
    row["finish_current_lap"] = 1
    return row


def _install(conn, kind, local_id, row):
    if kind == "preset":
        row = _preset_for_local(row)
    mapping = KINDS[kind][1]
    # Columns that only exist locally; the website has no equivalent for the
    # Random GO switch or the lap finish mode.
    local_fields = ["random_go", "lap_finish_mode"] if kind == "preset" else []
    fields = list(mapping) + local_fields + ["remote_revision", "synced", "deleted", "sync_error", "updated_at"]
    values = [row.get(mapping[k]) for k in mapping] + [row.get(k) for k in local_fields] + \
             [row["revision"], 1, int(bool(row.get("deleted_at"))), None, time.time()]
    conn.execute(f"INSERT INTO {kind} (id,{','.join(fields)}) VALUES ({','.join('?' for _ in range(len(fields)+1))}) "
                 f"ON CONFLICT(id) DO UPDATE SET {','.join(k+'=excluded.'+k for k in fields)}", [local_id] + values)


def refresh_classes(store, club_id, client):
    """Pull the website-authored class catalog into the local read-only cache.

    The desktop app no longer authors classes. It only runs this pull. Classes
    that already existed locally are kept for historical Event/garage
    references; when the website uses the same key, the legacy row is archived
    and its key is suffixed so both rows can coexist without breaking ids.
    """
    try:
        rows = client._request("/rest/v1/rpc/list_club_classes", "POST",
                               {"p_club_id": club_id})
    except Exception as exc:
        # Rollout compatibility: until the website migration is installed the
        # RPC is missing. Track/member sync must keep working.
        if getattr(exc, "status", None) == 404:
            return 0
        raise
    if not isinstance(rows, list):
        raise ValueError("Respons daftar kelas tidak valid")
    club_id = str(uuid.UUID(club_id))
    conn = store._conn
    with store.lock, conn:
        current = conn.execute("SELECT club_id FROM club WHERE id=1").fetchone()
        if not current or current[0] != club_id:
            raise ValueError("Klub aktif telah berubah")
        now = time.time()
        for row in rows:
            remote = str(row.get("id") or "").strip()
            name = str(row.get("name") or "").strip()
            if not remote or not name:
                raise ValueError("Data kelas dari server tidak lengkap")
            key = str(row.get("key") or "").strip() or "kelas"
            conflict = conn.execute(
                "SELECT id,key FROM rc_class WHERE key=? COLLATE NOCASE AND id<>?",
                (key, remote)).fetchone()
            if conflict:
                legacy_key = f"{conflict['key']}--legacy-{str(conflict['id'])[-6:]}"
                conn.execute("UPDATE rc_class SET key=?, active=0 WHERE id=?",
                             (legacy_key, conflict["id"]))
            try:
                sort_order = int(row.get("sort_order") or 0)
            except (TypeError, ValueError, OverflowError):
                sort_order = 0
            conn.execute(
                "INSERT INTO rc_class (id,key,name,scale,surface,drive,power,motor,"
                " ruleset,scope,club_id,active,sort_order,updated_at,source)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'cloud')"
                " ON CONFLICT(id) DO UPDATE SET key=excluded.key,name=excluded.name,"
                " scale=excluded.scale,surface=excluded.surface,drive=excluded.drive,"
                " power=excluded.power,motor=excluded.motor,ruleset=excluded.ruleset,"
                " scope='club',club_id=excluded.club_id,active=excluded.active,"
                " sort_order=excluded.sort_order,updated_at=excluded.updated_at,"
                " source='cloud'",
                (remote, key, name[:80],
                 str(row.get("scale") or "").strip()[:40],
                 str(row.get("surface") or "").strip()[:40],
                 str(row.get("drive") or "").strip()[:40],
                 str(row.get("power") or "").strip()[:40],
                 str(row.get("motor") or "").strip()[:60],
                 str(row.get("ruleset") or "").strip()[:80],
                 "club", club_id, 1 if row.get("active", True) else 0,
                 sort_order, now))
    return len(rows)


def sync_entities(store, club_id, client):
    """CAS writes, durable mutation IDs, then pull. Dirty local changes are never overwritten."""
    for kind, (table, mapping) in KINDS.items():
        conn = store._conn
        pending = conn.execute(f"SELECT * FROM {kind} WHERE synced=0 AND sync_error IS NULL").fetchall()
        for raw in pending:
            row = dict(raw)
            mutation = row["mutation_id"] or str(uuid.uuid4())
            if not row["mutation_id"]:
                with conn:
                    conn.execute(f"UPDATE {kind} SET mutation_id=? WHERE id=? AND mutation_id IS NULL", (mutation, row["id"]))
            result = client._request("/rest/v1/rpc/desktop_sync_entity", "POST", {
                "p_kind": kind, "p_club_id": club_id, "p_id": remote_id(club_id, kind, row["id"]),
                "p_base_revision": row["remote_revision"], "p_mutation_id": mutation,
                "p_data": _data(row, kind), "p_deleted": bool(row["deleted"]),
            })
            if not isinstance(result, dict) or not (result.get("record") or result.get("conflict")):
                raise ValueError("Konfirmasi sinkronisasi tidak valid")
            with conn:
                if result.get("conflict"):
                    conn.execute(f"UPDATE {kind} SET sync_error=? WHERE id=? AND mutation_id=?",
                                 (json.dumps(result), row["id"], mutation))
                else:
                    record = result["record"]
                    if record.get("id") != remote_id(club_id, kind, row["id"]) or record.get("club_id") != club_id:
                        raise ValueError("Konfirmasi berasal dari club lain")
                    # A newer local edit during the request stays dirty, based on the acknowledged version.
                    conn.execute(f"UPDATE {kind} SET remote_revision=?, synced=CASE WHEN mutation_id=? THEN 1 ELSE 0 END "
                                 "WHERE id=?", (record["revision"], mutation, row["id"]))
        remote = _read_all(client, table, {"select": "*", "club_id": "eq." + club_id, "order": "id.asc"})
        conn.execute("BEGIN IMMEDIATE")
        try:
            local = {remote_id(club_id, kind, r["id"]): dict(r) for r in conn.execute(f"SELECT * FROM {kind}")}
            seen = set()
            for row in remote:
                if row.get("club_id") != club_id:
                    raise ValueError("Data berasal dari club lain")
                seen.add(row["id"])
                old = local.get(row["id"])
                if not old or old["synced"]:
                    _install(conn, kind, old["id"] if old else row["id"], row)
            # Compatibility with hard deletes from older website releases.
            for rid, old in local.items():
                if rid not in seen and old["synced"] and old["remote_revision"]:
                    conn.execute(f"UPDATE {kind} SET deleted=1 WHERE id=?", (old["id"],))
            if kind == "track" and not conn.execute(
                    "SELECT 1 FROM track WHERE deleted=0 AND active=1").fetchone():
                # The website can archive the mirror that was the active timing
                # track. Keep the desktop usable by selecting another local track.
                conn.execute("UPDATE track SET active=1 WHERE id=("
                             "SELECT id FROM track WHERE deleted=0 "
                             "ORDER BY name COLLATE NOCASE LIMIT 1)")
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def conflicts(store):
    out = []
    for kind in KINDS:
        out.extend({"kind": kind, "id": r["id"], "name": r["name"]} for r in store._conn.execute(
            f"SELECT id,name FROM {kind} WHERE sync_error IS NOT NULL"))
    return out


def resolve(store, kind, local_id, choice):
    if kind not in KINDS or choice not in ("local", "remote"):
        raise ValueError("Pilihan konflik tidak valid")
    conn = store._conn
    with store.lock, conn:
        row = conn.execute(f"SELECT * FROM {kind} WHERE id=?", (local_id,)).fetchone()
        if not row or not row["sync_error"]:
            raise ValueError("Konflik tidak ditemukan")
        current = json.loads(row["sync_error"]).get("current")
        if choice == "remote":
            if current:
                _install(conn, kind, local_id, current)
            else:
                conn.execute(f"UPDATE {kind} SET deleted=1, synced=1, sync_error=NULL WHERE id=?", (local_id,))
        else:
            conn.execute(f"UPDATE {kind} SET remote_revision=?, synced=0, mutation_id=?, sync_error=NULL WHERE id=?",
                         (current["revision"] if current else 0, str(uuid.uuid4()), local_id))
