"""Saved Event lap correction.

Quick Race corrects the live ``RaceEngine`` snapshot.  Once an Event stage is
saved, its laps live in ``event_lap`` and its rows in ``event_stage_result``.
This module rebuilds the same statistics with :func:`race_results.result_rows`
and applies the same ``plus``/``minus``/``reset``/``review`` actions, so the
operator sees one modal and one set of rules in both places.

Only saved stages are mutable.  Later unstarted sessions are re-seeded after a
correction; a later session that already started locks this one through
``events.can_reset_stage``.  Final Events stay immutable.
"""
from __future__ import annotations

import copy
from typing import Optional

from .events import (EventError, _active_class_roster, _clear_later_stages,
                     _row_status, _round_metric, auto_seed_stages,
                     can_reset_stage, event_read_only, find_stage,
                     phase_for_stage, promote_ready_stages,
                     project_public_results, refresh_event_status, score_round)
from .race_results import (SYNTHETIC_SOURCES, lap_warnings, merge_lap,
                           result_rows, split_lap)

SAVED_STATUSES = ("saved",)


def _ms(value):
    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError, OverflowError):
        return None


def _status(row: dict, laps: int, phase: dict) -> str:
    """Saved-stage status via the shared Event rule (time target has no DNF)."""
    probe = dict(row)
    probe["laps"] = int(laps or 0)
    return _row_status(probe, phase)


def _entry_name(event: dict, entry_id: str) -> tuple:
    entry = next((item for item in (event.get("entries") or [])
                  if str(item.get("id")) == str(entry_id)), {})
    return (str(entry.get("name") or entry_id),
            str(entry.get("nick") or entry.get("name") or entry_id))


def _meta_from_lap(row: dict) -> dict:
    valid = row.get("valid")
    valid = True if valid is None else bool(valid)
    source = str(row.get("source") or "decoder")
    if not valid or source in SYNTHETIC_SOURCES:
        source = "estimated"
    return {
        "id": row.get("id"),
        "source": source,
        "valid": valid and source not in SYNTHETIC_SOURCES,
        "reviewed": bool(row.get("reviewed")),
        "lap_no": row.get("lap_no"),
    }


def _group_laps(rows: list) -> dict:
    grouped = {}
    for row in sorted(rows, key=lambda item: (
            str(item.get("entry_id") or ""),
            int(item.get("lap_no") or 0), int(item.get("id") or 0))):
        grouped.setdefault(str(row.get("entry_id") or ""), []).append(row)
    return grouped


def _lap_payload(entry_id: str, raw: Optional[dict], lap_ms, meta: dict,
                 lap_no: int) -> dict:
    source = str(meta.get("source") or "decoder")
    valid = meta.get("valid")
    if valid is None:
        valid = source not in SYNTHETIC_SOURCES
    if source in SYNTHETIC_SOURCES:
        valid = False
    return {
        "entry_id": entry_id,
        "account_id": (raw or {}).get("account_id") or None,
        "track_id": (raw or {}).get("track_id") or None,
        "lap_no": lap_no,
        "lap_ms": int(lap_ms),
        "source": source,
        "valid": bool(valid),
        "reviewed": bool(meta.get("reviewed")),
    }


