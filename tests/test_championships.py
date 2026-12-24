"""Championship scoring, publication snapshots and public projection."""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from app.championships import (ChampionshipError, build_class_standings,
                               linked_events, normalize_championship,
                               normalize_rules, public_championship_document,
                               publish_championship_class,
                               refresh_published_standings,
                               rules_for_class)
from app.club import ClubStore
from app.events import build_stages, default_format, event_standings


def final_format(sessions=1, points=None):
    fmt = default_format("3q3f")
    final = fmt["phases"][1]
    final["sessions"] = sessions
    final["drop"] = {"worst": 0}
    final["groups"]["min"] = 1
    if points:
        final["points"] = points
    fmt["phases"] = [final]
    return fmt


class ChampionshipFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.store.set_club(club_id="club-1", name="Club")

    def add_event(self, event_id, name, date, entries, rows_by_stage, *,
                  championship_id=None, published=True, status="completed",
                  format_data=None, classes=None):
        """Persist one Event with final phase results.

        ``entries`` entries carry class_id/account_id/member_id/name/transponder.
        ``rows_by_stage`` maps class_id -> list of stage rows, and each stage
        gets its own generated id from ``build_stages``. Multiple classes share
        their own final stage.
        """
        fmt = format_data or final_format()
        classes = classes or [{"id": "c1", "name": "Buggy"}]
        event = {
            "id": event_id, "club_id": "club-1", "name": name, "date": date,
            "status": status,
            "championship_id": championship_id,
            "track": {"local_id": "t1", "name": "Track"},
            "classes": classes,
            "entries": [
                {"id": f"{event_id}-{item['id']}", "class_id": item["class_id"],
                 "account_id": item.get("account_id"),
                 "member_id": item.get("member_id"),
                 "name": item["name"], "nick": item.get("nick", ""),
                 "transponder": item.get("transponder", "1"),
                 "status": "checked_in"}
                for item in entries
            ],
            "format": fmt,
        }
        if published:
            event["published_at"] = 100.0
            event["results_state"] = "final"
        event["stages"] = build_stages(event)
        saved = self.store.save_event(event)
        for class_id, rows in (rows_by_stage or {}).items():
            stage = next(item for item in saved["stages"]
                         if item["kind"] == "final"
                         and str(item["class_id"]) == str(class_id))
            mapped = [
                {"entry_id": f"{event_id}-{row['entry_id']}",
                 "position": row["position"], "status": row.get("status", "FIN"),
                 "best_ms": row.get("best_ms", 10000 + row["position"] * 100),
                 "total_ms": row.get("total_ms", 50000 + row["position"] * 100),
                 "laps": row.get("laps", 5)}
                for row in rows
            ]
            self.store.save_event_stage_result(event_id, stage["id"], class_id,
                                               mapped)
        return self.store.event(event_id)

    def standings(self, document, class_id="c1"):
        events = linked_events(document, self.store.events(500, archived=None))
        class_item = next(item for item in document["classes"]
                          if str(item["id"]) == str(class_id))
        return build_class_standings(document, class_item, events,
                                     store=self.store)


