"""Cloud synchronization for Event documents.

Events stay fully usable offline.  This module only runs on the cloud worker:
it pushes local Event revisions to ``club_events`` and merges website
registrations back into editable Events.  Quick Race history is never touched.
"""
from __future__ import annotations

import json
import time
import uuid

from .member_sync import _read_all

EDITABLE_STATUSES = ("draft", "registration", "registration_closed")


def remote_event_id(club_id: str, local_id: str) -> str:
    """Stable website id; local Event ids are not UUIDs."""
    try:
        return str(uuid.UUID(str(local_id)))
    except (TypeError, ValueError, AttributeError):
        return str(uuid.uuid5(uuid.UUID(str(club_id)), "yurlaps-event:" + str(local_id)))


def _editable(document: dict) -> bool:
    return (not document.get("published_at")
            and not document.get("archived_at")
            and str(document.get("status") or "") in EDITABLE_STATUSES)


def _entry_identity(entry: dict) -> tuple:
    return (str(entry.get("account_id") or ""),
            str(entry.get("transponder") or ""))


def _entry_class_key(entry: dict) -> tuple:
    """Identity inside one class.  A transponder may race several classes."""
    return (str(entry.get("class_id") or ""),
            str(entry.get("account_id") or ""),
            str(entry.get("transponder") or ""))


def _resolve_member(store, entry: dict) -> str:
    """Map a website registration to a local member the timing engine can use."""
    account_id = str(entry.get("account_id") or "")
    if account_id:
        match = next((member for member in store.members()
                      if str(member.get("id")) == account_id), None)
        if match:
            return str(match["id"])
    transponder = str(entry.get("transponder") or "")
    if transponder:
        match = store.member_for_transponder(transponder)
        if match:
            return str(match["id"])
    entry_id = str(entry.get("id") or "")
    if not entry_id:
        return ""
    member_id = "web-event-" + entry_id
    if any(str(member.get("id")) == member_id for member in store.members()):
        return member_id
    try:
        transponders = [int(transponder)] if transponder.isdigit() else []
    except (TypeError, ValueError):
        transponders = []
    try:
        store.save_member({
            "id": member_id,
            "name": entry.get("name") or "Peserta website",
            "nick": entry.get("nick") or "",
            "tts_name": entry.get("tts_name") or "",
            "kelas": entry.get("car_class") or "",
            "mobil": entry.get("car_brand") or "",
            "transponder": transponders,
        }, _source="website")
        return member_id
    except ValueError:
        # A duplicate transponder may be resolved to an existing member.
        match = store.member_for_transponder(transponder) if transponder else None
        return str((match or {}).get("id") or "")


def _remote_entry(entry: dict, class_ids: set) -> dict | None:
    class_id = str(entry.get("class_id") or "")
    if class_id not in class_ids:
        return None
    return {
        "id": str(entry.get("id") or ""),
        "class_id": class_id,
        "member_id": "",
        "account_id": str(entry.get("account_id") or "") or None,
        "name": str(entry.get("name") or "Peserta website")[:80],
        "nick": str(entry.get("nick") or "")[:80],
        "tts_name": str(entry.get("tts_name") or "")[:120],
        "transponder": str(entry.get("transponder") or ""),
        "car_id": str(entry.get("car_id") or "")[:80],
        "car_class": str(entry.get("car_class") or "")[:80],
        "car_brand": str(entry.get("car_brand") or "")[:80],
        "car_model": str(entry.get("car_model") or "")[:80],
        "status": "registered",
        # A document fetched from the website only contains online
        # registrations, even when older rows carry guest/cloud.
        "source": "online",
        "seed": None,
    }


