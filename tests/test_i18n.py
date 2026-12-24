"""UI language: Indonesian source strings with an optional English layer."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.championships import (_ranking_criteria, _snapshot_rules,
                              normalize_rules, publish_championship_class,
                              refresh_published_standings)
from app.club import ClubStore
from app.config import Config
from app.engine import Engine
from app.events import (build_stages, default_format, default_formats,
                        event_regulations, event_summary, format_summary,
                        normalize_event)
from app.i18n import dictionary, normalize_language, translate, translate_all
from app.webapp import AppContext, EventBus, make_handler

ROOT = Path(__file__).resolve().parents[1]


def seed_championship_fixture(store, *, championship_id="champ-1",
                              event_id="event-1"):
    """Store a published final Event linked to a Championship."""
    store.set_club(club_id="club-1", name="Club")
    store.save_track({"id": "track-1", "name": "Test Track",
                      "active": True, "loop_width_m": 0.3,
                      "min_lap_ms": 1500})
    store.save_championship({
        "id": championship_id, "name": "Series",
        "classes": [{"id": "c1", "name": "1/10 Buggy"}],
        "rules": {"default": {"points_mode": "event_position",
                              "points_table": [10, 8, 6]}},
    })
    fmt = default_format("3q3f")
    final = fmt["phases"][1]
    final["sessions"] = 1
    final["drop"] = {"worst": 0}
    final["groups"]["min"] = 1
    fmt["phases"] = [final]
    doc = {
        "id": event_id, "club_id": "club-1", "name": "Club Race",
        "date": "2026-12-08", "status": "completed",
        "championship_id": championship_id,
        "track": {"local_id": "track-1", "name": "Test Track",
                  "location": {"country_code": "ID", "city": "Bandung"}},
        "classes": [{"id": "c1", "name": "1/10 Buggy"}],
        "entries": [
            {"id": "entry-a", "class_id": "c1", "member_id": "member-a",
             "account_id": "acc-a", "name": "Alpha", "transponder": "11",
             "status": "checked_in"},
            {"id": "entry-b", "class_id": "c1", "member_id": "member-b",
             "account_id": "acc-b", "name": "Beta", "transponder": "22",
             "status": "checked_in"},
        ],
        "format": fmt, "published_at": 100.0, "results_state": "final",
    }
    doc["stages"] = build_stages(doc)
    saved = store.save_event(doc)
    stage = next(item for item in saved["stages"]
                 if item["kind"] == "final")
    store.save_event_stage_result(event_id, stage["id"], "c1", [
        {"entry_id": "entry-a", "position": 1, "status": "FIN",
         "best_ms": 10000, "total_ms": 50000, "laps": 5},
        {"entry_id": "entry-b", "position": 2, "status": "FIN",
         "best_ms": 11000, "total_ms": 52000, "laps": 5},
    ])
    return saved


class TranslationTests(unittest.TestCase):
    def test_language_normalization(self):
        self.assertEqual(normalize_language("en"), "en")
        self.assertEqual(normalize_language("EN-us"), "en")
        self.assertEqual(normalize_language("id"), "id")
        self.assertEqual(normalize_language("fr"), "id")
        self.assertEqual(normalize_language(None), "id")

    def test_exact_translation_preserves_whitespace_and_data(self):
        self.assertEqual(translate("Simpan sesi", "en"), "Save session")
        self.assertEqual(translate("  Simpan sesi  ", "en"),
                         "  Save session  ")
        self.assertEqual(translate("Budi", "en"), "Budi")
        self.assertEqual(translate("Simpan sesi", "id"), "Simpan sesi")
        self.assertEqual(translate("Simpan sesi"), "Simpan sesi")
        self.assertEqual(translate(None, "en"), None)

    def test_patterns_and_fallback(self):
        self.assertEqual(translate("12 putaran", "en"), "12 laps")
        self.assertEqual(translate("4 pembalap", "en"), "4 drivers")
        self.assertEqual(translate("Best sesi 1:02.334", "en"),
                         "Session best 1:02.334")
        self.assertEqual(translate("Tinjau berikutnya (3)", "en"),
                         "Review next (3)")
        self.assertEqual(translate("Tersimpan & terkunci: Final #2", "en"),
                         "Saved & locked: Final #2")
        self.assertEqual(translate("Pecah → 0:10.000 estimasi + 0:05.000 nyata",
                                   "en"),
                         "Split → 0:10.000 estimated + 0:05.000 real")
        self.assertEqual(translate("Hasil final & terkunci", "en"),
                         "Final result & locked")
        self.assertEqual(translate("beep_on_lap harus true/false", "en"),
                         "beep_on_lap must be true/false")
        self.assertEqual(translate("Belum diterjemahkan", "en"),
                         "Belum diterjemahkan")
        self.assertEqual(translate_all(["12 putaran", "Budi"], "en"),
                         ["12 laps", "Budi"])

    def test_recursive_composite_patterns_preserve_raw_names(self):
        cases = {
            "Kualifikasi 1, Kualifikasi 2, Final A dan 3 sesi lain":
                "Qualifying 1, Qualifying 2, Final A and 3 more sessions",
            "Kelas 2: Jumlah final maksimal 26":
                "Class 2: Maximum number of finals is 26",
            "Kelas 2: Minimum driver tidak boleh lebih besar dari maksimum":
                "Class 2: Minimum drivers cannot be greater than maximum",
            "Kelas 2: Nama Event maksimal 120 karakter":
                "Class 2: Event name must be at most 120 characters",
            "Grup A maksimal 4 peserta": "Group A allows at most 4 entrants",
            "Jumlah final maksimal 26": "Maximum number of finals is 26",
            "Budi: stint #1 ditutup (sesi baru) · 10 lap":
                "Budi: stint #1 closed (new session) · 10 laps",
            "Budi: stint #1 ditutup (sesi baru)":
                "Budi: stint #1 closed (new session)",
            "Kualifikasi 1 · Final · 5 peserta · 2 bumper · menunggu final A":
                "Qualifying 1 · Final · 5 entrants · 2 bumpers · "
                "waiting for final A",
            "Kelas 2: Budi, Sari": "Class 2: Budi, Sari",
            "Kelas 2: Final A, Final B dan 2 sesi lain":
                "Class 2: Final A, Final B and 2 more sessions",
            "Poin posisi 10 di luar batas yang diizinkan":
                "Position 10 points is outside the allowed range",
            "ui_language tidak valid": "ui_language is invalid",
            "Kelas 2: ui_language tidak valid":
                "Class 2: ui_language is invalid",
            "Tidak ikut ronde = poin ronde terlewat: 4.0":
                "Missed round = 4.0 points",
            "1/10 Buggy: 1 peserta belum check-in (Beta)":
                "1/10 Buggy: 1 entrant has not checked in (Beta)",
            "1/10 Buggy: 1 pendaftar online menunggu approve (Beta)":
                "1/10 Buggy: 1 online registration waiting for approval (Beta)",
            "1/10 Buggy: 1 peserta belum punya transponder":
                "1/10 Buggy: 1 entrant has no transponder",
            "1 pendaftar online bentrok transponder; selesaikan di tab "
            "Peserta":
                "1 online registration has a conflicting transponder; "
                "resolve it in the Entrants tab",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)
            self.assertEqual(translate(source, "id"), source, source)

    def test_piper_voice_management_messages_translate(self):
        cases = {
            "Status Piper tidak tersedia": "Piper status is unavailable",
            "Piper belum terpasang": "Piper is not installed yet",
            "Piper siap · 1 voice": "Piper ready · 1 voice",
            "Piper siap · 2 voice": "Piper ready · 2 voices",
            "Belum ada voice Piper untuk bahasa ini":
                "No Piper voice for this language yet",
            "Belum ada voice Piper. Tambahkan pasangan file .onnx dan "
            ".onnx.json.":
                "No Piper voices yet. Add a matching .onnx and .onnx.json "
                "file pair.",
            "Tes": "Test",
            "Horn MP3 kustom tersimpan": "Custom horn MP3 saved",
            "Layanan lokal tidak tersedia": "Local service is unavailable",
            "Gagal: Layanan lokal tidak tersedia":
                "Failed: Local service is unavailable",
            "Unggah gagal (500)": "Upload failed (500)",
            "Pilih file .onnx dan .onnx.json terlebih dahulu":
                "Choose the .onnx and .onnx.json files first",
            "Mengunggah voice Piper…": "Uploading Piper voice…",
            "Voice Piper ditambahkan": "Piper voice added",
            "Voice Piper ditambahkan: en_US-amy":
                "Piper voice added: en_US-amy",
            'Hapus voice Piper "en_US-amy"?':
                'Delete Piper voice "en_US-amy"?',
            "Voice Piper dihapus": "Piper voice deleted",
            "Gagal menghapus voice: boom": "Failed to delete voice: boom",
            "Gagal menambah voice: Layanan lokal tidak tersedia":
                "Failed to add voice: Local service is unavailable",
            "Memutar tes voice: en_US-amy": "Playing voice test: en_US-amy",
            "Gagal memutar tes voice": "Failed to play voice test",
            "Piper gagal; tes memakai suara browser":
                "Piper failed; using the browser voice for the test",
            "Tes suara YurLaps": "YurLaps sound test",
            "Waktu latihan habis": "Practice time is up",
        }
        for source, expected in cases.items():
            self.assertEqual(translate(source, "en"), expected, source)

    def test_depth_guard_bounds_nested_translation(self):
        from app.i18n import _MAX_DEPTH
        self.assertEqual(_MAX_DEPTH, 16)
        shallow = "a: " * 5 + "Simpan sesi"
        self.assertEqual(translate(shallow, "en"), "a: " * 5 + "Save session")
        deep = "a: " * (_MAX_DEPTH + 4) + "Simpan sesi"
        self.assertEqual(translate(deep, "en"), deep)
        wide = "Simpan sesi" + ": Simpan sesi" * 100
        result = translate(wide, "en")
        self.assertIsInstance(result, str)
        self.assertTrue(result.startswith("Save session"))
        self.assertIn("Simpan sesi", result,
                      "translation must stop at the depth guard")

    def test_date_months_translate_in_full_dates(self):
        self.assertEqual(translate("Tanggal: 17 Agu 2026", "en"),
                         "Date: 17 Aug 2026")
        self.assertEqual(translate("5 Mei 2026", "en"), "5 May 2026")
        self.assertEqual(translate("12 Okt 2026", "en"), "12 Oct 2026")
        self.assertEqual(translate("25 Des 2026", "en"), "25 Dec 2026")
        self.assertEqual(translate("17 Agustus 2026", "en"),
                         "17 Agustus 2026")
        self.assertEqual(translate("5 Mei 2026", "id"), "5 Mei 2026")

    def test_browser_translator_matches_python_tables(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        samples = [
            "Kualifikasi 1, Kualifikasi 2, Final A dan 3 sesi lain",
            "Kelas 2: Jumlah final maksimal 26",
            "Kelas 2: Nama Event maksimal 120 karakter",
            "Budi: stint #1 ditutup (sesi baru) · 10 lap",
            'Hapus voice Piper "en_US-amy"?',
            "Piper siap · 2 voice",
            "Gagal: Layanan lokal tidak tersedia",
            "Tanggal: 17 Agu 2026",
            "25 Des 2026",
            "Budi: Sari, Ana",
            "a: " * 20 + "Simpan sesi",
        ]
        script = r"""