def _board_row(event: dict, entry_id: str, no: int, rows_by_entry: dict,
               grouped: dict, can_correct: bool, phase: dict) -> dict:
    raw = grouped.get(str(entry_id)) or []
    laps = [int(item.get("lap_ms") or 0) for item in raw]
    meta = [_meta_from_lap(item) for item in raw]
    row = rows_by_entry.get(str(entry_id)) or {}
    name, nick = _entry_name(event, entry_id)
    real = [index for index, item in enumerate(meta)
            if item.get("source") not in SYNTHETIC_SOURCES]
    status = _status(row, len(laps) or int(row.get("laps") or row.get("n_lap") or 0),
                     phase)
    return {
        "uid": str(entry_id),
        "name": name,
        "nick": nick,
        "no": no,
        "pos": no,
        "laps": laps,
        "lap_meta": meta,
        "n_lap": len(laps) if laps else int(row.get("laps") or 0),
        "real_laps": len(real) if laps else int(row.get("real_laps") or 0),
        "synthetic_laps": (len(laps) - len(real)) if laps
        else int(row.get("synthetic_laps") or 0),
        "best_ms": _ms(row.get("best_ms")),
        "total_ms": _ms(row.get("total_ms")),
        "top3_ms": _ms(row.get("top3_ms")),
        "top5_ms": _ms(row.get("top5_ms")),
        "consecutive_ms": _ms(row.get("consecutive_ms")),
        "consecutive5_ms": _ms(row.get("consecutive5_ms")),
        "result_status": status,
        "classification": row.get("classification") or status,
        "points": row.get("points"),
        "dropped": bool(row.get("dropped")),
        "best_round": bool(row.get("best_round")),
        "can_correct": bool(can_correct),
    }


def _warnings_for(event: dict, rows: list, grouped: dict) -> list:
    warnings = []
    for index, entry_id in enumerate(rows, 1):
        raw = grouped.get(str(entry_id)) or []
        laps = [int(item.get("lap_ms") or 0) for item in raw]
        meta = [_meta_from_lap(item) for item in raw]
        reviewed = [item.get("id") for item in meta if item.get("reviewed")]
        name, nick = _entry_name(event, entry_id)
        for item in lap_warnings(laps, meta, reviewed):
            warnings.append({
                "uid": str(entry_id), "name": nick or name,
                "no": index, **item,
            })
    return warnings


def stage_lap_board(store, event: dict, stage: dict) -> dict:
    """Render a saved stage exactly like the live lap-correction modal.

    Stats come from the stored result rows; laps and review flags come from
    ``event_lap`` so a correction can rebuild both from one source.
    """
    event_id = str(event.get("id") or "")
    stage_id = str(stage.get("id") or "")
    result = store.event_stage_result(event_id, stage_id) or {}
    stored_rows = [row for row in (result.get("rows") or [])
                   if isinstance(row, dict)]
    rows_by_entry = {str(row.get("entry_id") or ""): row
                     for row in stored_rows}
    grouped = _group_laps(store.event_stage_laps(event_id, stage_id))
    entry_ids = []
    for row in sorted(stored_rows,
                      key=lambda item: int(item.get("position") or 10**9)):
        entry_id = str(row.get("entry_id") or "")
        if entry_id and entry_id not in entry_ids:
            entry_ids.append(entry_id)
    for value in (stage.get("entry_ids") or []):
        entry_id = str(value)
        if entry_id not in entry_ids:
            entry_ids.append(entry_id)
    for entry_id in grouped:
        if entry_id not in entry_ids:
            entry_ids.append(entry_id)
    allowed, reason = can_reset_stage(event, stage_id)
    can_correct = bool(allowed and str(stage.get("status")) in SAVED_STATUSES)
    phase = phase_for_stage(event, stage)
    board = [_board_row(event, entry_id, index, rows_by_entry, grouped,
                        can_correct, phase)
             for index, entry_id in enumerate(entry_ids, 1)]
    warnings = _warnings_for(event, entry_ids, grouped)
    return {
        "board": board,
        "warnings": warnings,
        "can_correct": can_correct,
        "can_undo": bool(can_correct
                         and store.event_lap_history_count(event_id, stage_id)),
        "reason": "" if can_correct else reason,
    }


def _snapshot(store, event_id: str, stage_id: str) -> dict:
    result = store.event_stage_result(event_id, stage_id) or {}
    laps = []
    for row in store.event_stage_laps(event_id, stage_id):
        laps.append({
            "entry_id": str(row.get("entry_id") or ""),
            "account_id": row.get("account_id") or None,
            "track_id": row.get("track_id") or None,
            "lap_no": row.get("lap_no"),
            "lap_ms": int(row.get("lap_ms") or 0),
            "source": str(row.get("source") or "decoder"),
            "valid": bool(row.get("valid", 1)),
            "reviewed": bool(row.get("reviewed")),
        })
    return {"laps": laps,
            "rows": [copy.deepcopy(row) for row in (result.get("rows") or [])]}


