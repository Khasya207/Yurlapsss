"""Tests for YurLaps v2: timeline capture, TTS cues, overlay MP4 and live API.

Run:  python3 -m unittest tests.test_overlay
"""
from __future__ import annotations

import array
import io
import json
import os
import queue as queue_mod
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import overlay as overlay_mod
from app import overlay_tts
from app import timeline as timeline_mod
from app.club import ClubStore
from app.config import APP_VERSION, Config
from app.engine import Engine
from app.events import default_format
from app.overlay import (
    COLUMN_KEYS,
    DEFAULT_COLUMNS,
    DEFAULT_OVERLAY,
    FONT_CHOICES,
    OVERLAY_PRESETS,
    OverlayError,
    RenderJob,
    encode_mp4,
    encoder_status,
    find_ffmpeg,
    overlay_config_payload,
    overlay_settings,
    overlay_status,
    overlay_video_path,
    scope_key,
    sound_snapshot,
    video_url,
)
from app.overlay_tts import (
    AUDIO_GAP_MS,
    best_lap_text,
    build_audio_track,
    build_tts_cues,
    countdown_words,
    default_assemble,
    default_synth,
    finish_phrase,
    last_lap_phrase,
    position_phrase,
    race_finish_phrase,
    remaining_words,
    spell_english_number,
    spell_indonesian_number,
    spell_number,
    time_up_phrase,
    time_words,
)
from app.timeline import (
    END_PAD_MS,
    HOLD_AFTER_FINISH_MS,
    TimelineRecorder,
    timeline_summary,
)
from app.webapp import AppContext, EventBus, make_handler

TL_TIMELINE_MSG = (
    "Sesi lama ini belum memiliki timeline. Overlay hanya dapat dibuat dari "
    "sesi yang dijalankan setelah fitur overlay tersedia.")
TL_TIMELINE_EN = (
    "This old session has no timeline yet. Overlays can only be created from "
    "sessions run after the overlay feature became available.")
FFMPEG_MSG = (
    "Encoder video (ffmpeg) belum tersedia. Pasang build aplikasi Windows "
    "lengkap atau atur YURLAPS_FFMPEG menuju executable ffmpeg.")
FFMPEG_EN = (
    "The video encoder (ffmpeg) is not available yet. Install the full Windows "
    "app build or set YURLAPS_FFMPEG to the ffmpeg executable.")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def make_timeline_payload(*, duration_ms=2000, kind="quick", meta=None,
                          events=None, frames=None, cfg=None):
    return {
        "version": 1,
        "kind": kind,
        "session_id": "sess-1",
        "started_at": 100.0,
        "ended_at": 103.0,
        "duration_ms": duration_ms,
        "cfg": cfg if isinstance(cfg, dict) else {
            "name": "Quick Race", "target": "time", "value": 60,
            "sound": True, "start_mode": "grid",
        },
        "meta": meta if isinstance(meta, dict) else {
            "name": "Quick Race", "track": "Test Track",
        },
        "frames": frames if frames is not None else [
            {"t": 0, "status": "live", "rows": []},
            {"t": 1000, "status": "done",
             "rows": [{"pos": 1, "name": "Alpha", "laps": 1,
                       "best_ms": 10234, "last_lap_ms": 10234}]},
        ],
        "events": list(events or []),
    }


def make_wav(duration_ms, rate=16000, channels=1, sample=1000, samples=None):
    frames = max(1, int(round(rate * duration_ms / 1000.0)))
    if samples is None:
        samples = [sample] * (frames * channels)
    pcm = array.array("h", samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(pcm.tobytes())
    return buf.getvalue()


def read_wav(source):
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else str(source)
    with wave.open(stream, "rb") as reader:
        params = (reader.getnchannels(), reader.getsampwidth(),
                  reader.getframerate(), reader.getnframes())
        raw = reader.readframes(reader.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    return params, samples


def match_events(events, expected):
    return [(e["t_ms"], e["text"]) for e in events] == list(expected)


def wait_for(predicate, timeout=4.0, message="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out waiting for " + message)


def drain_queue(q, idle=0.08):
    items = []
    while True:
        try:
            items.append(q.get(timeout=idle))
        except queue_mod.Empty:
            return items


def tts_sound(**overrides):
    base = {
        "sound_passing": True, "sound_ignore": True, "sound_countdown": True,
        "announce_driver": False, "announce_position_change": False,
        "announce_position_mode": "off", "announce_lap": False,
        "announce_best_lap": False, "announce_best_lap_mode": "off",
        "announce_best_lap_every": 3, "announce_last_lap": False,
        "announce_finish": True, "announce_practice_lap": True,
        "announce_time_up": True, "announce_remaining_scope": "off",
        "tts_language": "id-ID", "tts_voice": "M1", "tts_rate": 1.0,
    }
    base.update(overrides)
    return base


def ev(t, event_id, kind, **fields):
    return {"t": t, "event": dict(id=event_id, kind=kind, **fields)}


def audio_timeline(events, *, duration_ms=1000, cfg=None):
    base_cfg = {"name": "Test", "sound": True, "start_mode": "grid",
                "target": "time", "value": 60}
    if cfg:
        base_cfg.update(cfg)
    return {
        "version": 1, "kind": "quick", "session_id": "s",
        "duration_ms": duration_ms, "cfg": base_cfg, "meta": {},
        "frames": [{"t": 0, "status": "live", "rows": []}],
        "events": events,
    }


class FakeClock:
    def __init__(self, start=100.0, wall=1000.0):
        self.mono = start
        self.wall = wall

    def advance(self, seconds):
        self.mono += seconds
        self.wall += seconds

    def monotonic(self):
        return self.mono

    def time(self):
        return self.wall


# ---------------------------------------------------------------------------
# Timeline recorder
# ---------------------------------------------------------------------------
class TimelineRecorderTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.time_patch = patch.object(timeline_mod, "time", self.clock)
        self.time_patch.start()
        self.addCleanup(self.time_patch.stop)

    def recorder(self, **kw):
        options = dict(kind="quick", session_id="sess-1",
                       cfg={"name": "Race", "target": "time", "value": 60},
                       meta={"name": "Race", "track": "Test Track"})
        options.update(kw)
        return TimelineRecorder(**options)

    def test_capture_dedups_clock_fields_and_force_appends(self):
        rec = self.recorder()
        self.assertEqual(rec.kind, "quick")
        self.assertEqual(rec.started_at, 1000.0)
        rec.capture({"status": "countdown", "elapsed_ms": 0, "server_time": 1,
                     "rows": []})
        self.assertEqual(len(rec.frames), 1)
        frame = rec.frames[0]
        self.assertEqual(frame["t"], 0)
        self.assertEqual(frame["status"], "countdown")
        self.assertNotIn("server_time", frame)
        self.assertEqual(frame["elapsed_ms"], 0)
        # Clock-only changes are deduplicated.
        self.clock.advance(0.5)
        rec.capture({"status": "countdown", "elapsed_ms": 500, "server_time": 9,
                     "rows": []})
        self.assertEqual(len(rec.frames), 1)
        # force=True always records a new frame.
        rec.capture({"status": "countdown", "elapsed_ms": 500, "server_time": 9,
                     "rows": []}, force=True)
        self.assertEqual(len(rec.frames), 2)
        self.assertEqual(rec.frames[1]["t"], 500)
        self.assertNotIn("server_time", rec.frames[1])
        # Payload data changes create a frame without force.
        self.clock.advance(0.2)
        rec.capture({"status": "live", "elapsed_ms": 700, "rows": [
            {"pos": 1, "name": "Alpha"}]})
        self.assertEqual(len(rec.frames), 3)
        self.assertEqual(rec.frames[2]["t"], 700)
        self.assertEqual(rec.frames[2]["status"], "live")
        self.assertFalse(rec.finished)

    def test_done_freezes_hold_and_correction_replaces_final_frame(self):
        rec = self.recorder()
        rec.capture({"status": "live", "rows": [{"pos": 1, "name": "Alpha"}]})
        self.clock.advance(2.0)
        rec.capture({"status": "done", "rows": [{"pos": 1, "name": "Alpha"}]})
        self.assertTrue(rec.finished)
        self.assertEqual(rec.duration_ms, 2000 + HOLD_AFTER_FINISH_MS)
        self.assertEqual(rec.ended_at, 1002.0)
        self.assertEqual(len(rec.frames), 2)
        self.assertEqual(rec.frames[-1]["t"], 2000)
        # Later polling never stretches the hold or appends frames.
        self.clock.advance(5.0)
        rec.capture({"status": "done", "rows": [
            {"pos": 1, "name": "Alpha"}, {"pos": 2, "name": "Beta"}]})
        self.assertEqual(len(rec.frames), 2)
        self.assertEqual(rec.frames[-1]["t"], 2000)
        self.assertEqual(len(rec.frames[-1]["rows"]), 2)
        rec.capture({"status": "live", "rows": []})
        self.assertEqual(len(rec.frames), 2)
        self.assertEqual(rec.frames[-1]["status"], "done")
        self.assertEqual(rec.duration_ms, 2000 + HOLD_AFTER_FINISH_MS)
        payload = rec.to_payload()
        self.assertEqual(payload["duration_ms"], 2000 + HOLD_AFTER_FINISH_MS)
        self.assertEqual(payload["ended_at"], 1002.0)
        self.assertEqual(len(payload["frames"]), 2)
        self.assertEqual(payload["version"], 1)
        # Returned payloads are deep copies.
        payload["cfg"]["name"] = "changed"
        payload["meta"]["name"] = "changed"
        self.assertEqual(rec.cfg["name"], "Race")
        self.assertEqual(rec.meta["name"], "Race")

    def test_record_event_offsets_and_finished_ignores_events(self):
        rec = self.recorder()
        rec.capture({"status": "live", "rows": []})
        self.clock.advance(0.25)
        original = {"id": 1, "kind": "go"}
        rec.record_event(original)
        original["kind"] = "mutated"
        self.assertEqual(rec.events, [{"t": 250, "event": {"id": 1, "kind": "go"}}])
        rec.record_event("not a dict")  # ignored
        rec.record_event(None)          # ignored
        self.assertEqual(len(rec.events), 1)
        self.clock.advance(0.5)
        rec.capture({"status": "done", "rows": []})
        self.assertTrue(rec.finished)
        rec.record_event({"id": 2, "kind": "late"})
        self.assertEqual(len(rec.events), 1)

    def test_unfinished_payload_uses_end_pad_and_ensure_started(self):
        rec = self.recorder()
        empty = rec.to_payload()
        self.assertEqual(empty["frames"], [])
        self.assertEqual(empty["duration_ms"], 600)
        rec.ensure_started({"status": "countdown", "rows": []})
        rec.ensure_started({"status": "live", "rows": []})  # keeps first frame
        self.assertEqual(len(rec.frames), 1)
        self.assertEqual(rec.frames[0]["status"], "countdown")
        self.clock.advance(1.2)
        rec.capture({"status": "live", "rows": []})
        payload = rec.to_payload()
        self.assertEqual(payload["duration_ms"], 1200 + END_PAD_MS)
        self.assertEqual(rec.to_payload(end_pad_ms=0)["duration_ms"], 1200)
        self.assertIsNone(payload["ended_at"])
        self.assertFalse(rec.finished)

    def test_timeline_summary_validation_and_fallback_duration(self):
        self.assertIsNone(timeline_summary(None))
        self.assertIsNone(timeline_summary({}))
        self.assertIsNone(timeline_summary({"frames": []}))
        self.assertIsNone(timeline_summary({"frames": "nope"}))
        data = {"kind": "event", "duration_ms": 0,
                "frames": [{"t": 0, "status": "live"}, {"t": 4500, "status": "done"}],
                "events": [{"t": 10, "event": {"id": 1}}, {"t": 20, "event": {"id": 2}}],
                "started_at": 123.0, "meta": {"name": "Event"}}
        summary = timeline_summary(data)
        self.assertEqual(summary, {
            "kind": "event", "duration_ms": 4500 + END_PAD_MS,
            "frames": 2, "events": 2, "started_at": 123.0,
            "meta": {"name": "Event"},
        })
        data["meta"]["name"] = "changed"
        self.assertEqual(summary["meta"]["name"], "Event")
        # Zero durations clamp to a minimum of 600 ms.
        self.assertEqual(timeline_summary({"frames": [{"t": 0}],
                                           "duration_ms": -10})["duration_ms"], 600)
        self.assertEqual(timeline_summary({"frames": [{"t": -900}],
                                           "duration_ms": 1})["duration_ms"], 600)

    def test_recorder_payload_round_trips_through_summary(self):
        rec = self.recorder(kind="event", meta={"event_id": "event-1"})
        rec.capture({"status": "countdown", "rows": []})
        self.clock.advance(1.0)
        rec.record_event({"id": 1, "kind": "go"})
        rec.capture({"status": "done", "rows": [{"pos": 1, "name": "Alpha"}]})
        payload = rec.to_payload()
        summary = timeline_summary(payload)
        self.assertEqual(summary["kind"], "event")
        self.assertEqual(summary["duration_ms"], 1000 + HOLD_AFTER_FINISH_MS)
        self.assertEqual(summary["frames"], 2)
        self.assertEqual(summary["events"], 1)
        self.assertEqual(summary["meta"], {"event_id": "event-1"})


# ---------------------------------------------------------------------------
# Overlay settings & config payload
# ---------------------------------------------------------------------------
class OverlaySettingsTests(unittest.TestCase):
    def test_defaults_and_partial_normalization(self):
        defaults = overlay_settings(None)
        self.assertEqual(defaults, DEFAULT_OVERLAY)
        self.assertEqual(defaults["preset"], "broadcast")
        self.assertEqual(defaults["columns"], DEFAULT_COLUMNS)
        self.assertEqual(set(OVERLAY_PRESETS), {"broadcast", "minimal", "motorsport"})
        self.assertEqual(tuple(FONT_CHOICES), ("system", "condensed", "mono"))
        self.assertEqual(tuple(COLUMN_KEYS),
                         ("pos", "name", "laps", "last", "best", "gap", "total", "status"))
        # Mutating a result must not leak into the module constants.
        defaults["columns"]["total"] = True
        self.assertFalse(DEFAULT_COLUMNS["total"])

        custom = overlay_settings({
            "preset": " MINIMAL ", "font": "Mono",
            "panel_color": "#AABBCC", "accent_color": "#00FF00",
            "text_color": "#FFFFFF", "muted_color": "#b8c7d6",
            "highlight_color": "#ffd166", "panel_opacity": "0.5",
            "radius": "12", "rows": 8, "header": False,
            "show_event_name": False, "show_track": False,
            "show_clock": False, "show_target": False, "show_branding": False,
            "branding_text": "  Club Race  ",
            "columns": {"total": True, "gap": False, "bogus": True},
        })
        self.assertEqual(custom["preset"], "minimal")
        self.assertEqual(custom["font"], "mono")
        self.assertEqual(custom["panel_color"], "#aabbcc")
        self.assertEqual(custom["accent_color"], "#00ff00")
        self.assertEqual(custom["panel_opacity"], 0.5)
        self.assertEqual(custom["radius"], 12)
        self.assertEqual(custom["rows"], 8)
        self.assertFalse(custom["header"])
        self.assertFalse(custom["show_branding"])
        self.assertEqual(custom["branding_text"], "Club Race")
        self.assertTrue(custom["columns"]["total"])
        self.assertFalse(custom["columns"]["gap"])
        self.assertTrue(custom["columns"]["pos"])
        self.assertNotIn("bogus", custom["columns"])
        self.assertEqual(custom["muted_color"], "#b8c7d6")

        empty_brand = overlay_settings({"branding_text": "   "})
        self.assertEqual(empty_brand["branding_text"], DEFAULT_OVERLAY["branding_text"])
        self.assertEqual(overlay_settings({"panel_opacity": 0.2})["panel_opacity"], 0.2)
        self.assertEqual(overlay_settings({"panel_opacity": "0.3333"})["panel_opacity"], 0.333)
        self.assertEqual(overlay_settings({"columns": None})["columns"], DEFAULT_COLUMNS)

    def test_invalid_values_rejected(self):
        cases = [
            ({"preset": "neon"}, "preset overlay tidak dikenal"),
            ({"font": "comic"}, "font overlay tidak dikenal"),
            ({"panel_color": "red"}, "panel_color harus warna hex #rrggbb"),
            ({"accent_color": "#fff"}, "accent_color harus warna hex #rrggbb"),
            ({"text_color": "#gggggg"}, "text_color harus warna hex #rrggbb"),
            ({"header": "yes"}, "header harus true/false"),
            ({"show_clock": 1}, "show_clock harus true/false"),
            ({"panel_opacity": 0.1}, "panel_opacity di luar batas yang diizinkan"),
            ({"panel_opacity": 1.5}, "panel_opacity di luar batas yang diizinkan"),
            ({"radius": 41}, "radius di luar batas yang diizinkan"),
            ({"radius": "big"}, "radius harus angka"),
            ({"radius": True}, "radius harus angka"),
            ({"rows": 2}, "rows di luar batas yang diizinkan"),
            ({"rows": 21}, "rows di luar batas yang diizinkan"),
            ({"branding_text": "x" * 25}, "branding_text maksimal 24 karakter"),
            ({"columns": ["pos"]}, "columns harus objek"),
            ({"columns": {"pos": "yes"}}, "columns.pos harus true/false"),
        ]
        for raw, message in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    overlay_settings(raw)
                self.assertEqual(str(ctx.exception), message)

    def test_overlay_config_payload_shape(self):
        cfg = Config()
        payload = overlay_config_payload(cfg)
        self.assertEqual(payload["settings"], DEFAULT_OVERLAY)
        self.assertEqual(payload["defaults"], DEFAULT_OVERLAY)
        self.assertEqual(payload["defaults"]["columns"], DEFAULT_COLUMNS)
        self.assertEqual([p["id"] for p in payload["presets"]],
                         ["broadcast", "minimal", "motorsport"])
        self.assertTrue(all(p.get("label") and p.get("description")
                            for p in payload["presets"]))
        self.assertEqual(payload["columns"], list(COLUMN_KEYS))
        self.assertEqual(payload["fonts"], list(FONT_CHOICES))
        self.assertEqual(payload["language"], "id")
        self.assertEqual(payload["output"], {
            "width": 1920, "height": 1080, "fps": 30, "container": "mp4",
            "video": "h264", "audio": "aac", "background": "#00b140",
        })
        cfg.ui_language = "en-US"
        cfg.overlay = overlay_settings({"preset": "motorsport", "rows": 4})
        payload = overlay_config_payload(cfg)
        self.assertEqual(payload["language"], "en")
        self.assertEqual(payload["settings"]["preset"], "motorsport")
        self.assertEqual(payload["settings"]["rows"], 4)

    def test_version_and_config_load_save_roundtrip(self):
        self.assertEqual(APP_VERSION, "2.0.1")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"YURLAPS_DATA": tmp}):
                cfg = Config()
                cfg.overlay = overlay_settings({
                    "preset": "minimal", "accent_color": "#AABBCC",
                    "rows": 7, "columns": {"total": True}})
                cfg.save()
                loaded = Config.load()
                self.assertEqual(loaded.overlay, cfg.overlay)
                self.assertEqual(loaded.overlay["accent_color"], "#aabbcc")

                path = Config.path()
                # Legacy config.json without the overlay field gets defaults
                # and is persisted once.
                raw = json.loads(path.read_text(encoding="utf-8"))
                raw.pop("overlay", None)
                path.write_text(json.dumps(raw), encoding="utf-8")
                migrated = Config.load()
                self.assertEqual(migrated.overlay, DEFAULT_OVERLAY)
                persisted = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(persisted["overlay"], DEFAULT_OVERLAY)

                # Broken overlay data never blocks startup: fall back to defaults.
                raw = json.loads(path.read_text(encoding="utf-8"))
                raw["overlay"] = {"preset": "nope", "rows": 999}
                path.write_text(json.dumps(raw), encoding="utf-8")
                fallback = Config.load()
                self.assertEqual(fallback.overlay, DEFAULT_OVERLAY)
                persisted = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(persisted["overlay"], DEFAULT_OVERLAY)


