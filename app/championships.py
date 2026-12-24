"""Championship documents, scoring and published snapshots.

A Championship links normal Event documents (at most one Championship per
Event through ``event.championship_id``).  Only final/published and
non-archived linked Events feed the classification.  Scoring lives here so
the desktop app is the single source of truth; the website only renders the
published snapshot stored on the Championship document.
"""
from __future__ import annotations

import copy
import json
import math
import re
import time
import uuid
from typing import Any, Optional

from .events import (EventError, INACTIVE_ENTRY_STATUSES, event_results_final,
                     event_standings, normalize_event)

CHAMPIONSHIP_STATUSES = ("draft", "published")
POINTS_MODES = ("event_position", "event_points")
TIE_BREAKS = (
    "points", "wins", "best_finish", "best_lap", "best_finish_time",
    "best_round_time", "seed",
)
DEFAULT_TIE_BREAK = ["points", "wins", "best_finish", "best_lap"]
DEFAULT_POINTS_TABLE = [10, 8, 6, 5, 4, 3, 2, 1]
TIEBREAK_LABELS = {
    "points": "Poin ronde terbaik",
    "wins": "Jumlah kemenangan",
    "best_finish": "Posisi finis terbaik",
    "best_lap": "Lap tercepat",
    "best_finish_time": "Waktu finis terbaik",
    "best_round_time": "Lap/waktu ronde terbaik",
    "seed": "Urutan kualifikasi",
}


class ChampionshipError(ValueError):
    """Invalid Championship document or operation."""


def _text(value: Any, label: str, *, maxlen: int = 120) -> str:
    text = str(value or "").strip()
    if len(text) > maxlen:
        raise ChampionshipError(f"{label} maksimal {maxlen} karakter")
    return text


def _bool(value: Any, default: bool = False) -> bool:
    if value in (True, 1, "1", "true", "on", "yes"):
        return True
    if value in (False, 0, "0", "false", "off", "no"):
        return False
    if value in (None, ""):
        return default
    return bool(value)


def _number(value: Any, label: str, *, low: Optional[float] = None,
            high: Optional[float] = None, default: float = 0) -> float:
    if value in (None, ""):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ChampionshipError(f"{label} harus angka")
    if not math.isfinite(number):
        raise ChampionshipError(f"{label} harus angka")
    if low is not None and number < low:
        raise ChampionshipError(f"{label} minimal {low:g}")
    if high is not None and number > high:
        raise ChampionshipError(f"{label} maksimal {high:g}")
    return number


def _int(value: Any, label: str, *, low: int = 0, high: int = 99,
         default: int = 0) -> int:
    number = _number(value, label, low=low, high=high, default=default)
    return int(round(number))


def _normalized_name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def normalize_rules(raw: Any = None, *, base: Optional[dict] = None) -> dict:
    """Normalize one rules object, accepting a couple of legacy aliases."""
    source = copy.deepcopy(base) if isinstance(base, dict) else {}
    incoming = raw if isinstance(raw, dict) else {}
    merged = {**source, **incoming}

    mode = merged.get("points_mode", merged.get("mode", merged.get("pointsMode")))
    if mode in (None, ""):
        mode = "event_position"
    mode = _text(mode, "Mode poin", maxlen=40).lower()
    if mode in ("position", "event_standings", "standings_position"):
        mode = "event_position"
    if mode in ("points", "event_score", "sum"):
        mode = "event_points"
    if mode not in POINTS_MODES:
        raise ChampionshipError("Mode poin Championship tidak dikenal")

    table_raw = merged.get("points_table", merged.get("table",
                merged.get("pointsTable", merged.get("points"))))
    table_source = table_raw.get("table") if isinstance(table_raw, dict) else table_raw
    table = []
    if isinstance(table_source, (list, tuple)):
        parts = list(table_source)
    elif table_source in (None, ""):
        parts = []
    else:
        # A comma separated string is handy in compact forms.
        parts = [part for part in re.split(r"[,;\s]+", str(table_source))
                 if part]
    if len(parts) > 200:
        raise ChampionshipError("Tabel poin maksimal 200 posisi")
    for index, value in enumerate(parts):
        table.append(_number(value, f"Poin posisi {index + 1}", low=0,
                             high=100000))

    rises = any(later > earlier for earlier, later in zip(table, table[1:]))
    falls = any(later < earlier for earlier, later in zip(table, table[1:]))
    explicit_direction = merged.get("direction")
    if mode == "event_position":
        # Direction always follows the table, exactly like Event scoring.
        if not table:
            direction = "high"
        elif rises and falls:
            raise ChampionshipError(
                "Tabel poin harus berurutan naik (poin kecil menang) "
                "atau turun (poin besar menang)")
        elif not rises and not falls:
            raise ChampionshipError(
                "Tabel poin tidak boleh semua sama karena arah juara "
                "tidak jelas")
        else:
            direction = "low" if rises else "high"
    elif explicit_direction in ("high", "low"):
        direction = explicit_direction
    elif rises and not falls:
        direction = "low"
    else:
        direction = "high"

    drop_raw = merged.get("drop") if isinstance(merged.get("drop"), dict) else {}
    drop_worst = merged.get("drop_worst", merged.get("dropWorst",
                 merged.get("worst_drops", drop_raw.get("worst", 0))))
    drop_missing = merged.get("drop_missing", merged.get("dropMissing",
                   drop_raw.get("missing", True)))

    tie_raw = merged.get("tie_break", merged.get("tiebreak",
              merged.get("tieBreak", merged.get("tiebreak_order"))))
    if tie_raw in (None, ""):
        tie_break = list(DEFAULT_TIE_BREAK)
    else:
        if isinstance(tie_raw, str):
            tie_break = [part.strip() for part in tie_raw.split(",") if part.strip()]
        elif isinstance(tie_raw, (list, tuple)):
            tie_break = [str(part).strip() for part in tie_raw if str(part).strip()]
        else:
            tie_break = list(DEFAULT_TIE_BREAK)
    aliases = {
        "most_wins": "wins", "win": "wins", "victories": "wins",
        "fastest_lap": "best_lap", "lap": "best_lap",
        "best_position": "best_finish", "finish": "best_finish",
        "countback": "points", "best_round_points": "points",
        "second_points": "points", "third_points": "points",
    }
    normalized_tie = []
    for item in tie_break:
        key = aliases.get(item, item)
        if key in TIE_BREAKS and key not in normalized_tie:
            normalized_tie.append(key)
    if not normalized_tie:
        normalized_tie = list(DEFAULT_TIE_BREAK)

    return {
        "points_mode": mode,
        "points_table": table,
        "missing_points": _number(merged.get("missing_points",
                                 merged.get("missingPoints", 0)),
                                  "Poin ronde terlewat", low=0, high=100000),
        "drop_worst": _int(drop_worst, "Jumlah hasil terburuk dibuang",
                           low=0, high=50),
        "drop_missing": _bool(drop_missing, default=True),
        "tie_break": normalized_tie,
        "direction": direction,
    }


