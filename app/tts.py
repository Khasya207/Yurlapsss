"""Local Kokoro TTS runtime, English voice catalog, and synthesized-audio cache.

Kokoro is the only cloud-free TTS provider in YurLaps.  TTS is English-only:
English Kokoro voices and English announcement templates are used even when
legacy Indonesian-style settings or content are passed (``id-ID`` maps to
``en-US``).  The browser asks ``/api/tts/synthesize`` for a WAV and falls back
to an English browser voice only when the local Kokoro runtime fails.
"""
from __future__ import annotations

import array
import hashlib
import importlib
import importlib.util
import io
import os
import re
import shutil
import sys
import threading
import uuid
import wave
from pathlib import Path
from typing import Any, Optional

from .config import app_root, default_data_dir

TTS_LANGUAGE = "en-US"
SUPPORTED_LANGUAGES = (TTS_LANGUAGE,)
LANGUAGE_NAMES = {TTS_LANGUAGE: "English"}
DEFAULT_VOICE = "af_heart"

KOKORO_MODULE = "kokoro_onnx"
KOKORO_MODEL_FILE = "kokoro-v1.0.int8.onnx"
KOKORO_VOICES_FILE = "voices-v1.0.bin"

MAX_TTS_TEXT_LENGTH = 600
CACHE_MAX_FILES = 400
CACHE_MAX_BYTES = 200 * 1024 * 1024

_RATE_MIN = 0.5
_RATE_MAX = 2.0

# Built-in Kokoro English voices.  The browser renders the catalog directly
# and saves the chosen id in ``cfg.tts_voice``.
VOICE_CATALOG = (
    {"id": "af_heart", "name": "Heart", "gender": "female"},
    {"id": "af_bella", "name": "Bella", "gender": "female"},
    {"id": "am_michael", "name": "Michael", "gender": "male"},
    {"id": "am_adam", "name": "Adam", "gender": "male"},
    {"id": "bf_emma", "name": "Emma", "gender": "female"},
    {"id": "bm_george", "name": "George", "gender": "male"},
)

_SYNTH_LOCK = threading.Lock()
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_CACHE: Optional[dict] = None
_ENGINE_LOCK = threading.Lock()
_ENGINE: Any = None
_ENGINE_KEY: Optional[tuple] = None


class TTSError(ValueError):
    """Safe, operator-facing TTS error (translated by the API layer)."""


# --------------------------------------------------------------------------
# Language and folders
# --------------------------------------------------------------------------
def parse_tts_language(value: Any) -> str:
    """Return the canonical TTS locale (always ``en-US``) or raise.

    Legacy Indonesian values (``id-ID``/``id``/``id_ID``) and English values
    map to English; anything else is rejected.
    """
    text = str(value or "").strip().lower().replace("_", "-")
    if text.startswith("en") or text.startswith("id"):
        return TTS_LANGUAGE
    raise TTSError("Bahasa TTS hanya mendukung bahasa Inggris (en-US)")


def normalize_tts_language(value: Any) -> str:
    try:
        return parse_tts_language(value)
    except TTSError:
        return TTS_LANGUAGE


