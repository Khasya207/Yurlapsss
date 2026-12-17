"""Cloud Championship sync, flyer upload and Event championship_id mapping."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from app.cloud import CloudService
from app.cloud_championships import (remote_championship_id,
                                     sync_championships)
from app.cloud_events import _cloud_document, remote_event_id
from app.club import ClubStore
from app.events import build_stages, default_format
from app.championships import publish_championship_class
from app.race_upload import UploadError


CLUB = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


class FakeClient:
    def __init__(self):
        self.championships = {}
        self.events = {}
        self.tombstones = []
        self.deleted = []
        self.calls = []
        self.conflict_next = None
        self.delete_conflicts = 0

    def _request(self, path, method="GET", payload=None, **kwargs):
        self.calls.append((path, method, payload))
        if path.startswith("/rest/v1/club_championships?"):
            return list(self.championships.values())
        if path.startswith("/rest/v1/club_events?"):
            return list(self.events.values())
        if path.startswith("/rest/v1/club_event_tombstones?"):
            return list(self.tombstones)
        if path == "/rest/v1/rpc/save_club_championship":
            rid = payload["p_championship_id"]
            if self.conflict_next is not None:
                current = self.conflict_next
                self.conflict_next = None
                if current and current.get("id") in self.championships:
                    self.championships[current["id"]]["revision"] = int(
                        current.get("revision") or 0)
                return {"conflict": True, "current": current}
            current = self.championships.get(rid)
            if (current is None and payload["p_base_revision"] != 0) or (
                    current is not None
                    and int(current["revision"]) != int(payload["p_base_revision"])):
                return {"conflict": True, "current": current}
            revision = 1 if current is None else int(current["revision"]) + 1
            record = {"id": rid, "club_id": payload["p_club_id"],
                      "revision": revision,
                      "document": payload["p_document"]}
            self.championships[rid] = record
            return {"record": record}
        if path == "/rest/v1/rpc/delete_club_championship":
            rid = payload["p_championship_id"]
            current = self.championships.get(rid)
            if self.delete_conflicts > 0:
                self.delete_conflicts -= 1
                return {"conflict": True, "current": current}
            if current is not None and int(current["revision"]) != int(
                    payload["p_base_revision"]):
                return {"conflict": True, "current": current}
            self.championships.pop(rid, None)
            self.deleted.append(rid)
            return {"deleted": rid,
                    "revision": int((current or {}).get("revision") or 0) + 1}
        raise AssertionError("unexpected request: " + path)


class ChampionshipSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.store.set_club(club_id=CLUB, name="Club", role="leader")
        fmt = default_format("3q3f")
        final = fmt["phases"][1]
        final["sessions"] = 1
        final["drop"] = {"worst": 0}
        final["groups"]["min"] = 1
        fmt["phases"] = [final]
        event = {
            "id": "event-local", "club_id": CLUB, "name": "Round 1",
            "date": "2026-01-01", "status": "completed",
            "championship_id": "champ-local",
            "published_at": 100.0, "results_state": "final",
            "track": {"local_id": "track-1", "name": "Track"},
            "classes": [{"id": "c1", "name": "Buggy"}],
            "entries": [
                {"id": "entry-a", "class_id": "c1", "account_id": "acc-a",
                 "member_id": "mem-a", "name": "Alpha",
                 "transponder": "1", "status": "checked_in"},
            ],
            "format": fmt,
        }
        event["stages"] = build_stages(event)
        saved = self.store.save_event(event)
        self.store.save_event_stage_result(
            "event-local", saved["stages"][0]["id"], "c1",
            [{"entry_id": "entry-a", "position": 1, "status": "FIN",
              "best_ms": 10000, "total_ms": 50000, "laps": 5}])
        self.store.save_championship({
            "id": "champ-local", "name": "Series", "club_id": CLUB,
            "classes": [{"id": "c1", "name": "Buggy"}],
            "rules": {"default": {"points_mode": "event_position",
                                  "points_table": [10, 8]}},
        })
        publish_championship_class(self.store, "champ-local", "c1", True)

    def _row(self):
        return dict(self.store._conn.execute(
            "SELECT * FROM championship_meet WHERE id='champ-local'"
        ).fetchone())

    def test_push_maps_internal_event_ids_and_round_trips_cleanly(self):
        client = FakeClient()
        self.assertEqual(sync_championships(self.store, CLUB, client), 1)
        rid = remote_championship_id(CLUB, "champ-local")
        self.assertIn(rid, client.championships)
        record = client.championships[rid]
        document = record["document"]
        self.assertEqual(document["id"], rid)
        self.assertEqual(document["club_id"], CLUB)
        self.assertEqual(document["status"], "published")
        snapshot = document["published_standings"]["c1"]
        remote_event = remote_event_id(CLUB, "event-local")
        self.assertEqual([item["id"] for item in snapshot["events"]],
                         [remote_event])
        self.assertEqual(snapshot["columns"][0]["key"], remote_event)
        self.assertEqual(snapshot["groups"][0]["key"], remote_event)
        self.assertEqual(snapshot["groups"][0]["stages"][0]["id"], remote_event)
        self.assertEqual(snapshot["groups"][0]["stages"][0]["event_id"],
                         remote_event)
        self.assertIn(remote_event, snapshot["matrix"][0]["cells"])
        self.assertEqual(
            snapshot["matrix"][0]["rounds"][0]["stage_id"], remote_event)
        self.assertEqual(snapshot["matrix"][0]["cells"][remote_event]["event_id"],
                         remote_event)
        row = self._row()
        self.assertEqual(row["remote_revision"], 1)
        self.assertEqual(row["synced_revision"],
                         self.store.championship("champ-local")["revision"])
        self.assertIsNone(row["sync_error"])
        # Clean revision is not uploaded again.
        self.assertEqual(sync_championships(self.store, CLUB, client), 0)
        pushes = [call for call in client.calls
                  if call[0].endswith("save_club_championship")]
        self.assertEqual(len(pushes), 1)

    def test_local_edit_conflict_retries_with_remote_revision(self):
        client = FakeClient()
        sync_championships(self.store, CLUB, client)
        rid = remote_championship_id(CLUB, "champ-local")
        client.championships[rid]["revision"] = 5
        doc = dict(self.store.championship("champ-local"))
        doc["name"] = "Series Updated"
        self.store.save_championship(doc)
        # The remote advances between the listing request and the save.
        client.conflict_next = {"id": rid, "club_id": CLUB, "revision": 8,
                                "document": client.championships[rid]["document"]}
        self.assertEqual(sync_championships(self.store, CLUB, client), 1)
        pushes = [call for call in client.calls
                  if call[0].endswith("save_club_championship")]
        self.assertEqual([call[2]["p_base_revision"] for call in pushes[-2:]],
                         [5, 8])
        self.assertEqual(client.championships[rid]["revision"], 9)
        self.assertEqual(client.championships[rid]["document"]["name"],
                         "Series Updated")
        row = self._row()
        self.assertEqual(row["remote_revision"], 9)
        self.assertIsNone(row["sync_error"])

    def test_deleted_championship_uses_pending_delete_with_conflict_retry(self):
        client = FakeClient()
        sync_championships(self.store, CLUB, client)
        rid = remote_championship_id(CLUB, "champ-local")
        self.assertTrue(self.store.delete_championship("champ-local"))
        client.delete_conflicts = 1
        self.assertEqual(sync_championships(self.store, CLUB, client), 0)
        self.assertEqual(client.deleted, [rid])
        self.assertNotIn(rid, client.championships)
        self.assertIsNone(self.store._conn.execute(
            "SELECT id FROM championship_delete WHERE id='champ-local'"
        ).fetchone())
        deletes = [call for call in client.calls
                   if call[0].endswith("delete_club_championship")]
        self.assertEqual(len(deletes), 2)

    def test_event_cloud_document_maps_championship_id(self):
        payload = _cloud_document(self.store, CLUB, {
            "id": "event-local", "club_id": CLUB, "name": "Round",
            "championship_id": "champ-local",
        })
        self.assertEqual(payload["id"], remote_event_id(CLUB, "event-local"))
        self.assertEqual(payload["championship_id"],
                         remote_championship_id(CLUB, "champ-local"))
        self.assertEqual(payload["championship_id"],
                         str(uuid.uuid5(uuid.UUID(CLUB),
                                        "yurlaps-championship:champ-local")))
        bare = _cloud_document(self.store, CLUB, {
            "id": "event-2", "club_id": CLUB, "name": "Bare"})
        self.assertIsNone(bare["championship_id"])


USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class ChampionshipFlyerUploadTests(unittest.TestCase):
    def test_uploads_flyer_under_users_storage_folder(self):
        uploads = []

        class StorageClient:
            def upload_bytes(self, path, data, content_type):
                uploads.append((path, data, content_type))
                return {}

            def public_storage_url(self, path):
                return "https://example.test/storage/v1/object/public/" + path

        with tempfile.TemporaryDirectory() as temp:
            service = CloudService(
                temp, client_factory=lambda *args: StorageClient())
            service.state = {
                "project_url": service.url,
                "user_id": USER,
                "selected_club": CLUB,
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_at": time.time() + 3600,
            }
            url = service.upload_championship_flyer(
                "champ-local", b"png-bytes", "image/png")
        self.assertEqual(len(uploads), 1)
        path, data, content_type = uploads[0]
        self.assertTrue(path.startswith(
            f"avatars/{USER}/championship-{CLUB}-champ-local-flyer-"), path)
        self.assertTrue(path.endswith(".png"), path)
        self.assertEqual(data, b"png-bytes")
        self.assertEqual(content_type, "image/png")
        self.assertEqual(
            url, "https://example.test/storage/v1/object/public/" + path)

    def test_requires_login(self):
        with tempfile.TemporaryDirectory() as temp:
            service = CloudService(temp)
            with self.assertRaises(UploadError) as raised:
                service.upload_championship_flyer(
                    "champ-local", b"x", "image/png")
        self.assertEqual(raised.exception.status, 401)


if __name__ == "__main__":
    unittest.main()