def _class_key(value: Any) -> str:
    return str(value or "").strip()


def normalize_championship(document: Any, *,
                           championship_id: Optional[str] = None) -> dict:
    if not isinstance(document, dict):
        raise ChampionshipError("Dokumen Championship harus objek")
    raw = copy.deepcopy(document)
    cid = _text(championship_id or raw.get("id"), "ID Championship", maxlen=80)
    if not cid:
        raise ChampionshipError("ID Championship wajib diisi")
    # Reuse an ID that looks like a UUID; otherwise create a stable one.
    try:
        uuid.UUID(cid)
        cid = str(uuid.UUID(cid))
    except (TypeError, ValueError, AttributeError):
        cid = cid

    name = _text(raw.get("name") or "Championship", "Nama Championship",
                 maxlen=120)
    flyer_url = _text(raw.get("flyer_url"), "Flyer Championship",
                      maxlen=2048) or None
    if flyer_url and not flyer_url.startswith("https://"):
        raise ChampionshipError("Flyer Championship harus memakai HTTPS")

    classes = []
    seen_ids = set()
    seen_names = set()
    for index, item in enumerate(raw.get("classes") or []):
        if not isinstance(item, dict):
            raise ChampionshipError("Kelas Championship harus objek")
        class_id = _class_key(item.get("id")) or str(uuid.uuid4())
        if class_id in seen_ids:
            raise ChampionshipError("ID kelas Championship tidak boleh ganda")
        class_name = _text(item.get("name") or f"Kelas {index + 1}",
                           "Nama kelas Championship", maxlen=80)
        name_key = _normalized_name(class_name)
        if name_key in seen_names:
            raise ChampionshipError("Nama kelas Championship tidak boleh ganda")
        seen_ids.add(class_id)
        seen_names.add(name_key)
        classes.append({"id": class_id, "name": class_name})

    rules_raw = raw.get("rules") if isinstance(raw.get("rules"), dict) else {}
    default_rules = normalize_rules(
        rules_raw.get("default", rules_raw.get("base", rules_raw)))
    class_rules_raw = rules_raw.get("classes") if isinstance(
        rules_raw.get("classes"), dict) else {}
    class_rules = {}
    for class_id, overrides in class_rules_raw.items():
        if str(class_id) not in seen_ids:
            continue
        if not isinstance(overrides, dict):
            continue
        # Only override provided keys; inherit the rest from the default.
        class_rules[str(class_id)] = normalize_rules(overrides,
                                                     base=default_rules)

    published_classes_raw = raw.get("published_classes")
    published_standings_raw = raw.get("published_standings")
    published_classes = {}
    published_standings = {}
    if isinstance(published_classes_raw, dict):
        for class_id in seen_ids:
            if published_classes_raw.get(class_id) is True:
                published_classes[class_id] = True
    elif isinstance(published_classes_raw, (list, tuple)):
        for class_id in published_classes_raw:
            if str(class_id) in seen_ids:
                published_classes[str(class_id)] = True
    if isinstance(published_standings_raw, dict):
        for class_id in seen_ids:
            snapshot = published_standings_raw.get(class_id)
            if isinstance(snapshot, dict):
                published_standings[class_id] = copy.deepcopy(snapshot)
                published_classes[class_id] = True
    elif isinstance(published_standings_raw, list):
        for snapshot in published_standings_raw:
            if not isinstance(snapshot, dict):
                continue
            class_id = str(snapshot.get("class_id") or "")
            if class_id in seen_ids:
                published_standings[class_id] = copy.deepcopy(snapshot)
                published_classes[class_id] = True
    for class_id in list(published_standings):
        if class_id not in published_classes:
            published_classes[class_id] = True

    published_at = raw.get("published_at")
    if published_at not in (None, ""):
        try:
            published_at = float(published_at)
        except (TypeError, ValueError, OverflowError):
            raise ChampionshipError("Waktu publikasi Championship tidak valid")
    else:
        published_at = None
    status = "published" if published_standings else "draft"

    try:
        revision = int(raw.get("revision") or 0)
    except (TypeError, ValueError, OverflowError):
        revision = 0
    updated_at = raw.get("updated_at")
    try:
        updated_at = float(updated_at) if updated_at not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        updated_at = None
    created_at = raw.get("created_at")
    try:
        created_at = float(created_at) if created_at not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        created_at = None

    return {
        "schema_version": 1,
        "id": cid,
        "club_id": _text(raw.get("club_id"), "ID club", maxlen=80) or None,
        "name": name,
        "flyer_url": flyer_url,
        "status": status,
        "published_at": published_at,
        "published_classes": published_classes,
        "published_standings": published_standings,
        "classes": classes,
        "rules": {
            "default": default_rules,
            "classes": class_rules,
        },
        "revision": max(0, revision),
        "updated_at": updated_at,
        "created_at": created_at,
    }


