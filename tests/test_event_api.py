"""HTTP contract for the local Event API.

The important invariant here is that an Event stage owns its race session but
archives the result in ``event_stage_result``/``event_lap`` only.  Quick Race
history must stay untouched.
"""
from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.club import ClubStore
from app.config import Config
from app.engine import Engine, Passing
from app.events import default_format
from app.webapp import AppContext, EventBus, make_handler


class EventApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        for member_id, transponder in (("member-a", 11), ("member-b", 22)):
            self.store.save_member({"id": member_id, "name": member_id,
                                    "transponder": [transponder]})
        self.store.save_track({"id": "track-1", "name": "Test Track",
                               "active": True, "loop_width_m": 0.3,
                               "min_lap_ms": 1500})
        self.engine = Engine(Config())
        self.ctx = AppContext(self.engine.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = Request(
            f"http://127.0.0.1:{self.server.server_port}{path}",
            data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    def post(self, path, body=None):
        return self._call("POST", path, body or {})

    def get(self, path):
        return self._call("GET", path)

    def event(self, *, event_id="event-1", format_data=None, min_size=1):
        fmt = format_data or default_format("3q3f")
        if min_size and fmt["phases"][0]["kind"] == "qualifying":
            fmt["phases"][0]["groups"]["min"] = min_size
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
                 "name": "Alpha", "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "member_id": "member-b",
                 "name": "Beta", "transponder": "22", "status": "checked_in"},
            ],
            "format": fmt,
        }

    def save_and_generate(self, event=None):
        event = event or self.event()
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)
        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": event["id"]})
        self.assertEqual(status, 200, generated)
        return generated["event"]

    def activate(self, event_id, stage_id):
        status, activated = self.post("/api/event/activate",
                                      {"event_id": event_id,
                                       "stage_id": stage_id})
        self.assertEqual(status, 200, activated)
        return activated

    def grouped_qualifying_event(self, event_id="event-1"):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        fmt["phases"][0]["groups"].update({
            "mode": "manual", "count": 2, "min": 1, "max": 2,
            "sizing": "fill",
        })
        event = self.event(event_id=event_id, format_data=fmt, min_size=1)
        event["entries"].append({
            "id": "entry-c", "class_id": "c1", "member_id": "member-c",
            "name": "Gamma", "transponder": "33", "status": "checked_in",
        })
        return self.save_and_generate(event)

    @staticmethod
    def grouped_stages(event):
        qa = next(stage for stage in event["stages"]
                  if stage["group"] == "A")
        qb = next(stage for stage in event["stages"]
                  if stage["group"] == "B")
        return qa, qb

    def test_save_list_and_detail(self):
        status, saved = self.post("/api/event/save", {"event": self.event()})
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["event"]["championship_id"], None)
        self.assertEqual(saved["event"]["track"]["local_id"], "track-1")
        self.assertEqual(saved["event"]["track"]["location"]["city"], "Bandung")

        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in listing["events"]], ["event-1"])
        self.assertEqual(listing["events"][0]["entry_count"], 2)

        status, detail = self.get("/api/event?id=event-1")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["event"]["name"], "Club Race")
        self.assertEqual(detail["results"], [])
        self.assertEqual(detail["standings"], [])

    def test_state_exposes_decoder_signal_in_db_not_percent(self):
        self.engine.decoder_status_message(["S", "1000", "-65", "0", "10", "10"])
        self.engine.log_pass(
            Passing(transponder_id=11, rssi=-40, mer=24,
                    decoder_timecode=1000, hit_count=4),
            self.engine.driver(11), "start")
        status, state = self.get("/api/state")
        self.assertEqual(status, 200)
        signal = state["decoder"]["signal"]
        for key in ("rssi_dbfs", "mer_db", "snr_db", "noise_dbfs",
                    "label", "source", "noise"):
            self.assertIn(key, signal)
        self.assertNotIn("gain", signal)
        self.assertNotIn("clip", signal)
        self.assertEqual(signal["mer_db"], 24.0)
        self.assertEqual(signal["rssi_dbfs"], -40.0)
        self.assertEqual(signal["noise_dbfs"], -65.0)
        self.assertEqual(signal["snr_db"], 25.0)
        self.assertEqual(signal["label"], "Sangat baik")
        self.assertEqual(signal["noise"]["label"], "Bersih")
        self.assertNotIn("percent", signal)
        self.assertNotIn("level_percent", signal)
        self.assertNotIn("rssi_percent", signal)
        self.assertEqual(state["decoder"]["status"]["noise_power"], -65.0)
        self.assertEqual(state["decoder"]["gain"], 20.0)
        self.assertNotIn("gain", state["decoder"]["status"])
        self.assertEqual(state["settings"]["decoder_gain"], 20.0)

    def test_decoder_gain_is_configurable_between_0_and_49_db(self):
        status, state = self.get("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["decoder"]["gain"], 20.0)
        self.assertEqual(state["settings"]["decoder_gain"], 20.0)
        for device in state["decoder"].get("devices", []):
            self.assertIn("gain", device)
        status, device = self.get("/api/device")
        self.assertEqual(status, 200)
        self.assertEqual(device["decoder_gain"], 20.0)
        self.assertEqual(device["decoder_args"][:2], ["-g", "20"])
        self.assertEqual(device["decoder_args"].count("-g"), 1)

        # /api/settings accepts decoder_gain and its "gain" alias.
        for body, expected in (({"decoder_gain": 28}, 28.0),
                               ({"gain": 33.5}, 33.5),
                               ({"decoder_gain": 0}, 0.0),
                               ({"decoder_gain": 49}, 49.0)):
            status, saved = self.post("/api/settings", body)
            self.assertEqual(status, 200, (body, saved))
            self.assertTrue(saved["ok"])
            self.assertFalse(saved["restarting_decoder"])
            self.assertEqual(saved["state"]["decoder"]["gain"], expected)
            self.assertEqual(saved["state"]["settings"]["decoder_gain"],
                             expected)
            self.assertEqual(Config.load().decoder_gain, expected)
            status, device = self.get("/api/device")
            self.assertEqual(device["decoder_gain"], expected)
            self.assertEqual(device["decoder_args"][:2],
                             ["-g", "%g" % expected])
            self.assertEqual(device["decoder_args"].count("-g"), 1)

        for body in ({"decoder_gain": 49.1}, {"gain": 50}, {"gain": -0.1},
                     {"decoder_gain": "abc"}, {"decoder_gain": float("nan")}):
            status, rejected = self.post("/api/settings", body)
            self.assertEqual(status, 400, (body, rejected))
            self.assertEqual(Config.load().decoder_gain, 49.0)

        # /api/decoder/gain validates, clamps nothing above 49, and saves.
        for body in ({}, {"gain": "abc"}, {"gain": None}):
            status, rejected = self.post("/api/decoder/gain", body)
            self.assertEqual(status, 400, body)
            self.assertEqual(rejected["error"],
                             "gain harus berupa angka (0–49 dB)")
        for bad in (49.1, 50, 100, -0.1, -5, float("nan"),
                    float("inf")):
            status, rejected = self.post("/api/decoder/gain", {"gain": bad})
            self.assertEqual(status, 400, bad)
            self.assertEqual(rejected["error"], "Gain harus 0–49 dB.")
        self.assertEqual(Config.load().decoder_gain, 49.0)

        status, applied = self.post("/api/decoder/gain", {"gain": 12.5})
        self.assertEqual(status, 200, applied)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["gain"], 12.5)
        self.assertFalse(applied["restarted"])
        self.assertEqual(applied["state"]["decoder"]["gain"], 12.5)
        self.assertIn("Gain disimpan", applied["message"])
        self.assertEqual(Config.load().decoder_gain, 12.5)
        status, applied = self.post("/api/decoder/gain", {"gain": 0})
        self.assertEqual(status, 200, applied)
        self.assertEqual(applied["gain"], 0.0)
        status, device = self.get("/api/device")
        self.assertEqual(device["decoder_args"][:2], ["-g", "0"])

    def test_decoder_gain_restarts_manager_and_updates_device_profile(self):
        class FakeStatus:
            running = True

        class FakeManager:
            def __init__(self, cfg):
                self.cfg = cfg
                self.status = FakeStatus()
                self.calls = []

            def apply_gain(self, gain):
                self.calls.append(gain)
                self.cfg.decoder_gain = gain
                self.cfg.save()
                return gain

        self.cfg = self.ctx.cfg
        self.cfg.manage_decoder = True
        self.cfg.decoder_device_serial = "YD0001"
        self.cfg.decoder_devices = {"YD0001": {"enabled": False,
                                               "gain": 20.0}}
        self.cfg.save()
        manager = FakeManager(self.ctx.cfg)
        self.ctx.decoder_manager = manager
        self.addCleanup(setattr, self.ctx, "decoder_manager", None)

        status, applied = self.post("/api/decoder/gain", {"gain": 35.5})
        self.assertEqual(status, 200, applied)
        self.assertEqual(manager.calls, [35.5])
        self.assertEqual(applied["gain"], 35.5)
        self.assertTrue(applied["restarted"])
        self.assertIn("dijalankan ulang", applied["message"])
        self.assertEqual(applied["state"]["decoder"]["gain"], 35.5)
        stored = Config.load()
        self.assertEqual(stored.decoder_gain, 35.5)
        # Disabling/enabled flag of the profile is preserved.
        self.assertEqual(stored.decoder_devices["YD0001"],
                         {"enabled": False, "gain": 35.5})

        # /api/settings with a running manager requests a restart() and
        # reports the gain in the reason.
        restarts = []
        manager.restart_later = lambda delay, reason="": restarts.append(
            (delay, reason))
        status, saved = self.post("/api/settings", {"decoder_gain": 41})
        self.assertEqual(status, 200, saved)
        self.assertTrue(saved["restarting_decoder"])
        self.assertEqual(restarts, [(1.5, "gain 41 dB")])
        stored = Config.load()
        self.assertEqual(stored.decoder_gain, 41.0)
        self.assertEqual(stored.decoder_devices["YD0001"]["gain"], 41.0)
        self.assertEqual(saved["state"]["decoder"]["gain"], 41.0)

    def test_decoder_select_validates_and_stores_gain(self):
        self.ctx.cfg.manage_decoder = False
        self.ctx.cfg.save()
        devices = [{"serial": "YD0001", "name": "YurLaps Decoder",
                    "selectable": True, "present": True, "source": "decoder"}]
        with patch("app.devices.list_sdr_devices", return_value=devices):
            for body, message in (
                    ({"serial": "YD0001", "enabled": True, "gain": 50},
                     "Gain harus 0–49 dB."),
                    ({"serial": "YD0001", "enabled": True,
                      "decoder_gain": -1}, "Gain harus 0–49 dB."),
                    ({"serial": "YD0001", "enabled": True, "gain": "abc"},
                     "Gain harus berupa angka (0–49 dB)."),
                    ({"serial": "YD0001", "enabled": True, "gain": None},
                     "Gain harus berupa angka (0–49 dB).")):
                status, rejected = self.post("/api/decoder/select", body)
                self.assertEqual(status, 400, (body, rejected))
                self.assertEqual(rejected["error"], message)
            self.assertFalse(Config.load().manage_decoder)

            status, selected = self.post("/api/decoder/select", {
                "serial": "YD0001", "enabled": True, "gain": 28})
            self.assertEqual(status, 200, selected)
            self.assertEqual(selected["gain"], 28.0)
            stored = Config.load()
            self.assertEqual(stored.decoder_gain, 28.0)
            self.assertEqual(stored.decoder_device_serial, "YD0001")
            self.assertEqual(stored.decoder_devices["YD0001"],
                             {"enabled": True, "gain": 28.0})
            self.assertTrue(stored.manage_decoder)
            self.assertEqual(stored.effective_decoder_args()[:4],
                             ["-g", "28", "-d", "YD0001"])

            # decoder_gain alias is accepted; omitting gain preserves the
            # stored per-device profile.
            status, selected = self.post("/api/decoder/select", {
                "serial": "YD0001", "enabled": False})
            self.assertEqual(status, 200, selected)
            stored = Config.load()
            self.assertEqual(stored.decoder_devices["YD0001"],
                             {"enabled": False, "gain": 28.0})
            self.assertEqual(stored.decoder_gain, 28.0)
            self.assertEqual(stored.decoder_device_serial, "")

            status, selected = self.post("/api/decoder/select", {
                "serial": "YD0001", "enabled": True,
                "decoder_gain": 31.5})
            self.assertEqual(status, 200, selected)
            self.assertEqual(selected["gain"], 31.5)
            stored = Config.load()
            self.assertEqual(stored.decoder_devices["YD0001"],
                             {"enabled": True, "gain": 31.5})
            self.assertEqual(stored.decoder_gain, 31.5)
            self.assertTrue(stored.manage_decoder)

            # Enabling without an explicit gain keeps the device's gain.
            status, selected = self.post("/api/decoder/select", {
                "serial": "YD0001", "enabled": True})
            self.assertEqual(status, 200, selected)
            self.assertEqual(selected["gain"], 31.5)

    def test_decoder_gain_and_select_are_locked_during_live_session(self):
        self.ctx.race.status = "live"
        try:
            status, rejected = self.post("/api/decoder/gain", {"gain": 25})
            self.assertEqual(status, 409)
            self.assertIn("Selesaikan sesi", rejected["error"])
            status, rejected = self.post("/api/decoder/select", {
                "serial": "YD0001", "enabled": True, "gain": 25})
            self.assertEqual(status, 409)
            self.assertIn("Selesaikan sesi", rejected["error"])
            for body in ({"decoder_gain": 25}, {"gain": 25}):
                status, rejected = self.post("/api/settings", body)
                self.assertEqual(status, 409)
                self.assertIn("Pengaturan decoder terkunci", rejected["error"])
        finally:
            self.ctx.race.status = "idle"
        self.assertEqual(Config.load().decoder_gain, 20.0)

    def test_decoder_status_publishes_realtime_noise_over_sse(self):
        queue = self.ctx.bus.subscribe()
        self.addCleanup(self.ctx.bus.unsubscribe, queue)
        self.engine.decoder_status_message(
            ["S", "1234", "-71.5", "4.25", "77", "52", "2.5"])
        event = queue.get_nowait()
        self.assertEqual(event["kind"], "decoder_noise")
        self.assertEqual(event["noise_power"], -71.5)
        self.assertEqual(event["dc_offset"], 4.25)
        self.assertEqual(event["frames_received"], 77)
        self.assertEqual(event["frames_processed"], 52)
        self.assertEqual(event["jitter_p95_ms"], 2.5)
        self.assertEqual(event["timecode"], 1234)
        status, state = self.get("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["decoder"]["status"]["noise_power"], -71.5)

    def test_flyer_endpoint_accepts_a_body_above_the_small_json_limit(self):
        # A 5 MB flyer becomes ~6.7 MB of base64.  The generic 1 MB JSON cap
        # must not silently discard upload requests.
        blob = base64.b64encode(b"\0" * 1_100_000).decode("ascii")
        status, result = self.post("/api/event/flyer", {
            "event_id": "missing-event",
            "content_type": "image/png",
            "data": blob,
        })
        self.assertEqual(status, 404, result)
        self.assertEqual(result["error"], "Event tidak ditemukan")

    def test_event_flyer_url_round_trips_through_save(self):
        event = self.event()
        event["flyer_url"] = "https://example.test/flyer.jpg"
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["event"]["flyer_url"],
                         "https://example.test/flyer.jpg")

        status, detail = self.get("/api/event?id=event-1")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["event"]["flyer_url"],
                         "https://example.test/flyer.jpg")

    def test_generate_start_and_save_never_enter_quick_race(self):
        event = self.save_and_generate()
        self.assertEqual(len(event["stages"]), 6)  # 3 Q + 3 final legs, 1 group
        self.assertEqual(event["stages"][0]["status"], "ready")
        self.assertEqual(event["stages"][0]["entry_ids"], ["entry-a", "entry-b"])

        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start",
                                    {"event_id": "event-1",
                                     "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        self.assertEqual(started["race"]["status"], "countdown")
        self.assertEqual(started["event"]["stages"][0]["status"], "live")
        active = self.ctx.active_event or {}
        self.assertEqual(active.get("event_id"), "event-1")
        self.assertEqual(active.get("stage_id"), stage_id)
        self.assertEqual(active.get("event_name"), "Club Race")
        self.assertEqual(active.get("stage_name"), "Q1A")
        self.assertEqual(active.get("class_name"), "1/10 Buggy")

        status, blocked = self.post("/api/race/save", {"nama": "Must not save"})
        self.assertEqual(status, 409)
        self.assertIn("Event", blocked["error"])
        self.assertEqual(self.store.races(), [])

        status, result = self.post("/api/event/result", {
            "event_id": "event-1",
            "stage_id": stage_id,
            "rows": [
                {"entry_id": "entry-a", "position": 1, "status": "FIN",
                 "best_ms": 10000, "total_ms": 50000, "laps": 5},
                {"entry_id": "entry-b", "position": 2, "status": "DNF",
                 "best_ms": 11000, "total_ms": 30000, "laps": 3},
            ],
            "laps": [
                {"entry_id": "entry-a", "lap_no": 1, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "entry-a", "lap_no": 2, "lap_ms": 10500,
                 "source": "estimated", "valid": False},
            ],
        })
        self.assertEqual(status, 200, result)
        saved_stage = result["event"]["stages"][0]
        self.assertEqual(saved_stage["status"], "saved")
        self.assertTrue(saved_stage["result_id"])
        # Event phases default to target=time: a starter with laps is FIN,
        # never DNF, even when the submitted row still says DNF.
        self.assertEqual(result["result"]["rows"][1]["status"], "FIN")
        self.assertEqual(self.store.races(), [])
        self.assertEqual(len(self.store.event_stage_results("event-1")), 1)
        laps = self.store.event_laps("event-1", track_id="track-1")
        self.assertEqual([lap["lap_ms"] for lap in laps], [10000])
        self.assertEqual(self.ctx.race.status, "idle")
        self.assertIsNone(self.ctx.active_event)

    def test_cancel_live_stage_discards_session_without_result(self):
        event = self.save_and_generate()
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start",
                                    {"event_id": "event-1",
                                     "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        self.assertEqual(self.ctx.race.status, "countdown")
        status, cancelled = self.post("/api/event/cancel",
                                      {"event_id": "event-1",
                                       "stage_id": stage_id})
        self.assertEqual(status, 200, cancelled)
        stage = next(item for item in cancelled["event"]["stages"]
                     if item["id"] == stage_id)
        self.assertEqual(stage["status"], "ready")
        self.assertEqual(stage["result_id"], None)
        self.assertEqual(self.ctx.active_event, None)
        self.assertEqual(self.ctx.race.status, "idle")
        self.assertEqual(self.store.races(), [])
        self.assertEqual(self.store.event_stage_results("event-1"), [])

    def test_qualifying_only_standings_use_best_lap(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        event = self.save_and_generate(self.event(format_data=fmt))
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start",
                                    {"event_id": "event-1",
                                     "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage_id,
            "rows": [
                {"entry_id": "entry-a", "position": 2, "status": "FIN",
                 "best_ms": 9000, "total_ms": 50000, "laps": 5},
                {"entry_id": "entry-b", "position": 1, "status": "FIN",
                 "best_ms": 10000, "total_ms": 50000, "laps": 5},
            ],
        })
        self.assertEqual(status, 200, result)
        self.assertEqual([row["entry_id"] for row in result["standings"]],
                         ["entry-a", "entry-b"])

    def test_regulations_endpoint_returns_event_sheet(self):
        self.save_and_generate()
        status, data = self.get("/api/event/regulations?id=event-1")
        self.assertEqual(status, 200, data)
        sheet = data["regulations"]
        self.assertEqual(sheet["title"], "Regulasi Club Race")
        titles = [section["title"] for section in sheet["sections"]]
        self.assertIn("Format dan penilaian", titles)
        self.assertIn("Peserta dan kapasitas", titles)
        text = "\n".join(line for section in sheet["sections"]
                         for line in section["lines"])
        self.assertIn("2 peserta", text)

    def test_bump_up_format_builds_bottom_up_finals(self):
        fmt = default_format("bump-up")
        event = self.event(format_data=fmt)
        for index in range(3, 13):
            event["entries"].append({
                "id": f"entry-{index}", "class_id": "c1",
                "name": f"Driver {index}", "transponder": str(100 + index),
                "status": "checked_in",
            })
        generated = self.save_and_generate(event)
        finals = sorted((stage for stage in generated["stages"]
                         if stage["kind"] == "final"),
                        key=lambda stage: int(stage["sequence"]))
        self.assertEqual([stage["name"] for stage in finals], ["F1B", "F1A"])
        self.assertEqual([stage["status"] for stage in finals],
                         ["planned", "planned"])
        self.assertEqual([len(stage["entry_ids"]) for stage in finals], [0, 0])
        self.assertEqual([len(stage["direct_entry_ids"]) for stage in finals],
                         [0, 0])

    def test_adding_entry_keeps_existing_schedule(self):
        generated = self.save_and_generate()
        self.assertTrue(generated["stages"])
        event = generated
        event["entries"].append({
            "id": "entry-c", "class_id": "c1", "name": "Gamma",
            "transponder": "33", "status": "checked_in",
        })
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)
        self.assertFalse(saved["schedule_cleared"])
        self.assertEqual(saved["event"]["stages"], generated["stages"])
        self.assertEqual(saved["event"]["status"], "scheduled")

    def test_staged_entry_class_change_is_blocked(self):
        event = self.event()
        event["classes"].append({"id": "c2", "name": "1/10 Truck"})
        event["entries"].append({
            "id": "entry-d", "class_id": "c2", "name": "Delta",
            "transponder": "44", "status": "checked_in",
        })
        generated = self.save_and_generate(event)
        generated["entries"][0]["class_id"] = "c2"
        status, refused = self.post("/api/event/save", {"event": generated})
        self.assertEqual(status, 409, refused)
        self.assertIn("Kelas peserta tidak dapat diubah", refused["error"])

    def test_adding_entry_after_start_is_allowed(self):
        generated = self.save_and_generate()
        event_id = generated["id"]
        document = self.store.event(event_id)
        document["stages"][0]["status"] = "saved"
        self.store.save_event(document)
        event = self.store.event(event_id)
        event["entries"].append({
            "id": "entry-c", "class_id": "c1", "name": "Gamma",
            "transponder": "33", "status": "checked_in",
        })
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)
        self.assertFalse(saved["schedule_cleared"])
        self.assertTrue(saved["event"]["stages"])
        self.assertIn("entry-c", [item["id"] for item in saved["event"]["entries"]])

    def test_publish_builds_public_projection_and_locks_event(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        event = self.save_and_generate(self.event(format_data=fmt))
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start",
                                    {"event_id": "event-1",
                                     "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage_id,
            "rows": [
                {"entry_id": "entry-a", "position": 1, "status": "FIN",
                 "best_ms": 10000, "total_ms": 50000, "laps": 5},
                {"entry_id": "entry-b", "position": 2, "status": "DNF",
                 "best_ms": 11000, "total_ms": 30000, "laps": 3},
            ],
            "laps": [
                {"entry_id": "entry-a", "lap_no": 1, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "entry-a", "lap_no": 2, "lap_ms": 9000,
                 "source": "synthetic", "valid": False},
                {"entry_id": "entry-a", "lap_no": 3, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "entry-a", "lap_no": 4, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "entry-b", "lap_no": 1, "lap_ms": 11000,
                 "source": "decoder", "valid": True},
            ],
        })
        self.assertEqual(status, 200, result)
        status, published = self.post("/api/event/publish",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 200, published)
        document = published["event"]
        self.assertEqual(document["status"], "completed")
        self.assertIsNotNone(document["published_at"])
        self.assertEqual(document["stages"][0]["status"], "published")
        self.assertTrue(document["published_stages"][0]["results"])
        self.assertEqual(document["published_stages"][0]["class_name"],
                         "1/10 Buggy")
        public_rows = document["published_stages"][0]["results"]
        self.assertEqual(public_rows[0]["name"], "Alpha")
        # Integer lap counts stay compatible; per-lap detail excludes synthetic
        # laps and never leaks private lap/session metadata.
        self.assertEqual(public_rows[0]["laps"], 5)
        self.assertEqual(public_rows[1]["laps"], 3)
        self.assertEqual(public_rows[0]["lap_details"], [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 10000, "source": "decoder"},
        ])
        self.assertEqual(public_rows[0]["top3_ms"], 10000)
        self.assertIsNone(public_rows[0]["top5_ms"])
        self.assertIsNone(public_rows[0]["consecutive_ms"])
        self.assertEqual(public_rows[1]["lap_details"], [
            {"lap_no": 1, "lap_ms": 11000, "source": "decoder"},
        ])
        self.assertIsNone(public_rows[1]["top3_ms"])
        for row in public_rows:
            for key in ("top3_ms", "top5_ms", "consecutive_ms",
                        "consecutive5_ms", "lap_details"):
                self.assertIn(key, row)
        self.assertNotIn("result-", json.dumps(public_rows))
        self.assertNotIn("account_id", json.dumps(public_rows))
        self.assertNotIn("track_id", json.dumps(public_rows))
        self.assertNotIn("synthetic", json.dumps(public_rows))
        self.assertEqual(len(published["standings"]), 2)
        self.assertEqual(published["standings"][0]["name"], "Alpha")
        self.assertEqual([row["entry_id"] for row in published["standings"]],
                         ["entry-a", "entry-b"])
        self.assertEqual(published["best_laps"][0]["best_ms"], 10000)
        self.assertEqual(len(published["best_laps"]), 2)
        self.assertNotIn("transponder", json.dumps(document["published_stages"]))
        self.assertNotIn("transponder", json.dumps(published["best_laps"]))
        self.assertEqual(self.store.races(), [])

        status, refused = self.post("/api/event/publish",
                                    {"event_id": "event-1"})
        self.assertEqual(status, 409)
        status, blocked = self.post("/api/event/save", {"event": self.event()})
        self.assertEqual(status, 409)
        self.assertIn("dipublikasikan", blocked["error"])

    def test_seed_stage_fills_next_qualifying_round(self):
        fmt = default_format("3q3f")
        fmt["phases"][0]["groups"].update({"min": 4, "max": 8,
                                           "sizing": "even"})
        event = self.event(format_data=fmt)
        event["entries"] = [
            {"id": f"e{index}", "class_id": "c1", "member_id": f"m{index}",
             "name": f"Driver {index}", "transponder": str(100 + index),
             "status": "checked_in"}
            for index in range(1, 13)
        ]
        generated = self.save_and_generate(event)
        q1 = [stage for stage in generated["stages"]
              if stage["kind"] == "qualifying" and stage["round"] == 1]
        q2 = [stage for stage in generated["stages"]
              if stage["kind"] == "qualifying" and stage["round"] == 2]
        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["id"] in {item["id"] for item in q1}:
                stage["status"] = "saved"
                stage["result_id"] = f"result-{stage['id']}"
        self.store.save_event(document)
        for stage in q1:
            rows = [
                {"entry_id": entry_id, "position": index, "status": "FIN",
                 "best_ms": 10000 + int(entry_id.lstrip("e")) * 100,
                 "total_ms": 50000, "laps": 5}
                for index, entry_id in enumerate(stage["entry_ids"], 1)
            ]
            self.store.save_event_stage_result("event-1", stage["id"], "c1", rows)
        status, seeded = self.post("/api/event/seed-stage",
                                   {"event_id": "event-1",
                                    "stage_id": q2[0]["id"]})
        self.assertEqual(status, 200, seeded)
        fresh = [stage for stage in seeded["event"]["stages"]
                 if stage["round"] == 2 and stage["kind"] == "qualifying"]
        self.assertEqual(sorted(len(stage["entry_ids"]) for stage in fresh),
                         [6, 6])
        self.assertEqual(len({entry for stage in fresh
                              for entry in stage["entry_ids"]}), 12)

    def test_class_catalog_api(self):
        status, saved = self.post("/api/class", {
            "name": "1/10 Buggy 17.5T", "scale": "1/10",
            "surface": "offroad", "drive": "4WD"})
        self.assertEqual(status, 200, saved)
        class_id = saved["class"]["id"]
        status, listing = self.get("/api/classes")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in listing["classes"]], [class_id])
        status, bootstrap = self.get("/api/club/bootstrap")
        self.assertEqual(status, 200)
        self.assertIn(class_id, [item["id"] for item in bootstrap["classes"]])
        status, deleted = self.post("/api/class/delete", {"class_id": class_id})
        self.assertEqual(status, 200, deleted)
        self.assertEqual(deleted["classes"], [])

    def test_registration_and_manual_checkin(self):
        event = self.save_and_generate()
        status, closed = self.post("/api/event/registration",
                                   {"event_id": event["id"], "action": "close"})
        self.assertEqual(status, 200, closed)
        self.assertEqual(closed["event"]["status"], "registration_closed")
        status, opened = self.post("/api/event/registration",
                                   {"event_id": event["id"], "action": "open"})
        self.assertEqual(status, 200, opened)
        self.assertEqual(opened["event"]["status"], "registration")

        status, checked = self.post("/api/event/entry-status", {
            "event_id": event["id"], "entry_id": "entry-a",
            "action": "checkout"})
        self.assertEqual(status, 200, checked)
        entry = next(item for item in checked["event"]["entries"]
                     if item["id"] == "entry-a")
        self.assertEqual(entry["status"], "registered")
        status, checked = self.post("/api/event/entry-status", {
            "event_id": event["id"], "entry_id": "entry-a",
            "action": "checkin"})
        self.assertEqual(status, 200, checked)
        entry = next(item for item in checked["event"]["entries"]
                     if item["id"] == "entry-a")
        self.assertEqual(entry["status"], "checked_in")
        self.assertEqual(entry["checkin_source"], "manual")

    def test_sensor_checkin_arm_and_stop(self):
        event = self.save_and_generate()
        status, armed = self.post("/api/event/checkin/arm",
                                  {"event_id": event["id"], "minutes": 5})
        self.assertEqual(status, 200, armed)
        self.assertTrue(armed["checkin"]["until"] > 0)
        status, state = self.get("/api/event/checkin/status")
        self.assertEqual(status, 200)
        self.assertEqual(state["checkin"]["event_id"], event["id"])
        status, stopped = self.post("/api/event/checkin/stop", {})
        self.assertEqual(status, 200)
        self.assertIsNone(stopped["checkin"])

    def test_activate_and_deactivate_stage_without_race(self):
        event = self.save_and_generate()
        stage_id = event["stages"][0]["id"]
        status, refused = self.post("/api/event/start",
                                    {"event_id": event["id"],
                                     "stage_id": stage_id})
        self.assertEqual(status, 409, refused)
        self.assertIn("Aktifkan sesi", refused["error"])

        self.activate(event["id"], stage_id)
        stage = next(item for item in self.store.event(event["id"])["stages"]
                     if item["id"] == stage_id)
        self.assertEqual(stage["status"], "active")
        self.assertEqual(self.ctx.active_event, None)
        self.assertEqual(self.store.event_stage_results("event-1"), [])

        status, stopped = self.post("/api/event/deactivate",
                                    {"event_id": event["id"],
                                     "stage_id": stage_id})
        self.assertEqual(status, 200, stopped)
        stage = next(item for item in stopped["event"]["stages"]
                     if item["id"] == stage_id)
        self.assertEqual(stage["status"], "ready")
        self.assertIsNone(stage["result_id"])
        self.assertIsNone(self.ctx.event_stage)
        self.assertEqual(self.store.races(), [])

    def test_provisional_qualifying_in_event_detail(self):
        event = self.save_and_generate()
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start", {
            "event_id": event["id"], "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        status, saved = self.post("/api/event/result", {
            "event_id": event["id"], "stage_id": stage_id,
            "rows": [
                {"entry_id": "entry-a", "position": 1, "status": "FIN",
                 "best_ms": 9000, "total_ms": 45000, "laps": 5},
                {"entry_id": "entry-b", "position": 2, "status": "FIN",
                 "best_ms": 9500, "total_ms": 47000, "laps": 5},
            ]})
        self.assertEqual(status, 200, saved)
        self.assertEqual([row["entry_id"] for row in saved["result"]["rows"]],
                         ["entry-a", "entry-b"])
        status, detail = self.get("/api/event?id=" + event["id"])
        self.assertEqual(status, 200, detail)
        self.assertTrue(detail["qualifying"])
        self.assertTrue(detail["qualifying"][0]["provisional"])
        self.assertEqual(detail["qualifying"][0]["entry_id"], "entry-a")

    def test_stage_entries_sets_manual_grid(self):
        generated = self.save_and_generate()
        stage = generated["stages"][0]
        status, response = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": stage["id"],
            "entry_ids": ["entry-b", "entry-a"],
        })
        self.assertEqual(status, 200, response)
        updated = next(item for item in response["event"]["stages"]
                       if item["id"] == stage["id"])
        self.assertEqual(updated["entry_ids"], ["entry-b", "entry-a"])
        self.assertEqual(updated["grid"], ["entry-b", "entry-a"])
        self.assertEqual(updated["seed"]["order"], ["entry-b", "entry-a"])
        self.assertEqual(updated["status"], "ready")

        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": stage["id"],
            "entry_ids": ["entry-a", "missing"],
        })
        self.assertEqual(status, 400, refused)
        self.assertIn("tidak aktif", refused["error"])

    def test_withdrawn_entry_blocks_stage_start(self):
        generated = self.save_and_generate()
        stage = generated["stages"][0]
        self.activate("event-1", stage["id"])
        document = self.store.event("event-1")
        document["entries"][1]["status"] = "withdrawn"
        self.store.save_event(document)
        status, response = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True,
        })
        self.assertEqual(status, 409, response)
        self.assertIn("sudah mundur", response["error"])
        self.assertEqual(self.store.event("event-1")["stages"][0]["status"],
                         "active")

    def test_setup_is_locked_while_stage_is_live(self):
        generated = self.save_and_generate()
        stage = generated["stages"][0]
        self.activate("event-1", stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True,
        })
        self.assertEqual(status, 200, started)
        status, refused = self.post("/api/event/save", {"event": generated})
        self.assertEqual(status, 409, refused)
        self.assertIn("sedang berjalan", refused["error"])

    def test_published_event_is_archived_and_restored(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        generated = self.save_and_generate(self.event(format_data=fmt))
        stage = generated["stages"][0]
        self.activate("event-1", stage["id"])
        self.post("/api/event/start", {"event_id": "event-1",
                                       "stage_id": stage["id"], "force": True})
        self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"],
            "rows": [{"entry_id": "entry-a", "position": 1, "status": "FIN",
                      "best_ms": 10000, "total_ms": 50000, "laps": 5}],
        })
        status, published = self.post("/api/event/publish",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 200, published)
        status, archived = self.post("/api/event/delete",
                                    {"event_id": "event-1"})
        self.assertEqual(status, 200, archived)
        self.assertTrue(archived["archived"])
        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200, listing)
        self.assertEqual(listing["events"], [])
        self.assertEqual([item["id"] for item in listing["archived_events"]],
                         ["event-1"])
        self.assertIsNotNone(self.store.event("event-1")["archived_at"])

        status, restored = self.post("/api/event/archive",
                                     {"event_id": "event-1",
                                      "archived": False})
        self.assertEqual(status, 200, restored)
        self.assertFalse(restored["archived"])
        status, listing = self.get("/api/event/list")
        self.assertEqual([item["id"] for item in listing["events"]],
                         ["event-1"])
        self.assertEqual(listing["archived_events"], [])
        self.assertIsNone(self.store.event("event-1")["archived_at"])

    def test_invalid_group_size_blocks_generation(self):
        status, saved = self.post("/api/event/save", {"event": self.event(min_size=4)})
        self.assertEqual(status, 200, saved)
        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 400)
        self.assertIn("minimum 4", generated["error"])

    def test_reset_clears_saved_stage_and_laps(self):
        event = self.save_and_generate()
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        self.post("/api/event/start", {"event_id": "event-1",
                                       "stage_id": stage_id, "force": True})
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage_id,
            "rows": [{"entry_id": "entry-a", "position": 1,
                      "status": "FIN", "best_ms": 10000, "laps": 5}],
            "laps": [{"entry_id": "entry-a", "lap_ms": 10000,
                      "source": "decoder"}],
        })
        self.assertEqual(status, 200, result)
        status, reset = self.post("/api/event/reset", {
            "event_id": "event-1", "stage_id": stage_id})
        self.assertEqual(status, 200, reset)
        self.assertEqual(reset["event"]["stages"][0]["status"], "ready")
        self.assertEqual(self.store.event_stage_results("event-1"), [])
        self.assertEqual(self.store.event_laps("event-1"), [])

    def _save_group_result(self, event_id, stage, entry_id):
        document = self.store.event(event_id)
        for item in document["stages"]:
            if item["id"] == stage["id"]:
                item["status"] = "saved"
                item["result_id"] = "result-" + stage["id"]
        self.store.save_event(document)
        self.store.save_event_stage_result(
            event_id, stage["id"], "c1", [{
                "entry_id": entry_id, "position": 1, "status": "FIN",
                "best_ms": 9000, "total_ms": 45000, "laps": 5,
            }])

    def test_force_reset_clears_sibling_results_in_same_round(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.assertLess(qa["sequence"], qb["sequence"])
        self._save_group_result("event-1", qa, "entry-a")
        self._save_group_result("event-1", qb, "entry-c")

        status, reset = self.post("/api/event/reset", {
            "event_id": "event-1", "stage_id": qb["id"], "force": True})
        self.assertEqual(status, 200, reset)
        self.assertEqual(self.store.event_stage_results("event-1"), [])
        stages = {stage["id"]: stage for stage in reset["event"]["stages"]}
        self.assertEqual(stages[qa["id"]]["status"], "ready")
        self.assertEqual(stages[qb["id"]]["status"], "ready")

    def test_normal_reset_keeps_sibling_result_rows(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.assertLess(qa["sequence"], qb["sequence"])
        self._save_group_result("event-1", qa, "entry-a")
        self._save_group_result("event-1", qb, "entry-c")

        status, reset = self.post("/api/event/reset", {
            "event_id": "event-1", "stage_id": qa["id"]})
        self.assertEqual(status, 200, reset)
        remaining = self.store.event_stage_results("event-1")
        self.assertEqual([item["stage_id"] for item in remaining], [qb["id"]])
        self.assertIsNone(self.store.event_stage_result("event-1", qa["id"]))
        stages = {stage["id"]: stage for stage in reset["event"]["stages"]}
        self.assertEqual(stages[qb["id"]]["status"], "saved")

    def test_save_keeps_server_owned_stage_state(self):
        event = self.save_and_generate()
        tampered = json.loads(json.dumps(event))
        tampered["status"] = "completed"
        tampered["published_at"] = 123
        tampered["stages"][0]["status"] = "saved"
        tampered["stages"][0]["name"] = "Hacked"
        status, saved = self.post("/api/event/save", {"event": tampered})
        self.assertEqual(status, 200, saved)
        fresh = self.store.event("event-1")
        self.assertEqual(fresh["status"], "scheduled")
        self.assertIsNone(fresh["published_at"])
        self.assertEqual(fresh["stages"][0]["status"], "ready")
        self.assertNotEqual(fresh["stages"][0]["name"], "Hacked")

    def test_phase_settings_lock_after_a_stage_is_saved(self):
        event = self.save_and_generate()
        document = self.store.event("event-1")
        document["stages"][0]["status"] = "saved"
        document["stages"][0]["result_id"] = "result-locked"
        self.store.save_event(document)
        changed = json.loads(json.dumps(event))
        changed["format"]["phases"][0]["points"]["winner"] = 1
        status, refused = self.post("/api/event/save", {"event": changed})
        self.assertEqual(status, 409, refused)
        self.assertIn("terkunci", refused["error"])

    def test_entry_can_be_added_after_schedule(self):
        generated = self.save_and_generate()
        status, saved = self.post("/api/event/entry", {
            "event_id": "event-1",
            "entry": {"id": "entry-c", "class_id": "c1", "name": "Gamma",
                      "transponder": "33"},
        })
        self.assertEqual(status, 200, saved)
        self.assertIn("entry-c", [item["id"] for item in saved["event"]["entries"]])
        self.assertEqual(saved["event"]["stages"], generated["stages"])

    def test_review_stage_can_save_after_auto_finish(self):
        event = self.save_and_generate()
        document = self.store.event("event-1")
        stage_id = document["stages"][0]["id"]
        document["stages"][0]["status"] = "review"
        self.store.save_event(document)
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage_id,
            "rows": [
                {"entry_id": "entry-a", "position": 1, "status": "FIN",
                 "best_ms": 10000, "total_ms": 50000, "laps": 5},
                {"entry_id": "entry-b", "position": 2, "status": "FIN",
                 "best_ms": 10500, "total_ms": 52000, "laps": 5},
            ],
        })
        self.assertEqual(status, 200, result)
        saved_stage = next(item for item in result["event"]["stages"]
                           if item["id"] == stage_id)
        self.assertEqual(saved_stage["status"], "saved")
        self.assertEqual(result["event"]["status"], "running")

    def test_save_regroups_an_unstarted_final(self):
        fmt = default_format("3q3f")
        fmt["phases"][0]["groups"].update({"min": 4, "max": 8})
        fmt["phases"][1]["groups"].update({"min": 2, "max": 10})
        payload = self.event(format_data=fmt)
        payload["entries"] = [
            {"id": f"entry-{index}", "class_id": "c1", "name": f"Driver {index}",
             "transponder": str(200 + index), "status": "checked_in"}
            for index in range(12)
        ]
        status, saved = self.post("/api/event/save", {"event": payload})
        self.assertEqual(status, 200, saved)
        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 200, generated)
        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["kind"] != "qualifying":
                continue
            stage["status"] = "saved"
            stage["result_id"] = f"result-{stage['id']}"
            rows = [
                {"entry_id": entry_id, "position": index, "status": "FIN",
                 "best_ms": 10000 + index * 100, "total_ms": 50000, "laps": 5}
                for index, entry_id in enumerate(stage["entry_ids"], 1)
            ]
            self.store.save_event_stage_result(
                "event-1", stage["id"], "c1", rows)
        self.store.save_event(document)
        fmt["phases"][1]["groups"]["max"] = 6
        document["format"] = fmt
        status, regrouped = self.post("/api/event/save", {"event": document})
        self.assertEqual(status, 200, regrouped)
        finals = [stage for stage in regrouped["event"]["stages"]
                  if stage["kind"] == "final" and stage["round"] == 1]
        self.assertEqual(sorted(len(stage["entry_ids"]) for stage in finals),
                         [6, 6])
        self.assertTrue(all(stage["status"] == "ready" for stage in finals))

    def test_published_event_is_read_only(self):
        status, saved = self.post("/api/event/save", {"event": self.event()})
        self.assertEqual(status, 200, saved)
        document = self.store.event("event-1")
        document["published_at"] = 100.0
        document["status"] = "completed"
        self.store.save_event(document)
        status, refused = self.post("/api/event/save", {"event": self.event()})
        self.assertEqual(status, 409)
        self.assertIn("dipublikasikan", refused["error"])

    def test_finalized_event_metadata_is_whitelisted_and_archived_locked(self):
        status, saved = self.post("/api/event/save", {"event": self.event()})
        self.assertEqual(status, 200, saved)
        self.store.save_championship({
            "id": "champ-1", "name": "Series",
            "classes": [{"id": "c1", "name": "1/10 Buggy"}]})
        document = self.store.event("event-1")
        document["published_at"] = 100.0
        document["results_state"] = "final"
        document["results_updated_at"] = 123.0
        document["status"] = "completed"
        original = self.store.save_event(document)

        class FakeCloud:
            def __init__(self):
                self.wake = threading.Event()

        cloud = FakeCloud()
        self.ctx._cloud = cloud
        status, updated = self.post("/api/event/metadata", {
            "event_id": "event-1",
            "name": "  Final Race  ",
            "date": "2027-01-02",
            "flyer_url": "https://cdn.example.test/flyer.png",
            "championship_id": "champ-1",
            # Non-whitelisted fields must be ignored, even if a stale client
            # sends them.
            "track": {"local_id": "hacked", "name": "Hacked"},
            "classes": [],
            "entries": [],
            "format": {"phases": []},
            "stages": [],
            "published_at": None,
            "results_state": "live",
            "results_updated_at": None,
            "status": "draft",
            "revision": 999,
        })
        self.assertEqual(status, 200, updated)
        event = updated["event"]
        self.assertEqual(event["name"], "Final Race")
        self.assertEqual(event["date"], "2027-01-02")
        self.assertEqual(event["flyer_url"], "https://cdn.example.test/flyer.png")
        self.assertEqual(event["championship_id"], "champ-1")
        for key in ("published_at", "results_state", "results_updated_at",
                    "status", "track", "classes", "entries", "format",
                    "stages", "club_id"):
            self.assertEqual(event[key], original[key], key)
        self.assertEqual(event["revision"], original["revision"] + 1)
        self.assertTrue(cloud.wake.is_set())

        # Partial updates keep omitted metadata; null clears link/flyer.
        status, partial = self.post("/api/event/metadata", {
            "event_id": "event-1", "name": "Renamed Final"})
        self.assertEqual(status, 200, partial)
        self.assertEqual(partial["event"]["name"], "Renamed Final")
        self.assertEqual(partial["event"]["date"], "2027-01-02")
        self.assertEqual(partial["event"]["flyer_url"],
                         "https://cdn.example.test/flyer.png")
        self.assertEqual(partial["event"]["championship_id"], "champ-1")
        status, cleared = self.post("/api/event/metadata", {
            "event_id": "event-1", "flyer_url": None,
            "championship_id": None})
        self.assertEqual(status, 200, cleared)
        self.assertIsNone(cleared["event"]["flyer_url"])
        self.assertIsNone(cleared["event"]["championship_id"])
        self.assertEqual(cleared["event"]["published_at"], 100.0)
        self.assertEqual(cleared["event"]["results_state"], "final")

        # The full setup save route stays locked for finalized Events.
        status, refused = self.post("/api/event/save", {
            "event": dict(cleared["event"], name="Via save route")})
        self.assertEqual(status, 409)
        self.assertIn("dipublikasikan", refused["error"])
        self.assertEqual(self.store.event("event-1")["name"], "Renamed Final")

        # Invalid links/flyers fail without touching the document.
        before = self.store.event("event-1")
        status, error = self.post("/api/event/metadata", {
            "event_id": "event-1", "championship_id": "missing"})
        self.assertEqual(status, 400)
        self.assertIn("Championship", error["error"])
        status, error = self.post("/api/event/metadata", {
            "event_id": "event-1",
            "flyer_url": "http://insecure.example.test/flyer.png"})
        self.assertEqual(status, 400)
        self.assertIn("HTTPS", error["error"])
        status, error = self.post("/api/event/metadata", {
            "event_id": "event-1", "name": "x" * 121})
        self.assertEqual(status, 400)
        after = self.store.event("event-1")
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["name"], before["name"])
        self.assertEqual(after["championship_id"], before["championship_id"])

        status, missing = self.post("/api/event/metadata", {
            "event_id": "does-not-exist", "name": "Nope"})
        self.assertEqual(status, 404)

        # Archived Events remain completely locked.
        self.store.archive_event("event-1", archived=True)
        status, refused = self.post("/api/event/metadata", {
            "event_id": "event-1", "name": "Archived"})
        self.assertEqual(status, 409)
        self.assertIn("diarsipkan", refused["error"])
        self.assertEqual(self.store.event("event-1")["name"], "Renamed Final")


    def single_qualifying_event(self, sessions=1):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = sessions
        fmt["phases"][0]["groups"]["min"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        return self.event(format_data=fmt)

    def save_single_result(self, laps=None, document=None):
        event = document or self.save_and_generate(self.single_qualifying_event())
        stage = event["stages"][0]
        self.activate("event-1", stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True})
        self.assertEqual(status, 200, started)
        entries = {
            "entry-a": [10000, 10200, 30000, 10300, 10400],
            "entry-b": [11000, 11200, 11300, 11400, 11500],
        }
        payload_laps = []
        rows = []
        for index, (entry_id, values) in enumerate(entries.items(), 1):
            rows.append({
                "entry_id": entry_id, "position": index, "status": "FIN",
                "best_ms": min(values), "total_ms": sum(values),
                "laps": len(values),
            })
            for lap_no, lap_ms in enumerate(values, 1):
                payload_laps.append({
                    "entry_id": entry_id, "lap_no": lap_no,
                    "lap_ms": lap_ms, "source": "decoder", "valid": True,
                })
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"],
            "rows": rows, "laps": laps or payload_laps,
        })
        self.assertEqual(status, 200, result)
        return stage, result["event"]

    def test_saved_stage_lap_actions_recalculate_the_stored_result(self):
        stage, event = self.save_single_result()
        stage_id = stage["id"]
        status, board = self.get(
            f"/api/event/stage-laps?event_id=event-1&stage_id={stage_id}")
        self.assertEqual(status, 200, board)
        self.assertTrue(board["can_correct"])
        self.assertFalse(board["can_undo"])
        self.assertEqual(len(board["warnings"]), 1)
        self.assertEqual(board["warnings"][0]["kind"], "long")
        alpha = next(row for row in board["board"] if row["uid"] == "entry-a")
        self.assertEqual(alpha["n_lap"], 5)
        self.assertEqual(alpha["total_ms"], 70900)
        self.assertEqual(alpha["best_ms"], 10000)

        status, plus = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "plus",
            "entry_id": "entry-a", "index": 2})
        self.assertEqual(status, 200, plus)
        alpha = next(row for row in plus["board"] if row["uid"] == "entry-a")
        self.assertEqual(alpha["n_lap"], 6)
        self.assertEqual(alpha["total_ms"], 70900)
        self.assertEqual(alpha["best_ms"], 10000)
        stored = self.store.event_stage_laps("event-1", stage_id)
        estimated = [lap for lap in stored
                     if lap["entry_id"] == "entry-a" and not lap["valid"]]
        self.assertEqual(len(estimated), 1)
        self.assertEqual(estimated[0]["source"], "estimated")
        self.assertEqual(sum(lap["lap_ms"] for lap in stored
                             if lap["entry_id"] == "entry-a"), 70900)
        self.assertEqual(len(self.store.races()), 0)
        self.assertTrue(plus["can_undo"])

        warning = plus["warnings"][0]
        status, reviewed = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "review",
            "entry_id": warning["uid"], "lap_id": warning["lap_id"]})
        self.assertEqual(status, 200, reviewed)
        self.assertTrue(reviewed["warnings"][0]["reviewed"])
        # Review only flags the lap; its measured time is untouched.
        self.assertEqual(
            next(row for row in reviewed["board"] if row["uid"] == "entry-a")
            ["laps"],
            alpha["laps"])

        status, undone = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "undo"})
        self.assertEqual(status, 200, undone)
        self.assertFalse(undone["warnings"][0]["reviewed"])

        status, reviewed_all = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id,
            "action": "review_all", "entry_id": "entry-a"})
        self.assertEqual(status, 200, reviewed_all)
        self.assertTrue(reviewed_all["warnings"])
        self.assertTrue(all(w["reviewed"] for w in reviewed_all["warnings"]))
        status, undone = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "undo"})
        self.assertEqual(status, 200, undone)
        self.assertFalse(undone["warnings"][0]["reviewed"])

        status, undone = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "undo"})
        self.assertEqual(status, 200, undone)
        alpha = next(row for row in undone["board"] if row["uid"] == "entry-a")
        self.assertEqual(alpha["n_lap"], 5)
        self.assertEqual(alpha["total_ms"], 70900)

        status, minus = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "minus",
            "entry_id": "entry-b", "index": 4})
        self.assertEqual(status, 200, minus)
        beta = next(row for row in minus["board"] if row["uid"] == "entry-b")
        self.assertEqual(beta["n_lap"], 4)
        # Time-target Event: removing the finish lap keeps FIN while the
        # driver still meets the minimum laps for the ranking.
        self.assertEqual(beta["result_status"], "FIN")
        self.assertEqual(beta["total_ms"], 56400 - 11500)

        status, reset = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage_id, "action": "reset",
            "entry_id": "entry-b"})
        self.assertEqual(status, 200, reset)
        beta = next(row for row in reset["board"] if row["uid"] == "entry-b")
        self.assertEqual(beta["n_lap"], 0)
        self.assertEqual(beta["result_status"], "DNS")
        self.assertIsNone(beta["total_ms"])
        self.assertEqual(len(self.store.races()), 0)

    def test_saved_lap_correction_is_blocked_while_an_event_race_is_live(self):
        document = self.save_and_generate(self.single_qualifying_event(sessions=2))
        stage, event = self.save_single_result(document=document)
        next_stage = next(item for item in event["stages"]
                          if item["id"] != stage["id"])
        self.assertEqual(next_stage["status"], "ready")

        self.activate("event-1", next_stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": next_stage["id"],
            "force": True})
        self.assertEqual(status, 200, started)
        status, refused = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage["id"], "action": "plus",
            "entry_id": "entry-a", "index": 0})
        self.assertEqual(status, 409)
        self.assertIn("Selesaikan", refused["error"])

        status, stopped = self.post("/api/event/stop", {
            "event_id": "event-1", "stage_id": next_stage["id"]})
        self.assertEqual(status, 200, stopped)
        status, refused = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage["id"], "action": "plus",
            "entry_id": "entry-a", "index": 0})
        self.assertEqual(status, 409)
        self.assertRegex(refused["error"], "terkunci|berikutnya")

    def test_correction_reseeds_the_next_round_until_it_starts(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["groups"]["min"] = 1
        event = self.save_and_generate(self.event(format_data=fmt))
        stage = event["stages"][0]
        self.activate("event-1", stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True})
        self.assertEqual(status, 200, started)
        rows = [{"entry_id": f"entry-{name}", "position": index,
                 "status": "FIN", "best_ms": 10000, "total_ms": 50000,
                 "laps": 5}
                for index, name in enumerate(("a", "b"), 1)]
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"], "rows": rows,
            "laps": [{"entry_id": "entry-a", "lap_no": 1, "lap_ms": 10000,
                      "source": "decoder", "valid": True}]})
        self.assertEqual(status, 200, result)
        next_stage = result["event"]["stages"][1]
        self.assertEqual(next_stage["status"], "ready")
        self.assertEqual(sorted(next_stage["entry_ids"]), ["entry-a", "entry-b"])

        status, corrected = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage["id"], "action": "plus",
            "entry_id": "entry-a", "index": 0})
        self.assertEqual(status, 200, corrected)
        seeded = corrected["event"]["stages"][1]
        self.assertEqual(seeded["status"], "ready")
        self.assertEqual(sorted(seeded["entry_ids"]), ["entry-a", "entry-b"])

        document = self.store.event("event-1")
        document["stages"][1]["status"] = "locked"
        self.store.save_event(document)
        status, refused = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage["id"], "action": "plus",
            "entry_id": "entry-a", "index": 0})
        self.assertEqual(status, 409)
        self.assertIn("berikutnya", refused["error"])

    def test_all_saved_stages_stay_live_until_manual_finalization(self):
        stage, event = self.save_single_result()
        self.assertEqual(event["status"], "completed")
        self.assertIsNone(event["published_at"])
        self.assertEqual(event["results_state"], "live")
        status, detail = self.get("/api/event?id=event-1")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["event"]["results_state"], "live")
        self.assertIsNone(detail["event"]["published_at"])

        status, published = self.post("/api/event/publish",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 200, published)
        self.assertEqual(published["event"]["results_state"], "final")
        self.assertIsNotNone(published["event"]["published_at"])
        self.assertEqual(published["event"]["stages"][0]["status"], "published")

        status, board = self.get(
            f"/api/event/stage-laps?event_id=event-1&stage_id={stage['id']}")
        self.assertEqual(status, 200, board)
        self.assertFalse(board["can_correct"])
        self.assertIn("final", board["reason"].lower())

        status, refused = self.post("/api/event/lap", {
            "event_id": "event-1", "stage_id": stage["id"], "action": "plus",
            "entry_id": "entry-a", "index": 0})
        self.assertEqual(status, 409)
        self.assertIn("final", refused["error"].lower())
        status, locked = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"],
            "rows": [{"entry_id": "entry-a", "position": 1, "status": "FIN",
                      "best_ms": 9000, "total_ms": 45000, "laps": 5}]})
        self.assertEqual(status, 409)
        self.assertIn("dipublikasikan", locked["error"])

    def test_stage_entries_moves_between_groups_one_group_per_round(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.assertEqual(qa["entry_ids"], ["entry-a", "entry-b"])
        self.assertEqual(qb["entry_ids"], ["entry-c"])

        status, moved = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qb["id"],
            "entry_ids": ["entry-b", "entry-c"],
        })
        self.assertEqual(status, 200, moved)
        self.assertTrue(moved["ok"])
        stages = {stage["id"]: stage for stage in moved["event"]["stages"]}
        self.assertEqual(stages[qa["id"]]["entry_ids"], ["entry-a"])
        self.assertEqual(stages[qa["id"]]["status"], "ready")
        self.assertEqual(stages[qb["id"]]["entry_ids"],
                         ["entry-b", "entry-c"])
        self.assertEqual(stages[qb["id"]]["status"], "ready")
        for key in ("results", "standings", "qualifying"):
            self.assertIn(key, moved)

        status, duplicate = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qb["id"],
            "entry_ids": ["entry-b", "entry-b"],
        })
        self.assertEqual(status, 400, duplicate)
        self.assertIn("tidak boleh ganda", duplicate["error"])

        status, invalid = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qb["id"],
            "entry_ids": ["entry-b", "entry-ghost"],
        })
        self.assertEqual(status, 400, invalid)
        self.assertIn("tidak aktif", invalid["error"])

        status, full = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qb["id"],
            "entry_ids": ["entry-a", "entry-b", "entry-c"],
        })
        self.assertEqual(status, 400, full)
        self.assertIn("maksimal 2", full["error"])
        stored = self.store.event("event-1")
        stored_stages = {stage["id"]: stage for stage in stored["stages"]}
        self.assertEqual(stored_stages[qa["id"]]["entry_ids"], ["entry-a"])
        self.assertEqual(stored_stages[qb["id"]]["entry_ids"],
                         ["entry-b", "entry-c"])

    def test_stage_entries_active_source_stays_active_with_remaining(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.activate("event-1", qa["id"])
        active_doc = self.store.event("event-1")
        active_stage = next(stage for stage in active_doc["stages"]
                            if stage["id"] == qa["id"])
        active_at = active_stage["active_at"]
        self.assertIsNotNone(active_at)

        status, moved = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qb["id"],
            "entry_ids": ["entry-b", "entry-c"],
        })
        self.assertEqual(status, 200, moved)
        stages = {stage["id"]: stage for stage in moved["event"]["stages"]}
        self.assertEqual(stages[qa["id"]]["status"], "active")
        self.assertEqual(stages[qa["id"]]["active_at"], active_at)
        self.assertEqual(stages[qa["id"]]["entry_ids"], ["entry-a"])
        self.assertEqual(stages[qb["id"]]["status"], "ready")
        self.assertEqual(stages[qb["id"]]["entry_ids"],
                         ["entry-b", "entry-c"])

    def test_stage_entries_emptying_active_source_returns_planned(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.activate("event-1", qb["id"])
        active_doc = self.store.event("event-1")
        active_stage = next(stage for stage in active_doc["stages"]
                            if stage["id"] == qb["id"])
        self.assertIsNotNone(active_stage["active_at"])

        status, moved = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 200, moved)
        stages = {stage["id"]: stage for stage in moved["event"]["stages"]}
        self.assertEqual(stages[qb["id"]]["entry_ids"], [])
        self.assertEqual(stages[qb["id"]]["status"], "planned")
        self.assertIsNone(stages[qb["id"]]["active_at"])
        self.assertEqual(stages[qa["id"]]["entry_ids"],
                         ["entry-a", "entry-c"])
        self.assertEqual(stages[qa["id"]]["status"], "ready")

    def test_stage_entries_keeps_active_target_active(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)
        self.activate("event-1", qa["id"])
        active_doc = self.store.event("event-1")
        active_stage = next(stage for stage in active_doc["stages"]
                            if stage["id"] == qa["id"])
        active_at = active_stage["active_at"]

        status, moved = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 200, moved)
        stages = {stage["id"]: stage for stage in moved["event"]["stages"]}
        self.assertEqual(stages[qa["id"]]["status"], "active")
        self.assertEqual(stages[qa["id"]]["active_at"], active_at)
        self.assertEqual(stages[qa["id"]]["entry_ids"],
                         ["entry-a", "entry-c"])
        self.assertEqual(stages[qb["id"]]["entry_ids"], [])
        self.assertEqual(stages[qb["id"]]["status"], "planned")

    def test_stage_entries_guards_and_preserve_manual_timing(self):
        generated = self.grouped_qualifying_event()
        qa, qb = self.grouped_stages(generated)

        self.ctx.active_event = {"event_id": "event-1"}
        try:
            status, refused = self.post("/api/event/stage-entries", {
                "event_id": "event-1", "stage_id": qb["id"],
                "entry_ids": ["entry-b", "entry-c"],
            })
        finally:
            self.ctx.active_event = None
        self.assertEqual(status, 409, refused)
        self.assertIn("sesi Event yang aktif", refused["error"])

        self.ctx.race.status = "live"
        try:
            status, refused = self.post("/api/event/stage-entries", {
                "event_id": "event-1", "stage_id": qb["id"],
                "entry_ids": ["entry-b", "entry-c"],
            })
        finally:
            self.ctx.race.status = "idle"
        self.assertEqual(status, 409, refused)
        self.assertIn("Selesaikan race", refused["error"])

        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["id"] == qb["id"]:
                stage["status"] = "review"
        self.store.save_event(document)
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn(f"{qb['name']} masih berjalan", refused["error"])

        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["id"] == qb["id"]:
                stage["status"] = "live"
        self.store.save_event(document)
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn("Masih ada race Event yang berjalan", refused["error"])

        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["id"] == qb["id"]:
                stage["status"] = "ready"
            if stage["id"] == qa["id"]:
                stage["status"] = "live"
        self.store.save_event(document)
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-b"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn("sebelum sesi dimulai", refused["error"])

        document = self.store.event("event-1")
        for stage in document["stages"]:
            if stage["id"] in (qa["id"], qb["id"]):
                stage["status"] = "ready"
                stage["active_at"] = None
        self.store.save_event(document)
        self.store.save_event_stage_result("event-1", qb["id"], "c1", [{
            "entry_id": "entry-c", "position": 1, "status": "FIN",
            "best_ms": 9000, "total_ms": 45000, "laps": 5,
        }])
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-1", "stage_id": qa["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn(f"Gamma sudah memiliki hasil di {qb['name']}",
                      refused["error"])
        stored = self.store.event("event-1")
        stored_qb = next(stage for stage in stored["stages"]
                         if stage["id"] == qb["id"])
        self.assertEqual(stored_qb["entry_ids"], ["entry-c"])
        rows = self.store.event_stage_result("event-1", qb["id"])["rows"]
        self.assertEqual([row["entry_id"] for row in rows], ["entry-c"])

        generated2 = self.grouped_qualifying_event("event-2")
        qa2, qb2 = self.grouped_stages(generated2)
        self.store.save_event_stage_result(
            "event-2", qb2["id"], "c1", [], track_id="track-1",
            laps=[{"entry_id": "entry-c", "lap_ms": 9000, "valid": True}])
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-2", "stage_id": qa2["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn(f"Gamma sudah memiliki hasil di {qb2['name']}",
                      refused["error"])

        generated3 = self.grouped_qualifying_event("event-3")
        qa3, qb3 = self.grouped_stages(generated3)
        self.store.save_event_stage_result("event-3", qb3["id"], "c1", [{
            "entry_id": "entry-c", "position": 99, "status": "DNS",
            "best_ms": None, "total_ms": None, "laps": 0,
        }])
        status, moved = self.post("/api/event/stage-entries", {
            "event_id": "event-3", "stage_id": qa3["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 200, moved)
        stages = {stage["id"]: stage for stage in moved["event"]["stages"]}
        self.assertEqual(stages[qa3["id"]]["entry_ids"],
                         ["entry-a", "entry-c"])
        self.assertEqual(stages[qb3["id"]]["entry_ids"], [])
        self.assertEqual(stages[qb3["id"]]["status"], "planned")
        self.assertEqual(
            self.store.event_stage_result("event-3", qb3["id"])["rows"], [])

        document = self.store.event("event-3")
        document["published_at"] = 123.0
        self.store.save_event(document)
        status, refused = self.post("/api/event/stage-entries", {
            "event_id": "event-3", "stage_id": qa3["id"],
            "entry_ids": ["entry-a", "entry-c"],
        })
        self.assertEqual(status, 409, refused)
        self.assertIn("dipublikasikan", refused["error"])

    def test_start_requires_race_checkin_and_manual_checkin_sets_it(self):
        event = self.save_and_generate()
        stage = event["stages"][0]
        self.activate("event-1", stage["id"])

        status, refused = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"],
        })
        self.assertEqual(status, 409, refused)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["missing"], ["Alpha", "Beta"])
        self.assertIn("Belum check-in race: Alpha, Beta", refused["error"])
        self.assertIsNone(self.ctx.active_event)
        self.assertEqual(self.ctx.race.status, "idle")
        stored = self.store.event("event-1")
        self.assertEqual(stored["stages"][0]["status"], "active")

        status, checked = self.post("/api/event/entry-status", {
            "event_id": "event-1", "entry_id": "entry-a",
            "action": "checkin",
        })
        self.assertEqual(status, 200, checked)
        alpha = next(entry for entry in checked["event"]["entries"]
                     if entry["id"] == "entry-a")
        self.assertIsNotNone(alpha["race_checkin_at"])
        self.assertEqual(alpha["status"], "checked_in")
        self.assertEqual(alpha["checkin_source"], "manual")

        status, refused = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"],
        })
        self.assertEqual(status, 409, refused)
        self.assertEqual(refused["missing"], ["Beta"])
        self.assertIn("Belum check-in race: Beta", refused["error"])

        status, checked = self.post("/api/event/checkin", {
            "event_id": "event-1", "action": "checkin",
            "entry_ids": ["entry-b"],
        })
        self.assertEqual(status, 200, checked)
        beta = next(entry for entry in checked["event"]["entries"]
                    if entry["id"] == "entry-b")
        self.assertIsNotNone(beta["race_checkin_at"])

        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"],
        })
        self.assertEqual(status, 200, started)
        self.assertEqual(started["race"]["status"], "countdown")
        self.assertEqual(started["event"]["stages"][0]["status"], "live")
        self.assertEqual((self.ctx.active_event or {}).get("stage_id"),
                         stage["id"])

    def test_time_target_event_stop_never_archives_dnf(self):
        event = self.save_and_generate(self.single_qualifying_event())
        stage = event["stages"][0]
        self.activate("event-1", stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True})
        self.assertEqual(status, 200, started)
        race = self.ctx.race
        race.observe_clock(10000)
        race._go_due = 0
        race.go()
        # entry-a completes one lap; entry-b only crosses the baseline and
        # never completes a lap before the operator stops the session.
        race.catat(11, decoder_ts=11000)
        race.catat(11, decoder_ts=21000)
        race.catat(22, decoder_ts=12000)
        status, stopped = self.post("/api/race/finish",
                                    {"alasan": "Dihentikan operator"})
        self.assertEqual(status, 200, stopped)
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"]})
        self.assertEqual(status, 200, result)
        rows = {row["entry_id"]: row for row in result["result"]["rows"]}
        self.assertEqual(rows["entry-a"]["status"], "FIN")
        self.assertEqual(rows["entry-b"]["status"], "DNQ")
        self.assertFalse(any(row["status"] == "DNF"
                             for row in result["result"]["rows"]))
        status, board = self.get(
            f"/api/event/stage-laps?event_id=event-1&stage_id={stage['id']}")
        self.assertEqual(status, 200, board)
        self.assertTrue(all(row["result_status"] != "DNF"
                            for row in board["board"]))

    def _store_raw_event(self, document, updated_at=1.0):
        with self.store.lock:
            self.store._conn.execute(
                "INSERT INTO event_meet (id, club_id, document_json, updated_at)"
                " VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET"
                " document_json=excluded.document_json, updated_at=excluded.updated_at",
                (document["id"], "", json.dumps(document), float(updated_at)))
            self.store._conn.commit()

    def test_legacy_heat_document_is_rejected_with_clear_message(self):
        # Simulate an Event stored by an older release.
        document = self.event(event_id="legacy-1")
        legacy_format = default_format("3q3f")
        legacy_format["id"] = "2h-final"
        legacy_format["phases"][0]["kind"] = "heat"
        legacy_format["phases"][0]["name"] = "Heat"
        legacy_format["phases"][0]["id"] = "heat"
        document["format"] = legacy_format
        self._store_raw_event(document)

        for path in ("/api/event?id=legacy-1",
                     "/api/event/regulations?id=legacy-1",
                     "/api/event/stage-laps?event_id=legacy-1&stage_id=x"):
            status, body = self.get(path)
            if path.endswith("stage_id=x"):
                # Sesi yang tidak ada tetap 404; dokumen lama ditolak saat
                # board benar-benar dibangun.
                self.assertEqual(status, 404, body)
                continue
            self.assertEqual(status, 400, (path, body))
            self.assertIn("heat / 2h-final", body["error"], path)
            self.assertIn("tidak didukung lagi", body["error"], path)

        status, body = self.post("/api/event/save", {"event": document})
        self.assertEqual(status, 400, body)
        self.assertIn("heat / 2h-final", body["error"])

        status, body = self.post("/api/event/generate-stage",
                                 {"event_id": "legacy-1"})
        self.assertIn(status, (400, 409), body)
        self.assertIn("heat / 2h-final", body["error"])

        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200, listing)
        self.assertIn("legacy-1", [item["id"] for item in listing["events"]])

        # A locked legacy document still reports the legacy format message.
        locked = dict(document, published_at=123.0, status="published")
        self._store_raw_event(locked)
        status, body = self.post("/api/event/save", {"event": locked})
        self.assertEqual(status, 400, body)
        self.assertIn("heat / 2h-final", body["error"])

    def test_reconcile_skips_legacy_event_and_recovers_other_events(self):
        self.save_and_generate()
        stored = self.store.event("event-1")
        stored["stages"][0]["status"] = "live"
        self.store.save_event(stored)
        legacy = self.event(event_id="legacy-reconcile")
        legacy_format = default_format("3q3f")
        legacy_format["id"] = "2h-final"
        legacy_format["phases"][0]["kind"] = "heat"
        legacy["format"] = legacy_format
        legacy["stages"] = [{"id": "old-stage", "status": "live",
                             "class_id": "c1", "phase_id": "heat"}]
        # Sort the legacy document first so the old loop would abort on it.
        self._store_raw_event(legacy, updated_at=1e12)

        self.ctx.reconcile_event_state()

        fixed = self.store.event("event-1")
        self.assertNotEqual(fixed["stages"][0]["status"], "live")
        self.assertEqual(
            self.store.event("legacy-reconcile")["stages"][0]["status"], "live")

    def test_result_rejects_laps_for_entries_outside_the_stage(self):
        event = self.save_and_generate()
        stage_id = event["stages"][0]["id"]
        self.activate("event-1", stage_id)
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage_id, "force": True})
        self.assertEqual(status, 200, started)
        rows = [
            {"entry_id": "entry-a", "position": 1, "status": "FIN",
             "best_ms": 10000, "total_ms": 50000, "laps": 5},
            {"entry_id": "entry-b", "position": 2, "status": "FIN",
             "best_ms": 11000, "total_ms": 55000, "laps": 5},
        ]
        for laps in ("bukan-daftar",
                     [{"entry_id": "ghost", "lap_ms": 9000}],
                     [{"lap_ms": 9000}]):
            status, refused = self.post("/api/event/result", {
                "event_id": "event-1", "stage_id": stage_id,
                "rows": rows, "laps": laps})
            self.assertEqual(status, 400, refused)
            self.assertIn("lap", refused["error"].lower())
        self.assertEqual(self.store.event_stage_results("event-1"), [])
        self.assertEqual(self.store.event_laps("event-1"), [])

    def test_legacy_heat_phase_save_is_rejected(self):
        document = self.event(event_id="legacy-2")
        document["format"] = default_format("3q3f")
        document["format"]["phases"][0]["kind"] = "heat"
        status, body = self.post("/api/event/save", {"event": document})
        self.assertEqual(status, 400, body)
        self.assertIn("heat / 2h-final", body["error"])

    def test_lap_target_event_keeps_dnf_with_enough_laps(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0].update({"sessions": 1, "drop": {"worst": 0},
                                 "target": "laps", "value": 3})
        fmt["phases"][0]["groups"]["min"] = 1
        event = self.save_and_generate(self.event(format_data=fmt))
        stage = event["stages"][0]
        self.activate("event-1", stage["id"])
        status, started = self.post("/api/event/start", {
            "event_id": "event-1", "stage_id": stage["id"], "force": True})
        self.assertEqual(status, 200, started)
        status, result = self.post("/api/event/result", {
            "event_id": "event-1", "stage_id": stage["id"],
            "rows": [
                {"entry_id": "entry-a", "position": 1, "status": "FIN",
                 "best_ms": 10000, "total_ms": 30000, "laps": 3},
                {"entry_id": "entry-b", "position": 2, "status": "DNF",
                 "best_ms": 11000, "total_ms": 22000, "laps": 2},
            ],
        })
        self.assertEqual(status, 200, result)
        rows = {row["entry_id"]: row for row in result["result"]["rows"]}
        self.assertEqual(rows["entry-a"]["status"], "FIN")
        self.assertEqual(rows["entry-b"]["status"], "DNF")


if __name__ == "__main__":
    unittest.main()
