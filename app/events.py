"""Format, group, stage and scoring rules for YurLaps Events.

The module is intentionally free of SQLite and HTTP imports so the same rules
can be tested quickly and mirrored by the website.  Event results are *not*
Quick Race history; callers persist them in the event tables.
"""
from __future__ import annotations

import copy
import datetime
import math
import random
import statistics
import time
import uuid
from typing import Any, Optional

from .race_config import RANK_ALIASES, RANK_MIN_LAPS
from .race_results import SYNTHETIC_SOURCES

PHASE_KINDS = ("qualifying", "final")
ACTIVE_PHASE_KINDS = PHASE_KINDS
LEGACY_HEAT_MESSAGE = (
    "Format lama dengan heat / 2h-final tidak didukung lagi. "
    "Event hanya mengenal fase Kualifikasi dan Final.")
EVENT_STATUSES = ("draft", "registration", "registration_closed", "scheduled",
                  "paused", "running", "completed")
ENTRY_STATUSES = ("registered", "approved", "checked_in", "withdrawn",
                  "rejected")
INACTIVE_ENTRY_STATUSES = ("withdrawn", "rejected")
SAVED_STAGE_STATUSES = ("saved", "locked", "published")
PHASE_PREFIX = {"qualifying": "Q", "final": "F"}
CLASSIFICATION_MODES = ("points_drop", "best_result")
LEGACY_CLASSIFICATION_MODES = {"best_lap": "best", "best_round": "result"}
CLASSIFICATION_LABELS = {
    "points_drop": "Poin + drop terburuk",
    "best_result": "1 hasil terbaik",
}
TIEBREAK_OPTIONS = {
    "qualifying": ["points", "second_points", "third_points",
                   "best_round_time", "second_round_time", "best_lap",
                   "second_best_lap", "third_best_lap", "seed"],
    "final": ["best_finish", "best_finish_time", "second_finish_time",
              "wins", "best_lap", "second_best_lap", "seed"],
}
TIEBREAK_MIN_RESULTS = {
    "points": 1, "second_points": 2, "third_points": 3,
    "best_round_time": 1, "second_round_time": 2,
    "best_finish": 1, "best_finish_time": 1, "second_finish_time": 2,
    "wins": 1, "seed": 1,
    "best_lap": 1, "second_best_lap": 2, "third_best_lap": 3,
}
GROUP_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
RANK_LABELS = {
    "result": ("Hasil sesi", "Session result"),
    "best": ("Lap tercepat", "Fastest lap"),
    "top3": ("Rata-rata 3 lap terbaik", "Average of best 3 laps"),
    "top5": ("Rata-rata 5 lap terbaik", "Average of best 5 laps"),
    "consecutive3": ("3 lap berurutan tercepat", "Fastest 3 consecutive laps"),
    "consecutive5": ("5 lap berurutan tercepat", "Fastest 5 consecutive laps"),
}


def rank_label(rank: str, english: bool = False) -> str:
    pair = RANK_LABELS.get(str(rank or "result"), ("Hasil sesi", "Session result"))
    return pair[1] if english else pair[0]

POINTS_MODES = ("none", "position", "tq")
POINTS_DIRECTIONS = ("high", "low")
PENALTY_MODES = ("penalty", "last")
GROUP_MODES = ("auto", "manual")
GROUP_DISTRIBUTIONS = ("snake", "block", "random")
GROUP_SIZING = ("fill", "even")
POINTS_BASIS = ("round", "group")
RESEED_MODES = ("none", "second", "all")
RESEED_SCOPES = ("round", "group")
ROUND_SEED_FORMATS = ("snake", "block", "random")
GROUP_SEED_FORMATS = ("rank", "reverse", "random")
SEED_MODES = ("registration", "random", "manual", "best_n", "standings")
ADVANCE_MODES = ("all", "rank", "top_n", "top_n_plus_fastest", "manual")
BUMP_GRID_MODES = ("rear",)
STAGE_STATUSES = ("planned", "ready", "active", "live", "review", "saved",
                  "locked", "published")
DEFAULT_POINTS = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10]


def ifmar_points(winner: int = 0) -> list:
    """IFMAR position table: winner 0 or 1, then one point per position.

    With ``winner=0`` the table is 0, 2, 3, 4, ... because IFMAR skips one
    point between first and second.  With ``winner=1`` it is 1, 2, 3, ...
    """
    table = [int(winner)]
    table.extend(range(2, 201))
    return table


IFMAR_Q_POINTS = ifmar_points(0)
IFMAR_FINAL_POINTS = ifmar_points(0)

# IFMAR Electric Track: qualifying ties use the counted round scores first,
# then the laps/time of the best scoring round. Final ties use the best finish
# and the laps/time from that finish.
DEFAULT_TIEBREAK = {
    "qualifying": ["points", "second_points", "third_points",
                   "best_round_time", "second_round_time", "best_lap",
                   "second_best_lap", "third_best_lap", "seed"],
    "final": ["best_finish", "best_finish_time", "second_finish_time",
              "wins", "seed"],
}
TIEBREAK_LABELS = {
    "points": "Poin ronde terbaik",
    "second_points": "Poin ronde terbaik kedua",
    "third_points": "Poin ronde terbaik ketiga",
    "best_round_time": "Lap/waktu ronde terbaik",
    "second_round_time": "Lap/waktu ronde terbaik kedua",
    "best_finish": "Posisi finis terbaik",
    "best_finish_time": "Lap/waktu finis terbaik",
    "second_finish_time": "Lap/waktu finis terbaik kedua",
    "wins": "Jumlah kemenangan",
    "seed": "Urutan kualifikasi",
    "best_lap": "Lap tercepat",
    "second_best_lap": "Lap tercepat kedua",
    "third_best_lap": "Lap tercepat ketiga",
}


class EventError(ValueError):
    """An Event rule was violated; the message is safe for the operator."""


class EventValidationError(EventError):
    """A format or group layout cannot be used yet."""


def _copy(value):
    return copy.deepcopy(value)


def event_results_final(event: dict) -> bool:
    """A published snapshot or an automatic final result is immutable."""
    return (bool(event.get("published_at"))
            or str(event.get("results_state") or "") == "final")


def event_read_only(event: dict) -> bool:
    """Final Event documents and archived Events cannot be edited."""
    return event_results_final(event) or bool(event.get("archived_at"))


def _text(value, label, *, maxlen=120):
    text = str(value or "").strip()
    if len(text) > maxlen:
        raise EventError(f"{label} maksimal {maxlen} karakter")
    return text


def _bool(value, label="Pilihan"):
    if value in (True, 1, "1", "true", "on"):
        return True
    if value in (False, 0, "0", "false", "off", None):
        return False
    raise EventError(f"{label} harus true atau false")


def _int(value, label, low, high):
    try:
        number = float(value)
        integer = int(number)
        if number != integer or not low <= integer <= high:
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise EventError(f"{label} harus bilangan bulat {low} sampai {high}")
    return integer


def _points_direction(table) -> Optional[str]:
    """Infer the winning direction from a custom position table.

    A table that grows with position (``10, 15, 20``) is low point: the
    smallest total wins.  A table that shrinks (``100, 90, 80``) is high
    point: the largest total wins.  Ties are allowed, but the table must move
    in exactly one direction; mixed or constant tables are ambiguous and
    rejected before they can produce a nonsensical classification.
    """
    numbers = [float(value) for value in (table or [])]
    if not numbers:
        return None
    rises = any(later > earlier for earlier, later in zip(numbers, numbers[1:]))
    falls = any(later < earlier for earlier, later in zip(numbers, numbers[1:]))
    if rises and falls:
        raise EventError("Tabel poin harus berurutan naik (poin kecil menang) "
                         "atau turun (poin besar menang)")
    if not rises and not falls:
        raise EventError("Tabel poin tidak boleh semua sama karena arah juara "
                         "tidak jelas")
    return "low" if rises else "high"


def _points_table(value):
    if value in (None, ""):
        return []
    if not isinstance(value, (list, tuple)):
        raise EventError("Tabel poin harus daftar angka")
    if len(value) > 100:
        raise EventError("Tabel poin maksimal 100 posisi")
    table = []
    for index, item in enumerate(value, 1):
        try:
            number = float(item)
        except (TypeError, ValueError, OverflowError):
            raise EventError(f"Poin posisi {index} harus angka")
        if not math.isfinite(number) or number < 0:
            raise EventError(f"Poin posisi {index} tidak boleh negatif")
        table.append(int(number) if number == int(number) else round(number, 3))
    _points_direction(table)
    return table


def _default_phase(kind: str, index: int) -> dict:
    kind = kind.lower()
    if kind == "heat":
        raise EventError(LEGACY_HEAT_MESSAGE)
    if kind not in PHASE_KINDS:
        raise EventError("Jenis fase harus kualifikasi atau final")
    is_final = kind == "final"
    sessions = 3
    return {
        "id": kind,
        "name": {"qualifying": "Kualifikasi", "final": "Final"}[kind],
        "kind": kind,
        "enabled": True,
        "sessions": sessions,
        "target": "time",
        "value": 300 if not is_final else 480,
        "rank": "result",
        "start_mode": "grid" if is_final else "staggered",
        "cd": 5,
        "sound": True,
        "random_go": False,
        "stagger_mode": "manual",
        "stagger_gap_ms": 10000,
        "lap_finish_mode": "current_lap",
        "preset_id": None,
        "preset_name": "",
        "points": {
            "winner": 0,
            "basis": "round",
            "table": [],
            "dnq_mode": "last",
            "dnq_points": None,
        },
        "groups": {
            "mode": "auto",
            "min": 4,
            "max": 10 if is_final else 8,
            "count": None,
            "distribution": "block" if is_final else "snake",
            "sizing": "fill",
            "reseed": "all" if kind == "qualifying" else "none",
            "reseed_scope": "round",
            "reseed_format": "snake" if kind == "qualifying" else "rank",
        },
        "seed": {
            "mode": "registration" if not is_final else "standings",
            "best_of": None,
            "include_dropped": False,
            "tiebreak": _copy(DEFAULT_TIEBREAK[kind]),
        },
        "drop": {
            "worst": 1 if sessions > 1 else 0,
        },
        "classification": {
            "mode": "points_drop",
        },
        "advance": None if is_final else {"mode": "rank"},
    }


def _default_3q3f() -> dict:
    qualifying = _default_phase("qualifying", 0)
    final = _default_phase("final", 1)
    final["groups"]["count"] = None
    return {
        "id": "3q3f",
        "name": "3 Kualifikasi + 3 Final",
        "version": 2,
        "phases": [qualifying, final],
    }


def _default_bump_up() -> dict:
    """IFMAR qualifying plus one-leg bump-up finals.

    The top ``bump`` drivers of a lower final move to the next final and start
    at the rear.  The format is a first-class template, not a hidden switch.
    """
    qualifying = _default_phase("qualifying", 0)
    qualifying.update({
        "id": "qualifying",
        "name": "Kualifikasi",
        "sessions": 3,
        "target": "time",
        "value": 300,
        "rank": "result",
        "start_mode": "staggered",
    })
    qualifying["seed"] = {
        "mode": "registration",
        "best_of": None,
        "include_dropped": False,
        "tiebreak": _copy(DEFAULT_TIEBREAK["qualifying"]),
    }
    qualifying["drop"] = {"worst": 1 if qualifying["sessions"] > 1 else 0}
    qualifying["advance"] = {"mode": "rank"}
    qualifying["groups"].update({"mode": "auto", "min": 2, "max": 10,
                                 "count": None, "distribution": "snake",
                                 "reseed": "all", "reseed_scope": "round",
                                 "reseed_format": "snake"})
    final = _default_phase("final", 1)
    final.update({
        "id": "final",
        "name": "Final Bump-Up",
        "sessions": 1,
        "target": "time",
        "value": 480,
        "rank": "result",
        "start_mode": "grid",
    })
    final["groups"].update({"mode": "auto", "min": 2, "max": 10,
                            "count": None, "distribution": "block",
                            "reseed": "none", "reseed_scope": "group",
                            "reseed_format": "rank"})
    final["seed"] = {
        "mode": "standings",
        "best_of": None,
        "include_dropped": False,
        "tiebreak": _copy(DEFAULT_TIEBREAK["final"]),
    }
    final["drop"] = {"worst": 0}
    final["bump_up"] = {"enabled": True, "count": 2, "grid": "rear"}
    return {
        "id": "bump-up",
        "name": "IFMAR Bump-Up — 3Q + Final Bertingkat",
        "version": 3,
        "phases": [qualifying, final],
    }


def _default_ifmar() -> dict:
    """IFMAR Electric Track club defaults.

    Qualifying uses low points across all groups per round and discards the
    worst round. Finals use low points over three legs and discard the worst
    leg. Grids come from qualification and never bump or re-seed.
    """
    qualifying = _default_phase("qualifying", 0)
    qualifying.update({
        "id": "qualifying",
        "name": "Kualifikasi",
        "sessions": 3,
        "target": "time",
        "value": 300,
        "rank": "result",
        "start_mode": "staggered",
    })
    qualifying["seed"] = {
        "mode": "registration",
        "best_of": None,
        "include_dropped": False,
        "tiebreak": _copy(DEFAULT_TIEBREAK["qualifying"]),
    }
    qualifying["drop"] = {"worst": 1 if qualifying["sessions"] > 1 else 0}
    qualifying["advance"] = {"mode": "rank"}
    qualifying["groups"].update({"mode": "auto", "min": 2, "max": 10,
                                 "count": None, "distribution": "snake",
                                 "reseed": "all", "reseed_scope": "round",
                                 "reseed_format": "snake"})
    final = _default_phase("final", 1)
    final.update({
        "id": "final",
        "name": "Final",
        "sessions": 3,
        "target": "time",
        "value": 480,
        "rank": "result",
        "start_mode": "grid",
    })
    final["groups"].update({"mode": "auto", "min": 2, "max": 10,
                            "count": None, "distribution": "block",
                            "reseed": "none", "reseed_scope": "group",
                            "reseed_format": "rank"})
    final["seed"] = {
        "mode": "standings",
        "best_of": None,
        "include_dropped": False,
        "tiebreak": _copy(DEFAULT_TIEBREAK["final"]),
    }
    final["drop"] = {"worst": 1 if final["sessions"] > 1 else 0}
    return {
        "id": "ifmar",
        "name": "IFMAR Electric — 3Q + 3 Final",
        "version": 2,
        "phases": [qualifying, final],
    }


DEFAULT_FORMATS = {
    "3q3f": _default_3q3f,
    "ifmar": _default_ifmar,
    "bump-up": _default_bump_up,
}


def default_formats() -> dict:
    return {key: normalize_format(factory())
            for key, factory in DEFAULT_FORMATS.items()}


def default_format(key: str = "3q3f") -> dict:
    key = str(key or "3q3f").lower()
    if key == "2h-final":
        raise EventError(LEGACY_HEAT_MESSAGE)
    if key not in DEFAULT_FORMATS:
        raise EventError("Format default tidak dikenal")
    return normalize_format(DEFAULT_FORMATS[key]())