def rules_for_class(document: dict, class_id: str) -> dict:
    rules = document.get("rules") if isinstance(document.get("rules"), dict) else {}
    default = rules.get("default") if isinstance(rules.get("default"), dict) else {}
    classes = rules.get("classes") if isinstance(rules.get("classes"), dict) else {}
    override = classes.get(str(class_id))
    if isinstance(override, dict):
        return normalize_rules(override, base=normalize_rules(default))
    return normalize_rules(default)


def _event_linked_to(event: dict, championship_id: str) -> bool:
    return str(event.get("championship_id") or "") == str(championship_id)


def linked_events(document: dict, all_events: list[dict], *,
                  official_only: bool = True) -> list[dict]:
    """Return linked Event documents in chronological/created order."""
    championship_id = str(document.get("id") or "")
    output = []
    for event in all_events:
        if not isinstance(event, dict):
            continue
        if not _event_linked_to(event, championship_id):
            continue
        if event.get("archived_at"):
            continue
        if official_only and not event_results_final(event):
            continue
        output.append(event)
    output.sort(key=lambda item: (
        str(item.get("date") or ""),
        str(item.get("name") or ""),
        str(item.get("id") or ""),
    ))
    return output


def _class_match(championship_class: dict, event: dict) -> Optional[dict]:
    classes = event.get("classes") or []
    wanted_id = _class_key(championship_class.get("id"))
    for klass in classes:
        if wanted_id and _class_key(klass.get("id")) == wanted_id:
            return klass
    wanted_name = _normalized_name(championship_class.get("name"))
    for klass in classes:
        if wanted_name and _normalized_name(klass.get("name")) == wanted_name:
            return klass
    return None


def _driver_identity(entry: Optional[dict], event_id: str, entry_id: str) -> dict:
    entry = entry if isinstance(entry, dict) else {}
    account_id = str(entry.get("account_id") or "").strip() or None
    member_id = str(entry.get("member_id") or "").strip() or None
    if account_id:
        key = f"account:{account_id}"
    elif member_id:
        key = f"member:{member_id}"
    else:
        key = f"guest:{event_id}:{entry_id}"
    return {
        "key": key,
        "account_id": account_id,
        "member_id": member_id,
        "name": str(entry.get("name") or "").strip() or "Driver",
        "nick": str(entry.get("nick") or "").strip(),
        "guest": key.startswith("guest:"),
    }


def _position_points(rules: dict, position: int) -> float:
    if position <= 0:
        return 0.0
    table = list(rules.get("points_table") or [])
    if not table:
        table = list(DEFAULT_POINTS_TABLE)
    index = min(int(position), len(table)) - 1
    return float(table[index])


def _ranking_criteria(rules: dict, language: str = "id") -> list[dict]:
    english = str(language).lower().startswith("en")
    hints = {
        "points": "Poin terbaik dari satu ronde yang dihitung." if not english
        else "Best points from one counted round.",
        "wins": "Jumlah kemenangan di ronde yang dihitung." if not english
        else "Number of wins in counted rounds.",
        "best_finish": "Posisi finis paling depan di ronde yang dihitung." if not english
        else "Best finish position in counted rounds.",
        "best_lap": "Satu lap tercepat sepanjang ronde yang dihitung." if not english
        else "Single fastest lap across counted rounds.",
        "best_finish_time": "Waktu finis terbaik." if not english
        else "Best finish time.",
        "best_round_time": "Lap dan waktu tempuh pada ronde terbaik." if not english
        else "Lap and elapsed time in the best round.",
        "seed": "Urutan awal pendaftaran/kualifikasi." if not english
        else "Initial registration/qualifying order.",
    }
    labels = {
        "points": "Poin ronde terbaik" if not english else "Best round points",
        "wins": "Jumlah kemenangan" if not english else "Wins",
        "best_finish": "Posisi finis terbaik" if not english else "Best finish",
        "best_lap": "Lap tercepat" if not english else "Fastest lap",
        "best_finish_time": "Waktu finis terbaik" if not english else "Best finish time",
        "best_round_time": "Lap/waktu ronde terbaik" if not english else "Best round time",
        "seed": "Urutan kualifikasi" if not english else "Qualifying order",
    }
    criteria = [{
        "key": "total",
        "label": "Total poin" if not english else "Total points",
        "hint": ("Total poin dari ronde yang dihitung. "
                 + ("Poin lebih besar menang." if rules.get("direction") != "low"
                    else "Poin lebih kecil menang.")) if not english else
                ("Total points from counted rounds. "
                 + ("Higher wins." if rules.get("direction") != "low"
                    else "Lower wins.")),
    }]
    for key in rules.get("tie_break") or []:
        criteria.append({
            "key": key,
            "label": labels.get(key, TIEBREAK_LABELS.get(key, key)),
            "hint": hints.get(key, ""),
        })
    return criteria


