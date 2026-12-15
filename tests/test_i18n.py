"""UI language: Indonesian source strings with an optional English layer."""
from __future__ import annotations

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
from app.i18n import dictionary, normalize_language, translate, translate_all
from app.webapp import AppContext, EventBus, make_handler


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

    def test_dictionary_is_english_only(self):
        self.assertEqual(dictionary("id"),
                         {"language": "id", "exact": {}, "patterns": []})
        tables = dictionary("en")
        self.assertEqual(tables["language"], "en")
        self.assertEqual(tables["exact"]["Simpan sesi"], "Save session")
        self.assertIn([r"^([0-9]+) putaran$", "{1} laps"],
                      tables["patterns"])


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
