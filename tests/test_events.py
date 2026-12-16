"""Unit coverage for the shared Event format, grouping and scoring rules."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.club import ClubStore
from app.events import (
    EventError,
    EventValidationError,
    aggregate_phase,
    auto_seed_stages,
    build_stages,
    bump_tier_layout,
    bump_up_enabled,
    can_edit_stage_entries,
    can_reset_stage,
    default_format,
    event_regulations,
    event_standings,
    find_stage,
    format_summary,
    normalize_event,
    normalize_format,
    project_public_results,
    publish_event,
    published_best_laps,
    qualifying_standings,
    refresh_event_status,
    reset_stage,
    score_round,
    seed_round,
    split_groups,
    stage_points,
    start_stage,
)


def _event(format_data="3q3f", entries=10, classes=None, min_size=1):
    fmt = normalize_format(format_data)
    fmt["phases"][0]["groups"]["min"] = min_size
    if fmt["phases"][0]["kind"] == "final":
        fmt["phases"][0]["groups"]["min"] = min_size
    class_list = classes or [{"id": "c1", "name": "1/10 Buggy"}]
    entry_rows = []
    for index in range(entries):
        entry_rows.append({
            "id": f"e{index + 1}",
            "class_id": class_list[0]["id"],
            "status": "checked_in",
            "name": f"Driver {index + 1}",
        })
    return {
        "id": "ev1",
        "club_id": "club1",
        "name": "Test Event",
        "status": "running",
        "classes": class_list,
        "entries": entry_rows,
        "format": fmt,
        "stages": [],
    }


def _result(entry_id, position, *, status="FIN", best_ms=10000, points=None):
    row = {
        "entry_id": entry_id,
        "position": position,
        "status": status,
        "best_ms": best_ms,
        "total_ms": best_ms * 5 if best_ms else None,
        "laps": 5,
    }
    if points is not None:
        row["points"] = points
    return row


class EventFormatTests(unittest.TestCase):
    def test_default_formats_are_valid(self):
        fmt = normalize_format("3q3f")
        self.assertEqual([phase["kind"] for phase in fmt["phases"]],
                         ["qualifying", "final"])
        self.assertIn("3 ronde kualifikasi", format_summary(fmt))
        self.assertIn("3 leg final", format_summary(fmt))
        fmt2 = normalize_format("2h-final")
        self.assertEqual(fmt2["phases"][0]["advance"]["mode"],
                         "top_n_plus_fastest")
        self.assertEqual(fmt2["phases"][1]["groups"]["count"], 2)

    def test_regulation_sheet_matches_format_and_capacity(self):
        event = _event("bump-up", entries=12, min_size=2)
        event["stages"] = build_stages(event)
        sheet = event_regulations(event)
        self.assertEqual(sheet["title"], "Regulasi Test Event")
        text = "\n".join(line for section in sheet["sections"]
                         for line in section["lines"])
        self.assertIn("2 final (A 10, B 4)", text)
        self.assertIn("2 bump per final", text)
        self.assertIn("Hanya status FIN dan DNF yang dapat naik", text)
        self.assertIn("Klasemen akhir: seluruh finalis A", text)

    def test_min_cannot_exceed_max(self):
        raw = default_format("3q3f")
        raw["phases"][0]["groups"]["min"] = 9
        raw["phases"][0]["groups"]["max"] = 8
        with self.assertRaisesRegex(EventError, "tidak boleh lebih besar"):
            normalize_format(raw)

    def test_group_split_is_balanced(self):
        groups = split_groups([str(i) for i in range(23)], 4, 8)
        self.assertEqual([len(group) for group in groups], [8, 8, 7])

    def test_group_sizing_fill_versus_even(self):
        entries = [str(index) for index in range(12)]
        self.assertEqual(
            [len(group) for group in
             split_groups(entries, 4, 8, sizing="fill")],
            [8, 4])
        self.assertEqual(
            [len(group) for group in
             split_groups(entries, 4, 8, sizing="even")],
            [6, 6])
        with self.assertRaisesRegex(EventValidationError, "Pembagian grup"):
            split_groups(entries, 4, 8, sizing="nearest")

    def test_group_sizing_defaults_and_legacy_documents(self):
        fmt = normalize_format("3q3f")
        self.assertEqual(fmt["phases"][0]["groups"]["sizing"], "fill")
        self.assertEqual(fmt["phases"][1]["groups"]["sizing"], "fill")
        heat = default_format("2h-final")
        self.assertEqual(heat["phases"][0]["groups"]["sizing"], "even")
        # A document saved before the key existed keeps the layout it used:
        # qualification/finals filled, legacy heats balanced.
        old_q = default_format("3q3f")
        old_q["phases"][0]["groups"].pop("sizing")
        old_heat = default_format("2h-final")
        old_heat["phases"][0]["groups"].pop("sizing")
        self.assertEqual(
            normalize_format(old_q)["phases"][0]["groups"]["sizing"], "fill")
        self.assertEqual(
            normalize_format(old_heat)["phases"][0]["groups"]["sizing"],
            "even")

    def test_website_entry_sources_are_normalized_to_online(self):
        event = _event("3q3f", entries=2)
        event["entries"][0]["source"] = "guest"
        event["entries"][1]["source"] = "website"
        normalized = normalize_event(event)
        self.assertEqual([entry["source"] for entry in normalized["entries"]],
                         ["online", "online"])

    def test_custom_points_table_is_capped_at_100_positions(self):
        raw = default_format("ifmar")
        raw["phases"][0]["points"]["table"] = [1] * 101
        with self.assertRaisesRegex(EventError, "100 posisi"):
            normalize_format(raw)

    def test_custom_points_table_must_move_in_one_direction(self):
        low = default_format("ifmar")
        low["phases"][0]["points"]["table"] = [10, 15, 20]
        self.assertEqual(normalize_format(low)["phases"][0]["points"]["table"],
                         [10, 15, 20])
        high = default_format("ifmar")
        high["phases"][0]["points"]["table"] = [100, 90, 80]
        self.assertEqual(normalize_format(high)["phases"][0]["points"]["table"],
                         [100, 90, 80])
        mixed = default_format("ifmar")
        mixed["phases"][0]["points"]["table"] = [100, 90, 95]
        with self.assertRaisesRegex(EventError, "berurutan"):
            normalize_format(mixed)
        constant = default_format("ifmar")
        constant["phases"][0]["points"]["table"] = [10, 10, 10]
        with self.assertRaisesRegex(EventError, "semua sama"):
            normalize_format(constant)

    def test_group_below_min_is_blocked(self):
        with self.assertRaisesRegex(EventValidationError, "minimum 6"):
            split_groups([str(i) for i in range(23)], 6, 7)

    def test_final_groups_must_fit_and_meet_minimum(self):
        groups = split_groups([str(i) for i in range(12)], 4, 8, group_count=3,
                              distribution="block")
        self.assertEqual([len(group) for group in groups], [4, 4, 4])
        with self.assertRaisesRegex(EventValidationError, "minimum 4"):
            split_groups([str(i) for i in range(12)], 4, 8, group_count=4,
                         distribution="block")

    def test_build_stages_for_three_qualifiers_and_three_finals(self):
        event = _event("3q3f", entries=10)
        stages = build_stages(event)
        self.assertEqual(len(stages), 9)  # 6 Q + 3 final legs, one final group
        self.assertEqual([stage["name"] for stage in stages[:4]],
                         ["Q1A", "Q1B", "Q2A", "Q2B"])
        self.assertEqual(stages[0]["status"], "ready")
        self.assertEqual([len(stage["entry_ids"]) for stage in stages[:2]],
                         [8, 2])
        final = next(stage for stage in stages if stage["kind"] == "final")
        self.assertEqual(final["status"], "planned")
        self.assertEqual(final["entry_ids"], [])


class EventLockTests(unittest.TestCase):
    def _stages(self):
        event = _event("3q3f", entries=10)
        event["stages"] = build_stages(event)
        return event

    def test_q1_can_reset_until_q2_starts(self):
        event = self._stages()
        q1a = next(stage for stage in event["stages"] if stage["name"] == "Q1A")
        q1b = next(stage for stage in event["stages"] if stage["name"] == "Q1B")
        q2a = next(stage for stage in event["stages"] if stage["name"] == "Q2A")
        q1a["status"] = "saved"
        q1b["status"] = "saved"
        allowed, _ = can_reset_stage(event, q1a["id"])
        self.assertTrue(allowed)
        q2a["status"] = "saved"
        allowed, reason = can_reset_stage(event, q1a["id"])
        self.assertFalse(allowed)
        self.assertIn("berikutnya", reason)

    def test_starting_q2_locks_completed_q1(self):
        event = self._stages()
        q1a = next(stage for stage in event["stages"] if stage["name"] == "Q1A")
        q1b = next(stage for stage in event["stages"] if stage["name"] == "Q1B")
        q2a = next(stage for stage in event["stages"] if stage["name"] == "Q2A")
        q1a["status"] = "saved"
        q1b["status"] = "saved"
        q2a["entry_ids"] = ["e1", "e2", "e3", "e4", "e5"]
        q2a["status"] = "ready"
        start_stage(event, q2a["id"])
        self.assertEqual(q1a["status"], "locked")
        self.assertEqual(q1b["status"], "locked")
        self.assertEqual(q2a["status"], "live")

    def test_cannot_start_next_stage_before_saving_previous(self):
        event = self._stages()
        q1a = next(stage for stage in event["stages"] if stage["name"] == "Q1A")
        q1b = next(stage for stage in event["stages"] if stage["name"] == "Q1B")
        q1a["status"] = "review"
        with self.assertRaisesRegex(EventValidationError, "disimpan dulu"):
            start_stage(event, q1b["id"])

    def test_force_reset_clears_later_results(self):
        event = self._stages()
        q1a = next(stage for stage in event["stages"] if stage["name"] == "Q1A")
        q1b = next(stage for stage in event["stages"] if stage["name"] == "Q1B")
        q1a.update({"status": "saved", "result_id": "r1", "saved_at": 1})
        q1b.update({"status": "saved", "result_id": "r2", "saved_at": 2})
        reset_stage(event, q1a["id"], force=True)
        self.assertEqual(q1a["status"], "ready")
        self.assertIsNone(q1a["result_id"])
        self.assertEqual(q1b["status"], "ready")
        self.assertIsNone(q1b["result_id"])

    def test_reset_clears_seeded_later_round(self):
        event = self._stages()
        q1a = next(stage for stage in event["stages"] if stage["name"] == "Q1A")
        q2a = next(stage for stage in event["stages"] if stage["name"] == "Q2A")
        q1a.update({"status": "saved", "result_id": "r1", "saved_at": 1})
        q2a.update({"status": "ready", "entry_ids": ["e1", "e2"],
                    "grid": ["e1", "e2"]})
        reset_stage(event, q1a["id"])
        self.assertEqual(q2a["status"], "planned")
        self.assertEqual(q2a["entry_ids"], [])


class EventScoringTests(unittest.TestCase):
    def test_final_ab_uses_overall_offset(self):
        phase = normalize_format("2h-final")["phases"][1]
        stage_a = {"group": "A", "entry_ids": ["a1", "a2"], "round": 1}
        stage_b = {"group": "B", "entry_ids": ["b1", "b2"], "round": 1}
        rows_a = [ _result("a1", 1), _result("a2", 2) ]
        rows_b = [ _result("b1", 1), _result("b2", 2) ]
        scored_a = stage_points(stage_a, rows_a, phase,
                                group_sizes={"A": 2, "B": 2})
        scored_b = stage_points(stage_b, rows_b, phase,
                                group_sizes={"A": 2, "B": 2})
        self.assertEqual([row["points"] for row in scored_a], [0, 2])
        self.assertEqual([row["points"] for row in scored_b], [3, 4])

    def test_best_two_qualifying_laps(self):
        phase = normalize_format("3q3f")["phases"][0]
        stages = [
            {"id": "q1", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1, "entry_ids": ["a", "b"]},
            {"id": "q2", "phase_id": "qualifying", "kind": "qualifying",
             "round": 2, "group": "A", "sequence": 2, "entry_ids": ["a", "b"]},
            {"id": "q3", "phase_id": "qualifying", "kind": "qualifying",
             "round": 3, "group": "A", "sequence": 3, "entry_ids": ["a", "b"]},
        ]
        results = {
            "q1": [_result("a", 1, best_ms=10000), _result("b", 2, best_ms=10100)],
            "q2": [_result("a", 1, best_ms=9500), _result("b", 2, best_ms=9900)],
            "q3": [_result("a", 2, best_ms=12000), _result("b", 1, best_ms=9800)],
        }
        rows = aggregate_phase(stages, results, phase)
        self.assertEqual(rows[0]["entry_id"], "a")
        self.assertEqual(rows[0]["best_lap"], 9500)
        self.assertEqual(rows[0]["second_best_lap"], 10000)

    def test_drop_worst_uses_ifmar_points(self):
        phase = normalize_format("3q3f")["phases"][1]
        phase["drop"] = {"worst": 1}
        stages = [
            {"id": "f1", "phase_id": "final", "kind": "final",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b", "c"]},
            {"id": "f2", "phase_id": "final", "kind": "final",
             "round": 2, "group": "A", "sequence": 2,
             "entry_ids": ["a", "b", "c"]},
            {"id": "f3", "phase_id": "final", "kind": "final",
             "round": 3, "group": "A", "sequence": 3,
             "entry_ids": ["a", "b", "c"]},
        ]
        results = {
            "f1": [_result("a", 1), _result("b", 2), _result("c", 3)],
            "f2": [_result("a", 2), _result("b", 1), _result("c", 3)],
            "f3": [_result("a", 3), _result("b", 1), _result("c", 2)],
        }
        rows = {row["entry_id"]: row for row in aggregate_phase(stages, results, phase)}
        # a: 0 + 2 + 3 -> drop 3 -> 2
        self.assertEqual(rows["a"]["points"], 2)
        # b: 2 + 0 + 0 -> drop 2 -> 0
        self.assertEqual(rows["b"]["points"], 0)
        # c: 3 + 3 + 2 -> drop 3 -> 5
        self.assertEqual(rows["c"]["points"], 5)
        self.assertEqual(rows["a"]["dropped"], 1)

    def test_event_standings_uses_scoring_phase_only(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        q = [stage for stage in event["stages"] if stage["kind"] == "qualifying"]
        final = [stage for stage in event["stages"] if stage["kind"] == "final"]
        # Use only the first Q and first final leg for a small, deterministic vector.
        q1 = q[0]
        f1 = final[0]
        results = {
            q1["id"]: [_result("e1", 1, best_ms=10000), _result("e2", 2, best_ms=11000)],
            f1["id"]: [_result("e1", 2), _result("e2", 1)],
        }
        rows = event_standings(event, results)
        self.assertEqual(rows[0]["entry_id"], "e2")
        self.assertEqual(rows[1]["entry_id"], "e1")

class EventStandingsModeTests(unittest.TestCase):
    def test_qualifying_orders_by_ifmar_points(self):
        phase = normalize_format("3q3f")["phases"][0]
        stages = [{"id": "q1", "phase_id": "qualifying", "kind": "qualifying",
                   "round": 1, "group": "A", "sequence": 1,
                   "entry_ids": ["a", "b"]}]
        results = {"q1": [_result("a", 2, best_ms=11000),
                          _result("b", 1, best_ms=10000)]}
        rows = aggregate_phase(stages, results, phase)
        self.assertEqual([row["entry_id"] for row in rows], ["b", "a"])
        self.assertEqual([row["points"] for row in rows], [0, 2])

    def test_custom_high_points_order_highest_total_first(self):
        phase = normalize_format("3q3f")["phases"][1]
        phase["points"]["table"] = [100, 90, 80]
        stages = [{"id": "f1", "phase_id": "final", "kind": "final",
                   "round": 1, "group": "A", "sequence": 1,
                   "entry_ids": ["a", "b", "c"]}]
        results = {"f1": [_result("a", 2), _result("b", 1), _result("c", 3)]}
        rows = aggregate_phase(stages, results, phase)
        self.assertEqual([row["entry_id"] for row in rows], ["b", "a", "c"])
        self.assertEqual([row["points"] for row in rows], [100, 90, 80])

    def test_custom_low_points_order_lowest_total_first(self):
        phase = normalize_format("3q3f")["phases"][1]
        phase["points"]["table"] = [10, 15, 20]
        stages = [{"id": "f1", "phase_id": "final", "kind": "final",
                   "round": 1, "group": "A", "sequence": 1,
                   "entry_ids": ["a", "b", "c"]}]
        results = {"f1": [_result("a", 2), _result("b", 1), _result("c", 3)]}
        rows = aggregate_phase(stages, results, phase)
        self.assertEqual([row["entry_id"] for row in rows], ["b", "a", "c"])
        self.assertEqual([row["points"] for row in rows], [10, 15, 20])

    def test_custom_high_points_drop_the_lowest_round(self):
        phase = normalize_format("3q3f")["phases"][1]
        phase["points"]["table"] = [100, 90, 70]
        phase["drop"] = {"worst": 1}
        stages = [
            {"id": "f1", "phase_id": "final", "kind": "final",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b"]},
            {"id": "f2", "phase_id": "final", "kind": "final",
             "round": 2, "group": "A", "sequence": 2,
             "entry_ids": ["a", "b"]},
            {"id": "f3", "phase_id": "final", "kind": "final",
             "round": 3, "group": "A", "sequence": 3,
             "entry_ids": ["a", "b"]},
        ]
        results = {
            "f1": [_result("a", 1), _result("b", 2)],
            "f2": [_result("a", 1), _result("b", 2)],
            "f3": [_result("a", 3), _result("b", 2)],
        }
        rows = {row["entry_id"]: row
                for row in aggregate_phase(stages, results, phase)}
        # a: 100 + 100 + 70 -> drop 70 -> 200
        self.assertEqual(rows["a"]["points"], 200)
        # b: 90 + 90 + 90 -> drop 90 -> 180
        self.assertEqual(rows["b"]["points"], 180)
        self.assertEqual(rows["a"]["position"], 1)
        self.assertEqual(rows["a"]["dropped"], 1)

    def test_dnq_does_not_count_as_win_or_finish(self):
        phase = normalize_format("3q3f")["phases"][0]
        stages = [{"id": "q1", "phase_id": "qualifying", "kind": "qualifying",
                   "round": 1, "group": "A", "sequence": 1,
                   "entry_ids": ["a", "b"]}]
        results = {"q1": [_result("a", 1, status="DNS", best_ms=None),
                          _result("b", 2, best_ms=10000)]}
        rows = aggregate_phase(stages, results, phase)
        by = {row["entry_id"]: row for row in rows}
        self.assertEqual(by["a"]["wins"], 0)
        self.assertIsNone(by["a"]["best_finish"])
        self.assertEqual(by["a"]["points"], 2)  # last position, same as DNQ
        self.assertEqual(by["b"]["wins"], 0)
        self.assertEqual(by["b"]["best_finish"], 2)

    def test_qualifying_only_event_keeps_best_lap_order(self):
        event = _event("3q3f", entries=2)
        event["format"]["phases"] = [event["format"]["phases"][0]]
        event["stages"] = build_stages(event)
        q1 = event["stages"][0]
        results = {q1["id"]: [_result("e1", 2, best_ms=9000),
                              _result("e2", 1, best_ms=10000)]}
        rows = event_standings(event, results)
        self.assertEqual([row["entry_id"] for row in rows], ["e1", "e2"])
        self.assertEqual([row["position"] for row in rows], [1, 2])

    def test_heat_only_event_keeps_points_order(self):
        event = _event("2h-final", entries=2)
        event["format"]["phases"] = [event["format"]["phases"][0]]
        event["stages"] = build_stages(event)
        h1 = event["stages"][0]
        results = {h1["id"]: [_result("e1", 2, best_ms=11000),
                              _result("e2", 1, best_ms=10000)]}
        rows = event_standings(event, results)
        self.assertEqual([row["entry_id"] for row in rows], ["e2", "e1"])


class IfmarContractTests(unittest.TestCase):
    def test_winner_one_uses_plain_position_points(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["points"]["winner"] = 1
        stage = {"group": "A", "entry_ids": ["a", "b", "c"], "round": 1}
        rows = [_result("a", 1), _result("b", 2), _result("c", 3)]
        scored = stage_points(stage, rows, phase, group_sizes={"A": 3})
        self.assertEqual([row["points"] for row in scored], [1, 2, 3])

    def test_custom_points_table_clamps_to_last_value(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["points"]["table"] = [100, 90, 80, 70]
        stage = {"group": "A", "entry_ids": list("abcde"), "round": 1}
        rows = [_result(entry_id, position)
                for position, entry_id in enumerate("abcde", 1)]
        scored = stage_points(stage, rows, phase, group_sizes={"A": 5})
        self.assertEqual([row["points"] for row in scored],
                         [100, 90, 80, 70, 70])

    def test_qualifying_points_basis_round_versus_group(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": "qA", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b"]},
            {"id": "qB", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "B", "sequence": 2,
             "entry_ids": ["c", "d"]},
        ]
        results = {
            "qA": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=20000)],
            "qB": [_result("c", 1, best_ms=12000),
                   _result("d", 2, best_ms=22000)],
        }
        combined = score_round(stages, results, phase)
        self.assertEqual([row["points"] for row in combined["qB"]], [2, 4])
        phase["points"]["basis"] = "group"
        grouped = score_round(stages, results, phase)
        self.assertEqual([row["points"] for row in grouped["qB"]], [0, 2])
        self.assertEqual([row["points"] for row in grouped["qA"]], [0, 2])

    def test_dnq_and_dns_fixed_penalty(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["points"].update({"winner": 0, "dnq_mode": "penalty",
                                "dnq_points": 50})
        stage = {"group": "A", "entry_ids": ["a", "b", "c"], "round": 1}
        rows = [_result("a", 1),
                _result("b", 2, status="DNS", best_ms=None),
                _result("c", 3, status="DNQ", best_ms=9000)]
        scored = {row["entry_id"]: row
                  for row in stage_points(stage, rows, phase,
                                          group_sizes={"A": 3})}
        self.assertEqual(scored["a"]["points"], 0)
        self.assertEqual(scored["b"]["points"], 50)
        self.assertEqual(scored["c"]["points"], 50)
        self.assertEqual(scored["b"]["status"], "DNS")
        self.assertEqual(scored["c"]["status"], "DNQ")

    def test_dns_round_can_be_the_dropped_worst(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["drop"] = {"worst": 1}
        stages = [
            {"id": f"q{round_no}", "phase_id": "qualifying",
             "kind": "qualifying", "round": round_no, "group": "A",
             "sequence": round_no, "entry_ids": ["a", "b"]}
            for round_no in (1, 2, 3)
        ]
        results = {
            "q1": [_result("a", 1), _result("b", 2)],
            "q2": [_result("a", 1, status="DNS", best_ms=None),
                   _result("b", 2)],
            "q3": [_result("a", 1), _result("b", 2)],
        }
        by_entry = {row["entry_id"]: row
                    for row in aggregate_phase(stages, results, phase)}
        self.assertEqual(by_entry["a"]["points"], 0)
        self.assertEqual(by_entry["a"]["dropped"], 1)
        dropped = [row for row in by_entry["a"]["rounds"]
                   if row.get("dropped")]
        self.assertEqual(dropped[0]["status"], "DNS")

    def test_q1_is_a_sequential_block_from_the_seed_order(self):
        event = _event("ifmar", entries=12, min_size=4)
        event["stages"] = build_stages(event)
        q1 = sorted((stage for stage in event["stages"]
                     if stage["kind"] == "qualifying"
                     and stage["round"] == 1),
                    key=lambda stage: stage["group"])
        self.assertEqual([len(stage["entry_ids"]) for stage in q1], [8, 4])
        self.assertEqual(q1[0]["entry_ids"],
                         ["e1", "e2", "e3", "e4", "e5", "e6", "e7", "e8"])
        self.assertEqual(q1[1]["entry_ids"], ["e9", "e10", "e11", "e12"])

    def test_final_forces_block_without_reseed_or_random_seed(self):
        raw = normalize_format("ifmar")
        final = raw["phases"][1]
        final["groups"].update({"distribution": "random", "reseed": "all",
                                "reseed_format": "snake"})
        final["seed"]["mode"] = "random"
        q = raw["phases"][0]
        q["advance"] = {"mode": "top_n", "top_n": 2}
        fmt = normalize_format(raw)
        self.assertEqual(fmt["phases"][1]["groups"]["distribution"], "block")
        self.assertEqual(fmt["phases"][1]["groups"]["reseed"], "none")
        self.assertEqual(fmt["phases"][1]["seed"]["mode"], "standings")
        self.assertEqual(fmt["phases"][0]["advance"], {"mode": "rank"})

    def test_qualifying_tiebreak_uses_full_ifmar_order(self):
        fmt = normalize_format("ifmar")
        self.assertEqual(fmt["phases"][0]["seed"]["tiebreak"], [
            "points", "second_points", "third_points", "best_round_time",
            "second_round_time", "best_lap", "second_best_lap",
            "third_best_lap", "seed"])
        self.assertEqual(fmt["phases"][1]["seed"]["tiebreak"], [
            "best_finish", "best_finish_time", "second_finish_time",
            "wins", "seed"])

    def test_event_standings_stay_empty_until_a_final_result_exists(self):
        event = _event("ifmar", entries=4, min_size=2)
        event["stages"] = build_stages(event)
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1)
        results = {q1["id"]: [_result(entry, index)
                              for index, entry in enumerate(q1["entry_ids"], 1)]}
        self.assertEqual(event_standings(event, results), [])

    def test_partial_final_does_not_invent_dns_for_unrun_legs(self):
        final_phase = normalize_format("3q3f")["phases"][1]
        event = _event("3q3f", entries=4, min_size=2)
        event["format"]["phases"] = [final_phase]
        event["stages"] = []
        for round_no in (1, 2, 3):
            for group, entry_ids in (("A", ["e1", "e2"]),
                                     ("B", ["e3", "e4"])):
                event["stages"].append({
                    "id": f"f{round_no}{group.lower()}",
                    "phase_id": final_phase["id"],
                    "class_id": "c1",
                    "kind": "final",
                    "round": round_no,
                    "group": group,
                    "sequence": (round_no - 1) * 2 + (0 if group == "A" else 1),
                    "status": "saved" if round_no == 1 else "planned",
                    "entry_ids": entry_ids,
                })
        results = {
            "f1a": [_result("e1", 1), _result("e2", 2)],
            "f1b": [_result("e3", 1), _result("e4", 2)],
        }
        rows = event_standings(event, results)
        by = {row["entry_id"]: row for row in rows}
        self.assertEqual(len(by["e1"]["results"]), 1)
        self.assertEqual(by["e1"]["points"], 0)
        self.assertFalse(any(
            item["status"] == "DNS"
            for row in rows for item in row["results"]))

    def test_final_tiebreaks_use_overall_group_order(self):
        final_phase = normalize_format("3q3f")["phases"][1]
        event = _event("3q3f", entries=4, min_size=2)
        event["format"]["phases"] = [final_phase]
        event["stages"] = [
            {"id": "fa", "phase_id": final_phase["id"], "class_id": "c1",
             "kind": "final", "round": 1, "group": "A", "sequence": 1,
             "status": "saved", "entry_ids": ["e1", "e2"]},
            {"id": "fb", "phase_id": final_phase["id"], "class_id": "c1",
             "kind": "final", "round": 1, "group": "B", "sequence": 2,
             "status": "saved", "entry_ids": ["e3", "e4"]},
        ]
        results = {
            "fa": [_result("e1", 1), _result("e2", 2)],
            "fb": [_result("e3", 1), _result("e4", 2)],
        }
        rows = event_standings(event, results)
        by = {row["entry_id"]: row for row in rows}
        self.assertEqual([row["entry_id"] for row in rows],
                         ["e1", "e2", "e3", "e4"])
        self.assertEqual([row["points"] for row in rows], [0, 2, 3, 4])
        self.assertEqual(by["e1"]["best_finish"], 1)
        self.assertEqual(by["e3"]["best_finish"], 3)
        self.assertEqual(by["e1"]["wins"], 1)
        self.assertEqual(by["e3"]["wins"], 0)
        self.assertEqual(by["e3"]["seed"], 3)


class EventAdvancementTests(unittest.TestCase):
    def _saved_phase(self, event, kind, results, *, start_ms=10000):
        stages = [stage for stage in event["stages"] if stage["kind"] == kind]
        for stage in stages:
            stage["status"] = "saved"
            stage["result_id"] = f"result-{stage['id']}"
            rows = []
            for index, entry_id in enumerate(stage["entry_ids"], 1):
                number = int(str(entry_id).lstrip("e") or 0)
                rows.append(_result(
                    entry_id, index,
                    best_ms=start_ms + number * 100 + int(stage["round"]) * 10))
            results[stage["id"]] = rows
        return stages, results

    def test_q1_seeds_q2_with_all_entrants(self):
        event = _event("3q3f", entries=12, min_size=4)
        # Re-seed coverage: keep the historical balanced layout so the test
        # focuses on the entry set and seed order, not group sizing.
        event["format"]["phases"][0]["groups"]["sizing"] = "even"
        event["stages"] = build_stages(event)
        results = {}
        q1 = [stage for stage in event["stages"]
              if stage["kind"] == "qualifying" and stage["round"] == 1]
        self._saved_phase(event, "qualifying", results)
        # Only Q1 is complete; seed Q2 explicitly before its round starts.
        q1_entries = {entry for stage in q1 for entry in stage["entry_ids"]}
        q2a = next(stage for stage in event["stages"]
                   if stage["kind"] == "qualifying" and stage["round"] == 2
                   and stage["group"] == "A")
        q2b = next(stage for stage in event["stages"]
                   if stage["kind"] == "qualifying" and stage["round"] == 2
                   and stage["group"] == "B")
        # seed_round refuses until Q1 is saved; here all rounds are saved by
        # the helper, but the same-phase entrants are still the Q1 set.
        from app.events import seed_round
        seed_round(event, results, "qualifying", 2)
        seeded = set(q2a["entry_ids"]) | set(q2b["entry_ids"])
        self.assertEqual(seeded, q1_entries)
        self.assertEqual([len(q2a["entry_ids"]), len(q2b["entry_ids"])], [6, 6])
        self.assertEqual(q2a["entry_ids"][0], "e1")
        self.assertEqual(q2b["entry_ids"][0], "e2")
        self.assertEqual(q2a["status"], "ready")

    def test_second_reseed_only_rebuilds_q2_and_q3_copies_it(self):
        event = _event("ifmar", entries=12, min_size=4)
        event["format"]["phases"][0]["groups"]["reseed"] = "second"
        event["format"]["phases"][0]["groups"]["sizing"] = "even"
        event["stages"] = build_stages(event)
        results = {}

        def save_round(round_no):
            stages = sorted((stage for stage in event["stages"]
                             if stage["kind"] == "qualifying"
                             and stage["round"] == round_no),
                            key=lambda stage: stage["group"])
            for stage in stages:
                stage["status"] = "saved"
                stage["result_id"] = f"result-{stage['id']}"
                results[stage["id"]] = [
                    _result(entry_id, index,
                            best_ms=10000 + int(entry_id.lstrip("e")) * 100)
                    for index, entry_id in enumerate(stage["entry_ids"], 1)]
            return stages

        q1 = save_round(1)
        seed_round(event, results, "qualifying", 2)
        q2 = sorted((stage for stage in event["stages"]
                     if stage["kind"] == "qualifying" and stage["round"] == 2),
                    key=lambda stage: stage["group"])
        self.assertEqual([len(stage["entry_ids"]) for stage in q2], [6, 6])
        q2_layout = [list(stage["entry_ids"]) for stage in q2]
        self.assertNotEqual(q2_layout, [list(stage["entry_ids"]) for stage in q1])
        save_round(2)

        seed_round(event, results, "qualifying", 3)
        q3 = sorted((stage for stage in event["stages"]
                     if stage["kind"] == "qualifying" and stage["round"] == 3),
                    key=lambda stage: stage["group"])
        self.assertEqual([list(stage["entry_ids"]) for stage in q3], q2_layout)

    def test_auto_seed_fills_next_round_after_all_groups_saved(self):
        from app.events import auto_seed_stages
        event = _event("3q3f", entries=12, min_size=4)
        event["stages"] = build_stages(event)
        q1 = [stage for stage in event["stages"]
              if stage["kind"] == "qualifying" and stage["round"] == 1]
        q2 = [stage for stage in event["stages"]
              if stage["kind"] == "qualifying" and stage["round"] == 2]
        results = {}
        first = q1[0]
        first["status"] = "saved"
        results[first["id"]] = [_result(entry_id, index)
                                for index, entry_id in enumerate(first["entry_ids"], 1)]
        auto_seed_stages(event, results)
        self.assertTrue(all(not stage["entry_ids"] for stage in q2))
        second = q1[1]
        second["status"] = "saved"
        results[second["id"]] = [_result(entry_id, index)
                                 for index, entry_id in enumerate(second["entry_ids"], 1)]
        auto_seed_stages(event, results)
        self.assertTrue(all(stage["entry_ids"] for stage in q2))
        self.assertTrue(all(stage["status"] == "ready" for stage in q2))

    def test_auto_seed_fills_final_after_qualifying(self):
        from app.events import auto_seed_stages
        event = _event("3q3f", entries=12, min_size=4)
        event["format"]["phases"][0]["groups"]["reseed"] = "none"
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "qualifying", results)
        auto_seed_stages(event, results)
        finals = [stage for stage in event["stages"]
                  if stage["kind"] == "final" and stage["round"] == 1]
        self.assertTrue(finals)
        self.assertTrue(all(stage["entry_ids"] for stage in finals))
        self.assertTrue(all(stage["status"] == "ready" for stage in finals))

    def test_final_later_legs_promote_after_previous_leg_saved(self):
        from app.events import auto_seed_stages
        event = _event("3q3f", entries=4, min_size=2)
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "qualifying", results)
        auto_seed_stages(event, results)
        leg_one = [stage for stage in event["stages"]
                   if stage["kind"] == "final" and int(stage["round"]) == 1]
        self.assertTrue(leg_one)
        self.assertTrue(all(stage["status"] == "ready" for stage in leg_one))
        for stage in leg_one:
            stage["status"] = "saved"
            stage["result_id"] = f"result-{stage['id']}"
            results[stage["id"]] = [
                _result(entry_id, index)
                for index, entry_id in enumerate(stage["entry_ids"], 1)
            ]
        auto_seed_stages(event, results)
        leg_two = [stage for stage in event["stages"]
                   if stage["kind"] == "final" and int(stage["round"]) == 2]
        self.assertTrue(leg_two)
        self.assertTrue(all(stage["entry_ids"] for stage in leg_two))
        self.assertTrue(all(stage["status"] == "ready" for stage in leg_two))

    def test_refresh_event_status_completes_and_reopens(self):
        from app.events import refresh_event_status
        event = _event("3q3f", entries=4, min_size=2)
        event["stages"] = build_stages(event)
        refresh_event_status(event)
        self.assertEqual(event["status"], "scheduled")
        for stage in event["stages"]:
            stage["status"] = "saved"
            stage["result_id"] = f"result-{stage['id']}"
        refresh_event_status(event)
        self.assertEqual(event["status"], "completed")
        event["stages"][0]["status"] = "ready"
        event["stages"][0]["result_id"] = None
        refresh_event_status(event)
        self.assertEqual(event["status"], "running")

    def test_qualifying_advancement_fills_final_groups(self):
        from app.events import advance_phase
        event = _event("3q3f", entries=12, min_size=4)
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "qualifying", results)
        advance_phase(event, results, "qualifying")
        finals = [stage for stage in event["stages"]
                  if stage["kind"] == "final" and stage["round"] == 1]
        finals.sort(key=lambda stage: stage["group"])
        self.assertEqual([len(stage["entry_ids"]) for stage in finals], [8, 4])
        self.assertEqual([stage["status"] for stage in finals],
                         ["ready", "ready"])
        self.assertEqual(finals[0]["entry_ids"],
                         ["e1", "e2", "e3", "e4", "e5", "e6", "e7", "e8"])
        self.assertEqual(finals[1]["entry_ids"],
                         ["e9", "e10", "e11", "e12"])

    def test_final_can_seed_for_one_class_while_another_qualifies(self):
        from app.events import seed_stage
        event = _event("3q3f", entries=4, min_size=4)
        event["classes"].append({"id": "c2", "name": "1/8"})
        for index in range(4):
            event["entries"].append({
                "id": f"f{index + 1}", "class_id": "c2",
                "status": "checked_in", "name": f"F{index + 1}"})
        event["stages"] = build_stages(event)
        results = {}
        for stage in event["stages"]:
            if stage["kind"] != "qualifying" or stage["class_id"] != "c1":
                continue
            stage["status"] = "saved"
            results[stage["id"]] = [
                _result(entry_id, position)
                for position, entry_id in enumerate(stage["entry_ids"], 1)]
        final_c1 = next(stage for stage in event["stages"]
                        if stage["kind"] == "final" and stage["class_id"] == "c1")
        final_c1_id = final_c1["id"]
        seed_stage(event, results, final_c1_id)
        seeded = next(stage for stage in event["stages"]
                      if str(stage["id"]) == str(final_c1_id))
        final_c2 = next(stage for stage in event["stages"]
                        if stage["kind"] == "final" and stage["class_id"] == "c2")
        self.assertEqual(seeded["entry_ids"], ["e1", "e2", "e3", "e4"])
        self.assertEqual(seeded["status"], "ready")
        self.assertEqual(final_c2["entry_ids"], [])

    def test_final_too_small_blocks_advancement(self):
        from app.events import advance_phase
        event = _event("3q3f", entries=10, min_size=4)
        event["format"]["phases"][1]["groups"]["count"] = 3
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "qualifying", results)
        with self.assertRaisesRegex(EventValidationError, "minimum 4"):
            advance_phase(event, results, "qualifying")

    def test_heat_top_n_plus_fastest_fills_two_finals(self):
        from app.events import advance_phase
        event = _event("2h-final", entries=12, min_size=4)
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "heat", results)
        advance_phase(event, results, "heat")
        finals = [stage for stage in event["stages"]
                  if stage["kind"] == "final" and stage["round"] == 1]
        self.assertEqual(len(finals), 2)
        self.assertEqual([len(stage["entry_ids"]) for stage in finals], [8, 4])
        self.assertEqual(len({entry for stage in finals
                              for entry in stage["entry_ids"]}), 12)

    def test_seed_stage_preserves_final_stage_id(self):
        from app.events import seed_stage
        event = _event("3q3f", entries=12, min_size=4)
        event["stages"] = build_stages(event)
        results = {}
        self._saved_phase(event, "qualifying", results)
        final = next(stage for stage in event["stages"] if stage["kind"] == "final")
        stage_id = final["id"]
        seed_stage(event, results, stage_id)
        seeded = next(stage for stage in event["stages"]
                      if stage["id"] == stage_id)
        self.assertEqual(seeded["status"], "ready")
        self.assertEqual(len(seeded["entry_ids"]), 8)

    def test_manual_first_phase_seeding_leaves_groups_empty(self):
        fmt = default_format("3q3f")
        fmt["phases"][0]["seed"]["mode"] = "manual"
        fmt["phases"][0]["groups"]["count"] = 2
        event = _event(fmt, entries=8)
        event["stages"] = build_stages(event)
        first_round = [stage for stage in event["stages"]
                       if stage["kind"] == "qualifying"
                       and int(stage["round"]) == 1]
        self.assertEqual(len(first_round), 2)
        self.assertTrue(all(stage["entry_ids"] == [] for stage in first_round))
        self.assertTrue(all(stage["status"] == "planned" for stage in first_round))

    def test_start_stage_rejects_withdrawn_entrant(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        stage = event["stages"][0]
        event["entries"][0]["status"] = "withdrawn"
        with self.assertRaisesRegex(EventValidationError, "sudah mundur"):
            start_stage(event, stage["id"])
        self.assertEqual(stage["status"], "ready")


class EventBumpUpTests(unittest.TestCase):
    def _bump_event(self, entries=24, count=2):
        event = _event("bump-up", entries=entries, min_size=2)
        event["format"]["phases"][1]["bump_up"]["count"] = count
        event["stages"] = build_stages(event)
        return event

    def _save(self, stages, results, *, start_ms=10000):
        for stage in stages:
            stage["status"] = "saved"
            stage["result_id"] = "result-" + stage["id"]
            results[stage["id"]] = [
                _result(entry_id, position, best_ms=start_ms + position * 100)
                for position, entry_id in enumerate(stage["entry_ids"], 1)
            ]

    def _save_phase(self, event, results, kind):
        self._save([stage for stage in event["stages"]
                    if stage["kind"] == kind], results)
        auto_seed_stages(event, results)

    def _finals(self, event):
        return sorted((stage for stage in event["stages"]
                       if stage["kind"] == "final"),
                      key=lambda stage: int(stage["sequence"]))

    def test_bump_up_template_is_explicit(self):
        fmt = normalize_format("bump-up")
        final = fmt["phases"][1]
        self.assertTrue(bump_up_enabled(final))
        self.assertEqual(final["sessions"], 1)
        self.assertEqual(final["bump_up"],
                         {"enabled": True, "count": 2, "grid": "rear"})
        self.assertIn("bump 2", format_summary(fmt))
        broken = default_format("bump-up")
        broken["phases"][1]["bump_up"]["count"] = 10
        with self.assertRaisesRegex(EventError, "lebih kecil"):
            normalize_format(broken)

    def test_bump_up_requires_one_leg(self):
        fmt = default_format("bump-up")
        fmt["phases"][1]["sessions"] = 3
        with self.assertRaisesRegex(EventError, "1 leg"):
            normalize_format(fmt)

    def test_bump_tier_layout_reserves_feeder_slots(self):
        def layout(total):
            ids = [f"e{index}" for index in range(1, total + 1)]
            return [len(group) for group in
                    bump_tier_layout(ids, 10, 2, min_size=2)]
        self.assertEqual(layout(10), [10])
        self.assertEqual(layout(11), [8, 3])
        self.assertEqual(layout(18), [8, 10])
        self.assertEqual(layout(24), [8, 8, 8])
        self.assertEqual(layout(30), [8, 8, 8, 6])
        ids = [f"e{index}" for index in range(1, 25)]
        with self.assertRaisesRegex(EventValidationError, "Kapasitas"):
            bump_tier_layout(ids, 10, 2, min_size=2, count=2)

    def test_build_stages_orders_finals_bottom_up(self):
        event = self._bump_event(entries=24)
        finals = self._finals(event)
        self.assertEqual([stage["group"] for stage in finals],
                         ["C", "B", "A"])
        self.assertEqual([stage["name"] for stage in finals],
                         ["F1C", "F1B", "F1A"])
        self.assertEqual([stage["sequence"] for stage in finals], [10, 11, 12])
        self.assertTrue(all(stage["entry_ids"] == [] for stage in finals))
        self.assertTrue(all(stage["status"] == "planned" for stage in finals))

    def test_qualification_seeds_every_tier_but_only_bottom_is_ready(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save([stage for stage in event["stages"]
                    if stage["kind"] == "qualifying"], results)
        auto_seed_stages(event, results)
        finals = self._finals(event)
        self.assertEqual([len(stage["direct_entry_ids"]) for stage in finals],
                         [8, 8, 8])
        self.assertEqual([len(stage["entry_ids"]) for stage in finals],
                         [8, 8, 8])
        self.assertEqual([stage["status"] for stage in finals],
                         ["ready", "planned", "planned"])
        self.assertEqual([stage["bumpers"] for stage in finals],
                         [[], [], []])

    def test_top_two_bump_to_rear_of_next_final(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, top = self._finals(event)
        self._save([bottom], results)
        auto_seed_stages(event, results)
        self.assertEqual(bottom["status"], "saved")
        self.assertEqual(middle["status"], "ready")
        self.assertEqual(top["status"], "planned")
        self.assertEqual(len(middle["entry_ids"]), 10)
        self.assertEqual(middle["entry_ids"][:8], middle["direct_entry_ids"])
        self.assertEqual([item["entry_id"] for item in middle["bumpers"]],
                         bottom["entry_ids"][:2])
        self.assertEqual(middle["entry_ids"][-2:], bottom["entry_ids"][:2])

        self._save([middle], results)
        auto_seed_stages(event, results)
        self.assertEqual(top["status"], "ready")
        self.assertEqual(len(top["entry_ids"]), 10)
        self.assertEqual([item["entry_id"] for item in top["bumpers"]],
                         middle["entry_ids"][:2])

    def test_bump_ignores_dns_dnq_and_dsq(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, _ = self._finals(event)
        bottom["status"] = "saved"
        bottom["result_id"] = "result-bottom"
        statuses = ("DSQ", "DNS", "DNQ", "FIN", "DNF")
        results[bottom["id"]] = [
            _result(entry_id, position,
                    status=statuses[position - 1]
                    if position <= len(statuses) else "FIN")
            for position, entry_id in enumerate(bottom["entry_ids"], 1)
        ]
        auto_seed_stages(event, results)
        bumped = {item["entry_id"] for item in middle["bumpers"]}
        self.assertEqual(bumped, set(bottom["entry_ids"][3:5]))

    def test_multiple_bumps_keep_each_final_at_max(self):
        event = self._bump_event(entries=24, count=3)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, top = self._finals(event)
        self.assertEqual([len(stage["entry_ids"]) for stage in
                          (bottom, middle, top)], [10, 7, 7])
        self._save([bottom], results)
        auto_seed_stages(event, results)
        self.assertEqual(len(middle["entry_ids"]), 10)
        self.assertEqual(len(middle["bumpers"]), 3)
        self._save([middle], results)
        auto_seed_stages(event, results)
        self.assertEqual(len(top["entry_ids"]), 10)
        self.assertEqual(len(top["bumpers"]), 3)

    def test_standings_follow_tier_order_without_duplicates(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        for stage in self._finals(event):
            self._save([stage], results)
            auto_seed_stages(event, results)
        standings = event_standings(event, results)
        self.assertEqual(len(standings), 24)
        self.assertEqual(len({row["entry_id"] for row in standings}), 24)
        groups = [row["group"] for row in standings]
        self.assertEqual(groups, sorted(groups))
        self.assertEqual(groups.count("A"), 10)
        self.assertEqual(groups.count("B"), 8)
        self.assertEqual(groups.count("C"), 6)
        self.assertEqual([row["position"] for row in standings],
                         list(range(1, 25)))

    def test_reset_bottom_final_cascades_to_unstarted_target(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, top = self._finals(event)
        self._save([bottom], results)
        auto_seed_stages(event, results)
        self.assertTrue(middle["bumpers"])
        reset_stage(event, bottom["id"])
        self.assertEqual(bottom["status"], "ready")
        self.assertEqual(middle["status"], "planned")
        self.assertEqual(middle["bumpers"], [])
        self.assertEqual(middle["entry_ids"], middle["direct_entry_ids"])
        self.assertEqual(top["status"], "planned")

    def test_reset_bottom_final_is_blocked_after_next_final_saved(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, _ = self._finals(event)
        self._save([bottom], results)
        auto_seed_stages(event, results)
        self._save([middle], results)
        auto_seed_stages(event, results)
        with self.assertRaisesRegex(EventError, "berikutnya"):
            reset_stage(event, bottom["id"])

    def test_reset_middle_final_clears_unstarted_top_final(self):
        event = self._bump_event(entries=24)
        results = {}
        self._save_phase(event, results, "qualifying")
        bottom, middle, top = self._finals(event)
        self._save([bottom], results)
        auto_seed_stages(event, results)
        self._save([middle], results)
        auto_seed_stages(event, results)
        self.assertEqual(top["status"], "ready")
        self.assertTrue(top["bumpers"])
        reset_stage(event, middle["id"])
        self.assertEqual(middle["status"], "ready")
        self.assertEqual(top["status"], "planned")
        self.assertEqual(top["bumpers"], [])
        self.assertEqual(top["entry_ids"], top["direct_entry_ids"])


class EventPublishTests(unittest.TestCase):
    def test_projection_exposes_schedule_before_results(self):
        fmt = default_format("3q3f")
        event = _event(fmt, entries=2)
        event["stages"] = build_stages(event)
        project_public_results(event, {}, [])
        self.assertIsNone(event.get("results_state"))
        self.assertEqual(len(event["published_stages"]), len(event["stages"]))
        self.assertEqual(event["published_stages"][0]["results"], [])
        self.assertFalse(event["published_standings"])

    def test_live_projection_updates_without_publication(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 2
        fmt["phases"][0]["drop"] = {"worst": 0}
        event = _event(fmt, entries=2)
        event["stages"] = build_stages(event)
        self.assertEqual(len(event["stages"]), 2)
        first, second = event["stages"]
        rows = [_result("e1", 1, best_ms=9000),
                _result("e2", 2, status="DNF", best_ms=10000)]
        first["status"] = "saved"
        project_public_results(event, {first["id"]: rows}, [])
        self.assertIsNone(event.get("published_at"))
        self.assertEqual(event["results_state"], "live")
        self.assertIsNotNone(event["results_updated_at"])
        self.assertTrue(event["published_qualifying"])

        second["status"] = "saved"
        refresh_event_status(event)
        project_public_results(event, {first["id"]: rows,
                                       second["id"]: rows}, [])
        # Saving every stage completes the race day but is not a publication
        # decision; the operator still finalises the Event explicitly.
        self.assertEqual(event["results_state"], "live")
        self.assertEqual(event["status"], "completed")
        self.assertTrue(event["published_stages"])

        project_public_results(event, {first["id"]: rows,
                                       second["id"]: rows}, [],
                               final=True)
        self.assertEqual(event["results_state"], "final")

        project_public_results(event, {}, [])
        self.assertIsNone(event["results_state"])

    def test_publish_projection_uses_saved_results_and_valid_laps(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        event = _event(fmt, entries=2)
        event["entries"][0].update(transponder="11", account_id="acc1")
        event["stages"] = build_stages(event)
        stage = event["stages"][0]
        stage["status"] = "saved"
        locked_stage = event["stages"][1] if len(event["stages"]) > 1 else None
        if locked_stage:
            locked_stage["status"] = "locked"
        rows = [_result("e1", 1, best_ms=9000),
                _result("e2", 2, status="DNF", best_ms=10000)]
        laps = [
            {"entry_id": "e1", "class_id": "c1", "stage_id": stage["id"],
             "lap_no": 1, "lap_ms": 9500, "valid": True, "recorded_at": 1},
            {"entry_id": "e1", "class_id": "c1", "stage_id": stage["id"],
             "lap_no": 2, "lap_ms": 9000, "valid": True, "recorded_at": 2},
            {"entry_id": "e1", "class_id": "c1", "stage_id": stage["id"],
             "lap_no": 3, "lap_ms": 8000, "valid": False, "recorded_at": 3},
            {"entry_id": "e2", "class_id": "c1", "stage_id": stage["id"],
             "lap_no": 1, "lap_ms": 10000, "valid": True, "recorded_at": 4},
        ]
        publish_event(event, {stage["id"]: rows}, laps, published_at=123)
        self.assertEqual(event["published_at"], 123)
        self.assertEqual(event["status"], "completed")
        self.assertEqual(stage["status"], "published")
        if locked_stage:
            self.assertEqual(locked_stage["status"], "published")
        self.assertEqual(len(event["published_stages"]), len(event["stages"]))
        published = next(item for item in event["published_stages"]
                         if item["id"] == stage["id"])
        self.assertEqual([row["entry_id"] for row in published["results"]],
                         ["e1", "e2"])
        self.assertEqual(published["class_name"], "1/10 Buggy")
        self.assertEqual(published["phase_id"], stage["phase_id"])
        self.assertEqual(published["results"][0]["name"], "Driver 1")
        self.assertEqual(published["results"][0]["nick"], "")
        self.assertEqual(len(event["published_best_laps"]), 2)
        self.assertEqual(event["published_standings"][0]["name"], "Driver 1")
        best = event["published_best_laps"][0]
        self.assertEqual((best["entry_id"], best["best_ms"]), ("e1", 9000))
        self.assertNotIn("transponder", str(event["published_stages"]))
        self.assertNotIn("account_id", str(event["published_best_laps"]))

    def test_publish_requires_a_saved_result(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        with self.assertRaisesRegex(EventError, "Semua sesi harus selesai"):
            publish_event(event, {}, [])

    def test_published_best_laps_skip_invalid_and_pick_lowest(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        laps = [
            {"entry_id": "e1", "class_id": "c1", "lap_ms": 11000, "valid": True},
            {"entry_id": "e1", "class_id": "c1", "lap_ms": 9000, "valid": True},
            {"entry_id": "e1", "class_id": "c1", "lap_ms": 8000, "valid": 0},
        ]
        rows = published_best_laps(event, laps)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["best_ms"], 9000)


class EventStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store._conn.close)

    def test_event_result_does_not_enter_quick_race_history(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        self.store.save_event(event)
        stage = event["stages"][0]
        self.store.save_event_stage_result(
            event["id"], stage["id"], "c1",
            [_result("e1", 1), _result("e2", 2)],
            track_id="track1",
            laps=[
                {"entry_id": "e1", "account_id": "acc1", "lap_no": 1,
                 "lap_ms": 12345, "source": "decoder", "valid": True},
                {"entry_id": "e1", "account_id": "acc1", "lap_no": 2,
                 "lap_ms": 12000, "source": "estimated", "valid": False},
            ],
        )
        self.assertEqual(self.store.races(), [])
        self.assertEqual(self.store.event(event["id"])["id"], event["id"])
        self.assertEqual(len(self.store.event_stage_results(event["id"])), 1)
        laps = self.store.event_laps(event["id"], track_id="track1",
                                     account_id="acc1")
        self.assertEqual([lap["lap_ms"] for lap in laps], [12345])

    def test_event_lap_valid_filter_excludes_estimated(self):
        event = _event("3q3f", entries=2)
        self.store.save_event(event)
        stage = build_stages(event)[0]
        self.store.save_event_stage_result(
            event["id"], stage["id"], "c1", [],
            laps=[
                {"entry_id": "e1", "lap_ms": 10000, "source": "decoder"},
                {"entry_id": "e1", "lap_ms": 9000, "source": "synthetic"},
            ],
        )
        self.assertEqual(len(self.store.event_laps(event["id"])), 1)


class IfmarScoringTests(unittest.TestCase):
    def test_qualifying_round_is_combined_across_groups(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": "q1a", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b"]},
            {"id": "q1b", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "B", "sequence": 2,
             "entry_ids": ["c", "d"]},
        ]
        results = {
            "q1a": [_result("a", 1, best_ms=90000), _result("b", 2, best_ms=91000)],
            "q1b": [_result("c", 1, best_ms=89000), _result("d", 2, best_ms=92000)],
        }
        scored = score_round(stages, results, phase)
        points = {row["entry_id"]: row["points"]
                  for rows in scored.values() for row in rows}
        self.assertEqual(points, {"a": 2, "b": 3, "c": 0, "d": 4})

    def test_low_point_drop_worst_round(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": f"q{round_no}", "phase_id": "qualifying",
             "kind": "qualifying", "round": round_no, "group": "A",
             "sequence": round_no, "entry_ids": ["a", "b", "c"]}
            for round_no in (1, 2, 3)
        ]
        results = {
            "q1": [_result("a", 1, best_ms=90000),
                   _result("b", 2, best_ms=91000),
                   _result("c", 3, best_ms=92000)],
            "q2": [_result("a", 1, best_ms=90000),
                   _result("b", 2, best_ms=91000),
                   _result("c", 3, best_ms=92000)],
            "q3": [_result("a", 3, best_ms=92000),
                   _result("b", 1, best_ms=90000),
                   _result("c", 2, best_ms=91000)],
        }
        rows = {row["entry_id"]: row for row in aggregate_phase(stages, results, phase)}
        # a = 0+0+3 drop 3 -> 0; b = 2+2+0 drop 2 -> 2; c = 3+3+2 drop 3 -> 5.
        self.assertEqual(rows["a"]["points"], 0)
        self.assertEqual(rows["b"]["points"], 2)
        self.assertEqual(rows["c"]["points"], 5)
        self.assertEqual(rows["a"]["dropped"], 1)

    def test_final_dnq_and_dns_share_last_place_points(self):
        phase = normalize_format("ifmar")["phases"][1]
        stage_a = {"group": "A", "entry_ids": ["a1", "a2"], "round": 1}
        stage_b = {"group": "B", "entry_ids": ["b1", "b2"], "round": 1}
        sizes = {"A": 2, "B": 2}
        rows_a = [_result("a1", 1), _result("a2", 2, status="DNS", best_ms=None)]
        rows_b = [_result("b1", 1), _result("b2", 2, status="DNQ", best_ms=9000)]
        scored_a = stage_points(stage_a, rows_a, phase, group_sizes=sizes)
        scored_b = stage_points(stage_b, rows_b, phase, group_sizes=sizes)
        # Both DNQ and DNS get the same last-place points for the whole field.
        self.assertEqual([row["points"] for row in scored_a], [0, 4])
        self.assertEqual([row["points"] for row in scored_b], [3, 4])

    def test_provisional_qualifying_ignores_unfinished_round(self):
        event = _event("3q3f", entries=4, min_size=2)
        event["format"] = normalize_format("ifmar")
        event["stages"] = build_stages(event)
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1
                  and stage["group"] == "A")
        q2 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 2
                  and stage["group"] == "A")
        q1["status"] = "saved"
        q2["status"] = "live"
        results = {
            q1["id"]: [_result("e1", 1, best_ms=9000),
                       _result("e2", 2, best_ms=9500)],
        }
        rows = qualifying_standings(event, results, class_id="c1")
        self.assertTrue(rows)
        self.assertTrue(all(row["provisional"] for row in rows))
        self.assertEqual(rows[0]["entry_id"], "e1")
        self.assertEqual(rows[0]["class_name"], "1/10 Buggy")


class EventEntryEditTests(unittest.TestCase):
    def test_final_entries_are_always_read_only(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        final = next(stage for stage in event["stages"]
                     if stage["kind"] == "final")
        final["status"] = "ready"
        final["entry_ids"] = ["e1", "e2"]
        allowed, reason = can_edit_stage_entries(event, final)
        self.assertFalse(allowed)
        self.assertIn("kualifikasi", reason)
        self.assertFalse(can_edit_stage_entries(event, final, override=True)[0])
        final["status"] = "saved"
        self.assertFalse(can_edit_stage_entries(event, final, override=True)[0])


class ClassCatalogTests(EventStorageTests):
    def test_class_catalog_stable_ids_and_delete_guard(self):
        saved = self.store.save_class({"name": "1/10 Buggy 17.5T",
                                       "scale": "1/10", "drive": "4WD"})
        self.assertTrue(saved["id"].startswith("cls-"))
        self.assertEqual(saved["key"], "1-10-buggy-17-5t")
        self.assertEqual([item["id"] for item in self.store.classes()],
                         [saved["id"]])
        with self.assertRaisesRegex(ValueError, "sudah ada"):
            self.store.save_class({"name": "1/10 Buggy 17.5T"})
        event = _event("3q3f", entries=2, classes=[
            {"id": saved["id"], "name": saved["name"]}])
        self.store.save_event(event)
        with self.assertRaisesRegex(ValueError, "dipakai Event"):
            self.store.delete_class(saved["id"])


if __name__ == "__main__":
    unittest.main()
