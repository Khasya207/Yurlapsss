"""End-to-end smoke test for bundled Supertonic 3 TTS in the YurLaps engine.

Dipakai CI Windows setelah PyInstaller membangun ``desktop/engine/YurLapsEngine.exe``
dan juga bisa dijalankan lokal:

    python tools/smoke_supertonic.py --engine desktop/engine/YurLapsEngine.exe

Langkah:
1. Jalankan mesin dengan ``--electron`` dan data dir sementara.
2. Baca baris JSON ``ready`` (host, port, token opsional).
3. Jika token ada, tukar lewat ``POST /api/session`` memakai cookie jar.
4. ``GET /api/tts/status`` harus melaporkan Supertonic siap dipakai dengan
   4 suara bawaan (``F1``, ``F2``, ``M1``, ``M2``) dan bank pengumuman siap.
5. ``POST /api/tts/synthesize`` harus mengembalikan WAV RIFF valid untuk
   Indonesia (``M1``/``id-ID``) dan Inggris (``F1``/``en-US``).
6. ``POST /api/tts/assemble`` harus mengembalikan WAV dari bank pra-render
   untuk Indonesia dan Inggris.
7. Tutup stdin agar mesin berhenti rapi.

Uji ini menyalakan ``YURLAPS_TTS_TRACE=1`` pada mesin dan mencetak progres
bertimestamp ke stdout/stderr (termasuk stderr mesin secara langsung) agar
tahap yang menggantung di CI mudah dilacak.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import io
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

try:
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
    sys.stderr.reconfigure(errors="replace", line_buffering=True)
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENGINE = ROOT / "desktop" / "engine" / "YurLapsEngine.exe"
DEFAULT_PYTHON_ENGINE = ROOT / "desktop" / "engine" / "YurLapsEngine"
VOICE_IDS = ("F1", "F2", "M1", "M2")
SYNTH_CASES = (
    ("M1", "id-ID", "Halo, ini tes suara Supertonic YurLaps."),
    ("F1", "en-US", "Hello, this is the Supertonic sound test for YurLaps."),
)
ASSEMBLE_CASES = (
    ("M1", "id-ID", [{"kind": "phrase", "key": "sound_test"}]),
    ("F1", "en-US", [{"kind": "phrase", "key": "lap"},
                     {"kind": "number", "value": 2}]),
)
SESSION_TIMEOUT = 30.0
STATUS_TIMEOUT = 30.0
SYNTH_TIMEOUT = 240.0
READY_HEARTBEAT_SECONDS = 15.0
_STARTED = time.monotonic()


def _stamp() -> str:
    return f"{time.monotonic() - _STARTED:7.2f}s"


def _log(message: str) -> None:
    print(f"[{_stamp()}] {message}", flush=True)


def _log_err(message: str) -> None:
    print(f"[{_stamp()}] {message}", file=sys.stderr, flush=True)


def is_wav(blob: bytes) -> bool:
    """Return True when ``blob`` is a non-empty RIFF/WAVE audio stream."""
    if not blob or len(blob) <= 44:
        return False
    if blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        return False
    try:
        with wave.open(io.BytesIO(blob), "rb") as stream:
            return (stream.getnchannels() > 0 and stream.getframerate() > 0
                    and stream.getnframes() > 0)
    except Exception:
        return False


def wav_format(blob: bytes) -> tuple[int, int, int, int] | None:
    """Return ``(channels, sample_width, rate, frames)`` or None."""
    try:
        with wave.open(io.BytesIO(blob), "rb") as stream:
            return (stream.getnchannels(), stream.getsampwidth(),
                    stream.getframerate(), stream.getnframes())
    except Exception:
        return None


def parse_ready(line: str) -> dict | None:
    """Parse one stdout line; return the ready payload or None."""
    text = str(line or "").strip()
    if not text.startswith("{"):
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("event") != "ready":
        return None
    return payload


def engine_command(engine=None, python=None):
    """Return ``(argv, cwd)`` for the bundled engine or the source tree."""
    if engine:
        path = Path(engine).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"engine tidak ditemukan: {path}")
        return [str(path), "--electron"], str(path.parent)
    for candidate in (DEFAULT_ENGINE, DEFAULT_PYTHON_ENGINE):
        if candidate.is_file():
            return [str(candidate), "--electron"], str(candidate.parent)
    interpreter = python or sys.executable or "python"
    return [interpreter, "-m", "app", "--electron"], str(ROOT)


def _pump_lines(stream, sink):
    try:
        for line in iter(stream.readline, ""):
            sink.put(line)
    except Exception:
        pass
    finally:
        try:
            sink.put(None)
        except Exception:
            pass


def _pump_stderr(stream, bucket):
    try:
        for line in iter(stream.readline, ""):
            bucket.append(line)
            if len(bucket) > 200:
                del bucket[:-100]
            try:
                _log_err("mesin: " + line.rstrip("\r\n"))
            except Exception:
                pass
    except Exception:
        pass


def read_ready(proc, timeout=90.0):
    """Read stdout until the ready JSON line or process exit."""
    lines: queue.Queue = queue.Queue()
    threading.Thread(target=_pump_lines, args=(proc.stdout, lines),
                     daemon=True).start()
    started = time.monotonic()
    deadline = started + timeout
    last_note = started
    while True:
        now = time.monotonic()
        remaining = deadline - now
        if remaining <= 0:
            raise TimeoutError(f"mesin tidak mengirim ready dalam {timeout:g} detik")
        try:
            line = lines.get(timeout=min(0.5, remaining))
        except queue.Empty:
            if proc.poll() is not None:
                raise RuntimeError(f"mesin berhenti sebelum ready (kode {proc.returncode})")
            now = time.monotonic()
            if now - last_note >= READY_HEARTBEAT_SECONDS:
                _log(f"menunggu ready ({now - started:.0f}/{timeout:g} dtk)")
                last_note = now
            continue
        if line is None:
            raise RuntimeError(f"mesin berhenti sebelum ready (kode {proc.poll()})")
        payload = parse_ready(line)
        if payload is not None:
            _log("menerima baris ready")
            return payload
        if line.strip():
            _log(f"stdout mesin: {line.rstrip()}")


def _http(opener, url, *, method="GET", payload=None, timeout=180):
    data = None
    headers = {"Accept": "*/*"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
    path = urllib.parse.urlsplit(url).path or "/"
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        raise RuntimeError(f"{method} {url} -> HTTP {exc.code}: "
                           f"{body[:500].decode('utf-8', 'replace')}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise RuntimeError(
                f"{method} {path} timeout setelah {timeout:g} detik") from exc
        raise RuntimeError(f"{method} {path} gagal: {exc.reason}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise RuntimeError(
            f"{method} {path} timeout setelah {timeout:g} detik") from exc


def engine_env(data_dir) -> dict[str, str]:
    """Environment for the engine: temp data, no overrides, trace enabled."""
    env = dict(os.environ)
    env.update({
        "YURLAPS_DATA": str(data_dir),
        "PYTHONUNBUFFERED": "1",
        "YURLAPS_ELECTRON": "1",
        "YURLAPS_TTS_TRACE": "1",
    })
    for override in ("YURLAPS_TTS_ASSETS", "YURLAPS_TTS_BUNDLED",
                     "YURLAPS_TTS_DIR", "YURLAPS_TTS_CACHE"):
        env.pop(override, None)
    return env


def stop_engine(proc, timeout=20.0):
    """Close stdin and wait for the engine to exit cleanly."""
    if proc.poll() is None:
        try:
            if proc.stdin:
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            raise RuntimeError("mesin tidak berhenti saat stdin ditutup")


def run_smoke(engine=None, python=None, timeout=90.0) -> None:
    argv, cwd = engine_command(engine, python)
    _log(f"Menjalankan mesin: {' '.join(argv)}")
    with tempfile.TemporaryDirectory(prefix="yurlaps-supertonic-smoke-") as data_dir:
        env = engine_env(data_dir)
        proc = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        stderr_lines: list[str] = []
        threading.Thread(target=_pump_stderr,
                         args=(proc.stderr, stderr_lines),
                         daemon=True).start()
        try:
            ready = read_ready(proc, timeout=timeout)
            host = str(ready.get("host") or "127.0.0.1")
            port = int(ready.get("port") or 0)
            if not port:
                raise RuntimeError(f"ready tidak memuat port: {ready}")
            base = f"http://{host}:{port}"
            token = str(ready.get("token") or "").strip()
            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(jar))
            if token:
                _log("POST /api/session (menukar token sesi)")
                status, _headers, body = _http(
                    opener, base + "/api/session", method="POST",
                    payload={"token": token}, timeout=SESSION_TIMEOUT)
                if status != 200:
                    raise RuntimeError(f"/api/session -> HTTP {status}")
                if not any(cookie.name == "yurlaps_token" for cookie in jar):
                    raise RuntimeError("cookie sesi yurlaps_token tidak tersimpan")
                _log("sesi lokal siap")

            _log("GET /api/tts/status")
            status, _headers, body = _http(
                opener, base + "/api/tts/status", timeout=STATUS_TIMEOUT)
            if status != 200:
                raise RuntimeError(f"/api/tts/status -> HTTP {status}")
            info = json.loads(body.decode("utf-8"))
            runtime = info.get("runtime") if isinstance(info, dict) else None
            if not isinstance(runtime, dict):
                raise RuntimeError(f"status TTS tidak memuat runtime: {info}")
            if not runtime.get("available"):
                raise RuntimeError(
                    "Supertonic tidak tersedia di mesin: " + json.dumps(runtime))
            if runtime.get("detail") != "Supertonic siap dipakai":
                raise RuntimeError(
                    "Detail status Supertonic tidak sesuai: "
                    + json.dumps(runtime.get("detail")))
            voices = info.get("voices") if isinstance(info, dict) else None
            if not isinstance(voices, list) or len(voices) != len(VOICE_IDS):
                raise RuntimeError(
                    f"Katalog suara Supertonic harus {len(VOICE_IDS)} suara: "
                    + json.dumps(voices))
            voice_ids = tuple(
                voice.get("id") if isinstance(voice, dict) else None
                for voice in voices)
            if voice_ids != VOICE_IDS:
                raise RuntimeError(
                    "Urutan suara Supertonic tidak sesuai: "
                    + json.dumps(voice_ids))
            bank = info.get("bank") if isinstance(info, dict) else None
            if not isinstance(bank, dict) or not bank.get("ready"):
                raise RuntimeError(
                    "Bank pengumuman Supertonic belum siap: "
                    + json.dumps(bank))
            if not info.get("bank_version"):
                raise RuntimeError(
                    "Status TTS tidak memuat bank_version: " + json.dumps(info))
            _log("OK: /api/tts/status melaporkan Supertonic siap dipakai "
                 f"dengan {len(voices)} suara dan bank siap")

            for voice, language, text in SYNTH_CASES:
                _log(f"POST /api/tts/synthesize {language}/{voice} "
                     f"(timeout {SYNTH_TIMEOUT:g} dtk)")
                status, headers, wav = _http(
                    opener, base + "/api/tts/synthesize", method="POST",
                    payload={"text": text, "language": language,
                             "voice": voice}, timeout=SYNTH_TIMEOUT)
                if status != 200:
                    raise RuntimeError(
                        f"/api/tts/synthesize ({language}/{voice}) -> "
                        f"HTTP {status}")
                if not is_wav(wav):
                    raise RuntimeError(
                        f"sintesis {language}/{voice} tidak mengembalikan WAV "
                        f"valid ({len(wav)} bytes, awal {wav[:16]!r})")
                params = wav_format(wav)
                if (params is None or params[0] != 1 or params[1] != 2
                        or params[2] != 44100 or params[3] <= 0):
                    raise RuntimeError(
                        f"format WAV {language}/{voice} tidak sesuai "
                        f"(mono 16-bit 44100 Hz): {params}")
                _log(f"OK: /api/tts/synthesize {language}/{voice} "
                     f"mengembalikan WAV {len(wav)} bytes, {params[3]} frame "
                     f"({headers.get('Content-Type', '')})")

            for voice, language, parts in ASSEMBLE_CASES:
                _log(f"POST /api/tts/assemble {language}/{voice}")
                status, headers, wav = _http(
                    opener, base + "/api/tts/assemble", method="POST",
                    payload={"parts": parts, "language": language,
                             "voice": voice}, timeout=SYNTH_TIMEOUT)
                if status != 200:
                    raise RuntimeError(
                        f"/api/tts/assemble ({language}/{voice}) -> "
                        f"HTTP {status}")
                if not is_wav(wav):
                    raise RuntimeError(
                        f"asembling {language}/{voice} tidak mengembalikan WAV "
                        f"valid ({len(wav)} bytes, awal {wav[:16]!r})")
                params = wav_format(wav)
                if (params is None or params[0] != 1 or params[1] != 2
                        or params[2] != 44100 or params[3] <= 0):
                    raise RuntimeError(
                        f"format WAV hasil asembling {language}/{voice} tidak "
                        f"sesuai (mono 16-bit 44100 Hz): {params}")
                _log(f"OK: /api/tts/assemble {language}/{voice} "
                     f"mengembalikan WAV {len(wav)} bytes, {params[3]} frame "
                     f"({headers.get('Content-Type', '')})")
        except Exception:
            tail = "".join(stderr_lines[-30:]).strip()
            if tail:
                print("--- stderr mesin (30 baris terakhir) ---",
                      file=sys.stderr)
                print(tail, file=sys.stderr)
            raise
        finally:
            try:
                stop_engine(proc)
            except Exception as exc:
                print(f"PERINGATAN: gagal menghentikan mesin: {exc}",
                      file=sys.stderr)
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Smoke test Supertonic 3 TTS pada mesin YurLaps")
    parser.add_argument("--engine", type=Path, default=None,
                        help="path YurLapsEngine.exe (default: build lokal "
                             "atau python -m app)")
    parser.add_argument("--python", default=None,
                        help="interpreter untuk mode source")
    parser.add_argument("--timeout", type=float, default=90.0,
                        help="batas waktu menunggu ready (detik)")
    args = parser.parse_args(argv)
    try:
        run_smoke(args.engine, args.python, args.timeout)
    except Exception as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        return 1
    print("OK: smoke test Supertonic 3 lulus.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