def _normalize_phase(raw: dict, index: int) -> dict:
    if not isinstance(raw, dict):
        raise EventError("Fase harus berupa objek")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind == "heat":
        raise EventError(LEGACY_HEAT_MESSAGE)
    if kind not in PHASE_KINDS:
        raise EventError("Jenis fase harus kualifikasi atau final")
    base = _default_phase(kind, index)
    phase = _copy(base)
    phase["id"] = _text(raw.get("id") or kind, "ID fase", maxlen=40)
    phase["name"] = _text(raw.get("name") or base["name"], "Nama fase", maxlen=80)
    phase["enabled"] = _bool(raw.get("enabled", True), "Aktif fase")
    phase["sessions"] = _int(raw.get("sessions", base["sessions"]),
                             "Jumlah sesi", 1, 20)
    target = str(raw.get("target") or base["target"]).lower()
    if target not in ("time", "laps"):
        raise EventError("Target fase harus waktu atau lap")
    phase["target"] = target
    phase["value"] = _int(raw.get("value", base["value"]),
                          "Nilai target", 1, 86400)
    rank = str(raw.get("rank") or base["rank"]).lower()
    rank = RANK_ALIASES.get(rank, rank)
    if rank not in RANK_MIN_LAPS:
        raise EventError("Ranking fase tidak dikenal")
    phase["rank"] = rank
    for key in ("start_mode", "stagger_mode"):
        phase[key] = str(raw.get(key) or base.get(key) or "").lower()
    if phase["start_mode"] not in ("grid", "staggered"):
        raise EventError("Start harus grid atau staggered")
    if phase["stagger_mode"] not in ("manual", "auto"):
        raise EventError("Pemicu start staggered harus manual atau otomatis")
    phase["cd"] = _int(raw.get("cd", base.get("cd", 5)), "Countdown", 5, 15)
    phase["sound"] = _bool(raw.get("sound", base.get("sound", True)), "Suara")
    phase["random_go"] = _bool(raw.get("random_go", base.get("random_go", False)),
                               "Random GO")
    phase["stagger_gap_ms"] = _int(raw.get("stagger_gap_ms",
                                           base.get("stagger_gap_ms", 10000)),
                                   "Jeda staggered (ms)", 1000, 600000)
    finish_mode = str(raw.get("lap_finish_mode")
                      or base.get("lap_finish_mode") or "current_lap")
    if finish_mode not in ("current_lap", "all_laps"):
        raise EventError("Mode finish lap tidak dikenal")
    phase["lap_finish_mode"] = finish_mode
    phase["preset_id"] = (_text(raw.get("preset_id"), "ID preset", maxlen=80)
                          or None)
    phase["preset_name"] = _text(raw.get("preset_name"), "Nama preset", maxlen=100)
    phase.pop("practice", None)

    points_raw = raw.get("points") or {}
    if not isinstance(points_raw, dict):
        raise EventError("Pengaturan poin fase harus objek")
    winner_raw = points_raw.get("winner", base["points"].get("winner", 0))
    winner = _int(winner_raw, "Poin juara", 0, 1)
    basis = str(points_raw.get("basis",
                               base["points"].get("basis", "round")) or "round").lower()
    if basis not in POINTS_BASIS:
        raise EventError("Basis poin harus round atau group")
    # Finals always score every group separately: each group winner earns
    # winner points and only drivers inside that group are compared.
    if kind != "qualifying":
        basis = "group"
    table = _points_table(points_raw.get("table", base["points"].get("table")))
    dnq_mode = str(points_raw.get("dnq_mode",
                                  base["points"].get("dnq_mode", "last"))
                   or "last").lower()
    if dnq_mode not in PENALTY_MODES:
        raise EventError("Mode DNQ harus last atau penalty")
    dnq_points = points_raw.get("dnq_points", base["points"].get("dnq_points"))
    if dnq_points in (None, ""):
        dnq_points = None
    else:
        try:
            number = float(dnq_points)
        except (TypeError, ValueError, OverflowError):
            raise EventError("Poin DNQ harus angka")
        if not math.isfinite(number) or number < 0:
            raise EventError("Poin DNQ tidak boleh negatif")
        dnq_points = int(number) if number == int(number) else round(number, 3)
    phase["points"] = {"winner": winner, "basis": basis, "table": table,
                       "dnq_mode": dnq_mode, "dnq_points": dnq_points}

    classification_raw = raw.get("classification") or {}
    if not isinstance(classification_raw, dict):
        raise EventError("Pengaturan klasifikasi harus objek")
    classification_mode = str(classification_raw.get(
        "mode", "points_drop") or "points_drop").lower()
    if classification_mode in LEGACY_CLASSIFICATION_MODES:
        # Old Events store best_lap/best_round.  Keep their old meaning by
        # translating them to the generic best-result mode plus the matching
        # phase rank; new documents only expose "1 hasil terbaik".
        phase["rank"] = LEGACY_CLASSIFICATION_MODES[classification_mode]
        classification_mode = "best_result"
    if classification_mode not in CLASSIFICATION_MODES:
        raise EventError("Mode klasifikasi tidak dikenal")
    # Only qualification has a selectable classification mode. Finals always
    # use points with drop.
    if kind != "qualifying":
        classification_mode = "points_drop"
    phase["classification"] = {"mode": classification_mode}

    groups_raw = raw.get("groups") or {}
    if not isinstance(groups_raw, dict):
        raise EventError("Pengaturan grup harus objek")
    min_size = _int(groups_raw.get("min", base["groups"]["min"]),
                    "Minimum driver", 1, 100)
    max_size = _int(groups_raw.get("max", base["groups"]["max"]),
                    "Maksimum driver", 1, 100)
    if min_size > max_size:
        raise EventError("Minimum driver tidak boleh lebih besar dari maksimum")
    mode = str(groups_raw.get("mode", base["groups"]["mode"])).lower()
    if mode not in GROUP_MODES:
        raise EventError("Mode grup harus auto atau manual")
    count_raw = groups_raw.get("count", base["groups"]["count"])
    group_count = None
    if count_raw not in (None, ""):
        group_count = _int(count_raw, "Jumlah grup", 1, 26)
    distribution = str(groups_raw.get("distribution",
                                       base["groups"]["distribution"])).lower()
    if distribution == "rank":
        distribution = "block"
    if distribution not in GROUP_DISTRIBUTIONS:
        raise EventError("Distribusi grup tidak dikenal")
    if kind == "final":
        # The final is always a rank block taken from qualification.  There is
        # no random draw, no re-seed between legs, and no fill/even choice:
        # the top group is filled first.
        distribution = "block"
    sizing_raw = groups_raw.get("sizing")
    if sizing_raw in (None, ""):
        sizing = "fill"
    else:
        sizing = str(sizing_raw).lower()
        if sizing not in GROUP_SIZING:
            raise EventError("Pembagian grup harus fill atau even")
    if kind == "final":
        sizing = "fill"
    reseed = str(groups_raw.get("reseed", base["groups"].get("reseed", "none"))).lower()
    if reseed not in RESEED_MODES:
        raise EventError("Re-seed harus none, second, atau all")
    reseed_scope = str(groups_raw.get("reseed_scope",
                                      base["groups"].get("reseed_scope", "round"))).lower()
    if kind == "final":
        # Final legs never re-seed.  Keep the stored scope/format consistent
        # so read-only fields and old clients see one canonical shape.
        reseed = "none"
        reseed_scope = "group"
    if reseed_scope not in RESEED_SCOPES:
        raise EventError("Cakupan re-seed harus round atau group")
    reseed_format = str(groups_raw.get("reseed_format",
                                       base["groups"].get("reseed_format",
                                                          "snake"))).lower()
    allowed_formats = (GROUP_SEED_FORMATS if reseed_scope == "group"
                       else ROUND_SEED_FORMATS)
    if kind == "final":
        reseed_format = "rank"
    if reseed_format == "rank" and reseed_scope == "round":
        reseed_format = "block"
    if reseed_format not in allowed_formats:
        raise EventError("Format re-seed tidak sesuai cakupan")
    phase["groups"] = {"mode": mode, "min": min_size, "max": max_size,
                       "count": group_count, "distribution": distribution,
                       "sizing": sizing,
                       "reseed": reseed, "reseed_scope": reseed_scope,
                       "reseed_format": reseed_format}

    if kind == "final":
        bump_raw = raw.get("bump_up") or {}
        if not isinstance(bump_raw, dict):
            raise EventError("Pengaturan bump-up harus objek")
        bump_enabled = _bool(bump_raw.get("enabled", False), "Bump-up")
        bump_count = _int(bump_raw.get("count", 2), "Jumlah bump", 1, 100)
        bump_grid = str(bump_raw.get("grid") or "rear").lower()
        if bump_grid not in BUMP_GRID_MODES:
            raise EventError("Posisi start bump harus rear")
        if bump_enabled:
            if phase["sessions"] != 1:
                raise EventError(
                    "Bump-up saat ini hanya mendukung 1 leg per final")
            if bump_count >= max_size:
                raise EventError(
                    "Jumlah bump harus lebih kecil dari max driver per final")
            # Bump-up is a rank block from qualification, with one final per
            # tier.  Keep the stored shape canonical for old clients.
            distribution = "block"
            reseed = "none"
            reseed_scope = "group"
            reseed_format = "rank"
            phase["groups"].update({
                "distribution": distribution,
                "reseed": reseed,
                "reseed_scope": reseed_scope,
                "reseed_format": reseed_format,
            })
        phase["bump_up"] = {
            "enabled": bump_enabled,
            "count": bump_count,
            "grid": bump_grid,
        }

    seed_raw = raw.get("seed") or {}
    if not isinstance(seed_raw, dict):
        raise EventError("Pengaturan seeding harus objek")
    seed_mode = str(seed_raw.get("mode", base["seed"]["mode"])).lower()
    if seed_mode not in SEED_MODES:
        raise EventError("Mode seeding tidak dikenal")
    if kind == "final":
        # Final grids always come from the completed qualification, never
        # from registration, a manual draw, or a re-seed.
        seed_mode = "standings"
    best_of_raw = seed_raw.get("best_of", base["seed"]["best_of"])
    best_of = None
    if best_of_raw not in (None, ""):
        best_of = _int(best_of_raw, "Jumlah sesi terbaik", 1, phase["sessions"])
    if seed_mode == "best_n" and best_of is None:
        best_of = min(2, phase["sessions"])
    include_dropped = _bool(
        seed_raw.get("include_dropped",
                     base["seed"].get("include_dropped", False)),
        "Tie-breaker memakai hasil drop")
    tiebreak = seed_raw.get("tiebreak") or base["seed"]["tiebreak"]
    if isinstance(tiebreak, str):
        tiebreak = [tiebreak]
    if not isinstance(tiebreak, (list, tuple)) or not tiebreak:
        raise EventError("Tie-breaker seeding wajib diisi")
    # Keep the list unique while preserving the operator's order.  Known keys
    # are filtered once drop/classification are parsed so criteria that need
    # more results than the phase can provide are rejected automatically.
    tiebreak = list(dict.fromkeys(str(item) for item in tiebreak))
    phase["seed"] = {"mode": seed_mode, "best_of": best_of,
                     "include_dropped": include_dropped,
                     "tiebreak": tiebreak}

    drop_raw = raw.get("drop") or {}
    if not isinstance(drop_raw, dict):
        raise EventError("Pengaturan drop harus objek")
    max_drop = max(0, phase["sessions"] - 1)
    worst = _int(drop_raw.get("worst", min(base["drop"]["worst"], max_drop)),
                 "Drop terburuk", 0, max_drop)
    if phase["sessions"] > 0 and worst >= phase["sessions"]:
        raise EventError("Drop worst tidak boleh sama atau lebih besar dari jumlah sesi")
    # Every result can be the discarded worst round; the legacy per-status
    # drop flags are no longer exposed.
    phase["drop"] = {"worst": worst}
    include_dropped = bool(include_dropped and worst > 0
                           and classification_mode == "points_drop")
    phase["seed"]["include_dropped"] = include_dropped
    pool = tiebreak_pool_size(phase)
    allowed = [item for item in tiebreak
               if item in TIEBREAK_OPTIONS.get(kind, ())
               and TIEBREAK_MIN_RESULTS.get(item, 1) <= pool]
    if not allowed:
        # Drop invalid saved/default criteria.  If nothing remains, fall back
        # to the first valid default so the table still has a deterministic
        # order; "seed" is always available.
        allowed = [item for item in base["seed"]["tiebreak"]
                   if item in TIEBREAK_OPTIONS.get(kind, ())
                   and TIEBREAK_MIN_RESULTS.get(item, 1) <= pool]
        allowed = allowed or ["seed"]
    phase["seed"]["tiebreak"] = list(dict.fromkeys(allowed))
    if target == "laps" and phase["value"] < RANK_MIN_LAPS.get(rank, 1):
        raise EventError(
            f"Target {phase['value']} lap tidak cukup untuk ranking yang dipilih "
            f"(butuh minimal {RANK_MIN_LAPS[rank]} lap)")

    advance_raw = raw.get("advance")
    if kind == "final":
        phase["advance"] = None
    elif kind == "qualifying":
        # Every qualification entrant goes to the final.  Top N / fastest
        # loser cuts are no longer part of the Event contract.
        phase["advance"] = {"mode": "rank"}
    elif advance_raw in (None, ""):
        phase["advance"] = _copy(base["advance"])
    else:
        if not isinstance(advance_raw, dict):
            raise EventError("Advancement harus objek")
        advance_mode = str(advance_raw.get("mode") or "rank").lower()
        if advance_mode not in ADVANCE_MODES:
            raise EventError("Mode advancement tidak dikenal")
        top_n = _int(advance_raw.get("top_n", 1), "Top N", 1, 100)
        fastest = _int(advance_raw.get("fastest", 0), "Fastest loser", 0, 100)
        phase["advance"] = {"mode": advance_mode, "top_n": top_n,
                            "fastest": fastest}
    return phase


def normalize_format(data: Any = None) -> dict:
    """Return a validated, fully populated format.

    Strings select a built-in template.  A dict is copied and normalized; the
    caller's object is never mutated.
    """
    if data in (None, ""):
        data = "ifmar"
    if isinstance(data, str):
        if str(data).strip().lower() == "2h-final":
            raise EventError(LEGACY_HEAT_MESSAGE)
        data = default_format(data)
    if not isinstance(data, dict):
        raise EventError("Format harus objek atau nama template")
    if str(data.get("id") or "").strip().lower() == "2h-final":
        raise EventError(LEGACY_HEAT_MESSAGE)
    if any(isinstance(phase, dict)
           and str(phase.get("kind") or "").strip().lower() == "heat"
           for phase in (data.get("phases") or [])):
        raise EventError(LEGACY_HEAT_MESSAGE)
    raw = _copy(data)
    name = _text(raw.get("name") or "Format Lomba", "Nama format", maxlen=100)
    phases_raw = raw.get("phases")
    if not isinstance(phases_raw, list) or not phases_raw:
        raise EventError("Format harus memiliki minimal satu fase")
    phases = []
    seen = set()
    seen_ids = set()
    for index, phase_raw in enumerate(phases_raw):
        phase = _normalize_phase(phase_raw, index)
        if not phase["enabled"]:
            continue
        if phase["kind"] in seen:
            raise EventError("Setiap jenis fase hanya boleh muncul sekali")
        if phase["id"] in seen_ids:
            raise EventError("ID fase tidak boleh ganda")
        seen.add(phase["kind"])
        seen_ids.add(phase["id"])
        phases.append(phase)
    if not phases:
        raise EventError("Format harus memiliki minimal satu fase aktif")
    if "final" in seen and phases[-1]["kind"] != "final":
        raise EventError("Final harus menjadi fase terakhir")
    if any(phase["kind"] == "final" for phase in phases[:-1]):
        raise EventError("Final harus menjadi fase terakhir")
    return {
        "id": _text(raw.get("id") or "custom", "ID format", maxlen=60),
        "name": name,
        "version": _int(raw.get("version", 1), "Versi format", 1, 100000),
        "phases": phases,
    }


def _classification_mode(phase: dict) -> str:
    """Return the effective classification mode for a Phase."""
    if not isinstance(phase, dict) or str(phase.get("kind") or "") != "qualifying":
        return "points_drop"
    mode = str((phase.get("classification") or {}).get("mode") or "points_drop")
    return mode if mode in CLASSIFICATION_MODES else "points_drop"


def tiebreak_pool_size(phase: dict, include_dropped: Optional[bool] = None) -> int:
    """How many round results can feed a tie-breaker in this phase.

    ``best_result`` never drops results.  A points phase uses the counted
    rounds by default, or all configured rounds when the operator opts into
    using dropped results for tie-breaks.
    """
    sessions = max(1, int(phase.get("sessions") or 1))
    seed = phase.get("seed") or {}
    if include_dropped is None:
        include_dropped = bool(seed.get("include_dropped"))
    if _classification_mode(phase) == "best_result":
        return sessions
    if include_dropped:
        return sessions
    drop = int((phase.get("drop") or {}).get("worst") or 0)
    drop = min(max(0, drop), max(0, sessions - 1))
    return max(1, sessions - drop)


def tiebreak_available(phase: dict, criterion: str,
                       include_dropped: Optional[bool] = None) -> bool:
    kind = str(phase.get("kind") or "qualifying")
    if criterion not in TIEBREAK_OPTIONS.get(kind, ()):
        return False
    needed = TIEBREAK_MIN_RESULTS.get(criterion, 1)
    return needed <= tiebreak_pool_size(phase, include_dropped)


def effective_tiebreak(phase: dict) -> list:
    """Configured tie-breakers filtered to the currently available ones."""
    seed = phase.get("seed") or {}
    configured = seed.get("tiebreak")
    if not configured:
        configured = DEFAULT_TIEBREAK.get(str(phase.get("kind") or ""), [])
    result = [str(key) for key in configured
              if tiebreak_available(phase, str(key))]
    return list(dict.fromkeys(result))


def format_summary(data: Any, language: str = "id") -> str:
    format_data = normalize_format(data)
    english = str(language or "").lower().startswith("en")
    parts = []
    for phase in format_data["phases"]:
        mode = _classification_mode(phase)
        sessions = int(phase["sessions"])
        if phase["kind"] == "qualifying":
            if english:
                label = (f"{sessions} qualifying "
                         + ("round" if sessions == 1 else "rounds"))
                if mode == "best_result":
                    label += f" (best result · {rank_label(phase['rank'], True)})"
            else:
                label = f"{sessions} ronde kualifikasi"
                if mode == "best_result":
                    label += f" (1 hasil terbaik · {rank_label(phase['rank'])})"
        else:
            if english:
                label = (f"{sessions} final "
                         + ("leg" if sessions == 1 else "legs"))
                if bump_up_enabled(phase):
                    label += (f", bump "
                              f"{int((phase.get('bump_up') or {}).get('count') or 0)}")
                elif phase["groups"]["count"]:
                    count = int(phase["groups"]["count"])
                    label += f" ({count} group" + ("" if count == 1 else "s") + ")"
            else:
                label = f"{sessions} leg final"
                if bump_up_enabled(phase):
                    label += f", bump {int((phase.get('bump_up') or {}).get('count') or 0)}"
                elif phase["groups"]["count"]:
                    label += f" ({phase['groups']['count']} grup)"
        if phase["drop"]["worst"] and mode == "points_drop":
            label += f", drop {phase['drop']['worst']}"
        parts.append(label)
    return " → ".join(parts)


