"""Server HTTP lokal YurLaps (tanpa framework, hanya stdlib).

* Menyajikan UI di ``/``
* API JSON di ``/api/*``
* Server-Sent Events di ``/api/events`` untuk update realtime
* Endpoint ``/api/health`` dipakai untuk "cari decoder/instance di LAN"

Kalau ``config.access_token`` diisi, semua endpoint (kecuali /api/health dan
file statis) butuh header ``X-YurLaps-Token`` (alias lama: ``X-StintLab-Token``) atau
query ``?t=<token>``.
"""
from __future__ import annotations

import csv
import ipaddress
import io
import json
import os
import re
import secrets
import sys
import mimetypes
import base64
import queue
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlparse, urlsplit

from .config import APP_VERSION, Config, clamp_decoder_gain
from .engine import Engine
from .i18n import dictionary as i18n_dictionary, normalize_language, translate
from .net import lan_urls
from .race_upload import UploadError


def _event_locked(event) -> bool:
    """Return True when an Event document must not be mutated."""
    if not isinstance(event, dict):
        return False
    from .events import event_read_only
    return event_read_only(event) or bool(event.get("archived_at"))


def _event_lock_message(event) -> str:
    if isinstance(event, dict) and event.get("archived_at"):
        return "Event diarsipkan. Pulihkan dulu untuk mengubah."
    return "Event sudah dipublikasikan atau final"


LOCAL_HOST_SUFFIXES = (".local", ".lan", ".home.arpa")
_HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def _parse_port(value: str):
    if not value or not value.isascii() or not value.isdigit():
        return None
    try:
        port = int(value, 10)
    except ValueError:
        return None
    if 1 <= port <= 65535:
        return port
    return None


def _hostname_allowed(hostname: str) -> bool:
    if not hostname or len(hostname) > 253 or hostname.endswith("."):
        return False
    labels = hostname.split(".")
    if any(not _HOST_LABEL.match(label) for label in labels):
        return False
    if hostname == "localhost" or len(labels) == 1:
        return True
    return any(hostname.endswith(suffix) and len(hostname) > len(suffix)
               for suffix in LOCAL_HOST_SUFFIXES)


def _parse_host_header(value: str):
    """Parse and validate a Host authority.

    Returns ``(hostname, port_or_None)`` with a canonical hostname, or
    ``None`` for malformed values and public DNS names.  Only IP literals and
    local/LAN hostnames are accepted: the local engine is never meant to be
    exposed through a public hostname.
    """
    if not isinstance(value, str) or not value:
        return None
    if any(ch.isspace() for ch in value):
        return None
    if any(ch in value for ch in "/\\@?#"):
        return None
    if value.startswith("["):
        end = value.find("]")
        if end <= 1:
            return None
        literal, rest = value[1:end], value[end + 1:]
        try:
            address = ipaddress.ip_address(literal)
        except ValueError:
            return None
        if address.version != 6:
            return None
        hostname = str(address)
        port = None
        if rest:
            if not rest.startswith(":"):
                return None
            port = _parse_port(rest[1:])
            if port is None:
                return None
        return hostname, port
    if value.count(":") > 1:
        return None
    hostname, port = value, None
    if ":" in value:
        hostname, port_text = value.rsplit(":", 1)
        port = _parse_port(port_text)
        if port is None:
            return None
    if not hostname:
        return None
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        hostname = hostname.lower()
        if not _hostname_allowed(hostname):
            return None
    else:
        if address.version != 4:
            return None
        hostname = str(address)
    return hostname, port


def _same_hostname(left: str, right: str) -> bool:
    try:
        return ipaddress.ip_address(left) == ipaddress.ip_address(right)
    except ValueError:
        return left.lower() == right.lower()


def _origin_matches_host(origin: str, host) -> bool:
    if host is None:
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme != "http" or parts.username is not None or parts.password is not None:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    try:
        origin_port = parts.port
    except ValueError:
        return False
    if origin_port is not None and not (1 <= origin_port <= 65535):
        return False
    hostname = parts.hostname
    if not hostname:
        return False
    if not _same_hostname(hostname, host[0]):
        return False
    return (origin_port if origin_port is not None else 80) == (
        host[1] if host[1] is not None else 80)


def _tokens_equal(supplied, expected) -> bool:
    if not supplied or not expected:
        return False
    try:
        return secrets.compare_digest(str(supplied).encode("utf-8"),
                                      str(expected).encode("utf-8"))
    except (TypeError, ValueError):
        return False


def _static_dir() -> Path:
    """Folder UI web. Saat dibundel PyInstaller, file UI ada di _internal/app/static."""
    here = Path(__file__).parent / "static"
    if here.is_dir():
        return here
    base = Path(getattr(sys, "_MEIPASS", "")) / "app" / "static"
    return base if base.is_dir() else here


# JSON requests stay small.  Endpoints that carry one base64 image or audio
# file need enough room for a 5 MB file plus base64 overhead.
BODY_JSON_LIMIT = 1_000_000
BODY_UPLOAD_LIMIT = 8 * 1024 * 1024
OVERLAY_CHUNK_LIMIT = 64 * 1024 * 1024
UPLOAD_BODY_PATHS = frozenset({"/api/event/flyer", "/api/championship/flyer",
                               "/api/sound/horn/upload"})


def _body_limit(path: str) -> int:
    return BODY_UPLOAD_LIMIT if path in UPLOAD_BODY_PATHS else BODY_JSON_LIMIT


STATIC_DIR = _static_dir()


class EventBus:
    """Fan-out event engine ke banyak klien SSE."""

    def __init__(self) -> None:
        self._subs: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, event: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    pass


class AppContext:
    def __init__(self, cfg: Config, engine: Engine, storage, bus: EventBus):
        self.cfg = cfg
        self.engine = engine
        self.storage = storage
        self.bus = bus
        # --- Quick Race offline ------------------------------------------
        # Pemilik tunggal penyimpanan club dan mesin sesi. WAJIB di sini
        # (bukan per-request): handler HTTP dibuat ulang tiap koneksi,
        # sehingga state sesi akan hilang kalau disimpan di handler.
        self._club = None
        self._race = None
        self._cloud = None
        self._retired_stores = []
        # RLock: properti race membuat RaceEngine lewat properti club
        self._club_lock = threading.RLock()
        self.decoder_manager = None
        self.decoder_client = None
        self.updater = None
        # Set while a RaceEngine session belongs to an Event stage.  Event
        # results are archived in the event tables, never in Quick Race
        # history, so the Quick Race save/discard/reset routes check this.
        self.active_event = None
        # The session selected in the Event Timing tab before Start.  It is
        # persisted as stage.status == "active" in the Event document.
        self.event_stage = None
        # Armed sensor check-in: the next decoder passings mark an Event entry
        # checked in without starting a race.
        self.event_checkin = None
        self.update_pending = False
        self.guest_capture_until = 0.0
        self.guest_capture_result = None
        # --- v2: live display & post-race overlay timeline ------------------
        self._timeline = None            # TimelineRecorder for the active race
        self._timeline_pending = None    # {kind, meta} armed before mulai()
        self._overlay = None             # OverlayRenderManager (lazy)
        self._live_last_key = None
        self._live_last_at = 0.0
        # Dedicated SSE channel for live scoreboard payloads and overlay
        # config broadcasts so the timing event bus stays backward compatible.
        self.live_bus = EventBus()
        from .practice import PracticeRecorder
        self.practice = PracticeRecorder(on_close=self._persist_practice,
                                         idle_seconds=getattr(cfg, "idle_split_seconds", 120))
        self._last_practice_persist = 0.0
        self.start_time = time.time()
        try:
            self.reconcile_event_state()
        except Exception:
            # A damaged or legacy Event document must never stop the app from
            # starting.  The Event page still reports the problem per Event.
            pass
        previous_event = engine.on_event
        def event_holding():
            """True while Event timing or Event check-in owns the decoder."""
            active = self.active_event or {}
            selected = self.event_stage or {}
            armed = self.event_checkin or {}
            checkin_live = (bool(armed)
                            and time.time() < float(armed.get("until") or 0))
            return bool(active or selected or checkin_live)

        def handle_timing_event(event):
            # Practice is automatic while Quick Race is idle, but it must stay
            # silent while an Event timing session or Event check-in is using
            # the decoder.  Event check-in is not practice: it never records
            # laps or results.
            holding = event_holding()
            self.practice.tick(
                race_status=("race_started" if holding else self.race.status),
                track=self.race._track(),
                idle_seconds=getattr(self.cfg, "idle_split_seconds", 120))
            if event.get("kind") == "passing":
                self.club.observe_transponder(event["transponder_id"])
                active = self.active_event or {}
                armed = self.event_checkin
                if (armed and self.race.status == "idle"
                        and time.time() < float(armed.get("until") or 0)):
                    doc = self.club.event(str(armed.get("event_id") or ""))
                    if doc:
                        entry_id = _event_entry_for_transponder(
                            self.club, doc, event.get("transponder_id"))
                        entry = next((item for item in doc.get("entries") or []
                                      if str(item.get("id")) == entry_id), None)
                        armed_class = str(armed.get("class_id") or "")
                        class_cfg = next(
                            (item for item in (doc.get("classes") or [])
                             if str(item.get("id")) == str((entry or {}).get("class_id"))),
                            {})
                        sensor_on = class_cfg.get("checkin_sensor", True) is not False
                        class_ok = (not armed_class
                                    or str((entry or {}).get("class_id")) == armed_class)
                        if (entry and sensor_on and class_ok
                                and str(entry.get("status") or "") not in (
                                    "withdrawn", "rejected")):
                            entry["status"] = "checked_in"
                            entry["checked_in_at"] = time.time()
                            entry["checkin_source"] = "sensor"
                            entry["detected_at"] = time.time()
                            self.club.save_event(doc)
                            detected = armed.setdefault("detected_entry_ids", [])
                            if entry_id not in detected:
                                detected.append(entry_id)
                            self.bus.publish({
                                "kind": "event_checkin",
                                "at": time.time(),
                                "event_id": armed.get("event_id"),
                                "entry_id": entry_id,
                                "transponder_id": event.get("transponder_id"),
                            })
                # Active Timing session before Start: a passing only proves the
                # car is present.  It never starts lap timing or records a lap.
                selected = self.event_stage or {}
                if selected and self.race.status == "idle":
                    doc = self.club.event(str(selected.get("event_id") or ""))
                    if doc:
                        stage = next(
                            (item for item in (doc.get("stages") or [])
                             if str(item.get("id")) == str(selected.get("stage_id"))),
                            None)
                        entry_id = _event_entry_for_transponder(
                            self.club, doc, event.get("transponder_id"))
                        class_cfg = next(
                            (item for item in (doc.get("classes") or [])
                             if str(item.get("id")) == str(
                                 (stage or {}).get("class_id"))),
                            {})
                        sensor_on = class_cfg.get("checkin_sensor", True) is not False
                        entry = next(
                            (item for item in (doc.get("entries") or [])
                             if str(item.get("id")) == str(entry_id)), None)
                        if (stage and str(stage.get("status")) == "active"
                                and sensor_on and entry
                                and str(entry.get("id")) in {
                                    str(value) for value in
                                    (stage.get("entry_ids") or [])}
                                and str(entry.get("status") or "") not in
                                ("withdrawn", "rejected")
                                and not (str(entry.get("source") or "") == "online"
                                         and str(entry.get("status") or "") == "registered")
                                and not entry.get("race_checkin_at")):
                            entry["race_checkin_at"] = time.time()
                            self.club.save_event(doc)
                            self.bus.publish({
                                "kind": "event_race_checkin",
                                "at": time.time(),
                                "event_id": str(selected.get("event_id") or ""),
                                "stage_id": str(selected.get("stage_id") or ""),
                                "entry_id": str(entry.get("id") or ""),
                                "transponder_id": event.get("transponder_id"),
                            })
                capturing = (self.race.status == "idle" and
                             time.monotonic() < self.guest_capture_until)
                if capturing:
                    self.guest_capture_until = 0.0
                    self.guest_capture_result = {"transponder": int(event["transponder_id"]),
                                                 "at": time.time()}
                    if self._cloud is not None:
                        self._cloud.wake.set()
                practice_result = None
                if (self.race.status == "idle" and not capturing
                        and not holding):
                    member = self.club.member_for_transponder(event.get("transponder_id"))
                    practice_result = self.practice.record(
                        event.get("transponder_id"), event.get("decoder_timecode"),
                        member=member,
                        rssi=event.get("rssi"), mer=event.get("mer"),
                        signal=event.get("signal"), hit_count=event.get("hit_count"),
                        dur_us=event.get("pass_duration_us"),
                    )
                    self._maybe_persist_practice()
                result = None if capturing else self.race.catat(event["transponder_id"],
                                         decoder_ts=event.get("decoder_timecode"),
                                         rssi=event.get("rssi"), mer=event.get("mer"),
                                         signal=event.get("signal"),
                                         hit_count=event.get("hit_count"),
                                         dur_us=event.get("pass_duration_us"))
                # One authoritative event per raw decoder passing.  The UI
                # uses this for the immediate beep in both practice and race;
                # its result must come from the active recorder in practice.
                self.bus.publish({"kind": "race_passing", "at": time.time(),
                                  "source": "practice" if self.race.status == "idle" else "race",
                                  "transponder_id": event.get("transponder_id"),
                                  "driver": event.get("driver") or "",
                                  "decoder_timecode": event.get("decoder_timecode"),
                                  "result": ({"status": "registration", "skip": True} if capturing else
                                             practice_result if self.race.status == "idle" else (result or {}))})
                self._publish_live_state()
            elif event.get("kind") == "noise":
                self.race.observe_clock(event.get("timecode"))
            elif event.get("kind") == "clock_reset":
                self.race.clock_reset()
                self.practice.clock_reset()
            if previous_event:
                previous_event(event)
        def route_event(event):
            if event.get("kind") not in ("passing", "noise", "clock_reset"):
                if previous_event:
                    previous_event(event)
                return
            if event.get("kind") == "noise":
                self.bus.publish({
                    "kind": "decoder_noise",
                    "at": time.time(),
                    "noise_power": event.get("noise_power"),
                    "dc_offset": event.get("dc_offset"),
                    "frames_received": event.get("frames_received"),
                    "frames_processed": event.get("frames_processed"),
                    "jitter_p95_ms": event.get("jitter_p95_ms"),
                    "timecode": event.get("timecode"),
                })
            # All paths acquire club before practice, including account
            # switches. This keeps callbacks from saving into the next club.
            with self._club_lock:
                handle_timing_event(event)
        engine.on_event = route_event

    def _event_holding(self) -> bool:
        """Decoder is owned by Event timing or Event check-in."""
        selected = self.event_stage or {}
        armed = self.event_checkin or {}
        checkin_live = (bool(armed)
                        and time.time() < float(armed.get("until") or 0))
        return bool(self.active_event or selected or checkin_live)

    def _maybe_persist_practice(self) -> None:
        """Checkpoint an active practice session for periodic cloud upload."""
        now = time.time()
        if now - self._last_practice_persist < 15:
            return
        sessions = self.practice.snapshot().get("active_sessions") or []
        if not sessions:
            return
        self._last_practice_persist = now
        for session in sessions:
            if any((session.get("laps") or {}).values()):
                try:
                    self._persist_practice(session)
                except Exception:
                    # The next checkpoint retries. Storage problems must not
                    # suppress the incoming passing event or stop timing.
                    self._last_practice_persist = 0

    def _persist_practice(self, session: dict) -> None:
        """Save idle practice locally with stable driver/transponder identity."""
        # Closed recorder sessions already contain an immutable identity
        # snapshot. Keep it intact so later transponder reassignment does
        # not rename historical practice data. The fallback supports old
        # snapshots produced by pre-v2 recorder instances.
        drivers = list(session.get("drivers") or [])
        if not drivers:
            for transponder, laps in (session.get("laps") or {}).items():
                member = self.club.member_for_transponder(transponder) or {}
                drivers.append({
                    "transponder": int(transponder),
                    "driver_id": member.get("id"),
                    "driver": member.get("name") or f"TP {transponder}",
                    "nickname": member.get("nick") or "",
                    "class": member.get("kelas") or "",
                    "laps_ms": list(laps or []),
                    "best_ms": min(laps) if laps else None,
                })
        session = dict(session, drivers=drivers, schema_version=2,
                       identity_captured=bool(session.get("identity_captured", True)))
        try:
            self.club.simpan_practice(session)
            if self._cloud is not None:
                self._cloud.wake.set()
        except Exception as exc:
            self.engine.log("warning", f"Practice lokal gagal disimpan: {exc}")
            raise

    def tick(self) -> None:
        """Advance practice/race clocks even when no browser polls the API."""
        with self._club_lock:
            self._tick_locked()

    def _tick_locked(self) -> None:
        if self.race.status == "idle":
            active = next((t for t in self.club.tracks() if t.get("active")), None)
            if active:
                self.race.set_track(active["id"])
                self.cfg.track_name = active["name"]
            else:
                self.race.track_id = None
                self.cfg.track_name = ""
        self.practice.tick(
            race_status=("race_started" if self._event_holding() else self.race.status),
            track=self.race._track(),
            idle_seconds=getattr(self.cfg, "idle_split_seconds", 120))
        self._maybe_persist_practice()
        self._publish_live_state()

    @property
    def club(self):
        with self._club_lock:
            if self._club is None:
                from .club import ClubStore
                self._club = ClubStore(self.cloud.database_path())
            return self._club

    def _publish_race_event(self, event: dict) -> None:
        """Siarkan event RaceEngine lewat SSE tanpa menunggu polling klien."""
        race = self._race
        if race is None:
            return
        self.bus.publish({
            "kind": "race_event",
            "at": time.time(),
            "session_id": race.session_id,
            "status": race.status,
            "cfg": dict(race.cfg),
            "practice": bool((self.active_event or {}).get("mode") == "practice"),
            "event": event,
        })
        # v2: record the replayable timeline while timing runs (no rendering).
        try:
            recorder = self._ensure_timeline(race)
            if recorder is not None:
                recorder.record_event(event)
                self._capture_timeline()
        except Exception:
            # A timeline failure must never disturb live timing.
            pass
        self._publish_live_state()

    # -- v2: live display + overlay timeline -----------------------------
    def _live_state_unlocked(self):
        """Return ``(mode, payload)`` without taking ``_club_lock``.

        Safe to call while ``race.lock`` is held (event callbacks) so a live
        subscriber can never deadlock the timing engine.
        """
        from .live import live_payload
        race = self._race
        practice = self.practice.snapshot()
        if race is None:
            return live_payload(
                {"status": "idle"}, practice, self.cfg.track_name,
                active_event=getattr(self, "active_event", None))
        snap = race.snapshot()
        return live_payload(snap, practice, self.cfg.track_name,
                            finished_at=race.akhir_wall,
                            active_event=getattr(self, "active_event", None))

    def _publish_live_state(self, force: bool = False):
        """Broadcast the shared live scoreboard payload over SSE (throttled)."""
        try:
            mode, payload = self._live_state_unlocked()
        except Exception:
            return None
        now = time.time()
        key_data = {k: v for k, v in payload.items()
                    if k not in ("server_time", "elapsed_ms", "remaining_ms",
                                 "countdown_ends_at", "countdown_remaining_ms")}
        try:
            key = (mode, json.dumps(key_data, sort_keys=True, default=str))
        except Exception:
            key = (mode, repr(key_data))
        status = str(payload.get("status") or "")
        changed = key != self._live_last_key
        racing = status in ("live", "countdown", "paused")
        interval = 0.75
        if not force and not changed and not (
                racing and now - self._live_last_at >= interval):
            return None
        self._live_last_key = key
        self._live_last_at = now
        event = {"kind": "live_state", "at": now, "mode": mode, "payload": payload}
        self.live_bus.publish(event)
        return event

    def _ensure_timeline(self, race=None):
        if self._timeline is not None:
            return self._timeline
        race = race if race is not None else self._race
        if race is None:
            return None
        from .timeline import TimelineRecorder
        pending = self._timeline_pending or {}
        kind = pending.get("kind") or ("event" if self.active_event else "quick")
        self._timeline = TimelineRecorder(
            kind=kind, session_id=race.session_id, cfg=dict(race.cfg),
            meta=pending.get("meta") or {})
        return self._timeline

    def _prepare_timeline(self, kind: str, meta: Optional[dict] = None) -> None:
        """Arm a fresh timeline before RaceEngine.mulai() emits countdown."""
        self._timeline = None
        self._timeline_pending = {
            "kind": kind if kind in ("quick", "event") else "quick",
            "meta": dict(meta or {}),
        }

    def _discard_timeline(self) -> None:
        self._timeline = None
        self._timeline_pending = None

    def _capture_timeline(self, force: bool = False) -> None:
        recorder = self._timeline
        if recorder is None or self._race is None:
            return
        try:
            _, payload = self._live_state_unlocked()
            recorder.capture(payload, force=force)
        except Exception:
            pass

    def _save_timeline(self, scope: str, ref_id: str, sub_id: str = ""):
        """Persist the active timeline for a saved race/event stage."""
        recorder = self._timeline
        race = self._race
        if recorder is None:
            if race is None or race.status == "idle" or not self._timeline_pending:
                return None
            recorder = self._ensure_timeline(race)
        if recorder is None:
            return None
        try:
            _, payload = self._live_state_unlocked()
            recorder.capture(payload, force=False)
            data = recorder.to_payload()
        except Exception:
            return None
        try:
            summary = self.club.save_timeline(scope, ref_id, sub_id, data)
        except Exception:
            return None
        self._timeline = None
        self._timeline_pending = None
        return summary

    @property
    def overlay(self):
        with self._club_lock:
            if self._overlay is None:
                from .overlay import OverlayRenderManager
                self._overlay = OverlayRenderManager(self)
            return self._overlay

    @property
    def race(self):
        with self._club_lock:
            if self._race is None:
                from .race import RaceEngine
                race = RaceEngine(self.club)
                race.on_event = self._publish_race_event
                self._race = race
            return self._race

    @property
    def cloud(self):
        with self._club_lock:
            if self._cloud is None:
                from .cloud import CloudService
                from .config import default_data_dir
                self._cloud = CloudService(default_data_dir(), self.switch_database, self.can_refresh,
                                           live_snapshot=self.public_live_snapshot)
            return self._cloud

    def public_live_snapshot(self):
        from .live import live_payload
        with self._club_lock:
            race = self.race.snapshot()
            return live_payload(race, self.practice.snapshot(),
                                self.cfg.track_name, finished_at=self.race.akhir_wall,
                                active_event=getattr(self, "active_event", None))

    def switch_database(self, path):
        from .club import ClubStore
        with self._club_lock:
            race = self._race
            if race:
                with race.lock:
                    if race.status != "idle":
                        raise ValueError("Simpan atau buang sesi race sebelum mengganti akun/club")
            # Flush practice sessions before replacing the store.  A recorder
            # session belongs to the selected club and must never leak into
            # the next account when the operator changes club.
            if self.practice:
                self.practice.close_all("club_changed")
                if self.practice.snapshot()["pending_persistence"]:
                    raise ValueError("Practice belum tersimpan. Coba lagi setelah penyimpanan pulih")
                from .practice import PracticeRecorder
                self.practice = PracticeRecorder(on_close=self._persist_practice,
                    idle_seconds=getattr(self.cfg, "idle_split_seconds", 120))
            if self._club:
                self._retired_stores.append(self._club)
            self._club = ClubStore(path)
            self._race = None
            self._discard_timeline()
            self._live_last_key = None

    def can_refresh(self, path):
        with self._club_lock:
            return not (self._club and self._club.path == path and self._race and self._race.status != "idle")

    def sync_active_event_stage(self) -> bool:
        """Move the active Event stage to review when the race auto-finished.

        The race engine owns ``status == "done"``; Event owns its stage card.
        Without this bridge an auto-finish left the stage at ``live``, which
        disabled Stop, Save, Reset and Start in the Timing tab.
        """
        active = getattr(self, "active_event", None) or {}
        event_id = str(active.get("event_id") or "")
        stage_id = str(active.get("stage_id") or "")
        if not event_id or not stage_id:
            return False
        try:
            if self.race.status != "done":
                return False
        except Exception:
            return False
        event = self.club.event(event_id)
        if not event:
            return False
        stage = next((item for item in event.get("stages") or []
                      if str(item.get("id")) == stage_id), None)
        if not stage:
            return False
        if str(stage.get("status") or "") != "live":
            if str(stage.get("status") or "") == "review":
                active["stage_status"] = "review"
            return False
        stage["status"] = "review"
        stage["active_at"] = stage.get("active_at") or time.time()
        self.club.save_event(event)
        active["stage_status"] = "review"
        self.bus.publish({"kind": "event_stage_sync", "at": time.time(),
                          "event_id": event_id, "stage_id": stage_id,
                          "stage_status": "review"})
        return True

    def reconcile_event_state(self) -> None:
        """Recover Event cards after a crash or a killed timing session.

        RaceEngine state is in memory, so a stage left ``live``/``active`` by
        a previous process cannot be resumed.  Return it to ``ready`` and let
        the normal readiness promotion reopen the next valid session.
        """
        from .events import EventError, promote_ready_stages, refresh_event_status
        for event in self.club.events(archived=False):
            try:
                changed = False
                for stage in event.get("stages") or []:
                    status = str(stage.get("status") or "")
                    if (status in ("live", "active")
                            or (status == "review" and not stage.get("result_id"))):
                        stage["status"] = "ready"
                        stage["active_at"] = None
                        stage["race_started_at"] = None
                        changed = True
                if not changed:
                    continue
                promote_ready_stages(event)
                refresh_event_status(event)
                self.club.save_event(event)
            except (EventError, ValueError, TypeError):
                # A damaged or legacy Event must not block reconciling the
                # other Events stored in the same club database.
                continue