const fs = require('fs');
const i18n = require('./app/static/i18n.js');
let input = '';
process.stdin.on('data', chunk => { input += chunk; });
process.stdin.on('end', () => {
  const data = JSON.parse(input);
  i18n.setTables('en', data.tables.exact, data.tables.patterns);
  process.stdout.write(JSON.stringify(
    data.samples.map(sample => i18n.translate(sample))));
});
"""
        completed = subprocess.run(
            [node, "-e", script],
            input=json.dumps({"tables": dictionary("en"),
                              "samples": samples}),
            capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout),
                         [translate(sample, "en") for sample in samples])

    def test_dictionary_is_english_only(self):
        self.assertEqual(dictionary("id"),
                         {"language": "id", "exact": {}, "patterns": []})
        tables = dictionary("en")
        self.assertEqual(tables["language"], "en")
        self.assertEqual(tables["exact"]["Simpan sesi"], "Save session")
        self.assertIn([r"^([0-9]+) putaran$", "{1} laps"],
                      tables["patterns"])


class EnglishDomainTests(unittest.TestCase):
    def _event(self, format_data=None, *, format_name=None,
               phase_names=None):
        fmt = copy.deepcopy(format_data or default_format("3q3f"))
        if format_name is not None:
            fmt["name"] = format_name
        if phase_names:
            for phase, name in zip(fmt["phases"], phase_names):
                phase["name"] = name
        return normalize_event({
            "id": "event-1", "name": "Test Event", "date": "2026-05-17",
            "track": {"name": "Test Track", "local_id": "track-1"},
            "classes": [{"id": "c1", "name": "Kelas 1"}],
            "format": fmt,
            "entries": [
                {"id": "entry-a", "class_id": "c1", "name": "Alpha",
                 "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "name": "Beta",
                 "transponder": "22", "status": "checked_in"},
            ],
        })

    def test_format_summary_and_event_summary_english(self):
        expected = {
            "3q3f": "3 qualifying rounds, drop 1 → 3 final legs, drop 1",
            "2h-final": ("2 heats (legacy), drop 1 → "
                         "3 final legs (2 groups)"),
            "ifmar": "3 qualifying rounds, drop 1 → 3 final legs, drop 1",
            "bump-up": ("3 qualifying rounds, drop 1 → "
                        "1 final leg, bump 2"),
        }
        formats = default_formats()
        for key, fmt in formats.items():
            self.assertEqual(format_summary(fmt, "en"), expected[key], key)
            self.assertEqual(format_summary(fmt, "id"),
                             format_summary(fmt), key)
        single = copy.deepcopy(formats["3q3f"])
        for phase in single["phases"]:
            phase["sessions"] = 1
            phase["drop"] = {"worst": 0}
        self.assertEqual(format_summary(single, "en"),
                         "1 qualifying round → 1 final leg")

        event = self._event()
        en = event_summary(event, "en")
        self.assertEqual(en["format"],
                         "3 qualifying rounds, drop 1 → 3 final legs, drop 1")
        self.assertEqual(en["name"], "Test Event")
        self.assertEqual(en["track"], "Test Track")
        self.assertEqual(event_summary(event, "id")["format"],
                         format_summary(event["format"], "id"))

    def test_event_regulations_english_default_formats(self):
        expected_formats = {
            "3q3f": "3 Qualifying + 3 Finals",
            "2h-final": "2 Heats + Final A/B (legacy)",
            "ifmar": "IFMAR Electric — 3Q + 3 Finals",
            "bump-up": "IFMAR Bump-Up — 3Q + Tiered Finals",
        }
        formats = default_formats()
        for key, fmt in formats.items():
            sheet = event_regulations(self._event(fmt), "en")
            self.assertEqual(sheet["title"], "Regulations Test Event", key)
            titles = [section["title"] for section in sheet["sections"]]
            self.assertEqual(titles[:3], [
                "Event summary", "Format and scoring",
                "Entrants and capacity"], key)
            self.assertEqual(titles[-1], "Race day notes", key)
            overview = sheet["sections"][0]["lines"]
            self.assertEqual(overview[0], "Event name: Test Event")
            self.assertEqual(overview[1], "Date: 2026-05-17")
            self.assertEqual(overview[2], "Track: Test Track")
            self.assertEqual(overview[3],
                             f"Format: {expected_formats[key]}")
            self.assertEqual(overview[4], "Classes: Kelas 1")
            format_lines = sheet["sections"][1]["lines"]
            self.assertTrue(any(line.startswith(("Qualifying: ", "Heat: "))
                                for line in format_lines), key)
            self.assertTrue(any(line.startswith(("Final: ",
                                                 "Bump-Up Final: "))
                                for line in format_lines), key)
            entrants = "\n".join(sheet["sections"][2]["lines"])
            self.assertIn("Kelas 1: 2 entrants.", entrants, key)
            self.assertIn("Entrants must check in and be approved before "
                          "the session starts.",
                          "\n".join(sheet["sections"][-1]["lines"]))
            if key == "bump-up":
                self.assertIn("Bump-up rules", titles)
        # Indonesian remains the source sheet.
        self.assertEqual(event_regulations(self._event())["title"],
                         "Regulasi Test Event")

    def test_event_regulations_keep_custom_names(self):
        event = self._event(format_name="Format Saya",
                            phase_names=["Kualifikasi Saya", "Final Saya"])
        sheet = event_regulations(event, "en")
        self.assertEqual(sheet["title"], "Regulations Test Event")
        overview = sheet["sections"][0]["lines"]
        self.assertEqual(overview[3], "Format: Format Saya")
        self.assertEqual(overview[4], "Classes: Kelas 1")
        format_lines = sheet["sections"][1]["lines"]
        qualifying = next(line for line in format_lines
                          if line.startswith("Kualifikasi Saya:"))
        self.assertIn("3 qualifying rounds.", qualifying)
        final = next(line for line in format_lines
                     if line.startswith("Final Saya:"))
        self.assertIn("3 final legs.", final)
        self.assertIn("Kelas 1: 2 entrants.",
                      "\n".join(sheet["sections"][2]["lines"]))

    def test_snapshot_rules_and_ranking_criteria_english(self):
        rules = normalize_rules({
            "points_mode": "event_position", "direction": "high",
            "points_table": [10, 8, 6], "drop_worst": 1,
            "drop_missing": True, "missing_points": 0,
            "tie_break": ["points", "wins", "best_finish", "best_lap",
                          "best_finish_time", "best_round_time", "seed"],
        })
        snapshot = _snapshot_rules(rules, "en")
        self.assertEqual(
            snapshot["pointsText"],
            "Final Event standings position points "
            "(custom table: 10.0, 8.0, 6.0)")
        self.assertEqual(snapshot["dropText"],
                         "1 worst results dropped (missed rounds included)")
        self.assertEqual(snapshot["rankLabel"], "Final Event standings")
        self.assertEqual(snapshot["dnqText"], "Missed round = 0.0 points")
        labels = [item["label"] for item in snapshot["criteria"]]
        self.assertEqual(labels, [
            "Total points", "Best round points", "Wins", "Best finish",
            "Fastest lap", "Best finish time", "Best round time",
            "Qualifying order"])
        self.assertEqual(
            snapshot["tiebreakText"],
            "Total points → Best round points → Wins → Best finish → "
            "Fastest lap → Best finish time → Best round time → "
            "Qualifying order")
        for item in snapshot["criteria"]:
            self.assertTrue(item["hint"], item["label"])
        english = json.dumps(snapshot, ensure_ascii=False)
        for word in ("Poin", "ronde", "terbaik", "kemenangan", "finis",
                     "kualifikasi", "dibuang", "dihitung"):
            self.assertNotRegex(english, rf"(?<![A-Za-z]){word}(?![A-Za-z])",
                                word)
        self.assertEqual([item["label"] for item in
                          _ranking_criteria(rules, "en")], labels)

        indonesian = _snapshot_rules(rules, "id")
        self.assertEqual(indonesian["rankLabel"], "Klasemen akhir Event")
        self.assertEqual(indonesian["criteria"][1]["label"],
                         "Poin ronde terbaik")

        points = normalize_rules({
            "points_mode": "event_points", "direction": "low",
            "drop_worst": 2, "drop_missing": False, "missing_points": 4,
            "tie_break": ["wins"],
        })
        low = _snapshot_rules(points, "en")
        self.assertEqual(low["pointsText"], "Sum of Event final points")
        self.assertEqual(low["dropText"], "2 worst results dropped")
        self.assertEqual(low["rankLabel"], "Final Event points")
        self.assertEqual(low["dnqText"], "Missed round = 4.0 points")
        self.assertEqual(low["tiebreakText"], "Total points → Wins")
        self.assertEqual(low["criteria"][0]["hint"],
                         "Total points from counted rounds. Lower wins.")
        no_drop = normalize_rules({"points_mode": "event_position",
                                   "tie_break": ["wins"]})
        self.assertEqual(_snapshot_rules(no_drop, "en")["dropText"],
                         "All results count")


class PublishedRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)

    def test_refresh_preserves_detected_language_or_uses_explicit(self):
        seed_championship_fixture(self.store)
        publish_championship_class(self.store, "champ-1", "c1", True,
                                   language="en")
        snapshot = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(snapshot["rules"]["criteria"][0]["label"],
                         "Total points")
        self.assertEqual(
            snapshot["rules"]["tiebreakText"],
            "Total points → Best round points → Wins → Best finish → "
            "Fastest lap")
        self.assertEqual([row["name"] for row in snapshot["matrix"]],
                         ["Alpha", "Beta"])

        # ClubStore.archive_event refreshes without an explicit language, so
        # the existing published snapshot keeps English when it becomes empty.
        self.assertTrue(self.store.archive_event("event-1", True))
        archived = self.store.championship("champ-1")
        self.assertEqual(
            archived["published_standings"]["c1"]["rules"]["rankLabel"],
            "Final Event standings")
        self.assertEqual(archived["published_standings"]["c1"]["matrix"], [])
        self.assertEqual(refresh_published_standings(self.store), 0)

        # Restoring also detects the archived snapshot language (English).
        self.assertTrue(self.store.archive_event("event-1", False))
        restored = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(restored["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual([row["name"] for row in restored["matrix"]],
                         ["Alpha", "Beta"])

        # An explicit language switches the snapshot and label set.
        self.assertEqual(refresh_published_standings(self.store,
                                                     language="id"), 1)
        indonesian = self.store.championship("champ-1")
        model = indonesian["published_standings"]["c1"]
        self.assertEqual(model["rules"]["rankLabel"], "Klasemen akhir Event")
        self.assertEqual(
            model["rules"]["tiebreakText"],
            "Total poin → Poin ronde terbaik → Jumlah kemenangan → "
            "Posisi finis terbaik → Lap tercepat")
        self.assertTrue(indonesian["published_classes"]["c1"])

        # With no explicit language, an Indonesian snapshot stays Indonesian
        # even while archiving removes every linked Event.
        self.assertTrue(self.store.archive_event("event-1", True))
        archived_id = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(archived_id["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual(archived_id["matrix"], [])
        self.assertTrue(self.store.archive_event("event-1", False))
        restored_id = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(restored_id["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual([row["name"] for row in restored_id["matrix"]],
                         ["Alpha", "Beta"])

        self.assertEqual(refresh_published_standings(self.store,
                                                     language="en"), 1)
        english = self.store.championship("champ-1")["published_standings"]["c1"]
        self.assertEqual(english["rules"]["rankLabel"],
                         "Final Event standings")


class I18nApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {"YURLAPS_DATA": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = ClubStore(Path(self.temp.name) / "club.sqlite3")
        self.addCleanup(self.store.close)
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

    def test_event_catalog_regulations_and_generate_problems_english(self):
        self.store.save_track({"id": "track-1", "name": "Test Track",
                               "active": True, "loop_width_m": 0.3,
                               "min_lap_ms": 1500})
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        event = {
            "id": "event-1", "name": "Club Race", "date": "2026-12-08",
            "status": "draft",
            "track": {"local_id": "track-1", "name": "Test Track"},
            "classes": [{"id": "c1", "name": "1/10 Buggy"}],
            "entries": [
                {"id": "entry-a", "class_id": "c1", "name": "Alpha",
                 "transponder": "11", "status": "checked_in"},
                {"id": "entry-b", "class_id": "c1", "name": "Beta",
                 "transponder": "22", "status": "registered"},
            ],
            "format": default_format("3q3f"),
        }
        status, saved = self.post("/api/event/save", {"event": event})
        self.assertEqual(status, 200, saved)

        status, listing = self.get("/api/event/list")
        self.assertEqual(status, 200, listing)
        item = listing["events"][0]
        self.assertEqual(item["name"], "Club Race")
        self.assertEqual(item["classes"][0]["name"], "1/10 Buggy")
        self.assertEqual(
            item["format"],
            "3 qualifying rounds, drop 1 → 3 final legs, drop 1")

        status, sheet = self.get("/api/event/regulations?id=event-1")
        self.assertEqual(status, 200, sheet)
        regulations = sheet["regulations"]
        self.assertEqual(regulations["title"], "Regulations Club Race")
        self.assertEqual([section["title"]
                          for section in regulations["sections"]],
                         ["Event summary", "Format and scoring",
                          "Entrants and capacity", "Race day notes"])
        overview = regulations["sections"][0]["lines"]
        self.assertEqual(overview[:5], [
            "Event name: Club Race", "Date: 2026-12-08",
            "Track: Test Track", "Format: 3 Qualifying + 3 Finals",
            "Classes: 1/10 Buggy"])
        format_lines = regulations["sections"][1]["lines"]
        self.assertIn("Qualifying: 3 qualifying rounds.", format_lines)
        self.assertIn("Final: 3 final legs.", format_lines)

        status, generated = self.post("/api/event/generate-stage",
                                      {"event_id": "event-1"})
        self.assertEqual(status, 409, generated)
        problem = "1/10 Buggy: 1 entrant has not checked in (Beta)"
        self.assertEqual(generated["problems"], [problem])
        self.assertEqual(generated["error"], problem)

        status, missing = self.get("/api/event?id=")
        self.assertEqual((status, missing["error"]),
                         (400, "Event id is required"))
        status, missing = self.get("/api/event?id=missing")
        self.assertEqual((status, missing["error"]),
                         (404, "Event not found"))

    def test_championship_api_and_archive_refresh_language(self):
        seed_championship_fixture(self.store)
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)

        status, detail = self.get("/api/championship?id=champ-1")
        self.assertEqual(status, 200, detail)
        linked = detail["linked_events"]
        self.assertEqual([item["id"] for item in linked], ["event-1"])
        self.assertEqual(linked[0]["name"], "Club Race")
        self.assertEqual(linked[0]["classes"][0]["name"], "1/10 Buggy")
        self.assertEqual(linked[0]["format"], "1 final leg")
        standing = detail["standings"]["c1"]
        self.assertEqual(standing["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual([item["label"]
                          for item in standing["rules"]["criteria"]],
                         ["Total points", "Best round points", "Wins",
                          "Best finish", "Fastest lap"])
        self.assertEqual(standing["rules"]["tiebreakText"],
                         "Total points → Best round points → Wins → "
                         "Best finish → Fastest lap")
        self.assertEqual([row["name"] for row in standing["matrix"]],
                         ["Alpha", "Beta"])

        status, missing = self.get("/api/championship?id=")
        self.assertEqual((status, missing["error"]),
                         (400, "Championship id is required"))
        status, missing = self.get("/api/championship?id=missing")
        self.assertEqual((status, missing["error"]),
                         (404, "Championship not found"))

        status, published = self.post("/api/championship/publish", {
            "championship_id": "champ-1", "class_id": "c1"})
        self.assertEqual(status, 200, published)
        snapshot = published["championship"]["published_standings"]["c1"]
        self.assertEqual(snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(snapshot["rules"]["criteria"][0]["label"],
                         "Total points")
        self.assertEqual(snapshot["events"][0]["name"], "Club Race")
        self.assertEqual([row["name"] for row in snapshot["matrix"]],
                         ["Alpha", "Beta"])

        status, archived = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": True})
        self.assertEqual(status, 200, archived)
        archived_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(archived_snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(archived_snapshot["matrix"], [])

        status, saved = self.post("/api/settings", {"ui_language": "id"})
        self.assertEqual(status, 200, saved)
        status, restored = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": False})
        self.assertEqual(status, 200, restored)
        restored_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(restored_snapshot["rules"]["rankLabel"],
                         "Klasemen akhir Event")
        self.assertEqual([row["name"] for row in restored_snapshot["matrix"]],
                         ["Alpha", "Beta"])

        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        status, archived = self.post("/api/event/archive", {
            "event_id": "event-1", "archived": True})
        self.assertEqual(status, 200, archived)
        english_snapshot = self.store.championship(
            "champ-1")["published_standings"]["c1"]
        self.assertEqual(english_snapshot["rules"]["rankLabel"],
                         "Final Event standings")
        self.assertEqual(english_snapshot["matrix"], [])

    def test_dictionary_endpoint_follows_saved_language(self):
        status, tables = self.get("/api/i18n")
        self.assertEqual(status, 200)
        self.assertEqual(tables["language"], "id")
        self.assertEqual(tables["exact"], {})

        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().ui_language, "en")

        status, tables = self.get("/api/i18n")
        self.assertEqual(status, 200)
        self.assertEqual(tables["language"], "en")
        self.assertEqual(tables["exact"]["Simpan sesi"], "Save session")

        status, state = self.get("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["settings"]["ui_language"], "en")

        status, bootstrap = self.get("/api/club/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(bootstrap["language"], "en")

    def test_settings_validation_and_translated_api_error(self):
        status, saved = self.post("/api/settings", {"ui_language": "en"})
        self.assertEqual(status, 200, saved)

        status, rejected = self.post("/api/settings", {"ui_language": "fr"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "ui_language is invalid")

        status, rejected = self.post("/api/settings",
                                     {"beep_on_lap": "yes"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"],
                         "beep_on_lap must be true/false")
        self.assertEqual(Config.load().ui_language, "en")

    def test_indonesian_keeps_api_messages_untranslated(self):
        status, rejected = self.post("/api/settings", {"ui_language": "fr"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "ui_language tidak valid")


if __name__ == "__main__":
    unittest.main()
