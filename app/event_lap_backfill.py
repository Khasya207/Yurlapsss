"""Build a controlled lap-detail backfill patch for a published Event.

Events published before YurLaps v1.0.3 keep only an integer lap count in
``published_stages[].results[]``.  This module derives the exact JSON patch
accepted by the service-role-only ``backfill_event_lap_details`` RPC from the
local SQLite Event data (or equivalent dictionaries):

* ``lap_details`` contains measured valid laps only, sorted by lap number and
  never estimated/synthetic laps;
* pace statistics prefer the positive stored values from the stage result row
  and otherwise derive from the sanitized laps;
* every key and value obeys the RPC validation rules so an exported patch can
  be applied without hand editing.

The module is pure: it performs no database or network access.
"""
from __future__ import annotations

import re
import statistics
from typing import Any, Optional

from .race_results import SYNTHETIC_SOURCES

MAX_LAP_NO = 9_999_999
MAX_LAP_MS = 86_400_000
MAX_LAPS_PER_RESULT = 10_000
STAT_KEYS = ("top3_ms", "top5_ms", "consecutive_ms", "consecutive5_ms")
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def event_is_final(event: dict) -> bool:
    """Mirror ``events.event_results_final`` without importing the app stack."""
    if not isinstance(event, dict):
        return False
    return (bool(event.get("published_at"))
            or str(event.get("results_state") or "") == "final")


