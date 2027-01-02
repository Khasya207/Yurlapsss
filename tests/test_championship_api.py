"""HTTP contract for Championships, Event pause/resume/archive and links."""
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
from app.engine import Engine
from app.events import build_stages, default_format
from app.webapp import AppContext, EventBus, make_handler


class ChampionshipApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.store.set_club(club_id="club-1", name="Club")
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

    def final_format(self, sessions=1):
        fmt = default_format("3q3f")
        final = fmt["phases"][1]
        final["sessions"] = sessions
        final["drop"] = {"worst": 0}
        final["groups"]["min"] = 1
        fmt["phases"] = [final]
        return fmt

    def event_document(self, event_id="event-1", *, status="draft",
                       championship_id=None, sessions=1, published=False):
        fmt = self.final_format(sessions)
        doc = {
            "id": event_id, "club_id": "club-1", "name": "Club Race",
            "date": "2026-12-08", "status": status,
            "championship_id": championship_id,
            "track": {"local_id": "track-1", "name": "Test Track",
                      "location": {"country_code": "ID", "city": "Bandung"}},
            "classes": [{"id": "c1", "name": "1/10 Buggy"}],
            "entries": [
                {"id": "entry-a", "class_id": "c1", "member_id": "member-a",
                 "account_id": "acc-a", "name": "Alpha",
                 "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "member_id": "member-b",
                 "account_id": "acc-b", "name": "Beta",
                 "transponder": "22", "status": "checked_in"},
            ],
            "format": fmt,
        }
        if published:
            doc["published_at"] = 100.0
            doc["results_state"] = "final"
        return doc

    def save_published_event(self, event_id="event-1", championship_id=None):
        doc = self.event_document(event_id, status="completed",
                                  championship_id=championship_id,
                                  published=True)
        doc["stages"] = build_stages(doc)
        saved = self.store.save_event(doc)
        stage = next(item for item in saved["stages"]
                     if item["kind"] == "final")
        self.store.save_event_stage_result(event_id, stage["id"], "c1", [
            {"entry_id": "entry-a", "position": 1, "status": "FIN",
             "best_ms": 10000, "total_ms": 50000, "laps": 5},
            {"entry_id": "entry-b", "position": 2, "status": "FIN",
             "best_ms": 11000, "total_ms": 52000, "laps": 5},
        ])
        return saved

    def test_championship_crud_list_detail_and_publish(self):
        self.save_published_event(championship_id="champ-1")
        self.assertEqual(self.save_published_event("event-2",
                                                   championship_id="champ-1"),
                         self.store.event("event-2"))
        status, saved = self.post("/api/championship/save", {
            "championship": {
                "id": "champ-1", "name": "Series",
                "classes": [{"id": "c1", "name": "1/10 Buggy"}],
                "rules": {"default": {"points_mode": "event_position",
                                      "points_table": [10, 8, 6]}},
            },
        })
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["championship"]["status"], "draft")
        self.assertEqual(saved["summary"]["official_event_count"], 2)
        self.assertEqual(saved["summary"]["event_count"], 2)

        status, listing = self.get("/api/championship/list")
        self.assertEqual(status, 200, listing)
        self.assertEqual([item["id"] for item in listing["championships"]],
                         ["champ-1"])
        self.assertEqual(listing["championships"][0]["flyer_url"], None)

        status, detail = self.get("/api/championship?id=champ-1")
        self.assertEqual(status, 200, detail)
        self.assertEqual(len(detail["linked_events"]), 2)
        self.assertEqual(
            sorted(item["id"] for item in detail["linked_events"]),
            ["event-1", "event-2"])
        self.assertIn("c1", detail["standings"])
        self.assertEqual(len(detail["standings"]["c1"]["matrix"]), 2)

        # Save with an envelope and no id generates a new Championship.
        status, created = self.post("/api/championship/save", {
            "championship": {"name": "Auto", "classes": []}})
        self.assertEqual(status, 200, created)
        self.assertTrue(created["championship"]["id"])

        status, published = self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1"})
        self.assertEqual(status, 200, published)
        self.assertEqual(published["championship"]["status"], "published")
        snapshot = published["championship"]["published_standings"]["c1"]
        self.assertEqual(snapshot["matrix"][0]["name"], "Alpha")
        # Both linked Events are published and count (10 + 10).
        self.assertEqual(snapshot["matrix"][0]["points"], 20)
        self.assertEqual(snapshot["matrix"][1]["points"], 16)
        self.assertEqual(published["summary"]["published_class_count"], 1)

        status, error = self.post("/api/championship/publish", {
            "championship_id": "missing", "class_id": "c1"})
        self.assertEqual(status, 409, error)

        status, unpublished = self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1",
            "published": False})
        self.assertEqual(status, 200, unpublished)
        self.assertEqual(unpublished["championship"]["status"], "draft")
        self.assertEqual(
            unpublished["championship"]["published_standings"], {})

    def test_event_save_validates_championship_link_and_delete_unlinks(self):
        self.post("/api/championship/save", {
            "championship": {"id": "champ-1", "name": "Series",
                             "classes": [{"id": "c1", "name": "Buggy"}]}})
        status, error = self.post("/api/event/save", {
            "event": self.event_document(championship_id="missing")})
        self.assertEqual(status, 400, error)
        self.assertIn("Championship", error["error"])
        status, saved = self.post("/api/event/save", {
            "event": self.event_document(championship_id="champ-1")})
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["event"]["championship_id"], "champ-1")
        status, unlinked = self.post("/api/event/save", {
            "event": dict(saved["event"], championship_id=None)})
        self.assertEqual(status, 200, unlinked)
        self.assertIsNone(unlinked["event"]["championship_id"])
        # Relink, then deleting the Championship clears the Event field.
        status, linked = self.post("/api/event/save", {
            "event": dict(unlinked["event"], championship_id="champ-1")})
        self.assertEqual(status, 200, linked)
        status, deleted = self.post("/api/championship/delete",
                                    {"championship_id": "champ-1"})
        self.assertEqual(status, 200, deleted)
        self.assertEqual(deleted["deleted"], "champ-1")
        self.assertIsNone(self.store.event("event-1")["championship_id"])
        self.assertIsNone(self.store.championship("champ-1"))

    def test_finalized_event_metadata_link_refreshes_published_standings(self):
        self.save_published_event("event-1")
        self.save_published_event("event-2")
        status, saved = self.post("/api/championship/save", {
            "championship": {
                "id": "champ-1", "name": "Series",
                "classes": [{"id": "c1", "name": "1/10 Buggy"}],
                "rules": {"default": {"points_mode": "event_position",
                                      "points_table": [10, 8, 6]}},
            },
        })
        self.assertEqual(status, 200, saved)

        class FakeCloud:
            def __init__(self):
                self.wake = threading.Event()

        cloud = FakeCloud()
        self.ctx._cloud = cloud
        status, linked = self.post("/api/event/metadata", {
            "event_id": "event-1", "championship_id": "champ-1",
            "name": "Round One"})
        self.assertEqual(status, 200, linked)
        self.assertEqual(linked["event"]["name"], "Round One")
        self.assertTrue(cloud.wake.is_set())
        cloud.wake.clear()

        status, published = self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1"})
        self.assertEqual(status, 200, published)
        snapshot = published["championship"]["published_standings"]["c1"]
        self.assertEqual([item["id"] for item in snapshot["events"]],
                         ["event-1"])
        self.assertEqual(snapshot["events"][0]["name"], "Round One")
        self.assertEqual(snapshot["matrix"][0]["name"], "Alpha")
        self.assertEqual(snapshot["matrix"][0]["points"], 10)
        self.assertEqual(snapshot["matrix"][1]["points"], 8)
        cloud.wake.clear()

        # A second finalized Event can be linked after publication; the
        # published Championship snapshot refreshes immediately.
        status, linked = self.post("/api/event/metadata", {
            "event_id": "event-2", "championship_id": "champ-1",
            "name": "Round Two"})
        self.assertEqual(status, 200, linked)
        self.assertTrue(cloud.wake.is_set())
        status, detail = self.get("/api/championship?id=champ-1")
        self.assertEqual(status, 200, detail)
        snapshot = detail["championship"]["published_standings"]["c1"]
        self.assertEqual(sorted(item["id"] for item in snapshot["events"]),
                         ["event-1", "event-2"])
        self.assertEqual(
            {item["id"]: item["name"] for item in snapshot["events"]},
            {"event-1": "Round One", "event-2": "Round Two"})
        self.assertEqual(snapshot["matrix"][0]["points"], 20)
        self.assertEqual(snapshot["matrix"][1]["points"], 16)
        self.assertEqual(detail["summary"]["official_event_count"], 2)

        # Renaming a linked final Event refreshes the snapshot metadata too.
        status, renamed = self.post("/api/event/metadata", {
            "event_id": "event-1", "name": "Round One Final"})
        self.assertEqual(status, 200, renamed)
        status, detail = self.get("/api/championship?id=champ-1")
        snapshot = detail["championship"]["published_standings"]["c1"]
        self.assertEqual(
            {item["id"]: item["name"] for item in snapshot["events"]},
            {"event-1": "Round One Final", "event-2": "Round Two"})
        self.assertEqual(snapshot["matrix"][0]["points"], 20)

        # Unlinking a finalized Event removes it from the official standings.
        status, unlinked = self.post("/api/event/metadata", {
            "event_id": "event-2", "championship_id": None})
        self.assertEqual(status, 200, unlinked)
        self.assertIsNone(unlinked["event"]["championship_id"])
        status, detail = self.get("/api/championship?id=champ-1")
        snapshot = detail["championship"]["published_standings"]["c1"]
        self.assertEqual([item["id"] for item in snapshot["events"]],
                         ["event-1"])
        self.assertEqual(snapshot["matrix"][0]["points"], 10)
        self.assertEqual(snapshot["matrix"][1]["points"], 8)
        self.assertEqual(detail["summary"]["official_event_count"], 1)

    def test_championship_flyer_upload_requires_local_login_and_calls_cloud(self):
        self.post("/api/championship/save", {
            "championship": {"id": "champ-1", "name": "Series",
                             "classes": [{"id": "c1", "name": "Buggy"}]}})

        class FakeCloud:
            def __init__(self):
                self.state = {}
                self.wake = threading.Event()
                self.uploads = []

            def upload_championship_flyer(self, championship_id, blob,
                                          content_type):
                self.uploads.append((championship_id, blob, content_type))
                return "https://cdn.example.test/flyer.png"

        cloud = FakeCloud()
        self.ctx._cloud = cloud
        payload = {"championship_id": "champ-1",
                   "content_type": "image/png",
                   "data": base64.b64encode(b"png-bytes").decode()}
        status, error = self.post("/api/championship/flyer", payload)
        self.assertEqual(status, 401, error)
        self.assertEqual(cloud.uploads, [])

        cloud.state = {"refresh_token": "token", "selected_club": "club-1"}
        status, uploaded = self.post("/api/championship/flyer", payload)
        self.assertEqual(status, 200, uploaded)
        self.assertEqual(uploaded["url"],
                         "https://cdn.example.test/flyer.png")
        self.assertEqual(cloud.uploads,
                         [("champ-1", b"png-bytes", "image/png")])

        payload["content_type"] = "image/gif"
        status, error = self.post("/api/championship/flyer", payload)
        self.assertEqual(status, 400, error)

    def test_pause_resume_between_sessions_and_release_locks(self):
        doc = self.event_document(sessions=2)
        doc["stages"] = build_stages(doc)
        saved = self.store.save_event(doc)
        first, second = saved["stages"][0], saved["stages"][1]

        status, paused = self.post("/api/event/pause", {"event_id": "event-1"})
        self.assertEqual(status, 200, paused)
        self.assertEqual(paused["event"]["status"], "paused")
        self.assertEqual(
            [stage["status"] for stage in paused["event"]["stages"]],
            ["ready", "planned"])

        status, resumed = self.post("/api/event/resume", {"event_id": "event-1"})
        self.assertEqual(status, 200, resumed)
        self.assertEqual(resumed["event"]["status"], "scheduled")

        # Selecting a stage is released by pause.
        self.assertEqual(self.post("/api/event/activate", {
            "event_id": "event-1", "stage_id": first["id"]})[0], 200)
        self.assertEqual(self.ctx.event_stage["stage_id"], first["id"])
        self.store.save_event_stage_result("event-1", first["id"], "c1", [
            {"entry_id": "entry-a", "position": 1, "status": "FIN",
             "best_ms": 10000, "total_ms": 50000, "laps": 5},
        ])
        current = self.store.event("event-1")
        current["stages"][0].update({"status": "saved", "result_id": "r1"})
        self.store.save_event(current)
        status, paused = self.post("/api/event/pause", {"event_id": "event-1"})
        self.assertEqual(status, 200, paused)
        self.assertIsNone(self.ctx.event_stage)
        self.assertEqual(paused["event"]["status"], "paused")
        self.assertEqual(paused["event"]["stages"][1]["status"], "ready")

        # With saved progress resume returns to running, not scheduled.
        status, resumed = self.post("/api/event/resume", {"event_id": "event-1"})
        self.assertEqual(status, 200, resumed)
        self.assertEqual(resumed["event"]["status"], "running")

        # An Event actively running timing cannot be paused.
        self.ctx.active_event = {"event_id": "event-1", "stage_id": second["id"]}
        status, error = self.post("/api/event/pause", {"event_id": "event-1"})
        self.assertEqual(status, 409, error)
        self.assertIn("sesi timing", error["error"])

    def test_archive_available_from_every_status_and_releases_timing(self):
        statuses = ("draft", "registration", "registration_closed",
                    "scheduled", "paused", "running", "completed")
        for index, status_value in enumerate(statuses):
            doc = self.event_document(f"event-{index}", status=status_value)
            doc["stages"] = build_stages(doc)
            if status_value == "paused":
                # Paused keeps its planned/unstarted stages.
                doc["status"] = "paused"
            saved = self.store.save_event(doc)
            self.assertEqual(saved["status"], status_value)

        class FakeRace:
            def __init__(self):
                self.status = "live"
                self.calls = []

            def selesai(self, reason):
                self.calls.append(("selesai", reason))
                self.status = "done"

            def buang(self):
                self.calls.append(("buang",))

            def reset(self):
                self.calls.append(("reset",))
                self.status = "idle"

            def _track(self):
                return None

            def set_track(self, track_id):
                self.track_id = track_id

        fake_race = FakeRace()
        self.ctx._race = fake_race
        running = self.store.event("event-5")
        running_stage = running["stages"][0]
        running_stage["status"] = "live"
        self.ctx.active_event = {"event_id": "event-5",
                                 "stage_id": running_stage["id"]}
        self.ctx.event_stage = {"event_id": "event-5",
                                "stage_id": running_stage["id"]}
        self.ctx.event_checkin = {"event_id": "event-5", "until": 1e18}

        for index in range(len(statuses)):
            status, archived = self.post("/api/event/archive", {
                "event_id": f"event-{index}", "archived": True})
            self.assertEqual(status, 200, archived)
            self.assertTrue(archived["archived"])
            self.assertTrue(self.store.event(f"event-{index}")["archived_at"])

        self.assertIsNone(self.ctx.active_event)
        self.assertIsNone(self.ctx.event_stage)
        self.assertIsNone(self.ctx.event_checkin)
        self.assertEqual(fake_race.status, "idle")
        self.assertIn(("selesai", "Event ditutup"), fake_race.calls)
        self.assertIn(("reset",), fake_race.calls)
        archived_running = self.store.event("event-5")
        stage = archived_running["stages"][0]
        self.assertEqual(stage["status"], "ready")

        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200, listing)
        self.assertEqual(len(listing["events"]), 0)
        self.assertEqual(len(listing["archived_events"]), len(statuses))

        for index in range(len(statuses)):
            status, restored = self.post("/api/event/archive", {
                "event_id": f"event-{index}", "archived": False})
            self.assertEqual(status, 200, restored)
            self.assertFalse(self.store.event(f"event-{index}")["archived_at"])
        status, listing = self.get("/api/event/list")
        self.assertEqual(len(listing["archived_events"]), 0)
        self.assertEqual(len(listing["events"]), len(statuses))

    def test_archive_event_refreshes_published_championship(self):
        self.save_published_event(championship_id="champ-1")
        self.post("/api/championship/save", {
            "championship": {"id": "champ-1", "name": "Series",
                             "classes": [{"id": "c1", "name": "1/10 Buggy"}],
                             "rules": {"default": {"points_mode": "event_position",
                                                   "points_table": [10, 8]}}}})
        self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1"})
        status, archived = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": True})
        self.assertEqual(status, 200, archived)
        snapshot = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(snapshot["events"], [])
        self.assertEqual(snapshot["matrix"], [])
        status, restored = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": False})
        self.assertEqual(status, 200, restored)
        snapshot = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(len(snapshot["events"]), 1)
        self.assertEqual(len(snapshot["matrix"]), 2)


if __name__ == "__main__":
    unittest.main()