class RulesTests(unittest.TestCase):
    def test_aliases_and_legacy_keys_normalize(self):
        rules = normalize_rules({
            "mode": "points", "table": "10,8,6", "dropWorst": 2,
            "drop_missing": False, "tie_break": "wins, fastest_lap, points",
        })
        self.assertEqual(rules["points_mode"], "event_points")
        self.assertEqual(rules["points_table"], [10.0, 8.0, 6.0])
        self.assertEqual(rules["drop_worst"], 2)
        self.assertIs(rules["drop_missing"], False)
        self.assertEqual(rules["tie_break"], ["wins", "best_lap", "points"])
        self.assertEqual(rules["direction"], "high")

    def test_low_point_table_detected_and_unknown_mode_rejected(self):
        rules = normalize_rules({"points_table": [10, 15, 20]})
        self.assertEqual(rules["direction"], "low")
        with self.assertRaises(ChampionshipError):
            normalize_rules({"points_mode": "nonsense"})

    def test_points_table_validation_and_auto_direction(self):
        # Position mode always follows the table, ignoring a stale direction.
        rules = normalize_rules({"points_mode": "event_position",
                                 "points_table": [10, 8, 6],
                                 "direction": "low"})
        self.assertEqual(rules["direction"], "high")
        rules = normalize_rules({"points_mode": "event_position",
                                 "points_table": "0, 2, 3, 4",
                                 "direction": "high"})
        self.assertEqual(rules["direction"], "low")
        # Repeated values inside a monotonic table are allowed.
        self.assertEqual(
            normalize_rules({"points_table": [10, 10, 8]})["direction"],
            "high")
        self.assertEqual(normalize_rules({})["direction"], "high")
        for bad in ([10, 8, 12], [5, 5, 5], [-1, 2, 3], [1] * 201):
            with self.assertRaises(ChampionshipError):
                normalize_rules({"points_mode": "event_position",
                                 "points_table": bad})
        with self.assertRaises(ChampionshipError):
            normalize_rules({"points_mode": "event_points",
                             "points_table": [10, -1]})
        # Total poin mode keeps its explicit direction and any valid table.
        points = normalize_rules({"points_mode": "event_points",
                                  "points_table": [5, 1, 3],
                                  "direction": "low"})
        self.assertEqual(points["direction"], "low")
        self.assertEqual(points["points_table"], [5.0, 1.0, 3.0])

    def test_per_class_override_inherits_default_and_unknown_types_ignored(self):
        document = normalize_championship({
            "id": "champ-rules", "name": "Rules",
            "classes": [{"id": "c1", "name": "Buggy"},
                        {"id": "c2", "name": "Truck"}],
            "rules": {
                "default": {"points_mode": "event_position",
                            "points_table": [10, 8, 6], "drop_worst": 1,
                            "missing_points": 2},
                "classes": {
                    "c1": {"points_mode": "event_points", "drop_worst": 0},
                    "ghost": {"drop_worst": 4},
                },
            },
        })
        self.assertEqual(set(document["rules"]["classes"]), {"c1"})
        c1 = rules_for_class(document, "c1")
        self.assertEqual(c1["points_mode"], "event_points")
        self.assertEqual(c1["points_table"], [10.0, 8.0, 6.0])
        self.assertEqual(c1["drop_worst"], 0)
        self.assertEqual(c1["missing_points"], 2)
        c2 = rules_for_class(document, "c2")
        self.assertEqual(c2["points_mode"], "event_position")
        self.assertEqual(c2["drop_worst"], 1)
        self.assertEqual(document["status"], "draft")

    def test_flyer_must_be_https(self):
        with self.assertRaises(ChampionshipError):
            normalize_championship({"id": "c", "name": "C",
                                    "flyer_url": "http://example.test/a.jpg"})