def _tts_root() -> Path:
    override = (os.environ.get("YURLAPS_TTS_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    return default_data_dir() / "tts"


def assets_dir() -> Path:
    override = (os.environ.get("YURLAPS_TTS_ASSETS") or "").strip()
    return Path(override).expanduser() if override else _tts_root() / "kokoro"


def cache_dir() -> Path:
    env = (os.environ.get("YURLAPS_TTS_CACHE") or "").strip()
    return Path(env).expanduser() if env else _tts_root() / "cache"


def model_path(directory: Optional[Path] = None) -> Path:
    folder = Path(directory) if directory is not None else assets_dir()
    return folder / KOKORO_MODEL_FILE


def voices_path(directory: Optional[Path] = None) -> Path:
    folder = Path(directory) if directory is not None else assets_dir()
    return folder / KOKORO_VOICES_FILE


def bundled_assets_dir() -> Path:
    """Folder aset Kokoro bawaan yang ikut paket aplikasi."""
    override = (os.environ.get("YURLAPS_TTS_BUNDLED") or "").strip()
    if override:
        return Path(override).expanduser()
    candidates = [Path(__file__).resolve().parent / "tts_voices"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "app" / "tts_voices")
    root = app_root()
    candidates.extend([root / "app" / "tts_voices",
                       root / "_internal" / "app" / "tts_voices"])
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def ensure_bundled_assets(target_dir: Optional[Path] = None) -> list[str]:
    """Salin aset Kokoro bawaan yang belum ada ke folder data pengguna.

    File pengguna dengan nama sama tidak pernah ditimpa.  Fungsi ini idempoten;
    daftar nama file yang baru disalin dikembalikan untuk diagnosis/test.
    """
    source_dir = bundled_assets_dir()
    if not source_dir.is_dir():
        return []
    destination = Path(target_dir) if target_dir is not None else assets_dir()
    destination.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for filename in (KOKORO_MODEL_FILE, KOKORO_VOICES_FILE):
        source = source_dir / filename
        target = destination / filename
        if not source.is_file() or target.exists():
            continue
        temp = target.with_name(
            target.name + "." + uuid.uuid4().hex[:8] + ".tmp")
        try:
            shutil.copyfile(source, temp)
            if target.exists():
                temp.unlink(missing_ok=True)
                continue
            temp.replace(target)
            copied.append(target.name)
        except OSError:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    return copied


# --------------------------------------------------------------------------
# Voice catalog and selection
# --------------------------------------------------------------------------
def voice_catalog() -> list[dict]:
    return [{
        "id": item["id"],
        "name": item["name"],
        "gender": item["gender"],
        "language": TTS_LANGUAGE,
        "language_name": LANGUAGE_NAMES[TTS_LANGUAGE],
        "default": item["id"] == DEFAULT_VOICE,
    } for item in VOICE_CATALOG]


def get_voice(voice_id: str) -> dict:
    wanted = str(voice_id or "").strip()
    if wanted:
        for voice in voice_catalog():
            if voice["id"] == wanted:
                return voice
    raise TTSError("Voice Kokoro tidak ditemukan")


def selected_voice_id(cfg: Any = None) -> str:
    """Return the configured voice id, falling back to the built-in default."""
    wanted = str(getattr(cfg, "tts_voice", "") or "").strip() if cfg is not None else ""
    if wanted and any(item["id"] == wanted for item in VOICE_CATALOG):
        return wanted
    return DEFAULT_VOICE


def _clamp_rate(value: Any) -> float:
    try:
        rate = float(value)
    except (TypeError, ValueError):
        rate = 1.0
    if rate != rate:                       # NaN
        rate = 1.0
    return max(_RATE_MIN, min(_RATE_MAX, rate))


# --------------------------------------------------------------------------
# Kokoro runtime
# --------------------------------------------------------------------------
def _module_installed() -> bool:
    try:
        return importlib.util.find_spec(KOKORO_MODULE) is not None
    except Exception:
        return False


def runtime_info(refresh: bool = False) -> dict:
    global _RUNTIME_CACHE
    with _RUNTIME_LOCK:
        if _RUNTIME_CACHE is not None and not refresh:
            return dict(_RUNTIME_CACHE)
        module = _module_installed()
        model_ok = model_path().is_file()
        voices_ok = voices_path().is_file()
        available = bool(module and model_ok and voices_ok)
        if not module:
            detail = "Mesin Kokoro belum terpasang"
        elif not model_ok:
            detail = "Model Kokoro belum tersedia"
        elif not voices_ok:
            detail = "File voice Kokoro belum tersedia"
        else:
            detail = "Kokoro siap dipakai"
        info = {
            "available": available,
            "module": module,
            "model": model_ok,
            "voices": voices_ok,
            "detail": detail,
        }
        _RUNTIME_CACHE = info
        return dict(info)


def _reset_runtime_for_tests() -> None:
    """Test helper: drop cached runtime/engine state."""
    global _RUNTIME_CACHE, _ENGINE, _ENGINE_KEY
    with _RUNTIME_LOCK:
        _RUNTIME_CACHE = None
    with _ENGINE_LOCK:
        _ENGINE = None
        _ENGINE_KEY = None


def _load_engine() -> Any:
    """Import ``kokoro_onnx`` and lazily construct ``Kokoro(model, voices)``."""
    global _ENGINE, _ENGINE_KEY
    with _ENGINE_LOCK:
        module_file = model_path()
        voices_file = voices_path()
        if not _module_installed():
            raise TTSError("Mesin Kokoro belum terpasang")
        if not module_file.is_file():
            raise TTSError("Model Kokoro belum tersedia")
        if not voices_file.is_file():
            raise TTSError("File voice Kokoro belum tersedia")
        try:
            key = (str(module_file.resolve()), module_file.stat().st_mtime_ns,
                   str(voices_file.resolve()), voices_file.stat().st_mtime_ns)
        except OSError:
            raise TTSError("Model Kokoro belum tersedia")
        if _ENGINE is not None and _ENGINE_KEY == key:
            return _ENGINE
        try:
            module = importlib.import_module(KOKORO_MODULE)
            engine_cls = getattr(module, "Kokoro", None)
            if engine_cls is None:
                raise TTSError("Mesin Kokoro belum terpasang")
            engine = engine_cls(str(module_file), str(voices_file))
        except TTSError:
            raise
        except Exception as exc:
            raise TTSError("Kokoro gagal dimuat: " + str(exc)[:200])
        _ENGINE = engine
        _ENGINE_KEY = key
        return engine


def _samples_to_wav(samples: Any, sample_rate: Any) -> bytes:
    """Convert Kokoro float samples into mono 16-bit PCM WAV bytes."""
    try:
        rate = int(sample_rate)
    except (TypeError, ValueError):
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    if not 8000 <= rate <= 192000:
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    if samples is None:
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    try:
        # Kokoro returns a numpy float array; iterating avoids a hard numpy
        # import here and works with plain lists/generators in tests too.
        pcm = array.array("h")
        append = pcm.append
        count = 0
        for sample in samples:
            value = float(sample)
            if value != value:             # NaN → silence
                value = 0.0
            if value > 1.0:
                value = 1.0
            elif value < -1.0:
                value = -1.0
            append(int(round(value * 32767.0)))
            count += 1
    except TTSError:
        raise
    except Exception:
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    if count <= 0:
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    if sys.byteorder == "big":
        pcm.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(pcm.tobytes())
    data = buffer.getvalue()
    if len(data) <= 44 or data[:4] != b"RIFF":
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    return data


def _synthesize_uncached(text: str, voice_id: str, rate: float) -> bytes:
    engine = _load_engine()
    speed = _clamp_rate(rate)
    try:
        result = engine.create(text, voice=voice_id, speed=speed, lang="en-us")
    except Exception as exc:
        raise TTSError("Kokoro gagal membuat suara: " + str(exc)[:200])
    if not isinstance(result, (tuple, list)) or len(result) < 2:
        raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
    samples, sample_rate = result[0], result[1]
    return _samples_to_wav(samples, sample_rate)


# --------------------------------------------------------------------------
# Cache and synthesis
# --------------------------------------------------------------------------
def _cache_filename(voice_id: str, rate: float, text: str) -> str:
    voice_hash = hashlib.sha256(voice_id.encode("utf-8")).hexdigest()[:12]
    payload = f"{rate:.2f}\n{text}".encode("utf-8")
    return voice_hash + "-" + hashlib.sha256(payload).hexdigest()[:32] + ".wav"


def _prune_cache() -> None:
    folder = cache_dir()
    if not folder.is_dir():
        return
    files = []
    total = 0
    for item in folder.glob("*.wav"):
        try:
            stat = item.stat()
        except OSError:
            continue
        files.append((stat.st_mtime, stat.st_size, item))
        total += stat.st_size
    if len(files) <= CACHE_MAX_FILES and total <= CACHE_MAX_BYTES:
        return
    files.sort(key=lambda row: row[0])
    count = len(files)
    for _, size, item in files:
        if count <= CACHE_MAX_FILES and total <= CACHE_MAX_BYTES:
            break
        try:
            item.unlink()
            total -= size
            count -= 1
        except OSError:
            pass


def _valid_wav(data: Any) -> bool:
    return (isinstance(data, (bytes, bytearray))
            and len(data) > 44 and data[:4] == b"RIFF")


def synthesize(text: str, voice_id: Optional[str] = None,
               rate: float = 1.0) -> bytes:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        raise TTSError("Teks TTS kosong")
    if len(text) > MAX_TTS_TEXT_LENGTH:
        raise TTSError("Teks TTS terlalu panjang")
    voice = get_voice(voice_id or DEFAULT_VOICE)
    rate_value = _clamp_rate(rate)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / _cache_filename(voice["id"], rate_value, text)
    if target.is_file():
        try:
            data = target.read_bytes()
            if _valid_wav(data):
                return data
        except OSError:
            pass
    with _SYNTH_LOCK:
        if target.is_file():
            try:
                data = target.read_bytes()
                if _valid_wav(data):
                    return data
            except OSError:
                pass
        data = _synthesize_uncached(text, voice["id"], rate_value)
        if not _valid_wav(data):
            raise TTSError("Kokoro tidak menghasilkan audio WAV yang valid")
        tmp = target.with_name(target.name + "." + uuid.uuid4().hex[:8] + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        _prune_cache()
        return data


def synthesize_for_language(text: str, cfg: Any, language: Any = TTS_LANGUAGE,
                            voice_id: Optional[str] = None) -> tuple[bytes, dict]:
    parse_tts_language(language)
    chosen = voice_id or selected_voice_id(cfg)
    voice = get_voice(chosen)
    rate = _clamp_rate(getattr(cfg, "tts_rate", 1.0))
    data = synthesize(text, voice["id"], rate)
    return data, voice


def status(cfg: Any = None) -> dict:
    runtime = runtime_info(refresh=True)
    voices = voice_catalog()
    return {
        "language": TTS_LANGUAGE,
        "runtime": runtime,
        "voices": voices,
        "default_voice": DEFAULT_VOICE,
        "selected": selected_voice_id(cfg),
    }