def event_regulations(event: dict, language: str = "id") -> dict:
    """Plain-language regulation sheet generated from the Event format.

    The sheet is the operator-facing source of truth for race day: phase
    order, group limits, scoring, tie-breakers, bump-up and (when entrants
    already exist) the expected field layout per class.  Indonesian is the
    source language; English mode generates an English sheet while keeping
    Event, track, class, and entrant names untouched.
    """
    from .i18n import normalize_language, translate

    en = normalize_language(language) == "en"
    format_data = normalize_format(event.get("format"))
    phases = format_data["phases"]
    entries = _active_entries(event)
    classes = [klass for klass in (event.get("classes") or [])
               if str(klass.get("id") or "").strip()]
    track = event.get("track") or {}
    location = track.get("location") or {}
    place = ", ".join(item for item in (
        location.get("address"), location.get("city"),
        location.get("province")) if item)
    sections = []
    event_name = str(event.get("name") or "Event")
    format_name = (translate(str(format_data["name"]), "en") if en
                   else format_data["name"])

    overview = [
        (f"Event name: {event_name}" if en
         else f"Nama Event: {event_name}"),
        (f"Date: {str(event.get('date') or 'not set')}" if en
         else f"Tanggal: {str(event.get('date') or 'belum ditentukan')}"),
        (f"Track: {str(track.get('name') or 'not selected')}" if en
         else f"Track: {str(track.get('name') or 'belum dipilih')}")
        + (f" — {place}" if place else ""),
        f"Format: {format_name}",
    ]
    if classes:
        overview.append(("Classes: " if en else "Kelas: ") + ", ".join(
            str(klass.get("name") or klass.get("id")) for klass in classes))
    sections.append({
        "title": "Event summary" if en else "Ringkasan Event",
        "lines": overview,
    })

    format_lines = []
    for phase in phases:
        sessions = int(phase["sessions"])
        phase_name = str(phase.get("name") or "")
        if en:
            phase_name = translate(phase_name, "en")
        if phase["kind"] == "qualifying":
            if en:
                label = (f"{phase_name}: {sessions} qualifying "
                         + ("round" if sessions == 1 else "rounds"))
            else:
                label = f"{phase_name}: {sessions} ronde kualifikasi"
        else:
            if en:
                label = (f"{phase_name}: {sessions} final "
                         + ("leg" if sessions == 1 else "legs"))
            else:
                label = f"{phase_name}: {sessions} leg final"
        format_lines.append(label + ".")
        mode = _classification_mode(phase)
        if phase["kind"] == "qualifying" and mode == "best_result":
            rank_text = rank_label(phase.get("rank"), en)
            if en:
                format_lines.append(
                    f"  Qualifying classification: Best result — one best round "
                    f"per driver, ranked by {rank_text}; drops are not used.")
            else:
                format_lines.append(
                    f"  Klasifikasi kualifikasi: 1 hasil terbaik — satu ronde "
                    f"terbaik per pembalap, diurutkan dengan Peringkat "
                    f"{rank_text}; drop tidak dipakai.")
        drop = int(phase["drop"]["worst"] or 0)
        if phase["kind"] == "qualifying" and mode == "best_result":
            if en:
                format_lines.append(
                    "  Drop worst: ignored for best-result classification.")
            else:
                format_lines.append(
                    "  Drop worst: diabaikan untuk klasifikasi 1 hasil terbaik.")
        else:
            if en:
                format_lines.append(
                    f"  Drop worst: {drop} result"
                    + ("" if drop == 1 else "s") + "." if drop else
                    "  Drop worst: none; every result counts.")
            else:
                format_lines.append(
                    f"  Drop worst: {drop} hasil." if drop
                    else "  Drop worst: tidak ada; semua hasil dihitung.")
        groups = phase["groups"]
        if en:
            group_mode = {"auto": "automatic", "manual": "manual"}.get(
                str(groups["mode"]), str(groups["mode"]))
            format_lines.append(
                f"  Groups: {group_mode}, {groups['min']}–{groups['max']} "
                "drivers per group, "
                + ("balanced." if groups.get("sizing") == "even"
                   else "fill first groups."))
        else:
            format_lines.append(
                f"  Grup: {groups['mode']}, {groups['min']}–{groups['max']} "
                "driver per grup, "
                + ("bagi rata." if groups.get("sizing") == "even"
                   else "isi grup awal dulu."))
        if phase["kind"] == "qualifying":
            if en:
                reseed = {"none": "none", "second": "second round only",
                          "all": "every round"}.get(groups["reseed"],
                                                     str(groups["reseed"]))
                scope = ("per round" if groups["reseed_scope"] == "round"
                         else "inside the group")
            else:
                reseed = {"none": "tidak ada", "second": "hanya ronde kedua",
                          "all": "setiap ronde"}.get(groups["reseed"],
                                                     groups["reseed"])
                scope = ("per ronde" if groups["reseed_scope"] == "round"
                         else "di dalam grup")
            format_lines.append(f"  Re-seed: {reseed}, {scope}.")
            advance_cfg = phase.get("advance") or {}
            advance = str(advance_cfg.get("mode") or "all")
            if advance == "top_n":
                format_lines.append(
                    (f"  To the final: top {int(advance_cfg.get('top_n') or 1)}."
                     if en else
                     f"  Ke final: {int(advance_cfg.get('top_n') or 1)} teratas."))
            elif advance == "top_n_plus_fastest":
                format_lines.append(
                    "  To the final: top drivers per group plus the fastest "
                    "drivers not yet through." if en else
                    "  Ke final: top per grup ditambah pembalap tercepat "
                    "yang belum lolos.")
            elif advance == "manual":
                format_lines.append(
                    "  To the final: selected manually by the operator." if en
                    else "  Ke final: dipilih manual oleh operator.")
            else:
                format_lines.append(
                    "  To the final: all entrants." if en
                    else "  Ke final: semua peserta.")
        elif bump_up_enabled(phase):
            bump = int((phase.get("bump_up") or {}).get("count") or 0)
            format_lines.append(
                f"  Bump-up: top {bump} drivers advance to the final above, "
                "starting at the back." if en else
                f"  Bump-up: {bump} driver teratas naik ke final di atasnya, "
                "start di belakang.")
        else:
            format_lines.append(
                "  Final grid: qualification rank blocks, no re-seed." if en
                else "  Grid final: blok peringkat kualifikasi, tanpa re-seed.")
        points = phase.get("points") or {}
        if phase["kind"] == "qualifying" and mode != "points_drop":
            points_line = ("  Points: not used for best-result classification."
                           if en else
                           "  Poin: tidak dipakai untuk klasifikasi "
                           "1 hasil terbaik.")
        else:
            winner = str(points.get("winner", 0)) == "1"
            table = points.get("table") or []
            if table:
                shown = ", ".join(str(value) for value in table[:10])
                if len(table) > 10:
                    shown += ", ..."
                points_line = (("  Points: custom table " if en
                                else "  Poin: tabel kustom ") + shown + ".")
            else:
                points_line = (
                    ("  Points: " if en else "  Poin: ")
                    + ("1, 2, 3, ..." if winner else "0, 2, 3, ... (IFMAR)")
                    + ".")
            if (phase["kind"] == "final"
                    or (phase["kind"] == "qualifying"
                        and str(points.get("basis") or "round") == "group")):
                points_line += (" Each group is scored separately." if en
                                else " Setiap grup dinilai sendiri.")
            if points.get("dnq_mode") != "penalty":
                points_line += (" DNQ/DNS uses the last-position score." if en
                                else " DNQ/DNS memakai poin posisi terakhir.")
            else:
                count = int(points.get("dnq_points") or 0)
                points_line += (f" DNQ/DNS uses {count} points." if en
                                else f" DNQ/DNS memakai {count} poin.")
        format_lines.append(points_line)
        tiebreak = effective_tiebreak(phase)
        if tiebreak:
            labels = {
                "points": "Poin ronde terbaik" if not en else "Best round points",
                "second_points": "Poin ronde terbaik kedua" if not en else "Second-best round points",
                "third_points": "Poin ronde terbaik ketiga" if not en else "Third-best round points",
                "best_round_time": "Lap/waktu ronde terbaik" if not en else "Best round lap/time",
                "second_round_time": "Lap/waktu ronde terbaik kedua" if not en else "Second-best round lap/time",
                "best_finish": "Posisi finis terbaik" if not en else "Best finish position",
                "best_finish_time": "Lap/waktu finis terbaik" if not en else "Best finish lap/time",
                "second_finish_time": "Lap/waktu finis terbaik kedua" if not en else "Second-best finish lap/time",
                "wins": "Jumlah kemenangan" if not en else "Number of wins",
                "seed": "Urutan kualifikasi" if not en else "Qualifying order",
                "best_lap": "Lap tercepat" if not en else "Fastest lap",
                "second_best_lap": "Lap tercepat kedua" if not en else "Second-fastest lap",
                "third_best_lap": "Lap tercepat ketiga" if not en else "Third-fastest lap",
            }
            format_lines.append(
                "  Tie-breaker: " + " → ".join(
                    labels.get(str(key), str(key)) for key in tiebreak) + ".")
            if (mode == "points_drop"
                    and phase["seed"].get("include_dropped")):
                format_lines.append(
                    "  Tie-breaker pool: includes dropped results." if en else
                    "  Bahan tie-breaker: termasuk hasil yang di-drop.")
    sections.append({
        "title": "Format and scoring" if en else "Format dan penilaian",
        "lines": format_lines,
    })

    capacity_lines = []
    for klass in classes:
        class_id = str(klass.get("id"))
        ids = [str(entry.get("id")) for entry in entries
               if str(entry.get("class_id") or "") == class_id]
        name = str(klass.get("name") or class_id)
        if not ids:
            capacity_lines.append(
                f"{name}: no active entrants yet." if en
                else f"{name}: belum ada peserta aktif.")
            continue
        capacity_lines.append(
            (f"{name}: {len(ids)} entrant" + ("" if len(ids) == 1 else "s")
             + ".") if en else f"{name}: {len(ids)} peserta.")
        for phase in phases:
            phase_name = str(phase.get("name") or "")
            if en:
                phase_name = translate(phase_name, "en")
            groups_cfg = phase["groups"]
            if phase["kind"] == "final" and bump_up_enabled(phase):
                bump = int((phase.get("bump_up") or {}).get("count") or 0)
                try:
                    layout = bump_tier_layout(
                        ids, groups_cfg["max"], bump,
                        min_size=groups_cfg["min"],
                        count=(groups_cfg.get("count")
                               if groups_cfg.get("mode") == "manual" else None))
                except EventError as exc:
                    detail = translate(str(exc), "en") if en else str(exc)
                    capacity_lines.append(
                        f"  {phase_name}: cannot be arranged yet — {detail}"
                        if en else
                        f"  {phase_name}: belum dapat disusun — {detail}")
                    continue
                tiers = []
                for index, group in enumerate(layout):
                    label = group_label(index)
                    grid = len(group) + (bump if index < len(layout) - 1 else 0)
                    tiers.append(f"{label} {grid}")
                if en:
                    capacity_lines.append(
                        f"  {phase_name}: {len(layout)} final"
                        + ("" if len(layout) == 1 else "s")
                        + f" ({', '.join(tiers)}); {bump} bump per final.")
                else:
                    capacity_lines.append(
                        f"  {phase_name}: {len(layout)} final "
                        f"({', '.join(tiers)}); {bump} bump per final.")
            elif phase["kind"] == "final":
                count = _phase_group_count(len(ids), phase)
                if en:
                    capacity_lines.append(
                        f"  {phase_name}: {count} group"
                        + ("" if count == 1 else "s")
                        + f" × max {groups_cfg['max']} drivers (rank blocks).")
                else:
                    capacity_lines.append(
                        f"  {phase_name}: {count} grup × maks "
                        f"{groups_cfg['max']} driver (blok peringkat).")
            else:
                count = _phase_group_count(len(ids), phase)
                if en:
                    capacity_lines.append(
                        f"  {phase_name}: {count} group"
                        + ("" if count == 1 else "s")
                        + f" per round × max {groups_cfg['max']} drivers.")
                else:
                    capacity_lines.append(
                        f"  {phase_name}: {count} grup per ronde × maks "
                        f"{groups_cfg['max']} driver.")
    sections.append({
        "title": "Entrants and capacity" if en else "Peserta dan kapasitas",
        "lines": capacity_lines,
    })

    bump_phases = [phase for phase in phases if bump_up_enabled(phase)]
    if bump_phases:
        bump_rules = []
        for phase in bump_phases:
            phase_name = str(phase.get("name") or "")
            if en:
                phase_name = translate(phase_name, "en")
            bump = int((phase.get("bump_up") or {}).get("count") or 0)
            bump_rules.append(
                f"{phase_name}: the top {bump} drivers from each final "
                "advance directly to the final above." if en else
                f"{phase_name}: {bump} driver teratas dari setiap final "
                "langsung naik ke final di atasnya.")
        if en:
            bump_rules.extend([
                "Finals run from the lowest tier up to A. A higher final only "
                "becomes ready after the lower final's result is saved.",
                "Only FIN and DNF statuses can advance. DNS and DNQ do "
                "not advance.",
                "Bump-up drivers start behind direct finalists; direct "
                "finalists keep their qualifying order.",
                "Final standings: all A finalists, then non-bumpers from B, "
                "then non-bumpers from C, and so on.",
                "Lower final results lock once the final above starts.",
            ])
        else:
            bump_rules.extend([
                "Final dijalankan dari tingkat terbawah ke A. Final di atas baru "
                "siap setelah hasil final bawahnya disimpan.",
                "Hanya status FIN dan DNF yang dapat naik. DNS dan DNQ tidak naik.",
                "Pembalap bump start di belakang pembalap langsung; urutan pembalap "
                "langsung tetap mengikuti klasemen kualifikasi.",
                "Klasemen akhir: seluruh finalis A, lalu non-bumper B, lalu "
                "non-bumper C, dan seterusnya.",
                "Hasil final bawah terkunci setelah final di atasnya dimulai.",
            ])
        sections.append({
            "title": "Bump-up rules" if en else "Aturan bump-up",
            "lines": bump_rules,
        })

    if en:
        sections.append({
            "title": "Race day notes",
            "lines": [
                "Entrants must check in and be approved before the session "
                "starts.",
                "Every session must be finished and saved before the Event "
                "results appear as final on the website.",
                "Finals are always generated from qualifying; there is no "
                "manual final entrant selection. Manual entrant management "
                "is only available in qualifying, and each driver may appear "
                "in only one group per round.",
                "Active entrants who have not run or who miss a qualifying "
                "round that has started are counted as DNS and shown at the "
                "back.",
            ],
        })
    else:
        sections.append({
            "title": "Catatan race day",
            "lines": [
                "Peserta harus check-in dan disetujui sebelum sesi dimulai.",
                "Semua sesi harus selesai dan disimpan sebelum hasil Event "
                "tampil sebagai final di website.",
                "Final selalu dihasilkan dari kualifikasi; tidak ada pengisian "
                "peserta final secara manual. Atur peserta manual hanya tersedia "
                "di kualifikasi dan setiap pembalap hanya boleh berada di satu "
                "grup per ronde.",
                "Peserta aktif yang belum turun atau melewatkan ronde kualifikasi "
                "yang sudah berjalan dihitung DNS dan tampil di posisi belakang.",
            ],
        })
    return {
        "title": (f"Regulations {event_name}" if en
                  else f"Regulasi {event_name}"),
        "event_id": str(event.get("id") or ""),
        "sections": sections,
    }

def _normalize_location(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "country_code": _text(raw.get("country_code"), "Kode negara", maxlen=2).upper(),
        "province": _text(raw.get("province"), "Provinsi", maxlen=80),
        "city": _text(raw.get("city"), "Kota", maxlen=80),
        "address": _text(raw.get("address"), "Alamat", maxlen=240),
        "postal_code": _text(raw.get("postal_code"), "Kode pos", maxlen=16),
    }


def normalize_event(document: Any, *, event_id: Optional[str] = None) -> dict:
    """Return a validated Event document with stable defaults.

    This is the shared app/website contract.  Draft Events may still have no
    track or entrants; stage generation validates those separately so the
    operator can prepare an Event over several sessions.
    """
    if not isinstance(document, dict):
        raise EventError("Dokumen Event harus objek")
    raw = _copy(document)
    eid = _text(event_id or raw.get("id"), "ID Event", maxlen=80)
    if not eid:
        raise EventError("ID Event wajib diisi")
    championship_id = _text(raw.get("championship_id"), "ID Championship",
                            maxlen=80) or None

    status = str(raw.get("status") or "draft").lower()
    if status not in EVENT_STATUSES:
        raise EventError("Status Event tidak dikenal")

    track_raw = raw.get("track") if isinstance(raw.get("track"), dict) else {}
    track = {
        "local_id": _text(track_raw.get("local_id"), "ID track lokal", maxlen=80) or None,
        "remote_id": _text(track_raw.get("remote_id"), "ID track website", maxlen=80) or None,
        "name": _text(track_raw.get("name"), "Nama track", maxlen=120),
        "location": _normalize_location(track_raw.get("location")),
    }

    classes = []
    class_ids = set()
    for index, item in enumerate(raw.get("classes") or []):
        if not isinstance(item, dict):
            raise EventError("Kelas Event harus objek")
        class_id = _text(item.get("id") or str(uuid.uuid4()), "ID kelas", maxlen=80)
        if class_id in class_ids:
            raise EventError("ID kelas tidak boleh ganda")
        class_ids.add(class_id)
        classes.append({
            "id": class_id,
            "name": _text(item.get("name") or f"Kelas {index + 1}",
                         "Nama kelas", maxlen=80),
            "checkin_sensor": _bool(item.get("checkin_sensor", True),
                                    "Check-in sensor"),
        })

    entries = []
    entry_ids = set()
    for index, item in enumerate(raw.get("entries") or []):
        if not isinstance(item, dict):
            raise EventError("Peserta Event harus objek")
        entry_id = _text(item.get("id") or str(uuid.uuid4()), "ID peserta", maxlen=80)
        if entry_id in entry_ids:
            raise EventError("ID peserta tidak boleh ganda")
        entry_ids.add(entry_id)
        class_id = _text(item.get("class_id"), "Kelas peserta", maxlen=80)
        if class_id and class_id not in class_ids:
            raise EventError("Kelas peserta tidak ada di daftar kelas Event")
        if not class_id and classes:
            raise EventError("Peserta wajib memilih kelas")
        entry_status = str(item.get("status") or "registered").lower()
        if entry_status not in ENTRY_STATUSES:
            raise EventError("Status peserta tidak dikenal")
        transponder = item.get("transponder")
        transponder = _text(transponder, "Transponder", maxlen=20) if transponder not in (None, "") else ""
        source = _text(item.get("source") or "local", "Sumber peserta", maxlen=20)
        # Website registrations used to arrive as guest/cloud.  Fold them into
        # one source so approval and pending badges work for old documents.
        if source.lower() in ("guest", "cloud", "website"):
            source = "online"
        entries.append({
            "id": entry_id,
            "class_id": class_id,
            "member_id": _text(item.get("member_id"), "ID member", maxlen=80),
            "account_id": _text(item.get("account_id"), "ID akun", maxlen=80) or None,
            "name": _text(item.get("name") or f"Peserta {index + 1}",
                         "Nama peserta", maxlen=80),
            "nick": _text(item.get("nick"), "Panggilan", maxlen=80),
            "tts_name": _text(item.get("tts_name"), "Nama TTS", maxlen=120),
            "transponder": transponder,
            "car_id": _text(item.get("car_id"), "ID mobil", maxlen=80),
            "car_class": _text(item.get("car_class"), "Kelas mobil", maxlen=80),
            "car_brand": _text(item.get("car_brand"), "Merek mobil", maxlen=80),
            "car_model": _text(item.get("car_model"), "Model mobil", maxlen=80),
            "status": entry_status,
            "source": source,
            "detected_at": item.get("detected_at"),
            "approved_at": item.get("approved_at"),
            "rejected_at": item.get("rejected_at"),
            "checked_in_at": item.get("checked_in_at"),
            "checkin_source": _text(item.get("checkin_source"), "Sumber check-in",
                                    maxlen=20),
            "race_checkin_at": item.get("race_checkin_at"),
            "seed": item.get("seed") if item.get("seed") is not None else None,
        })

    stages = []
    for item in raw.get("stages") or []:
        if not isinstance(item, dict):
            raise EventError("Sesi Event harus objek")
        stages.append(_copy(item))

    try:
        revision = int(raw.get("revision") or 0)
    except (TypeError, ValueError, OverflowError):
        revision = 0
    try:
        schema_version = int(raw.get("schema_version") or 1)
    except (TypeError, ValueError, OverflowError):
        schema_version = 1
    published_at = raw.get("published_at")
    if published_at not in (None, ""):
        try:
            published_at = float(published_at)
        except (TypeError, ValueError, OverflowError):
            raise EventError("Waktu publikasi Event tidak valid")
    else:
        published_at = None

    settings_raw = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    settings = {
        "online_registration": _bool(settings_raw.get("online_registration", False),
                                     "Pendaftaran online"),
    }
    registration_closed_at = raw.get("registration_closed_at")
    if registration_closed_at not in (None, ""):
        try:
            registration_closed_at = float(registration_closed_at)
        except (TypeError, ValueError, OverflowError):
            raise EventError("Waktu tutup pendaftaran tidak valid")
    else:
        registration_closed_at = None

    flyer_url = _text(raw.get("flyer_url"), "Flyer Event", maxlen=2048) or None
    if flyer_url and not flyer_url.startswith("https://"):
        raise EventError("Flyer Event harus memakai HTTPS")

    results_state = raw.get("results_state")
    if results_state not in (None, "", "live", "final"):
        raise EventError("Status hasil Event tidak valid")
    results_state = str(results_state) if results_state in ("live", "final") else None
    results_updated_at = raw.get("results_updated_at")
    if results_updated_at not in (None, ""):
        try:
            results_updated_at = float(results_updated_at)
        except (TypeError, ValueError, OverflowError):
            raise EventError("Waktu pembaruan hasil Event tidak valid")
    else:
        results_updated_at = None

    return {
        "schema_version": max(1, schema_version),
        "id": eid,
        "club_id": _text(raw.get("club_id"), "ID club", maxlen=80) or None,
        "name": _text(raw.get("name") or "Event", "Nama Event", maxlen=120),
        "date": _text(raw.get("date") or datetime.date.today().isoformat(),
                     "Tanggal Event", maxlen=20),
        "status": status,
        "flyer_url": flyer_url,
        "track": track,
        "championship_id": championship_id,
        "classes": classes,
        "entries": entries,
        "entry_conflicts": _copy(raw.get("entry_conflicts") or []),
        "format": normalize_format(raw.get("format")),
        "stages": stages,
        "settings": settings,
        "standings": _copy(raw.get("standings") or []),
        "published_standings": _copy(raw.get("published_standings") or []),
        "published_qualifying": _copy(raw.get("published_qualifying") or []),
        "published_stages": _copy(raw.get("published_stages") or []),
        "published_best_laps": _copy(raw.get("published_best_laps") or []),
        "published_at": published_at,
        "results_state": results_state,
        "results_updated_at": results_updated_at,
        "registration_closed_at": registration_closed_at,
        "revision": max(0, revision),
    }


def schedule_problems(event: dict, class_ids: Optional[list] = None) -> list:
    """Return human-readable blockers before generating session cards."""
    selected = ({str(value) for value in class_ids} if class_ids
                else {str(klass.get("id")) for klass in (event.get("classes") or [])})
    problems = []
    try:
        format_data = normalize_format(event.get("format"))
    except EventError:
        format_data = {"phases": []}
    final = next((phase for phase in format_data["phases"]
                  if phase.get("kind") == "final"), None)
    conflicts = [item for item in (event.get("entry_conflicts") or [])
                 if not item.get("class_id")
                 or str(item.get("class_id")) in selected]
    if conflicts:
        problems.append(f"{len(conflicts)} pendaftar online bentrok transponder; "
                        "selesaikan di tab Peserta")
    for klass in event.get("classes") or []:
        class_id = str(klass.get("id"))
        if class_id not in selected:
            continue
        name = str(klass.get("name") or class_id)
        entries = [entry for entry in (event.get("entries") or [])
                   if str(entry.get("class_id") or "") == class_id
                   and str(entry.get("status") or "") not in INACTIVE_ENTRY_STATUSES]
        pending = [entry for entry in entries
                   if str(entry.get("source") or "") == "online"
                   and str(entry.get("status") or "") == "registered"]
        if pending:
            names = ", ".join(str(item.get("nick") or item.get("name") or "")
                              for item in pending[:3])
            problems.append(f"{name}: {len(pending)} pendaftar online menunggu "
                            f"approve ({names}{'...' if len(pending) > 3 else ''})")
        missing = [entry for entry in entries
                   if str(entry.get("status") or "") != "checked_in"]
        if missing:
            names = ", ".join(str(item.get("nick") or item.get("name") or "")
                              for item in missing[:3])
            problems.append(f"{name}: {len(missing)} peserta belum check-in "
                            f"({names}{'...' if len(missing) > 3 else ''})")
        seen = {}
        for entry in entries:
            transponder = str(entry.get("transponder") or "")
            if not transponder:
                problems.append(f"{name}: {entry.get('name') or 'peserta'} "
                                "belum punya transponder")
                continue
            if transponder in seen:
                problems.append(f"{name}: transponder {transponder} dipakai "
                                f"{seen[transponder]} dan "
                                f"{entry.get('nick') or entry.get('name')}")
            else:
                seen[transponder] = str(entry.get("nick") or entry.get("name") or "")
        if not entries:
            problems.append(f"{name}: belum ada peserta aktif")
        if final and bump_up_enabled(final) and entries:
            groups_cfg = final["groups"]
            try:
                bump_tier_layout(
                    [str(entry.get("id")) for entry in entries],
                    groups_cfg["max"],
                    int((final.get("bump_up") or {}).get("count") or 0),
                    min_size=groups_cfg["min"],
                    count=(groups_cfg.get("count")
                           if groups_cfg.get("mode") == "manual" else None))
            except EventError as exc:
                problems.append(f"{name}: {exc}")
    return problems


