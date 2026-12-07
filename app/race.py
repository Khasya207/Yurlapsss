"""Quick Race state machine; lap durations use decoder timestamps only."""
from __future__ import annotations

import copy
import math
import random
import statistics
import threading
import time
import uuid
from typing import Optional

from .club import ClubStore
from .race_config import normalize
from .race_results import SYNTHETIC_SOURCES

COUNTDOWN_STEP_S = 1.5  # fixed so the spoken number finishes before the next one
TIME_REMAINING_THRESHOLDS = (300000, 60000, 30000, 10000)
SUSPICIOUS_LONG_RATIO = 1.35
SUSPICIOUS_SHORT_RATIO = 0.65
SUSPICIOUS_MIN_LAPS = 3


def kmh(loop_width_m, passing_us):
    if not loop_width_m or not passing_us or loop_width_m <= 0 or passing_us <= 0:
        return None
    value = loop_width_m * 3_600_000 / passing_us
    return round(value, 2) if math.isfinite(value) else None


URUTAN = {"position": "Posisi lintasan", "result": "Jumlah lap + total waktu",
          "lapsTime": "Jumlah lap + total waktu", "best": "Best lap",
          "top3": "Rata-rata 3 lap tercepat", "top5": "Rata-rata 5 lap tercepat",
          "consecutive": "3 lap berurutan tercepat",
          "consecutive5": "5 lap berurutan tercepat"}


