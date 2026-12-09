"""Cloud synchronization for Event documents.

Events stay fully usable offline.  This module only runs on the cloud worker:
it pushes local Event revisions to ``club_events`` and merges website
registrations back into editable Events.  Quick Race history is never touched.
"""
from __future__ import annotations

import json
import uuid

from .member_sync import _read_all

EDITABLE_STATUSES = ("draft", "registration", "registration_closed",
                     "scheduled")


def remote_event_id(club_id: str, local_id: str) -> str:
    """Stable website id; local Event ids are not UUIDs."""
    try:
        return str(uuid.UUID(str(local_id)))
    except (TypeError, ValueError, AttributeError):
        return str(uuid.uuid5(uuid.UUID(str(club_id)), "yurlaps-event:" + str(local_id)))


def _editable(document: dict) -> bool:
    return (not document.get("published_at")
            and str(document.get("status") or "") in EDITABLE_STATUSES)


def _entry_identity(entry: dict) -> tuple:
    return (str(entry.get("account_id") or ""),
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
        "source": str(entry.get("source") or "guest")[:20],
        "seed": None,
    }


def merge_remote_event(store, local_document: dict, remote_document: dict) -> tuple:
    """Merge registrations/withdrawals into an editable local Event.

    Local approval/check-in state wins.  New remote entries are linked to an
    existing member by account/transponder, otherwise a website member is
    created so the offline timing engine can start the stage.
    """
    if not _editable(local_document) or not isinstance(remote_document, dict):
        return local_document, False
    document = json.loads(json.dumps(local_document))
    entries = document.setdefault("entries", [])
    class_ids = {str(item.get("id")) for item in (document.get("classes") or [])}
    by_id = {str(item.get("id")): item for item in entries}
    identities = {_entry_identity(item) for item in entries
                  if str(item.get("status") or "") not in ("withdrawn", "rejected")}
    changed = False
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
        identity = _entry_identity(mapped)
        if identity in identities:
            continue
        mapped["member_id"] = _resolve_member(store, mapped)
        entries.append(mapped)
        by_id[entry_id] = mapped
        identities.add(identity)
        changed = True
    return document, changed


def _cloud_document(store, club_id: str, document: dict) -> dict:
    """Shape the local Event document for the website contract."""
    payload = json.loads(json.dumps(document))
    payload["id"] = remote_event_id(club_id, str(document.get("id") or ""))
    payload["club_id"] = club_id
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


def sync_events(store, club_id: str, client) -> int:
    """Push dirty local Events, pull registrations, and merge conflicts."""
    club_id = str(uuid.UUID(club_id))
    rows = [dict(row) for row in store._conn.execute(
        "SELECT * FROM event_meet ORDER BY updated_at ASC")]
    if not rows:
        return 0
    remote_rows = _read_all(client, "club_events", {
        "select": "id,club_id,revision,updated_at,document",
        "club_id": "eq." + club_id, "order": "updated_at.asc"})
    remote = {str(row.get("id")): row for row in remote_rows
              if str(row.get("club_id")) == club_id}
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
        remote_row = remote.get(rid)
        remote_revision = int(remote_row.get("revision") or 0) if remote_row else 0

        if remote_row and isinstance(remote_row.get("document"), dict):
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
        pushed += 1
    return pushed
