"""Local Kokoro English-only TTS runtime, catalog, settings, and HTTP API."""
from __future__ import annotations

import io
import json
import os
import struct
import tempfile
import threading
import unittest
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import tts
from app.club import ClubStore
from app.config import Config
from app.engine import Engine
from app.webapp import AppContext, EventBus, make_handler

WAV_OK = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVEfmt " + b"\x00" * 40


class DummyCfg:
    def __init__(self, *, tts_voice="af_heart", tts_language="en-US",
                 tts_rate=1.0):
        self.tts_voice = tts_voice
        self.tts_language = tts_language
        self.tts_rate = tts_rate


class FakeKokoro:
    instances: list = []
    error: Exception | None = None
    result: object = ([0.0, 0.5, -0.5], 24000)

    def __init__(self, model_path, voices_path):
        self.model_path = model_path
        self.voices_path = voices_path
        self.calls = []
        FakeKokoro.instances.append(self)

    def create(self, text, *, voice, speed, lang):
        self.calls.append({"text": text, "voice": voice,
                           "speed": speed, "lang": lang})
        if FakeKokoro.error is not None:
            raise FakeKokoro.error
        return FakeKokoro.result


def write_assets(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / tts.KOKORO_MODEL_FILE).write_bytes(b"ONNX" + b"\x00" * 64)
    (folder / tts.KOKORO_VOICES_FILE).write_bytes(b"BIN" + b"\x00" * 64)


def wav_params(data: bytes) -> tuple:
    with wave.open(io.BytesIO(data), "rb") as reader:
        return (reader.getnchannels(), reader.getsampwidth(),
                reader.getframerate(), reader.getnframes())


class TTSCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(root / "data"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
            "YURLAPS_TTS_CACHE": str(root / "cache"),
            "YURLAPS_TTS_ASSETS": str(root / "tts" / "kokoro"),
            "YURLAPS_TTS_BUNDLED": str(root / "bundled"),
        })
        env.start()
        self.addCleanup(env.stop)
        tts._reset_runtime_for_tests()
        self.addCleanup(tts._reset_runtime_for_tests)
        FakeKokoro.instances = []
        FakeKokoro.error = None
        FakeKokoro.result = ([0.0, 0.5, -0.5], 24000)

    def test_language_is_english_only_with_legacy_id_mapping(self):
        for value in ("en-US", "en_US", "en", "id-ID", "id", "id_ID"):
            self.assertEqual(tts.parse_tts_language(value), "en-US")
        for value in ("fr-FR", "", None, "jv-ID"):
            with self.assertRaisesRegex(tts.TTSError,
                                        "hanya mendukung bahasa Inggris"):
                tts.parse_tts_language(value)
            self.assertEqual(tts.normalize_tts_language(value), "en-US")

    def test_voice_catalog_has_male_female_english_voices_and_default(self):
        voices = tts.voice_catalog()
        ids = [voice["id"] for voice in voices]
        self.assertEqual(ids, ["af_heart", "af_bella", "am_michael",
                               "am_adam", "bf_emma", "bm_george"])
        self.assertEqual(tts.DEFAULT_VOICE, "af_heart")
        self.assertTrue(all(voice["language"] == "en-US" for voice in voices))
        self.assertTrue(all(voice["language_name"] == "English"
                            for voice in voices))
        self.assertEqual({voice["gender"] for voice in voices},
                         {"female", "male"})
        self.assertEqual([voice["id"] for voice in voices if voice["default"]],
                         ["af_heart"])
        self.assertEqual(tts.get_voice("am_michael")["gender"], "male")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Voice Kokoro tidak ditemukan"):
            tts.get_voice("id_ID-rudi.onnx")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Voice Kokoro tidak ditemukan"):
            tts.get_voice("")

    def test_selected_voice_falls_back_to_default_for_unknown_or_empty(self):
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="af_bella")),
                         "af_bella")
        self.assertEqual(tts.selected_voice_id(
            DummyCfg(tts_voice="en_US-lessac-medium.onnx")), "af_heart")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="")),
                         "af_heart")
        self.assertEqual(tts.selected_voice_id(None), "af_heart")

    def test_runtime_requires_module_and_both_assets(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"], "Mesin Kokoro belum terpasang")
            self.assertFalse(info["module"])
            self.assertFalse(info["model"])
            self.assertFalse(info["voices"])

        tts.assets_dir().mkdir(parents=True)
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"], "Model Kokoro belum tersedia")
            self.assertTrue(info["module"])
            self.assertFalse(info["model"])

        tts.model_path().write_bytes(b"model")
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"], "File voice Kokoro belum tersedia")

        tts.voices_path().write_bytes(b"voices")
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertTrue(info["available"])
            self.assertEqual(info["detail"], "Kokoro siap dipakai")
            self.assertEqual(tts.runtime_info()["detail"],
                             "Kokoro siap dipakai")

    def test_ensure_bundled_assets_copies_missing_files_only(self):
        source = Path(os.environ["YURLAPS_TTS_BUNDLED"])
        write_assets(source)
        copied = tts.ensure_bundled_assets()
        self.assertEqual(copied, [tts.KOKORO_MODEL_FILE,
                                  tts.KOKORO_VOICES_FILE])
        self.assertEqual(tts.model_path().read_bytes()[:4], b"ONNX")
        self.assertEqual(tts.voices_path().read_bytes()[:3], b"BIN")
        self.assertEqual(tts.ensure_bundled_assets(), [])

        tts.model_path().write_bytes(b"custom model")
        tts.voices_path().unlink()
        self.assertEqual(tts.ensure_bundled_assets(), [tts.KOKORO_VOICES_FILE])
        self.assertEqual(tts.model_path().read_bytes(), b"custom model")

        with patch.object(tts, "bundled_assets_dir",
                          return_value=Path(self.temp.name) / "missing"):
            self.assertEqual(tts.ensure_bundled_assets(), [])

    def test_samples_convert_to_mono_16bit_wav_and_reject_invalid(self):
        data = tts._samples_to_wav([0.0, 0.5, -0.5, 2.0, -2.0], 24000)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(wav_params(data), (1, 2, 24000, 5))
        with wave.open(io.BytesIO(data), "rb") as reader:
            frames = reader.readframes(5)
        samples = struct.unpack("<5h", frames)
        self.assertEqual(samples[0], 0)
        self.assertEqual(samples[1], 16384)
        self.assertEqual(samples[2], -16384)
        self.assertEqual(samples[3], 32767)
        self.assertEqual(samples[4], -32767)

        for bad_samples, bad_rate in (([], 24000), (None, 24000),
                                      ([0.1], 0), ([0.1], "x"),
                                      (["oops"], 24000), (iter([0.1]),
                                                          "bad")):
            with self.assertRaisesRegex(tts.TTSError,
                                        "tidak menghasilkan audio WAV"):
                tts._samples_to_wav(bad_samples, bad_rate)

    def test_load_engine_imports_kokoro_and_constructs_once(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"Kokoro": FakeKokoro})
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=module) as importer:
            first = tts._load_engine()
            second = tts._load_engine()
        self.assertIs(first, second)
        importer.assert_called_once_with("kokoro_onnx")
        self.assertEqual(len(FakeKokoro.instances), 1)
        engine = FakeKokoro.instances[0]
        self.assertEqual(Path(engine.model_path).resolve(),
                         tts.model_path().resolve())
        self.assertEqual(Path(engine.voices_path).resolve(),
                         tts.voices_path().resolve())

    def test_load_engine_reports_missing_module_assets_and_bad_class(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            with self.assertRaisesRegex(tts.TTSError, "belum terpasang"):
                tts._load_engine()
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Model Kokoro belum tersedia"):
                tts._load_engine()
        tts.model_path().parent.mkdir(parents=True, exist_ok=True)
        tts.model_path().write_bytes(b"m")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            with self.assertRaisesRegex(tts.TTSError,
                                        "File voice Kokoro belum tersedia"):
                tts._load_engine()
        tts.voices_path().write_bytes(b"v")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=object()):
            with self.assertRaisesRegex(tts.TTSError, "belum terpasang"):
                tts._load_engine()
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=type("Mod", (), {
                                 "Kokoro": type("Bad", (), {
                                     "__init__": lambda self, *a: (
                                         (_ for _ in ()).throw(
                                             RuntimeError("boom")))})})):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Kokoro gagal dimuat: boom"):
                tts._load_engine()

    def test_synthesize_uncached_calls_kokoro_with_english_parameters(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"Kokoro": FakeKokoro})
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=module):
            data = tts._synthesize_uncached("Hello world", "af_bella", 1.25)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(wav_params(data), (1, 2, 24000, 3))
        call = FakeKokoro.instances[0].calls[0]
        self.assertEqual(call, {"text": "Hello world", "voice": "af_bella",
                                "speed": 1.25, "lang": "en-us"})
        FakeKokoro.error = RuntimeError("synthesis exploded")
        with patch.object(tts, "_load_engine",
                          return_value=FakeKokoro.instances[0]):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Kokoro gagal membuat suara: "
                                        "synthesis exploded"):
                tts._synthesize_uncached("Again", "af_heart", 1.0)
        FakeKokoro.error = None
        for bad in (None, [0.1], ([], 24000), ("x", 24000)):
            FakeKokoro.result = bad
            with patch.object(tts, "_load_engine",
                              return_value=FakeKokoro.instances[0]):
                with self.assertRaisesRegex(tts.TTSError,
                                            "tidak menghasilkan audio WAV"):
                    tts._synthesize_uncached("Bad", "af_heart", 1.0)

    def test_synthesize_caches_by_voice_rate_and_normalized_text(self):
        write_assets(tts.assets_dir())
        write = ([0.25, -0.25], 22050)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=tts._samples_to_wav(*write)) as synth:
            first = tts.synthesize("  Halo   dunia  ", "af_heart", 5.0)
            again = tts.synthesize("Halo dunia", "af_heart", 5.0)
            other_voice = tts.synthesize("Halo dunia", "am_adam", 2.0)
            other_rate = tts.synthesize("Halo dunia", "af_heart", 0.1)
        self.assertEqual(first, again)
        self.assertEqual(synth.call_count, 3)
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("Halo dunia", "af_heart", 2.0),
            ("Halo dunia", "am_adam", 2.0),
            ("Halo dunia", "af_heart", 0.5),
        ])
        self.assertEqual(other_voice, first)
        self.assertEqual(other_rate, first)
        files = list(tts.cache_dir().glob("*.wav"))
        self.assertEqual(len(files), 3)
        with patch.object(tts, "_synthesize_uncached") as unused:
            cached = tts.synthesize("Halo dunia", "af_heart", 2.0)
        unused.assert_not_called()
        self.assertEqual(cached, first)

    def test_synthesize_validates_text_voice_and_wav(self):
        write_assets(tts.assets_dir())
        with self.assertRaisesRegex(tts.TTSError, "Teks TTS kosong"):
            tts.synthesize("   ", "af_heart")
        with self.assertRaisesRegex(tts.TTSError, "terlalu panjang"):
            tts.synthesize("x" * (tts.MAX_TTS_TEXT_LENGTH + 1), "af_heart")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Voice Kokoro tidak ditemukan"):
            tts.synthesize("hello", "missing.onnx")
        with patch.object(tts, "_synthesize_uncached", return_value=b"bad"):
            with self.assertRaisesRegex(tts.TTSError,
                                        "tidak menghasilkan audio WAV"):
                tts.synthesize("broken", "af_heart")
        with patch.object(tts, "_synthesize_uncached",
                          return_value=tts._samples_to_wav([0.1], 22050)):
            # Corrupt cache file must be regenerated, not returned.
            target = tts.cache_dir() / tts._cache_filename("af_heart", 1.0,
                                                           "cached")
            target.write_bytes(b"corrupt")
            data = tts.synthesize("cached", "af_heart", 1.0)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(target.read_bytes()[:4], b"RIFF")

    def test_synthesize_for_language_uses_configured_voice_and_rate(self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="bm_george", tts_rate=1.5)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            data, voice = tts.synthesize_for_language("hello", cfg, "en-US")
            legacy, legacy_voice = tts.synthesize_for_language(
                "hello", cfg, "id-ID")
            explicit, _ = tts.synthesize_for_language(
                "hola", cfg, "en-US", "af_bella")
        self.assertEqual(data, WAV_OK)
        self.assertEqual(voice["id"], "bm_george")
        self.assertEqual(legacy, WAV_OK)
        self.assertEqual(legacy_voice["id"], "bm_george")
        self.assertEqual(explicit, WAV_OK)
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("hello", "bm_george", 1.5),
            ("hola", "af_bella", 1.5),
        ])
        with self.assertRaisesRegex(tts.TTSError,
                                    "hanya mendukung bahasa Inggris"):
            tts.synthesize_for_language("hello", cfg, "fr-FR")

    def test_status_reports_english_runtime_catalog_and_selected_voice(self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="bf_emma")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            payload = tts.status(cfg)
        self.assertEqual(payload["language"], "en-US")
        self.assertEqual(payload["default_voice"], "af_heart")
        self.assertEqual(payload["selected"], "bf_emma")
        self.assertTrue(payload["runtime"]["available"])
        self.assertEqual(len(payload["voices"]), 6)
        self.assertEqual(set(payload["voices"][0]),
                         {"id", "name", "gender", "language",
                          "language_name", "default"})
        self.assertNotIn("languages", payload)
        self.assertNotIn("voice_map", payload)


class ConfigMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(Path(self.temp.name) / "data"),
            "YURLAPS_TTS_DIR": str(Path(self.temp.name) / "tts"),
        })
        env.start()
        self.addCleanup(env.stop)

    def test_defaults_are_english_kokoro_with_no_voice_map(self):
        cfg = Config()
        self.assertEqual(cfg.tts_language, "en-US")
        self.assertEqual(cfg.tts_voice, "af_heart")
        self.assertFalse(hasattr(cfg, "tts_voice_map"))
        cfg = Config.load()
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertEqual(saved["tts_language"], "en-US")
        self.assertEqual(saved["tts_voice"], "af_heart")
        self.assertNotIn("tts_voice_map", saved)

    def test_load_migrates_legacy_piper_fields_and_persists(self):
        Config.path().parent.mkdir(parents=True, exist_ok=True)
        legacy = {
            "tts_voice": "en_US-lessac-medium.onnx",
            "tts_language": "id-ID",
            "tts_voice_map": {"id-ID": "id_ID-news_tts-medium.onnx",
                              "en-US": "en_US-lessac-medium.onnx"},
            "tts_rate": 1.2,
        }
        Config.path().write_text(json.dumps(legacy), encoding="utf-8")
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "af_heart")
        self.assertEqual(cfg.tts_language, "en-US")
        self.assertEqual(cfg.tts_rate, 1.2)
        self.assertFalse(hasattr(cfg, "tts_voice_map"))
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertEqual(saved["tts_voice"], "af_heart")
        self.assertEqual(saved["tts_language"], "en-US")
        self.assertNotIn("tts_voice_map", saved)

    def test_load_keeps_valid_kokoro_voice_and_normalizes_id_alias(self):
        Config.path().parent.mkdir(parents=True, exist_ok=True)
        raw = {"tts_voice": "am_michael", "tts_language": "id"}
        Config.path().write_text(json.dumps(raw), encoding="utf-8")
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "am_michael")
        self.assertEqual(cfg.tts_language, "en-US")
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertEqual(saved["tts_voice"], "am_michael")
        self.assertEqual(saved["tts_language"], "en-US")


class TTSApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(root / "data"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
            "YURLAPS_TTS_CACHE": str(root / "cache"),
            "YURLAPS_TTS_ASSETS": str(root / "tts" / "kokoro"),
            "YURLAPS_TTS_BUNDLED": str(root / "bundled"),
        })
        env.start()
        self.addCleanup(env.stop)
        tts._reset_runtime_for_tests()
        self.addCleanup(tts._reset_runtime_for_tests)
        self.write_assets()

        self.store = ClubStore(root / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.cfg = Config()
        self.engine = Engine(self.cfg)
        self.ctx = AppContext(self.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def write_assets(self):
        write_assets(tts.assets_dir())

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.server.server_port}{path}"

    def _call(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = Request(self._url(path), data=data, method=method,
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

    def post_raw(self, path, data: bytes, content_type="application/json"):
        request = Request(self._url(path), data=data, method="POST",
                          headers={"Content-Type": content_type})
        try:
            with urlopen(request, timeout=5) as response:
                return (response.status,
                        response.headers.get("Content-Type", ""),
                        response.read())
        except HTTPError as error:
            return (error.code, error.headers.get("Content-Type", ""),
                    error.read())

    def test_status_endpoint_reports_kokoro_and_voices_alias_is_removed(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, data = self.get("/api/tts/status")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["language"], "en-US")
        self.assertFalse(data["runtime"]["available"])
        self.assertEqual(data["runtime"]["detail"],
                         "Mesin Kokoro belum terpasang")
        self.assertEqual(data["selected"], "af_heart")
        self.assertEqual(data["default_voice"], "af_heart")
        self.assertEqual([voice["id"] for voice in data["voices"]],
                         ["af_heart", "af_bella", "am_michael",
                          "am_adam", "bf_emma", "bm_george"])
        self.assertNotIn("languages", data)
        self.assertNotIn("voice_map", data)

        status, missing = self.get("/api/tts/voices")
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"], "Tidak ditemukan")

        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            status, data = self.get("/api/tts/status")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["runtime"]["available"])
        self.assertEqual(data["runtime"]["detail"], "Kokoro siap dipakai")

    def test_removed_piper_routes_return_404(self):
        post_paths = [
            "/api/tts/voices/upload/start",
            "/api/tts/voices/upload/finish",
            "/api/tts/voices/upload/cancel",
            "/api/tts/voices/delete",
            "/api/tts/voice",
        ]
        for path in post_paths:
            status, body = self.post(path, {})
            self.assertEqual(status, 404, path)
            self.assertEqual(body["error"], "Tidak ditemukan", path)
        query = urlencode({"upload_id": "a" * 32, "kind": "model",
                           "name": "en_US-demo.onnx"})
        status, _, raw = self.post_raw(
            "/api/tts/voices/upload/part?" + query, b"binary",
            "application/octet-stream")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["error"], "Tidak ditemukan")

    def test_synth_endpoint_returns_wav_and_maps_errors(self):
        self.cfg.tts_voice = "af_bella"
        self.cfg.tts_rate = 1.25
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, ctype, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Hello world", "language": "en-US",
                            "voice": "am_adam"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(ctype, "audio/wav")
        self.assertEqual(body, WAV_OK)
        self.assertEqual(synth.call_count, 1)
        self.assertEqual(synth.call_args.args,
                         ("Hello world", "am_adam", 1.25))

        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Legacy", "language": "id-ID"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Legacy", "af_bella", 1.25))

        cases = [
            ({"text": "   ", "language": "en-US"}, 400, "Teks TTS kosong"),
            ({"text": "x" * (tts.MAX_TTS_TEXT_LENGTH + 1),
              "language": "en-US"}, 400, "Teks TTS terlalu panjang"),
            ({"text": "hola", "language": "en-US", "voice": "missing.onnx"},
             400, "Voice Kokoro tidak ditemukan"),
            ({"text": "hola", "language": "fr-FR"}, 400,
             "Bahasa TTS hanya mendukung bahasa Inggris (en-US)"),
        ]
        for payload, code, message in cases:
            status, _, raw = self.post_raw(
                "/api/tts/synthesize", json.dumps(payload).encode())
            self.assertEqual(status, code, payload)
            self.assertEqual(json.loads(raw)["error"], message, payload)

        with patch.object(tts, "synthesize_for_language",
                          side_effect=tts.TTSError(
                              "Mesin Kokoro belum terpasang")):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "hello"}).encode())
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Mesin Kokoro belum terpasang")

        with patch.object(tts, "synthesize_for_language",
                          side_effect=tts.TTSError(
                              "Kokoro gagal membuat suara: boom")):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "hello"}).encode())
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Kokoro gagal membuat suara: boom")

        with patch.object(tts, "synthesize_for_language",
                          side_effect=tts.TTSError(
                              "Kokoro tidak menghasilkan audio WAV yang valid")):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "hello"}).encode())
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Kokoro tidak menghasilkan audio WAV yang valid")

    def test_synth_endpoint_reports_missing_runtime_as_503(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "hello", "language": "en-US"}).encode())
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Mesin Kokoro belum terpasang")

    def test_settings_validate_tts_voice_and_english_language(self):
        status, saved = self.post("/api/settings", {"tts_voice": "af_bella"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice, "af_bella")
        status, saved = self.post("/api/settings", {"tts_language": "en-US"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "en-US")
        status, saved = self.post("/api/settings", {"tts_language": "id-ID"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "en-US")

        status, rejected = self.post("/api/settings", {"tts_language": "fr-FR"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "tts_language tidak valid")
        self.assertEqual(Config.load().tts_language, "en-US")

        status, rejected = self.post("/api/settings", {"tts_voice": "missing"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "Voice Kokoro tidak ditemukan")
        self.assertEqual(Config.load().tts_voice, "af_bella")

        status, ignored = self.post("/api/settings", {
            "tts_voice_map": {"en-US": "af_heart"}})
        self.assertEqual(status, 200, ignored)
        self.assertEqual(Config.load().tts_voice, "af_bella")
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertNotIn("tts_voice_map", saved)

    def test_sound_settings_payload_exposes_kokoro_voice_without_map(self):
        self.cfg.tts_voice = "bm_george"
        status, data = self.get("/api/sound/settings")
        self.assertEqual(status, 200, data)
        settings = data["settings"]
        self.assertEqual(settings["tts_voice"], "bm_george")
        self.assertEqual(settings["tts_language"], "en-US")
        self.assertNotIn("tts_voice_map", settings)


if __name__ == "__main__":
    unittest.main()