def _round_stages(event: dict, stage: dict) -> list:
    return [item for item in (event.get("stages") or [])
            if str(item.get("phase_id")) == str(stage.get("phase_id"))
            and str(item.get("class_id")) == str(stage.get("class_id"))
            and int(item.get("round") or 0) == int(stage.get("round") or 0)]


def _results_by_stage(store, event_id: str) -> dict:
    return {str(result.get("stage_id")): result.get("rows") or []
            for result in store.event_stage_results(event_id)}


def _stats_row(entry_id: str, laps: list, meta: list, status: str,
               total, phase: dict, existing: dict) -> dict:
    driver = {
        "uid": entry_id,
        "laps": list(laps),
        "lap_meta": copy.deepcopy(meta),
        "result_status": status,
    }
    if total is not None:
        driver.update(result_origin_ts=0, first_decoder_ts=0,
                      last_decoder_ts=total)
        if status == "FIN":
            driver["finish_decoder_ts"] = total
        else:
            driver["last_race_crossing_ts"] = total
    stats = result_rows([driver], {"rank": phase.get("rank") or "result",
                                   "start_mode": "grid",
                                   "target": phase.get("target") or "time",
                                   "value": phase.get("value")}, live=False)[0]
    return {
        "entry_id": entry_id,
        "position": int(existing.get("position") or 1),
        "status": stats.get("result_status"),
        "best_ms": _ms(stats.get("best_ms")),
        "total_ms": _ms(stats.get("total_ms")),
        "laps": int(stats.get("n_lap") or 0),
        "top3_ms": _ms(stats.get("top3_ms")),
        "top5_ms": _ms(stats.get("top5_ms")),
        "consecutive_ms": _ms(stats.get("consecutive_ms")),
        "consecutive5_ms": _ms(stats.get("consecutive5_ms")),
        "points": existing.get("points"),
        "dropped": bool(existing.get("dropped")),
    }


def _stage_laps_payload(grouped: dict, changed_entry: str = "",
                        changed_laps: Optional[list] = None,
                        changed_meta: Optional[list] = None) -> list:
    payload = []
    for entry_id in sorted(grouped):
        if entry_id == changed_entry and changed_laps is not None:
            continue
        raw_rows = grouped.get(entry_id) or []
        for index, raw in enumerate(raw_rows, 1):
            meta = _meta_from_lap(raw)
            payload.append(_lap_payload(entry_id, raw, int(raw.get("lap_ms") or 0),
                                        meta, index))
    if changed_entry and changed_laps is not None:
        raw_rows = grouped.get(changed_entry) or []
        for index, lap_ms in enumerate(changed_laps, 1):
            raw = raw_rows[index - 1] if index <= len(raw_rows) else {}
            meta = (changed_meta or [])[index - 1] if changed_meta and index <= len(changed_meta) else {}
            payload.append(_lap_payload(changed_entry, raw, lap_ms, meta, index))
    return payload


def _sort_and_score(event: dict, stage: dict, rows: list,
                    results_by_stage: dict) -> dict:
    phase = phase_for_stage(event, stage)
    rows = [dict(row) for row in rows]
    rows.sort(key=lambda row: _round_metric(row, phase))
    for index, row in enumerate(rows, 1):
        row["position"] = index
    results_by_stage[str(stage.get("id"))] = rows
    round_stages = _round_stages(event, stage)
    roster = (_active_class_roster(event, str(stage.get("class_id") or ""))
              if phase.get("kind") == "qualifying" else None)
    return score_round(round_stages, results_by_stage, phase, roster=roster)


