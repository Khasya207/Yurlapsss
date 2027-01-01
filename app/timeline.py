"""Lightweight session timeline capture for post-race overlay videos (v2).

During a race YurLaps only records *what the live scoreboard showed* plus the
race-engine event stream (lap, best lap, finish, ...).  No pixels are rendered
while the race is running.  The saved timeline is later replayed at 30 fps by
the overlay renderer using the current global overlay and sound settings.

Timeline shape (JSON-serialisable)::

    {
      "version": 1,
      "kind": "quick" | "event",
      "session_id": "...",
      "started_at": 1700000000.0,
      "ended_at": 1700000042.0,
      "duration_ms": 46000,
      "cfg": {...race cfg...},
      "meta": {"name": "...", "track": "...", "event_id": "...", ...},
      "frames": [{"t": 0, "status": "countdown", "rows": [...], ...}, ...],
      "events": [{"t": 3200, "event": {"id": 4, "kind": "best_lap", ...}}, ...]
    }
"""
from __future__ import annotations

import copy
import json
import time
from typing import Any, Optional

HOLD_AFTER_FINISH_MS = 4000
END_PAD_MS = 600
MAX_FRAMES = 4000
MAX_EVENTS = 6000

_CLOCK_KEYS = (
    "server_time", "elapsed_ms", "remaining_ms",
    "countdown_ends_at", "countdown_remaining_ms",
)


def _clean_payload(payload: dict) -> dict:
    data = copy.deepcopy(payload) if isinstance(payload, dict) else {}
    data.pop("server_time", None)
    return data


def _state_key(payload: dict) -> str:
    """Stable key ignoring continuously changing clock fields."""
    if not isinstance(payload, dict):
        return ""
    trimmed = {k: v for k, v in payload.items() if k not in _CLOCK_KEYS}
    try:
        return json.dumps(trimmed, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return repr(trimmed)


class TimelineRecorder:
    """Accumulates a replayable snapshot timeline for one timing session."""

    def __init__(self, *, kind: str, session_id: str, cfg: Optional[dict] = None,
                 meta: Optional[dict] = None, now_mono: Optional[float] = None):
        self.kind = "event" if kind == "event" else "quick"
        self.session_id = str(session_id or "")
        self.cfg = copy.deepcopy(cfg or {})
        self.meta = copy.deepcopy(meta or {})
        self.started_mono = float(now_mono if now_mono is not None else time.monotonic())
        self.started_at = time.time()
        self.frames: list[dict] = []
        self.events: list[dict] = []
        self._last_key: Optional[str] = None
        self.finished = False
        self.ended_at: Optional[float] = None
        self.duration_ms: Optional[int] = None
        self._last_status = ""

    def _offset_ms(self) -> int:
        return max(0, int(round((time.monotonic() - self.started_mono) * 1000)))

    def capture(self, payload: dict, *, force: bool = False) -> None:
        data = _clean_payload(payload)
        key = _state_key(data)
        if self.finished:
            # Final standings may still change through manual lap corrections
            # before the operator saves.  Replace the frozen final frame in
            # place so the video reflects the corrected result without
            # stretching the hold duration.
            if (self._last_status == "done" and self.frames
                    and str(data.get("status") or "") == "done"
                    and key != self._last_key):
                frame = {"t": self.frames[-1]["t"]}
                frame.update(data)
                self.frames[-1] = frame
                self._last_key = key
            return
        if not force and key == self._last_key:
            return
        if len(self.frames) >= MAX_FRAMES:
            return
        self._last_key = key
        t = self._offset_ms()
        frame = {"t": t}
        frame.update(data)
        self.frames.append(frame)
        self._last_status = str(data.get("status") or "")
        if self._last_status == "done":
            # Final standings are held; freeze the recorder once the clock
            # finished so later UI polling cannot stretch the final hold.
            self._finish_after_done(t)

    def _finish_after_done(self, t: int) -> None:
        if self.finished:
            return
        self.finished = True
        self.ended_at = time.time()
        self.duration_ms = int(t + HOLD_AFTER_FINISH_MS)

    def record_event(self, event: dict) -> None:
        if self.finished or len(self.events) >= MAX_EVENTS:
            return
        if not isinstance(event, dict):
            return
        self.events.append({"t": self._offset_ms(), "event": copy.deepcopy(event)})

    def ensure_started(self, payload: Optional[dict] = None) -> None:
        if not self.frames and payload is not None:
            self.capture(payload, force=True)

    def to_payload(self, *, end_pad_ms: int = END_PAD_MS) -> dict:
        frames = list(self.frames)
        duration = self.duration_ms
        if duration is None:
            last_t = frames[-1]["t"] if frames else 0
            done = self._last_status == "done"
            duration = last_t + (HOLD_AFTER_FINISH_MS if done else end_pad_ms)
        return {
            "version": 1,
            "kind": self.kind,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": int(max(600, duration)),
            "cfg": copy.deepcopy(self.cfg),
            "meta": copy.deepcopy(self.meta),
            "frames": frames,
            "events": list(self.events),
        }


def timeline_summary(data: Optional[dict]) -> Optional[dict]:
    """Small public summary of a stored timeline, or ``None`` if invalid."""
    if not isinstance(data, dict):
        return None
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        return None
    try:
        duration = int(data.get("duration_ms") or 0)
    except (TypeError, ValueError):
        duration = 0
    if duration <= 0:
        last = frames[-1] if isinstance(frames[-1], dict) else {}
        duration = int(last.get("t") or 0) + END_PAD_MS
    return {
        "kind": str(data.get("kind") or "quick"),
        "duration_ms": max(600, duration),
        "frames": len(frames),
        "events": len(data.get("events") or []),
        "started_at": data.get("started_at"),
        "meta": copy.deepcopy(data.get("meta") or {}),
    }