def event_summary(document: dict, language: str = "id") -> dict:
    """Small list payload; the full document is fetched when opened."""
    entries = [entry for entry in (document.get("entries") or [])
               if str(entry.get("status") or "") not in INACTIVE_ENTRY_STATUSES]
    stages = document.get("stages") or []
    try:
        summary = format_summary(document.get("format"), language)
    except EventError:
        summary = ""
    return {
        "id": document.get("id"),
        "name": document.get("name"),
        "date": document.get("date"),
        "status": document.get("status"),
        "track": (document.get("track") or {}).get("name") or "",
        "classes": _copy(document.get("classes") or []),
        "entry_count": len(entries),
        "stage_count": len(stages),
        "saved_stages": sum(1 for stage in stages
                            if stage.get("status") in ("saved", "locked", "published")),
        "published_at": document.get("published_at"),
        "results_state": document.get("results_state"),
        "archived_at": document.get("archived_at"),
        "championship_id": document.get("championship_id"),
        "format": summary,
        "revision": document.get("revision") or 0,
    }


def _balanced_sizes(total: int, groups: int) -> list:
    base, extra = divmod(total, groups)
    return [base + 1 if index < extra else base for index in range(groups)]


def _block_sizes(total: int, groups: int, min_size: int,
                 max_size: int) -> list:
    """Fill group A to max first, then B, while reserving the minimum.

    This is the Event rule for final grids and sequential (block) seeding:
    A is filled to ``max`` and the remainder flows to B/C.  A later group
    never falls below ``min``; when the tail would be too small, space is
    reserved from the earlier groups instead of leaving a short group.
    """
    if total < groups * min_size:
        raise EventValidationError(
            f"Grup hanya berisi {total // groups if groups else 0} driver, "
            f"minimum {min_size}. Ubah min/max atau jumlah grup.")
    sizes = []
    remaining = total
    for index in range(groups):
        left = groups - index - 1
        if left == 0:
            size = remaining
        else:
            size = min(max_size, remaining - left * min_size)
        sizes.append(size)
        remaining -= size
    return sizes


def split_groups(entry_ids, min_size: int, max_size: int, *,
                 group_count: Optional[int] = None,
                 distribution: str = "snake",
                 sizing: Optional[str] = None) -> list:
    """Split entries into legal groups.

    ``max_size`` is a hard limit.  ``min_size`` is also enforced here because
    an Event stage cannot start with a group below its declared minimum.
    ``sizing`` chooses between filling the first group (``fill``) and making
    every group as even as possible (``even``).  When omitted, the historical
    behaviour is kept: block seeding fills, every other style is balanced.
    """
    entries = list(entry_ids or [])
    min_size = int(min_size)
    max_size = int(max_size)
    if min_size < 1:
        raise EventValidationError("Minimum driver harus minimal 1")
    if max_size < 1:
        raise EventValidationError("Maksimum driver harus minimal 1")
    if min_size > max_size:
        raise EventValidationError("Minimum driver tidak boleh lebih besar dari maksimum")
    if distribution not in GROUP_DISTRIBUTIONS:
        raise EventValidationError("Distribusi grup tidak dikenal")
    sizing = str(sizing or "").lower()
    if not sizing:
        sizing = "fill" if distribution == "block" else "even"
    if sizing not in GROUP_SIZING:
        raise EventValidationError("Pembagian grup tidak dikenal")
    if not entries:
        return []
    if group_count is None:
        group_count = max(1, math.ceil(len(entries) / max_size))
    group_count = int(group_count)
    if group_count < 1:
        raise EventValidationError("Jumlah grup harus minimal 1")
    if group_count * max_size < len(entries):
        raise EventValidationError(
            f"{len(entries)} driver tidak muat dalam {group_count} grup "
            f"dengan maksimum {max_size} driver")
    sizes = (_block_sizes(len(entries), group_count, min_size, max_size)
             if sizing == "fill"
             else _balanced_sizes(len(entries), group_count))
    too_small = [size for size in sizes if size < min_size]
    if too_small:
        raise EventValidationError(
            f"Grup hanya berisi {min(sizes)} driver, minimum {min_size}. "
            "Ubah min/max atau jumlah grup.")
    too_large = [size for size in sizes if size > max_size]
    if too_large:
        raise EventValidationError(
            f"Grup berisi {max(sizes)} driver, maksimum {max_size}. "
            "Tambah grup atau ubah maksimum.")

    groups = [[] for _ in range(group_count)]
    if distribution == "block":
        start = 0
        for index, size in enumerate(sizes):
            groups[index] = entries[start:start + size]
            start += size
    elif distribution == "random":
        shuffled = list(entries)
        random.shuffle(shuffled)
        start = 0
        for index, size in enumerate(sizes):
            groups[index] = shuffled[start:start + size]
            start += size
    else:
        # True zig-zag: first seed to A, next to B, then back from the last
        # group.  This keeps the strongest entrants spread across groups and
        # still honours the exact balanced sizes.
        remaining = list(sizes)
        order = list(range(group_count))
        reverse = False
        cursor = 0
        while cursor < len(entries):
            sequence = list(reversed(order)) if reverse else order
            for index in sequence:
                if remaining[index] <= 0:
                    continue
                groups[index].append(entries[cursor])
                remaining[index] -= 1
                cursor += 1
                if cursor >= len(entries):
                    break
            reverse = not reverse
    return groups


def validate_entry_distribution(format_data: Any, entry_count: int,
                                class_name: str = "") -> list:
    """Return human-readable problems for the initial phase.

    Later phases depend on advancement results, so they are validated when
    they are seeded.  This function powers the pre-start warning.
    """
    format_data = normalize_format(format_data)
    if entry_count <= 0:
        return []
    first = format_data["phases"][0]
    groups = first["groups"]
    group_count = groups["count"] if first["kind"] == "final" else groups["count"]
    try:
        split_groups(list(range(entry_count)), groups["min"], groups["max"],
                     group_count=group_count, distribution=groups["distribution"],
                     sizing=groups.get("sizing"))
    except EventError as exc:
        prefix = f"{class_name}: " if class_name else ""
        return [prefix + str(exc)]
    return []


def group_label(index: int) -> str:
    if index < 0 or index >= len(GROUP_LABELS):
        raise EventValidationError("Jumlah grup maksimal 26")
    return GROUP_LABELS[index]


def stage_name(kind: str, round_no: int, group: str) -> str:
    if kind not in PHASE_PREFIX:
        raise EventError("Jenis sesi tidak dikenal")
    return f"{PHASE_PREFIX[kind]}{int(round_no)}{str(group or 'A')}"


def _entry_order(entries: list) -> list:
    indexed = list(enumerate(entries))
    indexed.sort(key=lambda pair: (
        pair[1].get("seed") is None,
        pair[1].get("seed") if pair[1].get("seed") is not None else 0,
        pair[0],
    ))
    return [entry for _, entry in indexed]


def _active_entries(event: dict) -> list:
    return [entry for entry in (event.get("entries") or [])
            if str(entry.get("status") or "") not in INACTIVE_ENTRY_STATUSES]


def _resolve_group_count(total: int, groups_cfg: dict) -> int:
    """Return a legal group count for the current number of entrants."""
    if total <= 0:
        return 0
    count = groups_cfg.get("count")
    if count not in (None, ""):
        return max(1, int(count))
    return max(1, math.ceil(total / max(1, int(groups_cfg.get("max") or total))))


def bump_up_enabled(phase: dict) -> bool:
    return (str(phase.get("kind") or "") == "final"
            and bool((phase.get("bump_up") or {}).get("enabled")))


def bump_tier_count(total: int, max_size: int, bump_count: int,
                    count: Optional[int] = None) -> int:
    """Return the number of finals needed for a bump-up field."""
    total = max(0, int(total or 0))
    max_size = max(1, int(max_size or 1))
    bump_count = max(0, int(bump_count or 0))
    if total <= 0:
        return 0
    if bump_count >= max_size:
        raise EventValidationError(
            "Jumlah bump harus lebih kecil dari max driver per final")
    if count not in (None, ""):
        tiers = int(count)
    elif total <= max_size:
        tiers = 1
    else:
        tiers = 1
        while (tiers * max_size - (tiers - 1) * bump_count) < total:
            tiers += 1
    if tiers < 1 or tiers > len(GROUP_LABELS):
        raise EventValidationError("Jumlah final maksimal 26")
    capacity = tiers * max_size - (tiers - 1) * bump_count
    if capacity < total:
        raise EventValidationError(
            f"Kapasitas {tiers} final hanya {capacity} driver; "
            f"dibutuhkan {total}")
    return tiers


def bump_tier_layout(entry_ids: list, max_size: int, bump_count: int,
                     min_size: int = 1,
                     count: Optional[int] = None) -> list:
    """Split entrants into finals, highest first, reserving bump slots.

    A/B/C receive ``max - bump`` direct entrants; the bottom final receives
    the remainder.  The layout is deterministic and never overfills a final
    after the lower-final bumpers arrive.
    """
    entries = [str(entry_id) for entry_id in entry_ids]
    total = len(entries)
    if not total:
        return []
    max_size = int(max_size)
    bump_count = int(bump_count)
    min_size = int(min_size)
    tiers = bump_tier_count(total, max_size, bump_count, count=count)
    if tiers == 1:
        if total > max_size:
            raise EventValidationError(
                f"Final berisi {total} driver, maksimum {max_size}")
        if total < min_size:
            raise EventValidationError(
                f"Final berisi {total} driver, minimum {min_size}")
        return [entries]
    direct = max_size - bump_count
    bottom_size = total - (tiers - 1) * direct
    if direct < 1:
        raise EventValidationError(
            "Jumlah bump menyisakan terlalu sedikit peserta langsung")
    if bottom_size > max_size:
        raise EventValidationError(
            f"Final terbawah berisi {bottom_size} driver, maksimum {max_size}")
    if bottom_size < min_size:
        raise EventValidationError(
            f"Final terbawah hanya {bottom_size} driver, minimum {min_size}. "
            "Kurangi bump, naikkan max, atau tambah peserta.")
    groups = []
    offset = 0
    for _ in range(tiers - 1):
        groups.append(entries[offset:offset + direct])
        offset += direct
    groups.append(entries[offset:])
    return groups


def _phase_group_count(total: int, phase: dict) -> int:
    groups_cfg = phase["groups"]
    if bump_up_enabled(phase):
        manual = groups_cfg.get("count") if groups_cfg.get("mode") == "manual" \
            else None
        return bump_tier_count(total, groups_cfg["max"],
                               int((phase.get("bump_up") or {}).get("count") or 0),
                               count=manual)
    return _resolve_group_count(total, groups_cfg)


def build_stages(event: dict) -> list:
    """Build the full stage schedule for an Event document.

    Qualification rounds are filled when re-seeding is ``none``; otherwise
    only the first round receives entrants.  Final legs start empty and are
    seeded once from the completed qualification classification.
    """
    format_data = normalize_format(event.get("format"))
    classes = [klass for klass in (event.get("classes") or [])
               if str(klass.get("id") or "").strip()]
    if not classes:
        raise EventValidationError("Event harus memiliki minimal satu kelas")
    class_ids = [str(klass["id"]) for klass in classes]
    if len(set(class_ids)) != len(class_ids):
        raise EventValidationError("ID kelas tidak boleh ganda")
    entries = _active_entries(event)
    entries_by_class = {}
    for class_id in class_ids:
        class_entries = [entry for entry in entries
                         if str(entry.get("class_id") or "") == class_id]
        entries_by_class[class_id] = _entry_order(class_entries)

    phases = format_data["phases"]
    first_phase = phases[0]
    class_groups = {}
    class_group_count = {}
    for klass in classes:
        class_id = str(klass["id"])
        class_entries = entries_by_class[class_id]
        if not class_entries:
            class_groups[class_id] = []
            class_group_count[class_id] = 0
            continue
        groups_cfg = first_phase["groups"]
        group_count = _phase_group_count(len(class_entries), first_phase)
        seed_mode = first_phase["seed"]["mode"]
        if seed_mode == "manual":
            class_groups[class_id] = [[] for _ in range(int(group_count))]
            class_group_count[class_id] = int(group_count)
            continue
        ordered = [str(entry["id"]) for entry in class_entries]
        if seed_mode == "random":
            random.Random(
                f"{event.get('id')}:{class_id}:{first_phase['id']}"
            ).shuffle(ordered)
        try:
            class_groups[class_id] = split_groups(
                ordered,
                groups_cfg["min"], groups_cfg["max"],
                group_count=group_count,
                # Q1 has no ranking yet.  The initial seeding order is split
                # sequentially; snake/block/random apply to the re-seeds.
                distribution=("block" if first_phase["kind"] in
                              ("qualifying", "final")
                              else groups_cfg["distribution"]),
                sizing=groups_cfg.get("sizing"),
            )
        except EventError as exc:
            name = str(klass.get("name") or class_id)
            raise EventValidationError(f"{name}: {exc}")
        class_group_count[class_id] = int(group_count)

    stages = []
    sequence = 1
    for phase_index, phase in enumerate(phases):
        for round_no in range(1, phase["sessions"] + 1):
            for klass in classes:
                class_id = str(klass["id"])
                if not entries_by_class[class_id]:
                    continue
                groups_cfg = phase["groups"]
                if phase_index == 0:
                    if phase["kind"] == "final":
                        groups = class_groups[class_id]
                    elif phase_index == 0 and round_no == 1:
                        groups = class_groups[class_id]
                    elif groups_cfg.get("reseed", "none") == "none":
                        # No re-seed: every round keeps the same groups and
                        # order.  Stages still wait for the previous round.
                        groups = class_groups[class_id]
                    else:
                        count = class_group_count.get(class_id) or 1
                        groups = [[] for _ in range(count)]
                else:
                    count = _phase_group_count(
                        len(entries_by_class[class_id]), phase)
                    groups = [[] for _ in range(int(count))]
                for group_index, group_entries in enumerate(groups):
                    group = group_label(group_index)
                    status = ("ready" if phase_index == 0 and round_no == 1
                              and group_entries else "planned")
                    stages.append({
                        "id": str(uuid.uuid4()),
                        "phase_id": phase["id"],
                        "kind": phase["kind"],
                        "round": round_no,
                        "group": group,
                        "name": stage_name(phase["kind"], round_no, group),
                        "sequence": sequence,
                        "class_id": class_id,
                        "status": status,
                        "entry_ids": [str(entry_id) for entry_id in group_entries],
                        "direct_entry_ids": [str(entry_id)
                                             for entry_id in group_entries],
                        "bumpers": [],
                        "seed": {
                            "source": phase["seed"]["mode"],
                            "order": [str(entry_id) for entry_id in group_entries],
                            "locked_at": None,
                        },
                        "grid": [str(entry_id) for entry_id in group_entries],
                        "result_id": None,
                        "saved_at": None,
                        "locked_at": None,
                        "active_at": None,
                        "race_started_at": None,
                    })
                    sequence += 1
    phase_by_id = {str(phase["id"]): phase for phase in phases}
    class_order = {str(klass.get("id")): index
                   for index, klass in enumerate(classes)}
    stages.sort(key=lambda item: (
        _phase_position(format_data, item.get("phase_id")),
        int(item.get("round") or 0),
        class_order.get(str(item.get("class_id")), 99),
        _phase_group_order(phase_by_id.get(str(item.get("phase_id")), {}),
                           item.get("group")),
    ))
    for index, stage in enumerate(stages, 1):
        stage["sequence"] = index
    return stages


def find_stage(event: dict, stage_id: str) -> dict:
    stage = next((item for item in (event.get("stages") or [])
                  if str(item.get("id")) == str(stage_id)), None)
    if not stage:
        raise EventError("Sesi tidak ditemukan")
    return stage


def phase_for_stage(event: dict, stage: dict) -> dict:
    format_data = normalize_format(event.get("format"))
    phase = next((item for item in format_data["phases"]
                  if str(item.get("id")) == str(stage.get("phase_id"))), None)
    if not phase:
        raise EventError("Fase sesi tidak ditemukan")
    return phase


def _phase_position(format_data: dict, phase_id: str) -> int:
    for index, phase in enumerate(format_data["phases"]):
        if str(phase["id"]) == str(phase_id):
            return index
    raise EventError("Fase sesi tidak ditemukan")


def _phase_capacity(phase: dict) -> Optional[int]:
    """Hard entrant capacity when the phase declares a group count."""
    count = phase["groups"].get("count")
    if count in (None, ""):
        return None
    return int(count) * int(phase["groups"]["max"])


def _phase_group_order(phase: dict, label: str) -> int:
    """Sort finals bottom-up for bump-up; normal finals keep A-first.

    Bump-up stages must run C → B → A because each higher final receives its
    bumpers from the final below it.
    """
    index = _group_index(label)
    return -index if bump_up_enabled(phase) else index


def _renumber_stages(event: dict) -> None:
    format_data = normalize_format(event.get("format"))
    phase_order = {str(phase["id"]): index
                   for index, phase in enumerate(format_data["phases"])}
    phase_by_id = {str(phase["id"]): phase
                   for phase in format_data["phases"]}
    class_order = {str(klass["id"]): index
                   for index, klass in enumerate(event.get("classes") or [])}
    stages = list(event.get("stages") or [])
    stages.sort(key=lambda item: (
        phase_order.get(str(item.get("phase_id")), 99),
        int(item.get("round") or 0),
        class_order.get(str(item.get("class_id")), 99),
        _phase_group_order(phase_by_id.get(str(item.get("phase_id")), {}),
                           item.get("group")),
    ))
    for index, stage in enumerate(stages, 1):
        stage["sequence"] = index
    event["stages"] = stages


def _replace_phase_stages(event: dict, phase: dict, class_groups: dict) -> None:
    """Rebuild one phase from the advancing entrants of the previous phase.

    Existing stage IDs are kept when round/class/group still match so the UI
    can hold a stage id across an advancement refresh.
    """
    touched = {str(class_id) for class_id in class_groups}
    existing = {(int(stage.get("round") or 0), str(stage.get("class_id")),
                 str(stage.get("group") or "A")): stage
                for stage in (event.get("stages") or [])
                if str(stage.get("phase_id")) == str(phase["id"])}
    kept = [stage for stage in (event.get("stages") or [])
            if not (str(stage.get("phase_id")) == str(phase["id"])
                    and str(stage.get("class_id")) in touched)]
    added = []
    bump = bump_up_enabled(phase)
    for class_id, groups in class_groups.items():
        if not groups:
            continue
        for round_no in range(1, int(phase["sessions"]) + 1):
            # Finals keep the grid from qualification for every leg. There is
            # no re-seed and no bump-up between legs.  Bump-up finals run one
            # leg per tier; only the bottom tier is ready before the feeder
            # results exist.
            layout = groups if (round_no == 1 or phase["kind"] == "final") \
                else [[] for _ in groups]
            for group_index, entries in enumerate(layout):
                label = group_label(group_index)
                template = existing.get((round_no, str(class_id), label), {})
                entry_ids = [str(entry_id) for entry_id in entries]
                ready = (round_no == 1 and bool(entry_ids)
                         and (not bump or group_index == len(layout) - 1))
                added.append({
                    "id": str(template.get("id") or uuid.uuid4()),
                    "phase_id": phase["id"],
                    "kind": phase["kind"],
                    "round": round_no,
                    "group": label,
                    "name": stage_name(phase["kind"], round_no, label),
                    "class_id": str(class_id),
                    "status": "ready" if ready else "planned",
                    "entry_ids": entry_ids,
                    "direct_entry_ids": list(entry_ids),
                    "bumpers": [],
                    "seed": {"source": phase["seed"]["mode"],
                             "order": list(entry_ids), "locked_at": None},
                    "grid": list(entry_ids),
                    "result_id": None,
                    "saved_at": None,
                    "locked_at": None,
                    "active_at": None,
                    "race_started_at": None,
                    "sequence": 0,
                })
    event["stages"] = kept + added
    _renumber_stages(event)