def merge_remote_event(store, local_document: dict, remote_document: dict) -> tuple:
    """Merge registrations/withdrawals into an editable local Event.

    Local approval/check-in state wins.  A remote registration that matches an
    existing local entry (same class + account/transponder) updates that entry
    instead of creating a duplicate.  When a transponder is already used by a
    different, unknown guest the registration is parked in ``entry_conflicts``
    so the participant table stays clean and the operator can resolve it.
    """
    if not _editable(local_document) or not isinstance(remote_document, dict):
        return local_document, False
    document = json.loads(json.dumps(local_document))
    entries = document.setdefault("entries", [])
    conflicts = document.setdefault("entry_conflicts", [])
    if not isinstance(conflicts, list):
        conflicts = []
        document["entry_conflicts"] = conflicts
    class_ids = {str(item.get("id")) for item in (document.get("classes") or [])}
    class_names = {str(item.get("id")): str(item.get("name") or "")
                   for item in (document.get("classes") or [])}
    by_id = {str(item.get("id")): item for item in entries}
    changed = False

    def active(entry):
        return str(entry.get("status") or "") not in ("withdrawn", "rejected")

    def conflict_for(entry_id):
        return next((item for item in conflicts
                     if str(item.get("id")) == entry_id), None)

    def drop_conflict(entry_id):
        nonlocal changed
        current = conflict_for(entry_id)
        if current is not None:
            conflicts.remove(current)
            changed = True

    for raw in remote_document.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        entry_id = str(raw.get("id") or "")
        if not entry_id:
            continue
        remote_status = str(raw.get("status") or "registered")
        current = by_id.get(entry_id)
        if current is not None:
            if remote_status == "withdrawn" and str(current.get("status")) != "withdrawn":
                current["status"] = "withdrawn"
                changed = True
            continue
        if remote_status == "withdrawn":
            continue
        mapped = _remote_entry(raw, class_ids)
        if mapped is None:
            continue
        class_id = str(mapped.get("class_id") or "")
        account_id = str(mapped.get("account_id") or "")
        transponder = str(mapped.get("transponder") or "")

        # Same person already added locally (or approved from an earlier
        # registration): update that row, never append a second one.
        match = None
        if account_id:
            match = next((item for item in entries
                          if active(item)
                          and str(item.get("class_id") or "") == class_id
                          and str(item.get("account_id") or "") == account_id),
                         None)
        if match is None and transponder:
            same_transponder = [item for item in entries
                                if active(item)
                                and str(item.get("class_id") or "") == class_id
                                and str(item.get("transponder") or "") == transponder]
            match = next((item for item in same_transponder
                          if account_id
                          and str(item.get("account_id") or "") == account_id),
                         None)
            if match is None and same_transponder:
                known = store.member_for_transponder(transponder)
                known_id = str((known or {}).get("id") or "")
                guest = next((item for item in same_transponder
                              if not str(item.get("account_id") or "")), None)
                if guest is not None and account_id and known_id == account_id:
                    # The local guest is an alias of the account that just
                    # registered; promote the same row.
                    match = guest
                else:
                    other = same_transponder[0]
                    conflict = {
                        "id": entry_id,
                        "class_id": class_id,
                        "class_name": class_names.get(class_id, ""),
                        "name": mapped.get("name") or "",
                        "nick": mapped.get("nick") or "",
                        "account_id": account_id or None,
                        "transponder": transponder,
                        "existing_entry_id": str(other.get("id") or ""),
                        "existing_name": str(other.get("nick")
                                             or other.get("name") or ""),
                        "reason": (
                            "Transponder " + (transponder or "-") +
                            " sudah dipakai " +
                            str(other.get("nick") or other.get("name") or
                                "peserta lain") +
                            " di kelas ini, tetapi akun pendaftar berbeda. "
                            "Selesaikan manual di tab Peserta."),
                    }
                    if conflict_for(entry_id) != conflict:
                        conflicts[:] = [item for item in conflicts
                                        if str(item.get("id")) != entry_id]
                        conflicts.append(conflict)
                        changed = True
                    continue
        if match is not None:
            for key in ("class_id", "account_id", "name", "nick", "tts_name",
                        "transponder", "car_id", "car_class", "car_brand",
                        "car_model"):
                value = mapped.get(key)
                if value not in (None, ""):
                    if match.get(key) != value:
                        match[key] = value
                        changed = True
            if not match.get("member_id"):
                member_id = _resolve_member(store, match)
                if member_id:
                    match["member_id"] = member_id
                    changed = True
            drop_conflict(entry_id)
            continue

        key = _entry_class_key(mapped)
        if key in {_entry_class_key(item) for item in entries if active(item)}:
            continue
        mapped["member_id"] = _resolve_member(store, mapped)
        entries.append(mapped)
        by_id[entry_id] = mapped
        drop_conflict(entry_id)
        changed = True
    return document, changed


