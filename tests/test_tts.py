"""Local offline Supertonic 3 TTS runtime, catalog, settings, and HTTP API."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import struct
import tempfile
import threading
import time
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


def make_wav(samples=800, rate=8000, value=8000) -> bytes:
    frames = struct.pack("<" + "h" * samples, *([value] * samples))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(frames)
    return buffer.getvalue()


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

    def test_voice_catalog_has_four_supertonic_voices_and_migrates_legacy(self):
        voices = tts.voice_catalog()
        ids = [voice["id"] for voice in voices]
        self.assertEqual(ids, ["F1", "F2", "M1", "M2"])
        self.assertEqual(voices[0]["name"], "Wanita 1")
        self.assertEqual(voices[1]["name"], "Wanita 2")
        self.assertEqual(voices[2]["name"], "Pria 1")
        self.assertEqual(voices[3]["name"], "Pria 2")
        self.assertEqual(tts.DEFAULT_VOICE, "M1")
        self.assertEqual(set(voices[0]), {"id", "name", "gender", "default"})
        self.assertTrue(all(voice["gender"] == "female" for voice in voices[:2]))
        self.assertTrue(all(voice["gender"] == "male" for voice in voices[2:]))
        self.assertEqual([voice["id"] for voice in voices if voice["default"]],
                         ["M1"])
        self.assertEqual(tts.get_voice("F2")["gender"], "female")
        self.assertEqual(tts.get_voice("M2")["name"], "Pria 2")
        # Retired ids map to the surviving four-voice catalog.
        for old, new in (("F3", "F1"), ("F4", "F1"), ("F5", "F1"),
                         ("M3", "M1"), ("M4", "M1"), ("M5", "M1")):
            self.assertEqual(tts.get_voice(old)["id"], new, old)
            self.assertEqual(tts.migrate_voice_id(old), new, old)
        face = tts.get_voice("f1")
        self.assertEqual(face["id"], "F1")
        for invalid in ("af_heart", "M6", "F6", "", None, "M1.json"):
            with self.assertRaisesRegex(tts.TTSError,
                                        "Suara Supertonic tidak ditemukan"):
                tts.get_voice(invalid)

    def test_selected_voice_falls_back_to_default_for_unknown_or_empty(self):
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="F2")), "F2")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="M2")), "M2")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="F4")), "F1")
        self.assertEqual(tts.selected_voice_id(DummyCfg(tts_voice="M5")), "M1")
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

    def test_required_assets_match_supertonic_model_and_four_voices(self):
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
            for name in ("F1", "F2", "M1", "M2")))
        self.assertEqual(len(tts.REQUIRED_ASSET_FILES), 11)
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

    def test_cache_filename_distinguishes_bank_language_voice_and_text(self):
        base = tts._cache_filename("M1", "Halo", "id-ID")
        self.assertTrue(base.endswith(".wav"))
        self.assertEqual(base, tts._cache_filename("M1", "Halo", "id"))
        self.assertNotEqual(base, tts._cache_filename("M1", "Halo", "en-US"))
        self.assertNotEqual(base, tts._cache_filename("F1", "Halo", "id-ID"))
        self.assertNotEqual(base, tts._cache_filename("M1", "Halo 2", "id-ID"))
        # Legacy voice ids normalize to the surviving catalog.
        self.assertEqual(tts._cache_filename("M5", "Halo", "id-ID"),
                         tts._cache_filename("M1", "Halo", "id-ID"))
        # The bank revision is part of the runtime cache key.
        with patch.object(tts, "BANK_FORMAT_VERSION", 99):
            changed = tts._cache_filename("M1", "Halo", "id-ID")
        self.assertNotEqual(base, changed)
        # Performance rates never change the cache key (no rate parameter).
        with self.assertRaises(TypeError):
            tts._cache_filename("M1", 0.8, "Halo", "id-ID")

    def test_synthesize_caches_by_bank_voice_language_and_text_not_rate(self):
        write_assets(tts.assets_dir())
        write = tts._samples_to_wav([0.25, -0.25, 0.1], 44100)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=write) as synth:
            first = tts.synthesize("  Halo   dunia  ", "M1", 5.0)
            again = tts.synthesize("Halo dunia", "M1", 5.0)
            other_voice = tts.synthesize("Halo dunia", "F2", 2.0)
            other_rate = tts.synthesize("Halo dunia", "M1", 0.1)
            legacy_voice = tts.synthesize("Halo dunia", "F4", 2.0)
            english = tts.synthesize("Halo dunia", "M1", 2.0, "en-US")
            english_again = tts.synthesize("Halo dunia", "M1", 2.0, "en")
        self.assertEqual(first, again)
        self.assertEqual(english, english_again)
        self.assertEqual(other_voice, first)
        self.assertEqual(legacy_voice, first)
        # The same voice/language/text is reused at any requested rate.
        self.assertEqual(other_rate, first)
        # F4 migrates to F1 (a distinct voice); M5 migrates to M1 (cached).
        with patch.object(tts, "_synthesize_uncached") as unused:
            legacy_default = tts.synthesize("Halo dunia", "M5", 2.0)
        unused.assert_not_called()
        self.assertEqual(legacy_default, first)
        self.assertEqual(synth.call_count, 4)
        # Every WAV is rendered at normal speed (1.0); the player applies rate.
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("Halo dunia", "M1", 1.0, "id-ID"),
            ("Halo dunia", "F2", 1.0, "id-ID"),
            ("Halo dunia", "F1", 1.0, "id-ID"),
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
        target = tts.cache_dir() / tts._cache_filename("M1", "cached")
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
                  tts._cache_filename("M1", "Halo - dunia 1 x", "id-ID"))
        self.assertTrue(target.is_file())

    def test_synthesize_for_language_uses_configured_voice_locale_and_rate_1(
            self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="F2", tts_rate=0.8)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            data, voice = tts.synthesize_for_language("hello", cfg, "en-US")
            default, default_voice = tts.synthesize_for_language("halo", cfg)
            alias, alias_voice = tts.synthesize_for_language(
                "halo", cfg, "en")
            explicit, _ = tts.synthesize_for_language(
                "hola", cfg, "en-US", "M2")
        self.assertEqual(data, WAV_OK)
        self.assertEqual(voice["id"], "F2")
        self.assertEqual(default, WAV_OK)
        self.assertEqual(default_voice["id"], "F2")
        self.assertEqual(alias, WAV_OK)
        self.assertEqual(alias_voice["id"], "F2")
        self.assertEqual(explicit, WAV_OK)
        # Configured tts_rate is never passed to synthesis: every WAV is 1.0.
        self.assertEqual([call.args for call in synth.call_args_list], [
            ("hello", "F2", 1.0, "en-US"),
            ("halo", "F2", 1.0, "id-ID"),
            ("halo", "F2", 1.0, "en-US"),
            ("hola", "M2", 1.0, "en-US"),
        ])
        migrated = DummyCfg(tts_voice="F4", tts_rate=0.8)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            _, voice = tts.synthesize_for_language("halo", migrated, "id-ID")
        self.assertEqual(voice["id"], "F1")
        self.assertEqual(synth.call_args.args, ("halo", "F1", 1.0, "id-ID"))
        legacy = DummyCfg(tts_voice="af_heart")
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            _, fallback = tts.synthesize_for_language("halo", legacy, "id-ID")
        self.assertEqual(fallback["id"], "M1")
        self.assertEqual(synth.call_args.args, ("halo", "M1", 1.0, "id-ID"))
        capped = DummyCfg(tts_voice="F2", tts_rate=1.8)
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            # Distinct text avoids the F2/id-ID cache entry above.
            tts.synthesize_for_language("halo capped", capped, "id-ID")
        self.assertEqual(synth.call_args.args,
                         ("halo capped", "F2", 1.0, "id-ID"))
        with self.assertRaisesRegex(tts.TTSError,
                                    "hanya mendukung bahasa Indonesia"):
            tts.synthesize_for_language("hello", cfg, "fr-FR")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Suara Supertonic tidak ditemukan"):
            tts.synthesize_for_language("hello", cfg, "en-US", "missing")

    def test_status_reports_locale_runtime_catalog_bank_and_selected_voice(
            self):
        write_assets(tts.assets_dir())
        cfg = DummyCfg(tts_voice="F2")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            payload = tts.status(cfg)
        self.assertEqual(payload["language"], "id-ID")
        self.assertEqual(payload["default_voice"], "M1")
        self.assertEqual(payload["selected"], "F2")
        self.assertTrue(payload["runtime"]["available"])
        self.assertEqual(payload["runtime"]["detail"],
                         "Supertonic siap dipakai")
        self.assertEqual(len(payload["voices"]), 4)
        self.assertEqual(set(payload["voices"][0]),
                         {"id", "name", "gender", "default"})
        self.assertEqual([voice["id"] for voice in payload["voices"]],
                         ["F1", "F2", "M1", "M2"])
        self.assertNotIn("languages", payload)
        self.assertNotIn("voice_map", payload)
        bank = payload["bank"]
        self.assertEqual(payload["bank_version"], tts.bank_version())
        self.assertEqual(bank["version"], tts.bank_version())
        self.assertEqual(bank["language"], "id-ID")
        self.assertEqual(bank["voice"], "F2")
        self.assertEqual(bank["total"], len(tts.static_bank_clips("id-ID")))
        self.assertEqual(bank["present"], 0)
        self.assertFalse(bank["ready"])
        self.assertFalse(payload["bank_ready"])
        self.assertFalse(payload["engine_loaded"])
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()):
            english = tts.status(DummyCfg(tts_language="en-US",
                                          tts_voice="M2"))
            legacy = tts.status(DummyCfg(tts_language="fr-FR",
                                         tts_voice="M5"))
            bare = tts.status()
        self.assertEqual(english["language"], "en-US")
        self.assertEqual(english["selected"], "M2")
        self.assertEqual(english["bank"]["language"], "en-US")
        self.assertEqual(english["bank"]["voice"], "M2")
        self.assertEqual(english["bank"]["total"],
                         len(tts.static_bank_clips("en-US")))
        self.assertEqual(legacy["language"], "id-ID")
        self.assertEqual(legacy["selected"], "M1")
        self.assertEqual(bare["language"], "id-ID")
        self.assertEqual(bare["selected"], "M1")


    def _isolate_bank(self) -> Path:
        bundled = Path(self.temp.name) / "bundled"
        patcher = patch.object(tts, "_bundled_assets_candidates",
                               return_value=[bundled])
        patcher.start()
        self.addCleanup(patcher.stop)
        return bundled

    def test_bank_version_and_static_catalog_counts(self):
        self.assertEqual(tts.BANK_FORMAT_VERSION, 1)
        self.assertEqual(tts.BANK_DIR_NAME, "bank")
        self.assertEqual(tts.SUPERTONIC_HF_REVISION,
                         "724fb5abbf5502583fb520898d45929e62f02c0b")
        raw = (f"{tts.SUPERTONIC_MODEL}|{tts.SUPERTONIC_HF_REVISION}|"
               f"bank-v{tts.BANK_FORMAT_VERSION}")
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        self.assertEqual(tts.bank_version(), "supertonic-3-bc1ccad98fce")
        self.assertEqual(tts.bank_version(),
                         f"{tts.SUPERTONIC_MODEL}-{digest}")
        with patch.object(tts, "BANK_FORMAT_VERSION", 2):
            self.assertNotEqual(tts.bank_version(),
                                "supertonic-3-bc1ccad98fce")
        with patch.object(tts, "SUPERTONIC_HF_REVISION", "other"):
            self.assertNotEqual(tts.bank_version(),
                                "supertonic-3-bc1ccad98fce")
        with patch.object(tts, "SUPERTONIC_MODEL", "supertonic-4"):
            self.assertTrue(tts.bank_version().startswith("supertonic-4-"))

        expected = {"id-ID": (54, 15, 23, 16), "en-US": (66, 15, 35, 16)}
        total_files = 0
        for language, (total, phrases, words, countdowns) in expected.items():
            clips = tts.static_bank_clips(language)
            self.assertEqual(len(clips), total, language)
            self.assertEqual(sum(1 for kind, _, _ in clips if kind == "phrase"),
                             phrases, language)
            self.assertEqual(sum(1 for kind, _, _ in clips if kind == "word"),
                             words, language)
            self.assertEqual(
                sum(1 for kind, _, _ in clips if kind == "countdown"),
                countdowns, language)
            self.assertEqual(sorted(
                (int(key) for kind, key, _ in clips if kind == "countdown")),
                list(range(16)))
            self.assertEqual(len({(kind, key) for kind, key, _ in clips}),
                             total)
            for kind, key, text in clips:
                if kind == "phrase":
                    self.assertEqual(tts.phrase_text(language, key), text)
            total_files += total * len(tts.VOICE_IDS)
        self.assertEqual(total_files, 480)
        self.assertEqual(len(tts.PHRASE_CATALOG["id-ID"]), 15)
        self.assertEqual(len(tts.PHRASE_CATALOG["en-US"]), 15)
        self.assertEqual(len(tts.NUMBER_WORDS["id-ID"]), 23)
        self.assertEqual(len(tts.NUMBER_WORDS["en-US"]), 35)
        self.assertEqual(tts.PHRASE_KEYS, tuple(tts.PHRASE_CATALOG["id-ID"]))
        self.assertEqual(tts.phrase_text("en-US", "time_up"), "time is up")
        self.assertEqual(tts.phrase_text("id-ID", "race_finished"),
                         "Balapan selesai")
        self.assertEqual(tts.countdown_text(0, "en-US"), "zero")
        self.assertEqual(tts.countdown_text(0, "id-ID"), "nol")
        with self.assertRaisesRegex(tts.TTSError, "Bagian TTS tidak valid"):
            tts.phrase_text("id-ID", "missing")
        with self.assertRaisesRegex(tts.TTSError, "hanya mendukung bahasa"):
            tts.static_bank_clips("fr-FR")
        self.assertEqual(tts.ASSEMBLE_PART_GAP_MS, 80)
        self.assertEqual(tts.ASSEMBLE_WORD_GAP_MS, 30)
        self.assertEqual(tts.COUNTDOWN_MAX_CLIP, 15)
        self.assertEqual(tts.MAX_ASSEMBLE_PARTS, 64)

    def test_bank_clips_search_bundled_then_runtime_and_write_lazily(self):
        bundled = self._isolate_bank()
        version_root = bundled / "bank" / tts.bank_version()
        self.assertIsNone(tts.bundled_bank_dir())
        self.assertEqual(tts.bank_roots()[-1],
                         tts.runtime_bank_root() / tts.bank_version())

        bundled_clip = (version_root / "id-ID" / "M1" / "phrase" / "lap.wav")
        bundled_clip.parent.mkdir(parents=True)
        bundled_wav = make_wav(400, 8000, 1111)
        bundled_clip.write_bytes(bundled_wav)
        self.assertEqual(tts.bundled_bank_dir(), version_root)
        self.assertEqual(tts.bank_read("phrase", "lap", "id-ID", "M1"),
                         bundled_wav)
        self.assertEqual(tts.bank_clip_path("phrase", "lap", "id-ID", "M1"),
                         bundled_clip)
        self.assertEqual(len(tts.bank_clip_candidates(
            "phrase", "lap", "id", "M5")), len(tts.bank_roots()))
        # Legacy voice ids resolve to their migrated bank folder.
        self.assertEqual(
            tts.bank_clip_candidates("phrase", "lap", "id-ID", "M5")[0],
            version_root / "id-ID" / "M1" / "phrase" / "lap.wav")

        # Runtime writes always go to the runtime bank, never the bundle.
        runtime_wav = make_wav(800, 8000, 2222)
        written = tts.bank_write("phrase", "best_lap", "id-ID", "F2",
                                 runtime_wav)
        self.assertEqual(
            written,
            tts.runtime_bank_dir("id-ID", "F2") / "phrase" / "best_lap.wav")
        self.assertEqual(written, tts.runtime_bank_root() / tts.bank_version()
                         / "id-ID" / "F2" / "phrase" / "best_lap.wav")
        self.assertEqual(written.read_bytes(), runtime_wav)
        self.assertFalse((version_root / "id-ID" / "F2").exists())
        self.assertEqual(tts.bank_read("phrase", "best_lap", "id", "F2"),
                         runtime_wav)
        self.assertIsNone(tts.bank_read("phrase", "missing", "id-ID", "F2"))
        self.assertIsNone(tts.bank_clip_path("phrase", "missing", "id-ID"))

        # A corrupt bundled clip is skipped in favor of a valid runtime clip.
        bundled_clip.write_bytes(b"not a wav")
        runtime_lap = make_wav(640, 8000, 3333)
        target = tts.bank_write("phrase", "lap", "id-ID", "M1", runtime_lap)
        self.assertEqual(target.parent, tts.runtime_bank_dir("id-ID", "M1")
                         / "phrase")
        self.assertEqual(tts.bank_read("phrase", "lap", "id-ID", "M1"),
                         runtime_lap)
        # With no valid runtime clip the invalid bundled file is ignored.
        target.unlink()
        self.assertIsNone(tts.bank_read("phrase", "lap", "id-ID", "M1"))

        with self.assertRaisesRegex(tts.TTSError,
                                    "tidak menghasilkan audio WAV yang valid"):
            tts.bank_write("phrase", "lap", "id-ID", "M1", b"broken")
        for kind, key, message in (
                ("phrase", "../evil", "Kunci klip bank TTS tidak valid"),
                ("phrase", "Bad Key", "Kunci klip bank TTS tidak valid"),
                ("phrase", "", "Kunci klip bank TTS tidak valid"),
                ("bogus", "lap", "Jenis klip bank TTS tidak valid")):
            with self.assertRaisesRegex(tts.TTSError, message):
                tts.bank_read(kind, key, "id-ID", "M1")

    def test_bank_status_reports_partial_and_ready_packs(self):
        bundled = self._isolate_bank()
        cfg = DummyCfg(tts_voice="F2", tts_language="en-US")
        status = tts.bank_status(cfg)
        self.assertEqual(status["version"], tts.bank_version())
        self.assertEqual(status["language"], "en-US")
        self.assertEqual(status["voice"], "F2")
        self.assertEqual(status["total"], 66)
        self.assertEqual(status["present"], 0)
        self.assertFalse(status["ready"])
        self.assertFalse(status["bundled"])
        self.assertEqual(status["runtime_dir"],
                         str(tts.runtime_bank_dir("en-US", "F2")))

        kind, key, text = tts.static_bank_clips("en-US")[0]
        tts.bank_write(kind, key, "en-US", "F2", make_wav(100))
        partial = tts.bank_status(cfg)
        self.assertEqual(partial["present"], 1)
        self.assertFalse(partial["ready"])
        # Another voice in the same language is still empty.
        other = tts.bank_status(DummyCfg(tts_voice="M2",
                                         tts_language="en-US"))
        self.assertEqual(other["present"], 0)
        self.assertFalse(other["ready"])

        for kind, key, _text in tts.static_bank_clips("en-US")[1:]:
            tts.bank_write(kind, key, "en-US", "F2", make_wav(100))
        ready = tts.bank_status(cfg)
        self.assertEqual(ready["present"], 66)
        self.assertTrue(ready["ready"])
        self.assertFalse(ready["bundled"])

        bundled_version = bundled / "bank" / tts.bank_version()
        bundled_version.mkdir(parents=True)
        with_bundle = tts.bank_status(cfg)
        self.assertTrue(with_bundle["bundled"])
        self.assertTrue(with_bundle["ready"])
        # Legacy cfg fields normalize to the surviving language and voice.
        legacy = tts.bank_status(DummyCfg(tts_voice="F5",
                                          tts_language="fr-FR"))
        self.assertEqual(legacy["language"], "id-ID")
        self.assertEqual(legacy["voice"], "F1")
        self.assertEqual(legacy["total"], 54)
        self.assertEqual(legacy["present"], 0)
        self.assertFalse(legacy["ready"])
        default = tts.bank_status()
        self.assertEqual(default["language"], "id-ID")
        self.assertEqual(default["voice"], "M1")
        self.assertEqual(default["total"], 54)

    def _prefill_bank(self, language: str, voice: str, samples=800,
                      rate=8000) -> None:
        for kind, key, _text in tts.static_bank_clips(language):
            tts.bank_write(kind, key, language, voice,
                           make_wav(samples, rate))

    def test_assemble_uses_bank_clips_and_only_synthesizes_names(self):
        self._isolate_bank()
        self._prefill_bank("id-ID", "M1")
        name_wav = make_wav(400, 8000, 1000)
        parts = [
            {"kind": "name", "text": "  Budi   Santoso "},
            {"kind": "phrase", "key": "lap"},
            {"kind": "number", "value": 2},
            {"kind": "countdown", "value": 3},
        ]
        with patch.object(tts, "synthesize", return_value=name_wav) as synth, \
                patch.object(tts, "_synthesize_uncached",
                             side_effect=AssertionError("bank must be used")):
            data = tts.assemble(parts, "M5", "id-ID")
        synth.assert_called_once_with("Budi Santoso", "M1", 1.0, "id-ID")
        # name 400 + 3 gaps of 80 ms (640 frames each) + 3 bank clips (800).
        self.assertEqual(wav_params(data), (1, 2, 8000, 4720))
        with wave.open(io.BytesIO(data), "rb") as reader:
            samples = struct.unpack("<4720h", reader.readframes(4720))
        self.assertEqual(samples[0], 1000)
        self.assertEqual(samples[-1], 8000)

        # A tuple of parts works and legacy voice/language ids are normalized.
        with patch.object(tts, "synthesize", return_value=name_wav) as synth:
            legacy = tts.assemble(({"name": "Budi"},), "M2", "id")
        self.assertEqual(wav_params(legacy), (1, 2, 8000, 400))
        synth.assert_called_once_with("Budi", "M2", 1.0, "id-ID")
        # Default voice when omitted.
        with patch.object(tts, "synthesize", return_value=name_wav) as synth:
            tts.assemble([{"kind": "name", "text": "Ani"}])
        synth.assert_called_once_with("Ani", "M1", 1.0, "id-ID")

    def test_assemble_spells_numbers_remaining_countdown_and_inferred_kinds(
            self):
        self._isolate_bank()
        self._prefill_bank("en-US", "M2")
        self._prefill_bank("id-ID", "F1")
        forbidden = patch.object(tts, "synthesize",
                                 side_effect=AssertionError("no runtime synth"))
        with forbidden:
            # 12 clips: best_lap, countdown 15, word twenty (countdown 20),
            # word five, 3 clips for "one minute remaining", 5 clips for
            # "one point two three four" time words.
            en_parts = [
                {"phrase": "best_lap"},
                {"type": "countdown", "value": 15},
                {"countdown": 20},
                {"number": 5},
                {"remaining": 60000},
                {"time": 1234},
            ]
            en_data = tts.assemble(en_parts, "M2", "en-US")
            # 12*800 clip frames + 2 word gaps (2*240) + 4 word gaps (4*240)
            # + 5 part gaps (5*640) = 14240 frames.
            self.assertEqual(wav_params(en_data), (1, 2, 8000, 14240))
            self.assertEqual(
                wav_params(tts.assemble(
                    [{"kind": "countdown", "value": 16}], "M2", "en-US")),
                (1, 2, 8000, 800))
            self.assertEqual(
                wav_params(tts.assemble(
                    [{"kind": "remaining", "value": 5000}], "M2", "en-US")),
                (1, 2, 8000, 3 * 800 + 2 * 240))
            self.assertEqual(
                wav_params(tts.assemble(
                    [{"kind": "remaining", "value": 125000}], "M2",
                    "en-US")),
                (1, 2, 8000, 3 * 800 + 2 * 240))
            # Indonesian remaining: "sisa waktu empat puluh lima detik" = 5
            # clips, 4 word gaps.  Time words: "satu koma dua tiga empat" = 5.
            id_remaining = tts.assemble(
                [{"kind": "remaining", "value": 45000}], "F1", "id-ID")
            self.assertEqual(wav_params(id_remaining),
                             (1, 2, 8000, 5 * 800 + 4 * 240))
            id_time = tts.assemble([{"time": 1234}], "F1", "id-ID")
            self.assertEqual(wav_params(id_time),
                             (1, 2, 8000, 5 * 800 + 4 * 240))
            # Free text passes through the sanitizer at 1.0 speed.
        with patch.object(tts, "synthesize",
                          return_value=make_wav(200)) as synth:
            text_data = tts.assemble(
                [{"kind": "text", "text": "  Halo,   dunia!  "},
                 {"type": "phrase", "key": "sound_test"}], "M2", "en-US")
        synth.assert_called_once_with("Halo, dunia!", "M2", 1.0, "en-US")
        # 200 name frames + 640 part gap + 800 phrase frames.
        self.assertEqual(wav_params(text_data), (1, 2, 8000, 1640))

    def test_assemble_normalizes_mixed_clip_rates_with_gaps(self):
        self._isolate_bank()
        tts.bank_write("phrase", "lap", "id-ID", "M1",
                       make_wav(400, 16000, 700))
        tts.bank_write("phrase", "best_lap", "id-ID", "M1",
                       make_wav(800, 8000, 900))
        data = tts.assemble(
            [{"kind": "phrase", "key": "lap"},
             {"kind": "phrase", "key": "best_lap"}], "M1", "id-ID")
        # Output uses the first clip rate: 400 + 1280 gap + 1600 resampled.
        self.assertEqual(wav_params(data), (1, 2, 16000, 3280))

    def test_assemble_rejects_invalid_parts_and_limits(self):
        self._isolate_bank()
        self._prefill_bank("id-ID", "M1")
        invalid = [
            None, "nope", 42, {"kind": "phrase"},
            [None], ["nope"], [{"kind": "bogus", "value": 1}],
            [{"kind": "phrase"}], [{"kind": "phrase", "key": 12}],
            [{"kind": "phrase", "key": "missing_key"}],
            [{"kind": "countdown", "value": -1}],
            [{"kind": "countdown", "value": "abc"}],
            [{"kind": "number", "value": None}],
            [{"kind": "number", "value": True}],
            [{"kind": "number", "value": float("nan")}],
            [{"kind": "number", "value": float("inf")}],
            [{"kind": "time", "value": "bad"}],
            [{"kind": "remaining"}],
        ]
        for parts in invalid:
            with self.assertRaisesRegex(tts.TTSError,
                                        "Bagian TTS tidak valid", msg=repr(parts)):
                tts.assemble(parts, "M1", "id-ID")
        for parts in ([], [{"kind": "name", "text": "   "}],
                      [{"kind": "text", "text": ""}]):
            with self.assertRaisesRegex(tts.TTSError, "Teks TTS kosong"):
                tts.assemble(parts, "M1", "id-ID")
        too_long = [{"kind": "name", "text": "x" * 601}]
        with self.assertRaisesRegex(tts.TTSError, "Teks TTS terlalu panjang"):
            tts.assemble(too_long, "M1", "id-ID")
        too_many = [{"kind": "phrase", "key": "lap"}] * 65
        with self.assertRaisesRegex(tts.TTSError, "Teks TTS terlalu panjang"):
            tts.assemble(too_many, "M1", "id-ID")
        with self.assertRaisesRegex(tts.TTSError,
                                    "Suara Supertonic tidak ditemukan"):
            tts.assemble([{"kind": "phrase", "key": "lap"}], "M9", "id-ID")
        with self.assertRaisesRegex(tts.TTSError, "hanya mendukung bahasa"):
            tts.assemble([{"kind": "phrase", "key": "lap"}], "M1", "fr-FR")

    def test_assemble_lazily_synthesizes_missing_bank_clips_once(self):
        self._isolate_bank()
        clip = make_wav(320, 8000, 1234)
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=None), \
                patch.object(tts, "_synthesize_uncached",
                             return_value=clip) as synth:
            first = tts.assemble([{"kind": "phrase", "key": "lap"}],
                                 "F2", "id-ID")
            second = tts.assemble([{"kind": "phrase", "key": "lap"}],
                                  "F2", "id-ID")
        self.assertEqual(first, second)
        synth.assert_called_once_with("lap", "F2", 1.0, "id-ID")
        target = (tts.runtime_bank_dir("id-ID", "F2") / "phrase"
                  / "lap.wav")
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), clip)

    def test_warmup_fills_configured_bank_and_is_idempotent_per_key(self):
        self._isolate_bank()
        write_assets(tts.assets_dir())
        clip = make_wav(160, 8000, 500)
        cfg = DummyCfg(tts_voice="F2", tts_language="en-US")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts, "_load_engine",
                             return_value=object()) as load, \
                patch.object(tts, "_synthesize_uncached",
                             return_value=clip) as synth, \
                patch.dict(os.environ, {"YURLAPS_TTS_WARMUP_SYNC": ""}):
            self.assertEqual(tts.warmup_status(),
                             {"running": False, "done": False, "error": ""})
            self.assertTrue(tts.warmup(cfg, sync=True))
            self.assertEqual(tts.warmup_status(),
                             {"running": False, "done": True, "error": ""})
            load.assert_called_once()
            self.assertEqual(synth.call_count, 66)
            self.assertTrue(all(call.args[1] == "F2"
                                and call.args[2] == 1.0
                                and call.args[3] == "en-US"
                                for call in synth.call_args_list))
            self.assertTrue(tts.bank_status(cfg)["ready"])
            voice_dir = tts.runtime_bank_dir("en-US", "F2")
            self.assertEqual(len(list(voice_dir.rglob("*.wav"))), 66)

            # Same key: no work, returns False.
            self.assertFalse(tts.warmup(cfg, sync=True))
            self.assertEqual(synth.call_count, 66)
            load.assert_called_once()

            # Different language: fills that pack too.
            other_lang = DummyCfg(tts_voice="F2", tts_language="id-ID")
            self.assertTrue(tts.warmup(other_lang, sync=True))
            self.assertEqual(synth.call_count, 66 + 54)
            self.assertTrue(all(call.args[3] == "id-ID"
                                for call in synth.call_args_list[66:]))
            self.assertTrue(tts.bank_status(other_lang)["ready"])
            self.assertTrue(tts.bank_status(cfg)["ready"])

            # Different voice (same language): another pack.
            other_voice = DummyCfg(tts_voice="F1", tts_language="en-US")
            self.assertTrue(tts.warmup(other_voice, sync=True))
            self.assertEqual(synth.call_count, 66 + 54 + 66)
            self.assertEqual(
                len(list(tts.runtime_bank_dir("en-US", "F1").rglob("*.wav"))),
                66)
            self.assertTrue(tts.bank_status(other_voice)["ready"])

        tts._reset_runtime_for_tests()
        self.assertEqual(tts.warmup_status(),
                         {"running": False, "done": False, "error": ""})

    def test_warmup_reports_unavailable_errors_and_retries(self):
        self._isolate_bank()
        cfg = DummyCfg(tts_voice="M2", tts_language="id-ID")
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            self.assertFalse(tts.warmup(cfg, sync=True))
            self.assertEqual(tts.warmup_status(), {
                "running": False, "done": False,
                "error": "Mesin Supertonic belum terpasang"})
            # Still unavailable: repeated calls do not clear the error.
            self.assertFalse(tts.warmup(cfg, sync=True))
            self.assertEqual(tts.warmup_status()["error"],
                             "Mesin Supertonic belum terpasang")

        write_assets(tts.assets_dir())
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts, "_load_engine",
                             side_effect=tts.TTSError("engine boom")):
            self.assertTrue(tts.warmup(cfg, sync=True))
            self.assertEqual(tts.warmup_status(), {
                "running": False, "done": False, "error": "engine boom"})
            # Failures are not marked done, so a retry is allowed.
            self.assertTrue(tts.warmup(cfg, sync=True))
            self.assertEqual(tts.warmup_status()["error"], "engine boom")

        # After the failure clears, retry succeeds.
        clip = make_wav(120)
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts, "_load_engine", return_value=object()), \
                patch.object(tts, "_synthesize_uncached",
                             return_value=clip), \
                patch.dict(os.environ, {"YURLAPS_TTS_WARMUP_SYNC": "1"}):
            self.assertEqual(tts.warmup_status()["error"], "engine boom")
            # YURLAPS_TTS_WARMUP_SYNC=1 runs inline without sync=True.
            self.assertTrue(tts.warmup(cfg))
            self.assertEqual(tts.warmup_status(),
                             {"running": False, "done": True, "error": ""})
            self.assertFalse(any(thread.name == "tts-warmup"
                                 for thread in threading.enumerate()))

    def test_warmup_runs_in_background_thread_without_blocking(self):
        self._isolate_bank()
        write_assets(tts.assets_dir())
        gate = threading.Event()
        entered = threading.Event()

        def fake_load():
            entered.set()
            gate.wait(3.0)
            return object()

        cfg = DummyCfg(tts_voice="M1", tts_language="id-ID")
        with patch.object(tts.importlib.util, "find_spec",
                          return_value=object()), \
                patch.object(tts, "_load_engine", side_effect=fake_load), \
                patch.object(tts, "_synthesize_uncached",
                             return_value=make_wav(100)), \
                patch.dict(os.environ, {"YURLAPS_TTS_WARMUP_SYNC": ""}):
            started = time.monotonic()
            self.assertTrue(tts.warmup(cfg))
            self.assertLess(time.monotonic() - started, 0.5)
            self.assertTrue(entered.wait(2.0))
            self.assertTrue(tts.warmup_status()["running"])
            self.assertFalse(tts.warmup_status()["done"])
            self.assertTrue(any(thread.name == "tts-warmup"
                                for thread in threading.enumerate()))
            # A second request while running is ignored.
            self.assertFalse(tts.warmup(cfg))
            gate.set()
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if tts.warmup_status()["done"]:
                    break
                time.sleep(0.01)
            self.assertEqual(tts.warmup_status(),
                             {"running": False, "done": True, "error": ""})
            self.assertTrue(tts.bank_status(cfg)["ready"])
            self.assertFalse(tts.warmup(cfg))

        tts._reset_runtime_for_tests()
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            self.assertEqual(tts.warmup_status(),
                             {"running": False, "done": False, "error": ""})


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
        self._write_raw({"tts_voice": "F2", "tts_language": "en"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "F2")
        self.assertEqual(cfg.tts_language, "en-US")
        saved = self._saved()
        self.assertEqual(saved["tts_voice"], "F2")
        self.assertEqual(saved["tts_language"], "en-US")

        self._write_raw({"tts_voice": "M2", "tts_language": "en-US"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "M2")
        self.assertEqual(cfg.tts_language, "en-US")

        self._write_raw({"tts_voice": "F1", "tts_language": "id_ID"})
        cfg = Config.load()
        self.assertEqual(cfg.tts_voice, "F1")
        self.assertEqual(cfg.tts_language, "id-ID")
        self.assertEqual(self._saved()["tts_language"], "id-ID")

        # Retired ten-voice ids are migrated and persisted once.
        for old, new in (("F3", "F1"), ("F4", "F1"), ("F5", "F1"),
                         ("M3", "M1"), ("M4", "M1"), ("M5", "M1")):
            self._write_raw({"tts_voice": old, "tts_language": "id-ID"})
            cfg = Config.load()
            self.assertEqual(cfg.tts_voice, new, old)
            self.assertEqual(self._saved()["tts_voice"], new, old)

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
        self.cfg.tts_voice = "F2"
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, data = self.get("/api/tts/status")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["language"], "id-ID")
        self.assertFalse(data["runtime"]["available"])
        self.assertEqual(data["runtime"]["detail"],
                         "Mesin Supertonic belum terpasang")
        self.assertEqual(data["selected"], "F2")
        self.assertEqual(data["default_voice"], "M1")
        self.assertEqual([voice["id"] for voice in data["voices"]],
                         ["F1", "F2", "M1", "M2"])
        self.assertTrue(all(set(voice) == {"id", "name", "gender", "default"}
                            for voice in data["voices"]))
        self.assertNotIn("languages", data)
        self.assertNotIn("voice_map", data)
        self.assertEqual(data["bank_version"], tts.bank_version())
        self.assertEqual(data["bank"]["version"], tts.bank_version())
        self.assertEqual(data["bank"]["language"], "id-ID")
        self.assertEqual(data["bank"]["voice"], "F2")
        self.assertEqual(data["bank"]["total"],
                         len(tts.static_bank_clips("id-ID")))
        self.assertFalse(data["bank"]["ready"])
        self.assertFalse(data["bank_ready"])
        self.assertIn("engine_loaded", data)
        self.assertIn("engine_loaded", data["runtime"])

        # Retired ids in the config are reported as their migrated voice.
        self.cfg.tts_voice = "M5"
        with patch.object(tts.importlib.util, "find_spec", return_value=None):
            status, legacy = self.get("/api/tts/status")
        self.assertEqual(status, 200, legacy)
        self.assertEqual(legacy["selected"], "M1")

        status, missing = self.get("/api/tts/voices")
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"], "Tidak ditemukan")

        self.cfg.tts_voice = "F2"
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
        # /api/tts/synthesize always renders at 1.0; tts_rate is playback-only.
        self.assertEqual(synth.call_args.args,
                         ("Hello world", "M2", 1.0, "en-US"))

        self.cfg.tts_language = "en-US"
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Default locale"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Default locale", "F2", 1.0, "en-US"))

        self.cfg.tts_language = "id-ID"
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Alias", "language": "id"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Alias", "F2", 1.0, "id-ID"))

        # Any requested/saved speed is ignored for synthesis (render at 1.0).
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
        self.cfg.tts_voice = "M5"  # legacy id migrates to M1
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            status, _, body = self.post_raw(
                "/api/tts/synthesize",
                json.dumps({"text": "Legacy voice"}).encode())
        self.assertEqual(status, 200, body)
        self.assertEqual(synth.call_args.args,
                         ("Legacy voice", "M1", 1.0, "id-ID"))
        self.cfg.tts_voice = "F2"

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
        status, saved = self.post("/api/settings", {"tts_voice": "F2"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice, "F2")
        # Retired ids are accepted and stored as their migrated voice.
        status, saved = self.post("/api/settings", {"tts_voice": "F3"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice, "F1")
        status, saved = self.post("/api/settings", {"tts_voice": "M5"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice, "M1")
        status, saved = self.post("/api/settings", {"tts_voice": "F2"})
        self.assertEqual(status, 200, saved)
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
        self.assertEqual(Config.load().tts_voice, "F2")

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
        self.assertEqual(Config.load().tts_voice, "F2")
        saved = json.loads(Config.path().read_text(encoding="utf-8"))
        self.assertNotIn("tts_voice_map", saved)

    def test_sound_settings_payload_exposes_supertonic_voice_without_map(self):
        self.cfg.tts_voice = "F2"
        self.cfg.tts_language = "en-US"
        status, data = self.get("/api/sound/settings")
        self.assertEqual(status, 200, data)
        settings = data["settings"]
        self.assertEqual(settings["tts_voice"], "F2")
        self.assertEqual(settings["tts_language"], "en-US")
        self.assertEqual(settings["tts_rate"], 1.0)
        self.assertNotIn("tts_voice_map", settings)

    def _isolate_bank(self) -> Path:
        bundled = Path(self.temp.name) / "bundled"
        patcher = patch.object(tts, "_bundled_assets_candidates",
                               return_value=[bundled])
        patcher.start()
        self.addCleanup(patcher.stop)
        return bundled

    def test_assemble_endpoint_returns_bank_wav_at_normal_speed(self):
        self._isolate_bank()
        self.cfg.tts_voice = "F2"
        first = make_wav(400, 8000, 1000)
        second = make_wav(400, 8000, -1000)
        tts.bank_write("phrase", "lap", "id-ID", "F2", first)
        tts.bank_write("phrase", "best_lap", "id-ID", "F2", second)
        payload = {
            "parts": [{"kind": "phrase", "key": "lap"},
                      {"type": "phrase", "key": "best_lap"}],
            "language": "id-ID", "voice": "F2", "rate": 0.7,
        }
        with patch.object(tts, "_synthesize_uncached",
                          side_effect=AssertionError("bank must be used")):
            status, ctype, body = self.post_raw(
                "/api/tts/assemble", json.dumps(payload).encode())
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(ctype, "audio/wav")
        # 400 + 80 ms gap (640) + 400 = 1440 frames at 8000 Hz; rate ignored.
        self.assertEqual(wav_params(body), (1, 2, 8000, 1440))
        with wave.open(io.BytesIO(body), "rb") as reader:
            samples = struct.unpack("<1440h", reader.readframes(1440))
        self.assertEqual(samples[0], 1000)
        self.assertEqual(samples[-1], -1000)
        self.assertEqual(samples[400:1040], (0,) * 640)

        # Language, voice, and rate default to the configured values; legacy
        # voice ids migrate to the surviving catalog.
        tts.bank_write("phrase", "lap", "id-ID", "M1", first)
        self.cfg.tts_rate = 0.7
        with patch.object(tts, "_synthesize_uncached",
                          side_effect=AssertionError("bank must be used")):
            status, ctype, legacy = self.post_raw(
                "/api/tts/assemble",
                json.dumps({"parts": [{"kind": "phrase", "key": "lap"}],
                            "voice": "M5"}).encode())
        self.assertEqual(status, 200, legacy[:200])
        self.assertEqual(wav_params(legacy), (1, 2, 8000, 400))

    def test_assemble_endpoint_synthesizes_names_at_1_0_and_maps_errors(self):
        self._isolate_bank()
        self.cfg.tts_voice = "F2"
        self.cfg.tts_language = "en-US"
        name_wav = make_wav(240, 8000, 500)
        with patch.object(tts, "synthesize", return_value=name_wav) as synth:
            status, ctype, body = self.post_raw(
                "/api/tts/assemble",
                json.dumps({"parts": [{"kind": "name", "text": "Budi"}],
                            "rate": 0.7}).encode())
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(ctype, "audio/wav")
        self.assertEqual(wav_params(body), (1, 2, 8000, 240))
        synth.assert_called_once_with("Budi", "F2", 1.0, "en-US")

        cases = [
            ({"parts": "bad"}, 400, "Bagian TTS tidak valid"),
            ({"parts": []}, 400, "Teks TTS kosong"),
            ({"parts": [{"kind": "phrase", "key": "nope"}]}, 400,
             "Bagian TTS tidak valid"),
            ({"parts": [{"kind": "name", "text": "x" * 601}]}, 400,
             "Teks TTS terlalu panjang"),
            ({"parts": [{"kind": "phrase", "key": "lap"}],
              "voice": "missing"}, 400, "Suara Supertonic tidak ditemukan"),
            ({"parts": [{"kind": "phrase", "key": "lap"}],
              "language": "fr-FR"}, 400,
             "Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan "
             "Inggris (en-US)"),
        ]
        for payload, code, message in cases:
            status, _, raw = self.post_raw(
                "/api/tts/assemble", json.dumps(payload).encode())
            self.assertEqual(status, code, payload)
            self.assertEqual(json.loads(raw)["error"], message, payload)

        for message in ("Mesin Supertonic belum terpasang",
                        "Supertonic gagal membuat suara: boom",
                        "Supertonic tidak menghasilkan audio WAV yang valid"):
            with patch.object(tts, "assemble_for_language",
                              side_effect=tts.TTSError(message)):
                status, _, raw = self.post_raw(
                    "/api/tts/assemble",
                    json.dumps({"parts": [{"kind": "phrase",
                                           "key": "lap"}]}).encode())
            self.assertEqual(status, 503, message)
            self.assertEqual(json.loads(raw)["error"], message)
        with patch.object(tts, "assemble_for_language",
                          side_effect=tts.TTSError(
                              "Suara Supertonic tidak ditemukan")):
            status, _, raw = self.post_raw(
                "/api/tts/assemble",
                json.dumps({"parts": [{"kind": "phrase",
                                       "key": "lap"}]}).encode())
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["error"],
                         "Suara Supertonic tidak ditemukan")


if __name__ == "__main__":
    unittest.main()