# ---------------------------------------------------------------------------
# TTS number/time/phrase helpers
# ---------------------------------------------------------------------------
class OverlayTtsNumberTests(unittest.TestCase):
    def test_english_numbers(self):
        cases = {
            0: "zero", 7: "seven", 15: "fifteen", 20: "twenty", 21: "twenty one",
            99: "ninety nine", 100: "one hundred", 105: "one hundred five",
            999: "nine hundred ninety nine", 1000: "one thousand",
            1234: "one thousand two hundred thirty four",
            1_000_000: "one million", 2_000_001: "two million one",
            1_000_000_000: "one billion",
            -3: "minus three",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(spell_english_number(value), expected)
        self.assertEqual(spell_english_number("12.9"), "twelve")
        self.assertEqual(spell_english_number("abc"), "abc")

    def test_indonesian_numbers(self):
        cases = {
            0: "nol", 10: "sepuluh", 11: "sebelas", 12: "dua belas",
            19: "sembilan belas", 20: "dua puluh", 21: "dua puluh satu",
            99: "sembilan puluh sembilan", 100: "seratus", 101: "seratus satu",
            111: "seratus sebelas", 200: "dua ratus", 999: "sembilan ratus sembilan puluh sembilan",
            1000: "seribu", 1001: "seribu satu", 1500: "seribu lima ratus",
            2000: "dua ribu", 1_000_000: "satu juta",
            2_500_000: "dua juta lima ratus ribu",
            1_000_000_000: "satu miliar",
            -2: "minus dua",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(spell_indonesian_number(value), expected)
        self.assertEqual(spell_indonesian_number("tiga"), "tiga")

    def test_spell_number_and_time_words(self):
        self.assertEqual(spell_number(3, "id-ID"), "tiga")
        self.assertEqual(spell_number(3.5, "en-US"), "three point five")
        self.assertEqual(spell_number(3.5, "id-ID"), "tiga koma lima")
        self.assertEqual(spell_number(1.25, "id-ID"), "satu koma dua lima")
        self.assertEqual(spell_number("abc", "id-ID"), "abc")
        self.assertEqual(spell_number(float("inf"), "en-US"), "inf")

        self.assertEqual(time_words(10234, "id-ID"), "sepuluh koma dua tiga empat")
        self.assertEqual(time_words(10234, "en-US"), "ten point two three four")
        self.assertEqual(time_words(12000, "id-ID"), "dua belas")
        self.assertEqual(time_words(12000, "en-US"), "twelve")
        self.assertEqual(time_words(10050, "id-ID"), "sepuluh koma nol lima")
        self.assertEqual(time_words(0, "id-ID"), "nol")
        self.assertEqual(time_words("abc", "id-ID"), "")
        self.assertEqual(time_words(None, "id-ID"), "")
        self.assertEqual(time_words(float("nan"), "id-ID"), "")

        self.assertEqual(countdown_words(3, "id-ID"), "tiga")
        self.assertEqual(countdown_words(3, "en-US"), "three")
        self.assertEqual(countdown_words(0, "en-US"), "zero")
        self.assertEqual(countdown_words("?"), "?")

    def test_phrase_helpers_indonesian_and_english(self):
        self.assertEqual(best_lap_text("Alpha", 10234, "id-ID"),
                         "Alpha lap terbaik sepuluh koma dua tiga empat detik")
        self.assertEqual(best_lap_text("Alpha", 10234, "en-US"),
                         "Alpha best lap ten point two three four seconds")
        self.assertEqual(position_phrase("Alpha", 2, "id-ID"), "Alpha posisi dua")
        self.assertEqual(position_phrase("Alpha", 2, "en-US"), "Alpha position two")
        self.assertEqual(last_lap_phrase("Alpha", 2, "id-ID"),
                         "Alpha posisi dua lap terakhir")
        self.assertEqual(last_lap_phrase("Alpha", None, "id-ID"), "Alpha lap terakhir")
        self.assertEqual(last_lap_phrase("Alpha", 2, "en-US"),
                         "Alpha position two last lap")
        self.assertEqual(last_lap_phrase("Alpha", None, "en-US"), "Alpha last lap")
        self.assertEqual(finish_phrase("Alpha", "id-ID"), "Alpha selesai")
        self.assertEqual(finish_phrase("Alpha", "en-US"), "Alpha finished")
        self.assertEqual(time_up_phrase("Alpha", "id-ID"), "Alpha waktu habis")
        self.assertEqual(time_up_phrase("", "id-ID"), "Waktu habis")
        self.assertEqual(time_up_phrase("Alpha", "en-US"), "Alpha time is up")
        self.assertEqual(time_up_phrase("", "en-US"), "Time is up")
        self.assertEqual(race_finish_phrase("id-ID"), "Balapan selesai")
        self.assertEqual(race_finish_phrase("en-US"), "Race finished")

    def test_remaining_words(self):
        self.assertEqual(remaining_words(60000, "id-ID"), "sisa waktu satu menit")
        self.assertEqual(remaining_words(120000, "id-ID"), "sisa waktu dua menit")
        self.assertEqual(remaining_words(30000, "id-ID"),
                         "sisa waktu tiga puluh detik")
        self.assertEqual(remaining_words(1000, "id-ID"), "sisa waktu satu detik")
        self.assertEqual(remaining_words(60000, "en-US"), "one minute remaining")
        self.assertEqual(remaining_words(120000, "en-US"), "two minutes remaining")
        self.assertEqual(remaining_words(30000, "en-US"), "thirty seconds remaining")
        self.assertEqual(remaining_words(1000, "en-US"), "one second remaining")
        self.assertEqual(remaining_words("bad", "en-US"), "zero seconds remaining")
        self.assertEqual(remaining_words(None, "id-ID"), "sisa waktu nol detik")


# ---------------------------------------------------------------------------
# Video TTS cue builder (mirrors live sounds.js notifications)
# ---------------------------------------------------------------------------
class OverlayTtsCueTests(unittest.TestCase):
    def timeline(self, events, **cfg_over):
        cfg = {"name": "Test", "target": "laps", "value": 3,
               "start_mode": "grid", "stagger_mode": "manual", "sound": True}
        cfg.update(cfg_over)
        return {
            "version": 1, "kind": "quick", "session_id": "s",
            "duration_ms": 20000, "cfg": cfg, "meta": {},
            "frames": [{"t": 0, "status": "live", "rows": []}],
            "events": events,
        }

    def test_invalid_timeline_and_sound_off(self):
        self.assertEqual(build_tts_cues(None, tts_sound()), [])
        self.assertEqual(build_tts_cues({}, tts_sound()), [])
        events = [ev(1000, 1, "countdown", value=3)]
        self.assertEqual(build_tts_cues(self.timeline(events, sound=False), tts_sound()), [])
        self.assertEqual(build_tts_cues(self.timeline(events, sound=0), tts_sound()), [])
        mixed = ["junk", {"t": 0, "event": "bad"}, ev(1000, 1, "countdown", value=3)]
        cues = build_tts_cues(self.timeline(mixed), tts_sound())
        self.assertEqual([(c["t_ms"], c["text"]) for c in cues], [(1000, "tiga")])

    def test_countdown_stagger_passing_grid_indonesian(self):
        events = [
            ev(1000, 3, "countdown", value=3),
            ev(1500, 4, "countdown", value=2),
            ev(2000, 5, "stagger_call", tts_name="Alpha"),
            ev(3000, 6, "driver_passing", tts_name="Alpha", position=2, lap=3,
               origin=False, finished=False, last_lap=False),
            ev(4000, 7, "driver_passing", tts_name="Alpha", position=2, lap=3,
               origin=False, finished=True),
            ev(5000, 8, "driver_passing", tts_name="Alpha", position=2, lap=3,
               origin=False, last_lap=True),
            ev(6000, 9, "position_change", tts_name="Beta", position=1,
               previous_position=2),
        ]
        sound = tts_sound(announce_driver=True, announce_lap=True,
                          announce_position_mode="passing")
        cues = build_tts_cues(self.timeline(events), sound)
        self.assertEqual(
            [(c["t_ms"], c["text"], c["kind"]) for c in cues],
            [(1000, "tiga", "countdown"), (1500, "dua", "countdown"),
             (2000, "Alpha", "stagger_call"),
             (3000, "Alpha posisi dua lap tiga", "driver_passing")])

        # English wording follows the global TTS language.
        english = tts_sound(announce_driver=True, announce_lap=True,
                            announce_position_mode="passing",
                            tts_language="en-US")
        cues_en = build_tts_cues(self.timeline(events), english)
        self.assertEqual([c["text"] for c in cues_en],
                         ["three", "two", "Alpha", "Alpha position two lap three"])

    def test_position_change_mode_and_disabled_announcements(self):
        events = [
            ev(1000, 1, "countdown", value=3),
            ev(2000, 2, "stagger_call", tts_name="Alpha"),
            ev(3000, 3, "driver_passing", tts_name="Alpha", position=2, lap=3,
               origin=False),
            ev(6000, 4, "position_change", tts_name="Beta", position=1,
               previous_position=2),
        ]
        sound = tts_sound(sound_countdown=False, announce_driver=False,
                          announce_lap=False, announce_position_mode="changed")
        cues = build_tts_cues(self.timeline(events), sound)
        self.assertEqual(
            [(c["t_ms"], c["text"], c["kind"]) for c in cues],
            [(6000, "Beta posisi satu", "position_change")])
        # Passing without lap/position data produces no cue at all.
        quiet = tts_sound(sound_countdown=False, announce_lap=False,
                          announce_position_mode="off")
        self.assertEqual(build_tts_cues(self.timeline(events), quiet), [])

    def test_staggered_start_rules(self):
        events = [
            ev(500, 1, "stagger_call", tts_name="Alpha"),
            ev(1000, 2, "driver_passing", tts_name="Alpha", position=1, lap=1,
               origin="stagger"),
            ev(1500, 3, "position_change", tts_name="Alpha", position=1,
               previous_position=2),
            ev(2000, 4, "last_lap", tts_name="Alpha", position=1),
            ev(2500, 5, "time_remaining", tts_name="Alpha", threshold_ms=30000,
               first_started=True),
            ev(2600, 6, "time_remaining", tts_name="Alpha", threshold_ms=60000,
               first_started=False),
        ]
        sound = tts_sound(announce_driver=True, announce_position_mode="changed",
                          announce_lap=True, announce_last_lap=True,
                          announce_remaining_scope="first")
        cues = build_tts_cues(self.timeline(events, start_mode="staggered"), sound)
        self.assertEqual(
            [(c["t_ms"], c["text"], c["kind"]) for c in cues],
            [(500, "Alpha", "stagger_call"),
             (1000, "Alpha", "driver_passing"),
             (2000, "Alpha lap terakhir", "last_lap"),
             (2500, "Alpha sisa waktu tiga puluh detik", "time_remaining")])

        # scope=all announces both thresholds; auto stagger calls are timed by
        # the engine clock, not by manual announcements.
        all_scope = tts_sound(announce_driver=True, announce_position_mode="changed",
                              announce_lap=True, announce_remaining_scope="all")
        cues_all = build_tts_cues(self.timeline(events, start_mode="staggered"), all_scope)
        self.assertEqual([c["text"] for c in cues_all if c["kind"] == "time_remaining"],
                         ["Alpha sisa waktu tiga puluh detik",
                          "Alpha sisa waktu satu menit"])
        auto_events = [
            ev(500, 1, "stagger_call", tts_name="Alpha"),
            ev(1000, 2, "driver_passing", tts_name="Alpha", position=1, lap=1,
               origin="stagger"),
        ]
        auto_sound = tts_sound(announce_driver=True, announce_lap=True,
                               announce_position_mode="passing")
        self.assertEqual(
            [(c["t_ms"], c["text"], c["kind"]) for c in build_tts_cues(
                self.timeline(auto_events, start_mode="staggered",
                              stagger_mode="auto"), auto_sound)],
            [(500, "Alpha", "stagger_call")])

    def test_best_lap_immediate_and_interval_modes(self):
        events = [
            ev(1000, 1, "best_lap", tts_name="Alpha", lap_ms=10234, global_lap=1),
            ev(2000, 2, "lap", tts_name="Alpha", global_lap=2, lap_ms=11000, lap=2),
            ev(3000, 3, "lap", tts_name="Alpha", global_lap=3, lap_ms=12000, lap=3),
            ev(3500, 4, "best_lap", tts_name="Beta", lap_ms=10000, global_lap=4),
            ev(4000, 5, "lap", tts_name="Beta", global_lap=6, lap_ms=10500, lap=2),
            ev(5000, 6, "lap", tts_name="Beta", global_lap=9, lap_ms=10600, lap=3),
        ]
        alpha_best = "Alpha lap terbaik sepuluh koma dua tiga empat detik"
        beta_best = "Beta lap terbaik sepuluh detik"

        immediate = tts_sound(announce_best_lap_mode="immediate")
        cues = build_tts_cues(self.timeline(events), immediate)
        self.assertEqual([(c["t_ms"], c["text"], c["kind"]) for c in cues],
                         [(1000, alpha_best, "best_lap"), (3500, beta_best, "best_lap")])

        interval = tts_sound(announce_best_lap_mode="interval",
                             announce_best_lap_every=3)
        cues = build_tts_cues(self.timeline(events), interval)
        self.assertEqual([(c["t_ms"], c["text"], c["kind"]) for c in cues],
                         [(3000, alpha_best, "lap"), (4000, beta_best, "lap")])

        every_one = tts_sound(announce_best_lap_mode="interval",
                              announce_best_lap_every=1)
        cues = build_tts_cues(self.timeline(events), every_one)
        self.assertEqual([(c["t_ms"], c["text"]) for c in cues],
                         [(2000, alpha_best), (4000, beta_best)])

        # Non-positive / invalid interval falls back to every lap (1).
        for bad_every in ("bad", 0, -2):
            clamped = build_tts_cues(self.timeline(events), tts_sound(
                announce_best_lap_mode="interval",
                announce_best_lap_every=bad_every))
            self.assertEqual([(c["t_ms"], c["text"]) for c in clamped],
                             [(2000, alpha_best), (4000, beta_best)], bad_every)

        self.assertEqual(build_tts_cues(self.timeline(events),
                                        tts_sound(announce_best_lap_mode="off")), [])

        english = build_tts_cues(self.timeline(events), tts_sound(
            announce_best_lap_mode="immediate", tts_language="en-US"))
        self.assertEqual([c["text"] for c in english],
                         ["Alpha best lap ten point two three four seconds",
                          "Beta best lap ten seconds"])

    def test_last_lap_finish_time_up_remaining_and_results(self):
        events = [
            ev(1000, 1, "last_lap", tts_name="Alpha", position=2),
            ev(2000, 2, "driver_finish", tts_name="Alpha"),
            ev(3000, 3, "time_up", tts_name="Beta"),
            ev(3500, 4, "time_up", tts_name=""),
            ev(4000, 5, "time_remaining", tts_name="Alpha", threshold_ms=60000),
            ev(4100, 6, "time_remaining", tts_name="", remaining_ms=30000),
            ev(5000, 7, "finish", results=[
                {"tts_name": "Alpha", "position": 1},
                {"tts_name": "Beta", "position": 2},
                {"tts_name": "", "position": 3},
                "junk",
                {"tts_name": "NoPos", "position": None},
            ]),
        ]
        sound = tts_sound(announce_position_mode="passing", announce_last_lap=True,
                          announce_finish=True, announce_time_up=True,
                          announce_remaining_scope="all")
        cues = build_tts_cues(self.timeline(events), sound)
        self.assertEqual(
            [(c["t_ms"], c["text"], c["kind"]) for c in cues],
            [(1000, "Alpha posisi dua lap terakhir", "last_lap"),
             (2000, "Alpha selesai", "driver_finish"),
             (3000, "Beta waktu habis", "time_up"),
             (3500, "Waktu habis", "time_up"),
             (4000, "Alpha sisa waktu satu menit", "time_remaining"),
             (4100, "sisa waktu tiga puluh detik", "time_remaining"),
             (5000, "Balapan selesai", "finish"),
             (5000, "Alpha posisi satu", "finish"),
             (5000, "Beta posisi dua", "finish")])

        english = tts_sound(announce_position_mode="passing", announce_last_lap=True,
                            announce_finish=True, announce_time_up=True,
                            announce_remaining_scope="all", tts_language="en-US")
        cues_en = build_tts_cues(self.timeline(events), english)
        self.assertEqual([c["text"] for c in cues_en], [
            "Alpha position two last lap", "Alpha finished", "Beta time is up",
            "Time is up", "Alpha one minute remaining",
            "thirty seconds remaining", "Race finished",
            "Alpha position one", "Beta position two"])

        off = tts_sound(announce_position_mode="off", announce_last_lap=False,
                        announce_finish=False, announce_time_up=False,
                        announce_remaining_scope="off")
        self.assertEqual(build_tts_cues(self.timeline(events), off), [])

        # With position mode off, last-lap phrases omit the position.
        only_last = build_tts_cues(self.timeline([
            ev(1000, 1, "last_lap", tts_name="Alpha", position=2),
            ev(2000, 2, "finish", results=[{"tts_name": "Alpha", "position": 1}]),
        ]), tts_sound(announce_last_lap=True, announce_finish=True))
        self.assertEqual([c["text"] for c in only_last],
                         ["Alpha lap terakhir", "Balapan selesai", "Alpha posisi satu"])

    def test_cues_include_structured_parts_for_bank_assembly(self):
        events = [
            ev(1000, 1, "countdown", value=3),
            ev(1100, 2, "driver_passing", tts_name="Alpha", position=2,
               lap=4, origin=False),
            ev(1200, 3, "best_lap", tts_name="Alpha", lap_ms=10234),
            ev(1300, 4, "time_remaining", tts_name="Beta",
               threshold_ms=45000),
            ev(1400, 5, "time_up", tts_name=""),
            ev(1500, 6, "finish", results=[
                {"tts_name": "Alpha", "position": 1}]),
        ]
        sound = tts_sound(announce_lap=True, announce_position_mode="passing",
                          announce_best_lap_mode="immediate",
                          announce_remaining_scope="all", announce_time_up=True,
                          announce_finish=True)
        cues = build_tts_cues(self.timeline(events), sound)
        self.assertEqual([c["text"] for c in cues], [
            "tiga",
            "Alpha posisi dua lap empat",
            "Alpha lap terbaik sepuluh koma dua tiga empat detik",
            "Beta sisa waktu empat puluh lima detik",
            "Waktu habis",
            "Balapan selesai",
            "Alpha posisi satu",
        ])
        self.assertEqual([c["parts"] for c in cues], [
            [{"kind": "countdown", "value": 3}],
            [{"kind": "name", "text": "Alpha"},
             {"kind": "phrase", "key": "position"},
             {"kind": "number", "value": 2},
             {"kind": "phrase", "key": "lap"},
             {"kind": "number", "value": 4}],
            [{"kind": "name", "text": "Alpha"},
             {"kind": "phrase", "key": "best_lap"},
             {"kind": "time", "value": 10234.0},
             {"kind": "phrase", "key": "seconds"}],
            [{"kind": "name", "text": "Beta"},
             {"kind": "remaining", "value": 45000.0}],
            [{"kind": "phrase", "key": "time_up"}],
            [{"kind": "phrase", "key": "race_finished"}],
            [{"kind": "name", "text": "Alpha"},
             {"kind": "phrase", "key": "position"},
             {"kind": "number", "value": 1}],
        ])

    def test_cues_sorted_by_time_and_clamped(self):
        events = [
            ev(3000, 3, "countdown", value=1),
            ev(1000, 1, "countdown", value=3),
            ev(2000, 2, "countdown", value=2),
            ev(-50, 0, "countdown", value=4),
        ]
        cues = build_tts_cues(self.timeline(events), tts_sound())
        self.assertEqual([(c["t_ms"], c["text"]) for c in cues],
                         [(0, "empat"), (1000, "tiga"), (2000, "dua"), (3000, "satu")])
        self.assertTrue(all(isinstance(c["t_ms"], int) for c in cues))
        self.assertTrue(all(isinstance(c["kind"], str) for c in cues))

    def test_missing_sound_fields_disable_optional_announcements(self):
        events = [
            ev(1000, 1, "last_lap", tts_name="Alpha", position=1),
            ev(2000, 2, "driver_finish", tts_name="Alpha"),
            ev(3000, 3, "time_up", tts_name="Alpha"),
            ev(4000, 4, "time_remaining", tts_name="Alpha", threshold_ms=30000),
            ev(5000, 5, "finish", results=[{"tts_name": "Alpha", "position": 1}]),
            ev(6000, 6, "driver_passing", tts_name="Alpha", position=1, lap=2,
               origin=False),
            ev(7000, 7, "countdown", value=2),
        ]
        cues = build_tts_cues(self.timeline(events), {})
        self.assertEqual(cues, [])


# ---------------------------------------------------------------------------
# Audio track assembly
# ---------------------------------------------------------------------------
class OverlayAudioTrackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def _events(self, specs):
        return [ev(t, idx + 1, "countdown", value=value)
                for idx, (t, value) in enumerate(specs)]

    def test_no_cues_returns_empty_without_calling_synth(self):
        calls = []
        synth = lambda *args: (calls.append(args), make_wav(100))[1]
        info, cues, warnings = build_audio_track(
            audio_timeline([]), tts_sound(), self.dir, synth=synth)
        self.assertEqual((info, cues, warnings), (None, [], []))
        self.assertEqual(calls, [])
        info, cues, warnings = build_audio_track(
            audio_timeline(self._events([(0, 3)]), cfg={"sound": False}),
            tts_sound(), self.dir, synth=synth)
        self.assertEqual((info, cues, warnings), (None, [], []))
        self.assertEqual(calls, [])
        self.assertFalse((self.dir / "audio.wav").exists())

    def test_sequential_scheduling_offsets_and_wav_mono_output(self):
        timeline = audio_timeline(self._events([(0, 3), (500, 2), (2000, 1)]),
                                  duration_ms=1000)
        specs = {"tiga": (400, 1000), "dua": (400, 2000), "satu": (300, 3000)}
        calls = []

        def synth(text, language, voice, rate):
            calls.append((text, language, voice, rate))
            duration, amp = specs[text]
            return make_wav(duration, rate=8000, channels=1, sample=amp)

        # Speeds above normal are capped at 1.0 for Supertonic clarity.
        sound = tts_sound(tts_language="id-ID", tts_voice="F2", tts_rate=1.25)
        info, cues, warnings = build_audio_track(
            timeline, sound, self.dir, synth=synth)
        self.assertEqual(warnings, [])
        self.assertEqual(calls, [("tiga", "id-ID", "F2", 1.0),
                                 ("dua", "id-ID", "F2", 1.0),
                                 ("satu", "id-ID", "F2", 1.0)])
        self.assertEqual([c["text"] for c in cues], ["tiga", "dua", "satu"])
        self.assertEqual(info["cues"], 3)
        self.assertEqual(info["texts"], ["tiga", "dua", "satu"])
        self.assertEqual(info["sample_rate"], 8000)
        # cue1 starts 0 ends 400; cue2 requested 500 (> 400 + 90 gap);
        # cue3 requested 2000 (> 500 + 400 + 90).
        self.assertEqual(info["last_cue_end_ms"], 2300)
        self.assertEqual(info["duration_ms"], 2601)
        target = Path(info["path"])
        self.assertEqual(target, self.dir / "audio.wav")
        self.assertTrue(target.is_file())
        params, samples = read_wav(target)
        self.assertEqual(params, (1, 2, 8000, 20808))
        # cue1: 0..3199, gap until 3999, cue2: 4000..7199, cue3: 16000..18399.
        self.assertEqual(samples[0], 1000)
        self.assertEqual(samples[3199], 1000)
        self.assertEqual(samples[3200], 0)
        self.assertEqual(samples[3999], 0)
        self.assertEqual(samples[4000], 2000)
        self.assertEqual(samples[7199], 2000)
        self.assertEqual(samples[7200], 0)
        self.assertEqual(samples[15999], 0)
        self.assertEqual(samples[16000], 3000)
        self.assertEqual(samples[18399], 3000)
        self.assertEqual(samples[18400], 0)
        self.assertEqual(samples[-1], 0)

    def test_overlapping_cues_are_delayed_with_gap(self):
        timeline = audio_timeline(self._events([(0, 3), (200, 2), (1000, 1)]),
                                  duration_ms=0)
        amps = {"tiga": 1000, "dua": 2000, "satu": 3000}

        def synth(text, language, voice, rate):
            duration = 100 if text == "satu" else 400
            return make_wav(duration, rate=10000, channels=1, sample=amps[text])

        info, cues, warnings = build_audio_track(
            timeline, tts_sound(), self.dir, synth=synth)
        self.assertEqual(warnings, [])
        # cue1 0..400, cue2 delayed to 400 + 90 = 490..890, cue3 at 1000.
        self.assertEqual(info["last_cue_end_ms"], 1100)
        self.assertEqual(info["duration_ms"], 1401)  # 14008 samples @ 10 kHz
        params, samples = read_wav(self.dir / "audio.wav")
        self.assertEqual(params[2], 10000)
        self.assertEqual(samples[3999], 1000)
        self.assertEqual(samples[4000], 0)
        self.assertEqual(samples[4899], 0)
        self.assertEqual(samples[4900], 2000)
        self.assertEqual(samples[8899], 2000)
        self.assertEqual(samples[8900], 0)
        self.assertEqual(samples[9999], 0)
        self.assertEqual(samples[10000], 3000)
        self.assertEqual(samples[10999], 3000)
        self.assertEqual(samples[11000], 0)
        self.assertEqual(len(samples), 1400 * 10 + 8)

    def test_stereo_to_mono_average_and_resample_to_first_clip_rate(self):
        timeline = audio_timeline(self._events([(0, 3), (500, 2)]), duration_ms=1000)

        def synth(text, language, voice, rate):
            if text == "tiga":
                samples = []
                for _ in range(1600):  # 100 ms @ 16 kHz stereo
                    samples.extend([1000, 3000])
                return make_wav(100, rate=16000, channels=2, samples=samples)
            return make_wav(200, rate=8000, channels=1, sample=500)

        info, cues, warnings = build_audio_track(
            timeline, tts_sound(), self.dir, synth=synth)
        self.assertEqual(warnings, [])
        self.assertEqual(info["sample_rate"], 16000)
        self.assertEqual(info["cues"], 2)
        params, samples = read_wav(self.dir / "audio.wav")
        self.assertEqual(params[0], 1)
        self.assertEqual(params[1], 2)
        self.assertEqual(params[2], 16000)
        # Stereo (1000, 3000) is averaged to mono 2000 for the 100 ms clip.
        self.assertEqual(samples[0], 2000)
        self.assertEqual(samples[1599], 2000)
        self.assertEqual(samples[1600], 0)
        # Second clip (8 kHz) is resampled to 16 kHz and starts at 500 ms.
        self.assertEqual(samples[8000], 500)
        self.assertEqual(samples[8000 + 3000], 500)
        self.assertEqual(samples[12000], 0)

    def test_timeline_length_extends_audio_and_tail_pad(self):
        timeline = audio_timeline(self._events([(0, 3)]), duration_ms=5000)
        synth = lambda *args: make_wav(400, rate=16000, sample=1000)
        info, cues, warnings = build_audio_track(
            timeline, tts_sound(), self.dir, synth=synth)
        self.assertEqual(warnings, [])
        self.assertGreaterEqual(info["duration_ms"], 5000)
        params, samples = read_wav(self.dir / "audio.wav")
        self.assertEqual(params[2], 16000)
        self.assertGreaterEqual(params[3], 80000)
        self.assertEqual(samples[6399], 1000)
        self.assertEqual(samples[6400], 0)
        self.assertEqual(samples[70000], 0)

        short = audio_timeline(self._events([(0, 3)]), duration_ms=0)
        info2, _, _ = build_audio_track(short, tts_sound(), self.dir, synth=synth)
        # Last cue (400 ms) + 300 ms tail = 700 ms minimum after the cue.
        self.assertGreaterEqual(info2["duration_ms"], 700)

    def test_synth_failure_and_invalid_wav_degrade_to_silent(self):
        timeline = audio_timeline(self._events([(0, 3), (500, 2)]))

        def broken(text, *args):
            if text == "dua":
                raise RuntimeError("mesin TTS mati")
            return make_wav(200)

        info, cues, warnings = build_audio_track(
            timeline, tts_sound(), self.dir, synth=broken)
        self.assertIsNone(info)
        self.assertEqual(len(cues), 2)
        self.assertEqual(warnings, ["TTS video tidak tersedia: mesin TTS mati"])
        self.assertFalse((self.dir / "audio.wav").exists())

        info, cues, warnings = build_audio_track(
            timeline, tts_sound(), self.dir, synth=lambda *a: b"not a wav")
        self.assertIsNone(info)
        self.assertEqual(len(cues), 2)
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0].startswith("TTS video tidak tersedia: "))

    def test_synth_parameters_rate_clamp_and_defaults(self):
        timeline = audio_timeline(self._events([(0, 3)]))
        calls = []

        def synth(text, language, voice, rate):
            calls.append((text, language, voice, rate))
            return make_wav(100, rate=8000)

        # The synth hook always receives 1.0; rate is clamped to 0.7–1.0 and
        # applied afterwards as a pitch-preserving time-stretch.
        cases = [
            ({"tts_rate": 9, "tts_language": "en-US", "tts_voice": "F1"},
             ("en-US", "F1", 1.0), 100),
            ({"tts_rate": "abc", "tts_language": "", "tts_voice": ""},
             ("id-ID", "M1", 1.0), 100),
            ({"tts_rate": 0.1}, ("id-ID", "M1", 1.0), 143),
            ({"tts_rate": 1.4}, ("id-ID", "M1", 1.0), 100),
            ({"tts_rate": 0.85}, ("id-ID", "M1", 1.0), 118),
        ]
        for sound_over, expected, duration_ms in cases:
            with self.subTest(sound=sound_over):
                info, cues, warnings = build_audio_track(
                    timeline, dict(tts_sound(), **sound_over), self.dir,
                    synth=synth)
                self.assertIsNotNone(info)
                self.assertEqual(warnings, [])
                self.assertEqual(calls[-1][1:], expected)
                self.assertEqual(info["last_cue_end_ms"], duration_ms)

    def test_default_synth_delegates_to_tts_engine_at_normal_speed(self):
        with patch("app.tts.synthesize", return_value=b"RIFFDATA") as mocked:
            out = default_synth("Halo", "id-ID", "F2", 0.9)
        self.assertEqual(out, b"RIFFDATA")
        mocked.assert_called_once_with("Halo", voice_id="F2", rate=1.0,
                                       language="id-ID")

    def test_default_assemble_delegates_to_tts_engine(self):
        parts = [{"kind": "phrase", "key": "lap"}]
        with patch("app.tts.assemble", return_value=b"RIFFDATA") as mocked:
            out = default_assemble(parts, "en-US", "F2")
        self.assertEqual(out, b"RIFFDATA")
        mocked.assert_called_once_with(parts, voice_id="F2", language="en-US")

    def test_assemble_hook_receives_parts_at_normal_speed_and_stretches(self):
        timeline = audio_timeline(self._events([(0, 3), (500, 2)]),
                                  duration_ms=0)
        assemble_calls = []
        synth_calls = []

        def assemble(parts, language, voice):
            assemble_calls.append((parts, language, voice))
            amp = 1000 if parts[0]["value"] == 3 else 2000
            return make_wav(100, rate=8000, sample=amp)

        def synth(*args):
            synth_calls.append(args)
            raise AssertionError("synth hook must not be used with assemble")

        sound = tts_sound(tts_language="id-ID", tts_voice="F2", tts_rate=0.8)
        info, cues, warnings = build_audio_track(
            timeline, sound, self.dir, synth=synth, assemble=assemble)
        self.assertEqual(warnings, [])
        self.assertEqual(synth_calls, [])
        self.assertEqual(assemble_calls, [
            ([{"kind": "countdown", "value": 3}], "id-ID", "F2"),
            ([{"kind": "countdown", "value": 2}], "id-ID", "F2"),
        ])
        # 100 ms clip stretched to 125 ms at 0.8; second cue at 500 ms.
        self.assertEqual(info["cues"], 2)
        self.assertEqual(info["texts"], ["tiga", "dua"])
        self.assertEqual(info["last_cue_end_ms"], 625)
        self.assertEqual(info["duration_ms"], 926)
        params, samples = read_wav(self.dir / "audio.wav")
        self.assertEqual(params, (1, 2, 8000, 7408))
        # WSOLA fades each clip at its edges; check energy inside the clips
        # and silence in the gap and after the second cue.
        self.assertGreater(max(samples[:1000]), 500)
        self.assertLessEqual(max(samples[:1000]), 1000)
        self.assertEqual(list(samples[1000:4000]), [0] * 3000)
        self.assertGreater(max(samples[4000:5000]), 1000)
        self.assertLessEqual(max(samples[4000:5000]), 2000)
        self.assertEqual(list(samples[5000:]), [0] * (len(samples) - 5000))

    def test_build_audio_track_default_path_uses_bank_assemble(self):
        timeline = audio_timeline(self._events([(0, 1)]), duration_ms=0)
        wav = make_wav(100, rate=8000, sample=1500)
        with patch("app.tts.assemble", return_value=wav) as mocked:
            info, cues, warnings = build_audio_track(
                timeline, tts_sound(tts_language="en-US", tts_voice="M2"),
                self.dir)
        self.assertEqual(warnings, [])
        mocked.assert_called_once_with(
            [{"kind": "countdown", "value": 1}],
            voice_id="M2", language="en-US")
        self.assertEqual(info["last_cue_end_ms"], 100)
        self.assertEqual(info["texts"], ["one"])
        params, samples = read_wav(self.dir / "audio.wav")
        self.assertEqual(params[1:3], (2, 8000))
        self.assertEqual(samples[0], 1500)

    def test_wsola_stretch_preserves_pitch_and_expected_length(self):
        import math
        rate = 8000
        n_in = 4000  # 0.5 s
        freq = 440.0
        samples = array.array("h", (
            int(round(12000 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(n_in)))
        frames = samples.tobytes()
        self.assertEqual(
            overlay_tts._stretch_pcm_mono16(frames, rate, 1.0), frames)
        for invalid in (0.0, -0.5, 0.01, 1.2, 9.0, "abc", float("nan"),
                        float("inf")):
            self.assertEqual(
                overlay_tts._stretch_pcm_mono16(frames, rate, invalid),
                frames, invalid)
        self.assertEqual(
            overlay_tts._stretch_pcm_mono16(b"", rate, 0.7), b"")
        self.assertEqual(
            overlay_tts._stretch_pcm_mono16(frames[:2], rate, 0.7),
            frames[:2])

        for speed in (0.7, 0.85):
            out = overlay_tts._stretch_pcm_mono16(frames, rate, speed)
            self.assertEqual(len(out), int(round(n_in / speed)) * 2, speed)
            stretched = array.array("h")
            stretched.frombytes(out)
            self.assertLessEqual(max(stretched), 32767)
            self.assertGreaterEqual(min(stretched), -32768)
            # Estimate pitch from positive zero crossings in the interior.
            h = 40
            edges = 0
            for pos in range(h, len(stretched) - h):
                if stretched[pos - 1] <= 0 < stretched[pos]:
                    edges += 1
            duration = (len(stretched) - 2 * h) / float(rate)
            measured = edges / duration
            self.assertAlmostEqual(measured, freq, delta=35.0, msg=speed)
            # Amplitude stays near the input level (no window attenuation).
            middle = stretched[len(stretched) // 4: 3 * len(stretched) // 4]
            self.assertGreater(max(middle), 9000)
            self.assertLess(max(middle), 13000)


# ---------------------------------------------------------------------------
# ClubStore: timeline/video persistence and cleanup hooks
# ---------------------------------------------------------------------------
class OverlayStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)

    def overlay_file(self, name, content=b"mp4data"):
        from app.overlay import overlay_dir
        target = overlay_dir() / Path(name).name
        target.write_bytes(content)
        return target

    def save_video(self, scope, ref_id, sub_id, name):
        self.overlay_file(name)
        return self.store.save_overlay_video(scope, ref_id, sub_id, {
            "file_name": name, "size_bytes": 7, "duration_ms": 1500,
            "has_audio": True, "frames": 45,
            "settings": {"preset": "minimal"}, "warnings": ["warn"],
            "rendered_at": 1234.5})

    def save_race_row(self, rid="race-1"):
        self.store.simpan_race({
            "id": rid, "name": "Saved Race", "track_id": "track-1",
            "track_name": "Test Track", "started_at": 1000.0,
            "ended_at": 1060.0, "cfg": {"name": "Quick Race"}, "drivers": [],
        })
        return rid

    def test_timeline_save_read_replace_delete(self):
        payload = make_timeline_payload(duration_ms=2000)
        summary = self.store.save_timeline("race", "race-1", "", payload)
        self.assertEqual(summary["kind"], "quick")
        self.assertEqual(summary["frames"], 2)
        self.assertEqual(self.store.timeline("race", "race-1", ""), payload)
        self.assertIsNone(self.store.timeline("race", "race-1", "other"))
        self.assertIsNone(self.store.timeline("event_stage", "race-1", ""))

        # Two targets in the same scope stay independent.
        other = make_timeline_payload(duration_ms=5000, kind="event")
        self.store.save_timeline("event_stage", "event-1", "stage-a", other)
        self.assertEqual(self.store.timeline("event_stage", "event-1", "stage-a"), other)
        self.assertEqual(self.store.timeline("race", "race-1", ""), payload)

        # Saving again replaces in place.
        updated = make_timeline_payload(duration_ms=3500)
        self.store.save_timeline("race", "race-1", "", updated)
        self.assertEqual(self.store.timeline("race", "race-1", "")["duration_ms"], 3500)

        with self.assertRaisesRegex(ValueError, "Timeline tidak memiliki frame"):
            self.store.save_timeline("race", "race-1", "", {"frames": []})
        with self.assertRaisesRegex(ValueError, "Timeline harus berupa objek"):
            self.store.save_timeline("race", "race-1", "", ["not", "dict"])

        self.assertTrue(self.store.delete_timeline("race", "race-1", ""))
        self.assertIsNone(self.store.timeline("race", "race-1", ""))
        self.assertFalse(self.store.delete_timeline("race", "race-1", ""))
        self.assertEqual(self.store.timeline("event_stage", "event-1", "stage-a"), other)

    def test_video_metadata_replace_and_delete(self):
        self.assertIsNone(self.save_video("race", "race-1", "", "overlay-old.mp4"))
        record = self.store.overlay_video("race", "race-1", "")
        self.assertEqual(record["file_name"], "overlay-old.mp4")
        self.assertEqual(record["size_bytes"], 7)
        self.assertEqual(record["duration_ms"], 1500)
        self.assertTrue(record["has_audio"])
        self.assertEqual(record["frames"], 45)
        self.assertEqual(record["settings"], {"preset": "minimal"})
        self.assertEqual(record["warnings"], ["warn"])
        self.assertEqual(record["rendered_at"], 1234.5)

        self.assertEqual(self.save_video("race", "race-1", "", "overlay-new.mp4"),
                         "overlay-old.mp4")
        record = self.store.overlay_video("race", "race-1", "")
        self.assertEqual(record["file_name"], "overlay-new.mp4")

        with self.assertRaisesRegex(ValueError, "Nama file overlay wajib diisi"):
            self.store.save_overlay_video("race", "race-1", "", {"file_name": "  "})
        self.store.save_overlay_video("race", "race-9", "", {"file_name": "../evil.mp4"})
        self.assertEqual(self.store.overlay_video("race", "race-9", "")["file_name"],
                         "evil.mp4")

        target = self.overlay_file("overlay-new.mp4")
        self.assertTrue(target.is_file())
        self.assertTrue(self.store.delete_overlay_video("race", "race-1", ""))
        self.assertFalse(target.exists())
        self.assertIsNone(self.store.overlay_video("race", "race-1", ""))
        self.assertFalse(self.store.delete_overlay_video("race", "race-1", ""))

    def test_delete_overlay_video_keep_file_and_delete_overlay_data(self):
        target = self.overlay_file("keep.mp4")
        self.store.save_overlay_video("race", "race-1", "", {"file_name": "keep.mp4"})
        self.assertTrue(self.store.delete_overlay_video("race", "race-1", "",
                                                        remove_file=False))
        self.assertTrue(target.exists())

        self.store.save_timeline("race", "race-2", "", make_timeline_payload())
        self.store.save_overlay_video("race", "race-2", "", {"file_name": "gone.mp4"})
        gone = self.overlay_file("gone.mp4")
        self.store.delete_overlay_data("race", "race-2", "")
        self.assertIsNone(self.store.timeline("race", "race-2", ""))
        self.assertIsNone(self.store.overlay_video("race", "race-2", ""))
        self.assertFalse(gone.exists())

    def test_hapus_race_purges_overlay_rows_and_files(self):
        rid = self.save_race_row("race-del")
        self.store.save_timeline("race", rid, "", make_timeline_payload())
        self.save_video("race", rid, "", "overlay-race-del.mp4")
        self.save_video("race", "race-keep", "", "overlay-race-keep.mp4")
        keep = self.overlay_file("overlay-race-keep.mp4")
        target = self.overlay_file("overlay-race-del.mp4")
        self.assertTrue(self.store.hapus_race(rid))
        self.assertIsNone(self.store.timeline("race", rid, ""))
        self.assertIsNone(self.store.overlay_video("race", rid, ""))
        self.assertFalse(target.exists())
        self.assertTrue(keep.exists())
        self.assertEqual(self.store.overlay_video("race", "race-keep", "")["file_name"],
                         "overlay-race-keep.mp4")

    def test_delete_event_stage_result_and_delete_event_purge(self):
        self.store.save_timeline("event_stage", "event-1", "stage-a",
                                 make_timeline_payload(kind="event"))
        self.save_video("event_stage", "event-1", "stage-a", "stage-a.mp4")
        self.store.save_timeline("event_stage", "event-1", "stage-b",
                                 make_timeline_payload(kind="event"))
        self.save_video("event_stage", "event-1", "stage-b", "stage-b.mp4")
        file_a = self.overlay_file("stage-a.mp4")
        file_b = self.overlay_file("stage-b.mp4")

        self.store.delete_event_stage_result("event-1", "stage-a")
        self.assertIsNone(self.store.timeline("event_stage", "event-1", "stage-a"))
        self.assertIsNone(self.store.overlay_video("event_stage", "event-1", "stage-a"))
        self.assertFalse(file_a.exists())
        # Other stages of the same Event stay intact.
        self.assertIsNotNone(self.store.timeline("event_stage", "event-1", "stage-b"))
        self.assertTrue(file_b.exists())

        self.store.delete_event("event-1")
        self.assertIsNone(self.store.timeline("event_stage", "event-1", "stage-b"))
        self.assertIsNone(self.store.overlay_video("event_stage", "event-1", "stage-b"))
        self.assertFalse(file_b.exists())


# ---------------------------------------------------------------------------
# ffmpeg discovery and MP4 encode command
# ---------------------------------------------------------------------------
class OverlayFfmpegTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.video = self.dir / "video.h264"
        self.video.write_bytes(b"\x00\x00\x00\x01" + b"v" * 200)
        self.audio = self.dir / "audio.wav"
        self.audio.write_bytes(b"RIFF" + b"\x00" * 40)
        self.out = self.dir / "out.mp4"

    def _fake_run(self, calls, *, outcome, content=b"X" * 512):
        """outcome(index) -> ('ok'|'tiny'|'fail', stderr)."""
        def run(command, **kwargs):
            calls.append((command, kwargs))
            index = len(calls) - 1
            target = Path(command[-1])
            assert not target.exists(), "encode_mp4 must clear the output before retrying"
            status, stderr = outcome(index)
            if status == "ok":
                target.write_bytes(content)
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
            target.write_bytes(b"tiny")
            code = 0 if status == "tiny" else 1
            return subprocess.CompletedProcess(command, code, stdout="", stderr=stderr)
        return run

    def test_env_override_and_missing_status(self):
        target = self.dir / "custom-ffmpeg"
        target.write_bytes(b"bin")
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": str(target)}), \
                patch("app.overlay.shutil.which", return_value=None):
            self.assertEqual(find_ffmpeg(), str(target))
            self.assertEqual(encoder_status(), {
                "available": True, "name": "custom-ffmpeg", "source": "env"})
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": str(self.dir / "missing")}), \
                patch("app.overlay.shutil.which", return_value=None):
            self.assertIsNone(find_ffmpeg())
            self.assertEqual(encoder_status(), {
                "available": False, "name": "", "source": "missing"})
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": "ffmpeg-custom"}), \
                patch("app.overlay.shutil.which", return_value="/x/ffmpeg-custom"):
            self.assertEqual(find_ffmpeg(), "/x/ffmpeg-custom")
            self.assertEqual(encoder_status(), {
                "available": True, "name": "ffmpeg-custom", "source": "env"})

    def test_bundled_ffmpeg_under_app_root_and_meipass(self):
        exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        root = self.dir / "app"
        bundled = root / "engine" / "ffmpeg" / exe_name
        bundled.parent.mkdir(parents=True)
        bundled.write_bytes(b"bin")
        empty = self.dir / "empty"
        empty.mkdir()
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": ""}), \
                patch("app.overlay.app_root", return_value=root), \
                patch("app.overlay.sys.executable", str(empty / "python")), \
                patch("app.overlay.shutil.which", return_value=None):
            self.assertEqual(find_ffmpeg(), str(bundled))
            self.assertEqual(encoder_status(), {
                "available": True, "name": exe_name, "source": "bundled"})

        meipass = self.dir / "meipass"
        frozen = meipass / "ffmpeg" / "bin" / exe_name
        frozen.parent.mkdir(parents=True)
        frozen.write_bytes(b"bin")
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": ""}), \
                patch("app.overlay.app_root", return_value=empty), \
                patch("app.overlay.sys.executable", str(empty / "python")), \
                patch.object(overlay_mod.sys, "_MEIPASS", str(meipass), create=True), \
                patch("app.overlay.shutil.which", return_value=None):
            self.assertEqual(find_ffmpeg(), str(frozen))
            self.assertEqual(encoder_status()["source"], "bundled")

        # No bundled copy: fall back to ffmpeg from PATH, otherwise missing.
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": ""}), \
                patch("app.overlay.app_root", return_value=empty), \
                patch("app.overlay.sys.executable", str(empty / "python")), \
                patch("app.overlay.shutil.which", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(find_ffmpeg(), "/usr/bin/ffmpeg")
            self.assertEqual(encoder_status(), {
                "available": True, "name": "ffmpeg", "source": "bundled"})
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": ""}), \
                patch("app.overlay.app_root", return_value=empty), \
                patch("app.overlay.sys.executable", str(empty / "python")), \
                patch("app.overlay.shutil.which", return_value=None):
            self.assertIsNone(find_ffmpeg())
            self.assertEqual(encoder_status()["source"], "missing")

    def test_encode_with_audio_copies_h264_and_aac(self):
        calls = []
        run = self._fake_run(calls, outcome=lambda i: ("ok", ""))
        with patch("app.overlay.subprocess.run", side_effect=run):
            encode_mp4("/bin/ffmpeg", self.video, self.audio, self.out)
        self.assertEqual(self.out.read_bytes(), b"X" * 512)
        self.assertEqual(len(calls), 1)
        command, kwargs = calls[0]
        self.assertEqual(command[0], "/bin/ffmpeg")
        self.assertEqual(command[-1], str(self.out))
        for token in ("-y", "-hide_banner", "-loglevel", "error", "-fflags",
                      "+genpts", "-f", "h264"):
            self.assertIn(token, command)
        self.assertEqual(command[command.index("-framerate") + 1], "30")
        self.assertEqual(command.count("-i"), 2)
        first_input = command.index("-i")
        self.assertEqual(command[first_input + 1], str(self.video))
        self.assertEqual(command[first_input + 2], "-i")
        self.assertEqual(command[first_input + 3], str(self.audio))
        self.assertEqual(command[command.index("-map") + 1], "0:v:0")
        self.assertIn("1:a:0", command)
        self.assertEqual(command[command.index("-c:a") + 1], "aac")
        self.assertEqual(command[command.index("-b:a") + 1], "128k")
        self.assertEqual(command[command.index("-ar") + 1], "44100")
        self.assertEqual(command[command.index("-ac") + 1], "2")
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertEqual(command[command.index("-movflags") + 1], "+faststart")
        self.assertEqual(command[command.index("-r") + 1], "30")
        self.assertNotIn("-an", command)
        self.assertNotIn("libx264", command)
        self.assertTrue(kwargs.get("capture_output"))
        self.assertTrue(kwargs.get("text"))
        self.assertEqual(kwargs.get("timeout"), overlay_mod.ENCODE_TIMEOUT_S)

    def test_encode_silent_and_libx264_fallback(self):
        # No audio track -> -an, single input.
        calls = []
        run = self._fake_run(calls, outcome=lambda i: ("ok", ""))
        with patch("app.overlay.subprocess.run", side_effect=run):
            encode_mp4("/bin/ffmpeg", self.video, None, self.out)
        command = calls[0][0]
        self.assertIn("-an", command)
        self.assertNotIn("-c:a", command)
        self.assertNotIn("1:a:0", command)
        self.assertEqual(command.count("-i"), 1)
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertEqual(self.out.read_bytes(), b"X" * 512)

        # First copy attempt fails (returncode 1) -> retry with libx264.
        self.out.unlink()
        calls = []
        run = self._fake_run(calls, outcome=lambda i: (
            ("fail", "copy failed") if i == 0 else ("ok", "")))
        with patch("app.overlay.subprocess.run", side_effect=run):
            encode_mp4("/bin/ffmpeg", self.video, self.audio, self.out)
        self.assertEqual(len(calls), 2)
        first = calls[0][0]
        second = calls[1][0]
        self.assertEqual(first[first.index("-c:v") + 1], "copy")
        self.assertEqual(second[second.index("-c:v") + 1], "libx264")
        self.assertEqual(second[second.index("-preset") + 1], "veryfast")
        self.assertEqual(second[second.index("-crf") + 1], "20")
        self.assertEqual(second[second.index("-pix_fmt") + 1], "yuv420p")
        self.assertEqual(second[second.index("-movflags") + 1], "+faststart")
        self.assertIn("1:a:0", second)
        self.assertEqual(self.out.read_bytes(), b"X" * 512)

        # Return code 0 with an implausibly small file also counts as a
        # failure and triggers the libx264 fallback.
        self.out.unlink()
        calls = []
        run = self._fake_run(calls, outcome=lambda i: (
            ("tiny", "") if i == 0 else ("ok", "")))
        with patch("app.overlay.subprocess.run", side_effect=run):
            encode_mp4("/bin/ffmpeg", self.video, None, self.out)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][0][calls[1][0].index("-c:v") + 1], "libx264")
        self.assertEqual(self.out.read_bytes(), b"X" * 512)

    def test_encode_reports_failure_and_handles_oserror(self):
        self.out.write_bytes(b"old file")
        calls = []
        run = self._fake_run(calls, outcome=lambda i: ("fail", "bad stream %d" % i))
        with patch("app.overlay.subprocess.run", side_effect=run):
            with self.assertRaises(RuntimeError) as raised:
                encode_mp4("/bin/ffmpeg", self.video, self.audio, self.out)
        self.assertIn("Encoder MP4 gagal: bad stream 1", str(raised.exception))
        self.assertEqual(len(calls), 2)

        seen = []

        def run_oserror(command, **kwargs):
            seen.append(command)
            if len(seen) == 1:
                raise OSError("spawn failed")
            target = Path(command[-1])
            assert not target.exists()
            target.write_bytes(b"Y" * 300)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        self.out.write_bytes(b"old file")
        with patch("app.overlay.subprocess.run", side_effect=run_oserror):
            encode_mp4("/bin/ffmpeg", self.video, self.audio, self.out)
        self.assertEqual(len(seen), 2)
        self.assertEqual(self.out.read_bytes(), b"Y" * 300)

        def run_timeout(command, **kwargs):
            raise subprocess.TimeoutExpired(command, 600)

        with patch("app.overlay.subprocess.run", side_effect=run_timeout):
            with self.assertRaises(RuntimeError) as raised:
                encode_mp4("/bin/ffmpeg", self.video, self.audio, self.out)
        self.assertIn("Encoder MP4 gagal", str(raised.exception))