def _snapshot_rules(rules: dict, language: str = "id") -> dict:
    english = str(language).lower().startswith("en")
    direction = rules.get("direction", "high")
    mode = rules.get("points_mode", "event_position")
    table = rules.get("points_table") or DEFAULT_POINTS_TABLE
    table_preview = ", ".join(str(value) for value in table[:8])
    if len(table) > 8:
        table_preview += ", …"
    if mode == "event_position":
        points_text = (
            f"Poin posisi klasemen akhir Event (tabel kustom: {table_preview})"
            if not english else
            f"Final Event standings position points (custom table: {table_preview})")
    else:
        points_text = (
            "Total poin akhir tiap Event" if not english
            else "Sum of Event final points")
    drop_worst = int(rules.get("drop_worst") or 0)
    drop_missing = bool(rules.get("drop_missing", True))
    if drop_worst > 0:
        drop_text = (
            f"{drop_worst} hasil terburuk dibuang" if not english
            else f"{drop_worst} worst results dropped")
        if drop_missing:
            drop_text += (" (termasuk ronde terlewat)" if not english
                          else " (missed rounds included)")
    else:
        drop_text = "Semua hasil dihitung" if not english else "All results count"
    criteria = _ranking_criteria(rules, language)
    return {
        "pointsText": points_text,
        "dropText": drop_text,
        "rankLabel": (
            ("Final Event standings" if mode == "event_position"
             else "Final Event points") if english else
            ("Klasemen akhir Event" if mode == "event_position"
             else "Poin akhir Event")),
        "rankBasis": "result",
        "direction": direction,
        "winner": table[0] if mode == "event_position" and table else 0,
        "pointsMode": mode,
        "missingPoints": rules.get("missing_points", 0),
        "dropMapping": drop_missing,
        "dnqMode": "penalty",
        "dnqPoints": 0,
        "dnqText": ("Tidak ikut ronde = poin ronde terlewat: "
                    f"{rules.get('missing_points', 0)}") if not english else
                   (f"Missed round = {rules.get('missing_points', 0)} points"),
        "dropWorst": drop_worst,
        "criteria": criteria,
        "tiebreakText": " → ".join(item["label"] for item in criteria),
        "bumpUp": False,
        "bumpCount": 0,
        "startMode": "grid",
        "startText": "Grid",
        "sessions": 0,
        "groupCount": 0,
        "advance": None,
    }


def _cell_status(row: dict) -> str:
    status = str(row.get("status") or "").upper()
    if status in ("FIN", "DNF", "DNQ", "DNS"):
        return status
    return "FIN"


def _time_key(value: Any) -> tuple:
    """Normalize Event time tuples so missing values sort consistently."""
    if value is None:
        return (10 ** 18, 10 ** 18, 10 ** 18)
    if isinstance(value, (list, tuple)):
        parts = []
        for part in value[:3]:
            try:
                parts.append(float(part))
            except (TypeError, ValueError, OverflowError):
                parts.append(10 ** 18)
        while len(parts) < 3:
            parts.append(10 ** 18)
        return tuple(parts)
    try:
        return (float(value), 10 ** 18, 10 ** 18)
    except (TypeError, ValueError, OverflowError):
        return (10 ** 18, 10 ** 18, 10 ** 18)