class ScoringTests(ChampionshipFixture):
    def champ(self, **rules):
        return self.store.save_championship({
            "id": "champ-1", "name": "Series", "club_id": "club-1",
            "classes": [{"id": "c1", "name": "Buggy"}],
            "rules": {"default": {"points_mode": "event_position",
                                  "points_table": [5, 3, 1],
                                  **rules}},
        })

    def test_event_position_custom_table_and_missing_round_points(self):
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "c", "position": 2}]},
            championship_id="champ-1")
        # Round 3 only has Beta and Gamma; Alpha misses it.
        self.add_event("ev3", "Round 3", "2026-03-01", [
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "b", "position": 1},
                   {"entry_id": "c", "position": 2}]},
            championship_id="champ-1")
        document = self.champ(missing_points=2, drop_worst=0)
        snapshot = self.standings(document)
        rows = {row["name"]: row for row in snapshot["matrix"]}
        alpha = rows["Alpha"]
        self.assertEqual(alpha["points"], 5 + 5 + 2)
        self.assertIs(alpha["cells"]["ev3"]["missing"], True)
        self.assertEqual(alpha["cells"]["ev3"]["points"], 2)
        self.assertEqual(rows["Beta"]["points"], 3 + 2 + 5)
        self.assertEqual(rows["Gamma"]["points"], 3 + 3 + 2)
        # Official positions follow total points.
        self.assertEqual(alpha["officialPosition"], 1)
        self.assertEqual(rows["Beta"]["officialPosition"], 2)
        self.assertEqual(snapshot["kind"], "final")
        self.assertEqual([column["key"] for column in snapshot["columns"]],
                         ["ev1", "ev2", "ev3"])

    def test_event_points_mode_sums_event_final_points(self):
        # Event winner 0 / IFMAR table gives 0, 2, 3, ... points.
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "b", "position": 1},
                   {"entry_id": "a", "position": 2}]},
            championship_id="champ-1")
        event1 = self.store.event("ev1")
        results = {item["stage_id"]: item["rows"]
                   for item in self.store.event_stage_results("ev1")}
        expected = next(row for row in event_standings(event1, results,
                                                       class_id="c1")
                        if row["entry_id"] == "ev1-a")["points"]
        document = self.store.save_championship({
            "id": "champ-1", "name": "Series",
            "classes": [{"id": "c1", "name": "Buggy"}],
            "rules": {"default": {"points_mode": "event_points",
                                  "points_table": [100, 1]}},
        })
        snapshot = self.standings(document)
        rows = {row["name"]: row for row in snapshot["matrix"]}
        # The custom table is ignored in event_points mode; Event points win.
        self.assertEqual(rows["Alpha"]["cells"]["ev1"]["points"], expected)
        self.assertEqual(rows["Alpha"]["points"],
                         rows["Alpha"]["cells"]["ev1"]["points"]
                         + rows["Alpha"]["cells"]["ev2"]["points"])
        self.assertEqual(snapshot["rules"]["pointsMode"], "event_points")

    def test_drop_worst_never_removes_saved_results_and_respects_drop_missing(self):
        # Alpha runs 2 of 3 rounds; Beta runs all three.
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "b", "position": 1},
                   {"entry_id": "a", "position": 2}]},
            championship_id="champ-1")
        self.add_event("ev3", "Round 3", "2026-03-01", [
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "b", "position": 1}]},
            championship_id="champ-1")
        # drop_missing=False: the missing round cannot be the dropped result.
        document = self.champ(missing_points=0, drop_worst=1,
                              drop_missing=False)
        rows = {row["name"]: row for row in self.standings(document)["matrix"]}
        alpha = rows["Alpha"]
        self.assertEqual(alpha["cells"]["ev3"]["missing"], True)
        self.assertIs(alpha["cells"]["ev3"]["dropped"], False)
        # One of the saved rounds is dropped (worst = second place); the
        # missing round still counts with its configured points.
        self.assertEqual(alpha["cells"]["ev2"]["dropped"], True)
        self.assertEqual(alpha["points"], 5)
        # drop_missing=True allows the missing zero-point round to be dropped.
        document = self.champ(missing_points=0, drop_worst=1,
                              drop_missing=True)
        rows = {row["name"]: row for row in self.standings(document)["matrix"]}
        alpha = rows["Alpha"]
        self.assertEqual(alpha["cells"]["ev3"]["dropped"], True)
        self.assertEqual(alpha["points"], 8)
        # Even asking to drop 5 rounds never drops every saved result.
        beta_rows = {row["name"]: row for row in self.standings(
            self.champ(drop_worst=5, drop_missing=True))["matrix"]}
        beta = beta_rows["Beta"]
        self.assertEqual(sum(1 for cell in beta["cells"].values()
                             if cell["dropped"]), 2)
        self.assertEqual(sum(1 for cell in beta["cells"].values()
                             if not cell["dropped"]), 1)

    def test_single_saved_result_is_never_dropped_for_missing_rounds(self):
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
        ], {"c1": [{"entry_id": "a", "position": 1}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
        ], {"c1": [{"entry_id": "b", "position": 1}]},
            championship_id="champ-1")
        document = self.champ(missing_points=0, drop_worst=1,
                              drop_missing=True)
        rows = {row["name"]: row for row in self.standings(document)["matrix"]}
        alpha = rows["Alpha"]
        self.assertEqual(alpha["cells"]["ev1"]["dropped"], False)
        self.assertEqual(alpha["cells"]["ev2"]["dropped"], False)
        self.assertEqual(alpha["points"], 5)

    def test_identity_aggregates_account_then_member_and_guests_stay_one_off(self):
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a1", "class_id": "c1", "account_id": "acc-a",
             "member_id": "mem-1", "name": "Alpha One"},
            {"id": "m1", "class_id": "c1", "member_id": "mem-m",
             "name": "Member Local"},
            {"id": "g1", "class_id": "c1", "name": "Same Guest"},
        ], {"c1": [{"entry_id": "a1", "position": 1},
                   {"entry_id": "m1", "position": 2},
                   {"entry_id": "g1", "position": 3}]},
            championship_id="champ-1", classes=[{"id": "c1", "name": "Buggy"}])
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a2", "class_id": "c1", "account_id": "acc-a",
             "member_id": "mem-2", "name": "Alpha Two"},
            {"id": "m2", "class_id": "c1", "member_id": "mem-m",
             "name": "Member Local"},
            {"id": "g2", "class_id": "c1", "name": "Same Guest"},
        ], {"c1": [{"entry_id": "a2", "position": 1},
                   {"entry_id": "m2", "position": 2},
                   {"entry_id": "g2", "position": 3}]},
            championship_id="champ-1", classes=[{"id": "c1", "name": "Buggy"}])
        document = self.champ()
        snapshot = self.standings(document)
        rows = snapshot["matrix"]
        self.assertEqual(len(rows), 4, "two guest passages stay separate")
        by_name = {}
        for row in rows:
            by_name.setdefault(row["name"], []).append(row)
        self.assertEqual(len(by_name["Member Local"]), 1)
        self.assertEqual(by_name["Member Local"][0]["entry_id"], "member:mem-m")
        self.assertEqual(by_name["Member Local"][0]["points"], 3 + 3)
        alpha = next(row for row in rows if row["entry_id"] == "account:acc-a")
        self.assertEqual(alpha["points"], 5 + 5)
        self.assertEqual(alpha["wins"], 2)
        guests = [row for row in rows if row["entry_id"].startswith("guest:")]
        self.assertEqual(len(guests), 2)
        self.assertTrue(all(row["guest"] for row in guests))
        self.assertTrue(all(row["points"] == 1 for row in guests))

    def test_ties_after_tie_breakers_share_official_position_and_gap(self):
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2},
                   {"entry_id": "c", "position": 3}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "b", "position": 1},
                   {"entry_id": "a", "position": 2},
                   {"entry_id": "c", "position": 3}]},
            championship_id="champ-1")
        # Every tie-breaker is equal for Alpha and Beta: best round points
        # (5), wins (1), best finish (1), and best lap (10100 ms).  Identity
        # only orders the table deterministically and must not split the tie.
        document = self.champ(tie_break=["points", "wins", "best_finish",
                                         "best_lap"])
        matrix = self.standings(document)["matrix"]
        rows = {row["name"]: row for row in matrix}
        self.assertEqual([row["name"] for row in matrix],
                         ["Alpha", "Beta", "Gamma"])
        for name in ("Alpha", "Beta"):
            self.assertEqual(rows[name]["points"], 8)
            self.assertEqual(rows[name]["officialPosition"], 1)
            self.assertEqual(rows[name]["position"], 1)
            self.assertEqual(rows[name]["gap"], 0)
        gamma = rows["Gamma"]
        self.assertEqual(gamma["points"], 2)
        self.assertEqual(gamma["officialPosition"], 3)
        self.assertEqual(gamma["position"], 3)
        self.assertEqual(gamma["gap"], 6)

        # A criterion that actually differs (qualifying seed order) splits
        # the tie into normal sequential positions.
        split = self.champ(tie_break=["points", "wins", "best_finish",
                                      "best_lap", "seed"])
        split_rows = {row["name"]: row
                      for row in self.standings(split)["matrix"]}
        self.assertEqual(split_rows["Alpha"]["officialPosition"], 1)
        self.assertEqual(split_rows["Beta"]["officialPosition"], 2)
        self.assertEqual(split_rows["Gamma"]["officialPosition"], 3)
        self.assertEqual(split_rows["Beta"]["gap"], 0)

    def test_event_points_ties_share_position_in_low_direction(self):
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2},
                   {"entry_id": "c", "position": 3}]},
            championship_id="champ-1")
        self.add_event("ev2", "Round 2", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b", "name": "Beta"},
            {"id": "c", "class_id": "c1", "account_id": "acc-c", "name": "Gamma"},
        ], {"c1": [{"entry_id": "b", "position": 1},
                   {"entry_id": "a", "position": 2},
                   {"entry_id": "c", "position": 3}]},
            championship_id="champ-1")
        document = self.store.save_championship({
            "id": "champ-1", "name": "Series", "club_id": "club-1",
            "classes": [{"id": "c1", "name": "Buggy"}],
            "rules": {"default": {
                "points_mode": "event_points", "direction": "low",
                "tie_break": ["points", "wins", "best_finish", "best_lap"],
            }},
        })
        matrix = self.standings(document)["matrix"]
        rows = {row["name"]: row for row in matrix}
        # IFMAR 0 totals: Alpha 0+2=2, Beta 2+0=2, Gamma 3+3=6.
        self.assertEqual([row["name"] for row in matrix],
                         ["Alpha", "Beta", "Gamma"])
        for name in ("Alpha", "Beta"):
            self.assertEqual(rows[name]["points"], 2)
            self.assertEqual(rows[name]["officialPosition"], 1)
            self.assertEqual(rows[name]["gap"], 0)
        self.assertEqual(rows["Gamma"]["points"], 6)
        self.assertEqual(rows["Gamma"]["officialPosition"], 3)
        self.assertEqual(rows["Gamma"]["gap"], 4)

    def test_only_final_non_archived_linked_events_count(self):
        self.add_event("ev1", "Final", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
        ], {"c1": [{"entry_id": "a", "position": 1}]},
            championship_id="champ-1")
        self.add_event("ev2", "Still Draft", "2026-02-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
        ], {"c1": [{"entry_id": "a", "position": 1}]},
            championship_id="champ-1", published=False, status="draft")
        self.add_event("ev3", "Other Champ", "2026-03-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
        ], {"c1": [{"entry_id": "a", "position": 1}]},
            championship_id="other")
        self.add_event("ev4", "Archived", "2026-04-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a", "name": "Alpha"},
        ], {"c1": [{"entry_id": "a", "position": 1}]},
            championship_id="champ-1")
        self.store.archive_event("ev4", True)
        document = self.champ()
        snapshot = self.standings(document)
        self.assertEqual([column["key"] for column in snapshot["columns"]],
                         ["ev1"])
        self.assertEqual([event["id"] for event in snapshot["events"]], ["ev1"])
        self.assertEqual(snapshot["matrix"][0]["points"], 5)


