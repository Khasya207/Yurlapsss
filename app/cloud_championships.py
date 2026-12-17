"""Cloud synchronization for Championship documents.

Championships are authored only in the desktop app.  The cloud row is a
private copy used by the website's public Championship RPCs, which sanitize
internal account/member ids and enrich public profile links before serving
published standings.  Local is the source of truth; an optimistic revision
conflict retries with the remote revision so the desktop always wins.
"""
from __future__ import annotations

import copy
import json
import uuid

from .cloud_events import remote_event_id
from .member_sync import _read_all


def remote_championship_id(club_id: str, local_id: str) -> str:
    """Stable website UUID for a locally authored Championship."""
    try:
        return str(uuid.UUID(str(local_id)))
    except (TypeError, ValueError, AttributeError):
        return str(uuid.uuid5(uuid.UUID(str(club_id)),
                              "yurlaps-championship:" + str(local_id)))


def _collect_event_ids(model: dict) -> set:
    ids = set()

    def add(value):
        text = str(value or "").strip()
        if text:
            ids.add(text)

    for item in model.get("events") or []:
        if isinstance(item, dict):
            add(item.get("id"))
            add(item.get("event_id"))
    for column in model.get("columns") or []:
        if isinstance(column, dict):
            add(column.get("key"))
            add(column.get("event_id"))
            for stage_id in column.get("stageIds") or []:
                add(stage_id)
    for group in model.get("groups") or []:
        if not isinstance(group, dict):
            continue
        add(group.get("key"))
        add(group.get("event_id"))
        for stage_id in group.get("stageIds") or []:
            add(stage_id)
        for stage in group.get("stages") or []:
            if isinstance(stage, dict):
                add(stage.get("id"))
                add(stage.get("event_id"))
        for row in group.get("rows") or []:
            if isinstance(row, dict):
                add(row.get("event_id"))
                add(row.get("stage_id"))
    for row in model.get("matrix") or []:
        if not isinstance(row, dict):
            continue
        for key in (row.get("cells") or {}):
            add(key)
        for round_row in row.get("rounds") or []:
            if isinstance(round_row, dict):
                add(round_row.get("stage_id"))
                add(round_row.get("event_id"))
    return ids


def _map_snapshot_event_ids(model: dict, club_id: str) -> None:
    """Map local linked Event ids to their website UUIDs in-place."""
    ids = _collect_event_ids(model)
    if not ids:
        return

    def mapped(value):
        text = str(value or "")
        if text in ids:
            return remote_event_id(club_id, text)
        return value

    for item in model.get("events") or []:
        if isinstance(item, dict):
            if str(item.get("id") or "") in ids:
                item["id"] = mapped(item.get("id"))
            if str(item.get("event_id") or "") in ids:
                item["event_id"] = mapped(item.get("event_id"))
    for column in model.get("columns") or []:
        if not isinstance(column, dict):
            continue
        if str(column.get("key") or "") in ids:
            column["key"] = mapped(column.get("key"))
        if str(column.get("event_id") or "") in ids:
            column["event_id"] = mapped(column.get("event_id"))
        if isinstance(column.get("stageIds"), list):
            column["stageIds"] = [mapped(stage_id)
                                  for stage_id in column["stageIds"]]
    for group in model.get("groups") or []:
        if not isinstance(group, dict):
            continue
        if str(group.get("key") or "") in ids:
            group["key"] = mapped(group.get("key"))
        if str(group.get("event_id") or "") in ids:
            group["event_id"] = mapped(group.get("event_id"))
        if isinstance(group.get("stageIds"), list):
            group["stageIds"] = [mapped(stage_id)
                                 for stage_id in group["stageIds"]]
        for stage in group.get("stages") or []:
            if not isinstance(stage, dict):
                continue
            if str(stage.get("id") or "") in ids:
                stage["id"] = mapped(stage.get("id"))
            if str(stage.get("event_id") or "") in ids:
                stage["event_id"] = mapped(stage.get("event_id"))
            for row in stage.get("results") or []:
                if isinstance(row, dict):
                    if str(row.get("stage_id") or "") in ids:
                        row["stage_id"] = mapped(row.get("stage_id"))
                    if str(row.get("event_id") or "") in ids:
                        row["event_id"] = mapped(row.get("event_id"))
        for row in group.get("rows") or []:
            if isinstance(row, dict):
                if str(row.get("stage_id") or "") in ids:
                    row["stage_id"] = mapped(row.get("stage_id"))
                if str(row.get("event_id") or "") in ids:
                    row["event_id"] = mapped(row.get("event_id"))
    for row in model.get("matrix") or []:
        if not isinstance(row, dict):
            continue
        cells = row.get("cells")
        if isinstance(cells, dict):
            row["cells"] = {
                mapped(key) if str(key) in ids else key: cell
                for key, cell in cells.items()
            }
            for cell in row["cells"].values():
                if not isinstance(cell, dict):
                    continue
                if str(cell.get("event_id") or "") in ids:
                    cell["event_id"] = mapped(cell.get("event_id"))
                if str(cell.get("stage_id") or "") in ids:
                    cell["stage_id"] = mapped(cell.get("stage_id"))
        for round_row in row.get("rounds") or []:
            if not isinstance(round_row, dict):
                continue
            if str(round_row.get("stage_id") or "") in ids:
                round_row["stage_id"] = mapped(round_row.get("stage_id"))
            if str(round_row.get("event_id") or "") in ids:
                round_row["event_id"] = mapped(round_row.get("event_id"))