def _advance_selection(phase_stages: list, results_by_stage: dict,
                       phase: dict, next_phase: dict,
                       roster=None) -> Optional[list]:
    """Return advancing entry IDs in overall phase order.

    ``None`` means the phase is manual and the next phase must be seeded by
    the operator.  ``top_n_plus_fastest`` reads the last round's groups so a
    club can take the top N from each group plus fastest non-qualifiers.
    """
    advance = phase.get("advance") or {"mode": "all"}
    mode = str(advance.get("mode") or "all").lower()
    if mode == "manual":
        return None
    summaries = aggregate_phase(phase_stages, results_by_stage, phase,
                                roster=roster)
    order = [str(row["entry_id"]) for row in summaries]
    selected = list(order)
    if mode == "rank":
        # Every entrant advances; a final never cuts the field of a club race.
        selected = list(order)
    elif mode == "top_n":
        selected = order[:int(advance.get("top_n") or 1)]
    elif mode == "top_n_plus_fastest":
        top_n = int(advance.get("top_n") or 1)
        fastest = int(advance.get("fastest") or 0)
        last_round = max(int(stage.get("round") or 0) for stage in phase_stages)
        chosen = []
        for stage in sorted(phase_stages,
                            key=lambda item: (int(item.get("round") or 0),
                                              _group_index(item.get("group")))):
            if int(stage.get("round") or 0) != last_round:
                continue
            rows = sorted(results_by_stage.get(str(stage.get("id"))) or [],
                          key=lambda row: int(row.get("position")
                                              or row.get("pos") or 10 ** 9))
            for row in rows[:top_n]:
                entry_id = str(row.get("entry_id") or "")
                if entry_id and entry_id not in chosen:
                    chosen.append(entry_id)
        chosen_set = set(chosen)
        summaries_by_entry = {str(row["entry_id"]): row for row in summaries}
        losers = [entry_id for entry_id in order if entry_id not in chosen_set]
        losers.sort(key=lambda entry_id: (
            summaries_by_entry.get(entry_id, {}).get("best_lap") is None,
            summaries_by_entry.get(entry_id, {}).get("best_lap") or 10 ** 18,
            entry_id,
        ))
        chosen.extend(losers[:fastest])
        # Group winners are not automatically the overall seed order; restore
        # the aggregate order so Final A gets the strongest drivers.
        chosen_set = set(chosen)
        selected = [entry_id for entry_id in order if entry_id in chosen_set]
    elif mode != "all":
        raise EventError("Mode advancement tidak dikenal")
    return selected


def advance_phase(event: dict, results_by_stage: dict, phase_id: str,
                  class_id: Optional[str] = None) -> dict:
    """Seed the phase after ``phase_id`` from its completed results.

    ``class_id`` restricts advancement to one class so a class can move to its
    final while another class is still racing its qualifiers.
    """
    format_data = normalize_format(event.get("format"))
    index = _phase_position(format_data, phase_id)
    if index + 1 >= len(format_data["phases"]):
        raise EventError("Fase terakhir tidak memiliki fase berikutnya")
    phase = format_data["phases"][index]
    next_phase = format_data["phases"][index + 1]
    stages = event.get("stages") or []
    class_groups = {}
    for klass in event.get("classes") or []:
        if class_id is not None and str(klass.get("id")) != str(class_id):
            continue
        class_id_value = str(klass.get("id"))
        class_stages = [stage for stage in stages
                        if str(stage.get("phase_id")) == str(phase["id"])
                        and str(stage.get("class_id")) == class_id_value]
        if not class_stages:
            continue
        for stage in class_stages:
            if str(stage.get("status") or "") not in ("saved", "locked", "published"):
                raise EventValidationError(
                    f"{stage.get('name') or 'Sesi'} harus disimpan dulu")
        next_stages = [stage for stage in stages
                       if str(stage.get("phase_id")) == str(next_phase["id"])
                       and str(stage.get("class_id")) == class_id_value]
        if any(results_by_stage.get(str(stage.get("id"))) for stage in next_stages):
            raise EventError("Fase berikutnya sudah memiliki hasil")
        roster = (_active_class_roster(event, class_id_value)
                  if phase.get("kind") == "qualifying" else None)
        selected = _advance_selection(class_stages, results_by_stage,
                                      phase, next_phase, roster=roster)
        if selected is None:
            continue
        groups_cfg = next_phase["groups"]
        try:
            if bump_up_enabled(next_phase):
                groups = bump_tier_layout(
                    selected, groups_cfg["max"],
                    int((next_phase.get("bump_up") or {}).get("count") or 0),
                    min_size=groups_cfg["min"],
                    count=(groups_cfg.get("count")
                           if groups_cfg.get("mode") == "manual" else None))
            else:
                group_count = groups_cfg.get("count")
                if group_count in (None, ""):
                    group_count = max(
                        1, math.ceil(len(selected) / groups_cfg["max"]))
                groups = split_groups(
                    selected, groups_cfg["min"], groups_cfg["max"],
                    group_count=int(group_count),
                    distribution=("block" if next_phase["kind"] == "final"
                                  else groups_cfg["distribution"]),
                    sizing=groups_cfg.get("sizing"))
        except EventError as exc:
            raise EventValidationError(f"{klass.get('name') or class_id_value}: {exc}")
        class_groups[class_id_value] = groups
    _replace_phase_stages(event, next_phase, class_groups)
    promote_ready_stages(event)
    return event


def _summary_status(summary: dict) -> str:
    rows = summary.get("results") or summary.get("rounds") or []
    if not rows:
        return "DNS"
    return str(rows[-1].get("status") or "FIN").upper()


def _bump_target(event: dict, stage: dict) -> Optional[dict]:
    """Return the final one tier above ``stage`` for the same class."""
    phase = phase_for_stage(event, stage)
    if not bump_up_enabled(phase):
        return None
    tier = _group_index(stage.get("group"))
    if tier <= 0:
        return None
    target_group = GROUP_LABELS[tier - 1]
    return next((item for item in (event.get("stages") or [])
                 if str(item.get("phase_id")) == str(stage.get("phase_id"))
                 and str(item.get("class_id")) == str(stage.get("class_id"))
                 and int(item.get("round") or 0) == int(stage.get("round") or 0)
                 and str(item.get("group") or "A") == target_group), None)


def _rebuild_bump_grid(stage: dict) -> None:
    direct = [str(value) for value in (stage.get("direct_entry_ids") or [])]
    bumpers = [str(item.get("entry_id"))
               for item in (stage.get("bumpers") or [])
               if item.get("entry_id")]
    entries = direct + [value for value in bumpers if value not in direct]
    stage["entry_ids"] = entries
    stage["grid"] = list(entries)
    stage["seed"] = {"source": "standings", "order": list(entries),
                     "locked_at": None}
    if not entries:
        stage["status"] = "planned"


def apply_bump(event: dict, results_by_stage: dict, stage_id: str) -> dict:
    """Move the eligible top N of one final into the next final.

    The operation is idempotent: re-running it replaces the bumpers that came
    from this stage instead of duplicating them.  Direct qualifiers always
    stay ahead of bumpers on the grid.
    """
    stage = find_stage(event, stage_id)
    phase = phase_for_stage(event, stage)
    if not bump_up_enabled(phase):
        return event
    if str(stage.get("status") or "") not in SAVED_STAGE_STATUSES:
        return event
    if not results_by_stage.get(str(stage.get("id"))):
        return event
    target = _bump_target(event, stage)
    if not target:
        return event
    already = any(str(item.get("from_stage_id")) == str(stage.get("id"))
                  for item in (target.get("bumpers") or []))
    if str(target.get("status") or "") in ("live", "review", "saved",
                                            "locked", "published"):
        if already:
            return event
        raise EventError("Final tujuan sudah berjalan; hasil tidak dapat diubah")
    bump_count = int((phase.get("bump_up") or {}).get("count") or 0)
    summaries = aggregate_phase([stage], results_by_stage, phase)
    eligible = [row for row in summaries
                if _summary_status(row) in ("FIN", "DNF")]
    chosen = eligible[:max(1, bump_count)]
    direct = [str(value) for value in
              (target.get("direct_entry_ids")
               if target.get("direct_entry_ids") is not None
               else target.get("entry_ids") or [])]
    kept = [item for item in (target.get("bumpers") or [])
            if str(item.get("from_stage_id")) != str(stage.get("id"))]
    source_index = {str(row.get("entry_id")): index
                    for index, row in enumerate(summaries, 1)}
    added = [{
        "entry_id": str(row.get("entry_id")),
        "from_stage_id": str(stage.get("id")),
        "from_group": str(stage.get("group") or ""),
        "position": source_index.get(str(row.get("entry_id"))),
    } for row in chosen if str(row.get("entry_id")) not in direct]
    target["direct_entry_ids"] = direct
    target["bumpers"] = kept + added
    _rebuild_bump_grid(target)
    return event


def apply_bumps(event: dict, results_by_stage: dict) -> dict:
    """Apply every completed bump-up final in bottom-up order."""
    format_data = normalize_format(event.get("format"))
    if not any(bump_up_enabled(phase) for phase in format_data["phases"]):
        return event
    for stage in sorted(
            [item for item in (event.get("stages") or [])
             if str(item.get("kind")) == "final"],
            key=lambda item: _stage_order(event, item)):
        if str(stage.get("status") or "") not in SAVED_STAGE_STATUSES:
            continue
        try:
            apply_bump(event, results_by_stage, str(stage.get("id")))
        except EventError:
            raise
    return event


def _remove_bumpers_from_source(event: dict, source: dict) -> None:
    """Remove only the bumpers contributed by ``source`` from later finals."""
    for stage in event.get("stages") or []:
        bumpers = [item for item in (stage.get("bumpers") or [])
                   if str(item.get("from_stage_id")) != str(source.get("id"))]
        if len(bumpers) == len(stage.get("bumpers") or []):
            continue
        stage["bumpers"] = bumpers
        _rebuild_bump_grid(stage)
        if str(stage.get("status") or "") in ("ready", "active"):
            # The grid is incomplete until the feeder final is re-run.
            stage["status"] = "planned"
            stage["active_at"] = None


def seed_round(event: dict, results_by_stage: dict, phase_id: str,
               round_no: int, class_id: Optional[str] = None) -> dict:
    """Fill a later round of the same phase from the completed round before it."""
    format_data = normalize_format(event.get("format"))
    index = _phase_position(format_data, phase_id)
    phase = format_data["phases"][index]
    round_no = int(round_no)
    stages = event.get("stages") or []
    target_all = [stage for stage in stages
                  if str(stage.get("phase_id")) == str(phase["id"])
                  and int(stage.get("round") or 0) == round_no
                  and (class_id is None or str(stage.get("class_id")) == str(class_id))]
    if not target_all:
        raise EventValidationError("Sesi putaran ini belum dibuat")
    groups_cfg = phase["groups"]
    reseed = str(groups_cfg.get("reseed", "none"))
    reseed_now = (reseed == "all" or (reseed == "second" and round_no == 2))
    scope = str(groups_cfg.get("reseed_scope", "round"))
    seed_format = str(groups_cfg.get("reseed_format", "snake"))
    class_ids = {str(stage.get("class_id")) for stage in target_all}
    for current_class in class_ids:
        previous = [stage for stage in stages
                    if str(stage.get("phase_id")) == str(phase["id"])
                    and str(stage.get("class_id")) == current_class
                    and int(stage.get("round") or 0) < round_no]
        if not previous:
            raise EventValidationError("Putaran sebelumnya belum memiliki peserta")
        for stage in previous:
            if str(stage.get("status") or "") not in ("saved", "locked", "published"):
                raise EventValidationError(
                    f"{stage.get('name') or 'Sesi'} harus disimpan dulu")
        previous_round = max(int(stage.get("round") or 0) for stage in previous)
        previous_stages = sorted(
            [stage for stage in previous
             if int(stage.get("round") or 0) == previous_round],
            key=lambda item: _group_index(item.get("group")))
        entrants = []
        for stage in previous_stages:
            for entry_id in stage.get("entry_ids") or []:
                if str(entry_id) not in entrants:
                    entrants.append(str(entry_id))
        roster = (_active_class_roster(event, current_class)
                  if phase.get("kind") == "qualifying" else None)
        ordered = [str(row["entry_id"])
                   for row in aggregate_phase(previous, results_by_stage, phase,
                                              roster=roster)]
        if roster is None:
            ordered = [entry_id for entry_id in ordered if entry_id in entrants]
            ordered += [entry_id for entry_id in entrants
                        if entry_id not in ordered]
        target = [stage for stage in target_all
                  if str(stage.get("class_id")) == current_class]
        target.sort(key=lambda item: _group_index(item.get("group")))
        if not reseed_now:
            # ``second`` only refreshes Q2; later rounds and ``none`` copy the
            # previous layout so the operator can pre-see the schedule.
            layout = [list(stage.get("entry_ids") or []) for stage in previous_stages]
        elif scope == "group":
            rank = {entry_id: index for index, entry_id in enumerate(ordered)}
            layout = []
            for stage in previous_stages:
                entries = list(stage.get("entry_ids") or [])
                if seed_format == "reverse":
                    entries.sort(key=lambda entry_id: rank.get(str(entry_id), 10**9),
                                 reverse=True)
                elif seed_format == "random":
                    random.Random(
                        f"{event.get('id')}:{phase['id']}:{current_class}:"
                        f"{round_no}:{stage.get('group')}").shuffle(entries)
                else:
                    entries.sort(key=lambda entry_id: rank.get(str(entry_id), 10**9))
                layout.append(entries)
        else:
            groups = list(ordered)
            if seed_format == "random":
                random.Random(
                    f"{event.get('id')}:{phase['id']}:{current_class}:{round_no}"
                ).shuffle(groups)
            try:
                layout = split_groups(
                    groups, groups_cfg["min"], groups_cfg["max"],
                    group_count=len(target),
                    distribution="snake" if seed_format == "snake" else "block",
                    sizing=groups_cfg.get("sizing"))
            except EventError as exc:
                raise EventValidationError(str(exc))
        # Keep the same group count as the existing target cards.
        layout = layout[:len(target)]
        while len(layout) < len(target):
            layout.append([])
        for stage, entries in zip(target, layout):
            stage["entry_ids"] = list(entries)
            stage["grid"] = list(entries)
            stage["seed"] = {"source": phase["seed"]["mode"],
                             "order": list(entries), "locked_at": None}
            stage["status"] = "ready" if entries else "planned"
    _renumber_stages(event)
    return event


def seed_stage(event: dict, results_by_stage: dict, stage_id: str) -> dict:
    """Make a stage ready by seeding its round or advancing the phase before it."""
    stage = find_stage(event, stage_id)
    if stage.get("entry_ids"):
        return event
    phase = phase_for_stage(event, stage)
    if int(stage.get("round") or 0) > 1:
        seed_round(event, results_by_stage, phase["id"],
                   int(stage.get("round") or 0), str(stage.get("class_id")))
    else:
        format_data = normalize_format(event.get("format"))
        index = _phase_position(format_data, phase["id"])
        if index == 0:
            raise EventValidationError("Sesi pertama belum memiliki peserta")
        advance_phase(event, results_by_stage,
                      format_data["phases"][index - 1]["id"],
                      class_id=str(stage.get("class_id") or "") or None)
    seeded = find_stage(event, stage_id)
    if not seeded.get("entry_ids"):
        raise EventValidationError("Sesi belum memiliki peserta")
    return event


def _stage_started(stage: dict) -> bool:
    return str(stage.get("status") or "") in (
        "live", "review", "saved", "locked", "published")


def _stage_order(event: dict, stage: dict) -> tuple:
    """Return ``(phase_index, round)`` for ordering stages of one class.

    A later qualifying round and a later phase both protect earlier results.
    Group siblings (Q1A/Q1B/Q1C) share the same order and never block each
    other's reset; only the next round does.
    """
    format_data = normalize_format(event.get("format"))
    try:
        phase_index = _phase_position(format_data, stage.get("phase_id"))
        phase = format_data["phases"][phase_index]
    except EventError:
        phase_index = len(format_data["phases"])
        phase = {}
    tier = 0
    if bump_up_enabled(phase):
        # Lower finals first: C (-2) < B (-1) < A (0).  The next-tier result
        # protects the tier below it exactly like a later round does.
        tier = -_group_index(stage.get("group"))
    return (phase_index, int(stage.get("round") or 0), tier)


def _later_round_started(event: dict, stage: dict) -> bool:
    """True when a later stage of the same class has already started.

    The lock follows the class schedule, not the global stage sequence:
    another class racing its Q2 must not freeze this class's Q1.
    """
    order = _stage_order(event, stage)
    class_id = str(stage.get("class_id") or "")
    return any(
        str(item.get("class_id") or "") == class_id
        and _stage_order(event, item) > order
        and _stage_started(item)
        for item in (event.get("stages") or [])
    )


def promote_ready_stages(event: dict) -> dict:
    """Promote pre-filled later sessions once their predecessors are saved.

    ``build_stages`` and the final-phase builder pre-fill stages with their
    grid before the previous round runs.  Those cards must still wait, but
    once every earlier session of the same class is saved they are ready to
    activate.  Previously this only happened for round one, leaving F2/F3 and
    Q2/Q3 (``reseed = none``) stuck in ``planned`` forever.
    """
    stages = event.get("stages") or []
    for stage in sorted(stages,
                        key=lambda item: int(item.get("sequence") or 0)):
        if str(stage.get("status") or "") != "planned" or not stage.get("entry_ids"):
            continue
        order = _stage_order(event, stage)
        class_id = str(stage.get("class_id") or "")
        earlier = [item for item in stages
                   if str(item.get("class_id") or "") == class_id
                   and _stage_order(event, item) < order]
        if earlier and all(str(item.get("status") or "") in SAVED_STAGE_STATUSES
                           for item in earlier):
            stage["status"] = "ready"
            stage["active_at"] = None
    return event


def refresh_event_status(event: dict) -> dict:
    """Derive the race-day Event status from its stage state.

    ``completed`` means every stage has been saved; it is not a publication
    decision.  The Event stays correctable until the operator finalises it,
    which is tracked by ``results_state``/``published_at`` instead.
    Resetting a stage re-opens a completed Event.
    """
    if event.get("published_at"):
        event["status"] = "completed"
        return event
    stages = [stage for stage in (event.get("stages") or [])
              if str(stage.get("id") or "")]
    if not stages:
        return event
    statuses = [str(stage.get("status") or "") for stage in stages]
    saved = [status in SAVED_STAGE_STATUSES for status in statuses]
    paused = str(event.get("status") or "") == "paused"
    if all(saved):
        event["status"] = "completed"
    elif paused:
        # Pausing between sessions is an explicit operator decision; saving a
        # stage edit must not silently resume the Event.
        event["status"] = "paused"
    elif any(saved) or any(status in ("live", "review") for status in statuses):
        event["status"] = "running"
    elif str(event.get("status") or "") in ("running", "completed", "paused"):
        event["status"] = "scheduled"
    return event


def entry_needs_approval(entry: dict) -> bool:
    """Online registrations stay pending until an operator approves them."""
    source = str(entry.get("source") or "").lower()
    return (source in ("online", "guest", "cloud", "website")
            and str(entry.get("status") or "") == "registered")


def can_reset_stage(event: dict, stage_id: str) -> tuple:
    """Return ``(allowed, reason)`` for the race-day reset button."""
    if event_read_only(event):
        return False, "Event sudah dipublikasikan atau final"
    stage = find_stage(event, stage_id)
    status = str(stage.get("status") or "")
    if status == "locked":
        return False, "Sesi sudah terkunci karena sesi setelahnya sudah dimulai"
    if status not in ("review", "saved"):
        return False, "Sesi belum selesai"
    if any(str(item.get("id")) != str(stage_id)
           and str(item.get("status")) == "live"
           for item in (event.get("stages") or [])):
        return False, "Masih ada race Event yang berjalan"
    if _later_round_started(event, stage):
        return False, "Sesi berikutnya sudah dimulai"
    return True, ""