def build_class_standings(document: dict, class_item: dict,
                          events: list[dict], *, store=None,
                          language: str = "id") -> dict:
    """Build the classification model for one Championship class."""
    rules = rules_for_class(document, class_item["id"])
    mode = rules["points_mode"]
    direction = rules["direction"]
    missing_points = float(rules.get("missing_points") or 0)
    drop_worst = int(rules.get("drop_worst") or 0)
    drop_missing = bool(rules.get("drop_missing", True))

    rounds = []  # each: event metadata + mapped class rows
    for event in events:
        event_id = str(event.get("id") or "")
        klass = _class_match(class_item, event)
        if not klass and events:
            # No matching class in this Event: it is still a round, every
            # participant misses it.
            klass = None
        rows = []
        if klass is not None and store is not None:
            try:
                doc = normalize_event(event)
                results = store.event_stage_results(event_id)
                by_stage = {str(result.get("stage_id")): result.get("rows") or []
                            for result in results}
                standings = event_standings(doc, by_stage,
                                            class_id=str(klass.get("id")))
            except Exception:
                standings = []
            entries = {str(item.get("id")): item
                       for item in (doc.get("entries") or [])}
            for row in standings:
                entry_id = str(row.get("entry_id") or "")
                entry = entries.get(entry_id) or {}
                identity = _driver_identity(entry, event_id, entry_id)
                rows.append({
                    "identity": identity,
                    "entry_id": entry_id,
                    "position": int(row.get("position") or 0),
                    "points_raw": float(row.get("points") or 0),
                    "wins": int(row.get("wins") or 0),
                    "best_lap": row.get("best_lap"),
                    "best_finish": row.get("best_finish"),
                    "best_finish_time": row.get("best_finish_time"),
                    "best_round_time": row.get("best_round_time"),
                    "status": _cell_status(row),
                    "laps": row.get("laps"),
                    "total_ms": row.get("total_ms"),
                    "best_ms": row.get("best_ms"),
                })
        rows.sort(key=lambda item: (
            item["position"] or 10 ** 9,
            item["identity"]["name"],
        ))
        rounds.append({
            "event": event,
            "event_id": event_id,
            "class_id": str((klass or {}).get("id") or ""),
            "rows": rows,
        })

    # Collect every identity that participated in at least one round.
    drivers: dict[str, dict] = {}
    for round_index, round_data in enumerate(rounds):
        for row in round_data["rows"]:
            key = row["identity"]["key"]
            driver = drivers.get(key)
            if driver is None:
                driver = {
                    "identity": row["identity"],
                    "first_round": round_index,
                    "first_position": row["position"] or 10 ** 9,
                    "cells": {},
                }
                drivers[key] = driver
            cell = {
                "points": (float(row["points_raw"]) if mode == "event_points"
                           else _position_points(rules, row["position"])),
                "position": row["position"],
                "status": row["status"],
                "best_ms": row["best_ms"],
                "best_lap": row["best_lap"],
                "best_finish": row["best_finish"],
                "best_finish_time": row["best_finish_time"],
                "best_round_time": row["best_round_time"],
                "laps": row["laps"],
                "total_ms": row["total_ms"],
                "wins": row["wins"],
                "event_id": round_data["event_id"],
                "missing": False,
                "dropped": False,
                "stage_id": round_data["event_id"],
                "group_position": row["position"],
                "scored_position": row["position"],
            }
            driver["cells"][round_data["event_id"]] = cell

    columns = []
    groups = []
    for round_index, round_data in enumerate(rounds):
        event = round_data["event"]
        event_id = round_data["event_id"]
        short = f"R{round_index + 1}"
        label = str(event.get("name") or short)
        columns.append({
            "key": event_id,
            "label": label,
            "shortLabel": short,
            "stageIds": [event_id],
            "round": round_index + 1,
            "group": "",
            "event_id": event_id,
        })
        group_rows = []
        for row in round_data["rows"]:
            identity = row["identity"]
            points = (float(row["points_raw"]) if mode == "event_points"
                      else _position_points(rules, row["position"]))
            group_rows.append({
                "entry_id": identity["key"],
                "identity_key": identity["key"],
                "account_id": identity.get("account_id"),
                "member_id": identity.get("member_id"),
                "guest": bool(identity.get("guest")),
                "stage_id": event_id,
                "stage_name": label,
                "round": round_index + 1,
                "group": "",
                "kind": "final",
                "class_id": str(class_item.get("id") or ""),
                "class_name": str(class_item.get("name") or ""),
                "name": identity["name"],
                "nick": identity["nick"],
                "position": row["position"],
                "scored_position": row["position"],
                "display_position": row["position"],
                "officialPosition": row["position"],
                "points": points,
                "points_raw": row["points_raw"],
                "status": row["status"],
                "best_ms": row["best_ms"],
                "best_lap": row["best_lap"],
                "total_ms": row["total_ms"],
                "laps": row["laps"],
                "wins": row["wins"],
                "dropped": False,
            })
        groups.append({
            "key": event_id,
            "round": round_index + 1,
            "group": "",
            "label": label,
            "shortLabel": short,
            "bump": False,
            "stages": [{
                "id": event_id,
                "name": label,
                "kind": "final",
                "round": round_index + 1,
                "group": "",
                "sequence": round_index + 1,
                "class_id": round_data["class_id"],
                "event_id": event_id,
                "event_name": label,
                "status": "saved",
                "results": group_rows,
            }],
            "stageIds": [event_id],
            "rows": group_rows,
            "hasResults": bool(group_rows),
            "status": "saved" if group_rows else "planned",
            "groups": [],
        })

    # Add missing-round cells for every driver across every linked round.
    round_ids = [round_data["event_id"] for round_data in rounds]
    matrix = []
    for key, driver in drivers.items():
        identity = driver["identity"]
        cells = {}
        for round_index, event_id in enumerate(round_ids):
            cell = driver["cells"].get(event_id)
            if cell is None:
                cell = {
                    "points": missing_points,
                    "position": None,
                    "status": "DNS",
                    "best_ms": None,
                    "best_lap": None,
                    "best_finish": None,
                    "best_finish_time": None,
                    "best_round_time": None,
                    "laps": 0,
                    "total_ms": None,
                    "wins": 0,
                    "event_id": event_id,
                    "missing": True,
                    "dropped": False,
                    "stage_id": event_id,
                    "group_position": None,
                    "scored_position": None,
                    "group": "",
                }
            else:
                cell = dict(cell)
                cell["missing"] = False
                cell["group"] = ""
            cells[event_id] = cell

        # Drop the worst counted results, never every saved result.
        candidates = []
        for event_id in round_ids:
            cell = cells[event_id]
            if cell.get("missing") and not drop_missing:
                continue
            candidates.append(cell)
        saved_count = sum(1 for event_id in round_ids
                          if not cells[event_id].get("missing"))
        drop_limit = min(drop_worst, len(candidates))
        if saved_count > 0:
            drop_limit = min(drop_limit, saved_count - 1)
        drop_limit = max(0, drop_limit)
        if drop_limit > 0:
            # Worst = lowest points when higher wins, highest when lower wins.
            candidates.sort(key=lambda cell: (
                (float(cell.get("points") or 0)
                 if direction != "low" else -float(cell.get("points") or 0)),
                str(cell.get("event_id") or ""),
            ))
            for cell in candidates[:drop_limit]:
                cell["dropped"] = True

        counted = [cells[event_id] for event_id in round_ids
                   if not cells[event_id].get("dropped")]
        total = sum(float(cell.get("points") or 0) for cell in counted)
        wins = sum(int(cell.get("wins") or 0) for cell in counted
                   if not cell.get("missing")) if mode == "event_points" else sum(
            1 for cell in counted
            if not cell.get("missing") and cell.get("position") == 1)
        laps = [cell.get("best_lap") for cell in counted
                if cell.get("best_lap") not in (None, "")]
        finishes = [int(cell.get("position")) for cell in counted
                    if not cell.get("missing") and cell.get("position")]
        finish_times = [cell.get("best_finish_time") for cell in counted
                        if not cell.get("missing")
                        and cell.get("best_finish_time") is not None]
        round_times = [cell.get("best_round_time") for cell in counted
                       if not cell.get("missing")
                       and cell.get("best_round_time") is not None]
        round_points = sorted(
            (float(cell.get("points") or 0) for cell in counted
             if not cell.get("missing")),
            reverse=direction != "low",
        )
        matrix.append({
            "entry_id": identity["key"],
            "identity_key": identity["key"],
            "name": identity["name"],
            "nick": identity["nick"],
            "account_id": identity.get("account_id"),
            "member_id": identity.get("member_id"),
            "guest": bool(identity.get("guest")),
            "cells": cells,
            "points": total,
            "wins": wins,
            "best_lap": min(laps) if laps else None,
            "best_finish": min(finishes) if finishes else None,
            "best_finish_time": min(finish_times) if finish_times else None,
            "best_round_time": min(round_times) if round_times else None,
            "round_points": round_points,
            "officialPosition": 0,
            "position": 0,
            "gap": 0,
            "group": "",
            "tier": None,
            "rounds": [
                {
                    "stage_id": event_id,
                    "stage_name": next((c["label"] for c in columns
                                        if c["key"] == event_id), event_id),
                    "entry_id": identity["key"],
                    "account_id": identity.get("account_id"),
                    "member_id": identity.get("member_id"),
                    "guest": bool(identity.get("guest")),
                    "position": cells[event_id].get("position"),
                    "scored_position": cells[event_id].get("position"),
                    "points": cells[event_id].get("points"),
                    "dropped": bool(cells[event_id].get("dropped")),
                    "status": cells[event_id].get("status"),
                    "best_ms": cells[event_id].get("best_ms"),
                    "total_ms": cells[event_id].get("total_ms"),
                    "laps": cells[event_id].get("laps"),
                }
                for event_id in round_ids
            ],
            "_first_round": driver["first_round"],
            "_first_position": driver["first_position"],
        })

    def rank_key(row):
        """Ranking criteria in order.  Ties stay ties: the driver identity is
        only an ordering fallback so output is deterministic, never a way to
        split an otherwise equal pair."""
        low = direction == "low"
        key = [float(row["points"]) if low else -float(row["points"])]
        tie = rules.get("tie_break") or []
        for criterion in tie:
            if criterion == "points":
                best = row["round_points"][0] if row["round_points"] else None
                if low:
                    key.append(best if best is not None else 10 ** 18)
                else:
                    key.append(-(best or 0) if best is not None else 10 ** 18)
            elif criterion == "wins":
                key.append(-int(row.get("wins") or 0))
            elif criterion == "best_finish":
                key.append(row.get("best_finish") or 10 ** 9)
            elif criterion == "best_lap":
                key.append(row.get("best_lap") if row.get("best_lap") is not None
                           else 10 ** 18)
            elif criterion == "best_finish_time":
                key.append(_time_key(row.get("best_finish_time")))
            elif criterion == "best_round_time":
                key.append(_time_key(row.get("best_round_time")))
            elif criterion == "seed":
                key.append((row.get("_first_round", 0), row.get("_first_position", 0)))
        return tuple(key)

    matrix.sort(key=lambda row: (rank_key(row),
                                 str(row.get("identity_key") or "")))
    leader_points = None
    previous_key = None
    shared_position = 0
    for index, row in enumerate(matrix, 1):
        key = rank_key(row)
        if previous_key is None or key != previous_key:
            shared_position = index
            previous_key = key
        row["officialPosition"] = shared_position
        row["position"] = shared_position
        if leader_points is None:
            leader_points = row["points"]
        row["gap"] = (leader_points - row["points"]) if direction != "low" \
            else (row["points"] - leader_points)
        row.pop("_first_round", None)
        row.pop("_first_position", None)

    snapshot_rules = _snapshot_rules(rules, language)
    events_meta = [{
        "id": str(event.get("id") or ""),
        "name": str(event.get("name") or ""),
        "date": str(event.get("date") or ""),
        "track_name": str((event.get("track") or {}).get("name") or ""),
        "flyer_url": event.get("flyer_url"),
        "status": event.get("status"),
        "results_state": "final",
        "championship_id": document.get("id"),
    } for event in events]
    model = {
        "class_id": str(class_item.get("id") or ""),
        "class_name": str(class_item.get("name") or ""),
        "className": str(class_item.get("name") or ""),
        "kind": "final",
        "direction": direction,
        "phase": {
            "id": "championship", "name": "Championship", "kind": "final",
            "enabled": True, "points": {"table": rules.get("points_table") or []},
            "groups": {"mode": "auto", "min": 1, "max": 8},
            "seed": {"tiebreak": rules.get("tie_break") or []},
        },
        "rules": snapshot_rules,
        "groups": groups,
        "columns": columns,
        "matrix": matrix,
        "available": bool(matrix) or any(group["hasResults"] for group in groups),
        "hasSchedule": bool(groups),
        "events": events_meta,
        "rules_config": copy.deepcopy(rules),
    }
    # Snapshots are JSON documents; canonicalize tuples (Event time keys)
    # the same way storage serialization will.
    return json.loads(json.dumps(model))


