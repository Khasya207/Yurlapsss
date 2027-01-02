"""Local offline Supertonic 3 TTS runtime, catalog, settings, and HTTP API."""
from __future__ import annotations

import contextlib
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
    def __init__(self, *, tts_voice="M1", tts_language="id-ID",
                 tts_rate=1.0):
        self.tts_voice = tts_voice
        self.tts_language = tts_language
        self.tts_rate = tts_rate


class FakeSupertonic:
    instances: list = []
    style_error: Exception | None = None
    synth_error: Exception | None = None
    result: object = ([0.0, 0.5, -0.5], 0.25)
    sample_rate: object = 44100

    def __init__(self, model, model_dir, auto_download):
        self.model = model
        self.model_dir = model_dir
        self.auto_download = auto_download
        self.sample_rate = FakeSupertonic.sample_rate
        self.calls = []
        FakeSupertonic.instances.append(self)

    def get_voice_style(self, voice_name):
        self.calls.append({"style": voice_name})
        if FakeSupertonic.style_error is not None:
            raise FakeSupertonic.style_error
        return "style:" + voice_name

    def synthesize(self, text, *, voice_style, total_steps, speed, lang):
        self.calls.append({
            "text": text, "voice_style": voice_style,
            "total_steps": total_steps, "speed": speed, "lang": lang,
        })
        if FakeSupertonic.synth_error is not None:
            raise FakeSupertonic.synth_error
        return FakeSupertonic.result


class ShapeSamples:
    """Minimal stand-in for a numpy array with a ``shape`` attribute."""

    def __init__(self, shape, data):
        self.shape = shape
        self._data = data

    def __getitem__(self, index):
        return self._data[index]


def write_model_assets(folder: Path) -> None:
    for relative in tts.MODEL_ASSET_FILES:
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"asset:" + relative.encode("utf-8"))


def write_voice_assets(folder: Path) -> None:
    for relative in tts.VOICE_ASSET_FILES:
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"asset:" + relative.encode("utf-8"))