def _integer(value: Any) -> Optional[int]:
    """Return ``value`` as an int when it is an exact finite number/string."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?[0-9]+", text):
            return int(text)
    return None


def sanitize_lap_details(laps: Optional[list]) -> list:
    """Return measured valid laps as ``{lap_no, lap_ms, source}`` dicts.

    Rows that are not dictionaries, not valid, synthetic/estimated, or lack a
    positive in-range lap number/time are excluded.  Duplicate lap numbers and
    sources that cannot pass the RPC's lowercase source rule raise
    ``ValueError`` instead of silently dropping measured data.
    """
    cleaned: list = []
    seen: set = set()
    for index, lap in enumerate(laps or []):
        if not isinstance(lap, dict):
            continue
        if not lap.get("valid"):
            continue
        raw_source = lap.get("source")
        source = str(raw_source or "decoder").strip().lower()
        if source in SYNTHETIC_SOURCES:
            continue
        if not SOURCE_RE.fullmatch(source):
            raise ValueError(
                f"lap at index {index} has invalid source {raw_source!r}")
        lap_no = _integer(lap.get("lap_no"))
        lap_ms = _integer(lap.get("lap_ms"))
        if (lap_no is None or lap_ms is None
                or not 1 <= lap_no <= MAX_LAP_NO
                or not 1 <= lap_ms <= MAX_LAP_MS):
            continue
        if lap_no in seen:
            raise ValueError(f"duplicate lap_no {lap_no}")
        seen.add(lap_no)
        cleaned.append({"lap_no": lap_no, "lap_ms": lap_ms, "source": source})
    cleaned.sort(key=lambda item: (item["lap_no"], item["lap_ms"]))
    return cleaned


def lap_stats(laps: list) -> dict:
    """Derive pace statistics from sanitized laps (same rules as events.py)."""
    values = [lap["lap_ms"] for lap in sorted(
        laps or [], key=lambda item: (item["lap_no"], item["lap_ms"]))]
    ordered = sorted(values)

    def mean_ms(items):
        return int(round(statistics.fmean(items))) if items else None

    def consecutive(size):
        best = None
        window: list = []
        previous_no = None
        for lap in sorted(laps or [],
                          key=lambda item: (item["lap_no"], item["lap_ms"])):
            if previous_no is not None and lap["lap_no"] != previous_no + 1:
                window = []
            window.append(lap["lap_ms"])
            if len(window) > size:
                window.pop(0)
            if len(window) == size:
                average = sum(window) / size
                if best is None or average < best:
                    best = average
            previous_no = lap["lap_no"]
        return int(round(best)) if best is not None else None

    return {
        "top3_ms": mean_ms(ordered[:3]) if len(values) >= 3 else None,
        "top5_ms": mean_ms(ordered[:5]) if len(values) >= 5 else None,
        "consecutive_ms": consecutive(3),
        "consecutive5_ms": consecutive(5),
    }


def _stored_stat(value: Any) -> Optional[int]:
    """Positive stored stat that the RPC accepts, otherwise ``None``."""
    number = _integer(value)
    if number is None or number <= 0 or number > MAX_LAP_MS:
        return None
    return number


def _group_laps(laps: Optional[list]) -> dict:
    grouped: dict = {}
    for lap in laps or []:
        if not isinstance(lap, dict):
            continue
        stage_id = str(lap.get("stage_id") or "")
        entry_id = str(lap.get("entry_id") or "")
        if not stage_id or not entry_id:
            continue
        grouped.setdefault((stage_id, entry_id), []).append(lap)
    return grouped


def _stored_rows_by_stage(results_by_stage: Optional[dict]) -> dict:
    """Normalize ``{stage_id: rows}`` or stage-result dicts to entry rows."""
    output: dict = {}
    if isinstance(results_by_stage, dict):
        for stage_id, rows in results_by_stage.items():
            if isinstance(rows, dict):
                rows = rows.get("rows") or []
            output[str(stage_id)] = [row for row in (rows or [])
                                     if isinstance(row, dict)]
    elif isinstance(results_by_stage, (list, tuple)):
        for item in results_by_stage:
            if not isinstance(item, dict):
                continue
            stage_id = str(item.get("stage_id") or "")
            if stage_id:
                output[stage_id] = [row for row in (item.get("rows") or [])
                                    if isinstance(row, dict)]
    return output


def build_backfill_patch(event_id: str, document: dict,
                         results_by_stage: Optional[dict] = None,
                         laps: Optional[list] = None) -> dict:
    """Build the RPC patch for every published result row with lap data.

    The document supplies the immutable ``published_stages[].results[]``
    order and identity; ``results_by_stage`` supplies stored stage result rows
    (preferred positive stats); ``laps`` supplies the raw ``event_lap`` rows.
    """
    event_id = str(event_id or "")
    if not event_id:
        raise ValueError("event_id is required")
    if not isinstance(document, dict):
        raise ValueError("Event document must be an object")
    published_stages = document.get("published_stages")
    if not isinstance(published_stages, list):
        raise ValueError("Event document has no published_stages")

    grouped_laps = _group_laps(laps)
    stored_by_stage = _stored_rows_by_stage(results_by_stage)
    stages_out = []
    for stage in published_stages:
        if not isinstance(stage, dict):
            continue
        stage_id = str(stage.get("id") or "")
        rows = stage.get("results")
        if not stage_id or not isinstance(rows, list):
            continue
        stored_rows = {}
        for stored in stored_by_stage.get(stage_id, []):
            entry_id = str(stored.get("entry_id") or "")
            if entry_id and entry_id not in stored_rows:
                stored_rows[entry_id] = stored
        results_out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            entry_id = str(row.get("entry_id") or "")
            if not entry_id:
                continue
            try:
                detail_laps = sanitize_lap_details(
                    grouped_laps.get((stage_id, entry_id), []))
            except ValueError as error:
                raise ValueError(
                    f"{stage_id}/{entry_id}: {error}") from error
            if len(detail_laps) > MAX_LAPS_PER_RESULT:
                raise ValueError(
                    f"{stage_id}/{entry_id}: more than {MAX_LAPS_PER_RESULT} laps")
            computed = lap_stats(detail_laps)
            stored = stored_rows.get(entry_id) or {}
            stats = {}
            for key in STAT_KEYS:
                stored_value = _stored_stat(stored.get(key))
                stats[key] = stored_value if stored_value is not None \
                    else computed[key]
            if not detail_laps and all(stats[key] is None for key in STAT_KEYS):
                continue
            results_out.append({
                "entry_id": entry_id,
                "lap_details": detail_laps,
                **stats,
            })
        if results_out:
            stages_out.append({"stage_id": stage_id, "results": results_out})
    if not stages_out:
        raise ValueError(
            "no lap details or pace stats to backfill for this Event")
    return {"event_id": event_id, "stages": stages_out}