def can_edit_stage_entries(event: dict, event_stage: dict, *,
                           override: bool = False) -> tuple:
    """Guard manual participant edits.

    Manual seeding is only available for qualification rounds before the race
    starts.  Finals always come from advancement.  Every driver may appear in
    only one group per round; the API enforces that invariant when entries are
    moved between groups.
    """
    if event_read_only(event):
        return False, "Event sudah dipublikasikan atau final"
    format_data = normalize_format(event.get("format"))
    try:
        phase_index = _phase_position(format_data, event_stage.get("phase_id"))
    except EventError:
        return False, "Sesi tidak ditemukan dalam format Event"
    phase = format_data["phases"][phase_index]
    if phase["kind"] == "final":
        # The Final field is owned by qualification.  There is no manual
        # override, re-seed, or random draw in the Event contract.
        return False, "Peserta Final dihasilkan otomatis dari kualifikasi"
    if phase["kind"] != "qualifying":
        return False, "Atur peserta manual hanya tersedia untuk kualifikasi"
    status = str(event_stage.get("status") or "")
    race_started = event_stage.get("race_started_at") not in (None, "")
    if status in ("planned", "ready"):
        pass
    elif status == "active" and not race_started:
        pass
    else:
        return False, "Peserta hanya dapat diubah sebelum sesi dimulai"
    if any(str(item.get("id")) != str(event_stage.get("id"))
           and str(item.get("status")) == "live"
           for item in (event.get("stages") or [])):
        return False, "Masih ada race Event yang berjalan"
    if _later_round_started(event, event_stage):
        return False, "Sesi setelahnya sudah dimulai; reset paksa dulu"
    return True, ""

def start_stage(event: dict, stage_id: str) -> dict:
    """Start a stage and lock completed previous stages.

    The caller is responsible for feeding the selected entries to RaceEngine.
    This function only changes the Event document.
    """
    if event_read_only(event):
        raise EventError("Event sudah dipublikasikan atau final")
    stage = find_stage(event, stage_id)
    if stage.get("status") not in ("planned", "ready", "active"):
        raise EventError("Sesi tidak siap dimulai")
    if any(item.get("status") in ("live",) and str(item.get("id")) != str(stage_id)
           for item in (event.get("stages") or [])):
        raise EventError("Masih ada race Event yang berjalan")
    phase = phase_for_stage(event, stage)
    group = str(stage.get("group") or "A")
    group_index = GROUP_LABELS.find(group)
    if group_index < 0:
        raise EventError("Grup sesi tidak dikenal")
    # Validate only the stage being started.  Bump-up higher finals keep
    # their direct qualifiers while waiting for the feeder result, so checking
    # every sibling of the round would block the bottom final unfairly.
    size = len(stage.get("entry_ids") or [])
    if size and not (phase["groups"]["min"] <= size <= phase["groups"]["max"]):
        label = str(stage.get("group") or "A")
        raise EventValidationError(
            f"Grup {label} berisi {size} driver, harus antara "
            f"{phase['groups']['min']} dan {phase['groups']['max']}")
    if not stage.get("entry_ids"):
        raise EventValidationError("Sesi belum memiliki peserta")
    stage_entry_ids = [str(value) for value in (stage.get("entry_ids") or [])]
    if len(stage_entry_ids) != len(set(stage_entry_ids)):
        raise EventValidationError("Peserta sesi tidak boleh ganda")
    # A driver may race in only one group per round.  Check every sibling
    # stage of the same class/phase/round before the race starts.
    stage_entry_set = set(stage_entry_ids)
    for sibling in (event.get("stages") or []):
        if str(sibling.get("id")) == str(stage_id):
            continue
        if (str(sibling.get("class_id") or "") != str(stage.get("class_id") or "")
                or str(sibling.get("phase_id") or "") != str(stage.get("phase_id") or "")
                or int(sibling.get("round") or 0) != int(stage.get("round") or 0)):
            continue
        duplicates = stage_entry_set.intersection(
            str(value) for value in (sibling.get("entry_ids") or []))
        if duplicates:
            raise EventValidationError(
                "Peserta tidak boleh berada di lebih dari satu grup pada ronde yang sama")
    entry_by_id = {str(entry.get("id")): entry
                   for entry in (event.get("entries") or [])}
    for entry_id in stage.get("entry_ids") or []:
        entry = entry_by_id.get(str(entry_id))
        if not entry:
            raise EventValidationError(
                "Ada peserta sesi yang sudah tidak terdaftar. Perbarui jadwal.")
        if str(entry.get("status") or "") in INACTIVE_ENTRY_STATUSES:
            name = entry.get("nick") or entry.get("name") or entry_id
            raise EventValidationError(
                f"{name} sudah mundur. Perbarui jadwal sebelum memulai.")
        if entry_needs_approval(entry):
            name = entry.get("nick") or entry.get("name") or entry_id
            raise EventValidationError(
                f"{name} belum disetujui. Setujui pendaftaran online dulu.")
        if str(entry.get("class_id") or "") != str(stage.get("class_id") or ""):
            raise EventValidationError(
                "Ada peserta dari kelas lain di sesi ini. Perbarui jadwal.")
    for item in (event.get("stages") or []):
        if str(item.get("class_id") or "") != str(stage.get("class_id") or ""):
            continue
        if int(item.get("sequence") or 0) < int(stage.get("sequence") or 0):
            if item.get("status") not in ("saved", "locked", "published"):
                raise EventValidationError(
                    f"{item.get('name') or 'Sesi sebelumnya'} harus disimpan dulu")
    # Starting any later stage seals every earlier result of the same class.
    for item in (event.get("stages") or []):
        if str(item.get("class_id") or "") != str(stage.get("class_id") or ""):
            continue
        if int(item.get("sequence") or 0) < int(stage.get("sequence") or 0) \
                and item.get("status") == "saved":
            item["status"] = "locked"
            item["locked_at"] = time.time()
    stage["status"] = "live"
    stage["race_started_at"] = time.time()
    return event


def activate_stage(event: dict, stage_id: str) -> dict:
    """Select one stage for the Timing tab without starting the race."""
    if event_read_only(event):
        raise EventError("Event sudah dipublikasikan atau final")
    stage = find_stage(event, stage_id)
    if str(stage.get("status") or "") not in ("planned", "ready", "active"):
        raise EventError("Sesi ini tidak dapat diaktifkan")
    if any(str(item.get("status") or "") == "live"
           for item in (event.get("stages") or [])):
        raise EventError("Masih ada race Event yang berjalan")
    for item in event.get("stages") or []:
        if str(item.get("id")) == str(stage_id):
            continue
        if str(item.get("status") or "") == "active":
            item["status"] = "ready" if item.get("entry_ids") else "planned"
            item["active_at"] = None
    if not stage.get("entry_ids"):
        raise EventValidationError("Sesi belum memiliki peserta")
    stage["status"] = "active"
    stage["active_at"] = time.time()
    return event


def deactivate_stage(event: dict, stage_id: str) -> dict:
    """Clear the Timing tab. A live race must be stopped first."""
    stage = find_stage(event, stage_id)
    status = str(stage.get("status") or "")
    if status == "live":
        raise EventError("Stop race sebelum menonaktifkan sesi")
    if status == "active":
        stage["status"] = "ready" if stage.get("entry_ids") else "planned"
        stage["active_at"] = None
    if status == "review":
        raise EventError("Simpan atau reset hasil sebelum menonaktifkan sesi")
    return event


def mark_stage_stopped(event: dict, stage_id: str) -> dict:
    stage = find_stage(event, stage_id)
    if str(stage.get("status") or "") != "live":
        raise EventError("Sesi tidak sedang berjalan")
    stage["status"] = "review"
    return event


def mark_stage_saved(event: dict, stage_id: str, result_id: str = "",
                     saved_at: Optional[float] = None) -> dict:
    stage = find_stage(event, stage_id)
    if stage.get("status") not in ("live", "review"):
        raise EventError("Sesi belum selesai")
    stage["status"] = "saved"
    stage["result_id"] = str(result_id or "")
    stage["saved_at"] = float(saved_at if saved_at is not None else time.time())
    return event


def _clear_stage(stage: dict, *, clear_entries: bool = False) -> None:
    if clear_entries:
        stage["entry_ids"] = []
        stage["grid"] = []
        stage["seed"] = {"source": stage.get("seed", {}).get("source", "manual"),
                         "order": [], "locked_at": None}
    stage["status"] = "ready" if stage.get("entry_ids") else "planned"
    stage["result_id"] = None
    stage["saved_at"] = None
    stage["locked_at"] = None
    stage["active_at"] = None
    stage["race_started_at"] = None
    stage.pop("practice", None)


def reset_stage(event: dict, stage_id: str, *, force: bool = False) -> dict:
    """Clear a completed stage.  ``force`` is the audited unlock path.

    Once a later session has started, the earlier result is final.  This is
    enforced even for a forced reset: the UI hides the button and the server
    must reject stale or hand-crafted requests too.
    """
    stage = find_stage(event, stage_id)
    if event_read_only(event):
        raise EventError("Event sudah dipublikasikan atau final")
    if str(stage.get("status") or "") == "locked":
        raise EventError("Sesi sudah terkunci karena sesi setelahnya dimulai")
    if _later_round_started(event, stage):
        raise EventError("Putaran berikutnya sudah dimulai; hasil tidak dapat direset")
    if not force:
        allowed, reason = can_reset_stage(event, stage_id)
        if not allowed:
            raise EventError(reason)
    phase = phase_for_stage(event, stage)
    if bump_up_enabled(phase):
        # A higher final consumes this result.  It may be reset only while
        # every higher tier is still untouched.
        order = _stage_order(event, stage)
        later = [item for item in (event.get("stages") or [])
                 if str(item.get("class_id")) == str(stage.get("class_id"))
                 and str(item.get("phase_id")) == str(stage.get("phase_id"))
                 and _stage_order(event, item) > order]
        if any(str(item.get("status") or "") in
               ("active", "live", "review", "saved", "locked", "published")
               for item in later):
            raise EventError(
                "Final berikutnya sudah dimulai; hasil tidak dapat direset")
        _clear_stage(stage)
        _remove_bumpers_from_source(event, stage)
        return event
    if force:
        format_data = normalize_format(event.get("format"))
        for item in (event.get("stages") or []):
            if str(item.get("class_id") or "") != str(stage.get("class_id") or ""):
                continue
            if int(item.get("sequence") or 0) <= int(stage.get("sequence") or 0):
                continue
            phase_changed = str(item.get("phase_id")) != str(stage.get("phase_id"))
            if not phase_changed:
                continue
            try:
                later_phase = format_data["phases"][
                    _phase_position(format_data, item.get("phase_id"))]
            except EventError:
                continue
            if later_phase.get("kind") == "final" and _stage_started(item):
                raise EventError(
                    "Final sudah dimulai; peserta dan hasil Final tidak dapat "
                    "direset dari sesi sebelumnya")
    _clear_stage(stage)
    _clear_later_stages(event, stage, include_siblings=force)
    return event


def _later_stages_to_clear(event: dict, stage: dict, *,
                           include_siblings: bool = False) -> list:
    """Stages that ``_clear_later_stages`` clears for ``stage``."""
    order = _stage_order(event, stage)
    class_id = str(stage.get("class_id") or "")
    targets = []
    for item in (event.get("stages") or []):
        if str(item.get("class_id") or "") != class_id:
            continue
        if str(item.get("id")) == str(stage.get("id")):
            continue
        item_order = _stage_order(event, item)
        if item_order < order or (item_order == order and not include_siblings):
            continue
        if _stage_started(item) and not include_siblings:
            continue
        targets.append((item, item_order))
    return targets


def reset_clears_stage_ids(event: dict, stage_id: str, *,
                           force: bool = False) -> list:
    """Stage IDs whose saved result rows a reset discards.

    Mirrors the mutations performed by :func:`reset_stage` so API callers
    delete exactly the stored results that belong to the cleared stages.
    """
    stage = find_stage(event, stage_id)
    ids = [str(stage.get("id"))]
    phase = phase_for_stage(event, stage)
    if bump_up_enabled(phase):
        return ids
    ids.extend(
        str(item.get("id")) for item, _order in
        _later_stages_to_clear(event, stage, include_siblings=force))
    return ids


def _clear_later_stages(event: dict, stage: dict, *,
                        include_siblings: bool = False) -> None:
    """Clear unstarted later sessions of the same class.

    Later rounds and phases were seeded from this result; keeping their stale
    entrants after a reset would make a re-run use the old classification.
    Group siblings in the same round stay untouched unless a forced reset
    explicitly clears the whole round.
    """
    order = _stage_order(event, stage)
    for item, item_order in _later_stages_to_clear(
            event, stage, include_siblings=include_siblings):
        _clear_stage(item, clear_entries=item_order > order)


def auto_seed_stages(event: dict, results_by_stage: dict) -> dict:
    """Fill later unseeded rounds whose prerequisite results are complete.

    Called after a result is saved.  A round stays planned until every group
    of the round before it is saved; seeding errors are simply skipped so the
    next save can try again.
    """
    for stage in sorted(event.get("stages") or [],
                        key=lambda item: int(item.get("sequence") or 0)):
        if stage.get("entry_ids"):
            continue
        if str(stage.get("status") or "") != "planned":
            continue
        try:
            seed_stage(event, results_by_stage, str(stage.get("id")))
        except EventError:
            continue
    apply_bumps(event, results_by_stage)
    promote_ready_stages(event)
    return event


def cancel_stage(event: dict, stage_id: str) -> dict:
    """Abort a live stage without archiving a result.

    This is the race-day escape hatch for a wrong grid, a decoder problem or a
    race that was stopped before any usable lap.  It intentionally does not
    unlock earlier stages: once a later round started, its predecessors stay
    locked exactly as they do after a normal save.
    """
    if event_read_only(event):
        raise EventError("Event sudah dipublikasikan atau final")
    stage = find_stage(event, stage_id)
    if str(stage.get("status") or "") not in ("live", "review"):
        raise EventError("Sesi tidak sedang berjalan")
    _clear_stage(stage)
    return event


def _as_ms(value):
    try:
        return max(0, int(round(float(value)))) if value not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None


def _published_event_laps(laps: Optional[list]) -> dict:
    """Group valid real laps by ``(stage_id, entry_id)`` for public results.

    Only measured laps with a positive lap number and time leave the app.
    Estimated/synthetic and invalid laps are excluded; the public payload has
    no account, transponder, track or raw timestamp fields.
    """
    grouped: dict = {}
    for lap in laps or []:
        if not isinstance(lap, dict):
            continue
        if lap.get("valid") is not None and not lap.get("valid"):
            continue
        source = str(lap.get("source") or "decoder").strip().lower()
        if source in SYNTHETIC_SOURCES:
            continue
        stage_id = str(lap.get("stage_id") or "")
        entry_id = str(lap.get("entry_id") or "")
        lap_ms = _as_ms(lap.get("lap_ms"))
        try:
            lap_no = int(lap.get("lap_no"))
        except (TypeError, ValueError, OverflowError):
            continue
        if (not stage_id or not entry_id or lap_ms is None or lap_ms <= 0
                or lap_no <= 0):
            continue
        grouped.setdefault((stage_id, entry_id), []).append({
            "lap_no": lap_no, "lap_ms": lap_ms, "source": source,
        })
    for key in grouped:
        grouped[key].sort(key=lambda item: (item["lap_no"], item["lap_ms"]))
    return grouped


def _published_lap_stats(laps: list) -> dict:
    """Derive pace statistics from sanitized laps for public results."""
    values = [lap["lap_ms"] for lap in laps]
    ordered = sorted(values)

    def mean_ms(items):
        return int(round(statistics.fmean(items))) if items else None

    def consecutive(size):
        best = None
        window = []
        previous_no = None
        for lap in laps:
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


def _published_stage_projection(event: dict, results_by_stage: dict,
                                laps: Optional[list] = None) -> list:
    """Stage schedule + scored results, safe to show to anonymous visitors."""
    class_names = {str(item.get("id")): str(item.get("name") or "")
                   for item in (event.get("classes") or [])}
    entries = {str(item.get("id")): item for item in (event.get("entries") or [])}
    laps_by_driver = _published_event_laps(laps)
    stages = []
    for stage in event.get("stages") or []:
        stage_id = str(stage.get("id") or "")
        saved = str(stage.get("status") or "") in ("saved", "locked", "published")
        rows = []
        if saved:
            source = [row for row in (results_by_stage.get(stage_id) or [])
                      if isinstance(row, dict)]
            source.sort(key=lambda row: (
                int(row.get("position") or row.get("pos") or 10**9),
                str(row.get("entry_id") or "")))
            for row in source:
                status = str(row.get("status") or row.get("result_status")
                             or "FIN").upper()
                if status in ("NC", "DSQ"):
                    status = "DNQ"
                entry_id = str(row.get("entry_id") or "")
                entry = entries.get(entry_id) or {}
                driver_laps = [dict(lap) for lap in
                               laps_by_driver.get((stage_id, entry_id), [])]
                computed = _published_lap_stats(driver_laps)
                stats = {}
                for key in ("top3_ms", "top5_ms", "consecutive_ms",
                            "consecutive5_ms"):
                    stored = _as_ms(row.get(key))
                    stats[key] = stored if stored and stored > 0 else computed[key]
                rows.append({
                    "entry_id": entry_id,
                    "name": str(entry.get("name") or ""),
                    "nick": str(entry.get("nick") or ""),
                    "position": int(row.get("position") or row.get("pos") or 0),
                    "status": status,
                    "best_ms": _as_ms(row.get("best_ms")),
                    "total_ms": _as_ms(row.get("total_ms")),
                    "laps": int(row.get("laps") or row.get("n_lap") or 0),
                    "top3_ms": stats["top3_ms"],
                    "top5_ms": stats["top5_ms"],
                    "consecutive_ms": stats["consecutive_ms"],
                    "consecutive5_ms": stats["consecutive5_ms"],
                    "lap_details": driver_laps,
                    "points": row.get("points") or 0,
                    "scored_position": row.get("scored_position"),
                    "dropped": bool(row.get("dropped")),
                    "counted": bool(row.get("counted", not row.get("dropped"))),
                    "best_round": bool(row.get("best_round")),
                    "classification_mode": row.get("classification_mode"),
                    "tq_bonus": row.get("tq_bonus") or 0,
                })
        stages.append({
            "id": stage_id,
            "name": str(stage.get("name") or ""),
            "kind": str(stage.get("kind") or ""),
            "round": int(stage.get("round") or 0),
            "group": str(stage.get("group") or ""),
            "sequence": int(stage.get("sequence") or 0),
            "class_id": str(stage.get("class_id") or ""),
            "class_name": class_names.get(str(stage.get("class_id") or ""), ""),
            "phase_id": str(stage.get("phase_id") or ""),
            "status": "published" if saved else str(stage.get("status") or "planned"),
            "entry_ids": [str(value) for value in (stage.get("entry_ids") or [])],
            "saved_at": stage.get("saved_at"),
            "results": rows,
        })
    stages.sort(key=lambda item: int(item.get("sequence") or 0))
    return stages


def published_best_laps(event: dict, laps: list) -> list:
    """One best valid lap per entry/class; invalid laps never leave the app."""
    entries = {str(item.get("id")): item for item in (event.get("entries") or [])}
    stages = {str(item.get("id")): item for item in (event.get("stages") or [])}
    class_order = {str(item.get("id")): index
                   for index, item in enumerate(event.get("classes") or [])}
    class_names = {str(item.get("id")): str(item.get("name") or "")
                   for item in (event.get("classes") or [])}
    best = {}
    for lap in laps or []:
        if not isinstance(lap, dict) or not lap.get("valid", True):
            continue
        source = str(lap.get("source") or "decoder").strip().lower()
        if source in SYNTHETIC_SOURCES:
            continue
        entry_id = str(lap.get("entry_id") or "")
        lap_ms = _as_ms(lap.get("lap_ms"))
        if not entry_id or lap_ms is None or lap_ms <= 0:
            continue
        entry = entries.get(entry_id) or {}
        class_id = str(lap.get("class_id") or entry.get("class_id") or "")
        key = (class_id, entry_id)
        current = best.get(key)
        if current is not None and current["best_ms"] <= lap_ms:
            continue
        stage_id = str(lap.get("stage_id") or "")
        best[key] = {
            "entry_id": entry_id,
            "class_id": class_id,
            "class_name": class_names.get(class_id, ""),
            "name": str(entry.get("name") or "Peserta"),
            "nick": str(entry.get("nick") or ""),
            "best_ms": lap_ms,
            "lap_no": lap.get("lap_no"),
            "stage_id": stage_id,
            "stage_name": str((stages.get(stage_id) or {}).get("name") or ""),
            "recorded_at": lap.get("recorded_at"),
        }
    return sorted(best.values(), key=lambda item: (
        class_order.get(item["class_id"], 999),
        item["best_ms"], item["name"].casefold(), item["entry_id"]))