def _cloud_document(store, club_id: str, document: dict) -> dict:
    """Shape the local Event document for the website contract."""
    payload = json.loads(json.dumps(document))
    payload["id"] = remote_event_id(club_id, str(document.get("id") or ""))
    payload["club_id"] = club_id
    championship_id = str(document.get("championship_id") or "").strip()
    if championship_id:
        try:
            from .cloud_championships import remote_championship_id
            payload["championship_id"] = remote_championship_id(
                club_id, championship_id)
        except Exception:
            payload["championship_id"] = championship_id
    else:
        payload["championship_id"] = None
    track = payload.get("track") if isinstance(payload.get("track"), dict) else {}
    local_track = str(track.get("local_id") or "")
    if local_track and not track.get("remote_id"):
        try:
            track["remote_id"] = str(uuid.uuid5(uuid.UUID(club_id),
                                                "track:" + local_track))
        except (TypeError, ValueError):
            pass
    payload["track"] = track
    return payload


def _set_error(store, local_id: str, value) -> None:
    store._conn.execute("UPDATE event_meet SET sync_error=? WHERE id=?",
                        (json.dumps(value, ensure_ascii=False)
                         if not isinstance(value, str) else value, local_id))
    store._conn.commit()


def _remote_archive(client, event_id: str, archived: bool) -> dict:
    result = client._request("/rest/v1/rpc/set_club_event_archive", "POST", {
        "p_event_id": event_id,
        "p_archived": bool(archived),
    })
    if not isinstance(result, dict) or str(result.get("id") or "") != str(event_id):
        raise ValueError("Konfirmasi arsip Event tidak valid")
    return result


def _set_local_archive(store, local_id: str, *, archived: bool,
                       archived_by=None, dirty: int = 0) -> None:
    store._conn.execute(
        "UPDATE event_meet SET archived_at=?, archived_by=?, archive_dirty=?"
        " WHERE id=?",
        (time.time() if archived else None, archived_by if archived else None,
         int(dirty), local_id))
    store._conn.commit()


def _event_track_id(document: dict) -> str:
    track = document.get("track") if isinstance(document.get("track"), dict) else {}
    return str(track.get("local_id") or "")


