"""Cloud Event sync: push revisions and merge website registrations."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from app.cloud import CloudService
from app.cloud_events import merge_remote_event, remote_event_id, sync_events
from app.club import ClubStore
from app.events import entry_needs_approval
from app.race_upload import UploadError


CLUB = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


class FakeClient:
    def __init__(self, remote=None):
        self.remote = remote or {}
        self.tombstones = []
        self.calls = []
        self.conflict_next = None

    def _request(self, path, method="GET", payload=None, **kwargs):
        self.calls.append((path, method, payload))
        if path.startswith("/rest/v1/club_events?"):
            return list(self.remote.values())
        if path.startswith("/rest/v1/club_event_tombstones?"):
            return list(self.tombstones)
        if path == "/rest/v1/rpc/set_club_event_archive":
            rid = payload["p_event_id"]
            current = dict(self.remote[rid])
            archived = bool(payload["p_archived"])
            current["archived_at"] = "2026-12-14T00:00:00+00:00" if archived else None
            current["archived_by"] = "user-1" if archived else None
            self.remote[rid] = current
            return {key: current.get(key) for key in (
                "id", "club_id", "revision", "archived_at", "archived_by")}
        if path == "/rest/v1/rpc/save_club_event":
            if self.conflict_next is not None:
                current = self.conflict_next
                self.conflict_next = None
                return {"conflict": True, "current": current}
            rid = payload["p_event_id"]
            current = self.remote.get(rid)
            if (current is None and payload["p_base_revision"] != 0) or (
                    current is not None
                    and int(current["revision"]) != int(payload["p_base_revision"])):
                return {"conflict": True, "current": current}
            revision = 1 if current is None else int(current["revision"]) + 1
            record = {"id": rid, "club_id": payload["p_club_id"],
                      "revision": revision, "document": payload["p_document"]}
            self.remote[rid] = record
            return {"record": record}
        raise AssertionError("unexpected request: " + path)


def _document(entry_id="entry-local", name="Local", transponder="11"):
    return {
        "schema_version": 1, "id": "event-local", "club_id": CLUB,
        "name": "Series", "date": "2026-12-08", "status": "registration",
        "track": {"local_id": "track-1", "remote_id": None, "name": "Track",
                  "location": {"country_code": "ID"}},
        "championship_id": None,
        "classes": [{"id": "c1", "name": "Buggy"}],
        "entries": [{"id": entry_id, "class_id": "c1", "member_id": "member-1",
                     "account_id": None, "name": name, "nick": "",
                     "tts_name": "", "transponder": transponder,
                     "car_class": "", "car_brand": "", "status": "checked_in",
                     "source": "local", "seed": None}],
        "format": {
            "name": "3Q + 3F", "phases": [{
                "id": "q", "name": "Kualifikasi", "kind": "qualifying",
                "enabled": True, "sessions": 1, "target": "time", "value": 300,
                "rank": "best",
                "points": {"mode": "none", "table": [], "tq_bonus": 0,
                           "count": False, "final_order": "overall"},
                "groups": {"mode": "auto", "min": 1, "max": 8, "count": None,
                           "distribution": "snake"},
                "seed": {"mode": "registration", "best_of": None,
                         "tiebreak": ["points", "wins", "best_lap"]},
                "advance": {"mode": "all", "top_n": 1, "fastest": 0},
                "drop": {"worst": 0, "dns": True, "dnf": True, "dsq": False},
            }],
        },
        "stages": [], "standings": [], "published_standings": [],
        "published_stages": [], "published_best_laps": [],
        "published_at": None, "revision": 0,
    }


def _remote_entry(entry_id="entry-web", name="Web Driver", account="acc-1"):
    return {"id": entry_id, "class_id": "c1", "member_id": account,
            "account_id": account, "name": name, "nick": "Web",
            "tts_name": "", "transponder": "99", "car_class": "Buggy",
            "car_brand": "Brand", "status": "registered", "source": "guest",
            "seed": None}


class EventSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.store.set_club(club_id=CLUB, name="Club", role="leader")
        self.store.save_member({"id": "member-1", "name": "Local",
                                "transponder": [11]})
        self.event = self.store.save_event(_document())

    def _row(self):
        return dict(self.store._conn.execute(
            "SELECT * FROM event_meet WHERE id='event-local'").fetchone())

    def test_push_uses_stable_remote_id_and_tracks_revisions(self):
        client = FakeClient()
        self.assertEqual(sync_events(self.store, CLUB, client), 1)
        rid = remote_event_id(CLUB, "event-local")
        self.assertIn(rid, client.remote)
        self.assertEqual(client.remote[rid]["document"]["club_id"], CLUB)
        self.assertEqual(client.remote[rid]["document"]["id"], rid)
        self.assertEqual(client.remote[rid]["document"]["track"]["remote_id"],
                         str(uuid.uuid5(uuid.UUID(CLUB), "track:track-1")))
        row = self._row()
        self.assertEqual(row["remote_revision"], 1)
        self.assertEqual(row["synced_revision"], self.event["revision"])
        # A clean Event is not uploaded again.
        self.assertEqual(sync_events(self.store, CLUB, client), 0)
        self.assertEqual(len([call for call in client.calls
                              if call[0].endswith("save_club_event")]), 1)

    def test_remote_registration_merges_and_becomes_a_local_member(self):
        rid = remote_event_id(CLUB, "event-local")
        remote_document = _document()
        remote_document["id"] = rid
        remote_document["entries"].append(_remote_entry())
        client = FakeClient({rid: {"id": rid, "club_id": CLUB, "revision": 2,
                                   "document": remote_document}})
        self.assertEqual(sync_events(self.store, CLUB, client), 1)
        local = self.store.event("event-local")
        self.assertEqual(len(local["entries"]), 2)
        remote_entry = next(entry for entry in local["entries"]
                            if entry["id"] == "entry-web")
        # Old rows may say guest/cloud; sync always exposes them as online so
        # the operator sees the pending approval badge.
        self.assertEqual(remote_entry["source"], "online")
        self.assertTrue(entry_needs_approval(remote_entry))
        self.assertTrue(remote_entry["member_id"].startswith("web-event-"))
        member = self.store.member_for_transponder("99")
        self.assertIsNotNone(member)
        self.assertEqual(member["id"], remote_entry["member_id"])
        self.assertEqual(len(client.remote[rid]["document"]["entries"]), 2)
        self.assertEqual(self._row()["synced_revision"], local["revision"])

    def test_remote_withdrawal_updates_local_registration(self):
        rid = remote_event_id(CLUB, "event-local")
        remote_document = _document()
        remote_document["id"] = rid
        remote_document["entries"].append(_remote_entry())
        client = FakeClient({rid: {"id": rid, "club_id": CLUB, "revision": 2,
                                   "document": remote_document}})
        sync_events(self.store, CLUB, client)
        withdrawn = client.remote[rid]["document"]
        withdrawn = json.loads(json.dumps(withdrawn))
        withdrawn["entries"][-1]["status"] = "withdrawn"
        client.remote[rid] = {"id": rid, "club_id": CLUB,
                              "revision": client.remote[rid]["revision"] + 1,
                              "document": withdrawn}
        sync_events(self.store, CLUB, client)
        local = self.store.event("event-local")
        entry = next(item for item in local["entries"]
                     if item["id"] == "entry-web")
        self.assertEqual(entry["status"], "withdrawn")

    def test_conflict_merges_and_retries_with_the_remote_base(self):
        rid = remote_event_id(CLUB, "event-local")
        remote_document = _document()
        remote_document["id"] = rid
        remote_document["entries"].append(_remote_entry())
        client = FakeClient()
        client.conflict_next = {"id": rid, "club_id": CLUB, "revision": 7,
                                "document": remote_document}
        self.assertEqual(sync_events(self.store, CLUB, client), 0)
        row = self._row()
        self.assertEqual(row["remote_revision"], 7)
        self.assertEqual(row["synced_revision"], 0)
        self.assertIsNone(row["sync_error"])
        self.assertEqual(len(self.store.event("event-local")["entries"]), 2)
        client.remote[rid] = {"id": rid, "club_id": CLUB, "revision": 7,
                              "document": remote_document}
        self.assertEqual(sync_events(self.store, CLUB, client), 1)
        self.assertEqual(client.remote[rid]["revision"], 8)

    def test_local_archive_and_restore_reach_the_cloud(self):
        client = FakeClient()
        sync_events(self.store, CLUB, client)
        rid = remote_event_id(CLUB, "event-local")
        self.assertTrue(self.store.archive_event(
            "event-local", True, archived_by="user-1"))
        self.assertEqual(sync_events(self.store, CLUB, client), 0)
        self.assertTrue(client.remote[rid]["archived_at"])
        self.assertEqual(self._row()["archive_dirty"], 0)

        self.assertTrue(self.store.archive_event("event-local", False))
        sync_events(self.store, CLUB, client)
        self.assertIsNone(client.remote[rid]["archived_at"])
        self.assertIsNone(self._row()["archived_at"])
        self.assertEqual(self._row()["archive_dirty"], 0)

    def test_remote_archive_is_adopted_without_overwriting_the_document(self):
        client = FakeClient()
        sync_events(self.store, CLUB, client)
        rid = remote_event_id(CLUB, "event-local")
        client.remote[rid] = {
            **client.remote[rid],
            "archived_at": "2026-12-14T00:00:00+00:00",
            "archived_by": "user-2",
        }
        sync_events(self.store, CLUB, client)
        local = self.store.event("event-local")
        self.assertIsNotNone(local["archived_at"])
        self.assertEqual(local["archived_by"], "user-2")
        self.assertEqual(local["name"], "Series")

        # A stale local edit must not overwrite the immutable archived snapshot.
        changed = dict(local)
        changed["name"] = "Local-only edit"
        self.store.save_event(changed)
        sync_events(self.store, CLUB, client)
        self.assertEqual(client.remote[rid]["document"]["name"], "Series")

    def test_tombstone_removes_the_local_copy(self):
        client = FakeClient()
        sync_events(self.store, CLUB, client)
        rid = remote_event_id(CLUB, "event-local")
        client.tombstones.append({"event_id": rid, "club_id": CLUB})
        sync_events(self.store, CLUB, client)
        self.assertIsNone(self.store.event("event-local"))
        self.assertIsNone(self.store._conn.execute(
            "SELECT 1 FROM event_meet WHERE id='event-local'").fetchone())


USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class EventFlyerUploadTests(unittest.TestCase):
    def test_uploads_a_local_event_id_to_the_users_storage_folder(self):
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
            url = service.upload_event_flyer(
                "event-local", b"png-bytes", "image/png")

        self.assertEqual(len(uploads), 1)
        path, data, content_type = uploads[0]
        self.assertTrue(path.startswith(
            f"avatars/{USER}/event-{CLUB}-event-local-flyer-"), path)
        self.assertTrue(path.endswith(".png"), path)
        self.assertEqual(data, b"png-bytes")
        self.assertEqual(content_type, "image/png")
        self.assertEqual(
            url, "https://example.test/storage/v1/object/public/" + path)

    def test_requires_a_logged_in_session(self):
        with tempfile.TemporaryDirectory() as temp:
            service = CloudService(temp)
            with self.assertRaises(UploadError) as raised:
                service.upload_event_flyer("event-local", b"x", "image/png")
        self.assertEqual(raised.exception.status, 401)


if __name__ == "__main__":
    unittest.main()
