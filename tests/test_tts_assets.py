"""Kokoro packaging pipeline: pinned assets, PyInstaller contract, workflow."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def _load_tool(name):
    path = ROOT / "tools" / name
    spec = importlib.util.spec_from_file_location(f"tool_{name.replace('.', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch = _load_tool("fetch_tts_assets.py")
smoke = _load_tool("smoke_kokoro.py")


class TtsAssetPinTests(unittest.TestCase):
    def test_pinned_release_urls_sizes_and_hashes(self):
        expected = {
            "kokoro-v1.0.int8.onnx": (
                92361271,
                "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
            ),
            "voices-v1.0.bin": (
                28214398,
                "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
            ),
        }
        assets = {item["name"]: item for item in fetch.TTS_ASSETS}
        self.assertEqual(set(assets), set(expected))
        base = ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
                "model-files-v1.0/")
        self.assertEqual(fetch.RELEASE_TAG, "model-files-v1.0")
        self.assertEqual(fetch.RELEASE_URL, base)
        for name, (size, digest) in expected.items():
            self.assertEqual(assets[name]["size"], size)
            self.assertEqual(assets[name]["sha256"], digest)
            self.assertEqual(assets[name]["url"], base + name)

    def test_verify_asset_distinguishes_missing_size_hash_and_ok(self):
        payload = b"kokoro-test-payload"
        spec = {"name": "sample.bin", "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "sample.bin"
            self.assertIn("tidak ada", fetch.verify_asset(target, spec))
            target.write_bytes(b"short")
            self.assertIn("ukuran salah", fetch.verify_asset(target, spec))
            target.write_bytes(b"X" * len(payload))
            self.assertIn("SHA-256 salah", fetch.verify_asset(target, spec))
            target.write_bytes(payload)
            self.assertIsNone(fetch.verify_asset(target, spec))

    def test_fetch_is_atomic_verifies_and_supports_force(self):
        payload = b"valid-kokoro-bytes"
        spec = {"name": "voice.bin", "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "url": "https://example.test/voice.bin"}
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            target = dest / "voice.bin"
            calls = []

            def fake_download(url, temp):
                calls.append(url)
                temp.write_bytes(payload)

            with patch.object(fetch, "_download_to", side_effect=fake_download):
                self.assertTrue(fetch.fetch_asset(spec, dest))
                self.assertEqual(calls, [spec["url"]])
                self.assertEqual(target.read_bytes(), payload)
                self.assertFalse(target.with_name(target.name + ".part").exists())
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
            self.assertFalse(target.exists(), "corrupt download must not replace target")
            self.assertFalse(target.with_name(target.name + ".part").exists(),
                             "temporary .part file must be cleaned up")
            err = io.StringIO()
            with patch.object(fetch, "TTS_ASSETS", (spec,)), \
                    contextlib.redirect_stderr(err):
                code = fetch.main(["--dest", str(dest), "--verify-only"])
            self.assertEqual(code, 1)
            self.assertIn("voice.bin", err.getvalue())

    def test_repo_ignores_downloaded_assets(self):
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in ("app/tts_voices/*.onnx", "app/tts_voices/*.bin",
                        "app/tts_voices/*.part"):
            self.assertIn(pattern, ignored)


class TtsPackagingContractTests(unittest.TestCase):
    def test_requirements_pin_kokoro_stack_for_windows_only(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        wanted = {
            "kokoro-onnx": "0.7.0",
            "onnxruntime": "1.32.0",
            "numpy": "2.5.5",
            "phonemizer": "3.6.0",
            "espeakng-loader": "0.2.4",
        }
        for package, version in wanted.items():
            match = [line for line in lines
                     if line.startswith(f"{package}=={version} ;")]
            self.assertEqual(len(match), 1, package)
            self.assertIn('sys_platform == "win32"', match[0])

    def test_engine_spec_collects_kokoro_assets_and_packages(self):
        spec = (ROOT / "tools" / "engine.spec").read_text(encoding="utf-8")
        self.assertIn('"kokoro_onnx"', spec)
        self.assertIn('"onnxruntime"', spec)
        self.assertIn('"espeakng_loader"', spec)
        self.assertIn('"phonemizer"', spec)
        self.assertIn("collect_all(module)", spec)
        self.assertIn("copy_metadata(dist)", spec)
        self.assertIn("kokoro-v1.0.int8.onnx", spec)
        self.assertIn("voices-v1.0.bin", spec)
        self.assertIn("fetch_tts_assets.py", spec)
        self.assertIn('"app" / "tts_voices"', spec)
        self.assertIn("numpy", spec)  # documented as intentionally not excluded

    def test_windows_workflow_fetches_verifies_and_smokes_kokoro(self):
        workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
            encoding="utf-8")
        self.assertIn("DECODER_RELEASE_TAG: decoder-v0.2.1", workflow)
        fetch_at = workflow.index("python tools/fetch_tts_assets.py")
        pyinstaller_at = workflow.index("pyinstaller --noconfirm --clean tools/engine.spec")
        self.assertLess(fetch_at, pyinstaller_at)
        self.assertLess(workflow.index("Uji sintesis Kokoro TTS di mesin"),
                        workflow.index("Uji mesin mengirim port"))
        for marker in (
            "kokoro-v1.0.int8.onnx", "voices-v1.0.bin",
            "espeak-ng.dll", "en_dict", "onnxruntime", "dist-info",
            "tools/smoke_kokoro.py --engine desktop/engine/YurLapsEngine.exe",
            "app/static/auth.js",
        ):
            self.assertIn(marker, workflow)

    def test_readme_documents_pins_verification_and_licensing(self):
        readme = (ROOT / "app" / "tts_voices" / "README.md").read_text(encoding="utf-8")
        for marker in (
            "92361271",
            "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
            "28214398",
            "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
            "tools/fetch_tts_assets.py",
            "--verify-only",
            "tools/smoke_kokoro.py",
            "GPLv3+",
            "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        ):
            self.assertIn(marker, readme)


class SmokeHelperTests(unittest.TestCase):
    def test_parse_ready_reads_only_ready_json(self):
        payload = {"event": "ready", "host": "127.0.0.1", "port": 4321,
                   "version": "1.0.3", "token": "abc"}
        self.assertEqual(smoke.parse_ready(json.dumps(payload)), payload)
        self.assertIsNone(smoke.parse_ready("log biasa"))
        self.assertIsNone(smoke.parse_ready('{"event":"other"}'))
        self.assertIsNone(smoke.parse_ready("{broken"))

    def test_is_wav_accepts_real_riff_and_rejects_garbage(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(24000)
            stream.writeframes(b"\x00\x00" * 240)
        self.assertTrue(smoke.is_wav(buffer.getvalue()))
        self.assertFalse(smoke.is_wav(b""))
        self.assertFalse(smoke.is_wav(b"RIFF" + b"\x00" * 80))
        self.assertFalse(smoke.is_wav(b"not a wave file at all" * 8))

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


if __name__ == "__main__":
    unittest.main()