def _event_ms(value):
    if value in (None, ""):
        return None
    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError, OverflowError):
        return None


def _event_track(store, event: dict) -> dict:
    track = event.get("track") or {}
    local_id = str(track.get("local_id") or "")
    if local_id:
        found = store.track(local_id)
        if found:
            return found
    name = str(track.get("name") or "").strip()
    if name:
        found = next((item for item in store.tracks()
                      if str(item.get("name") or "").strip().casefold() == name.casefold()),
                     None)
        if found:
            return found
    raise ValueError("Track Event belum tersedia di aplikasi. Pilih track lokal dulu.")


def _event_peserta(store, event: dict, stage: dict) -> list:
    members = {str(member["id"]): member for member in store.members()}
    entries = {str(entry["id"]): entry for entry in (event.get("entries") or [])}
    output = []
    for entry_id in stage.get("entry_ids") or []:
        entry = entries.get(str(entry_id))
        if not entry:
            raise ValueError("Peserta sesi tidak ditemukan di Event")
        member_id = str(entry.get("member_id") or "")
        member = members.get(member_id)
        transponder = entry.get("transponder")
        if transponder in (None, ""):
            options = list((member or {}).get("transponder") or [])
            if len(options) != 1:
                raise ValueError(f"Pilih transponder untuk {entry.get('name') or 'peserta'}")
            transponder = options[0]
        if not member and transponder in (None, ""):
            raise ValueError(f"{entry.get('name') or 'Peserta'} belum punya transponder")
        output.append({"uid": str(entry_id), "member_id": member_id,
                       "name": str(entry.get("name") or (member or {}).get("name") or ""),
                       "nick": str(entry.get("nick") or (member or {}).get("nick") or ""),
                       "transponder": transponder})
    return output


def _event_race_cfg(event: dict, stage: dict, phase: dict) -> dict:
    name = f"{event.get('name') or 'Event'} - {stage.get('name') or 'Sesi'}"
    class_name = next(
        (str(item.get("name") or "") for item in (event.get("classes") or [])
         if str(item.get("id")) == str(stage.get("class_id"))), "")
    return {"name": name[:100], "target": phase["target"],
            "value": phase["value"], "rank": phase["rank"],
            "start_mode": phase.get("start_mode") or "grid",
            "cd": phase.get("cd") or 5,
            "sound": phase.get("sound", True),
            "random_go": phase.get("random_go", False),
            "lap_finish_mode": phase.get("lap_finish_mode") or "current_lap",
            "stagger_mode": phase.get("stagger_mode") or "manual",
            "stagger_gap_ms": phase.get("stagger_gap_ms") or 10000,
            "preset_id": phase.get("preset_id"),
            "class_id": str(stage.get("class_id") or ""),
            "class_name": class_name}


def _event_entry_for_driver(event: dict, driver: dict) -> str:
    entry_ids = {str(entry.get("id")) for entry in (event.get("entries") or [])}
    uid = str(driver.get("uid") or "")
    if uid in entry_ids:
        return uid
    member_id = str(driver.get("member_id") or "")
    return next((str(entry.get("id")) for entry in (event.get("entries") or [])
                 if str(entry.get("member_id") or "") == member_id), "")


def _event_entry_for_transponder(store, event: dict, transponder) -> str:
    """Map a decoder transponder to one Event entry.

    Direct entry transponders win; a member garage transponder is the
    fallback so an Entry does not need to duplicate the garage value.
    """
    text = str(transponder if transponder is not None else "")
    if not text:
        return ""
    for entry in event.get("entries") or []:
        if str(entry.get("transponder") or "") == text:
            return str(entry.get("id") or "")
    member = store.member_for_transponder(transponder)
    member_id = str((member or {}).get("id") or "")
    if not member_id:
        return ""
    return next((str(entry.get("id") or "") for entry in event.get("entries") or []
                 if str(entry.get("member_id") or "") == member_id), "")


def _event_rows_from_race(event: dict, stage: dict, snapshot: dict) -> list:
    from .events import _row_status as event_row_status, phase_for_stage
    allowed = {str(value) for value in (stage.get("entry_ids") or [])}
    phase = phase_for_stage(event, stage)
    rows = []
    for index, driver in enumerate(snapshot.get("klasemen") or [], 1):
        entry_id = _event_entry_for_driver(event, driver)
        if entry_id not in allowed:
            continue
        row = {
            "entry_id": entry_id,
            "position": driver.get("pos") or index,
            "status": str(driver.get("result_status") or "").upper(),
            "best_ms": _event_ms(driver.get("best_ms")),
            "total_ms": _event_ms(driver.get("total_ms")),
            "laps": int(driver.get("n_lap") or 0),
            "top3_ms": _event_ms(driver.get("top3_ms")),
            "top5_ms": _event_ms(driver.get("top5_ms")),
            "consecutive_ms": _event_ms(driver.get("consecutive_ms")),
            "consecutive5_ms": _event_ms(driver.get("consecutive5_ms")),
        }
        # Event phase contract: DSQ folds into DNQ and time target has no DNF.
        row["status"] = event_row_status(row, phase)
        rows.append(row)
    return rows


def _event_laps_from_race(event: dict, stage: dict, snapshot: dict,
                          track_id: Optional[str]) -> list:
    allowed = {str(value) for value in (stage.get("entry_ids") or [])}
    laps = []
    for driver in snapshot.get("peserta") or []:
        entry_id = _event_entry_for_driver(event, driver)
        if entry_id not in allowed:
            continue
        meta = driver.get("lap_meta") or []
        for index, lap_ms in enumerate(driver.get("laps") or []):
            item = meta[index] if index < len(meta) and isinstance(meta[index], dict) else {}
            source = str(item.get("source") or "decoder")
            valid = item.get("valid")
            if valid is None:
                valid = source not in ("estimated", "synthetic")
            laps.append({
                "entry_id": entry_id,
                "account_id": driver.get("account_id") or None,
                "track_id": track_id,
                "lap_no": index + 1,
                "lap_ms": lap_ms,
                "source": source,
                "valid": bool(valid),
            })
    return laps


def _event_state(store, event_id: str):
    from .events import (EventError, event_standings, normalize_format,
                         qualifying_standings)
    event = store.event(event_id)
    if not event:
        raise ValueError("Event tidak ditemukan")
    # Stored documents are validated on read.  Legacy heat / 2h-final Events
    # are rejected with a clear message instead of being migrated or opened
    # read-only.
    normalize_format(event.get("format"))
    results = store.event_stage_results(event_id)
    by_stage = {str(result.get("stage_id")): result.get("rows") or []
                for result in results}
    try:
        standings = event_standings(event, by_stage)
    except EventError:
        standings = []
    try:
        qualifying = qualifying_standings(event, by_stage)
    except EventError:
        qualifying = []
    return event, results, by_stage, standings, qualifying


def _project_event_public(store, event: dict) -> dict:
    """Refresh the anonymous-safe live results snapshot for an Event."""
    from .events import project_public_results
    event_id = str(event.get("id") or "")
    results = store.event_stage_results(event_id)
    by_stage = {str(result.get("stage_id")): result.get("rows") or []
                for result in results}
    laps = store.event_laps(event_id, valid_only=True)
    return project_public_results(event, by_stage, laps)


def _reset_unfinished_event_stages(event: dict) -> bool:
    """Return active/live/uncommitted review cards to a resumable state."""
    changed = False
    for stage in event.get("stages") or []:
        status = str(stage.get("status") or "")
        if status in ("active", "live") or (
                status == "review" and not stage.get("result_id")):
            stage["status"] = "ready" if stage.get("entry_ids") else "planned"
            stage["active_at"] = None
            stage["race_started_at"] = None
            changed = True
    return changed


def _release_event_timing(ctx, event_id: str,
                          reason: str = "Event dihentikan") -> bool:
    """Safely discard an Event's in-memory race and release decoder locks."""
    event_id = str(event_id)
    released = False
    active = getattr(ctx, "active_event", None) or {}
    if str(active.get("event_id") or "") == event_id:
        race = ctx.race
        try:
            if race.status in ("live", "paused", "countdown"):
                race.selesai(reason)
            if race.status == "done":
                race.buang()
                race.reset()
        except (ValueError, AttributeError):
            try:
                if race.status not in ("idle",):
                    race.reset()
            except (ValueError, AttributeError):
                pass
        ctx.active_event = None
        try:
            ctx._discard_timeline()
            ctx._publish_live_state(force=True)
        except Exception:
            pass
        released = True
    selected = getattr(ctx, "event_stage", None) or {}
    if str(selected.get("event_id") or "") == event_id:
        ctx.event_stage = None
        released = True
    armed = getattr(ctx, "event_checkin", None) or {}
    if str(armed.get("event_id") or "") == event_id:
        ctx.event_checkin = None
        released = True
    return released


def _overlay_check_target(ctx, scope: str, ref_id: str, sub_id: str = "",
                          *, require_saved: bool = False) -> tuple[str, str, str]:
    """Validate an overlay target; raises ValueError/LookupError/PermissionError."""
    from .events import EventError, SAVED_STAGE_STATUSES, find_stage
    from .overlay import OverlayError, scope_key
    try:
        scope, ref_id, sub_id = scope_key(scope, ref_id, sub_id)
    except OverlayError as exc:
        raise ValueError(str(exc))
    if scope == "race":
        if not ctx.club.race(ref_id):
            raise LookupError("Sesi tidak ditemukan")
        return scope, ref_id, sub_id
    event = ctx.club.event(ref_id)
    if not event:
        raise LookupError("Event tidak ditemukan")
    try:
        stage = find_stage(event, sub_id)
    except EventError as exc:
        raise LookupError(str(exc))
    if require_saved:
        saved = (str(stage.get("status") or "") in SAVED_STAGE_STATUSES
                 and bool(ctx.club.event_stage_result(ref_id, sub_id)))
        if not saved:
            raise PermissionError("Simpan hasil sesi terlebih dahulu")
    return scope, ref_id, sub_id


def _event_progress_saved(store, event: dict) -> bool:
    from .events import SAVED_STAGE_STATUSES
    event_id = str(event.get("id") or "")
    if any(str(stage.get("status") or "") in SAVED_STAGE_STATUSES
           for stage in (event.get("stages") or [])):
        return True
    return bool(store.event_stage_results(event_id))


