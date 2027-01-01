"""FFmpeg GPL bundling pipeline: downloader/extractor, workflow order, license."""
from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def _load_tool(name):
    path = ROOT / "tools" / name
    spec = importlib.util.spec_from_file_location(
        f"tool_{name.replace('.', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch = _load_tool("fetch_ffmpeg.py")

FAKE_EXE = b"MZ" + b"\0" * (fetch.MIN_EXE_BYTES - 2)
FAKE_LICENSE = (
    "GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007\n" * 5
).encode("ascii")


def make_zip(path, *, exe=True, license_text=FAKE_LICENSE,
             exe_payload=None, nested=True):
    prefix = "ffmpeg-master-latest-win64-gpl/" if nested else ""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        if license_text is not None:
            zf.writestr(prefix + "LICENSE.txt", license_text)
        if exe:
            payload = FAKE_EXE if exe_payload is None else exe_payload
            zf.writestr(prefix + "bin/ffmpeg.exe", payload)
        zf.writestr(prefix + "bin/ffprobe.exe", b"MZ" + b"\0" * 1024)
        zf.writestr(prefix + "README.txt", "readme")


class FetchFfmpegTests(unittest.TestCase):
    def test_pinned_source_url_destination_and_stdlib_only(self):
        self.assertEqual(
            fetch.FFMPEG_URL,
            "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
            "ffmpeg-master-latest-win64-gpl.zip")
        self.assertEqual(fetch.DEFAULT_DEST,
                         ROOT / "desktop" / "engine" / "ffmpeg")
        source = (ROOT / "tools" / "fetch_ffmpeg.py").read_text(encoding="utf-8")
        allowed = {"__future__", "argparse", "hashlib", "pathlib", "sys",
                   "tempfile", "urllib", "zipfile"}
        roots = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertTrue(roots <= allowed, roots - allowed)

    def test_local_archive_extracts_ffmpeg_license_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "ffmpeg.zip"
            dest = Path(tmp) / "out"
            make_zip(zip_path)
            self.assertTrue(fetch.fetch_ffmpeg(dest, archive=zip_path))
            self.assertEqual((dest / "ffmpeg.exe").read_bytes(), FAKE_EXE)
            self.assertEqual((dest / "LICENSE.txt").read_bytes(), FAKE_LICENSE)
            source = (dest / "SOURCE.txt").read_text(encoding="utf-8")
            self.assertIn("BtbN/FFmpeg-Builds", source)
            self.assertIn(hashlib.sha256(FAKE_EXE).hexdigest(), source)
            self.assertIn(hashlib.sha256(FAKE_LICENSE).hexdigest(), source)
            self.assertIn("GPL", source)
            self.assertIsNone(fetch.verify_bundle(dest))
            self.assertEqual(list(dest.glob("*.part")), [])
            # Already verified: a second call skips extraction/download entirely.
            self.assertFalse(fetch.fetch_ffmpeg(
                dest, archive=Path(tmp) / "tidak-ada.zip"))
            # --force extracts again.
            self.assertTrue(fetch.fetch_ffmpeg(
                dest, archive=zip_path, force=True))

    def test_download_path_uses_url_and_writes_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            zip_path = Path(tmp) / "downloaded.zip"
            make_zip(zip_path)
            calls = []

            def fake_download(url, temp):
                calls.append(url)
                temp.write_bytes(zip_path.read_bytes())

            with patch.object(fetch, "_download_to", side_effect=fake_download):
                self.assertTrue(fetch.fetch_ffmpeg(
                    dest, url="https://example.test/ffmpeg.zip"))
            self.assertEqual(calls, ["https://example.test/ffmpeg.zip"])
            source = (dest / "SOURCE.txt").read_text(encoding="utf-8")
            self.assertIn("https://example.test/ffmpeg.zip", source)
            self.assertIsNone(fetch.verify_bundle(dest))

    def test_missing_members_bad_exe_and_bad_zip_fail_cleanly(self):
        cases = [
            ("no-exe", dict(exe=False), "ffmpeg.exe"),
            ("no-license", dict(license_text=None), "LICENSE.txt"),
            ("bad-pe", dict(exe_payload=b"not-a-pe" + b"\0" * fetch.MIN_EXE_BYTES),
             "MZ"),
            ("tiny-exe", dict(exe_payload=b"MZ" + b"\0" * 10), "terlalu kecil"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for label, kwargs, message in cases:
                zip_path = Path(tmp) / f"{label}.zip"
                dest = Path(tmp) / label
                make_zip(zip_path, **kwargs)
                with self.assertRaisesRegex(RuntimeError, message):
                    fetch.fetch_ffmpeg(dest, archive=zip_path)
                for name in ("ffmpeg.exe", "LICENSE.txt", "SOURCE.txt"):
                    self.assertFalse((dest / name).exists(), (label, name))
                if dest.exists():
                    self.assertEqual(list(dest.glob("*.part")), [], label)
                self.assertIsNotNone(fetch.verify_bundle(dest))
            broken = Path(tmp) / "broken.zip"
            broken.write_bytes(b"bukan zip")
            with self.assertRaisesRegex(RuntimeError, "zip"):
                fetch.fetch_ffmpeg(Path(tmp) / "broken-out", archive=broken)

    def test_verify_bundle_reports_each_problem_and_main_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "bundle"
            self.assertIn("tidak ada", fetch.verify_bundle(dest))
            err = io.StringIO()
            with contextlib.redirect_stderr(err), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = fetch.main(["--dest", str(dest), "--verify-only"])
            self.assertEqual(code, 1)
            self.assertIn("FFmpeg", err.getvalue())

            zip_path = Path(tmp) / "ffmpeg.zip"
            make_zip(zip_path)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    fetch.main(["--dest", str(dest), "--archive", str(zip_path)]), 0)
                self.assertEqual(
                    fetch.main(["--dest", str(dest), "--verify-only"]), 0)

            exe = dest / "ffmpeg.exe"
            original_exe = exe.read_bytes()
            exe.write_bytes(b"XX" + original_exe[2:])
            self.assertIn("MZ", fetch.verify_bundle(dest))
            exe.write_bytes(b"MZ")
            self.assertIn("terlalu kecil", fetch.verify_bundle(dest))
            exe.write_bytes(original_exe)
            self.assertIsNone(fetch.verify_bundle(dest))

            license_file = dest / "LICENSE.txt"
            original_license = license_file.read_bytes()
            license_file.write_bytes(b"short")
            self.assertIn("terlalu kecil", fetch.verify_bundle(dest))
            license_file.write_bytes(original_license)
            self.assertIsNone(fetch.verify_bundle(dest))

            license_file.unlink()
            self.assertIn("LICENSE.txt", fetch.verify_bundle(dest))
            license_file.write_bytes(original_license)
            (dest / "SOURCE.txt").write_text("tanpa penanda\n", encoding="utf-8")
            self.assertIn("SOURCE.txt", fetch.verify_bundle(dest))
            (dest / "SOURCE.txt").unlink()
            self.assertIn("SOURCE.txt", fetch.verify_bundle(dest))


class FfmpegPackagingContractTests(unittest.TestCase):
    def test_workflow_fetches_ffmpeg_after_pyinstaller_and_before_electron(self):
        workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(
            encoding="utf-8")
        self.assertLess(
            workflow.index("pyinstaller --noconfirm --clean tools/engine.spec"),
            workflow.index("python tools/fetch_ffmpeg.py"))
        self.assertLess(
            workflow.index("python tools/fetch_ffmpeg.py"),
            workflow.index("run: npm run dist"))
        self.assertIn("desktop\\engine\\ffmpeg\\ffmpeg.exe", workflow)
        self.assertIn("dist-electron\\win-unpacked\\resources\\engine\\ffmpeg",
                      workflow)
        for script in ("live.js", "overlay-canvas.js", "overlay-client.js",
                       "overlay-render.js"):
            self.assertIn(f"node --check app/static/{script}", workflow)
        self.assertIn("node --check desktop/src/preload/index.js", workflow)
        for asset in ("live.html", "live.js", "overlay-canvas.js",
                      "overlay-client.js", "overlay-render.html",
                      "overlay-render.js"):
            self.assertIn(f'"{asset}"', workflow)

    def test_local_build_bat_fetches_ffmpeg_after_pyinstaller(self):
        bat = (ROOT / "build_exe.bat").read_text(encoding="utf-8")
        self.assertLess(bat.index("tools\\engine.spec"),
                        bat.index("tools\\fetch_ffmpeg.py"))
        self.assertLess(bat.index("tools\\fetch_ffmpeg.py"),
                        bat.index("npm run dist"))

    def test_bundle_contract_and_license_metadata(self):
        spec = (ROOT / "tools" / "engine.spec").read_text(encoding="utf-8")
        for module in ("app.overlay", "app.overlay_tts", "app.timeline",
                       "app.live"):
            self.assertIn(f'"{module}"', spec)
        self.assertIn("fetch_ffmpeg.py", spec)
        legacy_spec = (ROOT / "stintlab.spec").read_text(encoding="utf-8")
        for module in ("app.overlay", "app.overlay_tts", "app.timeline",
                       "app.live"):
            self.assertIn(f'"{module}"', legacy_spec)
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("desktop/engine/", gitignore.splitlines())
        third_party = (ROOT / "THIRD-PARTY.md").read_text(encoding="utf-8")
        for marker in ("FFmpeg", "BtbN/FFmpeg-Builds", "GPL-3.0-or-later",
                       "ffmpeg.exe", "LICENSE.txt", "fetch_ffmpeg.py"):
            self.assertIn(marker, third_party)


if __name__ == "__main__":
    unittest.main()