def project_public_results(event: dict, results_by_stage: Optional[dict] = None,
                           laps: Optional[list] = None, *,
                           final: Optional[bool] = None,
                           updated_at: Optional[float] = None) -> dict:
    """Rebuild the anonymous-safe results snapshot after any result change.

    Unlike :func:`publish_event` this never freezes the Event by itself.  Every
    saved stage, reset, correction or withdrawal refreshes the projection so
    the website can show live standings without a publish button.  Finalising
    is an explicit operator action: ``final`` defaults to the document's own
    ``published_at``/``results_state`` state, never to "all stages saved".
    """
    if results_by_stage is None:
        results_by_stage = {}
    stages = [stage for stage in (event.get("stages") or [])
              if str(stage.get("id") or "")]
    saved_ids = {str(stage.get("id")) for stage in stages
                 if str(stage.get("status") or "") in SAVED_STAGE_STATUSES
                 and results_by_stage.get(str(stage.get("id")))}
    has_results = bool(saved_ids)
    if final is None:
        final = (bool(event.get("published_at"))
                 or str(event.get("results_state") or "") == "final")
    final = bool(final and has_results)
    entries = {str(item.get("id")): item
               for item in (event.get("entries") or [])}
    active_ids = {str(item.get("id")) for item in (event.get("entries") or [])
                  if str(item.get("status") or "registered")
                  not in INACTIVE_ENTRY_STATUSES}
    class_names = {str(item.get("id")): str(item.get("name") or "")
                   for item in (event.get("classes") or [])}

    def public_rows(rows: list) -> list:
        output = []
        for row in rows or []:
            entry_id = str(row.get("entry_id") or "")
            if entry_id and entry_id not in active_ids:
                continue
            item = _copy(row)
            entry = entries.get(entry_id) or {}
            item["name"] = str(entry.get("name") or "")
            item["nick"] = str(entry.get("nick") or "")
            class_id = str(item.get("class_id") or "")
            item["class_name"] = class_names.get(
                class_id, str(item.get("class_name") or ""))
            output.append(item)
        return output

    now = float(updated_at if updated_at is not None else time.time())
    event["published_qualifying"] = public_rows(
        qualifying_standings(event, results_by_stage) if has_results else [])
    event["published_standings"] = public_rows(
        event_standings(event, results_by_stage) if has_results else [])
    event["published_stages"] = _published_stage_projection(
        event, results_by_stage, laps)
    event["published_best_laps"] = [
        row for row in published_best_laps(event, laps or [])
        if not row.get("entry_id") or str(row.get("entry_id")) in active_ids
    ]
    event["results_state"] = "final" if final else ("live" if has_results else None)
    event["results_updated_at"] = now if has_results else None
    if final:
        event["status"] = "completed"
    return event


def publish_event(event: dict, results_by_stage: Optional[dict] = None,
                  laps: Optional[list] = None,
                  published_at: Optional[float] = None) -> dict:
    """Freeze an Event and build the public projection used by the website.

    The full Event stays local.  Only ``published_standings``,
    ``published_stages`` and ``published_best_laps`` leave the app; all three
    are built from saved Event results/laps, never Quick Race history.
    """
    if not event.get("stages"):
        raise EventError("Event belum memiliki sesi")
    pending = [str(item.get("name") or item.get("id") or "Sesi")
               for item in event["stages"]
               if str(item.get("status") or "") not in SAVED_STAGE_STATUSES]
    if pending:
        preview = ", ".join(pending[:3])
        more = " dan " + str(len(pending) - 3) + " sesi lain" \
            if len(pending) > 3 else ""
        raise EventError(
            f"Semua sesi harus selesai sebelum publikasi: {preview}{more}")
    if results_by_stage is None:
        results_by_stage = {}
    missing_results = [str(item.get("name") or item.get("id") or "Sesi")
                       for item in event["stages"]
                       if not results_by_stage.get(str(item.get("id")))]
    if missing_results:
        preview = ", ".join(missing_results[:3])
        more = " dan " + str(len(missing_results) - 3) + " sesi lain" \
            if len(missing_results) > 3 else ""
        raise EventError(
            f"Hasil sesi belum tersimpan: {preview}{more}")
    standings = event_standings(event, results_by_stage)
    if not standings:
        raise EventError(
            "Klasemen Event masih kosong; selesaikan final sebelum publikasi")
    active_classes = {str(item.get("class_id"))
                      for item in (event.get("entries") or [])
                      if str(item.get("status") or "") not in
                      INACTIVE_ENTRY_STATUSES}
    standing_classes = {str(row.get("class_id")) for row in standings}
    absent = active_classes - standing_classes
    if absent:
        raise EventError(
            "Klasemen belum lengkap untuk semua kelas yang memiliki peserta")
    entries = {str(item.get("id")): item for item in (event.get("entries") or [])}
    for row in standings:
        entry = entries.get(str(row.get("entry_id") or "")) or {}
        row["name"] = str(entry.get("name") or "")
        row["nick"] = str(entry.get("nick") or "")
    now = float(published_at if published_at is not None else time.time())
    event["status"] = "completed"
    event["published_at"] = now
    for stage in event["stages"]:
        if stage.get("status") in ("saved", "locked"):
            stage["status"] = "published"
    project_public_results(event, results_by_stage, laps, final=True,
                           updated_at=now)
    return event


def _group_index(label: str) -> int:
    index = GROUP_LABELS.find(str(label or "A"))
    return index if index >= 0 else 0


def _direction(phase: dict) -> str:
    """Winning direction for a Phase.

    Without a custom table every Phase uses IFMAR low point: the smallest
    total wins.  A custom table decides its own direction from its monotonic
    order so a club table such as 100, 90, 80 scores highest-first.
    """
    table = (phase.get("points") or {}).get("table") or []
    if not table:
        return "low"
    try:
        return _points_direction(table) or "low"
    except EventError:
        # Old documents may contain a table that was accepted before the
        # monotonic rule existed.  Keep them readable with the IFMAR default
        # instead of breaking their public page.
        return "low"


def _position_points(phase: dict, position: int) -> float:
    """Position points from a custom table, or the IFMAR low-point formula.

    A custom table maps position 1..N to a value.  Positions beyond the table
    safely reuse its last value, which keeps a short club table usable for a
    larger final field.
    """
    if position <= 0:
        return 0.0
    points_cfg = phase.get("points") or {}
    table = points_cfg.get("table") or []
    if table:
        index = min(int(position), len(table)) - 1
        return float(table[index])
    winner = int(points_cfg.get("winner", 0) or 0)
    if position == 1:
        return float(winner)
    return float(position)


def _phase_rank(phase: dict) -> str:
    rank = RANK_ALIASES.get(str(phase.get("rank") or "result"),
                           str(phase.get("rank") or "result"))
    return rank if rank in RANK_MIN_LAPS else "result"


def _minimum_laps(phase: dict) -> int:
    return RANK_MIN_LAPS.get(_phase_rank(phase), 1)


def _row_status(row: dict, phase: dict) -> str:
    """Infer FIN/DNF/DNQ/DNS for an Event result row.

    DNS means the driver never started.  DNQ means the driver started but did
    not complete enough laps for the selected ranking.  A time-target Event
    phase never produces DNF (including an operator stop), so a starter is FIN
    when they meet the minimum laps and DNQ otherwise.  A lap-target phase
    keeps DNF for a starter without a finish.  DSQ was removed from the Event
    contract; legacy rows are folded into DNQ so old Events still open and
    score consistently.
    """
    from .race_results import canonical_status
    raw = str(row.get("status") or row.get("result_status") or "").upper()
    if raw in ("NC", "DSQ"):
        return "DNQ"
    if raw == "DNS":
        return "DNS"
    laps = int(row.get("laps") or row.get("n_lap") or 0)
    started = (bool(laps)
               or row.get("best_ms") not in (None, "")
               or row.get("total_ms") not in (None, "")
               or raw in ("FIN", "DNF", "DNQ", "LIVE"))
    if not started:
        return "DNS"
    if raw == "DNQ":
        return "DNQ"
    target = str(phase.get("target") or "time").lower()
    eligible = laps >= _minimum_laps(phase)
    if target == "time":
        # Re-derive from actual laps: old archives may still say DNF/LIVE.
        return "FIN" if eligible else "DNQ"
    if raw in ("DNF", "LIVE"):
        return "DNF" if eligible else "DNQ"
    # FIN (or a legacy row without status) means the finish was recorded.
    return canonical_status(raw or "FIN", started=True,
                            finished=raw in ("FIN", ""), eligible=eligible,
                            target="laps", live=False)


def _row_laps(row: dict) -> int:
    return int(row.get("laps") or row.get("n_lap") or 0)


def _row_total(row: dict):
    total = _as_ms(row.get("total_ms"))
    return total if total is not None else 10**18


def _round_metric(row: dict, phase: dict) -> tuple:
    status = _row_status(row, phase)
    # A DNQ always sits behind a classified driver, then laps and time decide
    # the order between two DNQ rows so the table is never arbitrary.
    group = 0 if status in ("FIN", "DNF") else 1
    laps = _row_laps(row)
    total = _row_total(row)
    best = _as_ms(row.get("best_ms"))
    rank = _phase_rank(phase)
    if status not in ("FIN", "DNF"):
        return (group, 10**18, -laps, total, 10**18, str(row.get("entry_id") or ""))
    if rank == "best":
        metric = best if best is not None else 10**18
    elif rank == "top3":
        value = _as_ms(row.get("top3_ms"))
        metric = value if value is not None else 10**18
    elif rank == "top5":
        value = _as_ms(row.get("top5_ms"))
        metric = value if value is not None else 10**18
    elif rank == "consecutive3":
        value = _as_ms(row.get("consecutive_ms") if row.get("consecutive_ms") is not None
                       else row.get("consecutive3_ms"))
        metric = value if value is not None else 10**18
    elif rank == "consecutive5":
        value = _as_ms(row.get("consecutive5_ms"))
        metric = value if value is not None else 10**18
    else:
        metric = total
    # Result ranking is lap count first, then elapsed time. Pace rankings use
    # the selected metric first, then laps/time as a stable fallback.
    if rank == "result":
        return (group, -laps, total, best if best is not None else 10**18,
                str(row.get("entry_id") or ""))
    return (group, metric, -laps, total, best if best is not None else 10**18,
            str(row.get("entry_id") or ""))


def _penalty_for(phase: dict, status: str, *, field_size: int,
                 position: Optional[int] = None,
                 last_position: Optional[int] = None) -> Optional[float]:
    """DNQ/DNS points: last position for everyone, or a fixed club penalty."""
    status = str(status or "").upper()
    if status not in ("DNQ", "DNS"):
        return None
    points_cfg = phase.get("points") or {}
    if str(points_cfg.get("dnq_mode") or "last") == "penalty":
        configured = points_cfg.get("dnq_points")
        if configured is not None:
            return float(configured)
    size = max(1, int(field_size or 1))
    return _position_points(phase, last_position if last_position is not None
                            else size)


def _plain_stage_points(stage: dict, rows: list, phase: dict, *,
                        group_sizes: Optional[dict] = None) -> list:
    rows = [dict(row) for row in rows]
    group_sizes = group_sizes or {}
    if phase["kind"] == "final":
        # Every final group is its own classification.  The group winner
        # earns winner points, and DNS/DNQ uses the last position of that
        # group, not the whole final field.  There is no cross-group offset.
        label = str(stage.get("group") or "A")
        raw_size = group_sizes.get(label)
        if raw_size in (None, ""):
            raw_size = len(stage.get("entry_ids") or [])
        field_size = max(1, int(raw_size or 0), len(rows))
    else:
        field_size = max(1, len(rows))
    for index, row in enumerate(rows):
        status = _row_status(row, phase)
        pos = int(row.get("position") or row.get("pos") or index + 1)
        scored_pos = pos if status in ("FIN", "DNF") else index + 1
        penalty = _penalty_for(phase, status, field_size=field_size,
                               last_position=field_size)
        if penalty is not None:
            row["points"] = penalty
        elif status in ("FIN", "DNF"):
            row["points"] = _position_points(phase, scored_pos)
        else:
            row["points"] = _position_points(phase, field_size)
        row["status"] = status
        row["scored_position"] = scored_pos
    return rows


def _stage_field_size(stage: dict, rows: Optional[list] = None) -> int:
    """Participants in one stage group, for local last-place penalties."""
    entries = {str(entry_id) for entry_id in (stage.get("entry_ids") or [])
               if str(entry_id or "")}
    row_ids = {str(row.get("entry_id") or "") for row in (rows or [])
               if isinstance(row, dict) and str(row.get("entry_id") or "")}
    return max(1, len(entries), len(row_ids))


def _combined_round_points(round_stages: list, results_by_stage: dict,
                           phase: dict, roster=None) -> dict:
    """Score one round across every group as a single classification.

    Every driver that could not finish (DNQ) receives the same last-place
    points, so failing a round never beats finishing it.  A qualifying roster
    widens the field size so a missed round is penalised against the full
    class entry list, not only the drivers present in that group.
    """
    combined = []
    for stage in round_stages:
        rows = [dict(row) for row in (results_by_stage.get(str(stage.get("id"))) or [])]
        present = {str(row.get("entry_id") or "") for row in rows}
        for entry_id in stage.get("entry_ids") or []:
            if str(entry_id) not in present:
                rows.append({"entry_id": str(entry_id), "position": 10**9,
                             "status": "DNS", "laps": 0})
        for row in rows:
            combined.append((stage, row))
    combined.sort(key=lambda pair: (_round_metric(pair[1], phase),
                                    str(pair[1].get("entry_id") or "")))
    output = {str(stage.get("id")): [] for stage in round_stages}
    roster_ids = {str(value) for value in (roster or []) if str(value)}
    field_size = max(len(combined), len(roster_ids))
    for index, (stage, row) in enumerate(combined, 1):
        scored = dict(row)
        status = _row_status(scored, phase)
        scored["status"] = status
        scored["scored_position"] = index
        if status in ("FIN", "DNF"):
            scored["points"] = _position_points(phase, index)
        else:
            scored["points"] = _penalty_for(phase, status, field_size=field_size,
                                            last_position=field_size)
        output[str(stage.get("id"))].append(scored)
    return output


def score_round(phase_stages: list, results_by_stage: dict, phase: dict,
                roster=None) -> dict:
    """Return scored rows for every stage in one round.

    Qualification combines every group in the same round into one
    classification by default.  With ``points.basis == "group"`` each group is
    classified and scored on its own instead.  Every final group is always
    scored independently with the phase point table: each group winner earns
    winner points and DNS/DNQ uses that group's last position.  ``roster`` is
    the optional active entry list of the qualifying class.
    """
    points_cfg = phase.get("points") or {}
    if (phase.get("kind") == "qualifying"
            and str(points_cfg.get("basis") or "round") == "group"):
        return {
            str(stage.get("id")): _plain_stage_points(
                stage, results_by_stage.get(str(stage.get("id"))) or [], phase)
            for stage in phase_stages
        }
    if phase.get("kind") == "qualifying":
        return _combined_round_points(phase_stages, results_by_stage, phase,
                                      roster=roster)
    sizes = {str(stage.get("group") or "A"): len(stage.get("entry_ids") or [])
             for stage in phase_stages}
    return {
        str(stage.get("id")): _plain_stage_points(
            stage, results_by_stage.get(str(stage.get("id"))) or [], phase,
            group_sizes=sizes)
        for stage in phase_stages
    }


def stage_points(stage: dict, rows: list, phase: dict, *,
                 group_sizes: Optional[dict] = None,
                 round_stages: Optional[list] = None) -> list:
    """Assign points to one stage's result rows."""
    if round_stages and phase.get("kind") == "qualifying":
        results = {}
        for item in round_stages:
            if isinstance(item, dict) and "stage" in item:
                item_stage = item["stage"]
                item_rows = item.get("rows") or []
            else:
                item_stage = item
                item_rows = rows if str(item.get("id")) == str(stage.get("id")) else []
            results[str(item_stage.get("id"))] = item_rows
        plain_stages = [item["stage"] if isinstance(item, dict) and "stage" in item
                        else item for item in round_stages]
        scored = score_round(plain_stages, results, phase)
        return scored.get(str(stage.get("id"))) or []
    return _plain_stage_points(stage, rows, phase, group_sizes=group_sizes)


def _droppable(row: dict, drop: dict) -> bool:
    """Any round may be the discarded worst one, including a DNQ."""
    return True


def _round_time_key(row: dict) -> tuple:
    """Laps first, then elapsed time, for a round tie-break."""
    return (-_row_laps(row), _row_total(row), _as_ms(row.get("best_ms")) or 10**18)


def _best_rounds(results: list, direction: str) -> list:
    low = direction == "low"

    def key(row):
        points = float(row.get("points") or 0)
        pos = int(row.get("scored_position") or row.get("position") or 10**9)
        return (points if low else -points, pos, _round_time_key(row))
    return sorted(results, key=key)


def _overall_position(row: dict) -> int:
    """Return the classification position inside this round/group."""
    for key in ("position", "scored_position"):
        value = row.get(key)
        if value not in (None, ""):
            try:
                return int(value)
            except (TypeError, ValueError, OverflowError):
                continue
    return 10**9


def _best_finish_rows(results: list) -> list:
    finished = [row for row in results
                if str(row.get("status") or "").upper() == "FIN"]
    def key(row):
        return (_overall_position(row), _round_time_key(row))
    return sorted(finished, key=key)


def _valid_round_timing(row: dict) -> bool:
    """A round is a full timed result when it has total time or laps+best."""
    total = _as_ms(row.get("total_ms"))
    best = _as_ms(row.get("best_ms"))
    laps = _row_laps(row)
    return total is not None or (laps > 0 and best is not None)


def _summary_stat_fields(rows: list, direction: str) -> dict:
    """Time/finish tie-break fields computed from a pool of round results."""
    best_rounds = _best_rounds(rows, direction)
    best_finishes = _best_finish_rows(rows)
    wins = sum(1 for item in rows
               if str(item.get("status") or "").upper() == "FIN"
               and _overall_position(item) == 1)
    best_laps = sorted(
        value for value in (_as_ms(item.get("best_ms")) for item in rows)
        if value is not None)
    return {
        "wins": wins,
        "best_finish": (_overall_position(best_finishes[0])
                        if best_finishes else None),
        "best_finish_time": (_round_time_key(best_finishes[0])
                             if best_finishes else None),
        "second_finish_time": (_round_time_key(best_finishes[1])
                               if len(best_finishes) > 1 else None),
        "best_lap": best_laps[0] if best_laps else None,
        "second_best_lap": best_laps[1] if len(best_laps) > 1 else None,
        "third_best_lap": best_laps[2] if len(best_laps) > 2 else None,
        "best_round_points": (float(best_rounds[0].get("points") or 0)
                              if best_rounds else None),
        "second_round_points": (float(best_rounds[1].get("points") or 0)
                                if len(best_rounds) > 1 else None),
        "third_round_points": (float(best_rounds[2].get("points") or 0)
                               if len(best_rounds) > 2 else None),
        "best_round_time": _round_time_key(best_rounds[0]) if best_rounds else None,
        "second_round_time": (_round_time_key(best_rounds[1])
                              if len(best_rounds) > 1 else None),
    }


def _best_result_summary_from_results(results: list, phase: dict,
                                      direction: str) -> dict:
    """Classification summary for the single-best-result mode.

    Every round is ranked with the phase preset's ``rank`` (finish result,
    fastest lap, top-3/top-5 pace, or consecutive laps).  The driver's single
    best round is the primary classification key; points and drop are unused.
    """
    for item in results:
        item["dropped"] = False
        item["counted"] = str(item.get("status") or "").upper() in ("FIN", "DNF")
        item["best_round"] = False
    candidates = [item for item in results if item.get("counted")]
    best_row = None
    if candidates:
        best_row = min(candidates, key=lambda item: (
            _round_metric(item, phase),
            int(item.get("round") or 0),
            str(item.get("stage_id") or ""),
        ))
        best_row["best_round"] = True
    summary = _summary_stat_fields(candidates, direction)
    best_key = _round_metric(best_row, phase)[:-1] if best_row is not None else None
    summary.update({
        "points": 0,
        "best_result_key": best_key,
        "best_result_stage_id": (str(best_row.get("stage_id") or "") or None
                                 if best_row is not None else None),
        "best_round_stage_id": (str(best_row.get("stage_id") or "") or None
                                if best_row is not None else None),
        "classification_mode": "best_result",
        "classification_rank": _phase_rank(phase),
        "rounds": results,
        "results": results,
        "dropped": 0,
        "include_dropped": False,
    })
    return summary