class RaceEngine:
    def __init__(self, store: ClubStore):
        self.store = store
        self.lock = threading.RLock()
        presets = store.presets()
        self.cfg = normalize(presets[0] if presets else {})
        self.cfg["preset_id"] = presets[0]["id"] if presets else None
        self.cfg["nama"] = self.cfg["name"]
        self.cfg["lap_storage_version"] = 2
        tracks = store.tracks()
        active = next((t for t in tracks if t.get("active")), None)
        self.track_id = (active or (tracks or [{}])[0]).get("id")
        self.cfg["min_lap_ms"] = int((active or (tracks or [{}])[0]).get("min_lap_ms") or 1500)
        self.peserta = []
        self.pilihan = None
        self.decoder_ts = None
        self._last_clock_ts = None
        self.decoder_received_mono = 0.0
        self._event_id = 0
        self.events = []
        self._crossing_seq = 0
        self._global_laps = 0
        self._best_lap_ms = None
        self._last_positions = {}
        self._clear_session()

    def _clear_driver(self, p):
        p.update(laps=[], lap_meta=[], passings=[], dur_us=None, terakhir_mono=0.0,
                 first_decoder_ts=None, last_decoder_ts=None, finish_decoder_ts=None,
                 finish_order=None, finish_at_lap=None, crossing_seq=None, last_crossing_seq=None,
                 last_race_crossing_ts=None, time_due=False, needs_baseline=False)

    def _clear_session(self):
        self.session_id = str(uuid.uuid4())
        self.status = "idle"
        self.mulai_mono = self.mulai_wall = 0.0
        self.akhir_wall = None
        self.start_decoder_ts = self.end_decoder_ts = None
        self._track_snapshot = self.race_track = None
        self.saved_id = None
        self.discarded = False
        self.alasan_selesai = ""
        self.timing_interrupted = False
        self.interrupted_at = self._paused_decoder_ts = None
        self._countdown_started = self._go_due = None
        self._last_countdown = None
        self._next_call = 0
        self._crossing_seq = 0
        self._global_laps = 0
        self._best_lap_ms = None
        self._global_best = None
        self._last_positions = {}
        self._lap_triggered = False
        self._grid_time_up = False
        self._remaining_sent = {}
        self._lap_id = 0
        self.active_uid = None
        self._lap_reviews = {}
        self._corrections = []
        self.log = []
        self.events = []
        for p in self.peserta:
            self._clear_driver(p)

    def _event(self, kind, **data):
        self._event_id += 1
        self.events.append(dict(id=self._event_id, kind=kind, **data))
        self.events = self.events[-100:]

    def _require_idle(self):
        if self.status != "idle":
            raise ValueError("Selesaikan, simpan atau buang sesi lalu tekan Reset terlebih dahulu")

    def _track(self):
        if self.status != "idle" and self._track_snapshot is not None:
            return self._track_snapshot
        return self.store.track(self.track_id)

    def set_cfg(self, data):
        with self.lock:
            self._require_idle()
            updated = normalize(data, self.cfg)
            updated["nama"] = updated["name"]
            updated["lap_storage_version"] = 2
            self.cfg = updated
            return dict(self.cfg)

    def set_track(self, track_id):
        with self.lock:
            self._require_idle()
            track = self.store.track(track_id)
            if not track:
                raise ValueError("Track tidak ditemukan")
            self.track_id = track_id
            self.cfg["min_lap_ms"] = int(track.get("min_lap_ms") or 1500)

    def set_peserta(self, daftar):
        with self.lock:
            self._require_idle()
            if not isinstance(daftar, list):
                raise ValueError("Peserta harus berupa daftar")
            members = {m["id"]: m for m in self.store.members()}
            out = []
            for i, source in enumerate(daftar, 1):
                if not isinstance(source, dict):
                    raise ValueError("Peserta harus berupa objek")
                mid = source.get("member_id") or source.get("id") or ""
                member = members.get(mid, {})
                tp = source.get("transponder")
                if mid and not member:
                    raise ValueError("Peserta tidak ditemukan. Muat ulang daftar member/tamu.")
                if tp in (None, "") and member:
                    raise ValueError("Pilih mobil/transponder untuk setiap peserta")
                try:
                    tp = int(tp) if tp not in (None, "") else None
                    if tp is not None and not 0 <= tp <= 4294967295:
                        raise ValueError()
                except (TypeError, ValueError):
                    raise ValueError("ID transponder peserta tidak valid")
                if member and str(tp) not in {str(x) for x in member.get("transponder", [])}:
                    raise ValueError("Transponder tidak terdaftar pada peserta ini")
                owner = self.store.member_for_transponder(tp) if member else None
                if member and (not owner or owner["id"] != mid):
                    raise ValueError("Identitas transponder berubah. Perbarui daftar tamu terlebih dahulu")
                details = next((d for d in member.get("transponder_details", [])
                                if str(d.get("transponder_id")) == str(tp)), {})
                name = str(member.get("name") or source.get("name") or "").strip()
                if not name:
                    raise ValueError("Nama peserta wajib diisi")
                p = dict(uid=source.get("uid") or str(uuid.uuid4()), no=i, member_id=mid,
                         account_id=member.get("account_id") or (mid if member.get("source") in ("cloud", "guest") else None),
                         name=name, nick=member.get("nick") or source.get("nick") or "",
                         tts_name=str(member.get("tts_name") or source.get("tts_name") or "").strip(),
                         avatar_url=member.get("avatar_url") or source.get("avatar_url") or "",
                         kelas=details.get("rc_class") or member.get("kelas") or "",
                         mobil=details.get("rc_brand") or member.get("mobil") or "",
                         transponder=tp, luar=not bool(member))
                self._clear_driver(p)
                out.append(p)
            ids = [p["transponder"] for p in out if p["transponder"] is not None]
            if len(ids) != len(set(ids)):
                raise ValueError("Satu transponder hanya boleh dipakai satu peserta")
            self.peserta = out
            self.pilihan = out[0]["uid"] if out else None
            return out

    def _pause_if_stale(self, now):
        # Decoder availability is advisory; missing passings remain missing.
        return False

    def observe_clock(self, timestamp):
        if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 0:
            return
        with self.lock:
            now = time.monotonic()
            self._pause_if_stale(now)
            if self._last_clock_ts is not None and timestamp < self._last_clock_ts:
                self.timing_interrupted = True
                self._event("decoder_reset", message="Decoder restart; timing baseline direset")
                if self.status in ("countdown", "live"):
                    self.start_decoder_ts = timestamp
                for driver in self.peserta:
                    if driver.get("finish_decoder_ts") is None:
                        driver["last_decoder_ts"] = None
                        driver["needs_baseline"] = True
            self._last_clock_ts = timestamp
            self.decoder_ts = max(timestamp, self.decoder_ts if self.decoder_ts is not None else timestamp)
            # A GO before the first status packet must not freeze the shared
            # clock. The first valid status becomes the decoder-time anchor.
            if (self.status == "live" and self.cfg["start_mode"] == "grid"
                    and self.start_decoder_ts is None):
                self.start_decoder_ts = timestamp
            self.decoder_received_mono = now

    def clock_reset(self):
        with self.lock:
            if self.status in ("live", "countdown", "paused"):
                self.timing_interrupted = True
                if self.decoder_ts is not None:
                    self.start_decoder_ts = self.decoder_ts
                for driver in self.peserta:
                    if driver.get("finish_decoder_ts") is None:
                        driver["last_decoder_ts"] = None
                        driver["needs_baseline"] = True
                self._event("decoder_reset", message="Decoder restart; sesi tetap berjalan dengan baseline baru")
            self.decoder_ts = None
            self._last_clock_ts = None
            self.decoder_received_mono = 0.0

    def resume(self):
        with self.lock:
            if self.status != "paused" or self.start_decoder_ts is None:
                raise ValueError("Sesi ini tidak dapat dilanjutkan; simpan atau buang lalu mulai ulang")
            pause_ts = self._paused_decoder_ts
            if pause_ts is None or self.decoder_ts is None:
                self.status = "live"
                self.interrupted_at = None
                self._event("resume")
                return self.snapshot()
            if self.decoder_ts < pause_ts:
                self.start_decoder_ts = self.decoder_ts
                self._paused_decoder_ts = self.decoder_ts
                self.status = "live"
                self.interrupted_at = None
                self._event("resume")
                return self.snapshot()
            # Exclude the disconnected interval from all deadlines. The first
            # later crossing is a new baseline, never a lap across the gap.
            shift = self.decoder_ts - pause_ts
            self.start_decoder_ts += shift
            for p in self.peserta:
                if p["finish_decoder_ts"] is None:
                    if p["first_decoder_ts"] is not None:
                        p["first_decoder_ts"] += shift
                    p["last_decoder_ts"] = None
                    p["needs_baseline"] = True
            self.status = "live"
            self.interrupted_at = None
            self._event("resume")
            return self.snapshot()

    def mulai(self):
        with self.lock:
            self._require_idle()
            track = self.store.track(self.track_id)
            if not track:
                raise ValueError("Buat dan aktifkan track sebelum memulai race")
            if not any(p["transponder"] is not None for p in self.peserta):
                raise ValueError("Pilih peserta dengan ID transponder terlebih dahulu")
            self._clear_session()
            self._track_snapshot = dict(track)
            self.race_track = dict(track)
            self.cfg["min_lap_ms"] = int(track.get("min_lap_ms") or 1500)
            self.status = "countdown"
            self.mulai_wall = time.time()
            self._countdown_started = time.monotonic()
            cd = self.cfg["cd"]
            if cd:
                number_one = self._countdown_started + max(0, cd - 1) * COUNTDOWN_STEP_S
                extra = random.uniform(1.5, 3.0) if self.cfg["random_go"] else 1.5
                self._go_due = number_one + extra
            else:
                self._go_due = self._countdown_started
            self._countdown_tick()
            return self.snapshot()

    def _countdown_tick(self):
        if self.status != "countdown":
            return
        now = time.monotonic()
        step = COUNTDOWN_STEP_S
        value = max(1, self.cfg["cd"] - int((now - self._countdown_started) / step)) if self.cfg["cd"] else 0
        if value and value != self._last_countdown:
            self._last_countdown = value
            self._event("countdown", value=value)
        if now >= self._go_due:
            self.go()

    def go(self):
        with self.lock:
            if self.status == "live":
                return self.snapshot()
            if self.status != "countdown":
                raise ValueError("Sesi belum siap dimulai")
            if time.monotonic() < self._go_due:
                return self.snapshot()
            # The decoder was validated in mulai(). Do not strand a countdown
            # when a status packet is momentarily late; the first later packet
            # is handled by the normal timing interruption guard.
            self.start_decoder_ts = self.decoder_ts
            self.status = "live"
            self.mulai_mono = time.monotonic()
            self.mulai_wall = time.time()
            # Staggered starts have no shared horn; each driver starts on the
            # trigger/first passing instead. Manual staggered locks the driver
            # who actually crosses first, not whoever happens to be first in
            # the roster. This keeps the operator from rejecting a legitimate
            # first pass just because the lineup order differs.
            self._event("go", horn=self.cfg["start_mode"] == "grid")
            self._stagger_calls()
            return self.snapshot()

    def _stagger_calls(self):
        if self.status != "live" or self.cfg["start_mode"] != "staggered" or self.cfg["stagger_mode"] != "auto":
            return
        participants = [p for p in self.peserta if p["transponder"] is not None]
        elapsed = max(0.0, time.monotonic() - self.mulai_mono)
        gap = self.cfg["stagger_gap_ms"] / 1000.0
        while self._next_call < len(participants) and elapsed >= self._next_call * gap:
            p = participants[self._next_call]
            self._event("stagger_call", uid=p["uid"], transponder=p["transponder"], tts_name=p["tts_name"])
            self._next_call += 1

    def elapsed_ms(self):
        end = self.end_decoder_ts if self.status == "done" else self._paused_decoder_ts if self.status == "paused" else self.decoder_ts
        return max(0, end - self.start_decoder_ts) if self.start_decoder_ts is not None and end is not None else 0

    def sisa_ms(self):
        if self.cfg["target"] != "time" or self.cfg["start_mode"] != "grid":
            return None
        return max(0, self.cfg["target_time_ms"] - self.elapsed_ms())

    def _deadline(self, p):
        origin = self.start_decoder_ts if self.cfg["start_mode"] == "grid" else p["first_decoder_ts"]
        return origin + self.cfg["target_time_ms"] if origin is not None and self.cfg["target"] == "time" else None

    def _finish_driver(self, p, timestamp, *, dns=False):
        if p.get("finish_decoder_ts") is not None:
            return False
        p["finish_decoder_ts"] = timestamp
        if not dns:
            p["finish_order"] = timestamp
        # A finished driver can never produce another counted crossing. Free
        # the lock immediately so the next manual-staggered driver can claim
        # it with their first pass.
        if self.active_uid == p["uid"]:
            self.active_uid = None
            self._event("driver_unlock", uid=p["uid"], reason="finish")
        return True

    def _emit_driver_finish(self, p):
        if p.get("first_decoder_ts") is None:
            return
        position = next((row["pos"] for row in self.klasemen() if row["uid"] == p["uid"]), None)
        self._event("driver_finish", uid=p["uid"], tts_name=p["tts_name"],
                    transponder=p.get("transponder"), position=position)

    def _trigger_current_lap_finish(self, timestamp):
        if self._lap_triggered:
            return
        # Current-lap finish is grid-only. Normalization forces staggered lap
        # races to all_laps, where each driver completes every target lap.
        if self.cfg["start_mode"] == "staggered":
            return
        self._lap_triggered = True
        for p in self.peserta:
            if p["transponder"] is None or p["finish_decoder_ts"] is not None:
                continue
            if p["first_decoder_ts"] is None:
                # Grid: everyone shared the global clock, so a driver who
                # never started has no current lap left to finish.
                self._finish_driver(p, timestamp, dns=True)
            else:
                p["finish_at_lap"] = len(p["laps"]) + 1

    def _apply_time_deadlines(self, clock):
        if self.cfg["target"] != "time" or clock is None:
            return
        if self.cfg["start_mode"] == "grid":
            deadline = self._deadline(self.peserta[0]) if self.peserta else None
            if deadline is None or clock < deadline:
                return
            if not self._grid_time_up:
                self._grid_time_up = True
                self._event("time_up", remaining_ms=0)
            # A race where nobody crossed the line is never closed
            # automatically: the operator stops it and everyone becomes DNS.
            if not any(p["transponder"] is not None and p["first_decoder_ts"] is not None
                       for p in self.peserta):
                return
            for p in self.peserta:
                if p["transponder"] is None or p["finish_decoder_ts"] is not None:
                    continue
                p["time_due"] = True
                if p["first_decoder_ts"] is None:
                    self._finish_driver(p, deadline, dns=True)
            return
        for p in self.peserta:
            if p["transponder"] is None or p["finish_decoder_ts"] is not None:
                continue
            deadline = self._deadline(p)
            if deadline is None or clock < deadline or p["time_due"]:
                continue
            p["time_due"] = True
            self._event("time_up", uid=p["uid"], tts_name=p["tts_name"], remaining_ms=0)

    def _announce_remaining(self, clock):
        if self.cfg["target"] != "time" or clock is None:
            return
        target = self.cfg["target_time_ms"]
        thresholds = [value for value in TIME_REMAINING_THRESHOLDS if value < target]
        if not thresholds:
            return

        def crossed(key, remaining):
            sent = self._remaining_sent.setdefault(key, set())
            hit = [value for value in thresholds if value not in sent and remaining <= value]
            if not hit:
                return None
            sent.update(hit)
            return min(hit)

        if self.cfg["start_mode"] == "grid":
            if self.start_decoder_ts is None:
                return
            remaining = self.start_decoder_ts + target - clock
            if remaining <= 0:
                return
            threshold = crossed("grid", remaining)
            if threshold is not None:
                self._event("time_remaining", remaining_ms=max(0, remaining), threshold_ms=threshold)
            return

        active = [p for p in self.peserta if p["transponder"] is not None
                  and p["first_decoder_ts"] is not None and p["finish_decoder_ts"] is None
                  and not p["time_due"]]
        if not active:
            return
        earliest = min(active, key=lambda p: (p["first_decoder_ts"], p["no"]))
        for p in active:
            remaining = p["first_decoder_ts"] + target - clock
            if remaining <= 0:
                continue
            threshold = crossed(p["uid"], remaining)
            if threshold is not None:
                self._event("time_remaining", uid=p["uid"], tts_name=p["tts_name"],
                            remaining_ms=max(0, remaining), threshold_ms=threshold,
                            first_started=p["uid"] == earliest["uid"])

    def catat(self, transponder, *, decoder_ts=None, rssi=None, hit_count=None, dur_us=None, **unused):
        with self.lock:
            self._pause_if_stale(time.monotonic())
            p = next((p for p in self.peserta if p["transponder"] == transponder), None)
            m = self.store.member_for_transponder(transponder) or {}
            entry = dict(transponder=transponder, decoder_timecode=decoder_ts, t=decoder_ts,
                         jam=str(decoder_ts) if decoder_ts is not None else "-",
                         nama=(p["nick"] or p["name"]) if p else (m.get("nick") or m.get("name") or f"TP {transponder}"),
                         rssi=rssi, hit_count=hit_count, dur_us=dur_us, lap=None, skip=True, kmh=None)
            self.log.insert(0, entry)
            self.log = self.log[:100]
            def reject(reason, kind="ignored"):
                entry.update(alasan=reason, status=kind)
                return dict(diterima=False, alasan=reason, entri=entry, pass_kind=kind)
            if isinstance(decoder_ts, bool) or not isinstance(decoder_ts, int) or decoder_ts < 0:
                return reject("Timestamp decoder tidak sah")
            if self.decoder_ts is None or decoder_ts > self.decoder_ts:
                self.decoder_ts = decoder_ts
            self.decoder_received_mono = time.monotonic()
            if not p:
                return reject("Bukan peserta")
            if p.get("finish_decoder_ts") is not None:
                return reject("Peserta sudah finish", "finished")
            if self.status != "live":
                return reject("Timing dijeda" if self.status == "paused" else "Sesi tidak berjalan")
            if (self.cfg["start_mode"] == "staggered"
                    and self.cfg["stagger_mode"] == "manual"
                    and self.active_uid and p["uid"] != self.active_uid):
                active = next((x for x in self.peserta if x["uid"] == self.active_uid), None)
                label = (active.get("nick") or active.get("name")) if active else "lain"
                return reject(f"Bukan driver aktif: {label}", "ignored")
            # A race may be started before the decoder has emitted its first
            # clock packet. Anchor the shared race clock to the first valid
            # passing instead of comparing an integer with None.
            if self.start_decoder_ts is None:
                self.start_decoder_ts = decoder_ts
            if decoder_ts < self.start_decoder_ts:
                return reject("Lintasan sebelum GO")
            self._apply_time_deadlines(decoder_ts)
            if p.get("finish_decoder_ts") is not None:
                return reject("Waktu habis sebelum driver mulai", "finished")
            if (self.cfg["target"] == "time" and p["first_decoder_ts"] is None
                    and self._deadline(p) is not None and decoder_ts >= self._deadline(p)):
                # Nobody started before time-up. Keep the race open for the
                # operator instead of closing as all-DNS, but a late first
                # crossing cannot start a new driver.
                return reject("Waktu habis sebelum driver mulai", "finished")
            previous = p["last_decoder_ts"]
            if previous is not None and decoder_ts <= previous:
                return reject("Timestamp duplikat atau terlambat")
            lap_ms = decoder_ts - previous if previous is not None else None
            if lap_ms is not None and lap_ms < self.cfg["min_lap_ms"]:
                return reject("Di bawah minimum lap")
            if (self.cfg["start_mode"] == "staggered"
                    and self.cfg["stagger_mode"] == "manual"
                    and not self.active_uid):
                # The first valid crossing claims the manual lock. The next
                # driver then has to be pulled explicitly, or can claim it
                # after the previous driver finishes and releases the lock.
                self.active_uid = p["uid"]
                self._event("driver_lock", uid=p["uid"], transponder=transponder,
                            tts_name=p["tts_name"])
            origin = previous is None
            if p["first_decoder_ts"] is None:
                p["first_decoder_ts"] = decoder_ts
            p["last_decoder_ts"] = decoder_ts
            p["last_race_crossing_ts"] = decoder_ts
            p["needs_baseline"] = False
            p["dur_us"] = dur_us
            if not origin:
                p["laps"].append(lap_ms)
                self._lap_id += 1
                p["lap_meta"].append({"id": self._lap_id, "source": "decoder",
                                      "decoder_timecode": decoder_ts})
                self._global_laps += 1
            self._crossing_seq += 1
            p["crossing_seq"] = self._crossing_seq
            p["last_crossing_seq"] = self._crossing_seq
            speed = kmh((self.race_track or {}).get("loop_width_m"), dur_us)
            p["passings"].append(dict(decoder_timecode=decoder_ts, rssi=rssi, hit_count=hit_count,
                                      pass_duration_us=dur_us, speed_kmh=speed,
                                      lap_ms=lap_ms, origin=origin))
            entry.update(lap=len(p["laps"]), skip=False, kmh=speed, origin=origin,
                         status="origin" if origin else "lap")

            deadline = self._deadline(p)
            finished = False
            if self.cfg["target"] == "time":
                if deadline is not None and decoder_ts >= deadline:
                    p["time_due"] = True
                    finished = True
            elif self.cfg["target"] == "laps":
                if self.cfg["lap_finish_mode"] == "current_lap":
                    if not self._lap_triggered and len(p["laps"]) >= self.cfg["value"]:
                        self._trigger_current_lap_finish(decoder_ts)
                        finished = True
                    elif self._lap_triggered:
                        finish_at = p.get("finish_at_lap")
                        finished = finish_at is not None and len(p["laps"]) >= finish_at
                else:
                    finished = len(p["laps"]) >= self.cfg["value"]
            if finished:
                self._finish_driver(p, decoder_ts)

            rows = self.klasemen()
            current = next((row for row in rows if row.get("uid") == p["uid"]), None)
            position = current.get("pos") if current else None
            previous_position = self._last_positions.get(p["uid"])
            if not origin and previous_position is not None and position != previous_position:
                self._event("position_change", uid=p["uid"], tts_name=p["tts_name"],
                            position=position, previous_position=previous_position,
                            transponder=transponder)
            if position is not None:
                self._last_positions[p["uid"]] = position
            if (not origin and self._best_lap_ms is None) or (not origin and lap_ms < self._best_lap_ms):
                self._best_lap_ms = lap_ms
                self._global_best = {"uid":p["uid"], "tts_name":p["tts_name"],
                                     "lap_ms":lap_ms, "global_lap":self._global_laps}
                self._event("best_lap", uid=p["uid"], tts_name=p["tts_name"],
                            lap_ms=lap_ms, global_lap=self._global_laps,
                            position=position, transponder=transponder)
            finish_target = p.get("finish_at_lap") if self._lap_triggered else self.cfg["value"]
            last_lap = (self.cfg["target"] == "laps" and not finished
                        and self.cfg["lap_finish_mode"] == "current_lap"
                        and finish_target is not None and len(p["laps"]) == finish_target - 1)
            if not last_lap and self.cfg["target"] == "laps" and not finished and not self._lap_triggered:
                last_lap = len(p["laps"]) == self.cfg["value"] - 1
            if last_lap:
                self._event("last_lap", uid=p["uid"], tts_name=p["tts_name"],
                            position=position, transponder=transponder)
            if finished:
                self._emit_driver_finish(p)
            crossing = dict(uid=p["uid"], tts_name=p["tts_name"], transponder=transponder,
                            lap=len(p["laps"]), lap_ms=lap_ms, position=position,
                            global_lap=self._global_laps, last_lap=last_lap, finished=finished,
                            origin=origin, position_changed=previous_position is not None and position != previous_position)
            if not origin:
                self._event("lap", **crossing)
            self._event("driver_passing", **crossing)
            done = self._check_finished()
            return dict(diterima=True, lap=len(p["laps"]), lap_ms=lap_ms, entri=entry, selesai=done,
                        pass_kind="origin" if origin else "lap", driver_finished=finished)

    def _check_finished(self):
        active = [p for p in self.peserta if p["transponder"] is not None]
        # At least one driver must have actually completed the race. A race
        # where nobody started waits for the operator instead of closing as
        # an all-DNS result.
        started_finisher = any(p["first_decoder_ts"] is not None
                               and p["finish_decoder_ts"] is not None for p in active)
        if (self.status == "live" and active and started_finisher
                and all(p["finish_decoder_ts"] is not None for p in active)):
            reason = "Waktu habis" if self.cfg["target"] == "time" else "Semua driver menyelesaikan target"
            self._selesai(reason)
            return True
        return False

    def cek_waktu(self):
        with self.lock:
            if self._pause_if_stale(time.monotonic()):
                return False
            if self.status == "countdown":
                self._countdown_tick()
            if self.status != "live":
                return False
            self._stagger_calls()
            if self.cfg["target"] == "time" and self.decoder_ts is not None:
                self._apply_time_deadlines(self.decoder_ts)
                self._announce_remaining(self.decoder_ts)
                return self._check_finished()
            return False

    def _selesai(self, reason):
        self.end_decoder_ts = self._paused_decoder_ts if self.status == "paused" else self.decoder_ts
        self.status = "done"
        self.akhir_wall = time.time()
        self.alasan_selesai = reason
        self.active_uid = None
        final_rows = self.klasemen()
        self._event("finish", message=reason,
                    results=[{"uid": row.get("uid"), "position": row.get("pos"),
                              "tts_name": row.get("tts_name") or ""}
                             for row in final_rows])

    def selesai(self, alasan="Dihentikan operator"):
        with self.lock:
            if self.status not in ("live", "paused", "countdown"):
                raise ValueError("Sesi tidak sedang berjalan")
            self._selesai(alasan)
            return self.snapshot()

    # -- manual corrections and the staggered driver lock -----------------
    def _correction_open(self):
        if self.status not in ("live", "paused", "done"):
            raise ValueError("Koreksi lap hanya tersedia saat race berjalan atau selesai")
        if self.saved_id or self.discarded:
            raise ValueError("Hasil sudah disimpan atau dibuang; koreksi tidak dapat diubah")

    def _driver_for(self, uid):
        p = next((p for p in self.peserta if p.get("uid") == uid), None)
        if not p:
            raise ValueError("Driver tidak ditemukan")
        return p

    def _ensure_lap_meta(self, p):
        laps = p.get("laps") or []
        meta = p.get("lap_meta")
        if not isinstance(meta, list) or len(meta) != len(laps):
            existing = meta if isinstance(meta, list) else []
            meta = []
            for i in range(len(laps)):
                item = dict(existing[i]) if i < len(existing) and isinstance(existing[i], dict) else {}
                if item.get("id") is None:
                    self._lap_id += 1
                    item["id"] = self._lap_id
                item["source"] = str(item.get("source") or "decoder")
                if item["source"] in SYNTHETIC_SOURCES:
                    item["source"] = "estimated"
                meta.append(item)
            p["lap_meta"] = meta
        for item in meta:
            if item.get("id") is None:
                self._lap_id += 1
                item["id"] = self._lap_id
            item["source"] = str(item.get("source") or "decoder")
            if item["source"] in SYNTHETIC_SOURCES:
                item["source"] = "estimated"
        return meta

    def _lap_index(self, p, index=None, lap_id=None):
        meta = self._ensure_lap_meta(p)
        if lap_id not in (None, ""):
            for i, item in enumerate(meta):
                if str(item.get("id")) == str(lap_id):
                    return i
            raise ValueError("Lap yang dipilih sudah berubah; muat ulang detail driver")
        try:
            i = int(index)
        except (TypeError, ValueError):
            raise ValueError("Pilih lap yang akan dikoreksi")
        if not 0 <= i < len(p["laps"]):
            raise ValueError("Lap yang dipilih tidak ditemukan")
        return i

    def _snapshot_driver(self, p):
        fields = ("laps", "lap_meta", "passings", "first_decoder_ts", "last_decoder_ts",
                  "finish_decoder_ts", "finish_order", "finish_at_lap", "crossing_seq",
                  "last_crossing_seq", "last_race_crossing_ts", "time_due", "needs_baseline")
        return {key: copy.deepcopy(p.get(key)) for key in fields}

    def _record_correction(self, action, uid, detail, before):
        self._corrections.append({"action": action, "uid": uid, "detail": detail,
                                  "at": time.time(), "before": before})
        self._corrections = self._corrections[-20:]

    def _sync_last_crossing(self, p):
        """Point the effective last crossing at the remaining final lap.

        Raw decoder passings stay untouched for audit, but result time must
        not keep the timestamp of a lap the operator just removed.
        """
        meta = self._ensure_lap_meta(p)
        times = [item.get("decoder_timecode") for item in meta
                 if item.get("source") not in SYNTHETIC_SOURCES
                 and item.get("decoder_timecode") is not None]
        if times:
            crossing = max(times)
        else:
            crossing = p.get("first_decoder_ts")
        p["last_decoder_ts"] = crossing
        p["last_race_crossing_ts"] = crossing

    def _recompute_global_stats(self):
        self._global_laps = sum(len(p["laps"]) for p in self.peserta)
        best = None
        running = 0
        for p in self.peserta:
            meta = self._ensure_lap_meta(p)
            for i, lap_ms in enumerate(p["laps"]):
                running += 1
                if meta[i]["source"] in SYNTHETIC_SOURCES:
                    continue
                if best is None or lap_ms < best[0]:
                    best = (lap_ms, p, i, running)
        self._last_positions = {}
        if best:
            lap_ms, p, _, global_lap = best
            self._best_lap_ms = lap_ms
            self._global_best = {"uid": p["uid"], "tts_name": p["tts_name"],
                                 "lap_ms": lap_ms, "global_lap": global_lap}
        else:
            self._best_lap_ms = None
            self._global_best = None

    def _recompute_finishes(self):
        if self.status not in ("live", "paused"):
            return
        for p in self.peserta:
            if p["transponder"] is None or p["first_decoder_ts"] is None:
                continue
            if self.cfg["target"] == "laps":
                target = p.get("finish_at_lap") if self._lap_triggered else self.cfg["value"]
                reached = target is not None and len(p["laps"]) >= target
                if reached and p["finish_decoder_ts"] is None:
                    timestamp = p.get("last_race_crossing_ts") or p.get("last_decoder_ts")
                    if timestamp is not None:
                        self._finish_driver(p, timestamp)
                        self._emit_driver_finish(p)
                elif not reached and p["finish_decoder_ts"] is not None:
                    p["finish_decoder_ts"] = None
                    p["finish_order"] = None

    def _after_correction(self):
        self._recompute_global_stats()
        self._recompute_finishes()
        if self.status == "live":
            self._check_finished()

    def koreksi_tambah(self, uid, index=None, lap_id=None):
        """Split one long lap into an estimated missing lap plus its remainder."""
        with self.lock:
            self._correction_open()
            p = self._driver_for(uid)
            if not p["laps"]:
                raise ValueError("Belum ada lap untuk dibagi")
            i = self._lap_index(p, index, lap_id)
            meta = self._ensure_lap_meta(p)
            lap_ms = int(p["laps"][i])
            if lap_ms < 2:
                raise ValueError("Lap terlalu pendek untuk dibagi")
            others = [ms for j, ms in enumerate(p["laps"])
                      if j != i and meta[j]["source"] not in SYNTHETIC_SOURCES]
            base = statistics.median(others) if others else lap_ms / 2
            estimate = int(round(base))
            estimate = max(1, min(lap_ms - 1, estimate))
            remainder = lap_ms - estimate
            before = self._snapshot_driver(p)
            old = dict(meta[i])
            self._lap_id += 1
            estimated = dict(old, id=self._lap_id, source="estimated",
                             split_of=old.get("id"), estimated_ms=estimate)
            # Give both halves fresh ids. Keeping the old id on the real
            # remainder would carry over a previously reviewed warning and
            # could hide a still-suspicious remaining lap after the split.
            self._lap_id += 1
            remainder_meta = dict(old, id=self._lap_id, split_of=old.get("id"))
            p["laps"][i:i+1] = [estimate, remainder]
            meta[i:i+1] = [estimated, remainder_meta]
            self._record_correction("plus", uid,
                                    {"index": i, "lap_ms": lap_ms, "estimated_ms": estimate},
                                    before)
            self._after_correction()
            return self.snapshot()

    def koreksi_kurang(self, uid, index=None, lap_id=None):
        """Remove an accidental crossing and merge its time into the next lap."""
        with self.lock:
            self._correction_open()
            p = self._driver_for(uid)
            if not p["laps"]:
                raise ValueError("Belum ada lap untuk dihapus")
            i = self._lap_index(p, index, lap_id)
            meta = self._ensure_lap_meta(p)
            before = self._snapshot_driver(p)
            removed = int(p["laps"][i])
            removed_meta = dict(meta[i])
            removed_last = i == len(p["laps"]) - 1
            if not removed_last:
                p["laps"][i+1] += removed
                merged_estimated = (removed_meta["source"] in SYNTHETIC_SOURCES
                                    and meta[i+1]["source"] in SYNTHETIC_SOURCES)
                meta[i+1]["source"] = "estimated" if merged_estimated else "decoder"
                meta[i+1]["merged_from"] = removed_meta.get("id")
                merged_into = meta[i+1].get("id")
            else:
                merged_into = None
            del p["laps"][i]
            del meta[i]
            if removed_last:
                # The removed crossing was the finish origin. Keep a lap-target
                # finish only when the driver still has enough real laps, and
                # re-anchor it to the new final crossing; otherwise clear it.
                had_finish = p.get("finish_decoder_ts") is not None
                target = (p.get("finish_at_lap") if self._lap_triggered
                          else self.cfg["value"])
                still_reached = (self.cfg["target"] == "laps" and target is not None
                                 and len(p["laps"]) >= target)
                self._sync_last_crossing(p)
                if had_finish and still_reached:
                    p["finish_decoder_ts"] = p.get("last_race_crossing_ts")
                    p["finish_order"] = p.get("last_race_crossing_ts")
                elif had_finish:
                    p["finish_decoder_ts"] = None
                    p["finish_order"] = None
            self._record_correction("minus", uid,
                                    {"index": i, "lap_ms": removed,
                                     "merged_into": merged_into, "removed_id": removed_meta.get("id")},
                                    before)
            self._after_correction()
            return self.snapshot()

    def reset_start(self, uid):
        """Clear one driver's race data so they finish as DNS unless restarted."""
        with self.lock:
            self._correction_open()
            p = self._driver_for(uid)
            before = self._snapshot_driver(p)
            self._clear_driver(p)
            self._lap_reviews.pop(uid, None)
            if self.active_uid == uid:
                self.active_uid = None
            self._record_correction("reset", uid, {}, before)
            self._after_correction()
            return self.snapshot()

    def undo_koreksi(self):
        with self.lock:
            self._correction_open()
            if not self._corrections:
                raise ValueError("Belum ada koreksi untuk dibatalkan")
            item = self._corrections.pop()
            p = self._driver_for(item["uid"])
            for key, value in item["before"].items():
                p[key] = copy.deepcopy(value)
            if p.get("lap_meta") is None:
                p["lap_meta"] = []
            self._after_correction()
            return self.snapshot()

    def tinjau_lap(self, uid, lap_id):
        """Mark a suspicious-lap warning as reviewed so it stays dismissed."""
        with self.lock:
            self._correction_open()
            p = self._driver_for(uid)
            meta = self._ensure_lap_meta(p)
            if not any(str(item.get("id")) == str(lap_id) for item in meta):
                raise ValueError("Lap yang ditinjau sudah berubah")
            self._lap_reviews.setdefault(uid, set()).add(str(lap_id))
            return self.snapshot()

    def kunci_driver(self, uid):
        with self.lock:
            if self.status not in ("live", "paused"):
                raise ValueError("Tarik driver hanya tersedia saat race berjalan")
            if self.cfg["start_mode"] != "staggered" or self.cfg["stagger_mode"] != "manual":
                raise ValueError("Kunci driver hanya dipakai pada staggered manual")
            p = self._driver_for(uid)
            if p["transponder"] is None:
                raise ValueError("Driver belum memiliki transponder")
            if p["finish_decoder_ts"] is not None:
                raise ValueError("Driver sudah finish")
            self.active_uid = uid
            self._event("driver_lock", uid=uid, transponder=p["transponder"],
                        tts_name=p["tts_name"])
            return self.snapshot()

    def lepas_driver(self):
        with self.lock:
            if self.status not in ("live", "paused"):
                raise ValueError("Lepas driver hanya tersedia saat race berjalan")
            self.active_uid = None
            self._event("driver_unlock")
            return self.snapshot()

    def _real_lap_entries(self, p):
        meta = self._ensure_lap_meta(p)
        return [(i, int(ms), item.get("id")) for i, (ms, item) in enumerate(zip(p["laps"], meta))
                if item["source"] not in SYNTHETIC_SOURCES]

    def _warnings(self):
        warnings = []
        for p in self.peserta:
            real = self._real_lap_entries(p)
            if len(real) < SUSPICIOUS_MIN_LAPS:
                continue
            median = statistics.median([ms for _, ms, _ in real])
            if median <= 0:
                continue
            reviewed = self._lap_reviews.get(p["uid"], set())
            for i, ms, lap_id in real:
                kind = None
                if ms > median * SUSPICIOUS_LONG_RATIO:
                    kind = "long"
                elif ms < median * SUSPICIOUS_SHORT_RATIO:
                    kind = "short"
                if not kind:
                    continue
                warnings.append({"uid": p["uid"], "name": p["nick"] or p["name"],
                                 "no": p["no"], "index": i, "lap": i + 1,
                                 "lap_id": str(lap_id), "lap_ms": ms,
                                 "median_ms": int(round(median)), "kind": kind,
                                 "reviewed": str(lap_id) in reviewed})
        return warnings

    def klasemen(self):
        from .race_results import result_rows
        with self.lock:
            drivers = []
            for p in self.peserta:
                d = dict(p, laps=list(p["laps"]), lap_meta=copy.deepcopy(p.get("lap_meta") or []),
                         passings=list(p["passings"]))
                d["result_origin_ts"] = (self.start_decoder_ts
                                         if self.cfg["start_mode"] == "grid"
                                         else p["first_decoder_ts"])
                drivers.append(d)
            rows = result_rows(drivers, self.cfg)
            clock = self.end_decoder_ts if self.status == "done" else self._paused_decoder_ts if self.status == "paused" else self.decoder_ts
            for row in rows:
                deadline = self._deadline(row)
                origin = row.get("result_origin_ts")
                end = row["finish_decoder_ts"] if row["finish_decoder_ts"] is not None else clock
                row["elapsed_ms"] = max(0, end-origin) if origin is not None and end is not None else None
                row["remaining_ms"] = max(0, deadline-clock) if deadline is not None and clock is not None else None
                if self.status == "done":
                    # Show the same labels the archive will store: an unstarted
                    # driver is DNS, a started driver without a finish crossing
                    # (manual Stop) is DNF. NC is a classification, not a
                    # replacement for the participation label.
                    row["result_status"] = ("DNS" if row.get("first_decoder_ts") is None
                                            else "FIN" if row.get("finish_decoder_ts") is not None
                                            else "DNF")
                    from .race_config import RANK_MIN_LAPS
                    needed = RANK_MIN_LAPS.get(row.get("rank_mode"), 1)
                    row["classified"] = (row["result_status"] != "DNS"
                                         and row.get("real_laps", 0) >= needed)
                    row["classification"] = ("NC" if not row["classified"]
                                             else row["result_status"])
            return rows

    def simpan(self, nama: Optional[str] = None):
        with self.lock:
            if self.saved_id:
                race = self.store.race(self.saved_id)
                return dict(id=self.saved_id, nama=race["name"], jumlah_lap=sum(len(p["laps"]) for p in self.peserta), pembalap=len(self.peserta))
            if self.discarded or self.status not in ("done", "live", "paused"):
                raise ValueError("Belum ada sesi untuk disimpan")
            if self.status != "done":
                self._selesai("Disimpan operator")
            track = self.race_track or self._track() or {}
            rows = self.klasemen()
            for row in rows:
                row["result_status"] = "DNS" if row["first_decoder_ts"] is None else "FIN" if row["finish_decoder_ts"] is not None else "DNF"
            rid = str(uuid.uuid4())
            name = str(nama or "").strip() or f"{self.cfg['nama']} #{len(self.store.races()) + 1}"
            race = dict(id=rid, name=name, track_id=self.track_id, track_name=track.get("name"),
                        track_width=track.get("width_m"), cfg=dict(self.cfg), started_at=self.mulai_wall or time.time(),
                        ended_at=self.akhir_wall, status="saved", sync="belum", start_decoder_ts=self.start_decoder_ts,
                        end_decoder_ts=self.end_decoder_ts, loop_width_m=track.get("loop_width_m"),
                        finish_reason=self.alasan_selesai, timing_interrupted=self.timing_interrupted,
                        drivers=rows, log=list(self.log),
                        corrections=[{k: v for k, v in item.items() if k != "before"}
                                     for item in self._corrections],
                        lap_reviews={uid: sorted(values)
                                     for uid, values in self._lap_reviews.items() if values})
            self.store.simpan_race(race)
            winner = min((d for d in rows if d["best_ms"] is not None), key=lambda d:d["best_ms"], default=None)
            if winner and not self.timing_interrupted:
                self.store.perbarui_rekor(self.track_id, winner["best_ms"], winner["nick"] or winner["name"])
            self.saved_id = rid
            return dict(id=rid, nama=name, jumlah_lap=sum(d["n_lap"] for d in rows), pembalap=len(rows))

    def buang(self):
        with self.lock:
            if self.status == "idle":
                raise ValueError("Tidak ada sesi untuk dibuang")
            if self.saved_id:
                raise ValueError("Sesi sudah disimpan; hapus melalui History")
            if self.status != "done":
                self._selesai("Dibuang operator")
            self.discarded = True

    def reset(self):
        with self.lock:
            if self.status != "idle" and (self.status != "done" or not (self.saved_id or self.discarded)):
                raise ValueError("Simpan atau buang sesi sebelum Reset")
            self._clear_session()
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            countdown = self.status == "countdown"
            can_correct = (self.status in ("live", "paused", "done")
                           and not self.saved_id and not self.discarded)
            return dict(status=self.status, session_id=self.session_id, cfg=dict(self.cfg), track_id=self.track_id, track=self._track(),
                        peserta=[dict(p, laps=list(p["laps"]), lap_meta=copy.deepcopy(p.get("lap_meta") or []),
                                      passings=list(p["passings"])) for p in self.peserta],
                        klasemen=self.klasemen(), log=list(self.log[:60]), elapsed_ms=self.elapsed_ms(), sisa_ms=self.sisa_ms(),
                        pilihan=self.pilihan, alasan_selesai=self.alasan_selesai, start_decoder_ts=self.start_decoder_ts,
                        clock_stale=time.monotonic()-self.decoder_received_mono > 3,
                        timing_interrupted=self.timing_interrupted, interrupted=self.status == "paused",
                        saved_id=self.saved_id, discarded=self.discarded,
                        can_reset=self.status == "done" and bool(self.saved_id or self.discarded),
                        countdown_value=self._last_countdown if countdown else None,
                        countdown_remaining_ms=max(0,int((self._go_due-time.monotonic())*1000)) if countdown else 0,
                        global_laps=self._global_laps, global_best=dict(self._global_best) if self._global_best else None,
                        active_uid=self.active_uid,
                        can_lock=(self.status in ("live", "paused")
                                  and self.cfg["start_mode"] == "staggered"
                                  and self.cfg["stagger_mode"] == "manual"),
                        can_correct=can_correct,
                        warnings=self._warnings(),
                        corrections=[{k: v for k, v in item.items() if k != "before"}
                                     for item in self._corrections],
                        events=list(self.events))
