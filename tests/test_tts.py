"""Local Piper TTS runtime, voice catalog, settings, and HTTP endpoints."""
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
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import tts
from app.club import ClubStore
from app.config import Config
from app.engine import Engine
from app.webapp import AppContext, EventBus, make_handler

WAV_OK = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVEfmt " + b"\x00" * 40
MODEL_OK = b"ONNX" + b"\x00" * 2047


def voice_config(code: str = "en_US", sample_rate: int = 22050) -> dict:
    return {"audio": {"sample_rate": sample_rate},
            "language": {"code": code, "family": code.split("_")[0]}}


def write_voice(folder: Path, filename: str, config: dict | None = None,
                model_bytes: bytes = MODEL_OK) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / filename
    model.write_bytes(model_bytes)
    default = voice_config("id_ID" if filename.lower().startswith("id") else "en_US")
    (folder / (filename + ".json")).write_text(
        json.dumps(config or default), encoding="utf-8")
    return model


class DummyCfg:
    def __init__(self, **values):
        self.tts_voice = ""
        self.tts_voice_map: dict[str, str] = {}
        self.tts_rate = 1.0
        self.tts_language = "id-ID"
        self.ui_language = "id"
        self.saved = 0
        for key, value in values.items():
            setattr(self, key, value)

    def save(self):
        self.saved += 1


class TTSCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(root / "data"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
            "YURLAPS_TTS_CACHE": str(root / "cache"),
        })
        env.start()
        self.addCleanup(env.stop)
        self._saved_runtime = tts._RUNTIME_CACHE
        tts._RUNTIME_CACHE = None
        tts._LOADED_VOICES.clear()
        self.addCleanup(self._reset_runtime)

    def _reset_runtime(self):
        tts._RUNTIME_CACHE = self._saved_runtime
        tts._LOADED_VOICES.clear()

    def test_parse_and_normalize_language(self):
        self.assertEqual(tts.parse_tts_language("id-ID"), "id-ID")
        self.assertEqual(tts.parse_tts_language("id"), "id-ID")
        self.assertEqual(tts.parse_tts_language("id_ID"), "id-ID")
        self.assertEqual(tts.parse_tts_language("en-US"), "en-US")
        self.assertEqual(tts.parse_tts_language("EN_us"), "en-US")
        with self.assertRaisesRegex(tts.TTSError, "harus Indonesia"):
            tts.parse_tts_language("fr-FR")
        self.assertEqual(tts.normalize_tts_language("fr-FR"), "id-ID")
        self.assertEqual(tts.normalize_tts_language("en-GB"), "en-US")

    def test_validate_voice_config_detects_locale_and_rejects_mismatch(self):
        meta = tts.validate_voice_config(voice_config("en_US"), "en_US-amy.onnx")
        self.assertEqual(meta["language"], "en-US")
        self.assertEqual(meta["sample_rate"], 22050)
        legacy = {"audio": {"sample_rate": 16000}, "espeak": {"voice": "id"}}
        meta = tts.validate_voice_config(legacy, "id_ID-sample.onnx")
        self.assertEqual(meta["language"], "id-ID")
        self.assertEqual(meta["locale"], "id")
        with self.assertRaisesRegex(tts.TTSError, "tidak cocok"):
            tts.validate_voice_config(voice_config("en_US"), "id_ID-sample.onnx")
        with self.assertRaisesRegex(tts.TTSError, "sample_rate"):
            tts.validate_voice_config({"language": {"code": "en_US"}},
                                      "en_US-sample.onnx")
        with self.assertRaisesRegex(tts.TTSError, "sample_rate"):
            tts.validate_voice_config(voice_config("en_US", 10),
                                      "en_US-sample.onnx")
        with self.assertRaisesRegex(tts.TTSError, "berbahasa Indonesia"):
            tts.validate_voice_config({"audio": {"sample_rate": 22050}},
                                      "voice.onnx")
        with self.assertRaisesRegex(tts.TTSError, "objek JSON"):
            tts.validate_voice_config([], "en_US-sample.onnx")

    def test_scan_voices_skips_invalid_and_get_voice_blocks_traversal(self):
        folder = tts.voices_dir()
        write_voice(folder, "id_ID-rudi.onnx")
        write_voice(folder, "en_US-amy.onnx")
        write_voice(folder, "en_US-broken.onnx",
                    config={"audio": {"sample_rate": 22050},
                            "language": {"code": "id_ID"}})
        (folder / "id_ID-noconfig.onnx").write_bytes(MODEL_OK)
        voices = tts.scan_voices()
        self.assertEqual([v["id"] for v in voices],
                         ["en_US-amy.onnx", "id_ID-rudi.onnx"])
        self.assertEqual(voices[0]["language"], "en-US")
        self.assertEqual(voices[0]["language_name"], "English")
        self.assertEqual(voices[1]["language_name"], "Indonesia")
        self.assertEqual(tts.get_voice("en_US-amy.onnx")["name"], "en_US-amy")
        with self.assertRaisesRegex(tts.TTSError, "tidak ditemukan"):
            tts.get_voice("missing.onnx")
        with self.assertRaisesRegex(tts.TTSError, "tidak valid"):
            tts.get_voice("../en_US-amy.onnx")
        with self.assertRaisesRegex(tts.TTSError, "tidak valid"):
            tts.get_voice("/etc/passwd")

    def test_bundled_default_voices_are_present_and_valid(self):
        folder = tts.bundled_voices_dir()
        self.assertTrue(folder.is_dir(), folder)
        for language in tts.SUPPORTED_LANGUAGES:
            voice_id = tts.DEFAULT_VOICES[language]
            meta = tts.get_voice(voice_id, folder)
            self.assertEqual(meta["language"], language)
            self.assertEqual(meta["sample_rate"], 22050)
            self.assertGreater(meta["size"], 1024 * 1024)

    def test_ensure_bundled_voices_copies_missing_without_overwrite(self):
        source = Path(self.temp.name) / "bundled"
        write_voice(source, tts.DEFAULT_VOICES["id-ID"])
        write_voice(source, tts.DEFAULT_VOICES["en-US"])
        with patch.dict(os.environ, {"YURLAPS_TTS_BUNDLED": str(source)}):
            self.assertEqual(tts.bundled_voices_dir(), source)
            copied = tts.ensure_bundled_voices()
        self.assertEqual(sorted(copied), sorted([
            tts.DEFAULT_VOICES["id-ID"], tts.DEFAULT_VOICES["id-ID"] + ".json",
            tts.DEFAULT_VOICES["en-US"], tts.DEFAULT_VOICES["en-US"] + ".json",
        ]))
        ids = [voice["id"] for voice in tts.scan_voices()]
        self.assertEqual(ids, [tts.DEFAULT_VOICES["en-US"],
                               tts.DEFAULT_VOICES["id-ID"]])
        self.assertEqual(tts.effective_selection(DummyCfg()),
                         {"id-ID": tts.DEFAULT_VOICES["id-ID"],
                          "en-US": tts.DEFAULT_VOICES["en-US"]})

        target = tts.voices_dir() / tts.DEFAULT_VOICES["id-ID"]
        target.write_bytes(MODEL_OK + b"custom")
        config = tts.voices_dir() / (tts.DEFAULT_VOICES["en-US"] + ".json")
        config.unlink()
        with patch.dict(os.environ, {"YURLAPS_TTS_BUNDLED": str(source)}):
            copied = tts.ensure_bundled_voices()
        self.assertEqual(copied, [tts.DEFAULT_VOICES["en-US"] + ".json"])
        self.assertEqual(target.read_bytes(), MODEL_OK + b"custom")
        self.assertTrue(config.is_file())

        with patch.dict(os.environ, {"YURLAPS_TTS_BUNDLED": str(source)}):
            self.assertEqual(tts.ensure_bundled_voices(), [])
        missing = Path(self.temp.name) / "no-such-bundled"
        with patch.dict(os.environ, {"YURLAPS_TTS_BUNDLED": str(missing)}):
            self.assertEqual(tts.ensure_bundled_voices(), [])

    def test_upload_staging_install_conflict_replace_and_cancel(self):
        upload_id = tts.begin_upload()
        model_name = "en_US-demo.onnx"
        config_name = model_name + ".json"
        config_bytes = json.dumps(voice_config("en_US")).encode("utf-8")
        saved = tts.save_upload_part(upload_id, "model", model_name, MODEL_OK)
        self.assertEqual(saved["name"], model_name)
        saved = tts.save_upload_part(upload_id, "config", config_name, config_bytes)
        self.assertEqual(saved["kind"], "config")
        voice = tts.finish_upload(upload_id)
        self.assertEqual(voice["id"], model_name)
        self.assertEqual(voice["language"], "en-US")
        self.assertEqual(voice["config_file"], config_name)
        target = tts.voices_dir() / model_name
        self.assertEqual(target.read_bytes(), MODEL_OK)
        self.assertTrue((tts.voices_dir() / config_name).is_file())
        self.assertFalse((tts._staging_root() / upload_id).exists())

        second = tts.begin_upload()
        tts.save_upload_part(second, "model", model_name, MODEL_OK)
        tts.save_upload_part(second, "config", config_name, config_bytes)
        with self.assertRaises(tts.VoiceConflictError):
            tts.finish_upload(second)
        self.assertTrue((tts._staging_root() / second).is_dir())
        replaced = tts.finish_upload(second, replace=True)
        self.assertEqual(replaced["id"], model_name)

        cancel_id = tts.begin_upload()
        tts.save_upload_part(cancel_id, "model", model_name, MODEL_OK)
        tts._discard_upload(cancel_id)
        self.assertFalse((tts._staging_root() / cancel_id).exists())
        with self.assertRaisesRegex(tts.TTSError, "tidak ditemukan"):
            tts.save_upload_part(cancel_id, "model", model_name, MODEL_OK)
        with self.assertRaisesRegex(tts.TTSError, "tidak ditemukan"):
            tts.finish_upload("0" * 32)

    def test_upload_part_validation_and_mismatched_names(self):
        upload_id = tts.begin_upload()
        with self.assertRaisesRegex(tts.TTSError, "Jenis file"):
            tts.save_upload_part(upload_id, "other", "x.onnx", MODEL_OK)
        with self.assertRaisesRegex(tts.TTSError, "ekstensi .onnx"):
            tts.save_upload_part(upload_id, "model", "x.bin", MODEL_OK)
        with self.assertRaisesRegex(tts.TTSError, "tidak valid"):
            tts.save_upload_part(upload_id, "model", "en_US-x.onnx", b"x" * 100)
        with self.assertRaisesRegex(tts.TTSError, "tidak valid"):
            tts.save_upload_part(upload_id, "model", "en_US-x.onnx",
                                 b"<html>" + b"x" * 2000)
        with self.assertRaisesRegex(tts.TTSError, "ekstensi .onnx.json"):
            tts.save_upload_part(upload_id, "config", "en_US-x.json", b"{}")
        with self.assertRaisesRegex(tts.TTSError, "Nama file"):
            tts.save_upload_part(upload_id, "model", "..", MODEL_OK)
        with self.assertRaisesRegex(tts.TTSError, "ID unggahan"):
            tts.save_upload_part("not-an-id", "model", "en_US-x.onnx", MODEL_OK)

        tts.save_upload_part(upload_id, "model", "en_US-a.onnx", MODEL_OK)
        tts.save_upload_part(upload_id, "config", "en_US-b.onnx.json",
                             json.dumps(voice_config("en_US")).encode())
        with self.assertRaisesRegex(tts.TTSError, "harus sama"):
            tts.finish_upload(upload_id)

        missing = tts.begin_upload()
        tts.save_upload_part(missing, "model", "en_US-a.onnx", MODEL_OK)
        with self.assertRaisesRegex(tts.TTSError, "Unggah file"):
            tts.finish_upload(missing)

        bad_json = tts.begin_upload()
        tts.save_upload_part(bad_json, "model", "en_US-a.onnx", MODEL_OK)
        tts.save_upload_part(bad_json, "config", "en_US-a.onnx.json", b"not json")
        with self.assertRaisesRegex(tts.TTSError, "bukan JSON"):
            tts.finish_upload(bad_json)

        mismatch = tts.begin_upload()
        tts.save_upload_part(mismatch, "model", "en_US-a.onnx", MODEL_OK)
        tts.save_upload_part(mismatch, "config", "en_US-a.onnx.json",
                             json.dumps(voice_config("id_ID")).encode())
        with self.assertRaisesRegex(tts.TTSError, "tidak cocok"):
            tts.finish_upload(mismatch)

    def test_selection_is_kept_separately_per_tts_language(self):
        folder = tts.voices_dir()
        write_voice(folder, "id_ID-rudi.onnx")
        write_voice(folder, "id_ID-siti.onnx")
        write_voice(folder, "en_US-amy.onnx")
        cfg = DummyCfg(tts_voice_map={"en-US": "en_US-amy.onnx",
                                      "id-ID": "id_ID-siti.onnx"})
        self.assertEqual(tts.selected_voice_for(cfg, "en-US")["id"],
                         "en_US-amy.onnx")
        self.assertEqual(tts.selected_voice_for(cfg, "id-ID")["id"],
                         "id_ID-siti.onnx")
        self.assertEqual(tts.effective_selection(cfg),
                         {"id-ID": "id_ID-siti.onnx",
                          "en-US": "en_US-amy.onnx"})
        self.assertEqual(tts.configured_voice_map(cfg),
                         {"id-ID": "id_ID-siti.onnx",
                          "en-US": "en_US-amy.onnx"})

        fallback = DummyCfg(tts_voice_map={"id-ID": "missing.onnx"})
        self.assertEqual(tts.selected_voice_for(fallback, "id-ID")["id"],
                         "id_ID-rudi.onnx")
        self.assertEqual(tts.selected_voice_for(fallback, "en-US")["id"],
                         "en_US-amy.onnx")

        legacy = DummyCfg(tts_voice="en_US-amy.onnx")
        self.assertEqual(tts.selected_voice_for(legacy, "en-US")["id"],
                         "en_US-amy.onnx")
        self.assertEqual(tts.selected_voice_for(legacy, "id-ID")["id"],
                         "id_ID-rudi.onnx",
                         "legacy en-US voice must not be used for Indonesian")
        legacy_id = DummyCfg(tts_voice="id_ID-siti.onnx")
        self.assertEqual(tts.selected_voice_for(legacy_id, "id-ID")["id"],
                         "id_ID-siti.onnx")
        self.assertEqual(tts.selected_voice_for(legacy_id, "en-US")["id"],
                         "en_US-amy.onnx",
                         "legacy id-ID voice must not be used for English")

        loose = DummyCfg(tts_voice_map={"en_us": "en_US-amy.onnx",
                                        "id_ID": "id_ID-rudi.onnx",
                                        "fr-FR": "ignored.onnx"})
        self.assertEqual(tts.configured_voice_map(loose),
                         {"id-ID": "id_ID-rudi.onnx",
                          "en-US": "en_US-amy.onnx"})

    def test_unset_selection_prefers_bundled_default_voice(self):
        folder = tts.voices_dir()
        write_voice(folder, "en_US-aaa.onnx")
        write_voice(folder, "id_ID-aaa.onnx")
        write_voice(folder, tts.DEFAULT_VOICES["en-US"])
        write_voice(folder, tts.DEFAULT_VOICES["id-ID"])
        cfg = DummyCfg()
        self.assertEqual(tts.selected_voice_for(cfg, "id-ID")["id"],
                         tts.DEFAULT_VOICES["id-ID"])
        self.assertEqual(tts.selected_voice_for(cfg, "en-US")["id"],
                         tts.DEFAULT_VOICES["en-US"])
        explicit = DummyCfg(tts_voice_map={"id-ID": "id_ID-aaa.onnx",
                                           "en-US": "en_US-aaa.onnx"})
        self.assertEqual(tts.selected_voice_for(explicit, "id-ID")["id"],
                         "id_ID-aaa.onnx")
        self.assertEqual(tts.selected_voice_for(explicit, "en-US")["id"],
                         "en_US-aaa.onnx")

    def test_delete_voice_cleans_files_cache_and_config_map(self):
        folder = tts.voices_dir()
        write_voice(folder, "en_US-amy.onnx")
        write_voice(folder, "id_ID-rudi.onnx")
        cfg = DummyCfg(tts_voice="en_US-amy.onnx",
                       tts_voice_map={"en-US": "en_US-amy.onnx",
                                      "id-ID": "id_ID-rudi.onnx"})
        with patch.object(tts, "_synthesize_uncached", return_value=WAV_OK):
            tts.synthesize("hello", "en_US-amy.onnx")
        cache_files = list(tts.cache_dir().glob("*.wav"))
        self.assertEqual(len(cache_files), 1)
        deleted = tts.delete_voice("en_US-amy.onnx", cfg)
        self.assertEqual(deleted["id"], "en_US-amy.onnx")
        self.assertFalse((folder / "en_US-amy.onnx").exists())
        self.assertFalse((folder / "en_US-amy.onnx.json").exists())
        self.assertFalse(cache_files[0].exists())
        self.assertEqual(cfg.tts_voice, "")
        self.assertEqual(cfg.tts_voice_map, {"id-ID": "id_ID-rudi.onnx"})
        self.assertEqual(cfg.saved, 1)
        self.assertEqual(tts.selected_voice_for(cfg, "en-US"), None)
        self.assertEqual(tts.selected_voice_for(cfg, "id-ID")["id"],
                         "id_ID-rudi.onnx")
        with self.assertRaisesRegex(tts.TTSError, "tidak ditemukan"):
            tts.delete_voice("en_US-amy.onnx", cfg)

    def test_runtime_info_detects_python_module_cli_or_missing(self):
        with patch.object(tts.importlib.util, "find_spec",
                          side_effect=lambda name: object()
                          if name == "piper_tts" else None), \
                patch.object(tts, "_piper_cli", return_value=None):
            info = tts.runtime_info(refresh=True)
        self.assertTrue(info["available"])
        self.assertEqual(info["engine"], "python:piper_tts")
        self.assertEqual(info["python_module"], "piper_tts")
        self.assertFalse(info["cli"])

        tts._RUNTIME_CACHE = None
        with patch.object(tts.importlib.util, "find_spec", return_value=None), \
                patch.object(tts, "_piper_cli", return_value=["/usr/bin/piper"]):
            info = tts.runtime_info(refresh=True)
        self.assertTrue(info["available"])
        self.assertEqual(info["engine"], "cli:piper")
        self.assertTrue(info["cli"])

        tts._RUNTIME_CACHE = None
        with patch.object(tts.importlib.util, "find_spec", return_value=None), \
                patch.object(tts, "_piper_cli", return_value=None):
            info = tts.runtime_info(refresh=True)
        self.assertFalse(info["available"])
        self.assertEqual(info["detail"], "Mesin Piper belum terpasang")

    def test_python_piper_api_synthesizes_wav_and_caches_loaded_voice(self):
        model = write_voice(tts.voices_dir(), "en_US-amy.onnx")
        loaded = []
        calls = []

        class FakeConfig:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        class FakeVoice:
            @classmethod
            def load(cls, path):
                loaded.append(path)
                return cls()

            def synthesize_wav(self, text, wav_file, syn_config=None):
                calls.append((text, syn_config.kwargs if syn_config else None))
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(22050)
                wav_file.writeframes(b"\x00\x00" * 40)

        with patch.object(tts, "_python_voice_api",
                          return_value=("piper_tts", FakeVoice, FakeConfig)):
            data = tts._synthesize_with_python("hello", model, 0.8)
            again = tts._synthesize_with_python("again", model, 1.25)
        self.assertTrue(data.startswith(b"RIFF"))
        self.assertTrue(again.startswith(b"RIFF"))
        self.assertEqual(len(data), len(again))
        self.assertEqual(len(loaded), 1, "model should stay cached in memory")
        self.assertEqual(calls, [("hello", {"length_scale": 0.8}),
                                 ("again", {"length_scale": 1.25})])

    def test_synthesize_cache_clamps_rate_and_reports_bad_input(self):
        write_voice(tts.voices_dir(), "en_US-amy.onnx")
        with patch.object(tts, "_synthesize_uncached",
                          return_value=WAV_OK) as synth:
            data = tts.synthesize("  Halo   dunia  ", "en_US-amy.onnx", 5.0)
            self.assertEqual(data, WAV_OK)
            again = tts.synthesize("Halo dunia", "en_US-amy.onnx", 5.0)
            self.assertEqual(again, WAV_OK)
            self.assertEqual(synth.call_count, 1, "normalized text hits cache")
            first_args = synth.call_args.args
            self.assertEqual(first_args[0], "Halo dunia")
            self.assertEqual(Path(first_args[1]).resolve(),
                             (tts.voices_dir() / "en_US-amy.onnx").resolve())
            self.assertEqual(first_args[2], 0.5)
            tts.synthesize("Halo dunia", "en_US-amy.onnx", 0.1)
            self.assertEqual(synth.call_count, 2)
            self.assertEqual(synth.call_args.args[2], 2.0)
            files = list(tts.cache_dir().glob("*.wav"))
            self.assertEqual(len(files), 2)
        with patch.object(tts, "_synthesize_uncached", return_value=b"not-a-wav"):
            with self.assertRaisesRegex(tts.TTSError, "WAV yang valid"):
                tts.synthesize("broken", "en_US-amy.onnx", 1.0)
        with self.assertRaisesRegex(tts.TTSError, "kosong"):
            tts.synthesize("   ", "en_US-amy.onnx", 1.0)
        with self.assertRaisesRegex(tts.TTSError, "terlalu panjang"):
            tts.synthesize("x" * (tts.MAX_TTS_TEXT_LENGTH + 1),
                           "en_US-amy.onnx", 1.0)
        with self.assertRaisesRegex(tts.TTSError, "tidak ditemukan"):
            tts.synthesize("hello", "missing.onnx", 1.0)

    def test_synthesize_for_language_enforces_runtime_locale_and_selection(self):
        folder = tts.voices_dir()
        write_voice(folder, "en_US-amy.onnx")
        write_voice(folder, "id_ID-rudi.onnx")
        cfg = DummyCfg(tts_rate=1.5,
                       tts_voice_map={"en-US": "en_US-amy.onnx",
                                      "id-ID": "id_ID-rudi.onnx"})
        with patch.object(tts, "runtime_info",
                          return_value={"available": True}), \
                patch.object(tts, "_synthesize_uncached",
                             return_value=WAV_OK) as synth:
            data, voice = tts.synthesize_for_language("hello", cfg, "en-US")
            self.assertEqual(data, WAV_OK)
            self.assertEqual(voice["id"], "en_US-amy.onnx")
            self.assertEqual(synth.call_args.args[2], round(1 / 1.5, 3))
            _, voice = tts.synthesize_for_language(
                "halo", cfg, "id-ID", "id_ID-rudi.onnx")
            self.assertEqual(voice["id"], "id_ID-rudi.onnx")
            with self.assertRaisesRegex(tts.TTSError, "tidak cocok"):
                tts.synthesize_for_language("hello", cfg, "en-US",
                                            "id_ID-rudi.onnx")
        with patch.object(tts, "runtime_info",
                          return_value={"available": False}):
            with self.assertRaisesRegex(tts.TTSError, "belum terpasang"):
                tts.synthesize_for_language("hello", cfg, "en-US")
        missing_cfg = DummyCfg()
        for item in folder.glob("en_US-amy.onnx*"):
            item.unlink()
        with patch.object(tts, "runtime_info",
                          return_value={"available": True}), \
                patch.object(tts, "_synthesize_uncached", return_value=WAV_OK):
            with self.assertRaisesRegex(tts.TTSError, "belum dipasang"):
                tts.synthesize_for_language("hello", missing_cfg, "en-US")
        with self.assertRaisesRegex(tts.TTSError, "harus Indonesia"):
            tts.synthesize_for_language("hello", cfg, "fr-FR")


class TTSApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        env = patch.dict(os.environ, {
            "YURLAPS_DATA": str(root / "data"),
            "YURLAPS_TTS_DIR": str(root / "tts"),
            "YURLAPS_TTS_CACHE": str(root / "cache"),
        })
        env.start()
        self.addCleanup(env.stop)
        self._saved_runtime = tts._RUNTIME_CACHE
        tts._RUNTIME_CACHE = None
        tts._LOADED_VOICES.clear()
        self.addCleanup(self._reset_runtime)
        self.store = ClubStore(root / "club.sqlite3")
        self.addCleanup(self.store.close)
        self.engine = Engine(Config())
        self.cfg = self.engine.cfg
        self.ctx = AppContext(self.cfg, self.engine, None, EventBus())
        self.ctx._club = self.store
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.ctx))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _reset_runtime(self):
        tts._RUNTIME_CACHE = self._saved_runtime
        tts._LOADED_VOICES.clear()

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

    def post_raw(self, path, data: bytes):
        request = Request(self._url(path), data=data, method="POST",
                          headers={"Content-Type": "application/octet-stream"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def post_json_raw(self, path, body=None):
        data = json.dumps(body or {}).encode()
        request = Request(self._url(path), data=data, method="POST",
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                return (response.status,
                        response.headers.get("Content-Type", ""),
                        response.read())
        except HTTPError as error:
            return (error.code, error.headers.get("Content-Type", ""),
                    error.read())

    def upload_voice(self, filename: str, code: str) -> str | None:
        status, started = self.post("/api/tts/voices/upload/start", {})
        self.assertEqual(status, 200, started)
        upload_id = started["upload_id"]
        config = json.dumps(voice_config(code)).encode("utf-8")
        for kind, name, blob in (("model", filename, MODEL_OK),
                                 ("config", filename + ".json", config)):
            query = urlencode({"upload_id": upload_id, "kind": kind,
                               "name": name})
            status, raw = self.post_raw("/api/tts/voices/upload/part?" + query,
                                        blob)
            self.assertEqual(status, 200, raw)
        status, finished = self.post("/api/tts/voices/upload/finish",
                                     {"upload_id": upload_id})
        if status != 200:
            return None
        self.assertEqual(finished["voice"]["id"], filename)
        return upload_id

    def test_status_voices_endpoint_and_piper_voice_upload_delete(self):
        with patch.object(tts.importlib.util, "find_spec", return_value=None), \
                patch.object(tts, "_piper_cli", return_value=None):
            status, data = self.get("/api/tts/status")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["runtime"]["available"])
        self.assertEqual(data["voices"], [])
        self.assertEqual(data["selected"], {"id-ID": "", "en-US": ""})
        self.assertEqual(set(data["languages"]), {"id-ID", "en-US"})

        upload_id = self.upload_voice("en_US-amy.onnx", "en_US")
        self.assertIsNotNone(upload_id)
        status, data = self.get("/api/tts/voices")
        self.assertEqual([v["id"] for v in data["voices"]],
                         ["en_US-amy.onnx"])
        self.assertEqual([v["id"] for v in data["languages"]["en-US"]["voices"]],
                         ["en_US-amy.onnx"])

        status, selected = self.post("/api/tts/voice",
                                     {"language": "en-US",
                                      "voice": "en_US-amy.onnx"})
        self.assertEqual(status, 200, selected)
        self.assertEqual(selected["selected"],
                         {"id-ID": "", "en-US": "en_US-amy.onnx"})
        status, settings = self.get("/api/sound/settings")
        self.assertEqual(settings["settings"]["tts_voice_map"],
                         {"en-US": "en_US-amy.onnx"})
        self.assertEqual(Config.load().tts_voice_map,
                         {"en-US": "en_US-amy.onnx"})

        duplicate = self.upload_voice("en_US-amy.onnx", "en_US")
        self.assertIsNone(duplicate)

        status, wrong = self.post("/api/tts/voice",
                                  {"language": "id-ID",
                                   "voice": "en_US-amy.onnx"})
        self.assertEqual(status, 400)
        self.assertEqual(wrong["error"],
                         "Voice Piper tidak cocok dengan bahasa TTS")

        status, deleted = self.post("/api/tts/voices/delete",
                                    {"voice_id": "en_US-amy.onnx"})
        self.assertEqual(status, 200, deleted)
        self.assertEqual(deleted["deleted"]["id"], "en_US-amy.onnx")
        self.assertEqual(deleted["voices"], [])
        self.assertEqual(deleted["selected"],
                         {"id-ID": "", "en-US": ""})
        self.assertEqual(Config.load().tts_voice_map, {})
        status, missing = self.post("/api/tts/voices/delete",
                                    {"voice_id": "en_US-amy.onnx"})
        self.assertEqual(status, 404)
        self.assertEqual(missing["error"], "Voice Piper tidak ditemukan")

    def test_upload_api_validates_parts_cancel_and_missing_stage(self):
        status, started = self.post("/api/tts/voices/upload/start", {})
        self.assertEqual(status, 200)
        upload_id = started["upload_id"]
        self.assertRegex(upload_id, r"^[0-9a-f]{32}$")
        status, raw = self.post_raw(
            "/api/tts/voices/upload/part?" +
            urlencode({"upload_id": upload_id, "kind": "model",
                       "name": "en_US-demo.onnx"}), b"tiny")
        self.assertEqual(status, 400)
        self.assertIn("tidak valid", json.loads(raw)["error"])
        status, raw = self.post_raw(
            "/api/tts/voices/upload/part?" +
            urlencode({"upload_id": "f" * 32, "kind": "model",
                       "name": "en_US-demo.onnx"}), MODEL_OK)
        self.assertEqual(status, 400)
        self.assertIn("tidak ditemukan", json.loads(raw)["error"])
        status, cancelled = self.post("/api/tts/voices/upload/cancel",
                                      {"upload_id": upload_id})
        self.assertEqual(status, 200)
        status, raw = self.post_raw(
            "/api/tts/voices/upload/part?" +
            urlencode({"upload_id": upload_id, "kind": "model",
                       "name": "en_US-demo.onnx"}), MODEL_OK)
        self.assertEqual(status, 400)
        status, missing = self.post("/api/tts/voices/upload/finish",
                                    {"upload_id": upload_id})
        self.assertEqual(status, 400)
        self.assertIn("tidak ditemukan", missing["error"])

    def test_settings_validate_tts_language_and_voice_map(self):
        write_voice(tts.voices_dir(), "en_US-amy.onnx")
        write_voice(tts.voices_dir(), "id_ID-rudi.onnx")

        status, saved = self.post("/api/settings", {"tts_language": "en-US"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "en-US")
        status, saved = self.post("/api/settings", {"tts_language": "id-ID"})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_language, "id-ID")

        status, rejected = self.post("/api/settings", {"tts_language": "fr-FR"})
        self.assertEqual(status, 400)
        self.assertEqual(rejected["error"], "tts_language tidak valid")
        self.assertEqual(Config.load().tts_language, "id-ID")

        status, saved = self.post("/api/settings",
                                  {"tts_voice_map": {"en-US": "en_US-amy.onnx",
                                                     "id-ID": "id_ID-rudi.onnx"}})
        self.assertEqual(status, 200, saved)
        self.assertEqual(Config.load().tts_voice_map,
                         {"en-US": "en_US-amy.onnx", "id-ID": "id_ID-rudi.onnx"})

        cases = [
            ({"tts_voice_map": "bad"}, "tts_voice_map harus objek"),
            ({"tts_voice_map": {"xx-XX": "en_US-amy.onnx"}},
             "Bahasa pada tts_voice_map tidak valid"),
            ({"tts_voice_map": {"en-US": "missing.onnx"}},
             "Voice Piper tidak ditemukan"),
            ({"tts_voice_map": {"en-US": "id_ID-rudi.onnx"}},
             "Voice Piper tidak cocok dengan bahasa TTS"),
        ]
        for body, message in cases:
            status, rejected = self.post("/api/settings", body)
            self.assertEqual(status, 400, body)
            self.assertEqual(rejected["error"], message, body)
        self.assertEqual(Config.load().tts_voice_map,
                         {"en-US": "en_US-amy.onnx", "id-ID": "id_ID-rudi.onnx"})

        status, selected = self.post("/api/tts/voice",
                                     {"language": "id-ID",
                                      "voice": "id_ID-rudi.onnx"})
        self.assertEqual(status, 200, selected)
        status, cleared = self.post("/api/tts/voice",
                                    {"language": "en-US", "voice": ""})
        self.assertEqual(status, 200, cleared)
        self.assertEqual(Config.load().tts_voice_map, {"id-ID": "id_ID-rudi.onnx"})

    def test_synthesize_endpoint_returns_wav_and_maps_errors(self):
        write_voice(tts.voices_dir(), "en_US-amy.onnx")
        write_voice(tts.voices_dir(), "id_ID-rudi.onnx")
        self.cfg.tts_voice_map = {"en-US": "en_US-amy.onnx"}
        self.cfg.save()
        with patch.object(tts, "runtime_info",
                          return_value={"available": True}), \
                patch.object(tts, "_synthesize_uncached",
                             return_value=WAV_OK) as synth:
            status, ctype, body = self.post_json_raw(
                "/api/tts/synthesize", {"text": "Hello world",
                                        "language": "en-US"})
        self.assertEqual(status, 200, body)
        self.assertEqual(ctype, "audio/wav")
        self.assertEqual(body, WAV_OK)
        self.assertEqual(synth.call_count, 1)
        self.assertEqual(synth.call_args.args[0], "Hello world")

        with patch.object(tts, "runtime_info",
                          return_value={"available": True}), \
                patch.object(tts, "_synthesize_uncached", return_value=WAV_OK):
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize", {"text": "  ", "language": "en-US"})
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(raw)["error"], "Teks TTS kosong")
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize",
                {"text": "x" * (tts.MAX_TTS_TEXT_LENGTH + 1),
                 "language": "en-US"})
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(raw)["error"], "Teks TTS terlalu panjang")
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize",
                {"text": "hola", "language": "en-US",
                 "voice": "id_ID-rudi.onnx"})
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(raw)["error"],
                             "Voice Piper tidak cocok dengan bahasa TTS")
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize", {"text": "hola", "language": "fr-FR"})
            self.assertEqual(status, 400)
            self.assertIn("Bahasa TTS", json.loads(raw)["error"])
            tts.delete_voice("id_ID-rudi.onnx")
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize", {"text": "halo", "language": "id-ID"})
            self.assertEqual(status, 400)
            self.assertIn("belum dipasang", json.loads(raw)["error"])

        with patch.object(tts, "runtime_info",
                          return_value={"available": False}):
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize", {"text": "hello", "language": "en-US"})
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"], "Mesin Piper belum terpasang")

        with patch.object(tts, "runtime_info",
                          return_value={"available": True}), \
                patch.object(tts, "_synthesize_uncached",
                             side_effect=tts.TTSError(
                                 "Piper gagal membuat suara: boom")):
            status, _, raw = self.post_json_raw(
                "/api/tts/synthesize", {"text": "hello again",
                                        "language": "en-US"})
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)["error"],
                         "Piper gagal membuat suara: boom")


if __name__ == "__main__":
    unittest.main()
