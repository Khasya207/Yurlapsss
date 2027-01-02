"""Supertonic 3 packaging pipeline: pinned assets, PyInstaller contract, workflow."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest.mock import patch

from app import tts as app_tts

ROOT = Path(__file__).resolve().parents[1]


def _load_tool(name):
    path = ROOT / "tools" / name
    spec = importlib.util.spec_from_file_location(f"tool_{name.replace('.', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch = _load_tool("fetch_tts_assets.py")
smoke = _load_tool("smoke_supertonic.py")
build = _load_tool("build_tts_bank.py")

EXPECTED_ASSETS = {
    "LICENSE": (
        15007,
        "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f",
    ),
    "onnx/duration_predictor.onnx": (
        3700147,
        "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
    ),
    "onnx/text_encoder.onnx": (
        36416150,
        "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
    ),
    "onnx/tts.json": (
        8253,
        "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
    ),
    "onnx/unicode_indexer.json": (
        277676,
        "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
    ),
    "onnx/vector_estimator.onnx": (
        256534781,
        "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
    ),
    "onnx/vocoder.onnx": (
        101424195,
        "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
    ),
    "voice_styles/F1.json": (
        292046,
        "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
    ),
    "voice_styles/F2.json": (
        292423,
        "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6",
    ),
    "voice_styles/M1.json": (
        291748,
        "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b",
    ),
    "voice_styles/M2.json": (
        292055,
        "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50",
    ),
}


class TtsAssetPinTests(unittest.TestCase):
    def test_pinned_release_urls_sizes_and_hashes(self):
        base = ("https://huggingface.co/Supertone/supertonic-3/resolve/"
                "724fb5abbf5502583fb520898d45929e62f02c0b/")
        self.assertEqual(fetch.MODEL_REPO, "Supertone/supertonic-3")
        self.assertEqual(fetch.REVISION,
                         "724fb5abbf5502583fb520898d45929e62f02c0b")
        self.assertEqual(fetch.RELEASE_URL, base)
        assets = {item["name"]: item for item in fetch.TTS_ASSETS}
        self.assertEqual(set(assets), set(EXPECTED_ASSETS))
        self.assertEqual(len(fetch.TTS_ASSETS), 11)
        self.assertEqual(len(EXPECTED_ASSETS), 11)
        for retired in ("F3", "F4", "F5", "M3", "M4", "M5"):
            self.assertNotIn(f"voice_styles/{retired}.json", assets)
        for name, (size, digest) in EXPECTED_ASSETS.items():
            self.assertEqual(assets[name]["size"], size, name)
            self.assertEqual(assets[name]["sha256"], digest, name)
            self.assertEqual(assets[name]["url"], base + name, name)
        for forbidden in ("kokoro", "voices-v1.0.bin"):
            self.assertNotIn(forbidden, base.lower())

    def test_verify_asset_distinguishes_missing_size_hash_and_ok(self):
        payload = b"supertonic-test-payload"
        spec = {"name": "voice_styles/M1.json", "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "voice_styles" / "M1.json"
            self.assertIn("tidak ada", fetch.verify_asset(target, spec))
            target.parent.mkdir(parents=True)
            target.write_bytes(b"short")
            self.assertIn("ukuran salah", fetch.verify_asset(target, spec))
            target.write_bytes(b"X" * len(payload))
            self.assertIn("SHA-256 salah", fetch.verify_asset(target, spec))
            target.write_bytes(payload)
            self.assertIsNone(fetch.verify_asset(target, spec))

    def test_fetch_is_atomic_verifies_and_supports_force(self):
        payload = b"valid-supertonic-bytes"
        spec = {
            "name": "voice_styles/M1.json",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "url": "https://example.test/voice_styles/M1.json",
        }
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            target = dest / "voice_styles" / "M1.json"
            calls = []

            def fake_download(url, temp):
                calls.append(url)
                temp.write_bytes(payload)

            with patch.object(fetch, "_download_to", side_effect=fake_download):
                self.assertTrue(fetch.fetch_asset(spec, dest))
                self.assertEqual(calls, [spec["url"]])
                self.assertEqual(target.read_bytes(), payload)
                self.assertFalse(
                    target.with_name(target.name + ".part").exists())
                # Already verified: no second download needed.
                self.assertFalse(fetch.fetch_asset(spec, dest))
                self.assertEqual(len(calls), 1)
                # --verify-only passes without downloading when pins match.
                with patch.object(fetch, "TTS_ASSETS", (spec,)):
                    self.assertEqual(fetch.main(["--dest", str(dest),
                                                 "--verify-only"]), 0)
                # --force downloads again.
                self.assertTrue(fetch.fetch_asset(spec, dest, force=True))
                self.assertEqual(len(calls), 2)

            def corrupt(url, temp):
                temp.write_bytes(b"x" * len(payload))

            target.unlink()
            with patch.object(fetch, "_download_to", side_effect=corrupt):
                with self.assertRaisesRegex(RuntimeError, "SHA-256 salah"):
                    fetch.fetch_asset(spec, dest)
            self.assertFalse(target.exists(),
                             "corrupt download must not replace target")
            self.assertFalse(target.with_name(target.name + ".part").exists(),
                             "temporary .part file must be cleaned up")
            err = io.StringIO()
            with patch.object(fetch, "TTS_ASSETS", (spec,)), \
                    contextlib.redirect_stderr(err):
                code = fetch.main(["--dest", str(dest), "--verify-only"])
            self.assertEqual(code, 1)
            self.assertIn("M1.json", err.getvalue())
            self.assertIn("Supertonic", err.getvalue())

    def test_repo_ignores_downloaded_assets(self):
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in ("app/tts_voices/LICENSE", "app/tts_voices/onnx/",
                        "app/tts_voices/voice_styles/",
                        "app/tts_voices/bank/",
                        "app/tts_voices/**/*.part"):
            self.assertIn(pattern, ignored)
        for old in ("app/tts_voices/*.onnx", "app/tts_voices/*.bin"):
            self.assertNotIn(old, ignored)


class TtsPackagingContractTests(unittest.TestCase):
    def test_requirements_pin_supertonic_stack_for_windows_only(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        wanted = {
            "supertonic": "1.3.1",
            # ONNX Runtime 1.22+ enables Windows auto-EP device discovery
            # (DXGI/SetupAPI); 1.32.0 was suspected for the headless CI
            # timeout, but the actual stall was the stdin-watch/OpenBLAS
            # loader-lock deadlock fixed in app/main.py. Pin 1.21.1, which
            # supports Supertonic 3's opset-19 models.
            "onnxruntime": "1.21.1",
            "numpy": "2.5.5",
            "soundfile": "0.14.0",
            "huggingface-hub": "2.8.0",
        }
        transitive = {
            "coloredlogs": "15.0.1",
            "humanfriendly": "10.1",
            "mpmath": "1.3.0",
            "pyreadline3": "5.0.5",
            "sympy": "1.14.0",
        }
        for package, version in {**wanted, **transitive}.items():
            match = [line for line in lines
                     if line.startswith(f"{package}=={version} ;")]
            self.assertEqual(len(match), 1, package)
            self.assertIn('sys_platform == "win32"', match[0])
            self.assertIn('python_version >= "3.12"', match[0])
        self.assertNotIn("onnxruntime==1.32.0", text)
        for old in ("kokoro-onnx", "phonemizer", "espeakng-loader"):
            self.assertNotIn(old, text.lower())
        self.assertIn("pyzmq==27.2.0", lines)
        self.assertIn("reportlab==4.4.9", lines)

    def test_engine_spec_collects_supertonic_assets_and_packages(self):
        spec = (ROOT / "tools" / "engine.spec").read_text(encoding="utf-8")
        self.assertIn('SUPERTONIC_MODULES = ("supertonic", "onnxruntime")', spec)
        self.assertIn('SUPERTONIC_DISTRIBUTIONS = ("supertonic", "onnxruntime")',
                      spec)
        self.assertIn("collect_all(module)", spec)
        self.assertIn("copy_metadata(dist)", spec)
        for name in EXPECTED_ASSETS:
            self.assertIn(f'"{name}"', spec)
        self.assertIn("fetch_tts_assets.py", spec)
        self.assertIn("tools/build_tts_bank.py", spec)
        self.assertIn('BANK_DIR = PROJECT / "app" / "tts_voices" / "bank"',
                      spec)
        self.assertIn('"app" / "tts_voices"', spec)
        self.assertIn("BANK_DIR.rglob(\"*.wav\")", spec)
        self.assertIn("numpy", spec)  # documented as intentionally not excluded
        self.assertNotIn('"numpy"', spec)
        for retired in ("F3", "F4", "F5", "M3", "M4", "M5"):
            self.assertNotIn(f"voice_styles/{retired}.json", spec)
            self.assertNotIn(f"/{retired}.json", spec)
        for old in ("kokoro_onnx", "espeakng_loader", "phonemizer",
                    "kokoro-v1.0.int8.onnx", "voices-v1.0.bin"):
            self.assertNotIn(old, spec)

    def test_windows_workflow_fetches_verifies_and_smokes_supertonic(self):
        workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
            encoding="utf-8")
        self.assertIn("DECODER_RELEASE_TAG: decoder-v0.2.1", workflow)
        self.assertIn("Yang berubah di 2.0.1", workflow)
        fetch_at = workflow.index("python tools/fetch_tts_assets.py")
        bank_at = workflow.index("python tools/build_tts_bank.py\n")
        pyinstaller_at = workflow.index(
            "pyinstaller --noconfirm --clean tools/engine.spec")
        self.assertLess(fetch_at, bank_at)
        self.assertLess(bank_at, pyinstaller_at)
        self.assertLess(
            workflow.index("Uji sintesis Supertonic TTS di mesin"),
            workflow.index("Uji mesin mengirim port"))
        for marker in (
            "onnx\\vector_estimator.onnx",
            "voice_styles\\F1.json", "voice_styles\\F2.json",
            "voice_styles\\M1.json", "voice_styles\\M2.json",
            "onnxruntime", "supertonic-.*\\.dist-info",
            "tools/smoke_supertonic.py --engine desktop/engine/YurLapsEngine.exe",
            "tools/build_tts_bank.py --verify-only --dest "
            "desktop/engine/_internal/app/tts_voices/bank",
            "app/static/auth.js", "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID",
            "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "R2_PUBLIC_BASE_URL",
            "YURLAPS_RELEASE_DIR: dist-electron",
            "node tools/publish_release.mjs", "publish_release == true",
        ):
            self.assertIn(marker, workflow)
        for retired in ("F3", "F4", "F5", "M3", "M4", "M5"):
            self.assertNotIn(f"voice_styles\\{retired}.json", workflow)
        for old in ("smoke_kokoro.py", "kokoro-v1.0.int8.onnx",
                    "voices-v1.0.bin", "espeak-ng.dll", "en_dict"):
            self.assertNotIn(old, workflow)

    def test_readme_documents_pins_verification_and_licensing(self):
        readme = (ROOT / "app" / "tts_voices" / "README.md").read_text(
            encoding="utf-8")
        for marker in (
            "724fb5abbf5502583fb520898d45929e62f02c0b",
            "https://huggingface.co/Supertone/supertonic-3/resolve/"
            "724fb5abbf5502583fb520898d45929e62f02c0b/",
            "15007",
            "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f",
            "256534781",
            "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
            "292046",
            "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
            "tools/fetch_tts_assets.py",
            "tools/build_tts_bank.py",
            "--verify-only",
            "tools/smoke_supertonic.py",
            "supertonic==1.3.1",
            "onnxruntime==1.21.1",
            "YURLAPS_TTS_TRACE",
            "YURLAPS_TTS_WARMUP_SYNC",
            "tts-warmup",
            "BigScience Open RAIL-M",
            "YURLAPS_TTS_ASSETS",
            "bank_version()",
            "supertonic-3-",
            "bank/<versi>/<bahasa>/<suara>/phrase/<kunci>.wav",
            "`word/<token>.wav`",
            "`countdown/<n>.wav`",
            "app/tts_voices/bank/",
            "kecepatan normal (`1.0`)",
            "8 paket",
            "/api/tts/assemble",
            "F3`–`F5",
            "M3`–`M5",
        ):
            self.assertIn(marker, readme)
        for name in EXPECTED_ASSETS:
            self.assertIn(f"`{name}`", readme)
        for retired in ("F3", "F4", "F5", "M3", "M4", "M5"):
            self.assertNotIn(f"| `{retired}` |", readme)
        self.assertNotIn("10 suara", readme)
        for old in ("Kokoro", "GPLv3", "kokoro-onnx"):
            self.assertNotIn(old, readme)


class SmokeHelperTests(unittest.TestCase):
    def test_parse_ready_reads_only_ready_json(self):
        payload = {"event": "ready", "host": "127.0.0.1", "port": 4321,
                   "version": "1.0.4", "token": "abc"}
        self.assertEqual(smoke.parse_ready(json.dumps(payload)), payload)
        self.assertIsNone(smoke.parse_ready("log biasa"))
        self.assertIsNone(smoke.parse_ready('{"event":"other"}'))
        self.assertIsNone(smoke.parse_ready("{broken"))

    def test_smoke_cases_cover_indonesian_and_english_voices(self):
        self.assertEqual(smoke.VOICE_IDS, ("F1", "F2", "M1", "M2"))
        self.assertEqual([(voice, language)
                          for voice, language, _text in smoke.SYNTH_CASES],
                         [("M1", "id-ID"), ("F1", "en-US")])
        self.assertEqual(smoke.ASSEMBLE_CASES, (
            ("M1", "id-ID", [{"kind": "phrase", "key": "sound_test"}]),
            ("F1", "en-US", [{"kind": "phrase", "key": "lap"},
                             {"kind": "number", "value": 2}]),
        ))
        for voice, language, parts in smoke.ASSEMBLE_CASES:
            self.assertIn(voice, smoke.VOICE_IDS)
            self.assertIn(language, ("id-ID", "en-US"))
            self.assertTrue(parts)
            for part in parts:
                self.assertIsInstance(part, dict)
                self.assertIn("kind", part)

    def test_is_wav_and_wav_format_accept_real_riff(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(44100)
            stream.writeframes(b"\x00\x00" * 240)
        data = buffer.getvalue()
        self.assertTrue(smoke.is_wav(data))
        self.assertEqual(smoke.wav_format(data), (1, 2, 44100, 240))
        self.assertFalse(smoke.is_wav(b""))
        self.assertFalse(smoke.is_wav(b"RIFF" + b"\x00" * 80))
        self.assertFalse(smoke.is_wav(b"not a wave file at all" * 8))
        self.assertIsNone(smoke.wav_format(b"garbage"))
        empty = io.BytesIO()
        with wave.open(empty, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(44100)
        self.assertFalse(smoke.is_wav(empty.getvalue()))

    def test_engine_command_prefers_explicit_engine_and_rejects_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            engine = Path(folder) / ("YurLapsEngine.exe")
            engine.write_bytes(b"stub")
            argv, cwd = smoke.engine_command(engine)
            self.assertEqual(argv, [str(engine.resolve()), "--electron"])
            self.assertEqual(cwd, str(engine.resolve().parent))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                smoke.engine_command(Path(folder) / "missing.exe")
        argv, cwd = smoke.engine_command(None, python="/fake/python")
        self.assertTrue(argv[0].endswith("python") or
                        (ROOT / "desktop" / "engine").exists())
        if argv[0] == "/fake/python":
            self.assertEqual(argv[1:], ["-m", "app", "--electron"])
            self.assertEqual(cwd, str(ROOT))

    def test_engine_env_strips_overrides_and_enables_trace(self):
        with patch.dict(os.environ, {
            "YURLAPS_TTS_ASSETS": "/override/assets",
            "YURLAPS_TTS_BUNDLED": "/override/bundled",
            "YURLAPS_TTS_DIR": "/override/dir",
            "YURLAPS_TTS_CACHE": "/override/cache",
            "YURLAPS_TTS_TRACE": "0",
        }, clear=False):
            env = smoke.engine_env("/tmp/yurlaps-smoke-data")
        self.assertEqual(env["YURLAPS_DATA"], "/tmp/yurlaps-smoke-data")
        self.assertEqual(env["PYTHONUNBUFFERED"], "1")
        self.assertEqual(env["YURLAPS_ELECTRON"], "1")
        self.assertEqual(env["YURLAPS_TTS_TRACE"], "1")
        for key in ("YURLAPS_TTS_ASSETS", "YURLAPS_TTS_BUNDLED",
                    "YURLAPS_TTS_DIR", "YURLAPS_TTS_CACHE"):
            self.assertNotIn(key, env)

    def test_http_timeout_reports_method_path_and_timeout(self):
        class TimeoutOpener:
            def __init__(self, error):
                self.error = error

            def open(self, request, timeout=None):
                raise self.error

        errors = (
            TimeoutError("timed out"),
            urllib.error.URLError(TimeoutError("timed out")),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(RuntimeError) as caught:
                    smoke._http(
                        TimeoutOpener(error),
                        "http://127.0.0.1:9/api/tts/synthesize",
                        method="POST", payload={"text": "halo"},
                        timeout=1.5)
                message = str(caught.exception)
                self.assertIn("POST /api/tts/synthesize", message)
                self.assertIn("timeout", message)
                self.assertIn("1.5", message)

    def test_http_connection_error_reports_method_path_and_reason(self):
        class RefusedOpener:
            def open(self, request, timeout=None):
                raise urllib.error.URLError(ConnectionRefusedError("refused"))

        with self.assertRaises(RuntimeError) as caught:
            smoke._http(RefusedOpener(), "http://127.0.0.1:9/api/tts/status",
                        timeout=2)
        message = str(caught.exception)
        self.assertIn("GET /api/tts/status", message)
        self.assertIn("gagal", message)
        self.assertIn("refused", message)


def _bank_wav(frames=120, rate=44100, value=1000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(b"".join(
            int(value).to_bytes(2, "little", signed=True)
            for _ in range(frames)))
    return buffer.getvalue()


class BuildTtsBankTests(unittest.TestCase):
    def test_target_path_and_selection_normalize_legacy_inputs(self):
        dest = Path("/tmp/bank")
        self.assertEqual(
            build.target_path(app_tts, dest, "phrase", "lap", "id-ID", "M1",
                              version="rev1"),
            dest / "rev1" / "id-ID" / "M1" / "phrase" / "lap.wav")
        self.assertEqual(
            build.target_path(app_tts, dest, "word", "dua", "id-ID", "M1"),
            dest / app_tts.bank_version() / "id-ID" / "M1" / "word" / "dua.wav")
        self.assertEqual(build._selected_languages(app_tts, None),
                         ["id-ID", "en-US"])
        self.assertEqual(
            build._selected_languages(app_tts, ["en", "id", "en-US"]),
            ["en-US", "id-ID"])
        self.assertEqual(build._selected_voices(app_tts, None),
                         ["F1", "F2", "M1", "M2"])
        self.assertEqual(
            build._selected_voices(app_tts, ["M5", "F4", "m1"]),
            ["M1", "F1"])

    def test_build_bank_writes_all_eight_packs_in_versioned_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "bank"
            calls = []

            def render(kind, key, text):
                calls.append((kind, key, text))
                return _bank_wav()

            summary = build.build_bank(app_tts, dest, render=render,
                                       log=lambda _message: None)
            version = app_tts.bank_version()
            self.assertEqual(summary, {
                "written": 480, "skipped": 0, "checked": 480,
                "version": version, "errors": []})
            self.assertEqual(len(calls), 480)
            files = list((dest / version).rglob("*.wav"))
            self.assertEqual(len(files), 480)
            for language in ("id-ID", "en-US"):
                clips = app_tts.static_bank_clips(language)
                self.assertEqual(len(clips), 54 if language == "id-ID" else 66)
                for voice in ("F1", "F2", "M1", "M2"):
                    for kind, key, _text in clips:
                        path = build.target_path(app_tts, dest, kind, key,
                                                 language, voice)
                        self.assertEqual(
                            path, dest / version / language / voice / kind
                            / f"{key}.wav")
                        self.assertTrue(path.is_file(), path)
                        self.assertEqual(path.read_bytes(), _bank_wav())
            word_calls = [call for call in calls if call[0] == "word"]
            self.assertEqual(len(word_calls),
                             4 * (len(app_tts.NUMBER_WORDS["id-ID"])
                                  + len(app_tts.NUMBER_WORDS["en-US"])))
            self.assertEqual({call[2] for call in word_calls},
                             set(app_tts.NUMBER_WORDS["id-ID"])
                             | set(app_tts.NUMBER_WORDS["en-US"]))
            self.assertTrue(all(call[1] == call[2] for call in word_calls))
            report = build.verify_bank(app_tts, dest)
            self.assertEqual(report["checked"], 480)
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["version"], version)
            verified = build.build_bank(app_tts, dest, verify_only=True,
                                        log=lambda _message: None)
            self.assertEqual(verified["written"], 0)
            self.assertEqual(verified["skipped"], 480)
            self.assertEqual(verified["checked"], 480)
            self.assertEqual(verified["errors"], [])

    def test_build_bank_incremental_force_and_corrupt_rebuild(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "bank"
            calls = []

            def render(kind, key, text):
                calls.append((kind, key, text))
                return _bank_wav()

            first = build.build_bank(app_tts, dest, languages=["id-ID"],
                                     voices=["M5"], render=render,
                                     log=lambda _message: None)
            self.assertEqual((first["written"], first["skipped"],
                              first["checked"]), (54, 0, 54))
            self.assertEqual(len(calls), 54)
            target = build.target_path(app_tts, dest, "phrase", "lap",
                                       "id-ID", "M1")
            self.assertTrue(target.is_file())
            self.assertFalse(target.with_name(target.name + ".tmp").exists())

            again = build.build_bank(app_tts, dest, languages=["id-ID"],
                                     voices=["M1"], render=render,
                                     log=lambda _message: None)
            self.assertEqual((again["written"], again["skipped"],
                              again["checked"]), (0, 54, 54))
            self.assertEqual(len(calls), 54)

            # Corrupt or missing clip is re-rendered, valid ones are skipped.
            target.write_bytes(b"corrupt")
            (build.target_path(app_tts, dest, "word", "dua", "id-ID", "M1")
             ).unlink()
            partial = build.build_bank(app_tts, dest, languages=["id-ID"],
                                       voices=["M1"], render=render,
                                       log=lambda _message: None)
            self.assertEqual((partial["written"], partial["skipped"],
                              partial["checked"]), (2, 52, 54))
            self.assertEqual(len(calls), 56)
            self.assertEqual(target.read_bytes(), _bank_wav())

            forced = build.build_bank(app_tts, dest, languages=["id-ID"],
                                      voices=["M1"], render=render,
                                      force=True,
                                      log=lambda _message: None)
            self.assertEqual((forced["written"], forced["skipped"],
                              forced["checked"]), (54, 0, 54))
            self.assertEqual(len(calls), 110)

    def test_verify_only_cli_reports_missing_and_complete_banks(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "bank"
            report = build.verify_bank(app_tts, dest, ["id-ID"], ["M1"])
            self.assertEqual(report["checked"], 54)
            self.assertEqual(len(report["errors"]), 54)
            self.assertIn("tidak ada", report["errors"][0])
            with self.assertRaisesRegex(RuntimeError,
                                        "Bank TTS tidak lengkap"):
                build.build_bank(app_tts, dest, languages=["id-ID"],
                                 voices=["M1"], verify_only=True,
                                 log=lambda _message: None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = build.main(["--dest", str(dest), "--verify-only"])
            self.assertEqual(code, 1)
            self.assertIn("GAGAL", err.getvalue())
            self.assertIn("Bank TTS tidak lengkap", err.getvalue())

            build.build_bank(app_tts, dest, render=lambda kind, key, text:
                             _bank_wav(), log=lambda _message: None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = build.main(["--dest", str(dest), "--verify-only"])
            self.assertEqual(code, 0)
            self.assertIn("OK: 480 klip bank valid", out.getvalue())
            self.assertIn(app_tts.bank_version(), out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = build.main(["--dest", str(dest), "--verify-only",
                                   "--language", "id", "--voice", "M5"])
            self.assertEqual(code, 0)
            self.assertIn("OK: 54 klip bank valid", out.getvalue())

    def test_build_bank_rejects_invalid_render_and_missing_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "bank"
            with self.assertRaisesRegex(RuntimeError,
                                        "tidak menghasilkan WAV valid"):
                build.build_bank(
                    app_tts, dest, languages=["en-US"], voices=["F2"],
                    render=lambda kind, key, text: b"broken",
                    log=lambda _message: None)
            self.assertFalse(list(dest.rglob("*.wav"))
                             if dest.exists() else [])
            with self.assertRaises(app_tts.TTSError):
                build.build_bank(app_tts, dest, languages=["fr-FR"],
                                 render=lambda kind, key, text: _bank_wav(),
                                 log=lambda _message: None)
            with self.assertRaises(app_tts.TTSError):
                build.build_bank(app_tts, dest, voices=["M9"],
                                 render=lambda kind, key, text: _bank_wav(),
                                 log=lambda _message: None)
            with patch.object(app_tts, "runtime_info",
                              return_value={"available": False,
                                            "detail":
                                            "Mesin Supertonic belum terpasang"}):
                with self.assertRaisesRegex(
                        RuntimeError,
                        "Supertonic belum tersedia: "
                        "Mesin Supertonic belum terpasang"):
                    build._default_render(app_tts, "id-ID", "M1")

    def test_boundary_wav_with_two_different_voices_produce_distinct_dirs(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "bank"
            build.build_bank(app_tts, dest, languages=["en"], voices=["F2"],
                             render=lambda kind, key, text: _bank_wav(),
                             log=lambda _message: None)
            version = app_tts.bank_version()
            self.assertTrue((dest / version / "en-US" / "F2").is_dir())
            self.assertFalse((dest / version / "id-ID").exists())
            self.assertFalse((dest / version / "en-US" / "M1").exists())
            self.assertEqual(
                len(list((dest / version / "en-US" / "F2").rglob("*.wav"))),
                66)


if __name__ == "__main__":
    unittest.main()