def write_fake_audio(work_dir, duration_ms=200, warnings=None):
    folder = Path(work_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "audio.wav"
    target.write_bytes(b"RIFF" + b"\x00" * 80)
    return ({"path": str(target), "sample_rate": 16000, "duration_ms": duration_ms,
             "cues": 1, "texts": ["Alpha"]},
            [{"t_ms": 0, "text": "Alpha", "kind": "driver_finish"}],
            list(warnings or []))


class StoreContextBase(unittest.TestCase):
    """Temp data dir + ClubStore + AppContext without HTTP server."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        ff = patch.dict(os.environ, {"YURLAPS_FFMPEG": ""})
        ff.start()
        self.addCleanup(ff.stop)
        self.cfg = Config()
        self.engine = Engine(self.cfg)
        self.ctx = AppContext(self.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store

    def use_fake_ffmpeg(self, name="ffmpeg-stub"):
        target = Path(self.temp.name) / name
        target.write_bytes(b"stub")
        ff = patch.dict(os.environ, {"YURLAPS_FFMPEG": str(target)})
        ff.start()
        self.addCleanup(ff.stop)
        return target

    def save_race_row(self, rid="race-1", name="Saved Race"):
        self.store.simpan_race({
            "id": rid, "name": name, "track_id": "track-1",
            "track_name": "Test Track", "started_at": 1000.0,
            "ended_at": 1060.0, "cfg": {"name": "Quick Race"}, "drivers": [],
        })
        return rid

    def save_timeline(self, scope="race", ref_id="race-1", sub_id="", **kw):
        payload = make_timeline_payload(**kw)
        self.store.save_timeline(scope, ref_id, sub_id, payload)
        return payload


# ---------------------------------------------------------------------------
# OverlayRenderManager job lifecycle
# ---------------------------------------------------------------------------
class OverlayRenderManagerTests(StoreContextBase):
    def setUp(self):
        super().setUp()
        self.manager = self.ctx.overlay
        self.ffmpeg = self.use_fake_ffmpeg()

    def patch_audio(self, result_fn):
        calls = []
        self.audio_calls = calls

        def fake(timeline, sound, work_dir):
            calls.append({"timeline": timeline, "sound": dict(sound),
                          "work_dir": Path(work_dir)})
            return result_fn(timeline, sound, work_dir)

        p = patch("app.overlay.build_audio_track", new=fake)
        p.start()
        self.addCleanup(p.stop)

    def patch_encode(self, error=None, content=b"MP4DATA" * 100):
        calls = []
        self.encode_calls = calls

        def fake(ffmpeg, video_path, audio_path, out_path):
            video_path = Path(video_path)
            record = {
                "ffmpeg": ffmpeg, "video_path": video_path,
                "audio_path": Path(audio_path) if audio_path else None,
                "out_path": Path(out_path),
                "video_bytes": video_path.read_bytes() if video_path.is_file() else b"",
            }
            calls.append(record)
            if error is not None:
                raise error
            Path(out_path).write_bytes(content)

        p = patch("app.overlay.encode_mp4", new=fake)
        p.start()
        self.addCleanup(p.stop)

    def wait_script(self, job):
        wait_for(lambda: job.script is not None, message="render script")
        wait_for(lambda: job.state == "rendering", message="rendering state")

    def finish_job(self, job, chunks=None, frames=None):
        self.wait_script(job)
        if chunks is None:
            chunks = [b"\x00\x00\x00\x01" + b"a" * 70]
        for chunk in chunks:
            self.manager.write_chunk(job.id, chunk)
        target = job.total_frames if frames is None else frames
        self.manager.finalize(job.id, target)
        wait_for(lambda: job.state in ("ready", "error"), message="terminal job")
        return job

    def test_full_render_lifecycle_with_audio(self):
        self.save_timeline(duration_ms=2000)
        self.patch_audio(lambda timeline, sound, work_dir:
                         write_fake_audio(work_dir, 200, warnings=["warn-tts"]))
        self.patch_encode(content=b"MP4DATA" * 100)  # 700 bytes

        job = self.manager.start("race", "race-1")
        self.assertIsInstance(job, RenderJob)
        self.assertEqual((job.scope, job.ref_id, job.sub_id), ("race", "race-1", ""))
        self.assertIs(self.manager.active_for("race", "race-1"), job)
        self.assertIs(self.manager.job(job.id), job)
        self.assertFalse(job.public()["done"])
        self.assertEqual(job.public()["stage_id"], "")

        self.wait_script(job)
        response = self.manager.script(job.id)
        self.assertTrue(response["ok"])
        self.assertTrue(response["ready"])
        script = response["script"]
        self.assertEqual(set(script), {
            "job_id", "fps", "width", "height", "duration_ms", "total_frames",
            "has_audio", "tts_cues", "timeline", "settings", "language"})
        self.assertEqual(script["job_id"], job.id)
        self.assertEqual(script["fps"], 30)
        self.assertEqual(script["width"], 1920)
        self.assertEqual(script["height"], 1080)
        self.assertEqual(script["duration_ms"], 2000)
        self.assertEqual(script["total_frames"], 60)
        self.assertTrue(script["has_audio"])
        self.assertEqual(script["tts_cues"], 1)
        self.assertEqual(script["language"], "id")
        self.assertEqual(script["settings"], overlay_settings(self.cfg.overlay))
        self.assertEqual(set(script["timeline"]), {"kind", "meta", "cfg", "frames"})
        timeline = self.store.timeline("race", "race-1")
        self.assertEqual(script["timeline"]["kind"], "quick")
        self.assertEqual(script["timeline"]["frames"], timeline["frames"])
        self.assertEqual(script["timeline"]["meta"], timeline["meta"])
        self.assertEqual(script["timeline"]["cfg"], timeline["cfg"])
        self.assertTrue(job.attached)
        self.assertGreater(job.last_heartbeat, 0)
        self.assertTrue(self.audio_calls[0]["sound"]["sound_countdown"])
        self.assertEqual(self.audio_calls[0]["work_dir"], job.work_dir)

        result = self.manager.progress(job.id, 30, 60)
        self.assertEqual(result, {"ok": True, "state": "rendering", "progress": 52})
        self.assertEqual((job.frames_rendered, job.total_frames), (30, 60))
        result = self.manager.progress(job.id, 60)
        self.assertEqual(result["progress"], 90)

        chunk1 = b"\x00\x00\x00\x01" + b"a" * 66
        chunk2 = b"b" * 30
        self.assertEqual(self.manager.write_chunk(job.id, chunk1),
                         {"ok": True, "bytes": 70})
        self.assertEqual(self.manager.write_chunk(job.id, chunk2),
                         {"ok": True, "bytes": 100})
        self.assertEqual(job.video_path.read_bytes(), chunk1 + chunk2)

        # A second render of the same target is rejected while active.
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("race", "race-1")
        self.assertEqual(str(raised.exception),
                         "Render overlay untuk sesi ini masih berjalan")

        self.assertEqual(self.manager.finalize(job.id, 60), {"ok": True})
        wait_for(lambda: job.state == "ready", message="ready state")

        self.assertEqual(job.progress, 100)
        self.assertEqual(job.frames_rendered, 60)
        public = job.public()
        self.assertTrue(public["done"])
        self.assertEqual(public["state"], "ready")
        result = job.result
        self.assertEqual(public["video"], result)
        self.assertEqual(result["url"], "/api/overlay/video?scope=race&ref_id=race-1")
        self.assertTrue(result["file_name"].startswith("overlay-race-"))
        self.assertTrue(result["file_name"].endswith(".mp4"))
        self.assertEqual(result["size_bytes"], 700)
        self.assertEqual(result["duration_ms"], 2000)
        self.assertTrue(result["has_audio"])
        self.assertEqual(result["frames"], 60)
        self.assertGreater(result["rendered_at"], 0)
        self.assertEqual(result["settings"], job.settings)
        self.assertEqual(result["warnings"], ["warn-tts"])

        self.assertEqual(len(self.encode_calls), 1)
        call = self.encode_calls[0]
        self.assertEqual(call["ffmpeg"], str(self.ffmpeg))
        self.assertEqual(call["video_path"], job.video_path)
        self.assertEqual(call["video_bytes"], chunk1 + chunk2)
        self.assertEqual(call["audio_path"], job.audio_path)
        self.assertEqual(call["audio_path"].name, "audio.wav")
        self.assertTrue(call["out_path"].name.endswith(".part.mp4"))
        from app.overlay import overlay_dir
        final_path = overlay_dir() / result["file_name"]
        self.assertTrue(final_path.is_file())
        self.assertEqual(final_path.read_bytes(), b"MP4DATA" * 100)
        self.assertFalse(call["out_path"].exists())
        self.assertFalse(job.work_dir.exists())

        record = self.store.overlay_video("race", "race-1", "")
        self.assertEqual(record["file_name"], result["file_name"])
        self.assertEqual(record["size_bytes"], 700)
        self.assertEqual(record["duration_ms"], 2000)
        self.assertTrue(record["has_audio"])
        self.assertEqual(record["frames"], 60)
        self.assertEqual(record["settings"], job.settings)
        self.assertEqual(record["warnings"], ["warn-tts"])
        self.assertGreater(record["rendered_at"], 0)

        self.assertIsNone(self.manager.active_for("race", "race-1"))
        with self.assertRaises(OverlayError) as raised:
            self.manager.write_chunk(job.id, b"late")
        self.assertEqual(str(raised.exception), "Job render tidak sedang menerima video")
        # A late fail never overwrites the finished job.
        self.assertEqual(self.manager.fail(job.id, "late failure"), {"ok": True})
        self.assertEqual(job.state, "ready")
        self.assertEqual(job.error, "")

    def test_rerender_replaces_old_file_and_uses_current_settings(self):
        self.save_timeline(duration_ms=1000)
        self.patch_audio(lambda timeline, sound, work_dir: (None, [], []))
        self.patch_encode(content=b"NEWMP4" * 100)  # 600 bytes
        self.cfg.ui_language = "en"
        self.cfg.overlay = overlay_settings({"preset": "minimal", "rows": 6})

        job1 = self.finish_job(self.manager.start("race", "race-1"), frames=30)
        self.assertEqual(job1.state, "ready")
        self.assertEqual(job1.script["language"], "en")
        self.assertFalse(job1.script["has_audio"])
        self.assertEqual(job1.script["total_frames"], 30)
        self.assertEqual(job1.script["duration_ms"], 1000)
        self.assertEqual(job1.script["settings"]["preset"], "minimal")
        self.assertEqual(job1.script["settings"]["rows"], 6)
        self.assertFalse(job1.result["has_audio"])
        self.assertIsNone(self.encode_calls[0]["audio_path"])
        from app.overlay import overlay_dir
        first = overlay_dir() / job1.result["file_name"]
        self.assertTrue(first.is_file())
        self.assertEqual(self.store.overlay_video("race", "race-1", "")["settings"]["preset"],
                         "minimal")

        self.cfg.overlay = overlay_settings({"preset": "motorsport", "rows": 8})
        self.encode_calls.clear()
        job2 = self.finish_job(self.manager.start("race", "race-1"), frames=30)
        self.assertEqual(job2.state, "ready")
        self.assertEqual(job2.script["settings"]["preset"], "motorsport")
        self.assertEqual(job2.script["settings"]["rows"], 8)
        self.assertEqual(job2.result["size_bytes"], 600)
        self.assertNotEqual(job2.result["file_name"], job1.result["file_name"])
        second = overlay_dir() / job2.result["file_name"]
        self.assertTrue(second.is_file())
        self.assertFalse(first.exists())
        record = self.store.overlay_video("race", "race-1", "")
        self.assertEqual(record["file_name"], job2.result["file_name"])
        self.assertEqual(record["settings"]["preset"], "motorsport")
        self.assertEqual(record["size_bytes"], 600)
        self.assertEqual(len(self.encode_calls), 1)
        self.assertEqual(self.encode_calls[0]["video_bytes"],
                         b"\x00\x00\x00\x01" + b"a" * 70)

    def test_start_and_job_lookup_validation(self):
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("bogus", "x")
        self.assertEqual(str(raised.exception), "scope overlay tidak dikenal")
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("race", "")
        self.assertEqual(str(raised.exception), "id sesi wajib diisi")
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("event_stage", "event-1", "")
        self.assertEqual(str(raised.exception), "id Event dan id sesi wajib diisi")
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("race", "missing-race")
        self.assertEqual(str(raised.exception), TL_TIMELINE_MSG)

        self.save_timeline(ref_id="race-2")
        with patch("app.overlay.find_ffmpeg", return_value=None):
            with self.assertRaises(OverlayError) as raised:
                self.manager.start("race", "race-2")
        self.assertEqual(str(raised.exception), FFMPEG_MSG)
        self.assertIsNone(self.manager.active_for("race", "race-2"))

        for call in (
            lambda: self.manager.script("nope"),
            lambda: self.manager.progress("nope", 1, 2),
            lambda: self.manager.write_chunk("nope", b"data"),
            lambda: self.manager.finalize("nope"),
            lambda: self.manager.fail("nope", "boom"),
        ):
            with self.assertRaises(OverlayError) as raised:
                call()
            self.assertEqual(str(raised.exception), "Job render tidak ditemukan")

    def test_duplicate_active_job_and_not_ready_script(self):
        self.save_timeline()
        gate = threading.Event()
        calls = []

        def blocking_audio(timeline, sound, work_dir):
            calls.append(work_dir)
            gate.wait(3)
            return write_fake_audio(work_dir)

        p = patch("app.overlay.build_audio_track", new=blocking_audio)
        p.start()
        self.addCleanup(p.stop)
        self.patch_encode()

        def cleanup_job():
            gate.set()
            active = self.manager.active_for("race", "race-1")
            if active is not None:
                self.manager.fail(active.id, "cleanup")
        self.addCleanup(cleanup_job)

        job = self.manager.start("race", "race-1")
        wait_for(lambda: len(calls) >= 1, message="audio worker start")
        response = self.manager.script(job.id)
        self.assertEqual(response["ok"], True)
        self.assertIs(response["ready"], False)
        self.assertIn(response["state"], ("queued", "preparing"))
        self.assertEqual(response["error"], "")
        with self.assertRaises(OverlayError) as raised:
            self.manager.start("race", "race-1")
        self.assertEqual(str(raised.exception),
                         "Render overlay untuk sesi ini masih berjalan")

        self.manager.fail(job.id, "stop")
        gate.set()
        wait_for(lambda: job.script is not None, message="script after gate")
        wait_for(lambda: job._done.is_set() and job.error == "stop",
                 message="failed job")
        time.sleep(0.05)
        self.assertEqual(job.state, "error")
        self.assertEqual(job.error, "stop")
        self.assertIsNone(self.manager.active_for("race", "race-1"))
        self.assertEqual(self.encode_calls, [])

    def test_attach_timeout_fails_job(self):
        self.save_timeline()
        self.patch_audio(lambda timeline, sound, work_dir: (None, [], []))
        self.patch_encode()
        with patch.object(overlay_mod, "RENDER_ATTACH_TIMEOUT_S", 0.1):
            job = self.manager.start("race", "race-1")
            wait_for(lambda: job.state == "error", timeout=3.0,
                     message="attach timeout error")
        self.assertEqual(
            job.error,
            "Jendela render tidak merespons. Pastikan aplikasi desktop atau "
            "browser mendukung encoder H.264.")
        self.assertTrue(job.public()["done"])
        self.assertIsNone(self.manager.active_for("race", "race-1"))
        self.assertEqual(self.encode_calls, [])
        time.sleep(0.05)

    def test_finalize_without_chunks_and_oversized_chunks(self):
        self.save_timeline(ref_id="race-1", duration_ms=1000)
        self.save_timeline(ref_id="race-2", duration_ms=1000)
        self.patch_audio(lambda timeline, sound, work_dir: (None, [], []))
        self.patch_encode()

        job = self.manager.start("race", "race-1")
        self.wait_script(job)
        self.assertEqual(self.manager.finalize(job.id, 60), {"ok": True})
        wait_for(lambda: job.state == "error", message="missing stream error")
        self.assertEqual(job.error, "Encoder tidak menerima stream video dari renderer.")
        self.assertEqual(self.encode_calls, [])
        self.assertFalse(self.store.overlay_video("race", "race-1", ""))
        time.sleep(0.05)
        with self.assertRaises(OverlayError) as raised:
            self.manager.write_chunk(job.id, b"late")
        self.assertEqual(str(raised.exception), "Job render tidak sedang menerima video")

        with patch.object(overlay_mod, "MAX_VIDEO_BYTES", 10):
            job2 = self.manager.start("race", "race-2")
            self.wait_script(job2)
            self.assertEqual(self.manager.write_chunk(job2.id, b"12345"),
                             {"ok": True, "bytes": 5})
            with self.assertRaises(OverlayError) as raised:
                self.manager.write_chunk(job2.id, b"678901")
            self.assertEqual(str(raised.exception), "Ukuran video melebihi batas aman")
            self.assertEqual(job2.state, "error")
            self.assertEqual(job2.error, "Ukuran video melebihi batas aman")
            wait_for(lambda: job2._done.is_set(), message="failed job done")
            time.sleep(0.05)
        self.assertEqual(job2.state, "error")
        self.assertEqual(job2.video_path.read_bytes(), b"12345")
        self.assertEqual(self.encode_calls, [])

        # After a failed job the target can be rendered again.
        job3 = self.finish_job(self.manager.start("race", "race-2"), frames=30)
        self.assertEqual(job3.state, "ready")
        self.assertEqual(len(self.encode_calls), 1)

    def test_audio_failure_warnings_and_duration_extension(self):
        self.save_timeline(ref_id="race-1", duration_ms=1000)
        self.save_timeline(ref_id="race-2", duration_ms=1000)
        self.save_timeline(ref_id="race-3", duration_ms=1000)
        mode = {"kind": "raise"}

        def fake_audio(timeline, sound, work_dir):
            if mode["kind"] == "raise":
                raise RuntimeError("tts mati")
            if mode["kind"] == "warn":
                return None, [], ["TTS video tidak tersedia: offline"]
            return write_fake_audio(work_dir, duration_ms=5000, warnings=[])

        self.patch_audio(lambda timeline, sound, work_dir:
                         fake_audio(timeline, sound, work_dir))
        self.patch_encode()

        job1 = self.finish_job(self.manager.start("race", "race-1"), frames=30)
        self.assertEqual(job1.state, "ready")
        self.assertEqual(job1.warnings, ["TTS video dilewati: tts mati"])
        self.assertEqual(job1.result["warnings"], ["TTS video dilewati: tts mati"])
        self.assertFalse(job1.script["has_audio"])
        self.assertFalse(job1.result["has_audio"])
        self.assertIsNone(self.encode_calls[-1]["audio_path"])

        mode["kind"] = "warn"
        job2 = self.finish_job(self.manager.start("race", "race-2"), frames=30)
        self.assertEqual(job2.state, "ready")
        self.assertEqual(job2.warnings, ["TTS video tidak tersedia: offline"])
        self.assertEqual(job2.result["warnings"], ["TTS video tidak tersedia: offline"])
        self.assertFalse(job2.script["has_audio"])
        self.assertIsNone(self.encode_calls[-1]["audio_path"])

        mode["kind"] = "long"
        job3 = self.finish_job(self.manager.start("race", "race-3"))
        self.assertEqual(job3.state, "ready")
        self.assertTrue(job3.script["has_audio"])
        # Audio (5000 ms) + 400 ms safety tail extends the 1000 ms timeline.
        self.assertEqual(job3.script["total_frames"], 162)
        self.assertEqual(job3.script["duration_ms"], 5400)
        self.assertEqual(job3.result["frames"], 162)
        self.assertEqual(job3.result["duration_ms"], 5400)
        self.assertTrue(job3.result["has_audio"])
        self.assertIsNotNone(self.encode_calls[-1]["audio_path"])
        self.assertIsNotNone(job3.audio_path)

    def test_renderer_failure_marks_job_error_without_video(self):
        self.save_timeline()
        self.patch_audio(lambda timeline, sound, work_dir: write_fake_audio(work_dir))
        self.patch_encode()
        job = self.manager.start("race", "race-1")
        self.wait_script(job)
        message = "x" * 700
        self.assertEqual(self.manager.fail(job.id, message), {"ok": True})
        self.assertEqual(job.state, "error")
        self.assertEqual(job.error, "x" * 500)
        wait_for(lambda: job._done.is_set(), message="failed job done")
        time.sleep(0.05)
        self.assertEqual(job.state, "error")
        self.assertEqual(job.error, "x" * 500)
        public = job.public()
        self.assertTrue(public["done"])
        self.assertNotIn("video", public)
        self.assertIsNone(job.result)
        self.assertIsNone(self.store.overlay_video("race", "race-1", ""))
        self.assertEqual(self.encode_calls, [])
        self.assertIsNone(self.manager.active_for("race", "race-1"))


# ---------------------------------------------------------------------------
# Overlay status / settings snapshot helpers
# ---------------------------------------------------------------------------
class OverlayStatusTests(StoreContextBase):
    def test_scope_key_validation(self):
        self.assertEqual(scope_key("race", "race-1", "ignored"),
                         ("race", "race-1", ""))
        self.assertEqual(scope_key("event_stage", "event-1", "stage-1"),
                         ("event_stage", "event-1", "stage-1"))
        cases = [
            (("race", "", ""), "id sesi wajib diisi"),
            (("event_stage", "event-1", ""),
             "id Event dan id sesi wajib diisi"),
            (("event_stage", "", "stage-1"),
             "id Event dan id sesi wajib diisi"),
            (("bogus", "x", "y"), "scope overlay tidak dikenal"),
        ]
        for args, message in cases:
            with self.assertRaises(OverlayError) as raised:
                scope_key(*args)
            self.assertEqual(str(raised.exception), message, args)

    def test_sound_snapshot_keys_values_and_detachment(self):
        self.cfg.tts_rate = 0.85
        self.cfg.tts_language = "en-US"
        self.cfg.tts_voice = "F1"
        self.cfg.announce_best_lap_mode = "immediate"
        self.cfg.announce_best_lap_every = 7
        self.cfg.announce_remaining_scope = "all"
        self.cfg.announce_finish = False
        self.cfg.horn_enabled = True
        self.cfg.beep_volume = 0.35
        snapshot = sound_snapshot(self.cfg)
        self.assertEqual(set(snapshot), set(overlay_mod.SOUND_KEYS))
        for key in ("sound_passing", "sound_ignore", "sound_countdown",
                    "horn_enabled", "horn_file", "announce_driver",
                    "announce_position_change", "announce_position_mode",
                    "announce_lap", "announce_best_lap",
                    "announce_best_lap_mode", "announce_best_lap_every",
                    "announce_last_lap", "announce_finish",
                    "announce_practice_lap", "announce_time_up",
                    "announce_remaining_scope", "tts_rate", "tts_voice",
                    "tts_language", "beep_volume", "beep_duration_ms"):
            self.assertIn(key, snapshot)
        self.assertEqual(snapshot["tts_rate"], 0.85)
        self.assertEqual(snapshot["tts_voice"], "F1")
        self.assertEqual(snapshot["tts_language"], "en-US")
        self.assertEqual(snapshot["announce_best_lap_mode"], "immediate")
        self.assertEqual(snapshot["announce_best_lap_every"], 7)
        self.assertEqual(snapshot["announce_remaining_scope"], "all")
        self.assertIs(snapshot["announce_finish"], False)
        self.assertIs(snapshot["horn_enabled"], True)
        self.assertEqual(snapshot["beep_volume"], 0.35)
        self.assertNotIn("access_token", snapshot)
        self.assertNotIn("overlay", snapshot)
        # Mutating the live config must not change a snapshot that was already
        # handed to a render job.
        self.cfg.announce_finish = True
        self.cfg.tts_rate = 0.8
        self.assertIs(snapshot["announce_finish"], False)
        self.assertEqual(snapshot["tts_rate"], 0.85)

    def test_video_url_encoding(self):
        self.assertEqual(video_url("race", "race-1"),
                         "/api/overlay/video?scope=race&ref_id=race-1")
        self.assertEqual(
            video_url("event_stage", "event 1", "Q 1/A"),
            "/api/overlay/video?scope=event_stage&ref_id=event+1&stage_id=Q+1%2FA")

    def test_old_session_without_timeline_reason(self):
        self.use_fake_ffmpeg()
        self.save_race_row("race-old", "Old Race")
        status = overlay_status(self.ctx, "race", "race-old")
        self.assertEqual(status["scope"], "race")
        self.assertEqual(status["ref_id"], "race-old")
        self.assertEqual(status["stage_id"], "")
        self.assertFalse(status["available"])
        self.assertIsNone(status["timeline"])
        self.assertIsNone(status["video"])
        self.assertIsNone(status["job"])
        self.assertEqual(status["encoder"], {
            "available": True, "name": "ffmpeg-stub", "source": "env"})
        self.assertFalse(status["can_render"])
        self.assertEqual(status["reason"], TL_TIMELINE_MSG)
        with self.assertRaises(OverlayError) as raised:
            self.ctx.overlay.start("race", "race-old")
        self.assertEqual(str(raised.exception), TL_TIMELINE_MSG)

    def test_missing_ffmpeg_reason_and_fake_encoder_status(self):
        self.save_timeline()
        missing = Path(self.temp.name) / "no-such-ffmpeg"
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": str(missing)}):
            status = overlay_status(self.ctx, "race", "race-1")
        self.assertTrue(status["available"])
        self.assertEqual(status["encoder"], {
            "available": False, "name": "", "source": "missing"})
        self.assertFalse(status["can_render"])
        self.assertEqual(status["reason"], FFMPEG_MSG)
        target = self.use_fake_ffmpeg("ffmpeg-stub")
        self.assertEqual(target.read_bytes(), b"stub")
        status = overlay_status(self.ctx, "race", "race-1")
        self.assertEqual(status["encoder"], {
            "available": True, "name": "ffmpeg-stub", "source": "env"})
        self.assertTrue(status["can_render"])
        self.assertIsNone(status["reason"])

    def test_timeline_summary_video_metadata_and_missing_file_cleanup(self):
        self.use_fake_ffmpeg()
        payload = self.save_timeline(duration_ms=2500)
        status = overlay_status(self.ctx, "race", "race-1")
        self.assertTrue(status["available"])
        self.assertTrue(status["can_render"])
        self.assertIsNone(status["reason"])
        self.assertEqual(status["timeline"], {
            "kind": "quick",
            "duration_ms": 2500,
            "frames": len(payload["frames"]),
            "events": 0,
            "started_at": payload["started_at"],
            "meta": {"name": "Quick Race", "track": "Test Track"},
        })
        self.assertIsNone(status["video"])
        folder = overlay_mod.overlay_dir()
        name = "overlay-race-test.mp4"
        target = folder / name
        target.write_bytes(b"MP4" * 20)
        self.store.save_overlay_video("race", "race-1", "", {
            "file_name": name, "size_bytes": 60, "duration_ms": 2500,
            "has_audio": True, "frames": 75,
            "settings": {"preset": "minimal"}, "warnings": ["catatan"]})
        status = overlay_status(self.ctx, "race", "race-1")
        video = status["video"]
        self.assertEqual(set(video), {
            "url", "file_name", "size_bytes", "duration_ms", "has_audio",
            "frames", "rendered_at", "warnings"})
        self.assertNotIn("settings", video)
        self.assertEqual(video["url"], video_url("race", "race-1"))
        self.assertEqual(video["file_name"], name)
        self.assertEqual(video["size_bytes"], 60)
        self.assertEqual(video["duration_ms"], 2500)
        self.assertTrue(video["has_audio"])
        self.assertEqual(video["frames"], 75)
        self.assertEqual(video["warnings"], ["catatan"])
        self.assertIsInstance(video["rendered_at"], float)
        # A database row whose MP4 vanished is cleaned up automatically.
        target.unlink()
        status = overlay_status(self.ctx, "race", "race-1")
        self.assertIsNone(status["video"])
        self.assertIsNone(self.store.overlay_video("race", "race-1", ""))
        self.assertFalse(target.exists())

    def test_active_job_appears_in_status(self):
        self.use_fake_ffmpeg()
        self.save_timeline(duration_ms=1000)
        with patch("app.overlay.build_audio_track",
                   return_value=(None, [], [])):
            job = self.ctx.overlay.start("race", "race-1")
            self.addCleanup(self.ctx.overlay.fail, job.id, "cleanup")
            wait_for(lambda: job.state == "rendering", message="job rendering")
            status = overlay_status(self.ctx, "race", "race-1")
            self.assertEqual(status["job"], job.public())
            self.assertEqual(status["job"]["id"], job.id)
            self.assertEqual(status["job"]["scope"], "race")
            self.assertFalse(status["job"]["done"])
            self.assertNotIn("video", status["job"])
            self.assertIsNone(status["video"])
            self.assertIs(self.ctx.overlay.active_for("race", "race-1"), job)
            self.ctx.overlay.fail(job.id, "cleanup")
            wait_for(lambda: job.state == "error", message="job error")
            wait_for(lambda: job._done.is_set(), message="job done")
            status = overlay_status(self.ctx, "race", "race-1")
            self.assertIsNone(status["job"])
            self.assertIsNone(self.ctx.overlay.active_for("race", "race-1"))


# ---------------------------------------------------------------------------
# HTTP API base and helpers
# ---------------------------------------------------------------------------
class HttpStoreBase(StoreContextBase):
    def setUp(self):
        super().setUp()
        for member_id, name, transponder in (
                ("member-a", "Alpha", 11), ("member-b", "Beta", 22)):
            self.store.save_member({"id": member_id, "name": name,
                                    "transponder": [transponder]})
        self.store.save_track({
            "id": "track-1", "name": "Test Track", "active": True,
            "loop_width_m": 0.3, "min_lap_ms": 1500})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def raw_request(self, method, path, data=None, headers=None):
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=data, method=method, headers=headers or {})
        try:
            with urlopen(request, timeout=8) as response:
                return response.status, response.read(), dict(response.headers)
        except HTTPError as error:
            return error.code, error.read(), dict(error.headers)

    def get(self, path):
        status, body, _headers = self.raw_request("GET", path)
        return status, json.loads(body.decode("utf-8"))

    def post(self, path, body=None):
        data = json.dumps(body if body is not None else {}).encode("utf-8")
        status, raw, _headers = self.raw_request(
            "POST", path, data, {"Content-Type": "application/json"})
        return status, json.loads(raw.decode("utf-8"))

    def post_raw(self, path, data):
        status, raw, _headers = self.raw_request(
            "POST", path, data, {"Content-Type": "application/octet-stream"})
        return status, json.loads(raw.decode("utf-8"))

    def overlay_path(self, endpoint, scope, ref_id, sub_id=""):
        query = {"scope": scope, "ref_id": ref_id}
        if sub_id:
            query["stage_id"] = sub_id
        return f"{endpoint}?{urlencode(query)}"

    def patch_audio(self, result_fn):
        calls = []
        self.audio_calls = calls

        def fake(timeline, sound, work_dir):
            calls.append({"timeline": timeline, "sound": dict(sound),
                          "work_dir": Path(work_dir)})
            return result_fn(timeline, sound, work_dir)

        p = patch("app.overlay.build_audio_track", new=fake)
        p.start()
        self.addCleanup(p.stop)

    def patch_encode(self, error=None, content=b"MP4DATA" * 100):
        calls = []
        self.encode_calls = calls

        def fake(ffmpeg, video_path, audio_path, out_path):
            video_path = Path(video_path)
            record = {
                "ffmpeg": ffmpeg, "video_path": video_path,
                "audio_path": Path(audio_path) if audio_path else None,
                "out_path": Path(out_path),
                "video_bytes": (video_path.read_bytes()
                                if video_path.is_file() else b""),
            }
            calls.append(record)
            if error is not None:
                raise error
            Path(out_path).write_bytes(content)

        p = patch("app.overlay.encode_mp4", new=fake)
        p.start()
        self.addCleanup(p.stop)

    def event_doc(self, event_id="event-1"):
        fmt = default_format("3q3f")
        fmt["phases"][0]["groups"]["min"] = 1
        return {
            "id": event_id,
            "name": "Club Race",
            "date": "2026-12-08",
            "status": "draft",
            "track": {
                "local_id": "track-1",
                "name": "Test Track",
                "location": {"country_code": "ID", "province": "Jawa Barat",
                             "city": "Bandung", "address": "Jalan Tes"},
            },
            "classes": [{"id": "c1", "name": "1/10 Buggy"}],
            "entries": [
                {"id": "entry-a", "class_id": "c1", "member_id": "member-a",
                 "name": "Alpha", "transponder": "11",
                 "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "member_id": "member-b",
                 "name": "Beta", "transponder": "22",
                 "status": "checked_in"},
            ],
            "format": fmt,
        }

    def save_event_and_generate(self, event_id="event-1"):
        status, saved = self.post("/api/event/save",
                                  {"event": self.event_doc(event_id)})
        self.assertEqual(status, 200, saved)
        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": event_id})
        self.assertEqual(status, 200, generated)
        return generated["event"]

    def wait_script(self, job_id):
        def poll():
            status, data = self.get(f"/api/overlay/job/{job_id}/script")
            if status == 200 and data.get("ready"):
                return data["script"]
            return None

        return wait_for(poll, message="render script")

    def render_race_overlay(self, ref_id="race-1"):
        status, started = self.post("/api/overlay/render", {
            "scope": "race", "ref_id": ref_id})
        self.assertEqual(status, 200, started)
        job_id = started["job"]["id"]
        script = self.wait_script(job_id)
        status, data = self.post_raw(
            f"/api/overlay/job/{job_id}/video",
            b"\x00\x00\x00\x01" + b"v" * 80)
        self.assertEqual(status, 200, data)
        status, data = self.post(f"/api/overlay/job/{job_id}/finalize",
                                 {"frames": script["total_frames"]})
        self.assertEqual(status, 200, data)
        wait_for(lambda: self.ctx.overlay.job(job_id).state == "ready",
                 message="render ready")
        return self.ctx.overlay.job(job_id)


# ---------------------------------------------------------------------------
# Overlay HTTP API
# ---------------------------------------------------------------------------
class OverlayApiTests(HttpStoreBase):
    def test_config_settings_validation_and_sse_channel(self):
        status, data = self.get("/api/overlay/config")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        config = data["config"]
        self.assertEqual(config["settings"], overlay_settings(None))
        self.assertEqual(config["defaults"],
                         {**DEFAULT_OVERLAY, "columns": dict(DEFAULT_COLUMNS)})
        self.assertEqual([item["id"] for item in config["presets"]],
                         ["broadcast", "minimal", "motorsport"])
        for item in config["presets"]:
            self.assertTrue(item["label"])
            self.assertTrue(item["description"])
        self.assertEqual(config["columns"], list(COLUMN_KEYS))
        self.assertEqual(config["fonts"], list(FONT_CHOICES))
        self.assertEqual(config["language"], "id")
        self.assertEqual(config["output"], {
            "width": 1920, "height": 1080, "fps": 30,
            "container": "mp4", "video": "h264", "audio": "aac",
            "background": "#00b140"})
        self.assertEqual(set(data["encoder"]),
                         {"available", "name", "source"})

        bus_q = self.ctx.bus.subscribe()
        live_q = self.ctx.live_bus.subscribe()
        self.addCleanup(self.ctx.bus.unsubscribe, bus_q)
        self.addCleanup(self.ctx.live_bus.unsubscribe, live_q)

        custom = {
            "preset": "minimal", "panel_color": "#112233",
            "accent_color": "#AABBCC", "rows": 6,
            "columns": {"total": True, "status": False},
            "branding_text": "Club ABC", "font": "mono",
            "panel_opacity": 0.5, "radius": 10, "header": False,
            "show_branding": False,
        }
        status, saved = self.post("/api/overlay/config", {"overlay": custom})
        self.assertEqual(status, 200, saved)
        expected = overlay_settings(custom)
        self.assertEqual(saved["config"]["settings"], expected)
        self.assertEqual(saved["config"]["settings"]["accent_color"], "#aabbcc")
        self.assertEqual(self.cfg.overlay, expected)
        self.assertEqual(
            json.loads(Config.path().read_text(encoding="utf-8"))["overlay"],
            expected)
        events = drain_queue(live_q)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "overlay_config")
        self.assertEqual(events[0]["config"], saved["config"])
        self.assertEqual(drain_queue(bus_q), [])

        # A raw settings object (without the "overlay" wrapper) is accepted;
        # omitted fields fall back to defaults.
        status, raw = self.post("/api/overlay/config", {
            "preset": "motorsport", "branding_text": "Team X"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(raw["config"]["settings"]["preset"], "motorsport")
        self.assertEqual(raw["config"]["settings"]["branding_text"], "Team X")
        self.assertEqual(raw["config"]["settings"]["panel_color"],
                         DEFAULT_OVERLAY["panel_color"])
        self.assertEqual(self.cfg.overlay, raw["config"]["settings"])
        events = drain_queue(live_q)
        self.assertEqual([ev["kind"] for ev in events], ["overlay_config"])
        self.assertEqual(events[0]["config"], raw["config"])
        self.assertEqual(drain_queue(bus_q), [])

        # /api/settings updates overlay, language and sound together.
        status, result = self.post("/api/settings", {
            "overlay": {"preset": "broadcast", "accent_color": "#ABCDEF"},
            "ui_language": "en", "announce_finish": False,
            "tts_rate": 0.85, "announce_best_lap_mode": "immediate",
            "announce_remaining_scope": "all",
        })
        self.assertEqual(status, 200, result)
        self.assertTrue(result["ok"])
        self.assertIs(result["restarting_decoder"], False)
        self.assertIsInstance(result["state"], dict)
        self.assertEqual(self.cfg.ui_language, "en")
        self.assertEqual(self.cfg.overlay, overlay_settings({
            "preset": "broadcast", "accent_color": "#ABCDEF"}))
        self.assertIs(self.cfg.announce_finish, False)
        self.assertEqual(self.cfg.tts_rate, 0.85)
        self.assertEqual(self.cfg.announce_best_lap_mode, "immediate")
        self.assertEqual(self.cfg.announce_remaining_scope, "all")
        reloaded = Config.load()
        self.assertEqual(reloaded.ui_language, "en")
        self.assertEqual(reloaded.overlay, self.cfg.overlay)
        events = drain_queue(live_q)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["kind"], "overlay_config")
        self.assertEqual(events[0]["config"]["language"], "en")
        self.assertEqual(events[0]["config"]["settings"], self.cfg.overlay)
        self.assertEqual(drain_queue(bus_q), [])

        status, data = self.get("/api/overlay/config")
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["language"], "en")
        self.assertEqual(data["config"]["settings"]["accent_color"], "#abcdef")

        invalid_cases = [
            ({"overlay": {"preset": "neon"}}, "unknown overlay preset"),
            ({"overlay": {"font": "comic"}}, "unknown overlay font"),
            ({"overlay": {"panel_color": "red"}},
             "panel_color must be a #rrggbb hex color"),
            ({"overlay": {"rows": 99}}, "rows is outside the allowed range"),
            ({"overlay": {"rows": 2}}, "rows is outside the allowed range"),
            ({"overlay": {"header": "yes"}}, "header must be true/false"),
            ({"overlay": {"columns": []}}, "columns must be an object"),
            ({"overlay": {"columns": {"status": "ya"}}},
             "columns.status must be true/false"),
            ({"overlay": {"branding_text": "x" * 25}},
             "branding_text must be at most 24 characters"),
        ]
        for body, message in invalid_cases:
            status, rejected = self.post("/api/overlay/config", body)
            self.assertEqual(status, 400, (body, rejected))
            self.assertFalse(rejected["ok"])
            self.assertEqual(rejected["error"], message, body)
        self.assertEqual(self.cfg.overlay, overlay_settings({
            "preset": "broadcast", "accent_color": "#ABCDEF"}))
        self.assertEqual(
            json.loads(Config.path().read_text(encoding="utf-8"))["overlay"],
            self.cfg.overlay)
        self.assertEqual(drain_queue(live_q), [])

        status, rejected = self.post("/api/settings", {"overlay": {"rows": 2}})
        self.assertEqual(status, 400, rejected)
        self.assertEqual(rejected["error"], "rows is outside the allowed range")
        self.assertEqual(self.cfg.overlay, overlay_settings({
            "preset": "broadcast", "accent_color": "#ABCDEF"}))
        self.assertEqual(drain_queue(live_q), [])

        # Indonesian error text when the UI language is Indonesian.
        self.cfg.ui_language = "id"
        status, rejected = self.post("/api/overlay/config",
                                     {"preset": "neon"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "preset overlay tidak dikenal")
        status, rejected = self.post("/api/overlay/config", {"rows": 99})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "rows di luar batas yang diizinkan")
        self.assertEqual(drain_queue(live_q), [])
        self.assertEqual(drain_queue(bus_q), [])

    def test_target_validation_and_old_session_errors(self):
        self.save_race_row("race-old", "Old Race")
        event = self.save_event_and_generate()
        stage_id = event["stages"][0]["id"]

        status, data = self.get("/api/overlay/status?scope=bogus&ref_id=x")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "scope overlay tidak dikenal")
        status, data = self.get("/api/overlay/status?scope=race")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "id sesi wajib diisi")
        status, data = self.get(
            "/api/overlay/status?scope=event_stage&ref_id=event-1")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "id Event dan id sesi wajib diisi")
        status, data = self.get("/api/overlay/status?scope=race&ref_id=missing")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Sesi tidak ditemukan")
        status, data = self.get(
            "/api/overlay/status?scope=event_stage&ref_id=missing&stage_id=s1")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Event tidak ditemukan")
        status, data = self.get(
            "/api/overlay/status?scope=event_stage&ref_id=event-1&stage_id=nope")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Sesi tidak ditemukan")
        status, data = self.post("/api/overlay/render",
                                 {"scope": "bogus", "ref_id": "x"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "scope overlay tidak dikenal")
        status, data = self.post("/api/overlay/render",
                                 {"scope": "race", "ref_id": "missing"})
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Sesi tidak ditemukan")

        # Unsaved Event stage is rejected by status/render/video with 409.
        for method, path, body in (
            ("GET", self.overlay_path("/api/overlay/status", "event_stage",
                                      "event-1", stage_id), None),
            ("GET", self.overlay_path("/api/overlay/video", "event_stage",
                                      "event-1", stage_id), None),
            ("POST", "/api/overlay/render",
             {"scope": "event_stage", "ref_id": "event-1",
              "stage_id": stage_id}),
        ):
            if method == "GET":
                status, data = self.get(path)
            else:
                status, data = self.post(path, body)
            self.assertEqual(status, 409, (path, data))
            self.assertEqual(data["error"], "Simpan hasil sesi terlebih dahulu")

        # Saved race without a timeline: status explains, render refuses.
        self.use_fake_ffmpeg()
        status, data = self.get("/api/overlay/status?scope=race&ref_id=race-old")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["available"])
        self.assertFalse(data["can_render"])
        self.assertIsNone(data["timeline"])
        self.assertEqual(data["reason"], TL_TIMELINE_MSG)
        status, data = self.post("/api/overlay/render",
                                 {"scope": "race", "ref_id": "race-old"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], TL_TIMELINE_MSG)
        status, data = self.get("/api/overlay/video?scope=race&ref_id=race-old")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Video overlay belum dibuat")

        # Timeline present but no encoder: status reason and render refusal.
        self.save_timeline(ref_id="race-old")
        missing = str(Path(self.temp.name) / "no-such-ffmpeg")
        with patch.dict(os.environ, {"YURLAPS_FFMPEG": missing}):
            self.cfg.ui_language = "en"
            status, data = self.get(
                "/api/overlay/status?scope=race&ref_id=race-old")
            self.assertEqual(status, 200, data)
            self.assertTrue(data["available"])
            self.assertFalse(data["can_render"])
            self.assertEqual(data["encoder"], {
                "available": False, "name": "", "source": "missing"})
            self.assertEqual(data["reason"], FFMPEG_EN)
            status, data = self.post("/api/overlay/render",
                                     {"scope": "race", "ref_id": "race-old"})
            self.assertEqual(status, 409)
            self.assertEqual(data["error"], FFMPEG_EN)
        self.cfg.ui_language = "id"

        # English translations for target errors and missing timeline reason.
        self.save_race_row("race-no-timeline", "No Timeline")
        self.cfg.ui_language = "en"
        status, data = self.get(
            "/api/overlay/status?scope=race&ref_id=race-no-timeline")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["reason"], TL_TIMELINE_EN)
        status, data = self.post("/api/overlay/render",
                                 {"scope": "race", "ref_id": "race-no-timeline"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], TL_TIMELINE_EN)
        status, data = self.get("/api/overlay/status?scope=bogus&ref_id=x")
        self.assertEqual((status, data["error"]),
                         (400, "unknown overlay scope"))
        status, data = self.get(self.overlay_path(
            "/api/overlay/status", "event_stage", "event-1", stage_id))
        self.assertEqual((status, data["error"]),
                         (409, "Save the session result first"))
        status, data = self.get(
            "/api/overlay/status?scope=race&ref_id=missing")
        self.assertEqual((status, data["error"]), (404, "Session not found"))
        status, data = self.get(self.overlay_path(
            "/api/overlay/status", "event_stage", "missing", "s1"))
        self.assertEqual((status, data["error"]), (404, "Event not found"))
        status, data = self.get("/api/overlay/video?scope=race&ref_id=race-old")
        self.assertEqual((status, data["error"]),
                         (404, "Overlay video has not been created yet"))
        self.cfg.ui_language = "id"

        # With a fake encoder and an existing timeline the status is ready.
        status, data = self.get("/api/overlay/status?scope=race&ref_id=race-old")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["can_render"])
        self.assertIsNone(data["reason"])

    def test_render_flow_script_progress_chunks_download_and_errors(self):
        self.save_race_row("race-1", "Saved Race")
        payload = self.save_timeline(ref_id="race-1", duration_ms=2000)
        ffmpeg = self.use_fake_ffmpeg()
        self.patch_audio(lambda timeline, sound, work_dir:
                         write_fake_audio(work_dir, 200, warnings=[]))
        self.patch_encode(content=b"MP4DATA" * 100)

        status, started = self.post("/api/overlay/render", {
            "scope": "race", "ref_id": "race-1"})
        self.assertEqual(status, 200, started)
        self.assertTrue(started["ok"])
        job_id = started["job"]["id"]
        self.assertEqual(started["job"]["scope"], "race")
        self.assertEqual(started["job"]["ref_id"], "race-1")
        self.assertEqual(started["job"]["stage_id"], "")
        self.assertFalse(started["job"]["done"])

        status, duplicate = self.post("/api/overlay/render", {
            "scope": "race", "ref_id": "race-1"})
        self.assertEqual(status, 409, duplicate)
        self.assertEqual(duplicate["error"],
                         "Render overlay untuk sesi ini masih berjalan")

        script = self.wait_script(job_id)
        self.assertEqual(script["job_id"], job_id)
        self.assertEqual(script["fps"], 30)
        self.assertEqual(script["width"], 1920)
        self.assertEqual(script["height"], 1080)
        self.assertEqual(script["duration_ms"], 2000)
        self.assertEqual(script["total_frames"], 60)
        self.assertTrue(script["has_audio"])
        self.assertEqual(script["tts_cues"], 1)
        self.assertEqual(script["language"], "id")
        self.assertEqual(script["settings"], overlay_settings(None))
        self.assertEqual(script["timeline"]["kind"], "quick")
        self.assertEqual(script["timeline"]["cfg"], payload["cfg"])
        self.assertEqual(script["timeline"]["meta"], payload["meta"])
        self.assertEqual(script["timeline"]["frames"], payload["frames"])

        status, current = self.get(
            "/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 200, current)
        self.assertTrue(current["available"])
        self.assertTrue(current["can_render"])
        self.assertIsNone(current["video"])
        self.assertEqual(current["job"],
                         self.ctx.overlay.job(job_id).public())
        self.assertEqual(current["job"]["id"], job_id)
        self.assertFalse(current["job"]["done"])

        status, data = self.post(f"/api/overlay/job/{job_id}/progress",
                                 {"frame": 30, "total": 60})
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True, "state": "rendering",
                                "progress": 52})
        status, data = self.post(f"/api/overlay/job/{job_id}/progress",
                                 {"frame": 60, "total": 60})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["progress"], 90)
        status, current = self.get(
            "/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(current["job"]["progress"], 90)
        self.assertEqual(current["job"]["frames"], 60)

        chunk_path = f"/api/overlay/job/{job_id}/video"
        status, data = self.post_raw(chunk_path, b"")
        self.assertEqual(status, 400, data)
        self.assertEqual(data["error"], "Chunk video tidak valid")
        with patch("app.webapp.OVERLAY_CHUNK_LIMIT", 8):
            status, data = self.post_raw(chunk_path, b"123456789")
        self.assertEqual(status, 400, data)
        self.assertEqual(data["error"], "Chunk video tidak valid")

        first = b"\x00\x00\x00\x01" + b"a" * 66
        second = b"\x00\x00\x00\x01" + b"b" * 26
        self.assertEqual((len(first), len(second)), (70, 30))
        status, data = self.post_raw(chunk_path, first)
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True, "bytes": 70})
        status, data = self.post_raw(chunk_path, second)
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True, "bytes": 100})

        status, data = self.post(f"/api/overlay/job/{job_id}/finalize",
                                 {"frames": 60})
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True})
        wait_for(lambda: self.ctx.overlay.job(job_id).state == "ready",
                 message="render ready")

        self.assertEqual(len(self.encode_calls), 1)
        call = self.encode_calls[0]
        self.assertEqual(call["ffmpeg"], str(ffmpeg))
        self.assertEqual(call["video_bytes"], first + second)
        self.assertIsNotNone(call["audio_path"])
        self.assertEqual(call["audio_path"].name, "audio.wav")
        content = b"MP4DATA" * 100
        self.assertEqual(self.audio_calls[0]["sound"],
                         sound_snapshot(self.cfg))
        self.assertEqual(self.audio_calls[0]["timeline"]["duration_ms"], 2000)

        status, final = self.get(
            "/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 200, final)
        self.assertIsNone(final["job"])
        video = final["video"]
        self.assertIsNotNone(video)
        self.assertEqual(video["url"],
                         "/api/overlay/video?scope=race&ref_id=race-1")
        self.assertEqual(video["size_bytes"], len(content))
        self.assertEqual(video["duration_ms"], 2000)
        self.assertTrue(video["has_audio"])
        self.assertEqual(video["frames"], 60)
        self.assertEqual(video["warnings"], [])
        self.assertNotIn("settings", video)
        record = self.store.overlay_video("race", "race-1", "")
        self.assertEqual(video["file_name"], record["file_name"])
        self.assertEqual(record["settings"], overlay_settings(None))
        saved_file = overlay_mod.overlay_dir() / record["file_name"]
        self.assertTrue(saved_file.is_file())
        self.assertEqual(saved_file.read_bytes(), content)

        status, body, headers = self.raw_request("GET", video["url"])
        self.assertEqual(status, 200)
        self.assertEqual(body, content)
        self.assertTrue(headers.get("Content-Type", "").startswith("video/mp4"))
        self.assertEqual(headers.get("Content-Disposition"),
                         f'attachment; filename="{record["file_name"]}"')

        # Completed jobs reject further chunks; some messages in English.
        self.cfg.ui_language = "en"
        status, data = self.post_raw(chunk_path, b"late")
        self.assertEqual(status, 409, data)
        self.assertEqual(data["error"], "Render job is not accepting video")
        status, data = self.get("/api/overlay/job/missing/script")
        self.assertEqual(status, 404, data)
        self.assertEqual(data["error"], "Render job not found")
        self.cfg.ui_language = "id"

        status, data = self.get("/api/overlay/job/missing/script")
        self.assertEqual((status, data["error"]),
                         (404, "Job render tidak ditemukan"))
        for action in ("progress", "finalize", "fail"):
            status, data = self.post(f"/api/overlay/job/missing/{action}",
                                     {"frame": 1, "total": 2, "error": "x"})
            self.assertEqual((status, data["error"]),
                             (404, "Job render tidak ditemukan"), action)
        status, data = self.post_raw("/api/overlay/job/missing/video", b"abc")
        self.assertEqual((status, data["error"]),
                         (409, "Job render tidak ditemukan"))

    def test_rerender_after_config_and_sound_change_replaces_old_file(self):
        self.save_race_row("race-1", "Saved Race")
        self.save_timeline(ref_id="race-1", duration_ms=2000)
        self.use_fake_ffmpeg()
        self.patch_audio(lambda timeline, sound, work_dir:
                         write_fake_audio(work_dir, 200, warnings=[]))
        self.patch_encode(content=b"FIRST" * 120)  # 600 bytes

        first_job = self.render_race_overlay("race-1")
        self.assertEqual(first_job.script["settings"], overlay_settings(None))
        self.assertEqual(first_job.script["language"], "id")
        old_record = self.store.overlay_video("race", "race-1", "")
        old_path = overlay_mod.overlay_dir() / old_record["file_name"]
        self.assertTrue(old_path.is_file())
        self.assertEqual(old_record["settings"], overlay_settings(None))

        new_overlay = {"preset": "minimal", "branding_text": "Club Baru",
                       "accent_color": "#123456"}
        status, saved = self.post("/api/overlay/config",
                                  {"overlay": new_overlay})
        self.assertEqual(status, 200, saved)
        status, saved = self.post("/api/settings", {
            "ui_language": "en", "tts_rate": 0.85,
            "announce_best_lap_mode": "immediate",
            "announce_finish": False,
            "announce_remaining_scope": "all",
            "announce_position_mode": "changed",
        })
        self.assertEqual(status, 200, saved)

        self.encode_calls.clear()
        self.audio_calls.clear()
        second_job = self.render_race_overlay("race-1")
        expected_settings = overlay_settings(new_overlay)
        self.assertEqual(second_job.script["settings"], expected_settings)
        self.assertEqual(second_job.script["language"], "en")
        self.assertEqual(len(self.encode_calls), 1)
        new_record = self.store.overlay_video("race", "race-1", "")
        self.assertNotEqual(new_record["file_name"], old_record["file_name"])
        new_path = overlay_mod.overlay_dir() / new_record["file_name"]
        self.assertTrue(new_path.is_file())
        self.assertFalse(old_path.exists())
        self.assertEqual(new_record["settings"], expected_settings)
        self.assertEqual(self.audio_calls[0]["sound"]["tts_rate"], 0.85)
        self.assertIs(self.audio_calls[0]["sound"]["announce_finish"], False)
        self.assertEqual(
            self.audio_calls[0]["sound"]["announce_best_lap_mode"], "immediate")
        self.assertEqual(
            self.audio_calls[0]["sound"]["announce_remaining_scope"], "all")
        self.assertEqual(
            self.audio_calls[0]["sound"]["announce_position_mode"], "changed")
        status, data = self.get("/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["video"]["file_name"], new_record["file_name"])

    def test_fail_endpoint_and_finalize_without_chunks(self):
        self.save_race_row("race-1", "Race One")
        self.save_race_row("race-2", "Race Two")
        self.save_timeline(ref_id="race-1", duration_ms=1000)
        self.save_timeline(ref_id="race-2", duration_ms=1000)
        self.use_fake_ffmpeg()
        self.patch_audio(lambda timeline, sound, work_dir: (None, [], []))
        self.patch_encode()

        status, started = self.post("/api/overlay/render", {
            "scope": "race", "ref_id": "race-1"})
        self.assertEqual(status, 200, started)
        first_id = started["job"]["id"]
        self.wait_script(first_id)
        status, data = self.post(f"/api/overlay/job/{first_id}/fail", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True})
        job = self.ctx.overlay.job(first_id)
        wait_for(lambda: job._done.is_set() and job.state == "error",
                 message="failed job")
        self.assertEqual(job.error, "Render gagal")
        self.assertIsNone(job.result)
        time.sleep(0.05)
        self.assertEqual(job.state, "error")
        status, current = self.get("/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 200, current)
        self.assertIsNone(current["job"])
        self.assertIsNone(current["video"])
        self.assertIsNone(self.store.overlay_video("race", "race-1", ""))
        self.assertIsNone(self.ctx.overlay.active_for("race", "race-1"))
        self.assertEqual(self.encode_calls, [])

        status, started = self.post("/api/overlay/render", {
            "scope": "race", "ref_id": "race-2"})
        self.assertEqual(status, 200, started)
        second_id = started["job"]["id"]
        self.wait_script(second_id)
        status, data = self.post(f"/api/overlay/job/{second_id}/finalize",
                                 {"frames": 30})
        self.assertEqual(status, 200, data)
        job2 = self.ctx.overlay.job(second_id)
        wait_for(lambda: job2.state == "error" and job2._done.is_set(),
                 message="missing stream error")
        self.assertEqual(job2.error,
                         "Encoder tidak menerima stream video dari renderer.")
        time.sleep(0.05)
        self.assertEqual(self.encode_calls, [])
        self.assertIsNone(self.store.overlay_video("race", "race-2", ""))
        self.assertIsNone(self.ctx.overlay.active_for("race", "race-2"))

    def test_delete_race_api_purges_timeline_video_and_file(self):
        self.save_race_row("race-1", "Saved Race")
        self.save_timeline(ref_id="race-1", duration_ms=1000)
        self.use_fake_ffmpeg()
        self.patch_audio(lambda timeline, sound, work_dir:
                         write_fake_audio(work_dir, 200, warnings=[]))
        self.patch_encode()
        self.render_race_overlay("race-1")
        record = self.store.overlay_video("race", "race-1", "")
        path = overlay_mod.overlay_dir() / record["file_name"]
        self.assertTrue(path.is_file())

        status, data = self.post("/api/races/delete", {"id": "race-1"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data, {"ok": True, "deleted": "race-1"})
        self.assertIsNone(self.store.timeline("race", "race-1", ""))
        self.assertIsNone(self.store.overlay_video("race", "race-1", ""))
        self.assertFalse(path.exists())
        status, data = self.get("/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Sesi tidak ditemukan")
        self.cfg.ui_language = "en"
        status, data = self.get("/api/overlay/status?scope=race&ref_id=race-1")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Session not found")
        status, data = self.post("/api/races/delete", {"id": "race-1"})
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Session not found")
        self.cfg.ui_language = "id"
        status, data = self.post("/api/races/delete", {})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "id sesi wajib")

    def test_static_live_overlay_pages_and_assets(self):
        status, body, headers = self.raw_request("GET", "/live")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('id="liveCanvas"', html)
        self.assertIn("live.js", html)
        self.assertTrue(headers.get("Content-Type", "").startswith("text/html"))
        status, body, _ = self.raw_request("GET", "/overlay-render")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('id="ovRenderCanvas"', html)
        self.assertIn("overlay-render.js", html)
        status, body, _ = self.raw_request("GET", "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        for marker in ('data-view="settings"', 'id="view-settings"',
                       'id="qrOverlayAction"', 'id="sesiOverlayAction"',
                       "overlay-client.js", 'id="uiLanguage"'):
            self.assertIn(marker, html)
        self.assertNotIn('data-view="sound"', html)
        markers = {
            "live.js": ["EventSource", "/api/events", "/api/live/state"],
            "overlay-render.js": ["VideoEncoder", "/api/overlay/job/"],
            "overlay-canvas.js": ["YurLapsOverlay"],
            "overlay-client.js": ["YurLapsOverlayClient", "/api/overlay/status",
                                  "/api/overlay/render"],
        }
        for name, needles in markers.items():
            status, body, headers = self.raw_request("GET", f"/static/{name}")
            self.assertEqual(status, 200, name)
            text = body.decode("utf-8")
            for needle in needles:
                self.assertIn(needle, text, (name, needle))
            ctype = headers.get("Content-Type", "")
            self.assertIn("javascript", ctype, (name, ctype))


# ---------------------------------------------------------------------------
# Live payload + timeline capture + Event stage flow over HTTP
# ---------------------------------------------------------------------------
class LiveTimelineApiTests(HttpStoreBase):
    def _live(self):
        status, data = self.get("/api/live/state")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        return data["mode"], data["payload"]

    def test_quick_race_http_flow_records_timeline_and_overlay_status(self):
        mode, payload = self._live()
        self.assertEqual(mode, "practice")
        self.assertEqual(payload["name"], "Practice")
        self.assertIsNone(payload["countdown_value"])

        status, data = self.post("/api/race/track", {"track_id": "track-1"})
        self.assertEqual(status, 200, data)
        status, data = self.post("/api/race/cfg", {
            "name": "Quick Race Test", "target": "laps", "value": 2,
            "start_mode": "grid", "cd": 5, "random_go": False})
        self.assertEqual(status, 200, data)
        status, data = self.post("/api/race/peserta", {"peserta": [
            {"member_id": "member-a", "transponder": 11},
            {"member_id": "member-b", "transponder": 22},
        ]})
        self.assertEqual(status, 200, data)

        status, data = self.post("/api/race/start", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["race"]["status"], "countdown")
        mode, payload = self._live()
        self.assertEqual(mode, "quick")
        self.assertEqual(payload["status"], "countdown")
        self.assertEqual(payload["name"], "Quick Race Test")
        self.assertIsInstance(payload["countdown_value"], int)
        self.assertTrue(1 <= payload["countdown_value"] <= 5)
        self.assertGreater(payload["countdown_remaining_ms"], 0)
        self.assertIsNone(payload["event"])

        self.ctx.race._go_due = 0
        status, data = self.post("/api/race/go", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["race"]["status"], "live")
        mode, payload = self._live()
        self.assertEqual((mode, payload["status"]), ("quick", "live"))
        self.assertIsNone(payload["countdown_value"])

        for transponder, timestamp in ((11, 11000), (11, 21234),
                                      (22, 13000), (22, 22500)):
            self.engine.on_event({"kind": "passing",
                                  "transponder_id": transponder,
                                  "decoder_timecode": timestamp})
        mode, payload = self._live()
        self.assertEqual((mode, payload["status"]), ("quick", "live"))
        rows = {row["name"]: row for row in payload["rows"]}
        self.assertEqual(set(rows), {"Alpha", "Beta"})
        for row in payload["rows"]:
            self.assertEqual(set(row), {
                "key", "pos", "name", "laps", "total_ms", "best_ms",
                "last_lap_ms", "gap_ms", "gap_laps", "status"})
            # Row identity is an opaque hash, never the raw private uid.
            self.assertRegex(row["key"], r"^[0-9a-f]{16}$")
        self.assertEqual(rows["Alpha"]["laps"], 1)
        self.assertEqual(rows["Alpha"]["best_ms"], 10234)
        self.assertEqual(rows["Alpha"]["last_lap_ms"], 10234)
        self.assertEqual(rows["Beta"]["laps"], 1)
        self.assertEqual(rows["Beta"]["best_ms"], 9500)
        self.assertEqual(rows["Beta"]["last_lap_ms"], 9500)

        status, data = self.post("/api/race/finish",
                                 {"alasan": "Selesai tes"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["race"]["status"], "done")
        mode, payload = self._live()
        self.assertEqual(mode, "quick")
        self.assertEqual(payload["status"], "done")
        self.assertIsNone(payload["countdown_value"])

        status, saved = self.post("/api/race/save",
                                  {"nama": "Saved Quick Test"})
        self.assertEqual(status, 200, saved)
        info = saved["tersimpan"]
        self.assertEqual(info["nama"], "Saved Quick Test")
        self.assertEqual(info["pembalap"], 2)
        self.assertIn("ringkasan", saved)
        race_id = info["id"]

        timeline = self.store.timeline("race", race_id, "")
        self.assertIsNotNone(timeline)
        self.assertEqual(timeline["kind"], "quick")
        self.assertEqual(timeline["cfg"]["name"], "Quick Race Test")
        self.assertEqual(timeline["meta"]["name"], "Quick Race Test")
        self.assertEqual(timeline["meta"]["track"], "Test Track")
        frames = timeline["frames"]
        self.assertGreaterEqual(len(frames), 2)
        times = [frame["t"] for frame in frames]
        self.assertEqual(times, sorted(times))
        self.assertEqual(frames[0]["status"], "countdown")
        self.assertEqual(frames[-1]["status"], "done")
        self.assertEqual({row["name"] for row in frames[-1]["rows"]},
                         {"Alpha", "Beta"})
        kinds = {item["event"]["kind"] for item in timeline["events"]}
        self.assertTrue({"countdown", "go", "finish"} <= kinds, kinds)
        self.assertGreaterEqual(timeline["duration_ms"], HOLD_AFTER_FINISH_MS)
        self.assertIsInstance(timeline["ended_at"], float)

        self.use_fake_ffmpeg()
        status, overlay = self.get(
            f"/api/overlay/status?scope=race&ref_id={race_id}")
        self.assertEqual(status, 200, overlay)
        self.assertTrue(overlay["available"])
        self.assertTrue(overlay["can_render"])
        self.assertIsNone(overlay["video"])
        self.assertEqual(overlay["timeline"]["kind"], "quick")
        self.assertEqual(overlay["timeline"]["frames"], len(frames))
        self.assertEqual(overlay["timeline"]["events"],
                         len(timeline["events"]))
        self.assertEqual(overlay["timeline"]["duration_ms"],
                         timeline["duration_ms"])
        self.assertEqual(overlay["timeline"]["started_at"],
                         timeline["started_at"])
        self.assertEqual(overlay["timeline"]["meta"], timeline["meta"])

        # Reset clears the live race but keeps saved timeline/overlay data.
        status, data = self.post("/api/race/reset", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["race"]["status"], "idle")
        status, still = self.get(
            f"/api/overlay/status?scope=race&ref_id={race_id}")
        self.assertEqual(status, 200, still)
        self.assertTrue(still["available"])
        self.assertEqual(still["timeline"], overlay["timeline"])

        status, deleted = self.post("/api/races/delete", {"id": race_id})
        self.assertEqual(status, 200, deleted)
        self.assertTrue(deleted["ok"])
        self.assertIsNone(self.store.timeline("race", race_id, ""))
        self.assertEqual(self.store.races(), [])
        status, gone = self.get(
            f"/api/overlay/status?scope=race&ref_id={race_id}")
        self.assertEqual(status, 404)
        self.assertEqual(gone["error"], "Sesi tidak ditemukan")

    def test_sse_stream_sends_hello_live_state_and_bridges_both_buses(self):
        from app.overlay import overlay_config_payload
        url = f"http://127.0.0.1:{self.server.server_port}/api/events"
        response = urlopen(url, timeout=8)
        self.assertEqual(response.status, 200)
        self.assertTrue(response.headers.get("Content-Type", "").startswith(
            "text/event-stream"))
        items = queue_mod.Queue()
        stop = threading.Event()

        def reader():
            try:
                while not stop.is_set():
                    raw = response.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        items.put(json.loads(line[5:].strip()))
                    except ValueError:
                        continue
            except Exception:
                pass

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()

        def receive(predicate, label):
            deadline = time.time() + 5
            seen = []
            while time.time() < deadline:
                try:
                    item = items.get(timeout=0.2)
                except queue_mod.Empty:
                    continue
                seen.append(item)
                if predicate(item):
                    return item
            self.fail(f"timed out waiting for {label}; saw {seen[:8]}")

        hello = receive(lambda e: e.get("kind") == "hello", "hello")
        self.assertIsInstance(hello.get("state"), dict)
        initial = receive(lambda e: e.get("kind") == "live_state",
                          "initial live_state")
        self.assertEqual(initial["mode"], "practice")
        self.assertEqual(initial["payload"]["name"], "Practice")
        self.assertIsNone(initial["payload"]["countdown_value"])

        self.cfg.track_name = "Sirkuit Live"
        self.ctx._publish_live_state(force=True)
        updated = receive(
            lambda e: e.get("kind") == "live_state"
            and (e.get("payload") or {}).get("track", {}).get("name")
            == "Sirkuit Live", "live state with new track")
        self.assertEqual(updated["mode"], "practice")
        self.assertEqual(updated["payload"]["name"], "Practice")

        config = overlay_config_payload(self.cfg)
        self.ctx.live_bus.publish({"kind": "overlay_config", "at": time.time(),
                                   "config": config})
        cfg_event = receive(lambda e: e.get("kind") == "overlay_config",
                            "overlay_config")
        self.assertEqual(cfg_event["config"], config)
        self.assertEqual(cfg_event["config"]["language"], "id")

        self.ctx.bus.publish({"kind": "sse_probe", "at": time.time(),
                              "value": 42})
        probe = receive(lambda e: e.get("kind") == "sse_probe", "sse_probe")
        self.assertEqual(probe["value"], 42)

        stop.set()
        response.close()
        # Provoke a write failure on the server handler so it unsubscribes
        # and finishes instead of waiting for the next 15s keepalive ping.
        for index in range(3):
            self.ctx.bus.publish({"kind": "disconnect_probe", "n": index})
            time.sleep(0.05)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())

    def test_event_flow_saves_stage_timeline_and_renders_mp4(self):
        event = self.save_event_and_generate()
        stage_id = event["stages"][0]["id"]
        status, data = self.post("/api/event/activate", {
            "event_id": "event-1", "stage_id": stage_id})
        self.assertEqual(status, 200, data)
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        self.assertEqual(started["race"]["status"], "countdown")
        self.assertEqual(started["event"]["stages"][0]["status"], "live")
        mode, payload = self._live()
        self.assertEqual(mode, "event")
        self.assertEqual(payload["status"], "countdown")
        self.assertEqual(payload["name"], "Club Race")
        self.assertEqual(payload["event"]["id"], "event-1")
        self.assertEqual(payload["stage"]["id"], stage_id)

        self.ctx.race._go_due = 0
        status, data = self.post("/api/race/go", {})
        self.assertEqual(status, 200, data)
        for transponder, timestamp in ((11, 11000), (11, 21234),
                                      (22, 13000), (22, 22500)):
            self.engine.on_event({"kind": "passing",
                                  "transponder_id": transponder,
                                  "decoder_timecode": timestamp})
        mode, payload = self._live()
        self.assertEqual((mode, payload["status"]), ("event", "live"))
        self.assertEqual({row["name"] for row in payload["rows"]},
                         {"Alpha", "Beta"})

        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage_id})
        self.assertEqual(status, 200, result)
        self.assertTrue(result["ok"])
        saved_stage = next(item for item in result["event"]["stages"]
                           if item["id"] == stage_id)
        self.assertEqual(saved_stage["status"], "saved")
        self.assertTrue(saved_stage["result_id"])
        self.assertEqual(len(result["result"]["rows"]), 2)
        self.assertEqual(self.store.races(), [])
        self.assertIsNone(self.ctx.active_event)
        self.assertEqual(self.ctx.race.status, "idle")

        timeline = self.store.timeline("event_stage", "event-1", stage_id)
        self.assertIsNotNone(timeline)
        self.assertEqual(timeline["kind"], "event")
        self.assertEqual(timeline["meta"]["event_id"], "event-1")
        self.assertEqual(timeline["meta"]["stage_id"], stage_id)
        self.assertEqual(timeline["meta"]["event_name"], "Club Race")
        self.assertEqual(timeline["meta"]["class_name"], "1/10 Buggy")
        self.assertEqual(timeline["meta"]["track"], "Test Track")
        self.assertEqual(timeline["frames"][-1]["status"], "done")
        kinds = {item["event"]["kind"] for item in timeline["events"]}
        self.assertTrue({"go", "finish"} <= kinds, kinds)
        frame_names = {row["name"]
                       for row in timeline["frames"][-1]["rows"]}
        self.assertEqual(frame_names, {"Alpha", "Beta"})

        self.use_fake_ffmpeg()
        self.patch_audio(lambda timeline, sound, work_dir:
                         write_fake_audio(work_dir, 200, warnings=[]))
        self.patch_encode(content=b"EVENTMP4" * 80)
        status_path = self.overlay_path(
            "/api/overlay/status", "event_stage", "event-1", stage_id)
        status, overlay = self.get(status_path)
        self.assertEqual(status, 200, overlay)
        self.assertTrue(overlay["available"])
        self.assertTrue(overlay["can_render"])
        self.assertEqual(overlay["scope"], "event_stage")
        self.assertEqual(overlay["stage_id"], stage_id)
        self.assertEqual(overlay["timeline"]["kind"], "event")
        self.assertEqual(overlay["timeline"]["meta"]["stage_id"], stage_id)

        status, started_render = self.post("/api/overlay/render", {
            "scope": "event_stage", "ref_id": "event-1",
            "stage_id": stage_id})
        self.assertEqual(status, 200, started_render)
        job_id = started_render["job"]["id"]
        self.assertEqual(started_render["job"]["scope"], "event_stage")
        self.assertEqual(started_render["job"]["stage_id"], stage_id)
        script = self.wait_script(job_id)
        self.assertEqual(script["timeline"]["kind"], "event")
        self.assertEqual(script["language"], "id")
        status, data = self.post_raw(
            f"/api/overlay/job/{job_id}/video",
            b"\x00\x00\x00\x01" + b"e" * 90)
        self.assertEqual(status, 200, data)
        status, data = self.post(
            f"/api/overlay/job/{job_id}/finalize",
            {"frames": script["total_frames"]})
        self.assertEqual(status, 200, data)
        wait_for(lambda: self.ctx.overlay.job(job_id).state == "ready",
                 message="event render ready")
        status, final = self.get(status_path)
        self.assertEqual(status, 200, final)
        video = final["video"]
        self.assertIsNotNone(video)
        self.assertEqual(video["url"],
                         video_url("event_stage", "event-1", stage_id))
        self.assertNotIn("settings", video)
        status, body, headers = self.raw_request("GET", video["url"])
        self.assertEqual(status, 200)
        self.assertEqual(body, b"EVENTMP4" * 80)
        self.assertTrue(headers.get("Content-Type", "").startswith("video/mp4"))

    def test_event_cancel_discards_timeline_and_stage_reports_unsaved(self):
        event = self.save_event_and_generate()
        stage_id = event["stages"][0]["id"]
        status, data = self.post("/api/event/activate", {
            "event_id": "event-1", "stage_id": stage_id})
        self.assertEqual(status, 200, data)
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        self.assertEqual(started["race"]["status"], "countdown")
        self.assertIsNotNone(self.ctx._timeline)

        status, cancelled = self.post("/api/event/cancel", {
            "event_id": "event-1", "stage_id": stage_id})
        self.assertEqual(status, 200, cancelled)
        stage = next(item for item in cancelled["event"]["stages"]
                     if item["id"] == stage_id)
        self.assertEqual(stage["status"], "ready")
        self.assertIsNone(stage["result_id"])
        self.assertIsNone(self.ctx.active_event)
        self.assertEqual(self.ctx.race.status, "idle")
        self.assertIsNone(self.ctx._timeline)
        self.assertIsNone(self.store.timeline("event_stage", "event-1", stage_id))
        self.assertEqual(self.store.races(), [])

        status_path = self.overlay_path(
            "/api/overlay/status", "event_stage", "event-1", stage_id)
        status, data = self.get(status_path)
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], "Simpan hasil sesi terlebih dahulu")
        self.use_fake_ffmpeg()
        status, data = self.post("/api/overlay/render", {
            "scope": "event_stage", "ref_id": "event-1",
            "stage_id": stage_id})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], "Simpan hasil sesi terlebih dahulu")

    def test_saved_event_stage_without_timeline_reports_no_overlay(self):
        from app.events import mark_stage_saved
        event = self.save_event_and_generate()
        stage_id = event["stages"][0]["id"]
        doc = self.store.event("event-1")
        stage = next(item for item in doc["stages"] if item["id"] == stage_id)
        stage["status"] = "review"
        self.store.save_event(doc)
        result = self.store.save_event_stage_result(
            "event-1", stage_id, "c1",
            [{"entry_id": "entry-a", "position": 1, "status": "FIN",
              "best_ms": 10000, "total_ms": 50000, "laps": 5},
             {"entry_id": "entry-b", "position": 2, "status": "FIN",
              "best_ms": 11000, "total_ms": 52000, "laps": 5}],
            track_id="track-1", laps=[])
        doc = self.store.event("event-1")
        mark_stage_saved(doc, stage_id, result_id=str(result.get("id") or ""))
        self.store.save_event(doc)
        self.use_fake_ffmpeg()

        status_path = self.overlay_path(
            "/api/overlay/status", "event_stage", "event-1", stage_id)
        video_path = self.overlay_path(
            "/api/overlay/video", "event_stage", "event-1", stage_id)
        status, data = self.get(status_path)
        self.assertEqual(status, 200, data)
        self.assertFalse(data["available"])
        self.assertIsNone(data["timeline"])
        self.assertIsNone(data["video"])
        self.assertIsNone(data["job"])
        self.assertFalse(data["can_render"])
        self.assertEqual(data["reason"], TL_TIMELINE_MSG)
        self.assertTrue(data["encoder"]["available"])

        status, data = self.post("/api/overlay/render", {
            "scope": "event_stage", "ref_id": "event-1",
            "stage_id": stage_id})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], TL_TIMELINE_MSG)
        status, data = self.get(video_path)
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Video overlay belum dibuat")

        self.cfg.ui_language = "en"
        status, data = self.get(status_path)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["reason"], TL_TIMELINE_EN)
        status, data = self.post("/api/overlay/render", {
            "scope": "event_stage", "ref_id": "event-1",
            "stage_id": stage_id})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"], TL_TIMELINE_EN)
        status, data = self.get(video_path)
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Overlay video has not been created yet")
        self.cfg.ui_language = "id"
