"""Validated preset configuration shared by storage and the race engine."""

RANKS = {"result", "best", "top3", "top5", "consecutive3", "consecutive5"}

# Legacy values still found in old presets/archives. ``position`` is mapped to
# ``result`` because track position is no longer offered as a ranking choice.
RANK_ALIASES = {"lapsTime": "result", "position": "result",
                "consecutive": "consecutive3"}

# Minimum number of real (decoder or merged) laps before a pace ranking is
# meaningful. Estimated laps never satisfy this requirement.
RANK_MIN_LAPS = {"result": 1, "best": 1, "top3": 3, "top5": 5,
                 "consecutive3": 3, "consecutive5": 5}

LAP_FINISH_MODES = ("current_lap", "all_laps")
DEFAULTS = {"name": "Quick Race", "target": "time", "value": 180,
            "rank": "result", "start_mode": "grid", "cd": 5, "sound": 1,
            "random_go": False, "target_time_ms": 180000,
            "lap_finish_mode": "current_lap", "stagger_mode": "manual",
            "stagger_gap_ms": 10000, "preset_id": None,
            "class_id": "", "class_name": ""}

# Fields kept only by older databases/cloud rows. They are accepted while
# reading an old preset but are not part of the current race contract.
LEGACY_FIELDS = ("random_delay_min", "random_delay_max", "countdown_step_ms",
                 "finish_current_lap")


def _integer(value, label, low, high):
    try:
        number = float(value)
        integer = int(number)
        if number != integer or not low <= integer <= high:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{label} harus bilangan bulat {low} sampai {high}")
    return integer


def _boolean(value):
    if value in (True, 1, "1", "true", "on"):
        return True
    if value in (False, 0, "0", "false", "off", None):
        return False
    raise ValueError("Pilihan aktif harus true atau false")


def normalize(data, base=None):
    result = dict(DEFAULTS, **(base or {}))
    incoming = dict(data)
    for old, new in (("nama", "name"), ("stagger_gap", "stagger_gap_ms")):
        if old in incoming and new not in incoming:
            incoming[new] = incoming[old]

    # Older presets carried a random-delay range. Treat a positive upper
    # bound as the equivalent of the single Random GO switch.
    if "random_go" not in incoming and any(
            key in incoming for key in ("random_delay_min", "random_delay_max")):
        try:
            result["random_go"] = float(incoming.get("random_delay_max") or 0) > 0
        except (TypeError, ValueError, OverflowError):
            result["random_go"] = False

    for key in DEFAULTS:
        if key in incoming and incoming[key] is not None:
            result[key] = incoming[key]
    for key in LEGACY_FIELDS:
        result.pop(key, None)

    result["name"] = str(result["name"] or "").strip()
    if not result["name"]:
        raise ValueError("Nama preset wajib diisi")
    if len(result["name"]) > 100:
        raise ValueError("Nama preset maksimal 100 karakter")
    result["preset_id"] = str(result["preset_id"]) if result.get("preset_id") else None
    result["class_id"] = str(result.get("class_id") or "").strip()[:80]
    result["class_name"] = str(result.get("class_name") or "").strip()[:80]
    if result["target"] not in ("time", "laps"):
        raise ValueError("Target harus lap atau waktu")
    if result["start_mode"] not in ("grid", "staggered"):
        raise ValueError("Start harus grid atau staggered")
    result["rank"] = RANK_ALIASES.get(result["rank"], result["rank"])
    if result["rank"] not in RANKS:
        raise ValueError("Penilaian tidak dikenal")
    result["value"] = _integer(result["value"], "Target", 1, 86400)
    result["cd"] = _integer(result["cd"], "Countdown", 5, 15)
    result["lap_finish_mode"] = str(result.get("lap_finish_mode") or "current_lap")
    if result["lap_finish_mode"] not in LAP_FINISH_MODES:
        raise ValueError("Mode finish lap tidak dikenal")
    result["stagger_gap_ms"] = _integer(result["stagger_gap_ms"], "Jeda panggilan (ms)", 1000, 600000)
    result["stagger_mode"] = "manual" if result["stagger_mode"] == "passing" else result["stagger_mode"]
    if result["stagger_mode"] not in ("manual", "auto"):
        raise ValueError("Pemicu start staggered harus manual atau otomatis")
    for key in ("sound", "random_go"):
        result[key] = _boolean(result[key])
    if result["target"] == "time":
        if ("target_time_ms" not in incoming or incoming.get("target_time_ms") in (None, "")) and ("value" in incoming or not result.get("target_time_ms")):
            result["target_time_ms"] = result["value"] * 1000
        result["target_time_ms"] = _integer(result["target_time_ms"], "Target waktu (ms)", 1000, 86400000)
        result["value"] = (result["target_time_ms"] + 999) // 1000
        result["lap_finish_mode"] = "current_lap"
    else:
        result["target_time_ms"] = None
        # Staggered starts one driver at a time, so there is no shared first
        # finisher to stop the field. Every driver must complete all laps.
        if result["start_mode"] == "staggered":
            result["lap_finish_mode"] = "all_laps"
    return result
