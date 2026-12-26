"""Event lap-detail backfill exporter: sanitization, stats, CLI contract."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.club import ClubStore
from app.event_lap_backfill import (
    build_backfill_patch,
    event_is_final,
    lap_stats,
    sanitize_lap_details,
)
from app.events import (
    _published_event_laps,
    _published_lap_stats,
    event_results_final,
    normalize_format,
)

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "export_event_lap_backfill.py"
SOURCE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def assert_rpc_valid_patch(case: unittest.TestCase, patch: dict) -> None:
    """Mirror the SQL RPC validation so exported patches cannot be rejected."""
    case.assertEqual(set(patch), {"event_id", "stages"})
    case.assertIsInstance(patch["event_id"], str)
    case.assertTrue(patch["stages"])
    for stage in patch["stages"]:
        case.assertEqual(set(stage), {"stage_id", "results"})
        case.assertIsInstance(stage["stage_id"], str)
        case.assertTrue(stage["results"])
        for result in stage["results"]:
            case.assertEqual(set(result), {
                "entry_id", "lap_details", "top3_ms", "top5_ms",
                "consecutive_ms", "consecutive5_ms",
            })
            case.assertIsInstance(result["entry_id"], str)
            case.assertIsInstance(result["lap_details"], list)
            previous = 0
            for lap in result["lap_details"]:
                case.assertEqual(set(lap), {"lap_no", "lap_ms", "source"})
                for key in ("lap_no", "lap_ms"):
                    case.assertIs(type(lap[key]), int)
                    case.assertGreater(lap[key], 0)
                case.assertRegex(str(lap["lap_no"]), r"^[1-9][0-9]{0,6}$")
                case.assertRegex(str(lap["lap_ms"]), r"^[1-9][0-9]{0,8}$")
                case.assertLessEqual(lap["lap_ms"], 86_400_000)
                case.assertGreater(lap["lap_no"], previous)
                previous = lap["lap_no"]
                case.assertRegex(lap["source"], SOURCE_RE)
                case.assertNotIn(lap["source"], ("estimated", "synthetic"))
            for key in ("top3_ms", "top5_ms", "consecutive_ms",
                        "consecutive5_ms"):
                value = result[key]
                if value is None:
                    continue
                case.assertIs(type(value), int)
                case.assertGreater(value, 0)
                case.assertLessEqual(value, 86_400_000)


class PureBackfillTests(unittest.TestCase):
    def test_event_is_final_matches_events_rule(self):
        samples = [
            {}, {"published_at": None, "results_state": None},
            {"published_at": 0, "results_state": "live"},
            {"published_at": 1700000000.0}, {"results_state": "final"},
            {"published_at": 1, "results_state": "live"},
        ]
        for event in samples:
            self.assertEqual(event_is_final(event), event_results_final(event))
        self.assertFalse(event_is_final("not-a-dict"))
        self.assertFalse(event_is_final(None))

    def test_sanitize_keeps_only_measured_valid_laps(self):
        laps = [
            {"lap_no": 3, "lap_ms": 9000, "source": " Decoder ", "valid": 1},
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder", "valid": True},
            {"lap_no": 2, "lap_ms": 11000, "valid": 1},
            {"lap_no": 4, "lap_ms": 100, "source": "decoder", "valid": 0},
            {"lap_no": 2, "lap_ms": 5000, "source": "estimated", "valid": True},
            {"lap_no": 4, "lap_ms": 5000, "source": "synthetic", "valid": True},
            {"lap_no": 0, "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"lap_no": -1, "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"lap_no": 10000000, "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"lap_no": 5, "lap_ms": 0, "source": "decoder", "valid": 1},
            {"lap_no": 5, "lap_ms": -5, "source": "decoder", "valid": 1},
            {"lap_no": 5, "lap_ms": 86400001, "source": "decoder", "valid": 1},
            {"lap_no": "x", "lap_ms": 9000, "source": "decoder", "valid": 1},
            {"lap_no": 6, "lap_ms": "x", "source": "decoder", "valid": 1},
            {"lap_no": 7, "lap_ms": 9500.5, "source": "decoder", "valid": 1},
            {"lap_no": 8, "lap_ms": 9500, "source": "decoder", "valid": False},
            "not-a-lap", None,
        ]
        self.assertEqual(sanitize_lap_details(laps), [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 9000, "source": "decoder"},
        ])

    def test_sanitize_accepts_largest_rpc_bounds(self):
        cleaned = sanitize_lap_details([
            {"lap_no": 9_999_999, "lap_ms": 86_400_000,
             "source": "manual_1", "valid": 1},
        ])
        self.assertEqual(cleaned, [{
            "lap_no": 9_999_999, "lap_ms": 86_400_000, "source": "manual_1",
        }])

    def test_sanitize_rejects_invalid_source_and_duplicate_lap_no(self):
        for source in ("bad source", "UPPER!", "-bad", "x" * 40):
            with self.assertRaises(ValueError) as caught:
                sanitize_lap_details([
                    {"lap_no": 1, "lap_ms": 9000, "source": source,
                     "valid": 1},
                ])
            self.assertIn("invalid source", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            sanitize_lap_details([
                {"lap_no": 2, "lap_ms": 9000, "source": "decoder",
                 "valid": 1},
                {"lap_no": 2, "lap_ms": 9100, "source": "manual",
                 "valid": 1},
            ])
        self.assertIn("duplicate lap_no 2", str(caught.exception))

    def test_lap_stats_matches_events_projection(self):
        cases = [
            [],
            [{"lap_no": 1, "lap_ms": 10000, "source": "decoder"}],
            [{"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
             {"lap_no": 3, "lap_ms": 12000, "source": "decoder"}],
            [{"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 3, "lap_ms": 9000, "source": "decoder"},
             {"lap_no": 4, "lap_ms": 11000, "source": "decoder"},
             {"lap_no": 5, "lap_ms": 12000, "source": "decoder"},
             {"lap_no": 6, "lap_ms": 8000, "source": "decoder"}],
            # Missing lap_no 3 breaks both consecutive windows.
            [{"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 4, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 5, "lap_ms": 10000, "source": "decoder"},
             {"lap_no": 6, "lap_ms": 10000, "source": "decoder"}],
        ]
        for laps in cases:
            raw = [dict(lap, stage_id="s1", entry_id="e1", valid=True)
                   for lap in laps]
            grouped = _published_event_laps(raw).get(("s1", "e1"), [])
            self.assertEqual(lap_stats(laps), _published_lap_stats(grouped))
        # Unsorted input still produces the same stats.
        shuffled = [
            {"lap_no": 3, "lap_ms": 12000, "source": "decoder"},
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
        ]
        self.assertEqual(lap_stats(shuffled), {
            "top3_ms": 11000, "top5_ms": None,
            "consecutive_ms": 11000, "consecutive5_ms": None,
        })

    def test_consecutive_windows_break_on_gaps(self):
        laps = [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 5, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 6, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 7, "lap_ms": 10000, "source": "decoder"},
        ]
        stats = lap_stats(laps)
        self.assertEqual(stats["consecutive_ms"], 10000)
        self.assertIsNone(stats["consecutive5_ms"])
        seven = laps + [
            {"lap_no": 8, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 9, "lap_ms": 10000, "source": "decoder"},
        ]
        # 5 consecutive laps only inside 5..9; the 1..3 then 5.. gap resets.
        self.assertEqual(lap_stats(seven)["consecutive5_ms"], 10000)
        no_five = [
            {"lap_no": 1, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 6, "lap_ms": 9000, "source": "decoder"},
        ]
        self.assertIsNone(lap_stats(no_five)["consecutive5_ms"])
        self.assertEqual(lap_stats(no_five)["consecutive_ms"], 9000)


class BuildPatchTests(unittest.TestCase):
    def setUp(self):
        self.document = {
            "id": "event-1",
            "published_stages": [
                {"id": "s1", "results": [
                    {"entry_id": "e1", "laps": 5},
                    {"entry_id": "e2", "laps": 4},
                    {"entry_id": "e3", "laps": 0},
                ]},
                {"id": "s2", "results": [
                    {"entry_id": "e1", "laps": 1},
                ]},
                {"id": "s3", "results": [
                    {"entry_id": "e4", "laps": 0},
                ]},
            ],
        }
        self.results_by_stage = {
            "s1": [
                {"entry_id": "e1", "top3_ms": 9100, "top5_ms": None,
                 "consecutive_ms": 0, "consecutive5_ms": "x"},
                {"entry_id": "e2"},
            ],
            "s2": [{"entry_id": "e1", "top3_ms": 1}],
        }
        self.laps = [
            # s1/e1: five measured laps out of order; stored top3 wins.
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 5,
             "lap_ms": 9000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 1,
             "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 2,
             "lap_ms": 11000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 3,
             "lap_ms": 12000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 4,
             "lap_ms": 9000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 2,
             "lap_ms": 5000, "source": "estimated", "valid": 1},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 3,
             "lap_ms": 100, "source": "decoder", "valid": 0},
            {"stage_id": "s1", "entry_id": "e1", "lap_no": 4,
             "lap_ms": 100, "source": "synthetic", "valid": 1},
            # s1/e2: gap at lap 3 breaks consecutive windows.
            {"stage_id": "s1", "entry_id": "e2", "lap_no": 1,
             "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e2", "lap_no": 2,
             "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e2", "lap_no": 3,
             "lap_ms": 5000, "source": "estimated", "valid": 1},
            {"stage_id": "s1", "entry_id": "e2", "lap_no": 4,
             "lap_ms": 10000, "source": "decoder", "valid": 1},
            {"stage_id": "s1", "entry_id": "e2", "lap_no": 5,
             "lap_ms": 10000, "source": "decoder", "valid": 1},
            # s2/e1: no stored stats row values -> computed from single lap.
            {"stage_id": "s2", "entry_id": "e1", "lap_no": 1,
             "lap_ms": 8000, "source": "decoder", "valid": 1},
            # Laps outside published results are ignored.
            {"stage_id": "s3", "entry_id": "e9", "lap_no": 1,
             "lap_ms": 7000, "source": "decoder", "valid": 1},
        ]

    def test_build_patch_merges_stored_and_computed_stats(self):
        patch = build_backfill_patch(
            "event-1", self.document, self.results_by_stage, self.laps)
        assert_rpc_valid_patch(self, patch)
        self.assertEqual(patch, {
            "event_id": "event-1",
            "stages": [
                {"stage_id": "s1", "results": [
                    {
                        "entry_id": "e1",
                        "lap_details": [
                            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
                            {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
                            {"lap_no": 3, "lap_ms": 12000, "source": "decoder"},
                            {"lap_no": 4, "lap_ms": 9000, "source": "decoder"},
                            {"lap_no": 5, "lap_ms": 9000, "source": "decoder"},
                        ],
                        "top3_ms": 9100,
                        "top5_ms": 10200,
                        "consecutive_ms": 10000,
                        "consecutive5_ms": 10200,
                    },
                    {
                        "entry_id": "e2",
                        "lap_details": [
                            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
                            {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
                            {"lap_no": 4, "lap_ms": 10000, "source": "decoder"},
                            {"lap_no": 5, "lap_ms": 10000, "source": "decoder"},
                        ],
                        "top3_ms": 10000,
                        "top5_ms": None,
                        "consecutive_ms": None,
                        "consecutive5_ms": None,
                    },
                ]},
                {"stage_id": "s2", "results": [{
                    "entry_id": "e1",
                    "lap_details": [
                        {"lap_no": 1, "lap_ms": 8000, "source": "decoder"},
                    ],
                    "top3_ms": 1,
                    "top5_ms": None,
                    "consecutive_ms": None,
                    "consecutive5_ms": None,
                }]},
            ],
        })
        # JSON round-trip keeps exact key/value types.
        self.assertEqual(json.loads(json.dumps(patch)), patch)

    def test_stored_stats_only_rows_are_included(self):
        document = {"published_stages": [{
            "id": "s1",
            "results": [{"entry_id": "e1"}, {"entry_id": "e2"}],
        }]}
        rows = {"s1": [
            {"entry_id": "e1", "top3_ms": 12345, "top5_ms": 15000},
            {"entry_id": "e2", "top3_ms": 999999999},
        ]}
        patch = build_backfill_patch("event-1", document, rows, [])
        assert_rpc_valid_patch(self, patch)
        results = patch["stages"][0]["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["entry_id"], "e1")
        self.assertEqual(results[0]["lap_details"], [])
        self.assertEqual(results[0]["top3_ms"], 12345)
        self.assertEqual(results[0]["top5_ms"], 15000)
        self.assertIsNone(results[0]["consecutive_ms"])
        self.assertIsNone(results[0]["consecutive5_ms"])

    def test_out_of_range_stored_stat_falls_back_to_computed(self):
        document = {"published_stages": [{
            "id": "s1", "results": [{"entry_id": "e1"}],
        }]}
        rows = {"s1": [{"entry_id": "e1", "top3_ms": 86400001,
                        "top5_ms": -5, "consecutive_ms": 0}]}
        laps = [
            {"stage_id": "s1", "entry_id": "e1", "lap_no": no,
             "lap_ms": ms, "source": "decoder", "valid": 1}
            for no, ms in ((1, 10000), (2, 11000), (3, 12000))
        ]
        patch = build_backfill_patch("event-1", document, rows, laps)
        assert_rpc_valid_patch(self, patch)
        result = patch["stages"][0]["results"][0]
        self.assertEqual(result["top3_ms"], 11000)
        self.assertIsNone(result["top5_ms"])
        self.assertEqual(result["consecutive_ms"], 11000)
        self.assertIsNone(result["consecutive5_ms"])

    def test_stage_result_rows_accept_list_form(self):
        document = {"published_stages": [{
            "id": "s1", "results": [{"entry_id": "e1"}],
        }]}
        stage_results = [{"stage_id": "s1", "rows": [
            {"entry_id": "e1", "top3_ms": 9100},
        ]}]
        patch = build_backfill_patch("event-1", document, stage_results, [])
        self.assertEqual(patch["stages"][0]["results"][0]["top3_ms"], 9100)

    def test_empty_or_malformed_inputs_raise_clear_errors(self):
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch("", {}, {}, [])
        self.assertIn("event_id", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch("event-1", [], {}, [])
        self.assertIn("object", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch("event-1", {"published_stages": {}}, {}, [])
        self.assertIn("published_stages", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch(
                "event-1",
                {"published_stages": [{"id": "s1",
                                       "results": [{"entry_id": "e1"}]}]},
                {}, [])
        self.assertIn("no lap details or pace stats", str(caught.exception))

    def test_duplicate_or_bad_source_error_names_stage_and_entry(self):
        document = {"published_stages": [{
            "id": "s1", "results": [{"entry_id": "e1"}],
        }]}
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch("event-1", document, {}, [
                {"stage_id": "s1", "entry_id": "e1", "lap_no": 1,
                 "lap_ms": 10000, "source": "decoder", "valid": 1},
                {"stage_id": "s1", "entry_id": "e1", "lap_no": 1,
                 "lap_ms": 11000, "source": "decoder", "valid": 1},
            ])
        self.assertIn("s1/e1: duplicate lap_no 1", str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            build_backfill_patch("event-1", document, {}, [
                {"stage_id": "s1", "entry_id": "e1", "lap_no": 1,
                 "lap_ms": 10000, "source": "Decoded By Hand", "valid": 1},
            ])
        self.assertIn("s1/e1: lap at index 0 has invalid source",
                      str(caught.exception))


class ExporterCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.temp_dir = Path(self.temp.name)
        self.db_path = self.temp_dir / "yurlaps_club.sqlite3"
        self.store = ClubStore(self.db_path)
        self.addCleanup(self.store._conn.close)

    def _save_event(self, event_id="event-gs", name="GS Autowork", *,
                    final=True, archived=False, stages=None):
        document = {
            "id": event_id,
            "club_id": "club-1",
            "name": name,
            "classes": [{"id": "c1", "name": "1/10 Buggy"}],
            "entries": [
                {"id": "e1", "name": "Alpha", "class_id": "c1"},
                {"id": "e2", "name": "Beta", "class_id": "c1"},
                {"id": "e3", "name": "Gamma", "class_id": "c1"},
            ],
            "format": normalize_format("3q3f"),
            "stages": [],
            "published_stages": stages if stages is not None else [
                {"id": "s1", "name": "Q1", "sequence": 1,
                 "status": "published", "results": [
                     {"entry_id": "e1", "name": "Alpha", "laps": 5},
                     {"entry_id": "e2", "name": "Beta", "laps": 4},
                     {"entry_id": "e3", "name": "Gamma", "laps": 0},
                 ]},
                {"id": "s2", "name": "Final", "sequence": 2,
                 "status": "published", "results": [
                     {"entry_id": "e1", "name": "Alpha", "laps": 1},
                 ]},
            ],
        }
        if final:
            document["published_at"] = 1700000000.0
            document["results_state"] = "final"
        self.store.save_event(document)
        if archived:
            self.store._conn.execute(
                "UPDATE event_meet SET archived_at=? WHERE id=?",
                (1700000001.0, event_id))
            self.store._conn.commit()
        return document

    def _save_gs_results(self, event_id="event-gs"):
        self.store.save_event_stage_result(
            event_id, "s1", "c1",
            [
                {"entry_id": "e1", "position": 1, "status": "FIN",
                 "best_ms": 9000, "laps": 5, "top3_ms": 9100},
                {"entry_id": "e2", "position": 2, "status": "FIN",
                 "best_ms": 10000, "laps": 4},
            ],
            laps=[
                {"entry_id": "e1", "lap_no": 1, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e1", "lap_no": 2, "lap_ms": 11000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e1", "lap_no": 3, "lap_ms": 12000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e1", "lap_no": 4, "lap_ms": 9000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e1", "lap_no": 5, "lap_ms": 9000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e1", "lap_no": 2, "lap_ms": 5000,
                 "source": "estimated", "valid": False},
                {"entry_id": "e1", "lap_no": 3, "lap_ms": 100,
                 "source": "decoder", "valid": False},
                {"entry_id": "e2", "lap_no": 1, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e2", "lap_no": 2, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e2", "lap_no": 3, "lap_ms": 5000,
                 "source": "estimated", "valid": False},
                {"entry_id": "e2", "lap_no": 4, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
                {"entry_id": "e2", "lap_no": 5, "lap_ms": 10000,
                 "source": "decoder", "valid": True},
            ],
        )
        self.store.save_event_stage_result(
            event_id, "s2", "c1", [],
            laps=[
                {"entry_id": "e1", "lap_no": 1, "lap_ms": 8000,
                 "source": "decoder", "valid": True},
            ],
        )

    def _run(self, *args, env=None):
        full_env = os.environ.copy()
        if env:
            full_env.update(env)
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            cwd=str(ROOT), env=full_env, capture_output=True, text=True,
        )

    def test_export_writes_expected_patch_to_file(self):
        self._save_event()
        self._save_gs_results()
        before = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        listing = sorted(path.name for path in self.temp_dir.iterdir())
        output = self.temp_dir / "gs-autowork-lap-backfill.json"
        result = self._run("--db", str(self.db_path), "--event", "GS Autowork",
                           "--output", str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("Event: GS Autowork (event-gs)", result.stderr)
        self.assertIn("Stages: 2, results: 3, laps: 10", result.stderr)
        self.assertIn("(read-only)", result.stderr)
        patch = json.loads(output.read_text(encoding="utf-8"))
        assert_rpc_valid_patch(self, patch)
        self.assertEqual(patch["event_id"], "event-gs")
        self.assertEqual([stage["stage_id"] for stage in patch["stages"]],
                         ["s1", "s2"])
        s1 = {row["entry_id"]: row for row in patch["stages"][0]["results"]}
        self.assertEqual(list(s1), ["e1", "e2"])
        self.assertEqual(s1["e1"]["lap_details"], [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 12000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 5, "lap_ms": 9000, "source": "decoder"},
        ])
        self.assertEqual(s1["e1"]["top3_ms"], 9100)
        self.assertEqual(s1["e1"]["top5_ms"], 10200)
        self.assertEqual(s1["e1"]["consecutive_ms"], 10000)
        self.assertEqual(s1["e1"]["consecutive5_ms"], 10200)
        self.assertEqual(s1["e2"]["lap_details"], [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 5, "lap_ms": 10000, "source": "decoder"},
        ])
        self.assertEqual(s1["e2"]["top3_ms"], 10000)
        self.assertIsNone(s1["e2"]["top5_ms"])
        self.assertIsNone(s1["e2"]["consecutive_ms"])
        s2 = patch["stages"][1]["results"][0]
        self.assertEqual(s2, {
            "entry_id": "e1",
            "lap_details": [
                {"lap_no": 1, "lap_ms": 8000, "source": "decoder"},
            ],
            "top3_ms": None, "top5_ms": None,
            "consecutive_ms": None, "consecutive5_ms": None,
        })
        # The exporter must not modify the SQLite database or add side files.
        self.assertEqual(hashlib.sha256(self.db_path.read_bytes()).hexdigest(),
                         before)
        self.assertEqual(
            sorted(path.name for path in self.temp_dir.iterdir()),
            sorted(listing + [output.name]))

    def test_export_to_stdout_and_default_database_path(self):
        self._save_event()
        self._save_gs_results()
        result = self._run("--event", "event-gs", env={
            "YURLAPS_DATA": str(self.temp_dir),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        patch = json.loads(result.stdout)
        assert_rpc_valid_patch(self, patch)
        self.assertEqual(patch["event_id"], "event-gs")
        self.assertIn("Stages: 2, results: 3, laps: 10", result.stderr)
        self.assertIn("yurlaps_club.sqlite3", result.stderr)
        explicit_stdout = self._run("--db", str(self.db_path),
                                    "--event", "event-gs", "--output", "-")
        self.assertEqual(explicit_stdout.returncode, 0, explicit_stdout.stderr)
        self.assertEqual(json.loads(explicit_stdout.stdout), patch)

    def test_selects_unique_eligible_event_and_exact_id_wins(self):
        self._save_event("event-gs", "GS Autowork", final=True)
        self._save_gs_results("event-gs")
        self._save_event("event-draft", "GS Autowork Draft", final=False)
        self._save_event("event-archived", "GS Autowork Old", final=True,
                         archived=True)
        # Substring "GS Autowork" matches three names but only one is eligible.
        result = self._run("--db", str(self.db_path), "--event", "GS Autowork")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["event_id"], "event-gs")
        # Exact id wins even when another final Event matches the name part.
        self._save_event("event-other", "GS Autowork Second", final=True)
        self._save_gs_results("event-other")
        exact = self._run("--db", str(self.db_path), "--event", "event-gs")
        self.assertEqual(exact.returncode, 0, exact.stderr)
        self.assertEqual(json.loads(exact.stdout)["event_id"], "event-gs")
        ambiguous = self._run("--db", str(self.db_path), "--event", "Autowork")
        self.assertEqual(ambiguous.returncode, 1)
        self.assertEqual(ambiguous.stdout, "")
        self.assertIn("Multiple final Events match", ambiguous.stderr)
        self.assertIn("event-gs", ambiguous.stderr)
        self.assertIn("event-other", ambiguous.stderr)

    def test_rejects_non_final_archived_missing_and_ambiguous_events(self):
        self._save_event("event-draft", "Only Draft", final=False)
        self._save_event("event-archived", "Only Archived", final=True,
                         archived=True)
        cases = [
            ("event-draft", "not final"),
            ("Only Draft", "No final non-archived Event matches"),
            ("event-archived", "archived"),
            ("Only Archived", "No final non-archived Event matches"),
            ("Nothing Here", "No Event matches"),
        ]
        for query, expected in cases:
            result = self._run("--db", str(self.db_path), "--event", query)
            self.assertEqual(result.returncode, 1, (query, result.stderr))
            self.assertEqual(result.stdout, "")
            self.assertIn(expected, result.stderr, query)

    def test_errors_for_missing_or_unreadable_database(self):
        missing = self._run("--db", str(self.temp_dir / "missing.sqlite3"),
                            "--event", "x")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("Database not found", missing.stderr)
        bad_path = self.temp_dir / "not-a-db.sqlite3"
        bad_path.write_bytes(b"")
        bad = self._run("--db", str(bad_path), "--event", "x")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Not a readable YurLaps club database", bad.stderr)

    def test_rejects_event_without_lap_data_and_output_over_db(self):
        self._save_event("event-empty", "Empty Final", final=True, stages=[
            {"id": "s1", "results": [{"entry_id": "e3", "laps": 0}]},
        ])
        empty = self._run("--db", str(self.db_path), "--event", "event-empty")
        self.assertEqual(empty.returncode, 1)
        self.assertIn("no lap details or pace stats", empty.stderr)

        self._save_event("event-gs", "GS Autowork", final=True)
        self._save_gs_results("event-gs")
        before = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        overwrite = self._run("--db", str(self.db_path),
                              "--event", "event-gs",
                              "--output", str(self.db_path))
        self.assertEqual(overwrite.returncode, 1)
        self.assertIn("Refusing to overwrite the source database",
                      overwrite.stderr)
        self.assertEqual(hashlib.sha256(self.db_path.read_bytes()).hexdigest(),
                         before)

    def test_cli_reports_duplicate_lap_rows_with_context(self):
        self._save_event("event-gs", "GS Autowork", final=True)
        self._save_gs_results("event-gs")
        self.store._conn.execute(
            "INSERT INTO event_lap (event_id, stage_id, class_id, entry_id,"
            " lap_no, lap_ms, source, valid, reviewed, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("event-gs", "s1", "c1", "e1", 1, 9999, "decoder", 1, 0, 1.0))
        self.store._conn.commit()
        result = self._run("--db", str(self.db_path), "--event", "event-gs")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("s1/e1: duplicate lap_no 1", result.stderr)


if __name__ == "__main__":
    unittest.main()