class PublicationTests(ChampionshipFixture):
    def setUp(self):
        super().setUp()
        self.add_event("ev1", "Round 1", "2026-01-01", [
            {"id": "a", "class_id": "c1", "account_id": "acc-a",
             "member_id": "mem-a", "name": "Alpha"},
            {"id": "b", "class_id": "c1", "account_id": "acc-b",
             "name": "Beta"},
        ], {"c1": [{"entry_id": "a", "position": 1},
                   {"entry_id": "b", "position": 2}]},
            championship_id="champ-1", classes=[{"id": "c1", "name": "Buggy"}])
        self.store.save_championship({
            "id": "champ-1", "name": "Series", "club_id": "club-1",
            "classes": [{"id": "c1", "name": "Buggy"},
                        {"id": "c2", "name": "Truck"}],
            "rules": {"default": {"points_mode": "event_position",
                                  "points_table": [10, 8]}},
        })

    def test_publish_per_class_and_unpublish(self):
        # A class needs at least one linked final Event to publish.
        self.store.save_championship({
            "id": "champ-empty", "name": "Empty", "club_id": "club-1",
            "classes": [{"id": "c1", "name": "Buggy"}],
        })
        with self.assertRaises(ChampionshipError):
            publish_championship_class(self.store, "champ-empty", "c1", True)
        # Publishing one class does not publish the other.
        document = publish_championship_class(self.store, "champ-1", "c1", True)
        self.assertEqual(document["status"], "published")
        self.assertEqual(document["published_classes"], {"c1": True})
        self.assertIn("c1", document["published_standings"])
        self.assertNotIn("c2", document["published_standings"])
        self.assertIsNotNone(document["published_at"])
        public = public_championship_document(document)
        self.assertEqual([item["id"] for item in public["classes"]], ["c1"])

        document = publish_championship_class(self.store, "champ-1", "c1", False)
        self.assertEqual(document["status"], "draft")
        self.assertEqual(document["published_standings"], {})
        self.assertIsNone(document["published_at"])

    def test_editor_save_preserves_publication_but_explicit_empty_unpublishes(self):
        published = publish_championship_class(self.store, "champ-1", "c1", True)
        published_at = published["published_at"]
        snapshot = published["published_standings"]["c1"]
        # A plain editor save carries no publication keys.
        saved = self.store.save_championship({
            "id": "champ-1", "name": "Renamed", "club_id": "club-1",
            "classes": [{"id": "c1", "name": "Buggy"},
                        {"id": "c2", "name": "Truck"}],
        })
        self.assertEqual(saved["status"], "published")
        self.assertEqual(saved["name"], "Renamed")
        self.assertEqual(saved["published_at"], published_at)
        self.assertEqual(saved["published_standings"]["c1"], snapshot)
        self.assertEqual(saved["rules"]["default"]["points_mode"],
                         "event_position")
        # Dropping a published class removes its stale snapshot.
        saved = self.store.save_championship({
            "id": "champ-1", "name": "Renamed", "club_id": "club-1",
            "classes": [{"id": "c2", "name": "Truck"}],
        })
        self.assertEqual(saved["status"], "draft")
        self.assertEqual(saved["published_standings"], {})
        self.assertIsNone(saved["published_at"])
        # Explicit empty publication maps unpublish immediately.
        save_c2 = {
            "id": "champ-1", "name": "Renamed", "club_id": "club-1",
            "classes": [{"id": "c2", "name": "Truck"}],
            "published_standings": {"c2": {"matrix": []}},
            "published_classes": {"c2": True}, "published_at": 50.0,
        }
        saved = self.store.save_championship(save_c2)
        self.assertEqual(saved["status"], "published")
        saved = self.store.save_championship({
            "id": "champ-1", "name": "Renamed", "club_id": "club-1",
            "classes": [{"id": "c2", "name": "Truck"}],
            "published_standings": {}, "published_classes": {},
            "published_at": None,
        })
        self.assertEqual(saved["status"], "draft")
        self.assertEqual(saved["published_standings"], {})
        self.assertIsNone(saved["published_at"])

    def test_refresh_tracks_archived_and_restored_linked_events(self):
        publish_championship_class(self.store, "champ-1", "c1", True)
        self.assertEqual(refresh_published_standings(self.store), 0)
        revision = self.store.championship("champ-1")["revision"]

        self.store.archive_event("ev1", True)
        document = self.store.championship("champ-1")
        snapshot = document["published_standings"]["c1"]
        self.assertEqual(snapshot["events"], [])
        self.assertEqual(snapshot["matrix"], [])
        self.assertEqual(document["status"], "published")
        self.assertGreater(document["revision"], revision)
        self.assertEqual(refresh_published_standings(self.store), 0)
        public = public_championship_document(document)
        self.assertEqual(public["status"], "published")
        self.assertEqual(public["published_standings"]["c1"]["matrix"], [])

        self.store.archive_event("ev1", False)
        document = self.store.championship("champ-1")
        snapshot = document["published_standings"]["c1"]
        self.assertEqual([event["id"] for event in snapshot["events"]], ["ev1"])
        self.assertEqual(len(snapshot["matrix"]), 2)
        self.assertEqual(document["status"], "published")

    def test_public_projection_strips_internal_ids_without_mutating_input(self):
        document = publish_championship_class(self.store, "champ-1", "c1", True)
        original = copy.deepcopy(document)
        public = public_championship_document(document)
        self.assertEqual(document, original)
        snapshot = public["published_standings"]["c1"]
        serialized = str(snapshot)
        for secret in ("acc-a", "acc-b", "mem-a", "identity_key",
                       "account_id", "member_id"):
            self.assertNotIn(secret, serialized)
        matrix_tokens = [row["entry_id"] for row in snapshot["matrix"]]
        round_tokens = [row["rounds"][0]["entry_id"]
                        for row in snapshot["matrix"]]
        group_tokens = [row["entry_id"] for row in snapshot["groups"][0]["rows"]]
        result_tokens = [row["entry_id"]
                         for row in snapshot["groups"][0]["stages"][0]["results"]]
        self.assertEqual(len(set(matrix_tokens)), 2)
        self.assertEqual(matrix_tokens, round_tokens)
        self.assertEqual(sorted(matrix_tokens), sorted(group_tokens))
        self.assertEqual(sorted(matrix_tokens), sorted(result_tokens))
        self.assertTrue(all(token.startswith("driver-")
                            for token in matrix_tokens))

    def test_delete_records_pending_cloud_delete_and_save_clears_it(self):
        self.assertTrue(self.store.delete_championship("champ-1"))
        self.assertIsNone(self.store.championship("champ-1"))
        row = self.store._conn.execute(
            "SELECT id, club_id FROM championship_delete WHERE id='champ-1'"
        ).fetchone()
        self.assertEqual(row["club_id"], "club-1")
        self.store.save_championship({"id": "champ-1", "name": "Again",
                                      "club_id": "club-1",
                                      "classes": [{"id": "c1", "name": "Buggy"}]})
        self.assertIsNone(self.store._conn.execute(
            "SELECT id FROM championship_delete WHERE id='champ-1'").fetchone())


if __name__ == "__main__":
    unittest.main()