def build_all_standings(document: dict, club_events: list[dict], store,
                        *, official_only: bool = True,
                        language: str = "id") -> dict:
    events = linked_events(document, club_events, official_only=official_only)
    output = {}
    for class_item in document.get("classes") or []:
        class_id = str(class_item.get("id") or "")
        output[class_id] = build_class_standings(
            document, class_item, events, store=store, language=language)
    return output


def championship_summary(document: dict, all_events: Optional[list[dict]] = None
                         ) -> dict:
    events = linked_events(document, all_events or [], official_only=True)
    linked_all = linked_events(document, all_events or [],
                               official_only=False)
    published = document.get("published_classes") or {}
    classes = document.get("classes") or []
    return {
        "id": document.get("id"),
        "name": document.get("name"),
        "club_id": document.get("club_id"),
        "flyer_url": document.get("flyer_url"),
        "status": document.get("status") or "draft",
        "published_at": document.get("published_at"),
        "class_count": len(classes),
        "published_class_count": sum(1 for item in classes
                                     if published.get(str(item.get("id")))),
        "classes": copy.deepcopy(classes),
        "event_count": len(linked_all),
        "official_event_count": len(events),
        "event_ids": [str(item.get("id") or "") for item in linked_all],
        "revision": document.get("revision") or 0,
        "updated_at": document.get("updated_at"),
    }


