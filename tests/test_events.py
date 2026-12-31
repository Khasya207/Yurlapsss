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
    default_formats,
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

    def test_legacy_heat_formats_are_rejected(self):
        message = "heat / 2h-final"
        for value in ("2h-final", {"id": "2h-final", "phases": []},
                      {"phases": [{"kind": "heat"}]}):
            with self.assertRaisesRegex(EventError, message):
                normalize_format(value)
        with self.assertRaisesRegex(EventError, message):
            default_format("2h-final")
        self.assertEqual(set(default_formats()), {"3q3f", "ifmar", "bump-up"})

    def test_regulation_sheet_matches_format_and_capacity(self):
        event = _event("bump-up", entries=12, min_size=2)
        event["stages"] = build_stages(event)
        sheet = event_regulations(event)
        self.assertEqual(sheet["title"], "Regulasi Test Event")
        text = "\n".join(line for section in sheet["sections"]
                         for line in section["lines"])
        self.assertIn("2 final (A 10, B 4)", text)
        self.assertIn("2 bump per final", text)
        self.assertIn("Hanya status FIN dan DNF yang dapat naik. DNS dan DNQ "
                      "tidak naik.", text)
        self.assertNotIn("DSQ", text)
        self.assertIn("Klasemen akhir: seluruh finalis A", text)
        english_text = "\n".join(
            line for section in event_regulations(event, "en")["sections"]
            for line in section["lines"])
        self.assertIn("DNS and DNQ do not advance.", english_text)
        self.assertNotIn("DSQ", english_text)

    def test_regulation_capacity_and_bump_lines_use_their_own_phase_name(self):
        event = _event("3q3f", entries=12, min_size=2)
        sheet = event_regulations(event)
        capacity = next(section for section in sheet["sections"]
                        if section["title"] == "Peserta dan kapasitas")
        qualifying = [line for line in capacity["lines"]
                      if line.startswith("  Kualifikasi: ")]
        final = [line for line in capacity["lines"]
                 if line.startswith("  Final: ")]
        self.assertTrue(qualifying)
        self.assertTrue(final)
        self.assertTrue(all("per ronde" in line for line in qualifying))
        self.assertTrue(all("blok peringkat" in line for line in final))

        english = event_regulations(event, "en")
        capacity_en = next(section for section in english["sections"]
                           if section["title"] == "Entrants and capacity")
        self.assertTrue(any(line.startswith("  Qualifying: ")
                            and "per round" in line
                            for line in capacity_en["lines"]))
        self.assertTrue(any(line.startswith("  Final: ")
                            and "rank blocks" in line
                            for line in capacity_en["lines"]))

        bump = _event("bump-up", entries=12, min_size=2)
        bump["format"]["phases"][0]["name"] = "Sprint"
        bump["format"]["phases"][1]["name"] = "Grand Final"
        bump_sheet = event_regulations(bump)
        bump_capacity = next(section for section in bump_sheet["sections"]
                             if section["title"] == "Peserta dan kapasitas")
        self.assertTrue(any(line.startswith("  Sprint: ")
                            and "per ronde" in line
                            for line in bump_capacity["lines"]))
        self.assertTrue(any(line.startswith("  Grand Final: 2 final")
                            for line in bump_capacity["lines"]))
        bump_rules = next(section for section in bump_sheet["sections"]
                          if section["title"] == "Aturan bump-up")
        self.assertTrue(bump_rules["lines"][0].startswith(
            "Grand Final: 2 driver teratas"))
        bump_en = event_regulations(bump, "en")
        bump_rules_en = next(section for section in bump_en["sections"]
                             if section["title"] == "Bump-up rules")
        self.assertTrue(bump_rules_en["lines"][0].startswith(
            "Grand Final: the top 2 drivers"))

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

    def test_group_sizing_defaults_to_fill(self):
        fmt = normalize_format("3q3f")
        self.assertEqual(fmt["phases"][0]["groups"]["sizing"], "fill")
        self.assertEqual(fmt["phases"][1]["groups"]["sizing"], "fill")
        # A document saved before the key existed fills the first group.
        old_q = default_format("3q3f")
        old_q["phases"][0]["groups"].pop("sizing")
        self.assertEqual(
            normalize_format(old_q)["phases"][0]["groups"]["sizing"], "fill")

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
    def test_final_groups_score_independently(self):
        phase = normalize_format("3q3f")["phases"][1]
        stage_a = {"group": "A", "entry_ids": ["a1", "a2"], "round": 1}
        stage_b = {"group": "B", "entry_ids": ["b1", "b2"], "round": 1}
        rows_a = [ _result("a1", 1), _result("a2", 2) ]
        rows_b = [ _result("b1", 1), _result("b2", 2) ]
        scored_a = stage_points(stage_a, rows_a, phase,
                                group_sizes={"A": 2, "B": 2})
        scored_b = stage_points(stage_b, rows_b, phase,
                                group_sizes={"A": 2, "B": 2})
        # Each group winner earns winner points; no A→B position offset.
        self.assertEqual([row["points"] for row in scored_a], [0, 2])
        self.assertEqual([row["points"] for row in scored_b], [0, 2])
        self.assertEqual([row["scored_position"] for row in scored_b], [1, 2])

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

    def test_qualifying_dns_round_is_never_the_dropped_worst(self):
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
        # a: 0 + DNS(2) + 0.  The DNS round stays counted, one attended 0 drops.
        self.assertEqual(by_entry["a"]["points"], 2)
        self.assertEqual(by_entry["a"]["dropped"], 1)
        dropped = [row for row in by_entry["a"]["rounds"]
                   if row.get("dropped")]
        self.assertEqual(dropped[0]["status"], "FIN")
        dns_rows = [row for row in by_entry["a"]["rounds"]
                    if row["status"] == "DNS"]
        self.assertTrue(dns_rows)
        self.assertTrue(all(not row["dropped"] for row in dns_rows))

    def test_qualifying_drop_keeps_at_least_one_attended_round(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["drop"] = {"worst": 2}
        stages = [
            {"id": f"q{round_no}", "phase_id": "qualifying",
             "kind": "qualifying", "round": round_no, "group": "A",
             "sequence": round_no, "entry_ids": ["a", "b"]}
            for round_no in (1, 2, 3)
        ]
        results = {
            "q1": [_result("a", 1), _result("b", 2)],
            "q2": [_result("b", 1)],
            "q3": [_result("b", 2)],
        }
        by_entry = {row["entry_id"]: row
                    for row in aggregate_phase(stages, results, phase)}
        # a missed q2 and q3 (both DNS/last) and has only one attended round.
        # Drop must keep that attended round; DNS rounds also stay counted.
        a = by_entry["a"]
        self.assertEqual(a["dropped"], 0)
        self.assertEqual(a["points"], 0 + 2 + 2)
        self.assertTrue(all(not row["dropped"] for row in a["rounds"]))
        self.assertEqual(sum(1 for row in a["rounds"]
                             if row["status"] == "DNS"), 2)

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
                                "reseed_format": "snake", "sizing": "even"})
        final["seed"]["mode"] = "random"
        final["points"]["basis"] = "round"
        q = raw["phases"][0]
        q["advance"] = {"mode": "top_n", "top_n": 2}
        q["groups"]["sizing"] = "even"
        fmt = normalize_format(raw)
        self.assertEqual(fmt["phases"][1]["groups"]["distribution"], "block")
        self.assertEqual(fmt["phases"][1]["groups"]["sizing"], "fill")
        self.assertEqual(fmt["phases"][1]["groups"]["reseed"], "none")
        self.assertEqual(fmt["phases"][1]["points"]["basis"], "group")
        self.assertEqual(fmt["phases"][1]["seed"]["mode"], "standings")
        # Qualifying keeps its fill/even choice.
        self.assertEqual(fmt["phases"][0]["groups"]["sizing"], "even")
        self.assertEqual(fmt["phases"][0]["advance"], {"mode": "rank"})

    def test_qualifying_tiebreak_filters_unavailable_with_default_drop(self):
        fmt = normalize_format("ifmar")
        # 3 rounds with 1 drop leave 2 counted results, so criteria that need
        # a third result are removed automatically.
        self.assertEqual(fmt["phases"][0]["seed"]["tiebreak"], [
            "points", "second_points", "best_round_time",
            "second_round_time", "best_lap", "second_best_lap", "seed"])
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

    def test_final_groups_lock_order_then_use_local_tiebreaks(self):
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
        self.assertEqual([row["points"] for row in rows], [0, 2, 0, 2])
        self.assertEqual([row["group"] for row in rows],
                         ["A", "A", "B", "B"])
        self.assertEqual([row["group_position"] for row in rows], [1, 2, 1, 2])
        self.assertEqual([row["group_size"] for row in rows], [2, 2, 2, 2])
        self.assertEqual(by["e1"]["best_finish"], 1)
        self.assertEqual(by["e3"]["best_finish"], 1)
        self.assertEqual(by["e1"]["wins"], 1)
        self.assertEqual(by["e3"]["wins"], 1)
        self.assertEqual(by["e3"]["seed"], 3)

    def test_group_priority_beats_points_even_when_group_a_dns(self):
        final_phase = normalize_format("3q3f")["phases"][1]
        final_phase["points"]["table"] = [100, 70, 50, 30]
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
            "fa": [_result("e1", 1),
                   _result("e2", 2, status="DNS", best_ms=None)],
            "fb": [_result("e3", 1), _result("e4", 2)],
        }
        rows = event_standings(event, results)
        self.assertEqual([row["entry_id"] for row in rows],
                         ["e1", "e2", "e3", "e4"])
        # A2 DNS earns group-A last place (70) while B1 earns winner points
        # (100); A2 still ranks above every Group B driver.
        self.assertEqual([row["points"] for row in rows], [100, 70, 100, 70])
        self.assertEqual([row["position"] for row in rows], [1, 2, 3, 4])

    def test_multileg_final_groups_drop_within_their_own_group(self):
        final_phase = normalize_format("3q3f")["phases"][1]
        final_phase["sessions"] = 3
        final_phase["drop"] = {"worst": 1}
        event = _event("3q3f", entries=4, min_size=2)
        event["format"]["phases"] = [final_phase]
        event["stages"] = []
        for round_no in (1, 2, 3):
            for group, ids in (("A", ["e1", "e2"]), ("B", ["e3", "e4"])):
                event["stages"].append({
                    "id": f"f{round_no}{group.lower()}",
                    "phase_id": final_phase["id"], "class_id": "c1",
                    "kind": "final", "round": round_no, "group": group,
                    "sequence": (round_no - 1) * 2 + (0 if group == "A" else 1),
                    "status": "saved", "entry_ids": ids,
                })
        results = {
            "f1a": [_result("e1", 1), _result("e2", 2)],
            "f1b": [_result("e3", 2), _result("e4", 1)],
            "f2a": [_result("e1", 2), _result("e2", 1)],
            "f2b": [_result("e3", 1), _result("e4", 2)],
            "f3a": [_result("e1", 1), _result("e2", 2)],
            "f3b": [_result("e3", 2), _result("e4", 1)],
        }
        rows = event_standings(event, results)
        by = {row["entry_id"]: row for row in rows}
        # e2 wins leg 2 (0 points), then drops a 2-point leg -> 2 total.
        # e3 wins leg 2 in Group B (0 points) and drops a 2-point leg -> 2.
        self.assertEqual(by["e1"]["points"], 0)
        self.assertEqual(by["e2"]["points"], 2)
        self.assertEqual(by["e3"]["points"], 2)
        self.assertEqual(by["e4"]["points"], 0)
        self.assertEqual([row["entry_id"] for row in rows],
                         ["e1", "e2", "e4", "e3"])
        self.assertEqual(by["e4"]["group_position"], 1)
        self.assertEqual(by["e3"]["group_position"], 2)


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

    def test_legacy_top_n_advance_is_normalized_to_rank(self):
        raw = default_format("3q3f")
        raw["phases"][0]["advance"] = {"mode": "top_n_plus_fastest",
                                       "top_n": 4, "fastest": 4}
        fmt = normalize_format(raw)
        self.assertEqual(fmt["phases"][0]["advance"], {"mode": "rank"})
        self.assertIsNone(fmt["phases"][1]["advance"])
        event = _event(fmt, entries=12, min_size=4)
        text = "\n".join(line for section in event_regulations(event)["sections"]
                         for line in section["lines"])
        self.assertIn("Ke final: semua peserta.", text)
        self.assertNotIn("Ke final: top", text)
        self.assertNotIn("pembalap tercepat", text)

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

    def test_publish_projection_sanitizes_laps_and_derives_stats(self):
        fmt = default_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = 1
        fmt["phases"][0]["drop"] = {"worst": 0}
        event = _event(fmt, entries=3)
        event["stages"] = build_stages(event)
        stage = event["stages"][0]
        stage["status"] = "saved"
        rows = [
            {**_result("e1", 1, best_ms=9000), "top3_ms": 9100},
            _result("e2", 2, best_ms=10000),
            _result("e3", 3, status="DNF", best_ms=10100),
        ]
        laps = [
            # e1: five valid laps supplied out of order, plus excluded laps.
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 5,
             "lap_ms": 9000, "source": "decoder", "valid": True,
             "account_id": "acc1", "track_id": "trk1"},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 1,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 2,
             "lap_ms": 11000, "source": "decoder", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 3,
             "lap_ms": 12000, "source": "decoder", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 4,
             "lap_ms": 9000, "source": "decoder", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 2,
             "lap_ms": 5000, "source": "estimated", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 3,
             "lap_ms": 100, "source": "decoder", "valid": False},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 4,
             "lap_ms": 100, "source": "synthetic", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 0,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            {"entry_id": "e1", "stage_id": stage["id"], "lap_no": 6,
             "lap_ms": 0, "source": "decoder", "valid": True},
            # e2: an estimated lap in the middle breaks consecutive windows.
            {"entry_id": "e2", "stage_id": stage["id"], "lap_no": 1,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            {"entry_id": "e2", "stage_id": stage["id"], "lap_no": 2,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            {"entry_id": "e2", "stage_id": stage["id"], "lap_no": 3,
             "lap_ms": 5000, "source": "estimated", "valid": False},
            {"entry_id": "e2", "stage_id": stage["id"], "lap_no": 4,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            {"entry_id": "e2", "stage_id": stage["id"], "lap_no": 5,
             "lap_ms": 10000, "source": "decoder", "valid": True},
            # e3: laps from another stage never attach to this result.
            {"entry_id": "e3", "stage_id": "other-stage", "lap_no": 1,
             "lap_ms": 8000, "source": "decoder", "valid": True},
            # Malformed rows are ignored.
            "bukan lap", None,
            {"entry_id": "e3", "stage_id": stage["id"], "lap_no": "x",
             "lap_ms": 9000, "source": "decoder", "valid": True},
        ]
        project_public_results(event, {stage["id"]: rows}, laps, final=True)
        results = {row["entry_id"]: row
                   for row in event["published_stages"][0]["results"]}
        e1 = results["e1"]
        self.assertEqual(e1["laps"], 5)
        self.assertEqual(e1["lap_details"], [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 11000, "source": "decoder"},
            {"lap_no": 3, "lap_ms": 12000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 9000, "source": "decoder"},
            {"lap_no": 5, "lap_ms": 9000, "source": "decoder"},
        ])
        # Stored stats win when positive; missing stats derive from real laps.
        self.assertEqual(e1["top3_ms"], 9100)
        self.assertEqual(e1["top5_ms"], 10200)
        self.assertEqual(e1["consecutive_ms"], 10000)
        self.assertEqual(e1["consecutive5_ms"], 10200)
        self.assertEqual([lap["lap_no"] for lap in e1["lap_details"]],
                         [1, 2, 3, 4, 5])
        for lap in e1["lap_details"]:
            self.assertEqual(set(lap), {"lap_no", "lap_ms", "source"})

        e2 = results["e2"]
        self.assertEqual(e2["lap_details"], [
            {"lap_no": 1, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 2, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 4, "lap_ms": 10000, "source": "decoder"},
            {"lap_no": 5, "lap_ms": 10000, "source": "decoder"},
        ])
        self.assertEqual(e2["top3_ms"], 10000)
        self.assertEqual(e2["top5_ms"], None)
        self.assertEqual(e2["consecutive_ms"], None)
        self.assertEqual(e2["consecutive5_ms"], None)

        e3 = results["e3"]
        self.assertEqual(e3["lap_details"], [])
        self.assertIsNone(e3["top3_ms"])
        self.assertIsNone(e3["top5_ms"])
        self.assertIsNone(e3["consecutive_ms"])
        self.assertIsNone(e3["consecutive5_ms"])
        self.assertNotIn("account_id", str(event["published_stages"]))
        self.assertNotIn("track_id", str(event["published_stages"]))
        self.assertNotIn("estimated", str(event["published_stages"]))
        self.assertNotIn("synthetic", str(event["published_stages"]))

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
        # DNS/DNQ last-place points and scored positions are local to a group.
        self.assertEqual([row["points"] for row in scored_a], [0, 2])
        self.assertEqual([row["points"] for row in scored_b], [0, 2])
        self.assertEqual([row["scored_position"] for row in scored_a], [1, 2])
        self.assertEqual([row["scored_position"] for row in scored_b], [1, 2])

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

    def test_manual_entries_only_before_qualifying_race_starts(self):
        event = _event("3q3f", entries=2)
        event["stages"] = build_stages(event)
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1)
        q1["status"] = "planned"
        self.assertEqual(can_edit_stage_entries(event, q1), (True, ""))
        q1["status"] = "ready"
        self.assertEqual(can_edit_stage_entries(event, q1), (True, ""))
        q1["status"] = "active"
        q1["race_started_at"] = None
        self.assertEqual(can_edit_stage_entries(event, q1), (True, ""))
        q1["race_started_at"] = 200.0
        allowed, reason = can_edit_stage_entries(event, q1)
        self.assertFalse(allowed)
        self.assertEqual(reason,
                         "Peserta hanya dapat diubah sebelum sesi dimulai")
        q1["race_started_at"] = None
        for status in ("live", "review", "saved", "locked", "published"):
            q1["status"] = status
            allowed, reason = can_edit_stage_entries(event, q1)
            self.assertFalse(allowed)
            self.assertEqual(reason,
                             "Peserta hanya dapat diubah sebelum sesi dimulai")

    def test_manual_entries_blocked_for_readonly_live_and_later_round(self):
        event = _event("3q3f", entries=4)
        event["stages"] = build_stages(event)
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1)
        q2 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 2)
        q2["status"] = "planned"
        q2["entry_ids"] = []
        event["published_at"] = 100.0
        allowed, reason = can_edit_stage_entries(event, q1)
        self.assertFalse(allowed)
        self.assertIn("dipublikasikan", reason)
        event.pop("published_at")

        q2["status"] = "live"
        allowed, reason = can_edit_stage_entries(event, q1)
        self.assertFalse(allowed)
        self.assertEqual(reason, "Masih ada race Event yang berjalan")
        q2["status"] = "planned"
        self.assertEqual(can_edit_stage_entries(event, q1), (True, ""))

        q2["status"] = "saved"
        allowed, reason = can_edit_stage_entries(event, q1)
        self.assertFalse(allowed)
        self.assertIn("Sesi setelahnya sudah dimulai", reason)

    def test_start_stage_rejects_duplicate_entries_in_group_or_round(self):
        event = _event("3q3f", entries=4)
        event["stages"] = build_stages(event)
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1)
        q1["entry_ids"] = ["e1", "e2", "e1"]
        with self.assertRaisesRegex(EventValidationError,
                                    "Peserta sesi tidak boleh ganda"):
            start_stage(event, q1["id"])
        self.assertEqual(q1["status"], "ready")

        q1["entry_ids"] = ["e1", "e2"]
        sibling = {
            "id": "q1b",
            "phase_id": q1["phase_id"],
            "kind": "qualifying",
            "round": q1["round"],
            "group": "B",
            "name": "Q1B",
            "class_id": q1["class_id"],
            "status": "ready",
            "entry_ids": ["e2", "e4"],
            "grid": ["e2", "e4"],
            "seed": {"source": "manual", "order": ["e2", "e4"],
                     "locked_at": None},
            "sequence": int(q1["sequence"]) + 1,
        }
        event["stages"].append(sibling)
        with self.assertRaisesRegex(
                EventValidationError,
                "tidak boleh berada di lebih dari satu grup"):
            start_stage(event, q1["id"])
        self.assertEqual(q1["status"], "ready")

        sibling["entry_ids"] = ["e3", "e4"]
        sibling["grid"] = ["e3", "e4"]
        sibling["seed"]["order"] = ["e3", "e4"]
        start_stage(event, q1["id"])
        self.assertEqual(q1["status"], "live")
        self.assertIsNotNone(q1.get("race_started_at"))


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