def _cloud_championship_document(club_id: str, document: dict) -> dict:
    """Shape the local Championship for the private cloud row."""
    payload = copy.deepcopy(document)
    local_id = str(document.get("id") or "")
    payload["id"] = remote_championship_id(club_id, local_id)
    payload["club_id"] = club_id
    standings = payload.get("published_standings")
    if isinstance(standings, dict):
        for snapshot in standings.values():
            if isinstance(snapshot, dict):
                _map_snapshot_event_ids(snapshot, club_id)
    return payload


def _set_error(store, local_id: str, message: str | None) -> None:
    store._conn.execute(
        "UPDATE championship_meet SET sync_error=? WHERE id=?",
        (str(message)[:500] if message else None, local_id))
    store._conn.commit()


def _save_remote(client, club_id: str, remote_id: str, document: dict,
                 base_revision: int) -> dict:
    return client._request("/rest/v1/rpc/save_club_championship", "POST", {
        "p_club_id": club_id,
        "p_championship_id": remote_id,
        "p_base_revision": int(base_revision),
        "p_document": document,
    })


def _delete_remote(client, club_id: str, remote_id: str,
                   base_revision: int) -> dict:
    return client._request("/rest/v1/rpc/delete_club_championship", "POST", {
        "p_club_id": club_id,
        "p_championship_id": remote_id,
        "p_base_revision": int(base_revision),
    })