def link_event_to_championship(store, championship_id: str,
                               event_id: str) -> dict:
    """Link one Event to a Championship (or unlink when id is empty)."""
    event = store.event(event_id)
    if not event:
        raise ChampionshipError("Event tidak ditemukan")
    if event.get("archived_at"):
        raise ChampionshipError("Event diarsipkan tidak dapat ditautkan")
    if championship_id:
        championship = store.championship(championship_id)
        if not championship:
            raise ChampionshipError("Championship tidak ditemukan")
    event = copy.deepcopy(event)
    event["championship_id"] = championship_id or None
    saved = store.save_event(event)
    return saved


def publish_championship_class(store, championship_id: str, class_id: str,
                               published: bool = True, *,
                               language: str = "id") -> dict:
    document = store.championship(championship_id)
    if not document:
        raise ChampionshipError("Championship tidak ditemukan")
    class_item = next((item for item in (document.get("classes") or [])
                       if str(item.get("id")) == str(class_id)), None)
    if not class_item:
        raise ChampionshipError("Kelas Championship tidak ditemukan")
    document = copy.deepcopy(document)
    published_classes = dict(document.get("published_classes") or {})
    published_standings = dict(document.get("published_standings") or {})
    all_events = store.events(500, archived=None)
    class_key = str(class_item.get("id"))
    now = time.time()
    if published:
        model = build_all_standings(
            document, all_events, store, language=language)[class_key]
        if not model.get("events"):
            raise ChampionshipError(
                "Belum ada Event final yang tertaut untuk kelas ini")
        model["published_at"] = now
        model["revision"] = int(document.get("revision") or 0) + 1
        published_standings[class_key] = model
        published_classes[class_key] = True
        document["published_at"] = document.get("published_at") or now
    else:
        published_standings.pop(class_key, None)
        published_classes.pop(class_key, None)
        if not published_standings:
            document["published_at"] = None
    document["published_classes"] = published_classes
    document["published_standings"] = published_standings
    saved = store.save_championship(document)
    return saved