def make_handler(ctx: AppContext):
    cfg = ctx.cfg
    engine = ctx.engine

    class Handler(BaseHTTPRequestHandler):
        server_version = f"YurLaps/{APP_VERSION}"
        protocol_version = "HTTP/1.1"


        # -- util ---------------------------------------------------------
        def log_message(self, fmt, *args):  # senyap di konsol
            pass

        def _token_ok(self, qs: dict, allow_public: bool = False) -> bool:
            token = (cfg.access_token or "").strip()
            if not token or allow_public:
                return True
            supplied = (qs.get("t", [""])[0]
                        or self.headers.get("X-YurLaps-Token", "")
                        or self.headers.get("X-StintLab-Token", "")
                        or self.headers.get("Authorization", "").replace("Bearer ", "")
                        or self._cookie_token())
            return _tokens_equal(supplied, token)

        def _cookie_token(self) -> str:
            """Token dari cookie sesi (dipasang lewat POST /api/session)."""
            raw = self.headers.get("Cookie", "") or ""
            for part in raw.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "yurlaps_token" and v:
                    return unquote(v.strip())
            return ""

        def _send(self, code: int, body: bytes, ctype: str,
                  extra: Optional[dict] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Access-Control-Allow-Headers",
                                 "Content-Type, X-YurLaps-Token, X-StintLab-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, obj, code: int = 200) -> None:
            if (normalize_language(getattr(cfg, "ui_language", "id")) == "en"
                    and isinstance(obj, dict)):
                obj = dict(obj)
                if isinstance(obj.get("error"), str):
                    obj["error"] = translate(obj["error"], "en")
                if isinstance(obj.get("message"), str):
                    obj["message"] = translate(obj["message"], "en")
                if isinstance(obj.get("reason"), str):
                    obj["reason"] = translate(obj["reason"], "en")
                if isinstance(obj.get("problems"), list):
                    obj["problems"] = [translate(item, "en")
                                       if isinstance(item, str) else item
                                       for item in obj["problems"]]
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _err(self, code: int, msg: str) -> None:
            self._json({"ok": False, "error": msg}, code)

        def _body_json(self, limit: int = BODY_JSON_LIMIT) -> dict:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return {}
            if length <= 0 or length > limit:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return {}

        def _host_info(self):
            values = self.headers.get_all("Host") or []
            if len(values) != 1:
                return None
            return _parse_host_header(values[0])

        def _host_ok(self) -> bool:
            return self._host_info() is not None

        def _origin_ok(self) -> bool:
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return False
            origins = self.headers.get_all("Origin") or []
            if len(origins) > 1:
                return False
            origin = origins[0] if origins else ""
            host = self._host_info()
            if host is None:
                return False
            if not origin:
                return True
            return _origin_matches_host(origin, host)

        def _cloud_local(self):
            host = self._host_info()
            return ipaddress.ip_address(self.client_address[0]).is_loopback and \
                host is not None and \
                host[0] in ("localhost", "127.0.0.1", "::1") and self._origin_ok()

        # -- routing ------------------------------------------------------
        def do_OPTIONS(self):
            if not self._host_ok():
                return self._err(403, "Host tidak diizinkan")
            if not self._origin_ok():
                return self._err(403, "Origin tidak diizinkan")
            self._send(204, b"", "text/plain")

        def do_GET(self):
            from .events import EventError
            try:
                return self._do_GET()
            except EventError as exc:
                return self._err(400, str(exc))

        def _do_GET(self):
            if not self._host_ok():
                return self._err(403, "Host tidak diizinkan")
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path.startswith("/api/") and not self._origin_ok():
                return self._err(403, "Origin tidak diizinkan")
            if path.startswith("/api/cloud/") and not self._cloud_local():
                return self._err(403, "Akun hanya dapat dikelola di komputer YurLaps")
            if path == "/api/health":
                return self._json({
                    "ok": True, "app": "YurLaps", "version": APP_VERSION,
                    "session": engine.session_name,
                    "track": cfg.track_name,
                    "decoder_online": engine.decoder_online,
                    "drivers": len(engine.drivers),
                    "started_at": ctx.start_time,
                })

            if path == "/api/session":
                want = (cfg.access_token or "").strip()
                return self._json({"ok": True, "required": bool(want)})

            if path.startswith("/api/") and not self._token_ok(qs):
                return self._err(401, "Token akses salah. Buka URL dengan ?t=<token>.")

            if path == "/api/sound/horn":
                from .config import default_data_dir
                horn = default_data_dir() / "sounds" / "custom-horn.mp3"
                if not horn.is_file():
                    return self._err(404, "Horn kustom belum dipasang")
                return self._send(200, horn.read_bytes(), "audio/mpeg",
                                  {"Cache-Control": "no-cache"})

            if path == "/api/i18n":
                tables = i18n_dictionary(getattr(cfg, "ui_language", "id"))
                return self._json({"ok": True, **tables})

            if path == "/api/state":
                snap = engine.snapshot()
                snap["ok"] = True
                snap["stats"] = ctx.storage.stats() if ctx.storage else {}
                snap["online"] = {
                    "enabled": cfg.online_enabled,
                    "url": cfg.online_url,
                    "last_ok": getattr(ctx, "_online_last_ok", None),
                }
                try:
                    port = self.server.server_address[1]
                except Exception:
                    port = cfg.port
                snap["lan_urls"] = lan_urls(port, cfg.access_token)
                if ctx.decoder_manager is not None:
                    snap["decoder"]["manager"] = ctx.decoder_manager.status.to_dict()
                    snap["decoder"]["manager"]["available"] = (
                        ctx.decoder_manager.find_decoder() is not None)
                if ctx.updater is not None:
                    snap["update"] = ctx.updater.info()
                ctx.tick()
                snap["practice"] = ctx.practice.snapshot()
                snap["active_event"] = getattr(ctx, "active_event", None)
                # nilai yang dipakai halaman Decoder (jangan menebak di UI)
                names = {tp: m.get("nick") or m["name"] for m in ctx.club.members()
                         if m.get("status") == "active" for tp in m["transponder"]}
                snap["decoder"]["passes"] = [dict(p, driver=names.get(p["transponder_id"], p.get("driver", "")))
                                              for p in snap["decoder"]["passes"]]
                snap["decoder"]["gain"] = cfg.decoder_gain
                snap["decoder"]["name"] = "YurLaps Decoder"
                snap["decoder"]["selected_serial"] = cfg.decoder_device_serial
                visible_devices = list(snap["decoder"].get("device", {}).get("devices", []))
                selected_serial = cfg.decoder_device_serial
                if selected_serial and not any(d.get("serial") == selected_serial for d in visible_devices):
                    visible_devices.append({"serial": selected_serial,
                                            "name": "YurLaps Decoder",
                                            "selectable": False,
                                            "present": False,
                                            "problem": "Tersimpan · menunggu perangkat terdeteksi"})
                snap["decoder"]["devices"] = [
                    dict(device,
                         gain=(cfg.decoder_devices.get(device["serial"]) or {}).get(
                             "gain", cfg.decoder_gain),
                         active=device["serial"] == cfg.decoder_device_serial and
                                bool((cfg.decoder_devices.get(device["serial"]) or {}).get("enabled")))
                    for device in visible_devices]
                snap["settings"].update({
                    "track_name": cfg.track_name,
                    "event_name": cfg.event_name,
                    "zmq_endpoint": cfg.zmq_endpoint,
                    "port": cfg.port,
                    "ui_language": normalize_language(
                        getattr(cfg, "ui_language", "id")),
                })
                return self._json(snap)

            if path == "/api/device":
                from .devices import device_payload, windows_driver_help
                payload = device_payload(cfg.driver_vid, cfg.driver_pid)
                return self._json({
                    "ok": True, "device": payload,
                    "decoder_args": cfg.effective_decoder_args(),
                    "decoder_gain": cfg.decoder_gain,
                    "can_install": payload["can_install"],
                    "install_reason": payload["install_reason"],
                    "help": windows_driver_help(),
                    "platform": os.name,
                })

            if path == "/api/update":
                if ctx.updater is None:
                    return self._json({"ok": False, "error": "updater tidak aktif"})
                return self._json({"ok": True, "update": ctx.updater.info()})

            if path == "/api/cloud/status":
                from .cloud_entities import conflicts
                # Acquire context before store everywhere, including polling.
                # Re-entering ctx.club while holding its lock inverts tick's order.
                with ctx._club_lock:
                    store = ctx.club
                    with store.lock:
                        pending = conflicts(store)
                return self._json({"ok": True, "cloud": ctx.cloud.status(), "conflicts": pending})

            if path == "/api/sound/settings":
                keys = ("sound_passing", "sound_ignore", "sound_countdown",
                        "horn_enabled", "horn_file",
                        "announce_driver", "announce_position_change", "announce_best_lap",
                        "announce_position_mode", "announce_lap", "announce_best_lap_mode",
                        "announce_best_lap_every", "announce_last_lap", "announce_finish",
                        "announce_practice_lap", "announce_time_up", "announce_remaining_scope",
                        "tts_rate", "tts_voice", "tts_language",
                        "beep_volume", "beep_duration_ms")
                return self._json({"ok": True, "settings": {k: getattr(cfg, k) for k in keys}})

            if path == "/api/tts/status":
                from . import tts
                return self._json({"ok": True, **tts.status(cfg)})

            # ---------------- Quick Race (offline) ----------------
            if path == "/api/club":
                return self._json({"ok": True, "club": ctx.club.club(),
                                   "ringkasan": ctx.club.ringkasan()})

            if path == "/api/club/bootstrap":
                # satu panggilan untuk semua yang dibutuhkan UI
                return self._json({
                    "ok": True,
                    "language": normalize_language(
                        getattr(cfg, "ui_language", "id")),
                    "club": ctx.club.club(),
                    "cloud": ctx.cloud.status(),
                    "tracks": ctx.club.tracks(),
                    "members": ctx.club.members(),
                    "classes": ctx.club.classes(),
                    "presets": ctx.club.presets(),
                    "ringkasan": ctx.club.ringkasan(),
                    "race": ctx.race.snapshot(),
                    "practice": ctx.practice.snapshot(),
                    "active_event": getattr(ctx, "active_event", None),
                })

            if path == "/api/tracks":
                return self._json({"ok": True, "tracks": ctx.club.tracks()})

            if path == "/api/members":
                return self._json({"ok": True, "members": ctx.club.members()})

            if path == "/api/classes":
                return self._json({
                    "ok": True,
                    "classes": ctx.club.classes(
                        include_inactive=str((qs.get("include_inactive")
                                              or [""])[0]).lower()
                        in ("1", "true", "yes")),
                })


            if path == "/api/guest/capture":
                result = ctx.guest_capture_result
                if result:
                    member = ctx.club.member_for_transponder(result["transponder"])
                    return self._json({"ok": True, "state": "captured", "capture": result,
                                       "profile": member})
                return self._json({"ok": True,
                                   "state": "waiting" if time.monotonic() < ctx.guest_capture_until else "idle"})

            if path == "/api/presets":
                return self._json({"ok": True, "presets": ctx.club.presets()})

            if path == "/api/live/state":
                ctx.race.cek_waktu()
                ctx.sync_active_event_stage()
                mode, payload = ctx._live_state_unlocked()
                return self._json({"ok": True, "mode": mode, "payload": payload})

            if path == "/api/overlay/config":
                from .overlay import encoder_status, overlay_config_payload
                return self._json({"ok": True,
                                   "config": overlay_config_payload(cfg),
                                   "encoder": encoder_status()})

            if path == "/api/overlay/status":
                from .overlay import overlay_status
                scope = (qs.get("scope") or [""])[0]
                ref_id = (qs.get("ref_id") or qs.get("id") or [""])[0]
                sub_id = (qs.get("stage_id") or [""])[0]
                try:
                    scope, ref_id, sub_id = _overlay_check_target(
                        ctx, scope, ref_id, sub_id, require_saved=True)
                    payload = overlay_status(ctx, scope, ref_id, sub_id)
                except ValueError as exc:
                    return self._err(400, str(exc))
                except LookupError as exc:
                    return self._err(404, str(exc))
                except PermissionError as exc:
                    return self._err(409, str(exc))
                return self._json({"ok": True, **payload})

            if path == "/api/overlay/video":
                from .overlay import overlay_video_path
                scope = (qs.get("scope") or [""])[0]
                ref_id = (qs.get("ref_id") or qs.get("id") or [""])[0]
                sub_id = (qs.get("stage_id") or [""])[0]
                try:
                    scope, ref_id, sub_id = _overlay_check_target(
                        ctx, scope, ref_id, sub_id, require_saved=True)
                    target = overlay_video_path(ctx, scope, ref_id, sub_id)
                except ValueError as exc:
                    return self._err(400, str(exc))
                except LookupError as exc:
                    return self._err(404, str(exc))
                except PermissionError as exc:
                    return self._err(409, str(exc))
                if target is None:
                    return self._err(404, "Video overlay belum dibuat")
                meta = ctx.club.overlay_video(scope, ref_id, sub_id) or {}
                name = Path(str(meta.get("file_name") or target.name)).name
                return self._send(200, target.read_bytes(), "video/mp4", {
                    "Content-Disposition": f'attachment; filename="{name}"',
                })

            if path.startswith("/api/overlay/job/") and path.endswith("/script"):
                job_id = path[len("/api/overlay/job/"):-len("/script")].strip("/")
                try:
                    return self._json(ctx.overlay.script(job_id))
                except ValueError as exc:
                    return self._err(404, str(exc))

            if path == "/api/race/state":
                ctx.race.cek_waktu()
                ctx.sync_active_event_stage()
                return self._json({"ok": True, "race": ctx.race.snapshot(),
                                   "active_event": getattr(ctx, "active_event", None)})

            if path == "/api/practice/state":
                ctx.tick()
                ctx._maybe_persist_practice()
                return self._json({"ok": True, "practice": ctx.practice.snapshot()})

            if path == "/api/practice/history":
                return self._json({"ok": True, "sessions": ctx.club.practice_sessions()})

            if path == "/api/races":
                tid = (qs.get("track_id") or [None])[0]
                return self._json({"ok": True, "races": ctx.club.races(tid)})

            if path.startswith("/api/races/") and path.endswith("/pdf"):
                rid = path[len("/api/races/"):-4]
                race = ctx.club.race(rid)
                if not race:
                    return self._err(404, "Sesi tidak ditemukan")
                from .race_report import render_pdf
                return self._send(200, render_pdf(race), "application/pdf",
                                  {"Content-Disposition": 'attachment; filename="YurLaps-race.pdf"'})

            if path.startswith("/api/races/"):
                rid = path[len("/api/races/"):]
                r = ctx.club.race(rid)
                if not r:
                    return self._err(404, "Sesi tidak ditemukan")
                return self._json({"ok": True, "race": r})

            if path == "/api/sessions":
                return self._json({"ok": True,
                                   "sessions": ctx.storage.sessions() if ctx.storage else []})

            if path == "/api/mappings.json":
                data = {k: {
                    "transponder_id": v.transponder_id,
                    "transponder_type": v.transponder_type,
                    "driver": v.driver, "car": v.car,
                    "class_name": v.class_name, "note": v.note,
                } for k, v in cfg.mappings.items()}
                body = json.dumps({"app": "YurLaps", "mappings": data},
                                  indent=2, ensure_ascii=False).encode()
                return self._send(200, body, "application/json; charset=utf-8",
                                  {"Content-Disposition":
                                   'attachment; filename="stintlab-transponder.json"'})

            if path == "/api/drivers":
                return self._json({"ok": True,
                                   "drivers": ctx.storage.drivers() if ctx.storage else []})

            if path == "/api/export.csv":
                if not ctx.storage:
                    return self._err(500, "Database tidak aktif")
                buf = io.StringIO()
                rows = ctx.storage.session_rows(engine.session_id)
                w = csv.writer(buf)
                w.writerow(["waktu", "transponder_id", "tipe", "pembalap", "stint",
                            "lap_ke", "waktu_lap_ms", "waktu_lap", "rssi", "mer",
                            "pass_duration_us"])
                for r in rows:
                    ms = int(r["time_ms"] or 0)
                    w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["at"])),
                                r["transponder_id"], r["transponder_type"] or "",
                                r["driver"] or "", r["stint_index"] or "", r["seq"] or "",
                                ms, f"{ms // 60000}:{(ms // 1000) % 60:02d}.{ms % 1000:03d}",
                                r["rssi"], r["mer"], r["pass_duration_us"]])
                name = f"stintlab-sesi{engine.session_id}.csv"
                return self._send(200, buf.getvalue().encode("utf-8-sig"),
                                  "text/csv; charset=utf-8",
                                  {"Content-Disposition": f'attachment; filename="{name}"'})

            if path == "/api/decoder/stats":
                # Diagnostik mentah dari protokol YurLapsDecoder (untuk panel Decoder)
                snap = engine.snapshot()["decoder"]
                snap["ok"] = True
                snap["decoder_binary"] = ctx.cfg.decoder_name
                if ctx.decoder_manager is not None:
                    snap["manager"] = ctx.decoder_manager.status.to_dict()
                    snap["manager"]["available"] = (
                        ctx.decoder_manager.find_decoder() is not None)
                return self._json(snap)

            if path == "/api/event/checkin/status":
                armed = getattr(ctx, "event_checkin", None)
                if armed and time.time() >= float(armed.get("until") or 0):
                    ctx.event_checkin = None
                    armed = None
                return self._json({"ok": True, "checkin": armed})

            if path == "/api/event/formats":
                from .events import default_formats
                return self._json({"ok": True, "formats": default_formats()})

            if path == "/api/event/list":
                from .events import event_summary
                try:
                    limit = int((qs.get("limit") or ["200"])[0])
                except (TypeError, ValueError):
                    limit = 200
                language = normalize_language(
                    getattr(cfg, "ui_language", "id"))
                return self._json({
                    "ok": True,
                    "events": [event_summary(doc, language) for doc in
                               ctx.club.events(limit, archived=False)],
                    "archived_events": [event_summary(doc, language) for doc in
                                        ctx.club.events(limit, archived=True)],
                })

            if path == "/api/event":
                from .events import EventError
                event_id = (qs.get("id") or [""])[0]
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                try:
                    event, results, _, standings, qualifying = _event_state(
                        ctx.club, event_id)
                except EventError as exc:
                    return self._err(400, str(exc))
                except ValueError as exc:
                    return self._err(404, str(exc))
                except Exception as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "event": event, "results": results,
                                   "standings": standings,
                                   "qualifying": qualifying,
                                   "event_stage": getattr(ctx, "event_stage", None),
                                   "active_event": getattr(ctx, "active_event", None)})

            if path == "/api/championship/list":
                from .championships import championship_summary
                try:
                    limit = int((qs.get("limit") or ["200"])[0])
                except (TypeError, ValueError):
                    limit = 200
                all_events = ctx.club.events(500, archived=None)
                return self._json({
                    "ok": True,
                    "championships": [
                        championship_summary(doc, all_events)
                        for doc in ctx.club.championships(limit)
                    ],
                })

            if path == "/api/championship":
                from .championships import (build_all_standings,
                                            championship_summary)
                from .events import event_summary
                championship_id = (qs.get("id") or [""])[0]
                if not championship_id:
                    return self._err(400, "id Championship wajib diisi")
                document = ctx.club.championship(championship_id)
                if not document:
                    return self._err(404, "Championship tidak ditemukan")
                all_events = ctx.club.events(500, archived=None)
                numbered_api_language = normalize_language(
                    getattr(cfg, "ui_language", "id"))
                linked = [event_summary(item, numbered_api_language)
                          for item in all_events
                          if str(item.get("championship_id") or "")
                          == str(championship_id)]
                try:
                    standings = build_all_standings(
                        document, all_events, ctx.club,
                        language=normalize_language(
                            getattr(cfg, "ui_language", "id")))
                except Exception:
                    standings = {}
                return self._json({
                    "ok": True,
                    "championship": document,
                    "summary": championship_summary(document, all_events),
                    "linked_events": linked,
                    "standings": standings,
                })

            if path == "/api/event/regulations":
                from .events import event_regulations, normalize_event
                event_id = (qs.get("id") or [""])[0]
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                document = ctx.club.event(event_id)
                if not document:
                    return self._err(404, "Event tidak ditemukan")
                try:
                    sheet = event_regulations(
                        normalize_event(document),
                        language=normalize_language(getattr(cfg, "ui_language", "id")))
                except ValueError as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "regulations": sheet})

            if path == "/api/event/stage-laps":
                from .event_laps import stage_lap_board
                from .events import EventError, SAVED_STAGE_STATUSES, find_stage
                event_id = (qs.get("event_id") or qs.get("id") or [""])[0]
                stage_id = (qs.get("stage_id") or [""])[0]
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                try:
                    stage = find_stage(event, stage_id)
                except EventError as exc:
                    return self._err(404, str(exc))
                laps = ctx.club.event_stage_laps(event_id, stage_id)
                payload = {"ok": True, "laps": laps}
                if (str(stage.get("status")) in SAVED_STAGE_STATUSES
                        and ctx.club.event_stage_result(event_id, stage_id)):
                    try:
                        payload.update(stage_lap_board(ctx.club, event, stage))
                    except EventError as exc:
                        return self._err(400, str(exc))
                else:
                    payload.update({"board": [], "warnings": [],
                                    "can_correct": False, "can_undo": False,
                                    "reason": "Sesi belum tersimpan"})
                return self._json(payload)

            if path == "/api/events":
                return self._stream(qs)

            # --- statis ---
            if path in ("/", "/index.html", "/quickrace", "/quickrace/"):
                # UI utama = Quick Race (Quick Race, History, Member, Track,
                # Decoder), sama dengan tangkapan layar di docs/app-qr-*.png.
                # Data dari API lokal, bukan localStorage.
                return self._serve_static("quickrace.html")
            if path in ("/practice", "/practice/", "/lama", "/lama/"):
                return self._serve_static("quickrace.html")
            if path in ("/live", "/live/"):
                return self._serve_static("live.html")
            if path in ("/overlay-render", "/overlay-render/"):
                return self._serve_static("overlay-render.html")
            if path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])
            if path == "/favicon.ico":
                # .ico asli (YurLaps) supaya tab browser & shortcut menampilkan logo
                if (STATIC_DIR / "assets" / "yurlaps.ico").is_file():
                    return self._serve_static("assets/yurlaps.ico")
                return self._serve_static("favicon.svg")
            if path == "/favicon.png":
                return self._serve_static("assets/favicon.png")
            return self._err(404, "Tidak ditemukan")

        def do_POST(self):
            from .events import EventError
            try:
                return self._do_POST()
            except EventError as exc:
                return self._err(400, str(exc))

        def _do_POST(self):
            if not self._host_ok():
                return self._err(403, "Host tidak diizinkan")
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if not self._origin_ok():
                return self._err(403, "Origin tidak diizinkan")
            if path != "/api/session" and not self._token_ok(qs):
                return self._err(401, "Token akses salah")
            if path.startswith("/api/cloud/") and not self._cloud_local():
                return self._err(403, "Akun hanya dapat dikelola di komputer YurLaps")

            # Raw H.264 chunks from the hidden overlay renderer.
            if path.startswith("/api/overlay/job/") and path.endswith("/video"):
                job_id = path[len("/api/overlay/job/"):-len("/video")].strip("/")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > OVERLAY_CHUNK_LIMIT:
                    return self._err(400, "Chunk video tidak valid")
                body = self.rfile.read(length)
                try:
                    result = ctx.overlay.write_chunk(job_id, body)
                except ValueError as exc:
                    return self._err(409, str(exc))
                return self._json(result)

            data = self._body_json(_body_limit(path))
            if not isinstance(data, dict):
                return self._err(400, "Badan permintaan harus objek JSON")

            if path == "/api/session":
                want = (cfg.access_token or "").strip()
                if not want:
                    return self._json({"ok": True, "required": False})
                if not _tokens_equal(data.get("token"), want):
                    return self._err(403, "Token salah")
                encoded = quote(want, safe="")
                cookie = (f"yurlaps_token={encoded}; HttpOnly; SameSite=Lax; "
                          "Path=/; Max-Age=604800")
                return self._send(200, b'{"ok":true}', "application/json; charset=utf-8",
                                  {"Set-Cookie": cookie})

            if path.startswith("/api/cloud/"):
                try:
                    if path == "/api/cloud/login":
                        return self._json({"ok": True, "url": ctx.cloud.begin_login()})
                    if path == "/api/cloud/password-login":
                        ctx.cloud.password_login(data.get("email"), data.get("password"))
                        return self._json({"ok": True, "cloud": ctx.cloud.status()})
                    if path == "/api/cloud/logout":
                        ctx.cloud.logout()
                    elif path == "/api/cloud/select":
                        ctx.cloud.select_club(data.get("club_id"))
                    elif path == "/api/cloud/sync":
                        ctx.cloud.wake.set()
                    elif path == "/api/cloud/resolve":
                        from .cloud_entities import resolve
                        resolve(ctx.club, data.get("kind"), data.get("id"), data.get("choice"))
                        ctx.cloud.wake.set()
                    else:
                        return self._err(404, "Tidak ditemukan")
                    return self._json({"ok": True, "cloud": ctx.cloud.status()})
                except (ValueError, KeyError, OSError, UploadError) as exc:
                    return self._err(409, str(exc))

            if path == "/api/sound/horn/upload":
                raw = data.get("data")
                if not isinstance(raw, str) or not raw:
                    return self._err(400, "File MP3 tidak ditemukan")
                try:
                    blob = base64.b64decode(raw, validate=True)
                except (ValueError, TypeError):
                    return self._err(400, "Data MP3 tidak valid")
                if len(blob) > 5 * 1024 * 1024:
                    return self._err(413, "Ukuran horn maksimal 5 MB")
                if not (blob.startswith(b"ID3") or (len(blob) >= 2 and blob[0] == 0xff and blob[1] & 0xe0 == 0xe0)):
                    return self._err(400, "File harus berformat MP3")
                from .config import default_data_dir
                target = default_data_dir() / "sounds" / "custom-horn.mp3"
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_suffix(".tmp")
                tmp.write_bytes(blob)
                tmp.replace(target)
                cfg.horn_file = "custom"
                cfg.horn_enabled = True
                cfg.save()
                return self._json({"ok": True, "file": "custom", "url": "/api/sound/horn"})

            # ---------------- Supertonic TTS (local, offline) ----------------
            if path.startswith("/api/tts/"):
                from . import tts
                if path in ("/api/tts/synthesize", "/api/tts/assemble"):
                    language = data.get("language") or getattr(
                        cfg, "tts_language", "id-ID")
                    voice_id = str(data.get("voice") or "").strip() or None
                    try:
                        canonical = tts.parse_tts_language(language)
                        if path == "/api/tts/assemble":
                            wav, _ = tts.assemble_for_language(
                                data.get("parts"), cfg, canonical, voice_id)
                        else:
                            text_value = str(data.get("text") or "")
                            if not text_value.strip():
                                return self._err(400, "Teks TTS kosong")
                            if len(text_value) > tts.MAX_TTS_TEXT_LENGTH:
                                return self._err(400, "Teks TTS terlalu panjang")
                            wav, _ = tts.synthesize_for_language(
                                text_value, cfg, canonical, voice_id)
                    except tts.TTSError as exc:
                        message = str(exc)
                        unavailable = ("belum terpasang" in message
                                       or "belum tersedia" in message
                                       or "Supertonic gagal" in message
                                       or "tidak menghasilkan audio" in message)
                        return self._err(503 if unavailable else 400, message)
                    return self._send(200, wav, "audio/wav",
                                      {"Cache-Control": "no-store"})
                return self._err(404, "Tidak ditemukan")

            # ---------------- Quick Race (offline) ----------------
            if path == "/api/members/import":
                try:
                    count = ctx.club.import_members(data.get("members"))
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "count": count, "members": ctx.club.members()})

            if path == "/api/member":
                try:
                    member = ctx.club.save_member(data)
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "member": member, "members": ctx.club.members()})

            if path == "/api/member/delete":
                member_id = str(data.get("id") or "")
                if not ctx.club.delete_member(member_id):
                    return self._err(403, "Member online dikelola dari website dan tidak dapat dihapus di aplikasi")
                return self._json({"ok": True, "members": ctx.club.members()})

            if path == "/api/guest/capture/start":
                if ctx.race.status != "idle":
                    return self._err(409, "Tangkap transponder hanya tersedia saat tidak ada race")
                with ctx._club_lock:
                    ctx.guest_capture_result = None
                    ctx.guest_capture_until = time.monotonic() + 30.0
                return self._json({"ok": True, "state": "waiting"})

            if path == "/api/guest/save":
                captured = ctx.guest_capture_result
                if not captured or str(captured["transponder"]) != str(data.get("transponder")):
                    return self._err(409, "Tangkap transponder terlebih dahulu")
                try:
                    guest = ctx.club.save_local_guest(captured["transponder"], data.get("name"),
                                                      data.get("tts_name"), data.get("nick", ""),
                                                      data.get("kelas", ""), data.get("mobil", ""))
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                ctx.guest_capture_result = None
                return self._json({"ok": True, "guest": guest, "members": ctx.club.members()})

            if path == "/api/guest/resolve":
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum mengubah identitas tamu")
                try:
                    ctx.club.resolve_local_guest(data.get("transponder"), str(data.get("account_id") or ""))
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "members": ctx.club.members()})

            if path == "/api/guest/delete":
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum menghapus tamu")
                if not ctx.club.delete_local_guest(str(data.get("id") or "")):
                    return self._err(403, "Hanya tamu lokal yang dapat dihapus")
                return self._json({"ok": True, "members": ctx.club.members()})

            if path == "/api/event/flyer":
                if not self._cloud_local():
                    return self._err(403, "Flyer hanya dapat diunggah di komputer YurLaps")
                event_id = str(data.get("event_id") or "")
                content_type = str(data.get("content_type") or "").lower()
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                if content_type not in ("image/jpeg", "image/png", "image/webp"):
                    return self._err(400, "Flyer harus JPG, PNG, atau WebP")
                raw = data.get("data")
                if not isinstance(raw, str) or not raw:
                    return self._err(400, "File flyer tidak ditemukan")
                try:
                    blob = base64.b64decode(raw, validate=True)
                except (ValueError, TypeError):
                    return self._err(400, "Data flyer tidak valid")
                if len(blob) > 5 * 1024 * 1024:
                    return self._err(413, "Ukuran flyer maksimal 5 MB")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                state = ctx.cloud.state
                if not state.get("refresh_token"):
                    return self._err(401, "Login melalui website untuk mengunggah flyer")
                selected = str(state.get("selected_club") or "")
                event_club = str(event.get("club_id") or "")
                if not selected or (event_club and event_club != selected):
                    return self._err(403, "Event bukan milik club yang dipilih")
                try:
                    url = ctx.cloud.upload_event_flyer(event_id, blob, content_type)
                except (UploadError, ValueError, OSError) as exc:
                    return self._err(409, str(exc))
                return self._json({"ok": True, "url": url})

            if path == "/api/event/metadata":
                # Final Events stay frozen for results/setup/schedule, but safe
                # metadata (name, date, flyer, Championship link) remains
                # editable.  Archived Events are fully locked.
                from .events import EventError
                changes = (data.get("event")
                           if isinstance(data.get("event"), dict) else data)
                if not isinstance(changes, dict):
                    return self._err(400, "Metadata Event harus objek")
                event_id = str(data.get("event_id") or data.get("id")
                               or changes.get("id") or "").strip()
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                existing = ctx.club.event(event_id)
                if not existing:
                    return self._err(404, "Event tidak ditemukan")
                if existing.get("archived_at"):
                    return self._err(409, _event_lock_message(existing))
                updated = dict(existing)
                try:
                    if "name" in changes:
                        name = str(changes.get("name") or "").strip() or "Event"
                        if len(name) > 120:
                            raise EventError("Nama Event maksimal 120 karakter")
                        updated["name"] = name
                    if "date" in changes:
                        event_date = (str(changes.get("date") or "").strip()
                                      or time.strftime("%Y-%m-%d"))
                        if len(event_date) > 20:
                            raise EventError("Tanggal Event maksimal 20 karakter")
                        updated["date"] = event_date
                    if "flyer_url" in changes:
                        flyer_url = str(changes.get("flyer_url") or "").strip() or None
                        if flyer_url and len(flyer_url) > 2048:
                            raise EventError("Flyer Event maksimal 2048 karakter")
                        if flyer_url and not flyer_url.startswith("https://"):
                            raise EventError("Flyer Event harus memakai HTTPS")
                        updated["flyer_url"] = flyer_url
                    if "championship_id" in changes:
                        championship_id = str(
                            changes.get("championship_id") or "").strip() or None
                        if championship_id and len(championship_id) > 80:
                            raise EventError("ID Championship maksimal 80 karakter")
                        if championship_id and not ctx.club.championship(
                                championship_id):
                            raise EventError("Championship tidak ditemukan")
                        updated["championship_id"] = championship_id
                except EventError as exc:
                    return self._err(400, str(exc))
                # Every other field (track, classes, entries, format, stages,
                # results, publication/final flags) stays byte-for-byte intact.
                saved = ctx.club.save_event(updated)
                try:
                    from .championships import refresh_published_standings
                    refresh_published_standings(
                        ctx.club, language=normalize_language(
                            getattr(cfg, "ui_language", "id")))
                except Exception:
                    pass
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/event/save":
                from .events import (EventError, advance_phase, normalize_event,
                                     normalize_format, promote_ready_stages,
                                     refresh_event_status, SAVED_STAGE_STATUSES)
                payload = data.get("event") if isinstance(data.get("event"), dict) else data
                if not isinstance(payload, dict):
                    return self._err(400, "Dokumen Event harus objek")
                payload = dict(payload)
                if not payload.get("id"):
                    payload["id"] = str(uuid.uuid4())
                existing = ctx.club.event(payload["id"])
                # Legacy heat / 2h-final documents must be rejected with the
                # legacy message even when they are already locked.
                try:
                    if existing is not None:
                        normalize_format(existing.get("format"))
                    normalize_format(payload.get("format"))
                except EventError as exc:
                    return self._err(400, str(exc))
                if _event_locked(existing):
                    return self._err(409, _event_lock_message(existing))
                active_event = getattr(ctx, "active_event", None) or {}
                if active_event.get("event_id") == str(payload["id"]):
                    return self._err(409, "Selesaikan sesi Event yang sedang berjalan")
                selected = getattr(ctx, "event_stage", None) or {}
                if selected.get("event_id") == str(payload["id"]):
                    return self._err(409, "Nonaktifkan sesi Event sebelum mengubah setup")
                try:
                    event = normalize_event(payload)
                    championship_id = str(event.get("championship_id") or "")
                    if championship_id and not ctx.club.championship(championship_id):
                        raise EventError("Championship tidak ditemukan")
                    track = event["track"]
                    if track.get("local_id"):
                        local = ctx.club.track(track["local_id"])
                        if local and not track.get("name"):
                            track["name"] = local.get("name") or ""
                    elif track.get("name"):
                        local = next(
                            (item for item in ctx.club.tracks()
                             if str(item.get("name") or "").strip().casefold()
                             == str(track["name"]).strip().casefold()), None)
                        if local:
                            track["local_id"] = local["id"]
                    schedule_cleared = False
                    if existing:
                        old = normalize_event(existing)
                        old_stages = list(old.get("stages") or [])
                        started_statuses = ("active", "live", "review",
                                            "saved", "locked", "published")
                        started = any(str(stage.get("status") or "") in
                                      started_statuses for stage in old_stages)
                        old_phases = old["format"]["phases"]
                        new_phases = event["format"]["phases"]
                        if started and len(old_phases) != len(new_phases):
                            return self._err(
                                409, "Susunan fase terkunci karena sesi sudah berjalan")
                        for index, new_phase in enumerate(new_phases):
                            if index >= len(old_phases):
                                break
                            old_phase = old_phases[index]
                            used = any(
                                str(stage.get("phase_id") or "") ==
                                str(old_phase.get("id") or "")
                                and str(stage.get("status") or "") in started_statuses
                                for stage in old_stages)
                            if used and new_phase != old_phase:
                                return self._err(
                                    409, f"Pengaturan {old_phase.get('name') or 'fase'} "
                                         "terkunci karena sesi sudah berjalan")
                        if started:
                            old_classes = {str(item.get("id")): bool(
                                item.get("checkin_sensor", True))
                                for item in old.get("classes") or []}
                            new_classes = {str(item.get("id")): bool(
                                item.get("checkin_sensor", True))
                                for item in event.get("classes") or []}
                            if old_classes != new_classes:
                                return self._err(
                                    409, "Daftar kelas terkunci karena sesi sudah berjalan")
                        old_entries = {str(item.get("id")): item
                                       for item in old.get("entries") or []}
                        new_ids = {str(item.get("id"))
                                   for item in event.get("entries") or []}
                        staged_ids = {str(entry_id)
                                      for stage in old_stages
                                      for entry_id in (stage.get("entry_ids") or [])}
                        # New entries are allowed at any time; they join the
                        # qualifying classification roster and can be placed
                        # into an upcoming qualifying group manually.  Never
                        # wipe the existing schedule.
                        for entry in event.get("entries") or []:
                            entry_id = str(entry.get("id") or "")
                            old_entry = old_entries.get(entry_id)
                            if not old_entry:
                                continue
                            if (entry_id in staged_ids
                                    and str(entry.get("class_id") or "")
                                    != str(old_entry.get("class_id") or "")):
                                return self._err(
                                    409, "Kelas peserta tidak dapat diubah "
                                         "setelah masuk jadwal.")
                            for key in ("status", "source", "account_id",
                                        "approved_at", "rejected_at",
                                        "checked_in_at", "checkin_source",
                                        "race_checkin_at", "detected_at"):
                                entry[key] = old_entry.get(key)
                        kept = [item for entry_id, item in old_entries.items()
                                if entry_id not in new_ids]
                        event["entries"] = list(event.get("entries") or []) + kept
                        # Owned by the race-day lifecycle, never by a Setup
                        # save: stages, cached/published results, status and
                        # registration metadata.
                        for key in ("stages", "status", "standings",
                                    "published_standings", "published_qualifying",
                                    "published_stages", "published_best_laps",
                                    "published_at", "results_state",
                                    "results_updated_at", "entry_conflicts",
                                    "registration_closed_at"):
                            event[key] = old.get(key)
                        # Regroup a not-yet-started final from the completed
                        # qualification whenever its group configuration
                        # changed (or its cards still have no entrants).
                        final_phase = next(
                            (phase for phase in event["format"]["phases"]
                             if phase["kind"] == "final"), None)
                        results = ctx.club.event_stage_results(event["id"])
                        final_ids = {str(stage.get("id")) for stage in
                                     event.get("stages") or []
                                     if str(stage.get("phase_id")) ==
                                     str((final_phase or {}).get("id") or "")}
                        final_blocked = any(
                            str(stage.get("status") or "") in started_statuses
                            for stage in event.get("stages") or []
                            if str(stage.get("id")) in final_ids)
                        if (final_phase and final_ids and not final_blocked
                                and not any(str(result.get("stage_id")) in final_ids
                                            for result in results)):
                            by_stage = {str(result.get("stage_id")):
                                        result.get("rows") or []
                                        for result in results}
                            qualifying = next(
                                (phase for phase in event["format"]["phases"]
                                 if phase["kind"] == "qualifying"), None)
                            if qualifying:
                                for klass in event.get("classes") or []:
                                    class_id_value = str(klass.get("id"))
                                    q_stages = [stage for stage in
                                                event.get("stages") or []
                                                if str(stage.get("class_id")) ==
                                                class_id_value
                                                and str(stage.get("phase_id")) ==
                                                str(qualifying["id"])]
                                    if not q_stages or any(
                                            str(stage.get("status") or "") not in
                                            SAVED_STAGE_STATUSES
                                            for stage in q_stages):
                                        continue
                                    try:
                                        advance_phase(
                                            event, by_stage, qualifying["id"],
                                            class_id=class_id_value)
                                    except EventError as exc:
                                        raise EventError(
                                            f"{klass.get('name') or class_id_value}: "
                                            f"{exc}")
                        promote_ready_stages(event)
                        refresh_event_status(event)
                        _project_event_public(ctx.club, event)
                    saved = ctx.club.save_event(event)
                except (EventError, ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                try:
                    from .championships import refresh_published_standings
                    refresh_published_standings(
                        ctx.club, language=normalize_language(
                            getattr(cfg, "ui_language", "id")))
                except Exception:
                    pass
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved,
                                   "schedule_cleared": schedule_cleared})

            if path in ("/api/event/archive", "/api/event/delete"):
                from .events import promote_ready_stages, refresh_event_status
                event_id = str(data.get("event_id") or data.get("id") or "")
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                archived = data.get("archived")
                archived = True if archived is None else bool(archived)
                existing = ctx.club.event(event_id)
                if not existing:
                    return self._err(404, "Event tidak ditemukan")
                # Archiving is available from every status in the list.  If a
                # race or selected/check-in lock belongs to this Event, release
                # it safely before freezing the document; another Event's or
                # Quick Race's running session is left untouched.
                released = _release_event_timing(
                    ctx, event_id,
                    "Event ditutup" if archived else "Event dipulihkan")
                stage_reset = _reset_unfinished_event_stages(existing)
                if released or stage_reset:
                    promote_ready_stages(existing)
                    refresh_event_status(existing)
                    _project_event_public(ctx.club, existing)
                    ctx.club.save_event(existing)
                if not ctx.club.archive_event(event_id, archived):
                    return self._err(404, "Event tidak ditemukan")
                try:
                    from .championships import refresh_published_standings
                    refresh_published_standings(
                        ctx.club, language=normalize_language(
                            getattr(cfg, "ui_language", "id")))
                except Exception:
                    pass
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                ctx.bus.publish({"kind": "event_archive", "at": time.time(),
                                 "event_id": event_id, "archived": archived})
                ctx.tick()
                return self._json({"ok": True, "event_id": event_id,
                                   "archived": archived})

            if path == "/api/event/pause":
                from .events import promote_ready_stages, refresh_event_status
                event_id = str(data.get("event_id") or data.get("id") or "")
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                if str(event.get("status") or "") == "paused":
                    return self._err(409, "Event sudah dijeda")
                active = getattr(ctx, "active_event", None) or {}
                if str(active.get("event_id") or "") == event_id:
                    return self._err(
                        409, "Selesaikan atau batalkan sesi timing yang berjalan "
                             "sebelum menjeda Event")
                if str(event.get("status") or "") == "completed" or (
                        event.get("stages") and all(
                            str(stage.get("status") or "") in
                            ("saved", "locked", "published")
                            for stage in event.get("stages") or [])):
                    return self._err(409, "Event sudah selesai dan tidak dapat dijeda")
                if not (event.get("stages") or []):
                    return self._err(409, "Event belum memiliki sesi untuk dijeda")
                _release_event_timing(ctx, event_id, "Event dijeda")
                _reset_unfinished_event_stages(event)
                event["status"] = "paused"
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                ctx.tick()
                ctx.bus.publish({"kind": "event_pause", "at": time.time(),
                                 "event_id": event_id})
                return self._json({"ok": True, "event": saved,
                                   "active_event": getattr(ctx, "active_event", None),
                                   "race": ctx.race.snapshot(),
                                   "checkin": getattr(ctx, "event_checkin", None)})

            if path == "/api/event/resume":
                from .events import promote_ready_stages, refresh_event_status
                event_id = str(data.get("event_id") or data.get("id") or "")
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                if str(event.get("status") or "") != "paused":
                    return self._err(409, "Event tidak sedang dijeda")
                active = getattr(ctx, "active_event", None) or {}
                if str(active.get("event_id") or "") == event_id:
                    return self._err(409, "Masih ada sesi timing Event yang berjalan")
                _reset_unfinished_event_stages(event)
                event["status"] = ("running" if _event_progress_saved(ctx.club, event)
                                   else "scheduled")
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                ctx.bus.publish({"kind": "event_resume", "at": time.time(),
                                 "event_id": event_id})
                return self._json({"ok": True, "event": saved})

            if path in ("/api/championship/save", "/api/championship/delete",
                        "/api/championship/publish", "/api/championship/flyer"):
                from .championships import (ChampionshipError,
                                            championship_summary,
                                            publish_championship_class)
                from .events import event_summary
                if path == "/api/championship/save":
                    payload = (data.get("championship")
                               if isinstance(data.get("championship"), dict)
                               else dict(data))
                    if not isinstance(payload, dict):
                        return self._err(400, "Dokumen Championship harus objek")
                    payload = dict(payload)
                    # Body envelopes like {"championship_id": ...} are not a
                    # document field; only a nested payload carries the doc.
                    if "championship" in data and not payload.get("id"):
                        payload.pop("championship", None)
                    if not payload.get("id"):
                        payload["id"] = str(uuid.uuid4())
                    try:
                        saved = ctx.club.save_championship(payload)
                    except (ChampionshipError, ValueError, TypeError) as exc:
                        return self._err(400, str(exc))
                    all_events = ctx.club.events(500, archived=None)
                    if getattr(ctx, "cloud", None) is not None:
                        ctx.cloud.wake.set()
                    return self._json({
                        "ok": True, "championship": saved,
                        "summary": championship_summary(saved, all_events),
                    })

                if path == "/api/championship/delete":
                    championship_id = str(data.get("championship_id")
                                          or data.get("id") or "")
                    if not championship_id:
                        return self._err(400, "id Championship wajib diisi")
                    if not ctx.club.delete_championship(championship_id):
                        return self._err(404, "Championship tidak ditemukan")
                    for linked_event in ctx.club.events(1000, archived=None):
                        if (str(linked_event.get("championship_id") or "")
                                == championship_id):
                            linked_event["championship_id"] = None
                            ctx.club.save_event(linked_event)
                    if getattr(ctx, "cloud", None) is not None:
                        ctx.cloud.wake.set()
                    return self._json({"ok": True,
                                       "deleted": championship_id})

                if path == "/api/championship/publish":
                    championship_id = str(data.get("championship_id")
                                          or data.get("id") or "")
                    class_id = str(data.get("class_id") or "")
                    if not championship_id or not class_id:
                        return self._err(400, "id Championship dan id kelas wajib diisi")
                    published = data.get("published")
                    published = True if published is None else bool(published)
                    try:
                        saved = publish_championship_class(
                            ctx.club, championship_id, class_id, published,
                            language=normalize_language(
                                getattr(cfg, "ui_language", "id")))
                    except (ChampionshipError, ValueError, TypeError) as exc:
                        return self._err(409, str(exc))
                    all_events = ctx.club.events(500, archived=None)
                    if getattr(ctx, "cloud", None) is not None:
                        ctx.cloud.wake.set()
                    return self._json({
                        "ok": True, "championship": saved,
                        "summary": championship_summary(saved, all_events),
                    })

                if path == "/api/championship/flyer":
                    if not self._cloud_local():
                        return self._err(403, "Flyer hanya dapat diunggah di komputer YurLaps")
                    championship_id = str(data.get("championship_id") or "")
                    content_type = str(data.get("content_type") or "").lower()
                    if not championship_id:
                        return self._err(400, "id Championship wajib diisi")
                    if content_type not in ("image/jpeg", "image/png", "image/webp"):
                        return self._err(400, "Flyer harus JPG, PNG, atau WebP")
                    raw = data.get("data")
                    if not isinstance(raw, str) or not raw:
                        return self._err(400, "File flyer tidak ditemukan")
                    try:
                        blob = base64.b64decode(raw, validate=True)
                    except (ValueError, TypeError):
                        return self._err(400, "Data flyer tidak valid")
                    if len(blob) > 5 * 1024 * 1024:
                        return self._err(413, "Ukuran flyer maksimal 5 MB")
                    document = ctx.club.championship(championship_id)
                    if not document:
                        return self._err(404, "Championship tidak ditemukan")
                    state = ctx.cloud.state
                    if not state.get("refresh_token"):
                        return self._err(401, "Login melalui website untuk mengunggah flyer")
                    selected = str(state.get("selected_club") or "")
                    if not selected or str(document.get("club_id") or "") != selected:
                        return self._err(403, "Championship bukan milik club yang dipilih")
                    try:
                        url = ctx.cloud.upload_championship_flyer(
                            championship_id, blob, content_type)
                    except (UploadError, ValueError, OSError) as exc:
                        return self._err(409, str(exc))
                    return self._json({"ok": True, "url": url})

            if path == "/api/event/generate-stage":
                from .events import (EventError, _renumber_stages, build_stages,
                                     normalize_event, promote_ready_stages,
                                     refresh_event_status, schedule_problems)
                event_id = str(data.get("event_id") or data.get("id") or "")
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                if ctx.race.status != "idle" or getattr(ctx, "active_event", None):
                    return self._err(409, "Selesaikan race/timing Event sebelum membuat jadwal")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                requested = data.get("class_ids")
                if requested in (None, "", "all"):
                    selected = [str(item.get("id")) for item in (event.get("classes") or [])]
                else:
                    if not isinstance(requested, list):
                        requested = [requested]
                    selected = [str(value) for value in requested]
                known = {str(item.get("id")) for item in (event.get("classes") or [])}
                if not selected or any(value not in known for value in selected):
                    return self._err(400, "Pilih kelas yang tersedia")
                saved_results = ctx.club.event_stage_results(event_id)
                if any(str(result.get("stage_id")) in {
                        str(stage.get("id")) for stage in (event.get("stages") or [])
                        if str(stage.get("class_id")) in selected}
                       for result in saved_results):
                    return self._err(409, "Jadwal kelas ini sudah memiliki hasil. "
                                          "Reset hasil dulu sebelum membuat ulang.")
                old_stages = list(event.get("stages") or [])
                locked = [stage for stage in old_stages
                          if str(stage.get("class_id")) in selected
                          and stage.get("status") in
                          ("active", "live", "review", "saved", "locked", "published")]
                if locked:
                    return self._err(409, "Sesi kelas ini sudah berjalan. "
                                          "Selesaikan atau reset dulu.")
                problems = schedule_problems(event, selected)
                if problems:
                    return self._json({"ok": False, "problems": problems,
                                       "error": problems[0]}, 409)
                try:
                    event = normalize_event(event)
                    if not event["classes"]:
                        raise ValueError("Event harus memiliki minimal satu kelas")
                    kept = [stage for stage in old_stages
                            if str(stage.get("class_id")) not in selected]
                    subset = dict(event)
                    subset["classes"] = [item for item in event["classes"]
                                         if str(item.get("id")) in selected]
                    new_stages = build_stages(subset)
                    event["stages"] = kept + new_stages
                    _renumber_stages(event)
                    event["standings"] = []
                    event["status"] = "scheduled"
                    # Once the schedule exists, late online entries would have
                    # no stage membership.  Close registration explicitly
                    # instead of appending invisible drivers later.
                    event["settings"]["online_registration"] = False
                    event["registration_closed_at"] = time.time()
                    promote_ready_stages(event)
                    refresh_event_status(event)
                    _project_event_public(ctx.club, event)
                    saved = ctx.club.save_event(event)
                except (EventError, ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "event": saved, "problems": []})

            if path == "/api/event/seed-stage":
                from .events import (EventError, promote_ready_stages,
                                     refresh_event_status, seed_stage)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum menyiapkan sesi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                results = ctx.club.event_stage_results(event_id)
                by_stage = {str(result.get("stage_id")): result.get("rows") or []
                            for result in results}
                try:
                    seed_stage(event, by_stage, stage_id)
                except EventError as exc:
                    return self._err(409, str(exc))
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                _, result_rows, _, standings, qualifying = _event_state(
                    ctx.club, event_id)
                return self._json({"ok": True, "event": saved,
                                   "results": result_rows,
                                   "standings": standings,
                                   "qualifying": qualifying})

            if path == "/api/event/stage-entries":
                from .events import (EventError, can_edit_stage_entries,
                                     find_stage, phase_for_stage)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                if getattr(ctx, "active_event", None):
                    return self._err(409, "Masih ada sesi Event yang aktif")
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum mengatur peserta")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                try:
                    stage = find_stage(event, stage_id)
                except EventError as exc:
                    return self._err(404, str(exc))
                allowed_edit, reason = can_edit_stage_entries(
                    event, stage, override=bool(data.get("override")))
                if not allowed_edit:
                    return self._err(409, reason)
                try:
                    phase = phase_for_stage(event, stage)
                except EventError as exc:
                    return self._err(400, str(exc))
                requested = [str(value) for value in (data.get("entry_ids") or [])]
                if len(requested) != len(set(requested)):
                    return self._err(400, "Peserta sesi tidak boleh ganda")
                allowed = {str(entry.get("id")) for entry in (event.get("entries") or [])
                           if str(entry.get("status") or "") not in
                           ("withdrawn", "rejected")
                           and str(entry.get("class_id") or "")
                           == str(stage.get("class_id") or "")}
                invalid = [entry_id for entry_id in requested
                           if entry_id not in allowed]
                if invalid:
                    return self._err(
                        400, "Peserta tidak aktif atau bukan anggota kelas sesi ini")
                groups_cfg = phase.get("groups") or {}
                max_size = int(groups_cfg.get("max") or 0)
                if max_size and len(requested) > max_size:
                    return self._err(
                        400, f"Grup {stage.get('group') or 'A'} maksimal "
                             f"{max_size} peserta")
                entries_by_id = {str(item.get("id") or ""): item
                                 for item in (event.get("entries") or [])}
                target_label = str(stage.get("name") or stage.get("id") or "Sesi")

                def _has_real_result(result_row, has_laps: bool) -> bool:
                    if has_laps:
                        return True
                    if not isinstance(result_row, dict):
                        return False
                    status = str(result_row.get("status")
                                 or result_row.get("result_status") or "").upper()
                    if status not in ("", "DNS", "NC"):
                        return True
                    try:
                        lap_count = int(result_row.get("laps")
                                        or result_row.get("n_lap") or 0)
                    except (TypeError, ValueError):
                        lap_count = 0
                    if lap_count > 0:
                        return True
                    for key in ("best_ms", "total_ms", "top3_ms", "top5_ms",
                                "consecutive_ms", "consecutive5_ms"):
                        if result_row.get(key) not in (None, ""):
                            return True
                    return False

                source_result_updates = []
                same_round = [
                    item for item in (event.get("stages") or [])
                    if str(item.get("id")) != str(stage.get("id"))
                    and str(item.get("class_id") or "")
                    == str(stage.get("class_id") or "")
                    and str(item.get("phase_id") or "")
                    == str(stage.get("phase_id") or "")
                    and int(item.get("round") or 0) == int(stage.get("round") or 0)
                ]
                for sibling in same_round:
                    sibling_id = str(sibling.get("id") or "")
                    sibling_ids = [str(value) for value in
                                   (sibling.get("entry_ids") or [])]
                    overlap = [entry_id for entry_id in requested
                               if entry_id in sibling_ids]
                    if not overlap:
                        continue
                    sibling_label = str(sibling.get("name") or sibling_id)
                    sibling_status = str(sibling.get("status") or "")
                    if sibling_status in ("live", "review"):
                        return self._err(
                            409, f"{sibling_label} masih berjalan; selesaikan "
                                 "atau reset sebelum memindahkan peserta")
                    overlap_set = set(overlap)
                    stored_result = ctx.club.event_stage_result(event_id, sibling_id)
                    stored_rows = ([row for row in (stored_result.get("rows") or [])
                                    if isinstance(row, dict)]
                                   if stored_result else [])
                    sibling_laps = ctx.club.event_stage_laps(event_id, sibling_id)
                    lap_entries = {str(lap.get("entry_id") or "")
                                   for lap in sibling_laps}
                    for entry_id in overlap:
                        result_row = next(
                            (row for row in stored_rows
                             if str(row.get("entry_id") or "") == entry_id), None)
                        if _has_real_result(result_row, entry_id in lap_entries):
                            name = (entries_by_id.get(entry_id) or {}).get("nick") \
                                or (entries_by_id.get(entry_id) or {}).get("name") \
                                or entry_id
                            return self._err(
                                409, f"{name} sudah memiliki hasil di "
                                     f"{sibling_label}; hasil tidak dapat "
                                     "dipindahkan")
                    sibling["entry_ids"] = [value for value in sibling_ids
                                            if value not in overlap_set]
                    sibling["grid"] = [str(value) for value in
                                       (sibling.get("grid") or []) if str(value) not in overlap_set]
                    seed = sibling.setdefault("seed", {})
                    if isinstance(seed.get("order"), list):
                        seed["order"] = [str(value) for value in seed["order"]
                                         if str(value) not in overlap_set]
                    if sibling_status in ("planned", "ready", "active"):
                        if sibling["entry_ids"]:
                            sibling["status"] = ("active" if sibling_status == "active"
                                                 else "ready")
                        else:
                            sibling["status"] = "planned"
                            sibling["active_at"] = None
                    if stored_result is not None:
                        remaining = [row for row in stored_rows
                                     if str(row.get("entry_id") or "") not in overlap_set]
                        if len(remaining) != len(stored_rows):
                            source_result_updates.append((sibling_id, remaining))
                for sibling_id, remaining in source_result_updates:
                    ctx.club.update_event_stage_result_rows(
                        event_id, sibling_id, remaining)
                was_active = str(stage.get("status") or "") == "active"
                stage["entry_ids"] = list(requested)
                stage["grid"] = list(requested)
                stage["seed"] = {
                    "source": stage.get("seed", {}).get("source", "manual"),
                    "order": list(requested),
                    "locked_at": None,
                }
                if was_active and requested:
                    stage["status"] = "active"
                else:
                    stage["status"] = "ready" if requested else "planned"
                    if not requested:
                        stage["active_at"] = None
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                _, result_rows, _, standings, qualifying = _event_state(
                    ctx.club, event_id)
                return self._json({"ok": True, "event": saved,
                                   "results": result_rows,
                                   "standings": standings,
                                   "qualifying": qualifying})

            if path == "/api/class":
                try:
                    item = ctx.club.save_class(data.get("class")
                                               if isinstance(data.get("class"), dict)
                                               else data)
                except ValueError as exc:
                    return self._err(400, str(exc))
                return self._json({"ok": True, "class": item,
                                   "classes": ctx.club.classes()})

            if path == "/api/class/delete":
                class_id = str(data.get("class_id") or data.get("id") or "")
                if not class_id:
                    return self._err(400, "id kelas wajib diisi")
                try:
                    deleted = ctx.club.delete_class(class_id)
                except ValueError as exc:
                    return self._err(409, str(exc))
                if not deleted:
                    return self._err(404, "Kelas tidak ditemukan")
                return self._json({"ok": True, "deleted": class_id,
                                   "classes": ctx.club.classes()})

            if path == "/api/event/activate":
                from .events import EventError, activate_stage
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                if getattr(ctx, "active_event", None):
                    return self._err(409, "Masih ada timing Event yang berjalan")
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum mengaktifkan sesi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                other = getattr(ctx, "event_stage", None) or {}
                if other and (str(other.get("event_id")) != event_id
                              or str(other.get("stage_id")) != stage_id):
                    return self._err(409, "Nonaktifkan sesi Event lain dulu")
                try:
                    activate_stage(event, stage_id)
                    if event.get("status") not in ("running", "completed"):
                        event["status"] = "scheduled"
                    _project_event_public(ctx.club, event)
                    saved = ctx.club.save_event(event)
                except (EventError, ValueError, TypeError) as exc:
                    return self._err(409, str(exc))
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                ctx.event_stage = {"event_id": event_id, "stage_id": stage_id}
                ctx.bus.publish({"kind": "event_stage_active",
                                 "at": time.time(), "event_id": event_id,
                                 "stage_id": stage_id})
                return self._json({"ok": True, "event": saved,
                                   "active_stage": ctx.event_stage})

            if path == "/api/event/deactivate":
                from .events import EventError, deactivate_stage
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                active = getattr(ctx, "active_event", None) or {}
                if (active.get("event_id") == event_id
                        and active.get("stage_id") == stage_id):
                    return self._err(409, "Stop dan simpan/reset hasil sebelum menonaktifkan sesi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                try:
                    deactivate_stage(event, stage_id)
                    _project_event_public(ctx.club, event)
                    saved = ctx.club.save_event(event)
                except (EventError, ValueError, TypeError) as exc:
                    return self._err(409, str(exc))
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                selected = getattr(ctx, "event_stage", None) or {}
                if (str(selected.get("event_id")) == event_id
                        and str(selected.get("stage_id")) == stage_id):
                    ctx.event_stage = None
                ctx.bus.publish({"kind": "event_stage_inactive",
                                 "at": time.time(), "event_id": event_id,
                                 "stage_id": stage_id})
                return self._json({"ok": True, "event": saved,
                                   "active_stage": ctx.event_stage})

            if path == "/api/event/checkin":
                event_id = str(data.get("event_id") or data.get("id") or "")
                action = str(data.get("action") or "checkin").lower()
                if action not in ("checkin", "checkout"):
                    return self._err(400, "Aksi check-in harus checkin atau checkout")
                if ctx.race.status != "idle":
                    return self._err(409, "Check-in hanya tersedia sebelum timing berjalan")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                active = getattr(ctx, "active_event", None) or {}
                if active.get("event_id") == event_id:
                    return self._err(409, "Stop timing sebelum mengubah check-in")
                class_id = str(data.get("class_id") or "")
                requested = data.get("entry_ids")
                if requested is None:
                    requested = []
                if not isinstance(requested, list):
                    requested = [requested]
                requested = [str(value) for value in requested]
                entries = list(event.get("entries") or [])
                if data.get("all") or (not requested and not class_id):
                    targets = [entry for entry in entries
                               if str(entry.get("status") or "") not in
                               ("withdrawn", "rejected")
                               and (not class_id
                                    or str(entry.get("class_id")) == class_id)]
                else:
                    wanted = set(requested)
                    targets = [entry for entry in entries
                               if str(entry.get("id")) in wanted]
                    if class_id:
                        targets = [entry for entry in targets
                                   if str(entry.get("class_id")) == class_id]
                if not targets:
                    return self._err(400, "Tidak ada peserta yang dipilih")
                now = time.time()
                skipped = 0
                for entry in targets:
                    if action == "checkin":
                        if (str(entry.get("status") or "") in ("withdrawn", "rejected")
                                or (str(entry.get("source") or "") == "online"
                                    and str(entry.get("status") or "") == "registered")):
                            skipped += 1
                            continue
                        entry["status"] = "checked_in"
                        entry["checked_in_at"] = now
                        entry["checkin_source"] = "manual"
                        entry["race_checkin_at"] = now
                    else:
                        if str(entry.get("status") or "") != "checked_in":
                            skipped += 1
                            continue
                        entry["checked_in_at"] = None
                        entry["checkin_source"] = ""
                        entry["race_checkin_at"] = None
                        entry["status"] = (
                            "approved" if entry.get("approved_at")
                            else "registered")
                saved = ctx.club.save_event(event)
                if ctx.cloud is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved,
                                   "skipped": skipped})

            if path == "/api/event/registration":
                event_id = str(data.get("event_id") or data.get("id") or "")
                action = str(data.get("action") or "").lower()
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                if action not in ("open", "close"):
                    return self._err(400, "Aksi registrasi harus open atau close")
                if str(event.get("status") or "") in ("running", "completed"):
                    return self._err(409, "Pendaftaran tidak dapat diubah saat Event berjalan")
                event.setdefault("settings", {})
                if action == "open":
                    if _event_locked(event):
                        return self._err(409, _event_lock_message(event))
                    event["settings"]["online_registration"] = True
                    event["status"] = "registration"
                    event["registration_closed_at"] = None
                else:
                    event["settings"]["online_registration"] = False
                    event["status"] = "registration_closed"
                    event["registration_closed_at"] = time.time()
                saved = ctx.club.save_event(event)
                if ctx.cloud is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/event/entry-status":
                from .events import entry_needs_approval, find_stage
                event_id = str(data.get("event_id") or data.get("id") or "")
                entry_id = str(data.get("entry_id") or "")
                action = str(data.get("action") or "").lower()
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                active = getattr(ctx, "active_event", None) or {}
                if active.get("event_id") == event_id:
                    return self._err(409, "Selesaikan sesi Event sebelum mengubah peserta")
                entry = next((item for item in event.get("entries") or []
                              if str(item.get("id")) == entry_id), None)
                if not entry:
                    return self._err(404, "Peserta tidak ditemukan")
                now = time.time()
                if action == "approve":
                    if str(entry.get("status") or "") in ("withdrawn", "checked_in"):
                        return self._err(409, "Peserta tidak dapat disetujui pada status ini")
                    entry["status"] = "approved"
                    entry["approved_at"] = now
                    entry["rejected_at"] = None
                elif action == "reject":
                    entry["status"] = "rejected"
                    entry["rejected_at"] = now
                    entry["checked_in_at"] = None
                    entry["checkin_source"] = ""
                    entry["race_checkin_at"] = None
                    for stage in event.get("stages") or []:
                        if str(stage.get("status") or "") in ("planned", "ready"):
                            stage["entry_ids"] = [value for value in
                                                  (stage.get("entry_ids") or [])
                                                  if str(value) != entry_id]
                            stage["grid"] = [value for value in (stage.get("grid") or [])
                                             if str(value) != entry_id]
                            if not stage["entry_ids"]:
                                stage["status"] = "planned"
                elif action == "checkin":
                    if str(entry.get("status") or "") in ("withdrawn", "rejected"):
                        return self._err(409, "Peserta sudah mundur atau ditolak")
                    if entry_needs_approval(entry):
                        return self._err(409, "Setujui pendaftaran online sebelum check-in")
                    entry["status"] = "checked_in"
                    entry["checked_in_at"] = now
                    entry["checkin_source"] = "manual"
                    entry["race_checkin_at"] = now
                    entry["rejected_at"] = None
                elif action == "checkout":
                    if str(entry.get("status") or "") not in ("checked_in", "approved",
                                                              "registered"):
                        return self._err(409, "Peserta tidak dalam status check-in")
                    entry["status"] = (
                        "approved" if entry.get("approved_at") else "registered")
                    entry["checked_in_at"] = None
                    entry["checkin_source"] = ""
                    entry["race_checkin_at"] = None
                elif action == "withdraw":
                    entry["status"] = "withdrawn"
                    entry["checked_in_at"] = None
                    entry["checkin_source"] = ""
                    entry["race_checkin_at"] = None
                    for stage in event.get("stages") or []:
                        if str(stage.get("status") or "") not in ("planned", "ready"):
                            if entry_id in (stage.get("entry_ids") or []):
                                return self._err(
                                    409, "Peserta sudah masuk sesi yang berjalan")
                    for stage in event.get("stages") or []:
                        if str(stage.get("status") or "") in ("planned", "ready"):
                            stage["entry_ids"] = [value for value in
                                                  (stage.get("entry_ids") or [])
                                                  if str(value) != entry_id]
                            stage["grid"] = [value for value in (stage.get("grid") or [])
                                             if str(value) != entry_id]
                            if not stage["entry_ids"]:
                                stage["status"] = "planned"
                else:
                    return self._err(400, "Aksi peserta tidak dikenal")
                saved = ctx.club.save_event(event)
                if ctx.cloud is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/event/conflict":
                from .events import normalize_event
                event_id = str(data.get("event_id") or data.get("id") or "")
                conflict_id = str(data.get("conflict_id") or "")
                action = str(data.get("action") or "replace").lower()
                if action not in ("replace", "keep"):
                    return self._err(400, "Aksi konflik harus replace atau keep")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                active = getattr(ctx, "active_event", None) or {}
                if active.get("event_id") == event_id:
                    return self._err(409, "Selesaikan sesi Event sebelum mengubah peserta")
                conflict = next((item for item in (event.get("entry_conflicts") or [])
                                 if str(item.get("id")) == conflict_id), None)
                if not conflict:
                    return self._err(404, "Konflik pendaftaran tidak ditemukan")
                if action == "replace":
                    entry = next((item for item in (event.get("entries") or [])
                                  if str(item.get("id")) == str(
                                      conflict.get("existing_entry_id"))), None)
                    if not entry:
                        return self._err(404, "Peserta lama tidak ditemukan")
                    if str(entry.get("status") or "") not in ("planned", "ready", ""):
                        if any(str(entry.get("id")) in (stage.get("entry_ids") or [])
                               and str(stage.get("status")) not in ("planned", "ready")
                               for stage in (event.get("stages") or [])):
                            return self._err(409, "Peserta sudah masuk sesi yang berjalan")
                    account_id = str(conflict.get("account_id") or "")
                    transponder = str(conflict.get("transponder") or "")
                    member = None
                    if account_id:
                        member = next((item for item in ctx.club.members()
                                       if str(item.get("id")) == account_id), None)
                    if member is None and transponder:
                        member = ctx.club.member_for_transponder(transponder)
                    entry.update({
                        "account_id": account_id or None,
                        "member_id": str((member or {}).get("id") or ""),
                        "name": str(conflict.get("name") or entry.get("name") or ""),
                        "nick": str(conflict.get("nick") or ""),
                        "transponder": transponder,
                        "status": "registered",
                        "source": "online",
                        "checked_in_at": None,
                        "checkin_source": "",
                        "race_checkin_at": None,
                    })
                event["entry_conflicts"] = [
                    item for item in (event.get("entry_conflicts") or [])
                    if str(item.get("id")) != conflict_id]
                try:
                    saved = ctx.club.save_event(normalize_event(event))
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                if ctx.cloud is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/event/entry":
                from .events import normalize_event
                event_id = str(data.get("event_id") or data.get("id") or "")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                active = getattr(ctx, "active_event", None) or {}
                if active.get("event_id") == event_id:
                    return self._err(409, "Selesaikan sesi Event sebelum mengubah peserta")
                incoming = data.get("entry") if isinstance(data.get("entry"), dict) else data
                entry_id = str(incoming.get("id") or "")
                entries = list(event.get("entries") or [])
                current = next((item for item in entries
                                if str(item.get("id")) == entry_id), None)
                if data.get("delete") or str(data.get("action") or "") == "delete":
                    if not current:
                        return self._err(404, "Peserta tidak ditemukan")
                    for stage in event.get("stages") or []:
                        if entry_id in (stage.get("entry_ids") or []) and \
                                str(stage.get("status") or "") not in ("planned", "ready"):
                            return self._err(409, "Peserta sudah masuk sesi yang berjalan")
                    event["entries"] = [item for item in entries
                                        if str(item.get("id")) != entry_id]
                    for stage in event.get("stages") or []:
                        stage["entry_ids"] = [value for value in
                                              (stage.get("entry_ids") or [])
                                              if str(value) != entry_id]
                        stage["grid"] = [value for value in (stage.get("grid") or [])
                                         if str(value) != entry_id]
                        if not stage["entry_ids"] and stage.get("status") == "ready":
                            stage["status"] = "planned"
                    saved = ctx.club.save_event(event)
                    return self._json({"ok": True, "event": saved})
                class_ids = {str(item.get("id")) for item in event.get("classes") or []}
                class_id = str(incoming.get("class_id") or (current or {}).get("class_id") or "")
                if class_id not in class_ids:
                    return self._err(400, "Pilih kelas Event yang tersedia")
                merged = dict(current or {})
                merged.update(incoming)
                merged["id"] = entry_id or str(uuid.uuid4())
                merged["class_id"] = class_id
                if not str(merged.get("name") or "").strip():
                    return self._err(400, "Nama pembalap wajib diisi")
                merged.setdefault("status", "registered")
                if not current:
                    # An account or transponder that is already on the list is
                    # the same person: update that row instead of duplicating.
                    account_id = str(merged.get("account_id") or "")
                    transponder = str(merged.get("transponder") or "")
                    same_class = [
                        item for item in entries
                        if str(item.get("class_id") or "") == class_id
                        and str(item.get("status") or "") not in
                        ("withdrawn", "rejected")]
                    match = next(
                        (item for item in same_class
                         if account_id
                         and str(item.get("account_id") or "") == account_id),
                        None)
                    if match is None and transponder:
                        with_transponder = [
                            item for item in same_class
                            if str(item.get("transponder") or "") == transponder]
                        if with_transponder:
                            known = ctx.club.member_for_transponder(transponder)
                            known_id = str((known or {}).get("id") or "")
                            if account_id and known_id == account_id:
                                match = with_transponder[0]
                            else:
                                other = with_transponder[0]
                                return self._err(
                                    409, "Transponder " + transponder +
                                    " sudah dipakai " +
                                    str(other.get("nick") or other.get("name")
                                        or "peserta lain") +
                                    " di kelas ini")
                    if match is not None:
                        current = match
                        merged["id"] = str(current.get("id") or merged["id"])
                        for key in ("status", "checked_in_at", "checkin_source",
                                    "race_checkin_at", "approved_at",
                                    "detected_at"):
                            if current.get(key) is not None:
                                merged[key] = current[key]
                if current is None:
                    # Late entries are allowed after the schedule exists and
                    # even after the Event starts.  Qualification handles them
                    # as waiting/DNS and manual seeding can place them in an
                    # upcoming qualifying group.
                    entries.append(merged)
                else:
                    entries = [
                        merged if str(item.get("id")) == str(current.get("id"))
                        else item for item in entries]
                kept_conflicts = []
                for conflict in event.get("entry_conflicts") or []:
                    if str(conflict.get("id")) == str(merged["id"]):
                        continue
                    if (str(conflict.get("class_id") or "") == class_id
                            and str(conflict.get("transponder") or "")
                            == str(merged.get("transponder") or "")
                            and str(conflict.get("account_id") or "")
                            == str(merged.get("account_id") or "")):
                        continue
                    kept_conflicts.append(conflict)
                event["entry_conflicts"] = kept_conflicts
                event["entries"] = entries
                try:
                    saved = ctx.club.save_event(normalize_event(event))
                except (ValueError, TypeError) as exc:
                    return self._err(400, str(exc))
                if ctx.cloud is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/event/checkin/arm":
                event_id = str(data.get("event_id") or data.get("id") or "")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                if getattr(ctx, "active_event", None):
                    return self._err(409, "Masih ada timing Event yang berjalan")
                if ctx.race.status != "idle":
                    return self._err(409, "Check-in sensor hanya tersedia sebelum timing")
                class_id = str(data.get("class_id") or "")
                if class_id and not any(str(item.get("id")) == class_id
                                        for item in (event.get("classes") or [])):
                    return self._err(400, "Pilih kelas Event yang tersedia")
                try:
                    minutes = int(data.get("minutes") or 10)
                except (TypeError, ValueError):
                    minutes = 10
                minutes = max(1, min(minutes, 240))
                ctx.event_checkin = {
                    "event_id": event_id,
                    "class_id": class_id or None,
                    "armed_at": time.time(),
                    "until": time.time() + minutes * 60,
                    "minutes": minutes,
                    "detected_entry_ids": [],
                }
                return self._json({"ok": True, "checkin": ctx.event_checkin})

            if path == "/api/event/checkin/status":
                armed = getattr(ctx, "event_checkin", None)
                if armed and time.time() >= float(armed.get("until") or 0):
                    ctx.event_checkin = None
                    armed = None
                return self._json({"ok": True, "checkin": armed})

            if path == "/api/event/checkin/stop":
                ctx.event_checkin = None
                return self._json({"ok": True, "checkin": None})

            if path == "/api/event/stop":
                active = getattr(ctx, "active_event", None) or {}
                event_id = str(data.get("event_id") or active.get("event_id") or "")
                stage_id = str(data.get("stage_id") or active.get("stage_id") or "")
                if active.get("event_id") != event_id \
                        or active.get("stage_id") != stage_id:
                    return self._err(409, "Tidak ada sesi Event yang sedang berjalan")
                ctx.sync_active_event_stage()
                if ctx.race.status not in ("live", "paused", "countdown", "done"):
                    return self._err(409, "Timing sesi belum berjalan")
                try:
                    snap = (ctx.race.snapshot() if ctx.race.status == "done"
                            else ctx.race.selesai("Dihentikan operator"))
                except ValueError as exc:
                    return self._err(409, str(exc))
                event = ctx.club.event(event_id)
                if event:
                    stage = next((item for item in event.get("stages") or []
                                  if str(item.get("id")) == stage_id), None)
                    if stage and str(stage.get("status")) == "live":
                        stage["status"] = "review"
                    _project_event_public(ctx.club, event)
                    ctx.club.save_event(event)
                    if getattr(ctx, "cloud", None) is not None:
                        ctx.cloud.wake.set()
                if getattr(ctx, "active_event", None):
                    ctx.active_event["stage_status"] = (
                        "review" if ctx.race.status == "done" else "live")
                ctx._capture_timeline(force=True)
                ctx._publish_live_state(force=True)
                return self._json({"ok": True, "race": snap, "event": event})

            if path == "/api/event/start":
                from .events import (EventError, find_stage, phase_for_stage,
                                     start_stage)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                if getattr(ctx, "active_event", None):
                    return self._err(409, "Masih ada sesi Event yang aktif")
                if ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum memulai sesi Event")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                selected = getattr(ctx, "event_stage", None) or {}
                if (str(selected.get("event_id")) != event_id
                        or str(selected.get("stage_id")) != stage_id):
                    return self._err(409, "Aktifkan sesi di tab Sesi sebelum memulai timing")
                try:
                    stage = find_stage(event, stage_id)
                except EventError as exc:
                    return self._err(404, str(exc))
                if str(stage.get("status")) != "active":
                    return self._err(409, "Sesi belum aktif")
                missing = []
                entry_by_id = {str(entry.get("id")): entry
                               for entry in (event.get("entries") or [])}
                for entry_id in stage.get("entry_ids") or []:
                    entry = entry_by_id.get(str(entry_id)) or {}
                    if not entry.get("race_checkin_at"):
                        missing.append(str(entry.get("nick") or entry.get("name")
                                            or entry_id))
                if missing and not data.get("force"):
                    return self._json({
                        "ok": False,
                        "missing": missing,
                        "error": ("Belum check-in race: "
                                  + ", ".join(missing[:4])
                                  + ("..." if len(missing) > 4 else "")
                                  + ". Mulai tetap?"),
                    }, 409)
                try:
                    phase = phase_for_stage(event, stage)
                    track = _event_track(ctx.club, event)
                    peserta = _event_peserta(ctx.club, event, stage)
                    race_cfg = _event_race_cfg(event, stage, phase)
                    class_name = next(
                        (str(item.get("name") or "") for item in (event.get("classes") or [])
                         if str(item.get("id")) == str(stage.get("class_id"))), "")
                    start_stage(event, stage_id)
                    event["status"] = "running"
                    ctx.race.set_track(track["id"])
                    ctx.race.set_cfg(race_cfg)
                    ctx.race.set_peserta(peserta)
                    ctx._prepare_timeline("event", {
                        "name": event.get("name") or "",
                        "track": track.get("name") or "",
                        "event_id": event_id,
                        "event_name": event.get("name") or "",
                        "stage_id": stage_id,
                        "stage_name": stage.get("name") or "",
                        "class_name": class_name,
                        "kind": stage.get("kind") or "",
                        "group": stage.get("group") or "",
                    })
                    ctx.active_event = {
                        "event_id": event_id,
                        "stage_id": stage_id,
                        "event_name": event.get("name") or "",
                        "stage_name": stage.get("name") or "",
                        "class_name": class_name,
                        "kind": stage.get("kind") or "",
                        "group": stage.get("group") or "",
                        "stage_status": "live",
                    }
                    snap = ctx.race.mulai()
                    _project_event_public(ctx.club, event)
                    ctx.club.save_event(event)
                    if getattr(ctx, "cloud", None) is not None:
                        ctx.cloud.wake.set()
                    ctx.event_stage = None
                    ctx._capture_timeline(force=True)
                    ctx.tick()
                    ctx._publish_live_state(force=True)
                except (EventError, ValueError, TypeError) as exc:
                    if ctx.race.status != "idle":
                        try:
                            ctx.race.buang()
                            ctx.race.reset()
                        except ValueError:
                            pass
                    ctx.active_event = None
                    ctx._discard_timeline()
                    return self._err(409, str(exc))
                return self._json({"ok": True, "event": event, "race": snap})

            if path == "/api/event/lap":
                from .event_laps import apply_lap_action
                from .events import EventError
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                action = str(data.get("action") or "").strip()
                if not event_id or not stage_id or not action:
                    return self._err(400, "id Event, id sesi, dan aksi wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                active = getattr(ctx, "active_event", None) or {}
                if active and ctx.race.status in ("countdown", "live", "paused"):
                    return self._err(409, "Selesaikan race Event sebelum mengoreksi lap")
                ctx.sync_active_event_stage()
                event = ctx.club.event(event_id) or event
                try:
                    board = apply_lap_action(
                        ctx.club, event, stage_id, action,
                        entry_id=str(data.get("entry_id") or ""),
                        index=data.get("index"),
                        lap_id=data.get("lap_id"))
                except EventError as exc:
                    return self._err(409, str(exc))
                except ValueError as exc:
                    return self._err(400, str(exc))
                saved = ctx.club.event(event_id)
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                _, _, _, standings, qualifying = _event_state(ctx.club, event_id)
                return self._json({"ok": True, "event": saved,
                                   "standings": standings,
                                   "qualifying": qualifying, **board})

            if path == "/api/event/result":
                from .events import (EventError, auto_seed_stages, find_stage,
                                     mark_stage_saved, phase_for_stage,
                                     promote_ready_stages, refresh_event_status,
                                     score_round)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                ctx.sync_active_event_stage()
                try:
                    stage = find_stage(event, stage_id)
                except EventError as exc:
                    return self._err(404, str(exc))
                if stage.get("status") not in ("live", "review"):
                    return self._err(409, "Sesi belum berjalan atau sudah disimpan")
                active = getattr(ctx, "active_event", None) or {}
                active_match = (active.get("event_id") == event_id
                                and active.get("stage_id") == stage_id)
                if ctx.race.status != "idle" and not active_match:
                    return self._err(409, "Masih ada race lain yang berjalan")
                rows = data.get("rows")
                laps = data.get("laps")
                track_id = data.get("track_id") or (event.get("track") or {}).get("local_id")
                allowed = {str(value) for value in (stage.get("entry_ids") or [])}
                if laps is not None:
                    if not isinstance(laps, list):
                        return self._err(400, "Lap sesi harus berupa daftar")
                    for lap in laps:
                        if not isinstance(lap, dict):
                            return self._err(400, "Lap sesi harus berupa objek")
                        lap_entry = str(lap.get("entry_id") or lap.get("uid") or "")
                        if lap_entry not in allowed:
                            return self._err(
                                400, "Peserta lap bukan bagian dari sesi ini")
                if rows is None:
                    if not active_match or ctx.race.status == "idle":
                        return self._err(409, "Tidak ada sesi timing untuk sesi ini")
                    if ctx.race.status != "done":
                        ctx.race.selesai("Disimpan ke Event")
                    snap = ctx.race.snapshot()
                    if not track_id:
                        track_id = snap.get("track_id")
                    rows = _event_rows_from_race(event, stage, snap)
                    if laps is None:
                        laps = _event_laps_from_race(event, stage, snap, track_id)
                if not isinstance(rows, list) or not rows:
                    return self._err(400, "Hasil sesi belum memiliki peserta")
                normalized = []
                seen_entries = set()
                for index, row in enumerate(rows):
                    if not isinstance(row, dict):
                        return self._err(400, "Baris hasil harus objek")
                    entry_id = str(row.get("entry_id") or row.get("uid") or "")
                    if entry_id not in allowed:
                        return self._err(400, "Peserta hasil bukan bagian dari sesi ini")
                    if entry_id in seen_entries:
                        return self._err(400, "Peserta muncul lebih dari sekali")
                    seen_entries.add(entry_id)
                    status = str(row.get("status") or row.get("result_status") or "FIN").upper()
                    # DSQ is no longer part of the Event contract.  Keep DNS
                    # distinct from DNQ so the operator can see who never
                    # started; both score as DNQ/DNS penalties.
                    if status in ("NC", "DSQ"):
                        status = "DNQ"
                    if status not in ("FIN", "DNF", "DNQ", "DNS"):
                        return self._err(400, f"Status hasil {status} tidak dikenal")
                    try:
                        position = int(row.get("position") or row.get("pos") or index + 1)
                    except (TypeError, ValueError):
                        position = index + 1
                    try:
                        lap_count = int(row.get("laps") or row.get("n_lap") or 0)
                    except (TypeError, ValueError):
                        lap_count = 0
                    normalized.append({
                        "entry_id": entry_id,
                        "position": position,
                        "status": status,
                        "best_ms": _event_ms(row.get("best_ms")),
                        "total_ms": _event_ms(row.get("total_ms")),
                        "laps": lap_count,
                        "top3_ms": _event_ms(row.get("top3_ms")),
                        "top5_ms": _event_ms(row.get("top5_ms")),
                        "consecutive_ms": _event_ms(row.get("consecutive_ms")),
                        "consecutive5_ms": _event_ms(row.get("consecutive5_ms")),
                    })
                try:
                    phase = phase_for_stage(event, stage)
                except EventError as exc:
                    return self._err(400, str(exc))
                round_stages = [
                    item for item in (event.get("stages") or [])
                    if str(item.get("phase_id")) == str(stage.get("phase_id"))
                    and str(item.get("class_id")) == str(stage.get("class_id"))
                    and int(item.get("round") or 0) == int(stage.get("round") or 0)
                ]
                round_results = {}
                if len(round_stages) > 1:
                    for item in ctx.club.event_stage_results(event_id):
                        round_results[str(item.get("stage_id"))] = item.get("rows") or []
                round_results[stage_id] = normalized
                from .events import _active_class_roster
                roster = (_active_class_roster(event, str(stage.get("class_id") or ""))
                          if phase.get("kind") == "qualifying" else None)
                scored_by_stage = score_round(round_stages, round_results, phase,
                                              roster=roster)
                scored = scored_by_stage.get(stage_id, [])
                result = ctx.club.save_event_stage_result(
                    event_id, stage_id, str(stage.get("class_id") or ""),
                    scored, track_id=track_id, laps=laps or [])
                for other_stage, other_rows in scored_by_stage.items():
                    if other_stage == stage_id:
                        continue
                    if round_results.get(other_stage):
                        ctx.club.update_event_stage_result_rows(
                            event_id, other_stage, other_rows)
                mark_stage_saved(event, stage_id,
                                 result_id=str(result.get("id") or ""))
                by_stage = {str(item.get("stage_id")): item.get("rows") or []
                            for item in ctx.club.event_stage_results(event_id)}
                auto_seed_stages(event, by_stage)
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                ctx.club.save_event(event)
                if active_match:
                    try:
                        if ctx.race.status not in ("idle", "done"):
                            ctx.race.selesai("Disimpan ke Event")
                    except ValueError:
                        pass
                    ctx._capture_timeline(force=True)
                    ctx._save_timeline("event_stage", event_id, stage_id)
                    try:
                        if ctx.race.status != "idle":
                            if ctx.race.status != "done":
                                ctx.race.selesai("Disimpan ke Event")
                            ctx.race.buang()
                            ctx.race.reset()
                    except ValueError:
                        pass
                    ctx._discard_timeline()
                    ctx.active_event = None
                    ctx._publish_live_state(force=True)
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                _, _, _, standings, qualifying = _event_state(ctx.club, event_id)
                return self._json({"ok": True, "event": event, "result": result,
                                   "standings": standings,
                                   "qualifying": qualifying})

            if path == "/api/event/cancel":
                from .events import (EventError, cancel_stage,
                                     promote_ready_stages, refresh_event_status)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                active = getattr(ctx, "active_event", None) or {}
                active_match = (active.get("event_id") == event_id
                                and active.get("stage_id") == stage_id)
                if not active_match and ctx.race.status != "idle":
                    return self._err(409, "Masih ada race lain yang berjalan")
                try:
                    if active_match and ctx.race.status != "idle":
                        if ctx.race.status != "done":
                            ctx.race.selesai("Sesi Event dibatalkan")
                        ctx.race.buang()
                        ctx.race.reset()
                    cancel_stage(event, stage_id)
                except (EventError, ValueError) as exc:
                    return self._err(409, str(exc))
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                if active_match:
                    ctx.active_event = None
                    ctx._discard_timeline()
                    ctx._publish_live_state(force=True)
                selected = getattr(ctx, "event_stage", None) or {}
                if (str(selected.get("event_id")) == event_id
                        and str(selected.get("stage_id")) == stage_id):
                    ctx.event_stage = None
                ctx.tick()
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                _, result_rows, _, standings, qualifying = _event_state(
                    ctx.club, event_id)
                return self._json({"ok": True, "event": saved,
                                   "results": result_rows,
                                   "standings": standings,
                                   "qualifying": qualifying})

            if path == "/api/event/publish":
                from .events import EventError, publish_event
                event_id = str(data.get("event_id") or data.get("id") or "")
                if not event_id:
                    return self._err(400, "id Event wajib diisi")
                if getattr(ctx, "active_event", None) or ctx.race.status != "idle":
                    return self._err(409, "Selesaikan race sebelum publikasi")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                # An automatic final still needs this explicit publish step to
                # freeze the snapshot for the website. Only an archived Event
                # or an already published snapshot is rejected here.
                if event.get("archived_at") or event.get("published_at"):
                    return self._err(409, _event_lock_message(event))
                results = ctx.club.event_stage_results(event_id)
                by_stage = {str(result.get("stage_id")): result.get("rows") or []
                            for result in results}
                laps = ctx.club.event_laps(event_id, valid_only=True)
                try:
                    publish_event(event, by_stage, laps)
                except EventError as exc:
                    return self._err(409, str(exc))
                saved = ctx.club.save_event(event)
                track_id = str((event.get("track") or {}).get("local_id") or "")
                if track_id:
                    ctx.club.recompute_track_records(track_id)
                try:
                    from .championships import refresh_published_standings
                    refresh_published_standings(
                        ctx.club, language=normalize_language(
                            getattr(cfg, "ui_language", "id")))
                except Exception:
                    pass
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved,
                                   "results": results,
                                   "standings": saved.get("published_standings") or [],
                                   "best_laps": saved.get("published_best_laps") or []})

            if path == "/api/event/reset":
                from .events import (EventError, find_stage,
                                     promote_ready_stages, refresh_event_status,
                                     reset_clears_stage_ids, reset_stage)
                event_id = str(data.get("event_id") or data.get("id") or "")
                stage_id = str(data.get("stage_id") or "")
                if not event_id or not stage_id:
                    return self._err(400, "id Event dan id sesi wajib diisi")
                ctx.sync_active_event_stage()
                active = getattr(ctx, "active_event", None) or {}
                active_match = (str(active.get("event_id")) == event_id
                                and str(active.get("stage_id")) == stage_id)
                if ctx.race.status != "idle":
                    if not active_match:
                        return self._err(409, "Selesaikan race sebelum reset sesi")
                    if ctx.race.status != "done":
                        return self._err(409, "Stop sesi sebelum reset hasil")
                event = ctx.club.event(event_id)
                if not event:
                    return self._err(404, "Event tidak ditemukan")
                if _event_locked(event):
                    return self._err(409, _event_lock_message(event))
                force = bool(data.get("force"))
                try:
                    cleared = reset_clears_stage_ids(event, stage_id,
                                                     force=force)
                    reset_stage(event, stage_id, force=force)
                except EventError as exc:
                    return self._err(409, str(exc))
                for current in cleared:
                    ctx.club.delete_event_stage_result(event_id, current)
                ctx.club.delete_overlay_data("event_stage", event_id, stage_id)
                promote_ready_stages(event)
                refresh_event_status(event)
                _project_event_public(ctx.club, event)
                saved = ctx.club.save_event(event)
                if active_match:
                    try:
                        ctx.race.buang()
                        ctx.race.reset()
                    except ValueError:
                        pass
                    ctx.active_event = None
                    ctx._discard_timeline()
                    ctx._publish_live_state(force=True)
                selected = getattr(ctx, "event_stage", None) or {}
                if (str(selected.get("event_id")) == event_id
                        and str(selected.get("stage_id")) == stage_id):
                    ctx.event_stage = None
                ctx.bus.publish({"kind": "event_stage_reset", "at": time.time(),
                                 "event_id": event_id, "stage_id": stage_id})
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "event": saved})

            if path == "/api/race/track":
                if ctx._event_holding():
                    return self._err(409, "Track Event sedang dipakai; selesaikan sesi dulu")
                try:
                    ctx.race.set_track(data.get("track_id") or "")
                    track = ctx.club.track(ctx.race.track_id)
                    ctx.club.save_track(dict(track, active=True))
                    ctx.tick()
                    ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "race": ctx.race.snapshot()})

            if path == "/api/race/cfg":
                if ctx._event_holding():
                    return self._err(409, "Race Event sedang dipakai; selesaikan sesi dulu")
                try:
                    ctx.race.set_cfg(data)
                    ctx._publish_live_state(force=True)
                except (ValueError, TypeError) as exc:
                    return self._err(409, str(exc))
                return self._json({"ok": True, "race": ctx.race.snapshot()})

            if path == "/api/race/peserta":
                if ctx._event_holding():
                    return self._err(409, "Peserta Event sedang dipakai; selesaikan sesi dulu")
                try:
                    ctx.race.set_peserta(data.get("peserta") or [])
                    ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "race": ctx.race.snapshot()})

            if path == "/api/race/start":
                if ctx._event_holding():
                    return self._err(
                        409, "Event sedang memakai timing. Selesaikan sesi Event dulu.")
                try:
                    with ctx._club_lock:
                        if ctx.update_pending:
                            return self._err(409, "Pembaruan sedang dipasang")
                        race_cfg = dict(ctx.race.cfg or {})
                        race_track = ctx.race._track() or {}
                        ctx._prepare_timeline("quick", {
                            "name": race_cfg.get("name") or "",
                            "track": race_track.get("name") or cfg.track_name or "",
                            "class_name": race_cfg.get("class_name") or "",
                        })
                        try:
                            snap = ctx.race.mulai()
                        except Exception:
                            ctx._discard_timeline()
                            raise
                        ctx._capture_timeline(force=True)
                        ctx.tick()
                        ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "race": snap})

            if path == "/api/race/go":
                try:
                    snap = ctx.race.go()
                    ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "race": snap})

            if path == "/api/race/resume":
                try:
                    snap = ctx.race.resume()
                    ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(409, str(e))
                return self._json({"ok": True, "race": snap})

            if path == "/api/race/pass":
                return self._err(409, "Pencatatan race hanya menerima passing dari YurLaps Decoder.")

            if path == "/api/race/finish":
                try:
                    snap = ctx.race.selesai(data.get("alasan") or "dihentikan operator")
                    ctx.tick()
                    ctx._publish_live_state(force=True)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "race": snap})

            if path == "/api/race/lap":
                try:
                    action = str(data.get("action") or "")
                    uid = str(data.get("uid") or "")
                    if not uid:
                        raise ValueError("Pilih driver terlebih dahulu")
                    if action == "plus":
                        snap = ctx.race.koreksi_tambah(uid, data.get("index"), data.get("lap_id"))
                    elif action == "minus":
                        snap = ctx.race.koreksi_kurang(uid, data.get("index"), data.get("lap_id"))
                    elif action == "reset":
                        snap = ctx.race.reset_start(uid)
                    elif action == "undo":
                        snap = ctx.race.undo_koreksi()
                    elif action == "review":
                        snap = ctx.race.tinjau_lap(uid, data.get("lap_id"))
                    else:
                        raise ValueError("Aksi koreksi tidak dikenal")
                except ValueError as exc:
                    return self._err(409, str(exc))
                ctx._capture_timeline(force=True)
                ctx._publish_live_state(force=True)
                return self._json({"ok": True, "race": snap})

            if path == "/api/race/reset":
                if ctx._event_holding():
                    return self._err(409, "Selesaikan sesi Event sebelum reset Quick Race")
                try:
                    snap = ctx.race.reset()
                except ValueError as exc:
                    return self._err(409, str(exc))
                ctx._discard_timeline()
                ctx.tick()
                ctx._publish_live_state(force=True)
                return self._json({"ok": True, "race": snap})

            if path == "/api/practice/close":
                if not self._cloud_local():
                    return self._err(403, "Practice hanya dapat ditutup dari komputer ini")
                with ctx._club_lock:
                    closed = ctx.practice.close_all("manual")
                    if ctx.practice.snapshot()["pending_persistence"]:
                        return self._err(503, "Sesi ditutup, tetapi penyimpanan gagal. Coba lagi.")
                return self._json({"ok": True, "closed": len(closed)})

            if path == "/api/practice/delete":
                if not self._cloud_local():
                    return self._err(403, "Sesi hanya dapat dihapus dari komputer ini")
                sid = str(data.get("id") or "")
                if not sid:
                    return self._err(400, "id sesi wajib")
                with ctx._club_lock:
                    if not ctx.club.hapus_practice_lokal(sid):
                        return self._err(404, "Sesi tidak ditemukan")
                    ctx.practice.history = [s for s in ctx.practice.history if s.get("id") != sid]
                return self._json({"ok": True, "deleted": sid})

            if path == "/api/race/save":
                if ctx._event_holding():
                    return self._err(409, "Hasil Event disimpan dari kartu Event")
                try:
                    info = ctx.race.simpan(data.get("nama"))
                    ctx._capture_timeline(force=True)
                    ctx._save_timeline("race", str(info.get("id") or ""))
                    ctx.tick()
                    ctx._publish_live_state(force=True)
                    ctx.cloud.wake.set()
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "tersimpan": info,
                                   "ringkasan": ctx.club.ringkasan()})

            if path == "/api/race/discard":
                if ctx._event_holding():
                    return self._err(409, "Batalkan sesi Event dari kartu Event")
                try:
                    ctx.race.buang()
                except ValueError as exc:
                    return self._err(409, str(exc))
                ctx._discard_timeline()
                ctx._publish_live_state(force=True)
                return self._json({"ok": True, "race": ctx.race.snapshot()})

            if path == "/api/race/log/clear":
                with ctx._club_lock:
                    race = ctx.race
                    with race.lock:
                        race.log.clear()
                return self._json({"ok": True, "race": ctx.race.snapshot()})

            if path == "/api/races/delete":
                rid = str(data.get("id") or "")
                if not rid:
                    return self._err(400, "id sesi wajib")
                ok = ctx.club.hapus_race(rid)
                if not ok:
                    return self._err(404, "Sesi tidak ditemukan")
                if getattr(ctx, "cloud", None) is not None:
                    ctx.cloud.wake.set()
                return self._json({"ok": True, "deleted": rid})

            if path == "/api/race/upload":
                rid = data.get("id") or ""
                race = ctx.club.race(rid)
                if not race:
                    return self._err(404, "Sesi tidak ditemukan")
                if not race.get("club_id"):
                    return self._err(409, "Sesi lokal lama belum terikat club; tidak diunggah otomatis")
                if not getattr(ctx, "cloud", None) or not ctx.cloud.status().get("user_id"):
                    return self._err(409, "Login akun leader agar antrean dapat diunggah")
                ctx.cloud.wake.set()
                return self._json({"ok": True, "queued": True})

            if path == "/api/track":
                try:
                    if ctx.race.status != "idle":
                        return self._err(409, "Simpan atau buang sesi lalu Reset sebelum mengubah track")
                    t = ctx.club.save_track(data)
                    ctx.tick()
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "track": t, "tracks": ctx.club.tracks()})

            if path == "/api/track/delete":
                try:
                    if ctx.race.status != "idle":
                        return self._err(409, "Simpan atau buang sesi lalu Reset sebelum menghapus track")
                    ok = ctx.club.delete_track(data.get("id") or "")
                    ctx.tick()
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": ok, "tracks": ctx.club.tracks()})

            if path == "/api/tracks/sync":
                if not getattr(ctx, "cloud", None) or not ctx.cloud.status().get("user_id"):
                    return self._err(409, "Login akun leader untuk sinkronisasi; data tetap tersimpan lokal")
                ctx.cloud.wake.set()
                return self._json({"ok": True, "queued": True})

            if path == "/api/preset":
                try:
                    pr = ctx.club.save_preset(data)
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": True, "preset": pr,
                                   "presets": ctx.club.presets()})

            if path == "/api/preset/delete":
                try:
                    ok = ctx.club.delete_preset(data.get("id") or "")
                except ValueError as e:
                    return self._err(400, str(e))
                return self._json({"ok": ok, "presets": ctx.club.presets()})

            if path == "/api/driver":
                tid = data.get("transponder_id")
                if tid is None:
                    return self._err(400, "transponder_id wajib")
                engine.update_driver(int(tid),
                                     driver=data.get("driver"),
                                     car=data.get("car"),
                                     class_name=data.get("class_name"),
                                     note=data.get("note"))
                return self._json({"ok": True, "state": engine.snapshot()})

            if path == "/api/driver/delete":
                try:
                    engine.remove_driver(int(data["transponder_id"]))
                except (KeyError, TypeError, ValueError):
                    return self._err(400, "transponder_id harus angka")
                return self._json({"ok": True, "state": engine.snapshot()})

            if path == "/api/session/new":
                engine.new_session(data.get("name", ""))
                return self._json({"ok": True, "state": engine.snapshot()})

            if path == "/api/stint/close":
                tid = data.get("transponder_id")
                if tid is None:
                    return self._err(400, "transponder_id wajib")
                engine.close_stint(int(tid), reason="manual")
                return self._json({"ok": True, "state": engine.snapshot()})

            if path == "/api/overlay/config":
                from .overlay import overlay_config_payload, overlay_settings
                raw = data.get("overlay") if isinstance(data.get("overlay"), dict) else data
                try:
                    settings = overlay_settings(raw)
                except ValueError as exc:
                    return self._err(400, str(exc))
                cfg.overlay = settings
                cfg.save()
                payload = overlay_config_payload(cfg)
                ctx.live_bus.publish({"kind": "overlay_config", "at": time.time(),
                                      "config": payload})
                return self._json({"ok": True, "config": payload})

            if path == "/api/overlay/render":
                scope = str(data.get("scope") or "")
                ref_id = str(data.get("ref_id") or data.get("id") or "")
                sub_id = str(data.get("stage_id") or "")
                try:
                    scope, ref_id, sub_id = _overlay_check_target(
                        ctx, scope, ref_id, sub_id, require_saved=True)
                except ValueError as exc:
                    return self._err(400, str(exc))
                except LookupError as exc:
                    return self._err(404, str(exc))
                except PermissionError as exc:
                    return self._err(409, str(exc))
                try:
                    job = ctx.overlay.start(scope, ref_id, sub_id)
                except ValueError as exc:
                    return self._err(409, str(exc))
                ctx.bus.publish({"kind": "overlay_job", "at": time.time(),
                                 "scope": scope, "ref_id": ref_id,
                                 "stage_id": sub_id, "job": job.public()})
                return self._json({"ok": True, "job": job.public()})

            if path.startswith("/api/overlay/job/"):
                parts = [p for p in path[len("/api/overlay/job/"):].split("/") if p]
                if len(parts) == 2 and parts[1] in ("progress", "finalize", "fail"):
                    job_id, action = parts
                    try:
                        if action == "progress":
                            result = ctx.overlay.progress(
                                job_id, data.get("frame"), data.get("total"))
                        elif action == "finalize":
                            result = ctx.overlay.finalize(job_id, data.get("frames"))
                        else:
                            result = ctx.overlay.fail(job_id, data.get("error"))
                        job = ctx.overlay.job(job_id)
                        if action in ("finalize", "fail") and job is not None:
                            ctx.bus.publish({"kind": "overlay_job", "at": time.time(),
                                             "scope": job.scope, "ref_id": job.ref_id,
                                             "stage_id": job.sub_id, "job": job.public()})
                    except ValueError as exc:
                        return self._err(404, str(exc))
                    return self._json(result)

            if path == "/api/settings":
                new_overlay = None
                if "overlay" in data:
                    from .overlay import overlay_config_payload, overlay_settings
                    try:
                        new_overlay = overlay_settings(data.get("overlay"))
                    except ValueError as exc:
                        return self._err(400, str(exc))
                if "gain" in data and "decoder_gain" not in data:
                    data = dict(data)
                    data["decoder_gain"] = data.get("gain")
                if ctx.race.status in ("live", "countdown", "paused") and any(k.startswith("decoder_") or k in ("manage_decoder", "zmq_endpoint") for k in data):
                    return self._err(409, "Pengaturan decoder terkunci selama sesi berjalan")
                from . import tts as tts_engine
                allowed = {
                    "track_name": str, "event_name": str, "zmq_endpoint": str,
                    "idle_split_seconds": int, "min_lap_seconds": float,
                    "beep_on_lap": bool, "announce_lap_times": bool,
                    "beep_volume": float, "access_token": str,
                    "sound_passing": bool, "sound_ignore": bool, "sound_countdown": bool,
                    "horn_enabled": bool, "horn_file": str,
                    "announce_driver": bool, "announce_position_change": bool,
                    "announce_position_mode": str, "announce_lap": bool,
                    "announce_best_lap_mode": str,
                    "announce_best_lap": bool, "announce_best_lap_every": int,
                    "announce_last_lap": bool, "announce_finish": bool,
                    "announce_practice_lap": bool, "announce_time_up": bool,
                    "announce_remaining_scope": str,
                    "tts_rate": float, "tts_voice": str,
                    "tts_language": str, "beep_duration_ms": int,
                    "manage_decoder": bool, "decoder_exe": str,
                    "decoder_args": str, "decoder_auto_download": bool,
                    "decoder_gain": float,
                    "decoder_bias_tee": bool,
                    "decoder_direct_sampling": bool, "decoder_device_serial": str,
                    "decoder_use_system_clock": bool, "decoder_monitor": bool,
                    "decoder_restart_max_delay": int, "decoder_idle_restart": int,
                    "driver_vid": str, "driver_pid": str,
                    "auto_check_updates": bool, "update_manifest_url": str,
                    "online_enabled": bool, "online_mode": str,
                    "online_url": str,
                    "online_token": str, "sync_interval": float,
                    "ui_language": str,
                }
                import math
                updates = {}
                ranges = {"idle_split_seconds": (1, 86400), "beep_volume": (0, 1), "beep_duration_ms": (20, 300),
                          "tts_rate": (.7, 1), "announce_best_lap_every": (1, 10000),
                          "decoder_gain": (0.0, 49.0)}
                modes = {"announce_position_mode": ("off", "passing", "changed"),
                         "announce_best_lap_mode": ("off", "interval", "immediate"),
                         "announce_remaining_scope": ("off", "first", "all"),
                         "ui_language": ("id", "en")}
                try:
                    for key, typ in allowed.items():
                        if key not in data:
                            continue
                        value = data[key]
                        if key == "tts_voice":
                            try:
                                value = tts_engine.get_voice(str(value or ""))["id"]
                            except tts_engine.TTSError:
                                raise ValueError("Suara Supertonic tidak ditemukan")
                            updates[key] = value
                            continue
                        if key == "tts_language":
                            try:
                                value = tts_engine.parse_tts_language(value)
                            except tts_engine.TTSError:
                                raise ValueError("tts_language tidak valid")
                            updates[key] = value
                            continue
                        if typ is bool:
                            if not isinstance(value, bool):
                                raise ValueError(key + " harus true/false")
                        else:
                            value = typ(value)
                        if typ in (int, float) and not math.isfinite(value):
                            raise ValueError(key + " harus angka valid")
                        if key in ranges and not ranges[key][0] <= value <= ranges[key][1]:
                            raise ValueError(key + " di luar batas yang diizinkan")
                        if key in modes and value not in modes[key]:
                            raise ValueError(key + " tidak valid")
                        updates[key] = value
                except (TypeError, ValueError) as exc:
                    return self._err(400, str(exc))
                for key, value in updates.items():
                    setattr(cfg, key, value)
                if "decoder_gain" in updates:
                    serial = cfg.decoder_device_serial
                    if serial:
                        profile = cfg.decoder_devices.setdefault(
                            serial, {"enabled": True, "gain": cfg.decoder_gain})
                        profile["gain"] = updates["decoder_gain"]
                        profile.setdefault("enabled", True)
                overlay_changed = new_overlay is not None
                if overlay_changed:
                    cfg.overlay = new_overlay
                cfg.save()
                if overlay_changed:
                    ctx.live_bus.publish({"kind": "overlay_config", "at": time.time(),
                                          "config": overlay_config_payload(cfg)})
                # opsi radio/gain berubah lewat form setelan -> restart decoder
                restart = False
                radio_keys = ("decoder_gain", "decoder_bias_tee",
                              "decoder_direct_sampling", "decoder_device_serial",
                              "decoder_use_system_clock", "decoder_monitor",
                              "decoder_args")
                if any(k in data for k in radio_keys) and ctx.decoder_manager is not None:
                    if ctx.cfg.manage_decoder and ctx.decoder_manager.status.running:
                        reason = (f"gain {ctx.cfg.decoder_gain:g} dB"
                                  if "decoder_gain" in updates else "opsi radio diubah")
                        ctx.decoder_manager.restart_later(1.5, reason=reason)
                        restart = True
                engine.log("info", "Setelan disimpan")
                return self._json({"ok": True, "restarting_decoder": restart,
                                   "state": engine.snapshot()})

            if path == "/api/mappings/import":
                items = data.get("mappings") or {}
                if isinstance(items, list):
                    items = {str(i.get("transponder_id")): i for i in items
                             if isinstance(i, dict) and i.get("transponder_id") is not None}
                count = 0
                for key, val in items.items():
                    if not isinstance(val, dict):
                        continue
                    try:
                        tid = int(val.get("transponder_id", key))
                    except (TypeError, ValueError):
                        continue
                    engine.update_driver(
                        tid,
                        driver=val.get("driver", ""),
                        car=val.get("car", ""),
                        class_name=val.get("class_name", ""),
                        note=val.get("note", ""),
                    )
                    count += 1
                engine.log("info", f"{count} data transponder diimpor")
                return self._json({"ok": True, "imported": count,
                                   "state": engine.snapshot()})

            if path == "/api/device/install-driver":
                from .devices import device_payload, install_driver
                if ctx.race.status in ("live", "countdown", "paused"):
                    return self._err(409, "Selesaikan sesi sebelum memasang driver.")
                before = device_payload(cfg.driver_vid, cfg.driver_pid)
                if not before["present"]:
                    message = ("YurLaps Decoder belum terhubung. Hubungkan decoder "
                               "ke port USB, lalu coba lagi.")
                    return self._err(409, message)
                if before.get("driver_ok") is True:
                    return self._json({"ok": True,
                                       "message": "Driver WinUSB sudah siap.",
                                       "device": before})
                manager = ctx.decoder_manager
                if manager is not None:
                    manager.pause_for_driver_install()
                try:
                    res = install_driver(before.get("vid"), before.get("pid"),
                                         interface_id=before.get("interface_id"))
                finally:
                    if manager is not None:
                        manager.resume_after_driver_install()
                after = device_payload(cfg.driver_vid, cfg.driver_pid)
                after["devices"] = engine.device_info.get("devices", [])
                engine.device_info = after
                engine.version += 1
                engine.log("ok" if res.ok else "error", res.message)
                body = {"ok": res.ok, "message": res.message,
                        "log": res.log[-4000:],
                        "needs_admin": res.needs_admin,
                        "device": after}
                if not res.ok:
                    body["error"] = res.message
                return self._json(body)

            if path == "/api/device/redetect":
                from .devices import device_payload
                payload = device_payload(cfg.driver_vid, cfg.driver_pid)
                payload["devices"] = engine.device_info.get("devices", [])
                engine.device_info = payload
                engine.version += 1
                engine.log("info", f"Perangkat: {payload['message']}")
                return self._json({"ok": True, "device": payload})

            if path in ("/api/decoder/gain", "/api/decoder/restart", "/api/decoder/select") and ctx.race.status in ("live", "countdown", "paused"):
                return self._err(409, "Selesaikan sesi sebelum mengubah gain atau restart decoder.")

            if path == "/api/decoder/select":
                serial = str(data.get("serial") or "").strip()
                enabled = data.get("enabled")
                if not serial or not isinstance(enabled, bool):
                    return self._err(400, "Pilih serial dan status aktivasi yang valid.")
                gain_value = None
                if "gain" in data or "decoder_gain" in data:
                    raw_gain = data.get("gain") if "gain" in data else data.get("decoder_gain")
                    try:
                        gain_value = float(raw_gain)
                    except (TypeError, ValueError):
                        return self._err(400, "Gain harus berupa angka (0–49 dB).")
                    import math
                    if not math.isfinite(gain_value) or not 0.0 <= gain_value <= 49.0:
                        return self._err(400, "Gain harus 0–49 dB.")
                from .devices import list_sdr_devices
                devices = list_sdr_devices(cfg.driver_vid, cfg.driver_pid)
                found = next((d for d in devices if d["serial"] == serial), None)
                if enabled and (not found or not found["selectable"]):
                    return self._err(400, "Decoder ID belum terbaca. Periksa perangkat dan driver USB.")
                if enabled:
                    existing = cfg.decoder_devices.get(serial) or {}
                    if gain_value is None:
                        gain_value = clamp_decoder_gain(
                            existing.get("gain", cfg.decoder_gain),
                            default=cfg.decoder_gain)
                    cfg.decoder_devices[serial] = {"enabled": True, "gain": gain_value}
                    cfg.decoder_device_serial = serial
                    cfg.decoder_gain = gain_value
                    cfg.manage_decoder = True
                else:
                    existing = cfg.decoder_devices.get(serial) or {}
                    keep_gain = clamp_decoder_gain(
                        existing.get("gain", cfg.decoder_gain),
                        default=cfg.decoder_gain)
                    cfg.decoder_devices[serial] = {"enabled": False, "gain": keep_gain}
                    if cfg.decoder_device_serial == serial:
                        cfg.decoder_device_serial = ""
                cfg.save()
                if ctx.decoder_manager is not None:
                    ctx.decoder_manager.device_changed(bool(enabled))
                    if enabled and not ctx.decoder_manager.is_alive() and not ctx.decoder_manager._stop_event.is_set():
                        ctx.decoder_manager.start()
                    elif ctx.decoder_manager.is_alive():
                        ctx.decoder_manager.restart_now(reason="pilihan serial diubah")
                return self._json({"ok": True, "serial": serial, "enabled": enabled,
                                   "gain": cfg.decoder_gain})

            if path == "/api/decoder/gain":
                # Ubah gain tuner -> simpan -> restart YurLapsDecoder (debounce).
                try:
                    gain = float(data.get("gain"))
                except (TypeError, ValueError):
                    return self._err(400, "gain harus berupa angka (0–49 dB)")
                import math
                if not math.isfinite(gain) or not 0.0 <= gain <= 49.0:
                    return self._err(400, "Gain harus 0–49 dB.")
                mgr = ctx.decoder_manager
                if mgr is None:
                    ctx.cfg.decoder_gain = gain
                    serial = ctx.cfg.decoder_device_serial
                    if serial:
                        profile = ctx.cfg.decoder_devices.setdefault(
                            serial, {"enabled": True, "gain": gain})
                        profile["gain"] = gain
                        profile.setdefault("enabled", True)
                    ctx.cfg.save()
                    return self._json({"ok": True, "gain": gain, "restarted": False,
                                       "state": engine.snapshot(),
                                       "message": "Gain disimpan (supervisor "
                                                  "decoder tidak aktif)."})
                applied = mgr.apply_gain(gain)
                serial = cfg.decoder_device_serial
                if serial:
                    profile = cfg.decoder_devices.setdefault(
                        serial, {"enabled": True, "gain": applied})
                    profile["gain"] = applied
                    profile.setdefault("enabled", True)
                    cfg.save()
                engine.log("info", f"Gain decoder diubah ke {applied:g} dB")
                restarted = bool(mgr.status.running and ctx.cfg.manage_decoder)
                return self._json({
                    "ok": True, "gain": applied, "restarted": restarted,
                    "state": engine.snapshot(),
                    "message": (f"Gain {applied:g} dB disimpan. "
                                "YurLaps Decoder dijalankan ulang otomatis."
                                if restarted else
                                f"Gain {applied:g} dB disimpan. Decoder tidak "
                                "sedang dikelola YurLaps, jadi tidak di-restart."),
                })

            if path == "/api/decoder/restart":
                if ctx.decoder_manager is None:
                    return self._json({"ok": False, "error": "manajer decoder tidak aktif"})
                ctx.decoder_manager.restart_now()
                return self._json({"ok": True,
                                   "manager": ctx.decoder_manager.status.to_dict()})

            if path == "/api/decoder/probe":
                # coba buka dongle sungguhan: jalankan decoder 12 detik, lihat log
                if ctx.decoder_manager is None:
                    return self._json({"ok": False, "error": "manajer decoder tidak aktif"})
                probe = ctx.decoder_manager.probe(timeout=12)
                return self._json(probe)

            if path in ("/api/update/prepare", "/api/update/cancel"):
                if not self._cloud_local():
                    return self._err(403, "Pembaruan hanya dari komputer ini")
                with ctx._club_lock, ctx.race.lock:
                    if path.endswith("cancel"):
                        ctx.update_pending = False
                    else:
                        if ctx.race.status != "idle":
                            return self._err(409, "Selesaikan dan simpan race sebelum memasang pembaruan")
                        ctx.update_pending = True
                return self._json({"ok": True})

            if path == "/api/update/check":
                if ctx.updater is None:
                    return self._json({"ok": False, "error": "updater tidak aktif"})
                info = ctx.updater.check()
                return self._json({"ok": True, "update": info})

            if path == "/api/update/download":
                if ctx.updater is None:
                    return self._json({"ok": False, "error": "updater tidak aktif"})
                ctx.updater.download_async()
                return self._json({"ok": True, "update": ctx.updater.info()})

            if path == "/api/update/apply":
                if ctx.updater is None:
                    return self._json({"ok": False, "error": "updater tidak aktif"})
                if os.environ.get("YURLAPS_ELECTRON") == "1":
                    return self._err(409, "Gunakan menu Pembaruan aplikasi Electron")
                if ctx.race.status != "idle":
                    return self._err(409, "Simpan race sebelum memasang pembaruan")
                ok, msg = ctx.updater.apply_and_restart()
                return self._json({"ok": ok, "message": msg})

            if path == "/api/push-online":
                from .online import OnlineSync
                sync = OnlineSync(engine)
                ok = sync.push_once()
                return self._json({"ok": ok, "error": sync.last_error})

            return self._err(404, "Tidak ditemukan")

        # -- SSE ----------------------------------------------------------
        def _stream(self, qs: dict) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

            q = ctx.bus.subscribe()
            live_q = ctx.live_bus.subscribe()
            try:
                hello = {"kind": "hello", "state": engine.snapshot()}
                self.wfile.write(_sse(hello))
                try:
                    mode, payload = ctx._live_state_unlocked()
                    self.wfile.write(_sse({"kind": "live_state", "at": time.time(),
                                           "mode": mode, "payload": payload}))
                except Exception:
                    pass
                self.wfile.flush()
                last_ping = time.time()
                while True:
                    got = False
                    for mq in (q, live_q):
                        while True:
                            try:
                                ev = mq.get_nowait()
                            except queue.Empty:
                                break
                            self.wfile.write(_sse(ev))
                            got = True
                    if got:
                        self.wfile.flush()
                        continue
                    try:
                        ev = q.get(timeout=0.05)
                        self.wfile.write(_sse(ev))
                        self.wfile.flush()
                    except queue.Empty:
                        now = time.time()
                        if now - last_ping > 15:
                            last_ping = now
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                    if ctx.bus is None:
                        break
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                ctx.bus.unsubscribe(q)
                ctx.live_bus.unsubscribe(live_q)

        # -- statis -------------------------------------------------------
        def _serve_static(self, name: str) -> None:
            name = name.split("?")[0].lstrip("/")
            target = (STATIC_DIR / name).resolve()
            try:
                target.relative_to(STATIC_DIR.resolve())
            except ValueError:
                return self._err(403, "Akses ditolak")
            if not target.is_file():
                return self._err(404, "Tidak ditemukan")
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            body = target.read_bytes()
            extra = {"Cache-Control": "no-cache"}
            return self._send(200, body, ctype, extra)

    return Handler


def _sse(obj: dict) -> bytes:
    try:
        payload = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        payload = '{"kind":"error"}'
    return f"data: {payload}\n\n".encode("utf-8")


def start_server(ctx: AppContext, host: str, port: int,
                 block: bool = True) -> ThreadingHTTPServer:
    handler = make_handler(ctx)
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    if block:
        httpd.serve_forever()
    else:
        t = threading.Thread(target=httpd.serve_forever, name="http", daemon=True)
        t.start()
    return httpd