def sync_championships(store, club_id: str, client) -> int:
    """Refresh published snapshots, push dirty Championships, apply deletes."""
    from .championships import refresh_published_standings
    club_id = str(uuid.UUID(str(club_id)))
    refresh_published_standings(store)
    errors = []
    pushed = 0

    # Pending deletes first: a locally deleted Championship must disappear
    # from the website even if its document was previously published.
    delete_rows = [dict(row) for row in store._conn.execute(
        "SELECT * FROM championship_delete ORDER BY deleted_at ASC")]
    for row in delete_rows:
        local_id = str(row["id"])
        row_club = str(row.get("club_id") or "")
        if row_club and row_club != club_id:
            continue
        remote_id = str(row.get("remote_id") or "")
        if not remote_id:
            remote_id = remote_championship_id(club_id, local_id)
        base_revision = int(row.get("remote_revision") or 0) \
            if "remote_revision" in row else 0
        error = None
        for attempt in range(2):
            try:
                result = _delete_remote(client, club_id, remote_id,
                                        base_revision)
            except Exception as exc:
                error = str(exc)
                break
            if isinstance(result, dict) and result.get("conflict"):
                current = result.get("current") or {}
                base_revision = int((current or {}).get("revision") or 0)
                if attempt == 0:
                    continue
                error = "Konflik hapus Championship belum terselesaikan"
                break
            if (isinstance(result, dict)
                    and str(result.get("deleted") or result.get("id")
                            or "") == remote_id):
                store._conn.execute(
                    "DELETE FROM championship_delete WHERE id=?", (local_id,))
                store._conn.commit()
                error = None
                break
            error = "Konfirmasi hapus Championship tidak valid"
            break
        if error:
            store._conn.execute(
                "UPDATE championship_delete SET sync_error=? WHERE id=?",
                (error[:500], local_id))
            store._conn.commit()
            errors.append(error)

    rows = [dict(row) for row in store._conn.execute(
        "SELECT * FROM championship_meet ORDER BY updated_at ASC")]
    if not rows:
        if errors:
            raise ValueError(errors[0])
        return pushed
    try:
        remote_rows = _read_all(client, "club_championships", {
            "select": "id,club_id,revision,updated_at",
            "club_id": "eq." + club_id, "order": "updated_at.asc"})
    except Exception as exc:
        errors.append(str(exc))
        if errors:
            raise ValueError(errors[0])
        return pushed
    remote = {str(item.get("id")): item for item in remote_rows
              if str(item.get("club_id") or "") == club_id}

    for row in rows:
        local_id = str(row["id"])
        try:
            document = json.loads(row["document_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(document, dict):
            continue
        doc_club = str(document.get("club_id") or "")
        if doc_club and doc_club != club_id:
            continue
        remote_id = remote_championship_id(club_id, local_id)
        remote_row = remote.get(remote_id)
        remote_revision = int(remote_row.get("revision") or 0) if remote_row else 0
        local_revision = int(document.get("revision") or 0)
        synced_revision = int(row.get("synced_revision") or 0)
        stored_remote_revision = int(row.get("remote_revision") or 0)
        if remote_row and local_revision <= synced_revision:
            if stored_remote_revision != remote_revision:
                store._conn.execute(
                    "UPDATE championship_meet SET remote_revision=? WHERE id=?",
                    (remote_revision, local_id))
                store._conn.commit()
            continue

        payload = _cloud_championship_document(club_id, document)
        base_revision = remote_revision
        error = None
        for attempt in range(2):
            try:
                result = _save_remote(client, club_id, remote_id, payload,
                                      base_revision)
            except Exception as exc:
                error = str(exc)
                break
            if isinstance(result, dict) and result.get("conflict"):
                current = result.get("current") or {}
                # Local is the source of truth: retry once against the
                # current remote revision instead of dropping local edits.
                base_revision = int((current or {}).get("revision") or 0)
                if attempt == 0:
                    continue
                error = "Konflik Championship belum terselesaikan"
                break
            record = result.get("record") if isinstance(result, dict) else None
            if not isinstance(record, dict):
                error = "Konfirmasi sinkronisasi Championship tidak valid"
                break
            if (str(record.get("id") or "") != remote_id
                    or str(record.get("club_id") or "") != club_id):
                error = "Konfirmasi Championship berasal dari club lain"
                break
            new_revision = int(record.get("revision") or 0)
            remote[remote_id] = {"id": remote_id, "club_id": club_id,
                                 "revision": new_revision}
            store._conn.execute(
                "UPDATE championship_meet SET remote_revision=?,"
                " synced_revision=?, sync_error=NULL WHERE id=?",
                (new_revision, local_revision, local_id))
            store._conn.commit()
            pushed += 1
            error = None
            break
        if error:
            _set_error(store, local_id, error)
            errors.append(error)
    if errors:
        raise ValueError(errors[0])
    return pushed