def _save_round(store, event: dict, stage: dict, scored: dict,
                laps: list) -> None:
    event_id = str(event.get("id") or "")
    stage_id = str(stage.get("id") or "")
    phase = phase_for_stage(event, stage)
    round_stages = _round_stages(event, stage)
    track_id = str((event.get("track") or {}).get("local_id") or "") or None
    store.save_event_stage_result(
        event_id, stage_id, str(stage.get("class_id") or ""),
        scored.get(stage_id) or [], track_id=track_id, laps=laps)
    for other in round_stages:
        other_id = str(other.get("id") or "")
        if other_id == stage_id:
            continue
        if scored.get(other_id) is not None:
            store.update_event_stage_result_rows(event_id, other_id,
                                                 scored[other_id])


def _refresh_event(store, event: dict, stage: dict) -> None:
    event_id = str(event.get("id") or "")
    by_stage = _results_by_stage(store, event_id)
    _clear_later_stages(event, stage)
    auto_seed_stages(event, by_stage)
    promote_ready_stages(event)
    refresh_event_status(event)
    by_stage = _results_by_stage(store, event_id)
    laps = store.event_laps(event_id, valid_only=True)
    project_public_results(event, by_stage, laps)
    store.save_event(event)


def _restore_snapshot(store, event: dict, stage: dict,
                      snapshot: dict) -> None:
    event_id = str(event.get("id") or "")
    stage_id = str(stage.get("id") or "")
    rows = [row for row in (snapshot.get("rows") or []) if isinstance(row, dict)]
    results_by_stage = _results_by_stage(store, event_id)
    scored = _sort_and_score(event, stage, rows, results_by_stage)
    _save_round(store, event, stage, scored, snapshot.get("laps") or [])