def _published_snapshot_language(snapshot: Any) -> str:
    """Detect the UI language used by an existing published snapshot."""
    rules = snapshot.get("rules") if isinstance(snapshot, dict) else None
    if isinstance(rules, dict):
        rank_label = str(rules.get("rankLabel") or "")
        if rank_label in ("Final Event standings", "Final Event points"):
            return "en"
        points_text = str(rules.get("pointsText") or "")
        if points_text.startswith(("Final Event standings position points",
                                   "Sum of Event final points")):
            return "en"
    return "id"


def refresh_published_standings(store, championship_id: Optional[str] = None,
                                *, language: Optional[str] = None) -> int:
    """Recompute already-published snapshots when linked Events change.

    Explicit publication state is preserved even when archiving removes every
    linked Event or restoring brings one back.  Draft Championships are never
    touched.  When ``language`` is omitted, an existing snapshot keeps the
    language it was published in.  Returns the number of documents saved.
    """
    if championship_id:
        document = store.championship(str(championship_id))
        documents = [document] if document else []
    else:
        documents = store.championships(1000)
    if not documents:
        return 0
    all_events = store.events(2000, archived=None)
    refreshed = 0
    for document in documents:
        standings = document.get("published_standings")
        if not isinstance(standings, dict) or not standings:
            continue
        classes_by_id = {str(item.get("id")): item
                         for item in (document.get("classes") or [])
                         if isinstance(item, dict)}
        events = linked_events(document, all_events, official_only=True)
        new_standings = {}
        changed = False
        now = time.time()
        for class_key, old_snapshot in standings.items():
            class_id = str(class_key)
            class_item = classes_by_id.get(class_id)
            if class_item is None:
                continue
            snapshot_language = (
                "en" if str(language or "").strip().lower().startswith("en")
                else "id") if language else _published_snapshot_language(
                    old_snapshot)
            try:
                model = build_class_standings(document, class_item, events,
                                              store=store,
                                              language=snapshot_language)
            except Exception:
                if isinstance(old_snapshot, dict):
                    new_standings[class_id] = copy.deepcopy(old_snapshot)
                continue
            if isinstance(old_snapshot, dict):
                model["published_at"] = (
                    old_snapshot.get("published_at")
                    or document.get("published_at") or now)
                model["revision"] = int(old_snapshot.get("revision")
                                        or document.get("revision") or 0)
                if model == old_snapshot:
                    new_standings[class_id] = copy.deepcopy(old_snapshot)
                    continue
            changed = True
            model["revision"] = int(document.get("revision") or 0) + 1
            model["published_at"] = (
                (old_snapshot.get("published_at")
                 if isinstance(old_snapshot, dict) else None)
                or document.get("published_at") or now)
            new_standings[class_id] = model
        if not changed:
            continue
        updated = copy.deepcopy(document)
        updated["published_standings"] = new_standings
        updated["published_classes"] = {cid: True for cid in new_standings}
        updated["published_at"] = document.get("published_at") or now
        store.save_championship(updated)
        refreshed += 1
    return refreshed


def public_championship_document(document: dict) -> dict:
    """Website-safe projection: opaque driver tokens, no account ids.

    The input document is never mutated.  Profile enrichment happens in the
    website database function before internal ids are stripped there.
    """
    if not isinstance(document, dict):
        return {}
    published_standings = document.get("published_standings")
    if not isinstance(published_standings, dict):
        published_standings = {}
    published_classes = document.get("published_classes")
    if not isinstance(published_classes, dict):
        published_classes = {}
    classes = []
    clean_standings = {}
    for class_item in document.get("classes") or []:
        if not isinstance(class_item, dict):
            continue
        class_id = str(class_item.get("id") or "")
        if class_id in published_classes and not published_classes.get(class_id):
            continue
        snapshot = published_standings.get(class_id)
        if not isinstance(snapshot, dict):
            continue
        cleaned = copy.deepcopy(snapshot)
        tokens = {}

        def token_for(value):
            identity = str(value or "")
            if not identity:
                return ""
            if identity not in tokens:
                tokens[identity] = "driver-" + str(len(tokens) + 1)
            return tokens[identity]

        def scrub(row):
            if not isinstance(row, dict):
                return
            raw = (row.get("identity_key") or row.get("entry_id")
                   or row.get("driver_key") or "")
            token = token_for(raw)
            row.pop("identity_key", None)
            row.pop("driver_key", None)
            row.pop("account_id", None)
            row.pop("member_id", None)
            if token:
                row["entry_id"] = token

        for row in cleaned.get("matrix") or []:
            if not isinstance(row, dict):
                continue
            scrub(row)
            for round_row in row.get("rounds") or []:
                scrub(round_row)
        for group in cleaned.get("groups") or []:
            if not isinstance(group, dict):
                continue
            for row in group.get("rows") or []:
                scrub(row)
            for stage in group.get("stages") or []:
                if not isinstance(stage, dict):
                    continue
                for row in stage.get("results") or []:
                    scrub(row)
        clean_standings[class_id] = cleaned
        classes.append(copy.deepcopy(class_item))
    return {
        "id": document.get("id"),
        "club_id": document.get("club_id"),
        "name": document.get("name"),
        "flyer_url": document.get("flyer_url"),
        "status": "published" if clean_standings else "draft",
        "published_at": document.get("published_at"),
        "classes": classes,
        "published_classes": list(clean_standings),
        "published_standings": clean_standings,
        "revision": int(document.get("revision") or 0),
        "updated_at": document.get("updated_at"),
    }
