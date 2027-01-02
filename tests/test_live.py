import unittest

from app.live import live_payload


class LivePayloadTests(unittest.TestCase):
    def test_quick_has_priority_and_omits_private_fields(self):
        race = {"status": "live", "cfg": {"name": "Race", "target": "time", "value": 300},
                "track": {"id": "track-1", "name": "Tandem"},
                "elapsed_ms": 12345, "sisa_ms": 287655,
                "klasemen": [{"pos": 1, "name": "Alice", "transponder": "SECRET",
                              "account_id": "PRIVATE", "n_lap": 2, "best_ms": 12000,
                              "terakhir_ms": 12400, "total_ms": 25000}]}
        practice = {"active_sessions": [{"drivers": [{"name": "Bob", "transponder": "HIDDEN"}]}]}
        mode, payload = live_payload(race, practice, now=1000)
        self.assertEqual(mode, "quick")
        self.assertEqual(payload["track"], {"id": "track-1", "name": "Tandem"})
        self.assertIsNone(payload["event"])
        self.assertIsNone(payload["stage"])
        self.assertEqual(payload["target"], {"type": "time", "value": 300})
        self.assertEqual(payload["elapsed_ms"], 12345)
        self.assertEqual(payload["remaining_ms"], 287655)
        self.assertEqual(payload["server_time"], 1000)
        self.assertEqual(payload["rows"][0]["name"], "Alice")
        self.assertEqual(payload["rows"][0]["total_ms"], 25000)
        self.assertEqual(payload["rows"][0]["last_lap_ms"], 12400)
        self.assertNotIn("SECRET", str(payload))
        self.assertNotIn("PRIVATE", str(payload))

    def test_event_context_and_countdown(self):
        race = {"status": "countdown", "cfg": {"name": "Q1A", "target": "laps", "value": 5},
                "track": {"id": "track-1", "name": "Tandem"},
                "countdown_remaining_ms": 3200, "klasemen": []}
        event = {"event_id": "event-1", "event_name": "Smoke Race",
                 "stage_id": "stage-1", "stage_name": "Q1A",
                 "class_name": "1/10 Buggy", "kind": "qualifying", "group": "A"}
        mode, payload = live_payload(race, {}, active_event=event, now=1000)
        self.assertEqual(mode, "event")
        self.assertEqual(payload["event"], {"id": "event-1", "name": "Smoke Race"})
        self.assertEqual(payload["stage"]["name"], "Q1A")
        self.assertEqual(payload["stage"]["class_name"], "1/10 Buggy")
        self.assertEqual(payload["stage"]["group"], "A")
        self.assertEqual(payload["target"], {"type": "laps", "value": 5})
        self.assertEqual(payload["countdown_remaining_ms"], 3200)
        self.assertAlmostEqual(payload["countdown_ends_at"], 1003.2)

    def test_row_keys_are_stable_opaque_and_do_not_leak_private_ids(self):
        def race_payload(pos, uid, transponder):
            return {"status": "live", "cfg": {"name": "Race"},
                    "klasemen": [{"uid": uid, "pos": pos, "name": "Alice",
                                  "transponder": transponder,
                                  "account_id": "ACCOUNT-SECRET",
                                  "n_lap": 2, "best_ms": 12000,
                                  "terakhir_ms": 12400, "total_ms": 25000}]}

        _, first = live_payload(race_payload(1, "DRIVER-SECRET-UID", "TP-SECRET"), {})
        _, again = live_payload(race_payload(1, "DRIVER-SECRET-UID", "TP-SECRET"), {})
        _, moved = live_payload(race_payload(2, "DRIVER-SECRET-UID", "TP-SECRET"), {})
        _, other = live_payload(race_payload(1, "OTHER-SECRET-UID", "TP-SECRET"), {})
        key = first["rows"][0]["key"]
        self.assertRegex(key, r"^[0-9a-f]{16}$")
        self.assertEqual(key, again["rows"][0]["key"])
        # Position changes keep the same identity; another driver differs.
        self.assertEqual(key, moved["rows"][0]["key"])
        self.assertNotEqual(key, other["rows"][0]["key"])
        for secret in ("DRIVER-SECRET-UID", "TP-SECRET", "ACCOUNT-SECRET",
                       "OTHER-SECRET-UID"):
            self.assertNotIn(secret, str(first))

        practice = {"active_sessions": [{
            "session_id": "ps-1",
            "drivers": [{"driver_id": "PRACTICE-SECRET-ID", "name": "Bob",
                         "transponder": "TP-SECRET", "n_lap": 1,
                         "best_ms": 13000, "laps_ms": [13000]}]}]}
        _, practice_payload = live_payload({"status": "idle"}, practice)
        practice_key = practice_payload["rows"][0]["key"]
        self.assertRegex(practice_key, r"^[0-9a-f]{16}$")
        self.assertNotEqual(key, practice_key)
        for secret in ("PRACTICE-SECRET-ID", "TP-SECRET", "Bob"):
            self.assertNotIn(secret, str(practice_payload))

    def test_quick_precedes_practice_and_done_expires(self):
        race = {"status": "live", "cfg": {"name": "Quick"}, "klasemen": []}
        practice = {"active_sessions": [{"drivers": [{"name": "Bob", "transponder": "HIDDEN",
                                                       "n_lap": 3, "best_ms": 13000,
                                                       "laps_ms": [14000, 13500, 13000]}]}]}
        self.assertEqual(live_payload(race, practice)[0], "quick")
        race["status"] = "done"
        mode, payload = live_payload(race, practice, finished_at=1, now=200)
        self.assertEqual(mode, "practice")
        self.assertEqual(payload["rows"][0]["name"], "Mobil 1")
        self.assertEqual(payload["rows"][0]["last_lap_ms"], 13000)
        self.assertNotIn("Bob", str(payload))
        self.assertNotIn("HIDDEN", str(payload))


if __name__ == "__main__":
    unittest.main()