def sync_events(store, club_id: str, client) -> int:
    """Push dirty local Events, pull registrations, and merge conflicts."""
    club_id = str(uuid.UUID(club_id))
    rows = [dict(row) for row in store._conn.execute(
        "SELECT * FROM event_meet ORDER BY updated_at ASC")]
    if not rows:
        return 0
    remote_rows = _read_all(client, "club_events", {
        "select": "id,club_id,revision,updated_at,document,archived_at,archived_by",
        "club_id": "eq." + club_id, "order": "updated_at.asc"})
    remote = {str(row.get("id")): row for row in remote_rows
              if str(row.get("club_id")) == club_id}
    try:
        tombstone_rows = _read_all(client, "club_event_tombstones", {
            "select": "event_id,club_id", "club_id": "eq." + club_id})
    except Exception:
        # A pre-archive backend has no tombstone table. The next sync after the
        # hosted migration retries; local Events must stay available offline.
        tombstone_rows = []
    tombstones = {str(row.get("event_id")) for row in tombstone_rows
                  if str(row.get("club_id") or club_id) == club_id}
    pushed = 0
    for row in rows:
        local_id = str(row["id"])
        try:
            document = json.loads(row["document_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(document, dict):
            continue
        if document.get("club_id") not in (None, "", club_id):
            continue
        rid = remote_event_id(club_id, local_id)
        if rid in tombstones:
            track_id = _event_track_id(document)
            store.delete_event(local_id)
            if track_id:
                store.recompute_track_records(track_id)
            continue
        remote_row = remote.get(rid)
        remote_revision = int(remote_row.get("revision") or 0) if remote_row else 0
        local_archived = row["archived_at"] is not None
        archive_dirty = bool(row["archive_dirty"])
        remote_archived = bool(remote_row and remote_row.get("archived_at"))

        if archive_dirty and remote_row and remote_archived != local_archived:
            result = _remote_archive(client, rid, local_archived)
            remote_revision = int(result.get("revision") or remote_revision)
            _set_local_archive(store, local_id, archived=local_archived,
                               archived_by=row["archived_by"], dirty=0)
            store._conn.execute(
                "UPDATE event_meet SET remote_revision=? WHERE id=?",
                (remote_revision, local_id))
            store._conn.commit()
            archive_dirty = False
            remote_archived = local_archived
            remote_row = dict(remote_row or {})
            remote_row["revision"] = remote_revision
            remote_row["archived_at"] = (time.time() if local_archived else None)
        elif not archive_dirty and remote_row and remote_archived != local_archived:
            # Another app instance archived or restored this Event. The cloud
            # row is authoritative once the local archive intent is clean.
            _set_local_archive(
                store, local_id, archived=remote_archived,
                archived_by=remote_row.get("archived_by"), dirty=0)
            local_archived = remote_archived
            track_id = _event_track_id(document)
            if track_id:
                store.recompute_track_records(track_id)

        if remote_row and remote_archived:
            if int(row["remote_revision"] or 0) != remote_revision:
                store._conn.execute(
                    "UPDATE event_meet SET remote_revision=? WHERE id=?",
                    (remote_revision, local_id))
                store._conn.commit()
            continue

        if remote_row and isinstance(remote_row.get("document"), dict) and not local_archived:
            merged, changed = merge_remote_event(store, document, remote_row["document"])
            if changed:
                document = store.save_event(merged)
                row = dict(store._conn.execute(
                    "SELECT * FROM event_meet WHERE id=?", (local_id,)).fetchone())

        local_revision = int(document.get("revision") or 0)
        synced_revision = int(row["synced_revision"] or 0)
        if remote_row and local_revision <= synced_revision:
            if int(row["remote_revision"] or 0) != remote_revision:
                store._conn.execute(
                    "UPDATE event_meet SET remote_revision=? WHERE id=?",
                    (remote_revision, local_id))
                store._conn.commit()
            continue
        if local_archived and remote_row:
            # Archived documents are immutable; only the archive RPC above may
            # change them. A stale local revision must not overwrite the cloud.
            continue

        payload = _cloud_document(store, club_id, document)
        result = client._request("/rest/v1/rpc/save_club_event", "POST", {
            "p_club_id": club_id,
            "p_event_id": rid,
            "p_base_revision": remote_revision,
            "p_document": payload,
        })
        if not isinstance(result, dict) or not (result.get("record") or result.get("conflict")):
            raise ValueError("Konfirmasi sinkronisasi Event tidak valid")
        if result.get("conflict"):
            current = result.get("current") or {}
            current_document = current.get("document")
            if isinstance(current_document, dict) and _editable(document):
                merged, changed = merge_remote_event(store, document, current_document)
                if changed:
                    store.save_event(merged)
                store._conn.execute(
                    "UPDATE event_meet SET remote_revision=?, synced_revision=0,"
                    " sync_error=NULL WHERE id=?",
                    (int(current.get("revision") or 0), local_id))
                store._conn.commit()
            else:
                _set_error(store, local_id, {
                    "conflict": True,
                    "current_revision": current.get("revision"),
                })
            continue
        record = result["record"]
        if str(record.get("id")) != rid or str(record.get("club_id")) != club_id:
            raise ValueError("Konfirmasi Event berasal dari club lain")
        store._conn.execute(
            "UPDATE event_meet SET remote_revision=?, synced_revision=?,"
            " sync_error=NULL WHERE id=?",
            (int(record["revision"]), local_revision, local_id))
        store._conn.commit()
        if archive_dirty or local_archived:
            if local_archived:
                archive = _remote_archive(client, rid, True)
                store._conn.execute(
                    "UPDATE event_meet SET archive_dirty=0, remote_revision=?"
                    " WHERE id=?",
                    (int(archive.get("revision") or record["revision"]), local_id))
            else:
                store._conn.execute(
                    "UPDATE event_meet SET archive_dirty=0 WHERE id=?", (local_id,))
            store._conn.commit()
        pushed += 1
    return pushed