class ClassificationModeTests(unittest.TestCase):
    def _time_stages(self):
        return [{
            "id": f"q{round_no}",
            "phase_id": "qualifying",
            "kind": "qualifying",
            "round": round_no,
            "group": "A",
            "name": f"Q{round_no}A",
            "class_id": "c1",
            "sequence": round_no,
            "entry_ids": ["a", "b", "c", "d"],
        } for round_no in (1, 2, 3)]

    def test_default_and_best_result_normalization(self):
        fmt = default_format("3q3f")
        self.assertEqual(fmt["phases"][0]["classification"],
                         {"mode": "points_drop"})
        self.assertEqual(fmt["phases"][1]["classification"],
                         {"mode": "points_drop"})
        self.assertFalse(fmt["phases"][0]["seed"]["include_dropped"])
        raw = default_format("ifmar")
        raw["phases"][0]["classification"] = {"mode": "best_result"}
        raw["phases"][1]["classification"] = {"mode": "best_result"}
        normalized = normalize_format(raw)
        self.assertEqual(normalized["phases"][0]["classification"],
                         {"mode": "best_result"})
        self.assertEqual(normalized["phases"][1]["classification"],
                         {"mode": "points_drop"})
        legacy = default_format("ifmar")
        legacy["phases"][0].pop("classification", None)
        self.assertEqual(
            normalize_format(legacy)["phases"][0]["classification"],
            {"mode": "points_drop"})
        raw["phases"][0]["classification"] = {"mode": "bogus"}
        with self.assertRaisesRegex(EventError, "Mode klasifikasi tidak dikenal"):
            normalize_format(raw)

    def test_legacy_best_lap_and_best_round_migrate_to_best_result_rank(self):
        raw = default_format("ifmar")
        raw["phases"][0]["classification"] = {"mode": "best_lap"}
        raw["phases"][0]["rank"] = "result"
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["classification"],
                         {"mode": "best_result"})
        self.assertEqual(normalized["rank"], "best")

        raw["phases"][0]["classification"] = {"mode": "best_round"}
        raw["phases"][0]["rank"] = "best"
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["classification"],
                         {"mode": "best_result"})
        self.assertEqual(normalized["rank"], "result")

    def test_tiebreak_availability_follows_drop_and_include_dropped(self):
        full = ["points", "second_points", "third_points",
                "best_round_time", "second_round_time", "best_lap",
                "second_best_lap", "third_best_lap", "seed"]
        raw = default_format("ifmar")
        q = raw["phases"][0]
        q["seed"]["tiebreak"] = list(full)
        q["seed"]["include_dropped"] = False
        q["drop"] = {"worst": 1}
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["seed"]["tiebreak"], [
            "points", "second_points", "best_round_time",
            "second_round_time", "best_lap", "second_best_lap", "seed"])
        self.assertFalse(normalized["seed"]["include_dropped"])

        raw["phases"][0]["seed"]["include_dropped"] = True
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["seed"]["tiebreak"], full)
        self.assertTrue(normalized["seed"]["include_dropped"])

        # Without a drop there is nothing to include, so the option resets.
        raw["phases"][0]["drop"] = {"worst": 0}
        normalized = normalize_format(raw)["phases"][0]
        self.assertFalse(normalized["seed"]["include_dropped"])
        self.assertEqual(normalized["seed"]["tiebreak"], full)

        # A single-round phase only has one result for tie-breaks.
        raw = default_format("ifmar")
        q = raw["phases"][0]
        q["sessions"] = 1
        q["drop"] = {"worst": 0}
        q["seed"]["tiebreak"] = [
            "second_points", "third_best_lap", "third_points"]
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["seed"]["tiebreak"], [
            "points", "best_round_time", "best_lap", "seed"])

        # best_result uses every round as tie-break material, even with drop.
        raw = default_format("ifmar")
        raw["phases"][0]["classification"] = {"mode": "best_result"}
        raw["phases"][0]["seed"]["tiebreak"] = list(full)
        raw["phases"][0]["seed"]["include_dropped"] = True
        normalized = normalize_format(raw)["phases"][0]
        self.assertEqual(normalized["seed"]["tiebreak"], full)
        self.assertFalse(normalized["seed"]["include_dropped"])

    def test_best_result_best_rank_uses_best_lap_round(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["classification"] = {"mode": "best_result"}
        phase["rank"] = "best"
        results = {
            "q1": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=9500),
                   _result("c", 3, best_ms=9500),
                   _result("d", 4, status="DNS", best_ms=None)],
            "q2": [_result("a", 1, best_ms=9000),
                   _result("b", 2, best_ms=10000),
                   _result("c", 3, best_ms=11000),
                   _result("d", 4, status="DNS", best_ms=None)],
            "q3": [_result("a", 1, best_ms=12000),
                   _result("b", 2, best_ms=10100),
                   _result("c", 3, status="DNS", best_ms=None),
                   _result("d", 4, status="DNS", best_ms=None)],
        }
        rows = aggregate_phase(self._time_stages(), results, phase)
        self.assertEqual([row["entry_id"] for row in rows],
                         ["a", "b", "c", "d"])
        self.assertTrue(all(row["points"] == 0 for row in rows))
        self.assertTrue(all(row["dropped"] == 0 for row in rows))
        self.assertTrue(all(row["classification_mode"] == "best_result"
                            for row in rows))
        self.assertTrue(all(row["classification_rank"] == "best"
                            for row in rows))
        a, b, c, d = rows
        self.assertEqual((a["best_result_stage_id"], a["best_lap"],
                          a["second_best_lap"]), ("q2", 9000, 10000))
        self.assertEqual(
            [(r["round"], r["status"], r["counted"], r["best_round"])
             for r in a["rounds"]],
            [(1, "FIN", True, False), (2, "FIN", True, True),
             (3, "FIN", True, False)])
        self.assertEqual((b["best_result_stage_id"], b["best_lap"],
                          b["second_best_lap"]), ("q1", 9500, 10000))
        self.assertEqual((c["best_result_stage_id"], c["best_lap"],
                          c["second_best_lap"]), ("q1", 9500, 11000))
        self.assertEqual([r["counted"] for r in c["rounds"]],
                         [True, True, False])
        self.assertEqual(c["rounds"][2]["status"], "DNS")
        self.assertIsNone(d["best_lap"])
        self.assertIsNone(d["best_result_stage_id"])
        self.assertIsNone(d["best_result_key"])
        self.assertEqual([r["counted"] for r in d["rounds"]],
                         [False, False, False])

    def test_best_result_result_rank_uses_best_round_order(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["classification"] = {"mode": "best_result"}
        phase["rank"] = "result"
        results = {
            "q1": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=12000),
                   _result("c", 3, best_ms=11000),
                   _result("d", 4, status="DNS", best_ms=None)],
            "q2": [_result("a", 1, best_ms=11000),
                   _result("b", 2, best_ms=11500),
                   _result("c", 3, best_ms=9000),
                   _result("d", 4, status="DNS", best_ms=None)],
            "q3": [{"entry_id": "a", "position": 1, "status": "FIN",
                    "best_ms": 9000, "total_ms": None, "laps": 0},
                   _result("b", 2, status="DNS", best_ms=None),
                   _result("c", 3, best_ms=9000),
                   _result("d", 4, status="DNS", best_ms=None)],
        }
        results["q1"][1]["total_ms"] = 48000
        results["q1"][2]["total_ms"] = 48000
        results["q2"][0]["total_ms"] = 49000
        results["q2"][1]["total_ms"] = 48000
        results["q2"][2]["total_ms"] = 60000
        results["q3"][2]["total_ms"] = 60000
        rows = aggregate_phase(self._time_stages(), results, phase)
        self.assertEqual([row["entry_id"] for row in rows],
                         ["c", "b", "a", "d"])
        self.assertTrue(all(row["points"] == 0 for row in rows))
        self.assertTrue(all(row["dropped"] == 0 for row in rows))
        self.assertTrue(all(row["classification_mode"] == "best_result"
                            for row in rows))
        self.assertTrue(all(row["classification_rank"] == "result"
                            for row in rows))
        c, b, a, d = rows
        self.assertEqual(c["best_result_key"], (0, -5, 48000, 11000))
        self.assertEqual(c["best_result_stage_id"], "q1")
        self.assertEqual(b["best_result_key"], (0, -5, 48000, 11500))
        self.assertEqual(b["best_result_stage_id"], "q2")
        self.assertEqual(a["best_result_key"], (0, -5, 49000, 11000))
        self.assertEqual(a["best_result_stage_id"], "q2")
        self.assertEqual([(r["round"], r["status"], r["counted"],
                           r["best_round"]) for r in a["rounds"]],
                         [(1, "FIN", True, False), (2, "FIN", True, True),
                          (3, "DNQ", False, False)])
        self.assertEqual([r["best_round"] for r in c["rounds"]],
                         [True, False, False])
        self.assertEqual([r["best_round"] for r in b["rounds"]],
                         [False, True, False])
        self.assertIsNone(d["best_result_key"])
        self.assertIsNone(d["best_result_stage_id"])
        self.assertEqual([r["counted"] for r in d["rounds"]],
                         [False, False, False])

    def test_best_result_follows_each_rank_metric(self):
        def phase_for(rank):
            phase = normalize_format("ifmar")["phases"][0]
            phase["classification"] = {"mode": "best_result"}
            phase["rank"] = rank
            phase["target"] = "laps"
            phase["value"] = 5
            return phase

        # Three rounds per driver.  Driver a has the fastest single lap,
        # driver b the fastest top-3 average, and driver c the fastest
        # consecutive 3-lap average.  Each rank should pick its own winner.
        def row(entry_id, position, best, top3, consecutive, total):
            return {
                "entry_id": entry_id, "position": position, "status": "FIN",
                "best_ms": best, "total_ms": total, "laps": 5,
                "top3_ms": top3, "top5_ms": top3,
                "consecutive_ms": consecutive, "consecutive5_ms": consecutive,
            }
        results = {
            "q1": [row("a", 1, 9000, 12000, 15000, 60000),
                   row("b", 2, 9500, 10000, 14000, 62000),
                   row("c", 3, 9800, 11000, 12000, 63000)],
            "q2": [row("a", 1, 9200, 12500, 15500, 61000),
                   row("b", 2, 9600, 10200, 14200, 62500),
                   row("c", 3, 9900, 11200, 12200, 63500)],
            "q3": [row("a", 1, 9400, 12800, 15800, 62000),
                   row("b", 2, 9700, 10400, 14400, 63000),
                   row("c", 3, 10000, 11400, 12400, 64000)],
        }
        # Reset per-rank fixture so each round has a different leader.
        leaders = {
            "best": ("a", {"a": (9000, 12500, 16000, 61000),
                           "b": (9300, 10000, 14000, 60000),
                           "c": (9600, 11200, 12200, 62000)}),
            "top3": ("b", {"a": (9000, 13000, 16000, 61000),
                           "b": (9300, 10000, 14000, 60000),
                           "c": (9600, 11200, 12200, 62000)}),
            "consecutive3": ("c", {"a": (9000, 12500, 16000, 61000),
                                   "b": (9300, 10000, 14000, 60000),
                                   "c": (9600, 11200, 12200, 62000)}),
        }
        for rank, (winner, metrics) in leaders.items():
            phase = phase_for(rank)
            phase["seed"]["tiebreak"] = ["seed"]
            results = {}
            for round_no in (1, 2, 3):
                results[f"q{round_no}"] = [
                    row(entry_id,
                        2 if entry_id == winner else (1 if entry_id == "a"
                                                      and winner != "a" else 3),
                        *values)
                    for entry_id, values in metrics.items()]
            # Every driver's best round uses the same per-driver numbers, so
            # the rank metric alone determines the winner.
            rows = aggregate_phase(self._time_stages(), results, phase)
            self.assertEqual(rows[0]["entry_id"], winner, rank)
            self.assertEqual(rows[0]["best_result_key"][0], 0, rank)

    def test_points_tiebreak_include_dropped_can_change_order(self):
        phase = normalize_format("3q3f")["phases"][0]
        phase["sessions"] = 2
        phase["drop"] = {"worst": 1}
        phase["seed"]["tiebreak"] = ["second_best_lap", "seed"]
        phase["seed"]["include_dropped"] = False
        stages = [{
            "id": f"q{round_no}", "phase_id": "qualifying",
            "kind": "qualifying", "round": round_no, "group": "A",
            "name": f"Q{round_no}A", "class_id": "c1",
            "sequence": round_no, "entry_ids": ["b", "a"],
        } for round_no in (1, 2)]
        results = {
            "q1": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=12000)],
            "q2": [_result("a", 2, best_ms=11000),
                   _result("b", 1, best_ms=10000)],
        }
        results["q1"][0]["total_ms"] = 50000
        results["q1"][1]["total_ms"] = 60000
        results["q2"][0]["total_ms"] = 55000
        results["q2"][1]["total_ms"] = 50000
        rows = aggregate_phase(stages, results, phase)
        by_entry = {row["entry_id"]: row for row in rows}
        self.assertEqual(by_entry["a"]["points"], 0)
        self.assertEqual(by_entry["b"]["points"], 0)
        self.assertEqual(by_entry["a"]["second_best_lap"], None)
        # second_best_lap is unavailable with only one counted round, so the
        # seeded driver b wins the tie.
        self.assertEqual([row["entry_id"] for row in rows], ["b", "a"])
        self.assertFalse(rows[0]["include_dropped"])

        phase["seed"]["include_dropped"] = True
        rows = aggregate_phase(stages, results, phase)
        by_entry = {row["entry_id"]: row for row in rows}
        self.assertEqual(by_entry["a"]["points"], 0)
        self.assertEqual(by_entry["b"]["points"], 0)
        self.assertEqual(by_entry["a"]["second_best_lap"], 11000)
        self.assertEqual(by_entry["b"]["second_best_lap"], 12000)
        # The dropped rounds stay out of the official total but now feed the
        # tie-breaker, putting a ahead.
        self.assertEqual([row["entry_id"] for row in rows], ["a", "b"])
        self.assertTrue(rows[0]["include_dropped"])

    def test_regulations_describe_best_result_with_rank(self):
        event = _event("3q3f", entries=2)
        expectations = (
            ("result", "Hasil sesi",
             "Klasifikasi kualifikasi: 1 hasil terbaik — satu ronde terbaik "
             "per pembalap, diurutkan dengan Peringkat Hasil sesi; drop "
             "tidak dipakai."),
            ("best", "Lap tercepat",
             "Klasifikasi kualifikasi: 1 hasil terbaik — satu ronde terbaik "
             "per pembalap, diurutkan dengan Peringkat Lap tercepat; drop "
             "tidak dipakai."),
        )
        for rank, rank_label, classification_line in expectations:
            event["format"]["phases"][0]["classification"] = {
                "mode": "best_result"}
            event["format"]["phases"][0]["rank"] = rank
            sheet = event_regulations(event)
            text = "\n".join(line for section in sheet["sections"]
                             for line in section["lines"])
            self.assertIn(classification_line, text)
            self.assertIn("Drop worst: diabaikan untuk klasifikasi "
                          "1 hasil terbaik.", text)
            self.assertIn("  Poin: tidak dipakai untuk klasifikasi "
                          "1 hasil terbaik.", text)
            self.assertIn("Tie-breaker: Poin ronde terbaik → Poin ronde "
                          "terbaik kedua → Lap/waktu ronde terbaik → "
                          "Lap/waktu ronde terbaik kedua → Lap tercepat → "
                          "Lap tercepat kedua → Urutan kualifikasi.", text)
            self.assertNotIn("0, 2, 3, ... (IFMAR). DNQ/DNS memakai poin "
                             "posisi terakhir.", text.split("Final:")[0])
        english = event_regulations(event, "en")
        english_text = "\n".join(line for section in english["sections"]
                                 for line in section["lines"])
        self.assertIn("Qualifying classification: Best result", english_text)
        self.assertIn("ranked by Fastest lap", english_text)

        event["format"]["phases"][0]["classification"] = {
            "mode": "points_drop"}
        text = "\n".join(line for section in event_regulations(event)["sections"]
                         for line in section["lines"])
        self.assertIn("Poin: 0, 2, 3, ... (IFMAR). DNQ/DNS memakai poin "
                      "posisi terakhir.", text)

    def test_regulations_mention_include_dropped_tiebreak_pool(self):
        event = _event("3q3f", entries=2)
        q = event["format"]["phases"][0]
        q["seed"]["include_dropped"] = True
        text = "\n".join(line for section in event_regulations(event)["sections"]
                         for line in section["lines"])
        self.assertIn("Bahan tie-breaker: termasuk hasil yang di-drop.", text)
        english = event_regulations(event, "en")
        english_text = "\n".join(line for section in english["sections"]
                                 for line in section["lines"])
        self.assertIn("Tie-breaker pool: includes dropped results.",
                      english_text)

    def test_points_mode_entry_without_rounds_sorts_last(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": "q1a", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["z", "y"]},
            {"id": "q1b", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "B", "sequence": 2, "entry_ids": ["a"]},
        ]
        results = {"q1a": [_result("y", 1, best_ms=10000),
                           _result("z", 2, best_ms=11000)]}
        rows = aggregate_phase(stages, results, phase, roster=["y", "z", "a"])
        self.assertEqual([row["entry_id"] for row in rows], ["y", "z", "a"])
        self.assertEqual(rows[0]["points"], 0.0)
        self.assertEqual(rows[1]["points"], 2.0)
        self.assertEqual(rows[2]["rounds"], [])
        del phase
        from app.events import _summary_key
        zero_round = {"entry_id": "a", "points": 0, "rounds": [],
                      "seed": 1, "best_round_time": None, "best_lap": None,
                      "second_best_lap": None}
        one_round = {"entry_id": "y", "points": 5, "rounds": [{}], "seed": 2,
                     "best_round_time": None, "best_lap": None,
                     "second_best_lap": None}
        ranked = sorted([zero_round, one_round],
                        key=lambda row: _summary_key(
                            row, normalize_format("ifmar")["phases"][0]))
        self.assertEqual([row["entry_id"] for row in ranked], ["y", "a"])