def apply_lap_action(store, event: dict, stage_id: str, action: str, *,
                     entry_id: str = "", index=None, lap_id=None) -> dict:
    """Apply one saved-stage lap action and return the refreshed board.

    The caller guards against a live Event race; this service guards the
    document lifecycle, the stage status, and later-started sessions.
    """
    event_id = str(event.get("id") or "")
    stage = find_stage(event, stage_id)
    if str(event.get("archived_at") or ""):
        raise EventError("Event diarsipkan. Pulihkan dulu untuk mengubah.")
    if event_read_only(event):
        raise EventError("Event sudah final dan tidak dapat diubah.")
    allowed, reason = can_reset_stage(event, stage_id)
    if not allowed:
        raise EventError(reason)
    if str(stage.get("status")) not in SAVED_STATUSES:
        raise EventError("Koreksi lap hanya tersedia pada sesi yang sudah tersimpan")

    action = str(action or "").strip().lower()
    entry_id = str(entry_id or "")

    if action == "undo":
        snapshot = store.pop_event_lap_history(event_id, stage_id)
        if not snapshot:
            raise EventError("Belum ada koreksi untuk dibatalkan")
        _restore_snapshot(store, event, stage, snapshot)
        _refresh_event(store, event, stage)
        return stage_lap_board(store, event, stage)

    if action not in ("plus", "minus", "reset", "review", "review_all"):
        raise EventError("Aksi koreksi tidak dikenal")

    if action in ("review", "review_all"):
        grouped = _group_laps(store.event_stage_laps(event_id, stage_id))
        ids = []
        if action == "review_all":
            board = stage_lap_board(store, event, stage)
            ids = [warning["lap_id"] for warning in board["warnings"]
                   if (not entry_id or str(warning.get("uid")) == entry_id)
                   and not warning.get("reviewed")]
            if not ids:
                return board
        else:
            if not entry_id:
                raise EventError("Pilih driver untuk dikoreksi")
            raw = grouped.get(entry_id) or []
            if lap_id not in (None, ""):
                match = next((item for item in raw
                              if str(item.get("id")) == str(lap_id)), None)
                if not match:
                    raise EventError("Lap yang ditinjau sudah berubah")
                ids = [match.get("id")]
            else:
                try:
                    position = int(index)
                except (TypeError, ValueError):
                    raise EventError("Lap yang ditinjau tidak ditemukan")
                if not 0 <= position < len(raw):
                    raise EventError("Lap yang ditinjau tidak ditemukan")
                ids = [raw[position].get("id")]
        snapshot = _snapshot(store, event_id, stage_id)
        store.push_event_lap_history(event_id, stage_id, entry_id, action,
                                     snapshot)
        store.mark_event_lap_reviewed(event_id, stage_id, ids)
        return stage_lap_board(store, event, stage)

    if not entry_id:
        raise EventError("Pilih driver untuk dikoreksi")
    grouped = _group_laps(store.event_stage_laps(event_id, stage_id))
    raw_rows = grouped.get(entry_id) or []
    if action != "reset" and not raw_rows:
        raise EventError("Belum ada lap untuk dikoreksi")
    rows_by_entry = {str(row.get("entry_id") or ""): row
                     for row in (store.event_stage_result(event_id, stage_id)
                                 .get("rows") or []) if isinstance(row, dict)}
    existing = rows_by_entry.get(entry_id) or {}
    phase = phase_for_stage(event, stage)
    laps = [int(row.get("lap_ms") or 0) for row in raw_rows]
    meta = [_meta_from_lap(row) for row in raw_rows]
    old_total = _ms(existing.get("total_ms"))
    status = _status(existing, len(laps), phase)

    if action == "plus":
        try:
            i = _lap_index(meta, index, lap_id)
            result = split_lap(laps, meta, i)
        except (TypeError, ValueError) as exc:
            raise EventError(str(exc))
        laps, meta = result["laps"], result["meta"]
        for item in meta[max(0, i):i + 2]:
            item["reviewed"] = False
        total = old_total
    elif action == "minus":
        try:
            i = _lap_index(meta, index, lap_id)
            result = merge_lap(laps, meta, i)
        except (TypeError, ValueError) as exc:
            raise EventError(str(exc))
        laps, meta = result["laps"], result["meta"]
        if result["removed_last"]:
            status = "DNF"
            total = (max(0, old_total - result["removed_ms"])
                     if old_total is not None else sum(laps))
        else:
            total = old_total
            if i < len(meta):
                meta[i]["reviewed"] = False
    else:
        laps, meta = [], []
        status, total = "DNS", None

    snapshot = _snapshot(store, event_id, stage_id)
    store.push_event_lap_history(event_id, stage_id, entry_id, action, snapshot)
    changed = _stats_row(entry_id, laps, meta, status, total, phase, existing)
    rows = []
    entry_ids = [str(value) for value in (stage.get("entry_ids") or [])]
    for value in list(rows_by_entry) + list(grouped):
        if value not in entry_ids:
            entry_ids.append(value)
    for value in entry_ids:
        if value == entry_id:
            rows.append(changed)
        elif value in rows_by_entry:
            rows.append(dict(rows_by_entry[value]))
        else:
            rows.append(_stats_row(value, [], [], "DNS", None, phase, {}))
    results_by_stage = _results_by_stage(store, event_id)
    scored = _sort_and_score(event, stage, rows, results_by_stage)
    laps_payload = _stage_laps_payload(grouped, entry_id, laps, meta)
    _save_round(store, event, stage, scored, laps_payload)
    _refresh_event(store, event, stage)
    return stage_lap_board(store, event, stage)


def _lap_index(meta: list, index=None, lap_id=None) -> int:
    if lap_id not in (None, ""):
        for i, item in enumerate(meta):
            if str(item.get("id")) == str(lap_id):
                return i
        raise EventError("Lap yang dipilih sudah berubah; muat ulang detail driver")
    try:
        i = int(index)
    except (TypeError, ValueError):
        raise EventError("Pilih lap yang akan dikoreksi")
    if not 0 <= i < len(meta):
        raise EventError("Lap yang dipilih tidak ditemukan")
    return i
