"""Public scoreboard snapshot; excludes account IDs, transponders and passing logs.

The payload is the shared app/website Live contract.  Keep it small: the
website polls or receives this through Supabase Realtime, so every field here
must be safe to show to anonymous visitors.
"""
from __future__ import annotations

import hashlib
import time


def _row_key(scope, identity):
    """Opaque, stable row identity for overlay motion (never exposes uid)."""
    payload = "yurlaps:%s:%s" % (scope, identity)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _number(value):
    try:
        return max(0, int(round(float(value)))) if value is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _track_info(race, practice, track_name):
    track = race.get("track") or {}
    if not track:
        session = practice.get("session") or {}
        track = {"id": session.get("track_id"), "name": session.get("track_name")}
    return {
        "id": str(track.get("id") or "")[:80] or None,
        "name": str(track.get("name") or track_name or "")[:100],
    }


def _event_context(active_event):
    if not isinstance(active_event, dict) or not active_event.get("event_id"):
        return None, None
    event = {
        "id": str(active_event.get("event_id") or "")[:80],
        "name": str(active_event.get("event_name") or "")[:100],
    }
    stage = {
        "id": str(active_event.get("stage_id") or "")[:80],
        "name": str(active_event.get("stage_name") or "")[:100],
        "kind": str(active_event.get("kind") or "")[:20],
        "group": str(active_event.get("group") or "")[:20],
        "class_name": str(active_event.get("class_name") or "")[:100],
    }
    return event, stage


def _race_rows(race, live):
    rows = []
    for position, driver in enumerate(race.get("klasemen") or [], 1):
        gap = driver.get("gap_leader") or {}
        laps = driver.get("laps") if isinstance(driver.get("laps"), list) else []
        last_lap = driver.get("terakhir_ms")
        if last_lap is None and laps:
            last_lap = laps[-1]
        uid = driver.get("uid")
        if uid is not None and str(uid) != "":
            identity = str(uid)
        else:
            number = driver.get("no")
            identity = "%s\x1f%s" % (driver.get("name") or "",
                                     "" if number is None else number)
        rows.append({
            "key": _row_key("race", identity),
            "pos": _number(driver.get("pos")) or position,
            "name": str(driver.get("nick") or driver.get("name") or "Driver")[:80],
            "laps": _number(driver.get("n_lap")) or 0,
            "total_ms": _number(driver.get("total_ms")),
            "best_ms": _number(driver.get("best_ms")),
            "last_lap_ms": _number(last_lap),
            "gap_ms": _number(gap.get("ms")) if isinstance(gap, dict) else None,
            "gap_laps": _number(gap.get("laps")) if isinstance(gap, dict) else None,
            "status": str(driver.get("result_status") or driver.get("status")
                          or ("LIVE" if live else ""))[:20],
        })
    return rows[:50]


def live_payload(race, practice, track_name="", *, finished_at=None, now=None,
                 active_event=None):
    now = time.time() if now is None else now
    status = race.get("status") or "idle"
    race_visible = status in ("live", "countdown", "paused") or (
        status == "done" and finished_at is not None and now - finished_at < 120)
    if race_visible:
        cfg = race.get("cfg") or {}
        event, stage = _event_context(active_event)
        mode = "event" if event else "quick"
        countdown_ms = _number(race.get("countdown_remaining_ms")) \
            if status == "countdown" else None
        payload = {
            "server_time": now,
            "name": (event or {}).get("name") or cfg.get("name") or "Quick Race",
            "status": status,
            "event": event,
            "stage": stage,
            "track": _track_info(race, practice, track_name),
            "target": {
                "type": "laps" if cfg.get("target") == "laps" else "time",
                "value": _number(cfg.get("value")),
            },
            "countdown_ends_at": (now + countdown_ms / 1000.0
                                  if countdown_ms is not None else None),
            "countdown_remaining_ms": countdown_ms,
            "countdown_value": (_number(race.get("countdown_value"))
                                if status == "countdown" else None),
            "elapsed_ms": _number(race.get("elapsed_ms")),
            "remaining_ms": _number(race.get("sisa_ms")),
            "rows": _race_rows(race, status != "done"),
        }
        return mode, payload

    sessions = practice.get("active_sessions") or []
    drivers = [driver for session in sessions for driver in session.get("drivers", [])]
    drivers.sort(key=lambda driver: (driver.get("best_ms") is None,
                                     driver.get("best_ms") or 10**12))
    rows = []
    for index, driver in enumerate(drivers[:50], 1):
        laps = driver.get("laps_ms") if isinstance(driver.get("laps_ms"), list) else []
        last_lap = laps[-1] if laps else None
        identity = (driver.get("driver_id") or driver.get("user_id")
                    or driver.get("transponder")
                    or "%s\x1f%s" % (driver.get("name") or "", index))
        rows.append({
            "key": _row_key("practice", identity),
            "pos": index,
            "name": f"Mobil {index}",
            "laps": _number(driver.get("n_lap")) or 0,
            "total_ms": _number(driver.get("total_ms")),
            "best_ms": _number(driver.get("best_ms")),
            "last_lap_ms": _number(last_lap),
            "gap_ms": None,
            "gap_laps": None,
            "status": "practice",
        })
    session = practice.get("session") or {}
    return "practice", {
        "server_time": now,
        "name": "Practice",
        "status": "live" if rows else "waiting",
        "event": None,
        "stage": None,
        "track": _track_info({}, practice, track_name),
        "target": None,
        "countdown_ends_at": None,
        "countdown_remaining_ms": None,
        "countdown_value": None,
        "elapsed_ms": None,
        "remaining_ms": None,
        "rows": rows,
    }