class QualifyingRosterTests(unittest.TestCase):
    def _qualifying_only_format(self, sessions=1):
        fmt = normalize_format("3q3f")
        fmt["phases"] = [fmt["phases"][0]]
        fmt["phases"][0]["sessions"] = sessions
        fmt["phases"][0]["drop"] = {"worst": 0}
        fmt["phases"][0]["groups"]["min"] = 1
        return fmt

    def test_late_entry_keeps_missed_round_dns_and_drops_only_attended(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": "q1", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b"]},
            {"id": "q2", "phase_id": "qualifying", "kind": "qualifying",
             "round": 2, "group": "A", "sequence": 2,
             "entry_ids": ["a", "b", "c"]},
            {"id": "q3", "phase_id": "qualifying", "kind": "qualifying",
             "round": 3, "group": "A", "sequence": 3,
             "entry_ids": ["a", "b", "c"]},
        ]
        results = {
            "q1": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=11000)],
            "q2": [_result("a", 1, best_ms=10000),
                   _result("b", 2, best_ms=11000),
                   _result("c", 3, best_ms=12000)],
            "q3": [_result("c", 1, best_ms=9000),
                   _result("a", 2, best_ms=10000),
                   _result("b", 3, best_ms=11000)],
        }
        rows = aggregate_phase(stages, results, phase, roster=["a", "b", "c"])
        self.assertEqual([row["entry_id"] for row in rows], ["a", "c", "b"])
        by_id = {row["entry_id"]: row for row in rows}
        self.assertEqual(by_id["a"]["points"], 0.0)
        self.assertEqual(by_id["b"]["points"], 4.0)
        self.assertEqual(by_id["c"]["points"], 3.0)
        c = by_id["c"]
        self.assertEqual(c["dropped"], 1)
        self.assertEqual(
            [(r["round"], r["status"], r["points"], r["dropped"],
              r["stage_id"]) for r in c["rounds"]],
            [(1, "DNS", 3.0, False, None),
             (2, "FIN", 3.0, True, "q2"),
             (3, "FIN", 0.0, False, "q3")])
        b = by_id["b"]
        self.assertEqual([r["dropped"] for r in b["rounds"]],
                         [False, False, True])
        self.assertEqual(b["rounds"][2]["points"], 3.0)
        a = by_id["a"]
        self.assertEqual([r["dropped"] for r in a["rounds"]],
                         [False, False, True])

    def test_qualifying_standings_use_active_roster_and_skip_empty_classes(self):
        fmt = self._qualifying_only_format()
        fmt["phases"][0]["drop"] = {"worst": 0}
        classes = [{"id": "c1", "name": "Buggy"},
                   {"id": "c2", "name": "Truck"}]
        event = {
            "id": "ev1", "club_id": "club1", "name": "T",
            "status": "running", "classes": classes,
            "entries": [
                {"id": "e1", "class_id": "c1", "status": "checked_in",
                 "name": "D1"},
                {"id": "e2", "class_id": "c1", "status": "checked_in",
                 "name": "D2"},
                {"id": "e3", "class_id": "c1", "status": "withdrawn",
                 "name": "D3"},
                {"id": "e4", "class_id": "c1", "status": "rejected",
                 "name": "D4"},
                {"id": "e5", "class_id": "c1", "status": "checked_in",
                 "name": "D5"},
                {"id": "t1", "class_id": "c2", "status": "checked_in",
                 "name": "T1"},
            ],
            "format": fmt, "stages": [],
        }
        event["stages"] = [{
            "id": "q1", "phase_id": "qualifying", "kind": "qualifying",
            "round": 1, "group": "A", "sequence": 1, "class_id": "c1",
            "entry_ids": ["e1", "e2", "e3"],
        }]
        results = {"q1": [_result("e1", 2, best_ms=10000),
                          _result("e2", 1, best_ms=9000),
                          _result("e3", 3, best_ms=8000)]}
        rows = qualifying_standings(event, results)
        self.assertEqual([row["entry_id"] for row in rows],
                         ["e2", "e1", "e5"])
        self.assertTrue(all(row["provisional"] for row in rows))
        self.assertTrue(all(row["class_id"] == "c1" for row in rows))
        self.assertEqual(rows[0]["class_name"], "Buggy")
        self.assertEqual([row["points"] for row in rows], [2.0, 3.0, 4.0])
        self.assertEqual(rows[2]["rounds"][0]["status"], "DNS")
        self.assertIsNone(rows[2]["rounds"][0]["stage_id"])
        standings = event_standings(event, results)
        self.assertEqual([row["entry_id"] for row in standings],
                         ["e2", "e1", "e5"])
        self.assertTrue(all(row["phase_id"] == "qualifying"
                            for row in standings))

    def test_final_phase_ignores_roster(self):
        final = normalize_format("ifmar")["phases"][1]
        stages = [{
            "id": "f1", "phase_id": "final", "kind": "final", "round": 1,
            "group": "A", "sequence": 1, "class_id": "c1",
            "entry_ids": ["e1", "e2"],
        }]
        results = {"f1": [_result("e1", 1, best_ms=9000),
                          _result("e2", 2, best_ms=9500)]}
        rows = aggregate_phase(stages, results, final,
                               roster=["e1", "e2", "ghost"])
        self.assertEqual([row["entry_id"] for row in rows], ["e1", "e2"])
        self.assertEqual(rows[0]["points"], 0.0)

        event = {
            "id": "ev2", "club_id": "club1", "name": "T",
            "status": "running", "classes": [{"id": "c1", "name": "Buggy"}],
            "entries": [
                {"id": "e1", "class_id": "c1", "status": "checked_in",
                 "name": "D1"},
                {"id": "e2", "class_id": "c1", "status": "checked_in",
                 "name": "D2"},
                {"id": "e3", "class_id": "c1", "status": "checked_in",
                 "name": "D3"},
            ],
            "format": normalize_format("ifmar"),
            "stages": [
                {"id": "q1", "phase_id": "qualifying", "kind": "qualifying",
                 "round": 1, "group": "A", "sequence": 1, "class_id": "c1",
                 "entry_ids": ["e1", "e2"]},
                {"id": "f1", "phase_id": "final", "kind": "final",
                 "round": 1, "group": "A", "sequence": 2, "class_id": "c1",
                 "entry_ids": ["e1", "e2"]},
            ],
        }
        standings = event_standings(event, {
            "q1": [_result("e1", 1, best_ms=9000),
                   _result("e2", 2, best_ms=9500)],
            "f1": results["f1"],
        })
        self.assertEqual([row["entry_id"] for row in standings], ["e1", "e2"])
        self.assertTrue(all(row["phase_id"] == "final" for row in standings))

    def test_same_round_duplicate_rows_use_best_metric_then_earliest(self):
        phase = normalize_format("ifmar")["phases"][0]
        phase["drop"] = {"worst": 0}
        stages = [
            {"id": "q1a", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["a", "b"]},
            {"id": "q1b", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "B", "sequence": 2,
             "entry_ids": ["a", "c"]},
        ]
        results = {
            "q1a": [_result("a", 2, best_ms=11000),
                    _result("b", 1, best_ms=10000)],
            "q1b": [_result("a", 1, best_ms=9000),
                    _result("c", 2, best_ms=12000)],
        }
        rows = aggregate_phase(stages, results, phase)
        self.assertEqual([row["entry_id"] for row in rows], ["a", "b", "c"])
        by_id = {row["entry_id"]: row for row in rows}
        self.assertEqual([(r["stage_id"], r["best_ms"])
                          for r in by_id["a"]["rounds"]],
                         [("q1b", 9000)])
        self.assertEqual(by_id["a"]["points"], 0.0)

        results = {
            "q1a": [_result("a", 1, best_ms=10000),
                    _result("b", 2, best_ms=11000)],
            "q1b": [_result("a", 1, best_ms=10000),
                    _result("c", 2, best_ms=12000)],
        }
        rows = aggregate_phase(stages, results, phase)
        by_id = {row["entry_id"]: row for row in rows}
        self.assertEqual([(r["stage_id"], r["best_ms"])
                          for r in by_id["a"]["rounds"]],
                         [("q1a", 10000)])

    def test_unsaved_stage_suppresses_dns_and_future_rounds_not_invented(self):
        phase = normalize_format("ifmar")["phases"][0]
        stages = [
            {"id": "q1a", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "A", "sequence": 1,
             "entry_ids": ["e1", "e2"]},
            {"id": "q1b", "phase_id": "qualifying", "kind": "qualifying",
             "round": 1, "group": "B", "sequence": 2,
             "entry_ids": ["e3", "e4"]},
            {"id": "q2", "phase_id": "qualifying", "kind": "qualifying",
             "round": 2, "group": "A", "sequence": 3,
             "entry_ids": ["e1", "e2", "e3", "e4"]},
        ]
        results = {"q1a": [_result("e1", 1, best_ms=9000),
                           _result("e2", 2, best_ms=10000)]}
        rows = aggregate_phase(stages, results, phase,
                               roster=["e1", "e2", "e3", "e4"])
        self.assertEqual([row["entry_id"] for row in rows],
                         ["e1", "e2", "e3", "e4"])
        by_id = {row["entry_id"]: row for row in rows}
        self.assertEqual([r["round"] for r in by_id["e1"]["rounds"]], [1])
        self.assertEqual(by_id["e3"]["rounds"], [])
        self.assertEqual(by_id["e4"]["rounds"], [])
        self.assertEqual(by_id["e3"]["points"], 0)

    def test_seed_round_and_advance_include_late_active_entries_last(self):
        event = _event("3q3f", entries=2, min_size=1)
        event["stages"] = build_stages(event)
        event["entries"].append({"id": "e3", "class_id": "c1",
                                 "status": "checked_in", "name": "Driver 3"})
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 1)
        q1["status"] = "saved"
        q1["result_id"] = "r1"
        results = {q1["id"]: [_result("e1", 1, best_ms=9000),
                              _result("e2", 2, best_ms=9500)]}
        seed_round(event, results, "qualifying", 2)
        q2 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying" and stage["round"] == 2)
        self.assertEqual(q2["entry_ids"], ["e1", "e2", "e3"])
        self.assertEqual(q2["status"], "ready")

        fmt = self._qualifying_only_format()
        fmt["phases"].append(normalize_format("3q3f")["phases"][1])
        fmt["phases"][1]["groups"]["min"] = 1
        event = _event(fmt, entries=2)
        event["stages"] = build_stages(event)
        event["entries"].append({"id": "e3", "class_id": "c1",
                                 "status": "checked_in", "name": "Driver 3"})
        q1 = next(stage for stage in event["stages"]
                  if stage["kind"] == "qualifying")
        q1["status"] = "saved"
        q1["result_id"] = "r1"
        results = {q1["id"]: [_result("e1", 1, best_ms=9000),
                              _result("e2", 2, best_ms=9500)]}
        from app.events import advance_phase
        advance_phase(event, results, "qualifying")
        final = next(stage for stage in event["stages"]
                     if stage["kind"] == "final")
        self.assertEqual(final["entry_ids"], ["e1", "e2", "e3"])
        self.assertEqual(final["status"], "ready")


class TrackRecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.store.save_track({"id": "track1", "name": "Track 1",
                               "active": True})
        self.store.save_track({"id": "track2", "name": "Track 2",
                               "active": True})
        self.store.save_class({"id": "cls-a", "name": "Buggy"})
        self.store.save_class({"id": "cls-b", "name": "Truck"})

    def _race(self, rid, class_id, class_name, best_ms, name, *,
              track_id="track1"):
        self.store.simpan_race({
            "id": rid, "name": rid, "track_id": track_id,
            "track_name": "Track", "started_at": 1, "ended_at": 2,
            "status": "saved",
            "cfg": {"class_id": class_id, "class_name": class_name},
            "drivers": [{"name": name, "nick": name, "best_ms": best_ms}],
        })

    def _published_event(self, event_id, laps, *, classes=None,
                         track_id="track1"):
        return {
            "id": event_id, "name": "Event", "club_id": "club1",
            "status": "completed", "published_at": 123.0,
            "results_state": "final",
            "track": {"local_id": track_id, "name": "Track"},
            "classes": classes or [{"id": "cls-a", "name": "Buggy"}],
            "entries": [], "format": "3q3f", "stages": [],
            "published_best_laps": laps,
        }

    @staticmethod
    def _records(track):
        return [(item["class_id"], item["best_ms"], item["holder"])
                for item in track["records"]]

    def test_archived_event_and_unknown_class_do_not_leak_records(self):
        self._race("r1", "cls-a", "Buggy", 9000, "Alpha")
        self._race("r2", "cls-ghost", "Ghost", 7000, "Ghost")
        self._race("r3", "", "Tanpa kelas", 12000, "Old")
        self.store.save_event(self._published_event("ev-pub", [
            {"entry_id": "e1", "class_id": "cls-a", "class_name": "Buggy",
             "best_ms": 8500, "name": "Beta"},
            {"entry_id": "e2", "class_id": "cls-ghost",
             "class_name": "Ghost", "best_ms": 6000, "name": "GhostEv"},
        ]))
        self.store.recompute_track_records("track1")
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-a", 8500, "Beta"), ("", 12000, "Old")])
        self.assertEqual((track["best_ms"], track["holder"]), (8500, "Beta"))

        self.store.archive_event("ev-pub", True)
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-a", 9000, "Alpha"), ("", 12000, "Old")])
        self.assertEqual((track["best_ms"], track["holder"]), (9000, "Alpha"))

        self.store.archive_event("ev-pub", False)
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-a", 8500, "Beta"), ("", 12000, "Old")])
        self.assertEqual((track["best_ms"], track["holder"]), (8500, "Beta"))
        self.store.delete_event("ev-pub")
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-a", 9000, "Alpha"), ("", 12000, "Old")])
        self.assertEqual((track["best_ms"], track["holder"]), (9000, "Alpha"))

    def test_archive_and_delete_event_refresh_tracks_from_event_laps(self):
        self._race("r1", "cls-a", "Buggy", 9000, "Alpha")
        self.store.save_event(self._published_event("ev-pub", []))
        self.store.save_event_stage_result(
            "ev-pub", "stage-x", "cls-a", [], track_id="track2",
            laps=[{"entry_id": "e1", "lap_ms": 9000, "valid": True}])
        self.store.perbarui_rekor("track2", 5000, "Stale",
                                  class_id="cls-a", class_name="Buggy")
        self.assertEqual(self._records(self.store.track("track2")),
                         [("cls-a", 5000, "Stale")])
        self.store.archive_event("ev-pub", True)
        self.assertEqual(self.store.track("track2")["records"], [])
        self.assertIsNone(self.store.track("track2")["best_ms"])
        self.store.archive_event("ev-pub", False)
        self.store.perbarui_rekor("track2", 5000, "Stale",
                                  class_id="cls-a", class_name="Buggy")
        self.store.delete_event("ev-pub")
        self.assertEqual(self.store.track("track2")["records"], [])
        self.assertIsNone(self.store.track("track2")["best_ms"])
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [("cls-a", 9000, "Alpha")])
        self.assertEqual((track["best_ms"], track["holder"]), (9000, "Alpha"))

    def test_delete_class_clears_track_records_everywhere(self):
        self._race("r3", "", "Tanpa kelas", 12000, "Old")
        self._race("r-cb", "cls-b", "Truck", 8500, "BetaB")
        self.store.save_event(self._published_event("ev-class", [
            {"entry_id": "e1", "class_id": "cls-a", "class_name": "Buggy",
             "best_ms": 5000, "name": "GhostA"},
            {"entry_id": "e2", "class_id": "cls-b", "class_name": "Truck",
             "best_ms": 8000, "name": "BetaB"},
        ], classes=[{"id": "cls-b", "name": "Truck"}]))
        self.store.recompute_track_records("track1")
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-a", 5000, "GhostA"), ("cls-b", 8000, "BetaB"),
            ("", 12000, "Old")])
        self.store.perbarui_rekor("track2", 7000, "OldA",
                                  class_id="cls-a", class_name="Buggy")
        self.store.perbarui_rekor("track2", 7500, "OldB",
                                  class_id="cls-b", class_name="Truck")
        self.assertTrue(self.store.delete_class("cls-a"))
        track = self.store.track("track1")
        self.assertEqual(self._records(track), [
            ("cls-b", 8000, "BetaB"), ("", 12000, "Old")])
        self.assertEqual((track["best_ms"], track["holder"]), (8000, "BetaB"))
        self.assertEqual(self.store.track("track2")["records"], [])
        self.assertIsNone(self.store.track("track2")["best_ms"])
        self.assertIsNone(self.store.track("track2")["holder"])


if __name__ == "__main__":
    unittest.main()