def write_assets(folder: Path) -> None:
    write_model_assets(folder)
    write_voice_assets(folder)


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
            "YURLAPS_TTS_ASSETS": str(root / "tts" / "supertonic"),
            "YURLAPS_TTS_BUNDLED": str(root / "bundled"),
        })
        env.start()
        self.addCleanup(env.stop)
        tts._reset_runtime_for_tests()
        self.addCleanup(tts._reset_runtime_for_tests)
        FakeSupertonic.instances = []
        FakeSupertonic.style_error = None
        FakeSupertonic.synth_error = None
        FakeSupertonic.result = ([0.0, 0.5, -0.5], 0.25)
        FakeSupertonic.sample_rate = 44100

    def test_languages_support_indonesian_and_english_only(self):
        for value in ("id-ID", "id_ID", "id", "ID"):
            self.assertEqual(tts.parse_tts_language(value), "id-ID")
        for value in ("en-US", "en_US", "en", "EN"):
            self.assertEqual(tts.parse_tts_language(value), "en-US")
        for value in ("ms-MY", "ms", "fr-FR", "", None):
            with self.assertRaisesRegex(
                    tts.TTSError,
                    "hanya mendukung bahasa Indonesia \\(id-ID\\) dan "
                    "Inggris \\(en-US\\)"):
                tts.parse_tts_language(value)
            self.assertEqual(tts.normalize_tts_language(value), "id-ID")
        self.assertEqual(tts.TTS_LANGUAGE, "id-ID")
        self.assertEqual(tts.SUPPORTED_LANGUAGES, ("id-ID", "en-US"))
        self.assertEqual(tts.sdk_language("id-ID"), "id")
        self.assertEqual(tts.sdk_language("id"), "id")
        self.assertEqual(tts.sdk_language("en-US"), "en")
        self.assertEqual(tts.sdk_language("EN_us"), "en")
        with self.assertRaises(tts.TTSError):
            tts.sdk_language("ms-MY")

    def test_voice_catalog_has_ten_supertonic_voices_and_default(self):
        voices = tts.voice_catalog()
        ids = [voice["id"] for voice in voices]
        self.assertEqual(ids, ["F1", "F2", "F3", "F4", "F5",
                               "M1", "M2", "M3", "M4", "M5"])
        self.assertEqual(voices[0]["name"], "Wanita 1")
        self.assertEqual(voices[4]["name"], "Wanita 5")
        self.assertEqual(voices[5]["name"], "Pria 1")
        self.assertEqual(voices[9]["name"], "Pria 5")
        self.assertEqual(tts.DEFAULT_VOICE, "M1")
        self.assertEqual(set(voices[0]), {"id", "name", "gender", "default"})
        self.assertTrue(all(voice["gender"] == "female"
                            for voice in voices[:5]))
        self.assertTrue(all(voice["gender"] == "male"
                            for voice in voices[5:]))
        self.assertEqual([voice["id"] for voice in voices if voice["default"]],
                         ["M1"])
        self.assertEqual(tts.get_voice("F3")["gender"], "female")
        self.assertEqual(tts.get_voice("M5")["name"], "Pria 5")
        for invalid in ("af_heart", "M6", "f1", "", "M1.json"):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Suara Supertonic tidak ditemukan"):
                tts.get_voice(invalid)

    def test_selected_voice_falls_back_to_default_for_unknown_or_empty(self):
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="F4")), "F4")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="M5")), "M5")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="af_heart")),
                         "M1")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="")), "M1")
        self.assertEqual(tts.selected_voice_id(None), "M1")

    def test_runtime_requires_module_model_and_voice_assets(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"], "Mesin Supertonic belum terpasang")
            self.assertFalse(info["module"])
            self.assertFalse(info["model"])
            self.assertFalse(info["voices"])

        tts.assets_dir().mkdir(parents=True)
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"], "Model Supertonic belum tersedia")
            self.assertTrue(info["module"])
            self.assertFalse(info["model"])
            self.assertFalse(info["voices"])

        write_model_assets(tts.assets_dir())
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertFalse(info["available"])
            self.assertEqual(info["detail"],
                             "File suara Supertonic belum tersedia")
            self.assertTrue(info["model"])
            self.assertFalse(info["voices"])

        write_voice_assets(tts.assets_dir())
        with patch.object(tts.importlib.util, "find_spec", return_value=object()):
            info = tts.runtime_info(refresh=True)
            self.assertTrue(info["available"])
            self.assertEqual(info["detail"], "Supertonic siap dipakai")
            self.assertEqual(tts.runtime_info()["detail"],
                             "Supertonic siap dipakai")

    def test_required_assets_match_supertonic_model_and_ten_voices(self):
        self.assertEqual(tts.MODEL_ASSET_FILES, (
            "LICENSE",
            "onnx/duration_predictor.onnx",
            "onnx/text_encoder.onnx",
            "onnx/tts.json",
            "onnx/unicode_indexer.json",
            "onnx/vector_estimator.onnx",
            "onnx/vocoder.onnx",
        ))
        self.assertEqual(tts.VOICE_ASSET_FILES, tuple(
            f"voice_styles/{name}.json"
            for name in ("F1", "F2", "F3", "F4", "F5",
                         "M1", "M2", "M3", "M4", "M5")))
        self.assertEqual(len(tts.REQUIRED_ASSET_FILES), 17)
        self.assertNotIn("config.json", tts.REQUIRED_ASSET_FILES)

    def test_bundled_assets_resolution_prefers_complete_folder(self):
        root = Path(self.temp.name)
        incomplete = root / "incomplete"
        write_model_assets(incomplete)
        complete = root / "complete"
        write_assets(complete)

        env = patch.dict(os.environ, {
            "YURLAPS_TTS_ASSETS": "",
            "YURLAPS_TTS_BUNDLED": "",
            "YURLAPS_TTS_DIR": str(root / "tts"),
        })
        with env, patch.object(tts, "_bundled_assets_candidates",
                               return_value=[incomplete, complete]):
            self.assertEqual(tts.bundled_assets_dir(), complete)
            self.assertEqual(tts.assets_dir(), complete)

        with env, patch.object(tts, "_bundled_assets_candidates",
                               return_value=[incomplete]):
            self.assertIsNone(tts.bundled_assets_dir())
            self.assertEqual(tts.assets_dir(), root / "tts" / "supertonic")

        with patch.dict(os.environ, {
            "YURLAPS_TTS_ASSETS": "",
            "YURLAPS_TTS_BUNDLED": str(root / "explicit"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
        }):
            self.assertEqual(tts.assets_dir(), root / "explicit")
        with patch.dict(os.environ, {
            "YURLAPS_TTS_ASSETS": str(root / "override"),
            "YURLAPS_TTS_BUNDLED": str(root / "explicit"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
        }):
            self.assertEqual(tts.assets_dir(), root / "override")

        with patch.dict(os.environ, {"YURLAPS_TTS_ASSETS": "",
                                     "YURLAPS_TTS_BUNDLED": ""}), \
                patch.object(tts.sys, "_MEIPASS", str(root / "mei"),
                             create=True), \
                patch.object(tts, "app_root", return_value=root / "install"):
            candidates = tts._bundled_assets_candidates()
        self.assertEqual(candidates[0],
                         Path(tts.__file__).resolve().parent / "tts_voices")
        self.assertIn(root / "mei" / "app" / "tts_voices", candidates)
        self.assertIn(root / "install" / "app" / "tts_voices", candidates)
        self.assertIn(root / "install" / "_internal" / "app" / "tts_voices",
                      candidates)
        self.assertFalse(hasattr(tts, "ensure_bundled_assets"))

    def test_samples_convert_to_mono_16bit_wav_and_reject_invalid(self):
        data = tts._samples_to_wav([0.0, 0.5, -0.5, 2.0, -2.0, float("nan")],
                                   44100)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(wav_params(data), (1, 2, 44100, 6))
        with wave.open(io.BytesIO(data), "rb") as reader:
            frames = reader.readframes(6)
        samples = struct.unpack("<6h", frames)
        self.assertEqual(samples[0], 0)
        self.assertEqual(samples[1], 16384)
        self.assertEqual(samples[2], -16384)
        self.assertEqual(samples[3], 32767)
        self.assertEqual(samples[4], -32767)
        self.assertEqual(samples[5], 0)

        shaped = tts._samples_to_wav(
            ShapeSamples((1, 3), [[0.0, 0.5, -0.5]]), 44100)
        self.assertEqual(wav_params(shaped), (1, 2, 44100, 3))

        bad_cases = [
            ([], 44100), (None, 44100), ([0.1], 0), ([0.1], 7999),
            ([0.1], 192001), ([0.1], "x"), ([0.1], None),
            (["oops"], 44100), ([[0.1]], 44100),
            (ShapeSamples((2, 3), [[0.1, 0.1, 0.1], [0.1, 0.1, 0.1]]), 44100),
            (ShapeSamples((3,), [0.1, 0.1, 0.1]), 44100),
            (ShapeSamples((1, 0), [[]]), 44100),
            (ShapeSamples((1, 3), [0.5]), 44100),
        ]
        for bad_samples, bad_rate in bad_cases:
            with self.assertRaisesRegex(tts.TTSError,
                                        "tidak menghasilkan audio WAV"):
                tts._samples_to_wav(bad_samples, bad_rate)

    def test_load_engine_imports_supertonic_and_constructs_once(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"TTS": FakeSupertonic})
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=module) as importer:
            first = tts._load_engine()
            second = tts._load_engine()
        self.assertIs(first, second)
        importer.assert_called_once_with("supertonic")
        self.assertEqual(len(FakeSupertonic.instances), 1)
        engine = FakeSupertonic.instances[0]
        self.assertEqual(engine.model, "supertonic-3")
        self.assertEqual(Path(engine.model_dir).resolve(),
                         tts.assets_dir().resolve())
        self.assertFalse(engine.auto_download)
        self.assertEqual(tts.model_path(), tts.assets_dir() / "onnx" /
                         "vector_estimator.onnx")
        self.assertEqual(tts.voices_path(), tts.assets_dir() / "voice_styles" /
                         "M1.json")

    def test_runtime_trace_is_opt_in_and_reports_engine_and_synthesis_stages(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"TTS": FakeSupertonic})
        FakeSupertonic.result = ([0.0, 0.5, -0.5], 0.25)
        calls: list[str] = []

        def fake_import(name, *args, **kwargs):
            calls.append(name)
            return module

        def synthesize_once():
            calls.clear()
            with patch.object(tts.importlib.util, "find_spec",
                              return_value=object()), \
                    patch.object(tts.importlib, "import_module",
                                 side_effect=fake_import):
                return tts._synthesize_uncached("Halo", "M1", 1.0, "id-ID")

        trace = io.StringIO()
        with patch.dict(os.environ, {"YURLAPS_TTS_TRACE": "1"}):
            with contextlib.redirect_stderr(trace):
                data = synthesize_once()
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(calls, ["numpy", "onnxruntime", "supertonic"])
        lines = trace.getvalue()
        for stage in ("sintesis mulai", "lingkungan", "kandidat DLL",
                      "impor numpy mulai", "impor numpy selesai",
                      "impor onnxruntime mulai", "impor onnxruntime selesai",
                      "impor supertonic mulai",
                      "impor supertonic selesai", "inisialisasi TTS mulai",
                      "inisialisasi TTS selesai", "gaya suara mulai",
                      "gaya suara siap", "engine.synthesize mulai",
                      "engine.synthesize selesai", "konversi WAV mulai",
                      "konversi WAV selesai"):
            self.assertIn(stage, lines)
        self.assertIn("voice=M1", lines)
        self.assertIn("lang=id-ID", lines)
        self.assertNotIn("watchdog", lines)

        tts._reset_runtime_for_tests()
        quiet = io.StringIO()
        with patch.dict(os.environ, {"YURLAPS_TTS_TRACE": "0"}):
            with contextlib.redirect_stderr(quiet):
                synthesize_once()
        self.assertEqual(quiet.getvalue(), "")
        self.assertEqual(calls, ["supertonic"])

    def test_trace_watchdog_dumps_thread_stacks_when_enabled(self):
        done = threading.Event()
        started = threading.Event()

        def busy():
            started.set()
            done.wait(5)

        worker = threading.Thread(target=busy, name="trace-busy", daemon=True)
        worker.start()
        started.wait(2)
        trace = io.StringIO()
        try:
            with patch.dict(os.environ, {"YURLAPS_TTS_TRACE": "1"}):
                with contextlib.redirect_stderr(trace):
                    tts._dump_thread_stacks("uji")
        finally:
            done.set()
            worker.join(2)
        output = trace.getvalue()
        self.assertIn("stack trace-busy (uji)", output)
        self.assertIn("busy", output)
        empty = io.StringIO()
        with patch.dict(os.environ, {"YURLAPS_TTS_TRACE": "0"}):
            with contextlib.redirect_stderr(empty):
                tts._dump_thread_stacks("uji")
        self.assertEqual(empty.getvalue(), "")

    def test_engine_reloads_when_asset_mtime_changes(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"TTS": FakeSupertonic})
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=module) as importer:
            first = tts._load_engine()
            target = tts.assets_dir() / "onnx" / "tts.json"
            target.write_bytes(b"changed")
            stat = target.stat()
            os.utime(target, ns=(stat.st_atime_ns,
                                 stat.st_mtime_ns + 10_000_000_000))
            second = tts._load_engine()
        self.assertIsNot(first, second)
        self.assertEqual(len(FakeSupertonic.instances), 2)
        self.assertEqual(importer.call_count, 2)

    def test_load_engine_reports_missing_module_assets_and_bad_class(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            with self.assertRaisesRegex(tts.TTSError, "belum terpasang"):
                tts._load_engine()
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Model Supertonic belum tersedia"):
                tts._load_engine()
        write_model_assets(tts.assets_dir())
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            with self.assertRaisesRegex(
                    tts.TTSError,
                    "File suara Supertonic belum tersedia"):
                tts._load_engine()
        write_voice_assets(tts.assets_dir())
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=object()):
            with self.assertRaisesRegex(tts.TTSError, "belum terpasang"):
                tts._load_engine()

        class Broken:
            def __init__(self, *args, **kwargs):
                raise RuntimeError("boom")

        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=type("Mod", (), {"TTS": Broken})):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Supertonic gagal dimuat: boom"):
                tts._load_engine()

    def test_synthesize_uncached_calls_supertonic_with_locale_and_steps(self):
        write_assets(tts.assets_dir())
        module = type("FakeModule", (), {"TTS": FakeSupertonic})
        FakeSupertonic.result = ([0.0, 0.5, -0.5, 0.25], 7.5)
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts.importlib, "import_module",
                             return_value=module):
            data = tts._synthesize_uncached("Hello world", "F2", 1.0, "en-US")
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(wav_params(data), (1, 2, 44100, 4))
        engine = FakeSupertonic.instances[0]
        self.assertEqual(engine.calls, [
            {"style": "F2"},
            {"text": "Hello world", "voice_style": "style:F2",
             "total_steps": tts.SUPERTONIC_TOTAL_STEPS, "speed": 1.0,
             "lang": "en"},
        ])
        self.assertEqual(tts.SUPERTONIC_TOTAL_STEPS, 8)
        self.assertEqual(tts.SUPERTONIC_MODEL, "supertonic-3")
        self.assertEqual(tts.SUPERTONIC_MODULE, "supertonic")

        with patch.object(tts, "_load_engine", return_value=engine):
            tts._synthesize_uncached("Halo", "M1", 1.0)
            tts._synthesize_uncached("Halo", "M1", 5.0)
        self.assertEqual(engine.calls[-2],
                         {"style": "M1"})
        self.assertEqual(engine.calls[-1]["lang"], "id")
        # Speeds above normal are capped so Supertonic stays intelligible.
        self.assertEqual(engine.calls[-1]["speed"], 1.0)

        FakeSupertonic.synth_error = RuntimeError("synthesis exploded")
        with patch.object(tts, "_load_engine", return_value=engine):
            with self.assertRaisesRegex(
                    tts.TTSError,
                    "Supertonic gagal membuat suara: synthesis exploded"):
                tts._synthesize_uncached("Again", "M1", 1.0)
        FakeSupertonic.synth_error = None
        FakeSupertonic.style_error = RuntimeError("style missing")
        with patch.object(tts, "_load_engine", return_value=engine):
            with self.assertRaisesRegex(
                    tts.TTSError,
                    "Supertonic gagal membuat suara: style missing"):
                tts._synthesize_uncached("Again", "M1", 1.0)
        FakeSupertonic.style_error = None
        for bad in (None, [0.1], ([], 44100), ("x", 44100)):
            FakeSupertonic.result = bad
            with patch.object(tts, "_load_engine", return_value=engine):
                with self.assertRaisesRegex(
                        tts.TTSError,
                        "tidak menghasilkan audio WAV yang valid"):
                    tts._synthesize_uncached("Bad", "M1", 1.0)
        FakeSupertonic.result = ([0.1], 1.0)
        engine.sample_rate = None
        with patch.object(tts, "_load_engine", return_value=engine):
            with self.assertRaisesRegex(
                    tts.TTSError, "tidak menghasilkan audio WAV yang valid"):
                tts._synthesize_uncached("Bad rate", "M1", 1.0)

    def test_cache_filename_distinguishes_language_voice_rate_and_text(self):
        base = tts._cache_filename("M1", 1.0, "Halo", "id-ID")
        self.assertTrue(base.endswith(".wav"))
        self.assertEqual(base, tts._cache_filename("M1", 1.0, "Halo", "id"))
        self.assertNotEqual(
            base, tts._cache_filename("M1", 1.0, "Halo", "en-US"))
        self.assertNotEqual(
            base, tts._cache_filename("F1", 1.0, "Halo", "id-ID"))
        self.assertNotEqual(
            base, tts._cache_filename("M1", 0.9, "Halo", "id-ID"))
        self.assertNotEqual(
            base, tts._cache_filename("M1", 1.0, "Halo 2", "id-ID"))

    def test_synthesize_caches_by_voice_rate_language_and_text(self):
        write_assets(tts.assets_dir())
        write = tts._samples_to_wav([0.25, -0.25, 0.1], 44100)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=write) as synth:
            first = tts.synthesize("  Halo   dunia  ", "M1", 5.0)
            again = tts.synthesize("Halo dunia", "M1", 5.0)
            other_voice = tts.synthesize("Halo dunia", "F1", 2.0)
            other_rate = tts.synthesize("Halo dunia", "M1", 0.1)
            english = tts.synthesize("Halo dunia", "M1", 2.0, "en-US")
            english_again = tts.synthesize("Halo dunia", "M1", 2.0, "en")
        self.assertEqual(first, again)
        self.assertEqual(english, english_again)
        self.assertEqual(other_voice, first)
        self.assertEqual(other_rate, first)
        self.assertEqual(synth.call_count, 4)
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("Halo dunia", "M1", 1.0, "id-ID"),
            ("Halo dunia", "F1", 1.0, "id-ID"),
            ("Halo dunia", "M1", 0.7, "id-ID"),
            ("Halo dunia", "M1", 1.0, "en-US"),
        ])
        files = list(tts.cache_dir().glob("*.wav"))
        self.assertEqual(len(files), 4)
        with patch.object(tts, "_synthesize_uncached") as unused:
            cached = tts.synthesize("Halo dunia", "M1", 2.0)
            cached_english = tts.synthesize("Halo dunia", "M1", 2.0, "en-US")
        unused.assert_not_called()
        self.assertEqual(cached, first)
        self.assertEqual(cached_english, english)

    def test_synthesize_validates_text_voice_language_and_wav(self):
        write_assets(tts.assets_dir())
        with self.assertRaisesRegex(tts.TTSError, "Teks TTS kosong"):
            tts.synthesize("   ", "M1")
        with self.assertRaisesRegex(tts.TTSError, "terlalu panjang"):
            tts.synthesize("x" * (tts.MAX_TTS_TEXT_LENGTH + 1), "M1")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Suara Supertonic tidak ditemukan"):
            tts.synthesize("halo", "missing")
        with self.assertRaisesRegex(tts.TTSError,
                                    "hanya mendukung bahasa Indonesia"):
            tts.synthesize("halo", "M1", 1.0, "ms-MY")
        with patch.object(tts, "_synthesize_uncached", return_value=b"bad"):
            with self.assertRaisesRegex(
                    tts.TTSError, "tidak menghasilkan audio WAV yang valid"):
                tts.synthesize("broken", "M1")
        tts.cache_dir().mkdir(parents=True, exist_ok=True)
        target = tts.cache_dir() / tts._cache_filename("M1", 1.0, "cached")
        target.write_bytes(b"corrupt")
        with patch.object(tts, "_synthesize_uncached",
                          return_value=tts._samples_to_wav([0.1], 44100)):
            # Corrupt cache file must be regenerated, not returned.
            data = tts.synthesize("cached", "M1", 1.0)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(target.read_bytes()[:4], b"RIFF")

    def test_sanitize_tts_text_cleans_symbols_and_follows_model_indexer(self):
        write_assets(tts.assets_dir())
        indexer = tts.assets_dir() / "onnx" / "unicode_indexer.json"
        tts._INDEXER_SUPPORTED_CACHE.clear()
        self.addCleanup(tts._INDEXER_SUPPORTED_CACHE.clear)

        raw = [-1] * (0x20AC + 1)
        for code in range(32, 127):
            raw[code] = code
        raw[0x00B0] = 0x00B0
        raw[0x20AC] = 0x20AC
        indexer.write_text(json.dumps(raw), encoding="utf-8")
        supported = tts._indexer_supported_chars()
        self.assertIn("$", supported)
        self.assertIn("€", supported)
        self.assertIn("°", supported)
        self.assertNotIn("é", supported)

        self.assertEqual(
            tts.sanitize_tts_text(
                "  Halo — dunia #1 @ [x] _ ok \\ ` | \u200b 😀 Rp€5  "),
            "Halo - dunia 1 x ok ' Rp€5")
        self.assertEqual(tts.sanitize_tts_text("Budi_3  “tes”  ’x’"),
                         "Budi 3 \"tes\" 'x'")
        self.assertEqual(tts.sanitize_tts_text("Halo   ,  dunia !"),
                         "Halo, dunia!")
        self.assertEqual(tts.sanitize_tts_text("café 30°C"), "cafe 30°C")

        # The indexer is the allowlist: '$' survives here even though the
        # fallback would drop it, while unsupported letters become spaces.
        small = [-1] * 128
        small[ord("a")] = 1
        small[ord("b")] = 2
        small[ord("$")] = 3
        indexer.write_text(json.dumps(small), encoding="utf-8")
        tts._INDEXER_SUPPORTED_CACHE.clear()
        self.assertEqual(tts._indexer_supported_chars(),
                         frozenset({"a", "b", "$"}))
        self.assertEqual(tts.sanitize_tts_text("a$b c"), "a$b")
        self.assertEqual(tts.sanitize_tts_text("a#b"), "a b")

        # Malformed, too-short, empty, and missing indexes fall back to the
        # Unicode-category allowlist instead of stripping every character.
        for payload in ("{oops", json.dumps([1, 2, 3]),
                        json.dumps([-1] * 128),
                        json.dumps(["x"] * 128)):
            indexer.write_text(payload, encoding="utf-8")
            tts._INDEXER_SUPPORTED_CACHE.clear()
            self.assertIsNone(tts._indexer_supported_chars(), payload[:20])
        indexer.unlink()
        tts._INDEXER_SUPPORTED_CACHE.clear()
        self.assertIsNone(tts._indexer_supported_chars())
        self.assertEqual(tts.sanitize_tts_text("Halo — Rp€5 😀 $ #1"),
                         "Halo - Rp 5 1")
        self.assertEqual(tts.sanitize_tts_text("café"),
                         "cafe\u0301")
        self.assertEqual(tts.sanitize_tts_text(" \u200b 😀 # @ [] \\ | "),
                         "")

    def test_synthesize_sanitizes_before_cache_key_and_synthesis(self):
        write_assets(tts.assets_dir())
        tts._INDEXER_SUPPORTED_CACHE.clear()
        self.addCleanup(tts._INDEXER_SUPPORTED_CACHE.clear)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            first = tts.synthesize("  Halo — dunia #1 @ [x]  ", "M1", 1.0)
            again = tts.synthesize("Halo - dunia 1 x", "M1", 1.0)
            with self.assertRaisesRegex(tts.TTSError, "Teks TTS kosong"):
                tts.synthesize("😀 # @ [] \\ | \u200b", "M1")
        self.assertEqual(first, WAV_OK)
        self.assertEqual(again, WAV_OK)
        self.assertEqual(synth.call_count, 1)
        self.assertEqual(synth.call_args.args,
                         ("Halo - dunia 1 x", "M1", 1.0, "id-ID"))
        target = (tts.cache_dir() /
                  tts._cache_filename("M1", 1.0, "Halo - dunia 1 x", "id-ID"))
        self.assertTrue(target.is_file())

    def test_synthesize_for_language_uses_configured_voice_rate_and_locale(self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="F4", tts_rate=0.8)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            data, voice = tts.synthesize_for_language("hello", cfg, "en-US")
            default, default_voice = tts.synthesize_for_language("halo", cfg)
            alias, alias_voice = tts.synthesize_for_language(
                "halo", cfg, "en")
            explicit, _ = tts.synthesize_for_language(
                "hola", cfg, "en-US", "M3")
        self.assertEqual(data, WAV_OK)
        self.assertEqual(voice["id"], "F4")
        self.assertEqual(default, WAV_OK)
        self.assertEqual(default_voice["id"], "F4")
        self.assertEqual(alias, WAV_OK)
        self.assertEqual(alias_voice["id"], "F4")
        self.assertEqual(explicit, WAV_OK)
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("hello", "F4", 0.8, "en-US"),
            ("halo", "F4", 0.8, "id-ID"),
            ("halo", "F4", 0.8, "en-US"),
            ("hola", "M3", 0.8, "en-US"),
        ])
        legacy = DummyCfg(tts_voice="af_heart")
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            _, fallback = tts.synthesize_for_language("halo", legacy, "id-ID")
        self.assertEqual(fallback["id"], "M1")
        self.assertEqual(synth.call_args.args, ("halo", "M1", 1.0, "id-ID"))
        capped = DummyCfg(tts_voice="F4", tts_rate=1.8)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            tts.synthesize_for_language("halo", capped, "id-ID")
        self.assertEqual(synth.call_args.args, ("halo", "F4", 1.0, "id-ID"))
        with self.assertRaisesRegex(tts.TTSError,
                                    "hanya mendukung bahasa Indonesia"):
            tts.synthesize_for_language("hello", cfg, "fr-FR")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Suara Supertonic tidak ditemukan"):
            tts.synthesize_for_language("hello", cfg, "en-US", "missing")

    def test_status_reports_locale_runtime_catalog_and_selected_voice(self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="F3")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            payload = tts.status(cfg)
        self.assertEqual(payload["language"], "id-ID")
        self.assertEqual(payload["default_voice"], "M1")
        self.assertEqual(payload["selected"], "F3")
        self.assertTrue(payload["runtime"]["available"])
        self.assertEqual(payload["runtime"]["detail"],
                         "Supertonic siap dipakai")
        self.assertEqual(len(payload["voices"]), 10)
        self.assertEqual(set(payload["voices"][0]),
                         {"id", "name", "gender", "default"})
        self.assertEqual([voice["id"] for voice in payload["voices"]],
                         ["F1", "F2", "F3", "F4", "F5",
                          "M1", "M2", "M3", "M4", "M5"])
        self.assertNotIn("languages", payload)
        self.assertNotIn("voice_map", payload)
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            english = tts.status(DummyCfg(tts_language="en-US",
                                          tts_voice="M5"))
            legacy = tts.status(DummyCfg(tts_language="fr-FR"))
            bare = tts.status()
        self.assertEqual(english["language"], "en-US")
        self.assertEqual(english["selected"], "M5")
        self.assertEqual(legacy["language"], "id-ID")
        self.assertEqual(legacy["selected"], "M1")
        self.assertEqual(bare["language"], "id-ID")
        self.assertEqual(bare["selected"], "M1")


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

    def _write_raw(self, raw) -> None:
        Config.path().parent.mkdir(parents=True, exist_ok=True)
        Config.path().write_text(json.dumps(raw), encoding="utf-8")

    def _saved(self) -> dict:
        return json.loads(Config.path().read_text(encoding="utf-8"))

    def test_defaults_are_indonesian_supertonic_with_no_voice_map(self):
        cfg = Config()
        self.assertEqual(cfg.tts_language, "id-ID")
        self.assertEqual(cfg.tts_voice, "M1")
        self.assertEqual(cfg.tts_rate, 1.0)
        self.assertFalse(hasattr(cfg, "tts_voice_map"))
        cfg = Config.load()
        saved = self._saved()
        self.assertEqual(saved["tts_language"], "id-ID")
        self.assertEqual(saved["tts_voice"], "M1")
        self.assertEqual(saved["tts_rate"], 1.0)
        self.assertNotIn("tts_voice_map", saved)

    def test_load_migrates_legacy_piper_and_kokoro_fields_and_persists(self):
        self._write_raw({
            "tts_voice": "en_US-lessac-medium.onnx",
            "tts_language": "id-ID",
            "tts_voice_map": {"id-ID": "id_ID-news_tts-medium.onnx",
                              "en-US": "en_US-lessac-medium.onnx"},
            "tts_rate": 1.3,
        })
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "M1")
        self.assertEqual(cfg.tts_language, "id-ID")
        # Legacy saved speeds above normal are clamped and persisted.
        self.assertEqual(cfg.tts_rate, 1.0)
        self.assertFalse(hasattr(cfg, "tts_voice_map"))
        saved = self._saved()
        self.assertEqual(saved["tts_voice"], "M1")
        self.assertEqual(saved["tts_language"], "id-ID")
        self.assertEqual(saved["tts_rate"], 1.0)
        self.assertNotIn("tts_voice_map", saved)

        for legacy_voice in ("af_heart", "am_michael", "bm_george"):
            self._write_raw({"tts_voice": legacy_voice,
                             "tts_language": "en-US"})
            cfg = Config.load()
            self.assertEqual(cfg.tts_voice, "M1", legacy_voice)
            self.assertEqual(cfg.tts_language, "en-US")
            self.assertEqual(self._saved()["tts_voice"], "M1")

    def test_load_keeps_valid_supertonic_voice_and_canonical_languages(self):
        self._write_raw({"tts_voice": "F4", "tts_language": "en"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "F4")
        self.assertEqual(cfg.tts_language, "en-US")
        saved = self._saved()
        self.assertEqual(saved["tts_voice"], "F4")
        self.assertEqual(saved["tts_language"], "en-US")

        self._write_raw({"tts_voice": "M5", "tts_language": "en-US"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "M5")
        self.assertEqual(cfg.tts_language, "en-US")

        self._write_raw({"tts_voice": "F1", "tts_language": "id_ID"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "F1")
        self.assertEqual(cfg.tts_language, "id-ID")
        self.assertEqual(self._saved()["tts_language"], "id-ID")

    def test_load_normalizes_invalid_language_voice_and_rate(self):
        self._write_raw({"tts_voice": "missing",
                         "tts_language": "ms-MY", "tts_rate": 9})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "M1")
        self.assertEqual(cfg.tts_language, "id-ID")
        self.assertEqual(cfg.tts_rate, 1.0)
        self.assertIsInstance(cfg.tts_rate, float)
        saved = self._saved()
        self.assertEqual(saved["tts_voice"], "M1")
        self.assertEqual(saved["tts_language"], "id-ID")
        self.assertEqual(saved["tts_rate"], 1.0)

        for raw_rate, expected in ((0.1, 0.7), ("bad", 1.0), (None, 1.0),
                                   (1, 1.0), (1.01, 1.0), (1.5, 1.0),
                                   (2, 1.0), (0.85, 0.85)):
            self._write_raw({"tts_rate": raw_rate})
            cfg = Config.load()
            self.assertEqual(cfg.tts_rate, expected, raw_rate)
            self.assertIsInstance(cfg.tts_rate, float)
            self.assertEqual(self._saved()["tts_rate"], expected)

        Config.path().write_text('{"tts_rate": NaN}', encoding="utf-8")
        cfg = Config.load()
        self.assertEqual(cfg.tts_rate, 1.0)
        self.assertEqual(self._saved()["tts_rate"], 1.0)


class TTSApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(root / "data"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
            "YURLAPS_TTS_CACHE": str(root / "cache"),
            "YURLAPS_TTS_ASSETS": str(root / "tts" / "supertonic"),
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

    def test_status_endpoint_reports_supertonic_and_voices_alias_is_removed(self):
        self.cfg.tts_voice = "F4"
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, data = self.get("/api/tts/status")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["language"], "id-ID")
        self.assertFalse(data["runtime"]["available"])
        self.assertEqual(data["runtime"]["detail"],
                         "Mesin Supertonic belum terpasang")
        self.assertEqual(data["selected"], "F4")
        self.assertEqual(data["default_voice"], "M1")
        self.assertEqual([voice["id"] for voice in data["voices"]],
                         ["F1", "F2", "F3", "F4", "F5",
                          "M1", "M2", "M3", "M4", "M5"])
        self.assertTrue(all(set(voice) == {"id", "name", "gender", "default"}
                            for voice in data["voices"]))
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
        self.assertEqual(data["runtime"]["detail"],
                         "Supertonic siap dipakai")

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
        self.cfg.tts_voice = "F2"
        self.cfg.tts_rate = 0.85
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, ctype, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Hello world", "language": "en-US",
                            "voice": "M2"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(ctype, "audio/wav")
        self.assertEqual(body, WAV_OK)
        self.assertEqual(synth.call_count, 1)
        self.assertEqual(synth.call_args.args,
                         ("Hello world", "M2", 0.85, "en-US"))

        self.cfg.tts_language = "en-US"
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Default locale"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Default locale", "F2", 0.85, "en-US"))

        self.cfg.tts_language = "id-ID"
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Alias", "language": "id"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Alias", "F2", 0.85, "id-ID"))

        # A saved legacy speed above normal is capped at 1.0.
        self.cfg.tts_rate = 1.5
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Capped"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Capped", "F2", 1.0, "id-ID"))
        self.cfg.tts_rate = 0.85

        cases = [
            ({"text": "   ", "language": "en-US"}, 400, "Teks TTS kosong"),
            ({"text": "x" * (tts.MAX_TTS_TEXT_LENGTH + 1),
              "language": "en-US"}, 400, "Teks TTS terlalu panjang"),
            ({"text": "halo", "language": "en-US", "voice": "missing"},
             400, "Suara Supertonic tidak ditemukan"),
            ({"text": "hola", "language": "fr-FR"}, 400,
             "Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan "
             "Inggris (en-US)"),
        ]
        for payload, code, message in cases:
            status, _, raw = self.post_raw(
                "/api/tts/synthesize", json.dumps(payload).encode())
            self.assertEqual(status, code, payload)
            self.assertEqual(json.loads(raw)["error"], message, payload)

        unavailable = [
            "Mesin Supertonic belum terpasang",
            "Model Supertonic belum tersedia",
            "File suara Supertonic belum tersedia",
            "Supertonic gagal membuat suara: boom",
            "Supertonic tidak menghasilkan audio WAV yang valid",
        ]
        for message in unavailable:
            with patch.object(tts, "synthesize_for_language",
                              side_effect=tts.TTSError(message)):
                status, _, raw = self.post_raw(
                    "/api/tts/synthesize",
                    json.dumps({"text": "hello"}).encode())
            self.assertEqual(status, 503, message)
            self.assertEqual(json.loads(raw)["error"], message)

        with patch.object(tts, "synthesize_for_language",
                          side_effect=tts.TTSError(
                              "Suara Supertonic tidak ditemukan")):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "hello"}).encode())
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["error"],
                         "Suara Supertonic tidak ditemukan")

    def test_synth_endpoint_reports_missing_runtime_as_503(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, _, raw = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "halo", "language": "id-ID"}).encode())
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Mesin Supertonic belum terpasang")

    def test_settings_validate_supertonic_voice_language_and_rate(self):
        status, saved = self.post("/api/settings", {"tts_voice": "F3"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice, "F3")
        status, saved = self.post("/api/settings", {"tts_language": "en-US"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "en-US")
        status, saved = self.post("/api/settings", {"tts_language": "id"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "id-ID")
        status, saved = self.post("/api/settings", {"tts_language": "en"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "en-US")

        status, rejected = self.post("/api/settings", {"tts_language": "fr-FR"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "tts_language tidak valid")
        self.assertEqual(Config.load().tts_language, "en-US")

        status, rejected = self.post("/api/settings", {"tts_voice": "missing"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "Suara Supertonic tidak ditemukan")
        self.assertEqual(Config.load().tts_voice, "F3")

        for bad_rate in (0.69, 1.01, 1.5, 2.01):
            status, rejected = self.post("/api/settings", {"tts_rate": bad_rate})
            self.assertEqual(status, 400, bad_rate)
            self.assertEqual(rejected["error"],
                             "tts_rate di luar batas yang diizinkan")
            self.assertEqual(Config.load().tts_rate, 1.0)
        for good_rate in (0.7, 1.0):
            status, saved = self.post("/api/settings", {"tts_rate": good_rate})
            self.assertEqual(status, 200, (good_rate, saved))
            self.assertEqual(Config.load().tts_rate, float(good_rate))

        status, ignored = self.post("/api/settings", {
            "tts_voice_map": {"id-ID": "F1"}})
        self.assertEqual(status, 200, ignored)
        self.assertEqual(Config.load().tts_voice, "F3")
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertNotIn("tts_voice_map", saved)

    def test_sound_settings_payload_exposes_supertonic_voice_without_map(self):
        self.cfg.tts_voice = "F5"
        self.cfg.tts_language = "en-US"
        status, data = self.get("/api/sound/settings")
        self.assertEqual(status, 200, data)
        settings = data["settings"]
        self.assertEqual(settings["tts_voice"], "F5")
        self.assertEqual(settings["tts_language"], "en-US")
        self.assertEqual(settings["tts_rate"], 1.0)
        self.assertNotIn("tts_voice_map", settings)


if __name__ == "__main__":
    unittest.main()