def _summary_from_results(results: list, drop: dict,
                          direction: str = "high", *,
                          mode: str = "points_drop",
                          protect_dns: bool = False,
                          phase: Optional[dict] = None) -> dict:
    results = [dict(item) for item in results]
    for item in results:
        item.setdefault("status", "FIN")
    if mode == "best_result":
        return _best_result_summary_from_results(
            results, phase or {"rank": "result", "kind": "qualifying",
                               "classification": {"mode": "best_result"}},
            direction)
    dropped = 0
    drop_limit = min(int(drop.get("worst") or 0), max(0, len(results) - 1))
    low = direction == "low"
    # Discard the highest point total first (low point).  When two rounds
    # have the same points, discard the slower one so the faster result stays
    # available for the IFMAR time tie-breaks.  Two stable passes keep this
    # readable for both point directions.
    worst_first = sorted(results, key=_round_time_key, reverse=True)
    worst_first.sort(key=lambda row: float(row.get("points") or 0),
                     reverse=low)
    if protect_dns:
        # Qualifying misses (DNS) always count as last-place rounds.  Only
        # attended rounds are droppable, and at least one attended result
        # must remain in the classification.
        attended = sum(1 for item in results
                       if str(item.get("status") or "").upper() != "DNS")
        drop_limit = min(drop_limit, max(0, attended - 1))
    for item in worst_first:
        if dropped >= drop_limit:
            break
        if protect_dns and str(item.get("status") or "").upper() == "DNS":
            continue
        if not _droppable(item, drop):
            continue
        item["dropped"] = True
        dropped += 1
    for item in results:
        item["dropped"] = bool(item.get("dropped"))
        item["counted"] = not item["dropped"]
        item["best_round"] = False
    counted = [item for item in results if not item.get("dropped")]
    points = sum(float(item.get("points") or 0) for item in counted)
    seed_cfg = phase.get("seed") or {} if phase is not None else {}
    include_dropped = bool(seed_cfg.get("include_dropped"))
    # The official total always uses counted results.  Tie-breakers may
    # optionally inspect every result, including the dropped/worst rounds.
    tie_rows = results if include_dropped else counted
    summary = _summary_stat_fields(tie_rows, direction)
    summary.update({
        "points": points,
        "best_round_stage_id": None,
        "classification_mode": "points_drop",
        "rounds": results,
        "results": results,
        "dropped": dropped,
        "include_dropped": include_dropped,
    })
    return summary


def _summary_key(summary: dict, phase: dict) -> tuple:
    mode = _classification_mode(phase)
    seed = int(summary.get("seed") or 10 ** 9)
    entry_id = str(summary.get("entry_id") or "")
    # Entries with no completed round (waiting/never scheduled) always sort
    # behind every driver who has at least one round, even with 0 points.
    has_rounds = 0 if summary.get("rounds") else 1
    low = _direction(phase) == "low"
    if mode == "best_result":
        # The single best round, ranked with the preset's Peringkat, is the
        # primary key.  Configured tie-breakers refine equal best results.
        key = [has_rounds,
               summary.get("best_result_key") or (1, 10**18, 10**18,
                                                  10**18, 10**18)]
    else:
        key = [has_rounds,
               summary.get("points") if low else -float(summary.get("points") or 0)]
    tiebreak = effective_tiebreak(phase)
    for criterion in tiebreak:
        if criterion == "points":
            value = summary.get("best_round_points")
            key.append((value if value is not None else 10**18,) if low
                       else (-(value or 0),))
        elif criterion == "second_points":
            value = summary.get("second_round_points")
            key.append((value if value is not None else 10**18,) if low
                       else (-(value or 0),))
        elif criterion == "third_points":
            value = summary.get("third_round_points")
            key.append((value if value is not None else 10**18,) if low
                       else (-(value or 0),))
        elif criterion == "best_round_time":
            key.append(summary.get("best_round_time") or (10**18, 10**18, 10**18))
        elif criterion == "second_round_time":
            key.append(summary.get("second_round_time") or (10**18, 10**18, 10**18))
        elif criterion == "best_finish":
            key.append((summary.get("best_finish") or 10**9,))
        elif criterion == "best_finish_time":
            key.append(summary.get("best_finish_time") or (10**18, 10**18, 10**18))
        elif criterion == "second_finish_time":
            key.append(summary.get("second_finish_time") or (10**18, 10**18, 10**18))
        elif criterion == "wins":
            key.append((-int(summary.get("wins") or 0),))
        elif criterion == "seed":
            key.append((int(summary.get("seed") or 10**9),))
        elif criterion == "best_lap":
            key.append((summary.get("best_lap") or 10**18,))
        elif criterion == "second_best_lap":
            key.append((summary.get("second_best_lap") or 10**18,))
        elif criterion == "third_best_lap":
            key.append((summary.get("third_best_lap") or 10**18,))
    key.append(entry_id)
    return tuple(key)


def _active_class_roster(event: dict, class_id: str) -> list:
    """Active entry IDs of one class, in Event entry order."""
    return [str(entry.get("id")) for entry in (event.get("entries") or [])
            if str(entry.get("class_id") or "") == str(class_id)
            and str(entry.get("status") or "") not in INACTIVE_ENTRY_STATUSES]


def _result_row_record(stage: dict, row: dict, phase: dict,
                       entry_id: str) -> dict:
    status = _row_status(row, phase)
    position = int(row.get("position") or row.get("pos") or 0)
    if phase.get("kind") == "final":
        # Final groups are classified independently, so finish/wins
        # tie-breaks compare positions inside that group only.
        position = int(row.get("scored_position") or position or 0)
    return {
        "stage_id": stage.get("id"),
        "_sequence": int(stage.get("sequence") or 0),
        "round": stage.get("round"),
        "group": stage.get("group"),
        "position": position,
        "scored_position": row.get("scored_position"),
        "status": status,
        "points": row.get("points") or 0,
        "best_ms": _as_ms(row.get("best_ms")),
        "total_ms": _as_ms(row.get("total_ms")),
        "laps": _row_laps(row),
        "top3_ms": _as_ms(row.get("top3_ms")),
        "top5_ms": _as_ms(row.get("top5_ms")),
        "consecutive_ms": _as_ms(row.get("consecutive_ms")),
        "consecutive5_ms": _as_ms(row.get("consecutive5_ms")),
    }


def aggregate_phase(stages: list, results_by_stage: dict, phase: dict,
                    roster=None) -> list:
    """Aggregate stage results for one phase into driver order.

    ``roster`` is the optional active class entry list used only for
    qualifying: it adds late/waiting entrants, synthesises missed-round DNS
    results, dedupes duplicate same-round rows, and widens the DNS field size.
    """
    phase_stages = [stage for stage in stages
                    if str(stage.get("phase_id")) == str(phase["id"])]
    phase_stages.sort(key=lambda stage: int(stage.get("sequence") or 0))
    kind = phase.get("kind")
    mode = _classification_mode(phase)
    is_qualifying = kind == "qualifying"
    roster_ids = None
    if is_qualifying and roster is not None:
        roster_ids = list(dict.fromkeys(
            str(value) for value in roster if str(value or "")))
    sizes_by_round = {}
    for stage in phase_stages:
        sizes_by_round.setdefault(int(stage.get("round") or 0), {})[
            str(stage.get("group") or "A")] = len(stage.get("entry_ids") or [])

    scored_by_stage = {}
    if kind == "qualifying":
        rounds = sorted({int(stage.get("round") or 0) for stage in phase_stages})
        for round_no in rounds:
            round_stages = [stage for stage in phase_stages
                            if int(stage.get("round") or 0) == round_no]
            scored_by_stage.update(score_round(
                round_stages, results_by_stage, phase,
                roster=roster_ids if is_qualifying else None))
    else:
        for stage in phase_stages:
            scored_by_stage[str(stage.get("id"))] = _plain_stage_points(
                stage, results_by_stage.get(str(stage.get("id"))) or [], phase,
                group_sizes=sizes_by_round.get(int(stage.get("round") or 0)))

    by_entry = {}
    seed_order = []
    entry_group = {}
    group_members = {}
    rounds_all = sorted({int(stage.get("round") or 0) for stage in phase_stages})

    if is_qualifying:
        if roster_ids is not None:
            universe = list(roster_ids)
        else:
            universe = []
            seen = set()
            for stage in phase_stages:
                for entry_id in stage.get("entry_ids") or []:
                    value = str(entry_id)
                    if value and value not in seen:
                        seen.add(value)
                        universe.append(value)
            for stage in phase_stages:
                rows = results_by_stage.get(str(stage.get("id"))) or []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    value = str(row.get("entry_id") or "")
                    if value and value not in seen:
                        seen.add(value)
                        universe.append(value)
        universe_set = set(universe)
        if rounds_all:
            first_round = [stage for stage in phase_stages
                           if int(stage.get("round") or 0) == rounds_all[0]]
            first_round.sort(key=lambda item: _group_index(item.get("group")))
            for stage in first_round:
                for entry_id in stage.get("entry_ids") or []:
                    value = str(entry_id)
                    if (value in universe_set and value not in seed_order):
                        seed_order.append(value)
        for value in universe:
            if value not in seed_order:
                seed_order.append(value)
        for value in universe:
            by_entry[value] = []

        def round_field_size(round_no):
            round_stages = [stage for stage in phase_stages
                            if int(stage.get("round") or 0) == round_no]
            entries = set()
            row_total = 0
            for stage in round_stages:
                stage_id = str(stage.get("id"))
                stage_ids = [str(value) for value in (stage.get("entry_ids") or [])]
                entries.update(stage_ids)
                if stage_id in results_by_stage:
                    raw_rows = results_by_stage.get(stage_id) or []
                    rows = [row for row in raw_rows if isinstance(row, dict)]
                    present = {str(row.get("entry_id") or "") for row in rows}
                    entries.update(present)
                    row_total += len(rows) + sum(
                        1 for value in stage_ids if value not in present)
            if roster_ids is not None:
                entries.update(roster_ids)
            return max(row_total, len(entries), 1)

        field_sizes = {round_no: round_field_size(round_no)
                       for round_no in rounds_all}
        candidates = {}
        unsaved_entries_by_round = {}
        completed_rounds = set()
        for stage in phase_stages:
            stage_id = str(stage.get("id"))
            round_no = int(stage.get("round") or 0)
            if stage_id not in results_by_stage:
                unsaved_entries_by_round.setdefault(round_no, set()).update(
                    str(value) for value in (stage.get("entry_ids") or []))
                continue
            completed_rounds.add(round_no)
            rows = list(scored_by_stage.get(stage_id) or [])
            present = {str(row.get("entry_id") or "") for row in rows}
            field_size = field_sizes.get(round_no, 1)
            for entry_id in stage.get("entry_ids") or []:
                if str(entry_id) not in present:
                    rows.append({
                        "entry_id": str(entry_id), "position": 10**9,
                        "status": "DNS",
                        "points": _penalty_for(
                            phase, "DNS", field_size=field_size,
                            last_position=field_size),
                        "scored_position": 10**9, "laps": 0,
                    })
            for row in rows:
                if not isinstance(row, dict):
                    continue
                entry_id = str(row.get("entry_id") or "")
                if entry_id not in universe_set:
                    continue
                record = _result_row_record(stage, row, phase, entry_id)
                candidates.setdefault((entry_id, round_no), []).append(record)
        for (entry_id, round_no), rows in candidates.items():
            rows.sort(key=lambda item: (
                _round_metric(item, phase),
                int(item.get("_sequence") or 0),
                str(item.get("stage_id") or ""),
            ))
            chosen = rows[0]
            chosen.pop("_sequence", None)
            by_entry[entry_id].append(chosen)
        # Missed qualifying rounds are DNS.  Only a round with at least one
        # saved stage counts, and a driver still listed in an unsaved stage of
        # that round is waiting rather than absent.
        for entry_id in universe:
            existing_rounds = {int(item.get("round") or 0)
                               for item in by_entry[entry_id]}
            for round_no in sorted(completed_rounds):
                if round_no in existing_rounds:
                    continue
                if entry_id in unsaved_entries_by_round.get(round_no, ()):
                    continue
                field_size = field_sizes.get(round_no, 1)
                by_entry[entry_id].append({
                    "stage_id": None,
                    "round": round_no,
                    "group": "",
                    "position": 10**9,
                    "scored_position": 10**9,
                    "status": "DNS",
                    "points": _penalty_for(
                        phase, "DNS", field_size=field_size,
                        last_position=field_size),
                    "best_ms": None, "total_ms": None, "laps": 0,
                    "top3_ms": None, "top5_ms": None,
                    "consecutive_ms": None, "consecutive5_ms": None,
                })
            by_entry[entry_id].sort(
                key=lambda item: int(item.get("round") or 0))
    else:
        if rounds_all:
            first_round = [stage for stage in phase_stages
                           if int(stage.get("round") or 0) == rounds_all[0]]
            first_round.sort(key=lambda item: _group_index(item.get("group")))
            for stage in first_round:
                for entry_id in stage.get("entry_ids") or []:
                    value = str(entry_id)
                    if value not in seed_order:
                        seed_order.append(value)
        for stage in phase_stages:
            stage_id = str(stage.get("id"))
            if stage_id not in results_by_stage:
                # A leg that has not run yet must not invent DNS penalties.
                continue
            rows = list(scored_by_stage.get(stage_id) or [])
            present = {str(row.get("entry_id") or "") for row in rows}
            group = str(stage.get("group") or "A").upper() or "A"
            field_size = _stage_field_size(stage, rows)
            for entry_id in stage.get("entry_ids") or []:
                if str(entry_id) not in present:
                    rows.append({
                        "entry_id": str(entry_id), "position": 10**9,
                        "status": "DNS",
                        "points": _penalty_for(
                            phase, "DNS", field_size=field_size,
                            last_position=field_size),
                        "scored_position": 10**9, "laps": 0,
                    })
            for row in rows:
                if not isinstance(row, dict):
                    continue
                entry_id = str(row.get("entry_id") or "")
                if not entry_id:
                    continue
                record = _result_row_record(stage, row, phase, entry_id)
                record.pop("_sequence", None)
                by_entry.setdefault(entry_id, []).append(record)
                entry_group.setdefault(entry_id, group)
                group_members.setdefault(group, set()).add(entry_id)

    seed_index = {entry_id: index + 1
                  for index, entry_id in enumerate(seed_order)}
    summaries = []
    direction = _direction(phase)
    for entry_id, results in by_entry.items():
        summary = _summary_from_results(
            results, phase["drop"], direction, mode=mode,
            protect_dns=is_qualifying, phase=phase)
        summary["entry_id"] = entry_id
        summary["seed"] = seed_index.get(entry_id, 10**9)
        summaries.append(summary)
    # Finals first lock the group order A → B → C, then rank drivers inside
    # their own group.  Qualifying keeps one overall order per classification
    # mode.  The summary itself follows the phase points direction: lowest
    # total wins for IFMAR and an increasing table, highest total wins for a
    # decreasing table.
    if kind == "final":
        for summary in summaries:
            group = entry_group.get(str(summary.get("entry_id") or ""), "A")
            summary["group"] = group
        summaries.sort(key=lambda item: (
            _group_index(str(item.get("group") or "A")),
            _summary_key(item, phase),
        ))
        group_positions = {}
        for index, summary in enumerate(summaries, 1):
            group = str(summary.get("group") or "A")
            position = group_positions.get(group, 0) + 1
            group_positions[group] = position
            summary["position"] = index
            summary["group_position"] = position
            summary["group_size"] = len(group_members.get(group) or ()) or position
    else:
        summaries.sort(key=lambda item: _summary_key(item, phase))
        for index, summary in enumerate(summaries, 1):
            summary["position"] = index
    return summaries


def qualifying_standings(event: dict, results_by_stage: dict,
                         class_id: Optional[str] = None) -> list:
    """Provisional TQ table built from completed qualifying rounds only."""
    format_data = normalize_format(event.get("format"))
    qualifying = next((phase for phase in format_data["phases"]
                       if phase["kind"] == "qualifying"), None)
    if not qualifying:
        return []
    classes = [klass for klass in (event.get("classes") or [])
               if class_id is None or str(klass.get("id")) == str(class_id)]
    output = []
    for klass in classes:
        class_id_value = str(klass.get("id"))
        class_stages = [stage for stage in (event.get("stages") or [])
                        if str(stage.get("class_id")) == class_id_value
                        and str(stage.get("phase_id")) == str(qualifying["id"])]
        if not any(results_by_stage.get(str(stage.get("id")))
                   for stage in class_stages):
            continue
        roster = _active_class_roster(event, class_id_value)
        rows = aggregate_phase(class_stages, results_by_stage, qualifying,
                               roster=roster)
        for row in rows:
            row["class_id"] = class_id_value
            row["class_name"] = str(klass.get("name") or "")
            row["provisional"] = True
        output.extend(rows)
    return output


def _event_phase_sort(rows: list, phase: dict) -> None:
    rows.sort(key=lambda item: _summary_key(item, phase))
    for index, row in enumerate(rows, 1):
        row["position"] = index


def _bump_event_standings(event: dict, results_by_stage: dict,
                          final: dict, class_id: str) -> list:
    """A → B → C overall order, counting each driver at the highest tier."""
    stages = [stage for stage in (event.get("stages") or [])
              if str(stage.get("class_id")) == str(class_id)
              and str(stage.get("phase_id")) == str(final["id"])
              and int(stage.get("round") or 0) == 1]
    if not stages:
        return []
    stages.sort(key=lambda stage: _group_index(stage.get("group")))
    top = stages[0]
    if not results_by_stage.get(str(top.get("id"))):
        return []
    seen = set()
    output = []
    for stage in stages:
        if not results_by_stage.get(str(stage.get("id"))):
            continue
        rows = aggregate_phase([stage], results_by_stage, final)
        for row in rows:
            entry_id = str(row.get("entry_id") or "")
            if not entry_id or entry_id in seen:
                continue
            seen.add(entry_id)
            row["group"] = str(stage.get("group") or "")
            row["tier"] = _group_index(stage.get("group")) + 1
            row["position"] = len(output) + 1
            output.append(row)
    return output


def event_standings(event: dict, results_by_stage: dict,
                    class_id: Optional[str] = None) -> list:
    """Return the Event classification, grouped per class.

    The final is the only phase that feeds the Event classification. While no
    final result exists the table stays empty; the provisional qualification
    order is exposed separately by ``qualifying_standings``.
    """
    format_data = normalize_format(event.get("format"))
    stages = event.get("stages") or []
    final = next((phase for phase in format_data["phases"]
                  if phase["kind"] == "final"), None)
    has_final = final is not None
    classes = [klass for klass in (event.get("classes") or [])
               if class_id is None or str(klass.get("id")) == str(class_id)]
    output = []
    for klass in classes:
        class_id_value = str(klass.get("id"))
        class_stages = [stage for stage in stages
                        if str(stage.get("class_id")) == class_id_value]
        if not class_stages:
            continue
        phases_with_results = [
            phase for phase in format_data["phases"]
            if any(str(stage.get("phase_id")) == str(phase["id"])
                   and results_by_stage.get(str(stage.get("id")))
                   for stage in class_stages)
        ]
        if has_final:
            phase = final if final in phases_with_results else None
        else:
            phase = phases_with_results[-1] if phases_with_results else None
        if phase is None:
            continue
        if bump_up_enabled(phase):
            rows = _bump_event_standings(event, results_by_stage, phase,
                                         class_id_value)
        else:
            roster = (_active_class_roster(event, class_id_value)
                      if phase.get("kind") == "qualifying" else None)
            rows = aggregate_phase(class_stages, results_by_stage, phase,
                                   roster=roster)
        for row in rows:
            row["class_id"] = class_id_value
            row["class_name"] = str(klass.get("name") or "")
            row["phase_id"] = phase["id"]
        output.extend(rows)
    return output
