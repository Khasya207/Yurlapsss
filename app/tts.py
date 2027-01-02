"""Local offline Supertonic 3 TTS runtime, voice catalog, and audio cache.

Supertonic is the only cloud-free TTS provider in YurLaps.  It supports
Indonesian (``id-ID``) and English (``en-US``) announcements with ten
built-in voices (``F1``–``F5`` and ``M1``–``M5``).  The browser asks
``/api/tts/synthesize`` for a WAV and falls back to a matching-locale
browser voice only when the local Supertonic runtime fails.
"""
from __future__ import annotations

import array
import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import sys
import threading
import time
import traceback
import unicodedata
import uuid
import wave
from pathlib import Path
from typing import Any, Optional

from .config import app_root, default_data_dir

TTS_LANGUAGE = "id-ID"
SUPPORTED_LANGUAGES = ("id-ID", "en-US")
LANGUAGE_NAMES = {
    "id-ID": "Bahasa Indonesia",
    "en-US": "English",
}
DEFAULT_VOICE = "M1"

SUPERTONIC_MODULE = "supertonic"
SUPERTONIC_MODEL = "supertonic-3"
SUPERTONIC_TOTAL_STEPS = 8

# All files that must exist beside one another for Supertonic 3 to run.
MODEL_ASSET_FILES = (
    "LICENSE",
    "onnx/duration_predictor.onnx",
    "onnx/text_encoder.onnx",
    "onnx/tts.json",
    "onnx/unicode_indexer.json",
    "onnx/vector_estimator.onnx",
    "onnx/vocoder.onnx",
)
VOICE_ASSET_FILES = tuple(
    f"voice_styles/{voice_id}.json"
    for voice_id in ("F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5")
)
REQUIRED_ASSET_FILES = MODEL_ASSET_FILES + VOICE_ASSET_FILES

MAX_TTS_TEXT_LENGTH = 600
CACHE_MAX_FILES = 400
CACHE_MAX_BYTES = 200 * 1024 * 1024

_RATE_MIN = 0.7
# Supertonic pronunciation becomes unclear above normal speed; cap at 1.0.
_RATE_MAX = 1.0

# Built-in Supertonic 3 voices.  The browser renders the catalog directly
# and saves the chosen id in ``cfg.tts_voice``.
VOICE_CATALOG = (
    {"id": "F1", "name": "Wanita 1", "gender": "female"},
    {"id": "F2", "name": "Wanita 2", "gender": "female"},
    {"id": "F3", "name": "Wanita 3", "gender": "female"},
    {"id": "F4", "name": "Wanita 4", "gender": "female"},
    {"id": "F5", "name": "Wanita 5", "gender": "female"},
    {"id": "M1", "name": "Pria 1", "gender": "male"},
    {"id": "M2", "name": "Pria 2", "gender": "male"},
    {"id": "M3", "name": "Pria 3", "gender": "male"},
    {"id": "M4", "name": "Pria 4", "gender": "male"},
    {"id": "M5", "name": "Pria 5", "gender": "male"},
)

_SYNTH_LOCK = threading.Lock()
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_CACHE: Optional[dict] = None
_ENGINE_LOCK = threading.Lock()
_ENGINE: Any = None
_ENGINE_KEY: Optional[tuple] = None
_TRACE_STARTED = time.monotonic()


class TTSError(ValueError):
    """Safe, operator-facing TTS error (translated by the API layer)."""


# --------------------------------------------------------------------------
# Optional runtime trace (hidden behind YURLAPS_TTS_TRACE=1 for CI/debugging)
# --------------------------------------------------------------------------
def _trace_enabled() -> bool:
    return (os.environ.get("YURLAPS_TTS_TRACE") or "").strip().lower() in (
        "1", "true", "yes", "on")


def _trace(stage: str, detail: str = "") -> None:
    """Write one gated progress line to stderr without changing behavior."""
    if not _trace_enabled():
        return
    try:
        elapsed = time.monotonic() - _TRACE_STARTED
        line = f"[tts +{elapsed:.2f}s] {stage}"
        if detail:
            line += ": " + detail
        print(line, file=sys.stderr, flush=True)
    except Exception:
        pass


def _engine_versions(module: Any) -> str:
    """Describe loaded SDK/ORT versions for trace output (no extra imports)."""
    try:
        parts = ["supertonic=" + str(getattr(module, "__version__", "?"))]
        onnxruntime = sys.modules.get("onnxruntime")
        if onnxruntime is None:
            parts.append("onnxruntime=tidak termuat")
        else:
            parts.append("onnxruntime=" +
                         str(getattr(onnxruntime, "__version__", "?")))
            try:
                providers = ",".join(onnxruntime.get_available_providers())
            except Exception:
                providers = "?"
            parts.append("providers=[" + providers + "]")
        return " ".join(parts)
    except Exception:
        return "versi tidak diketahui"


def _module_detail(module: Any) -> str:
    """Short module location/version detail for per-import trace lines."""
    parts = []
    try:
        version = getattr(module, "__version__", None)
        if version is not None:
            parts.append("versi=" + str(version))
        path = getattr(module, "__file__", None)
        if path:
            parts.append("file=" + str(path))
    except Exception:
        pass
    return " ".join(parts)


def _trace_import(name: str) -> Any:
    """Trace-gated import of one dependency (never used untraced)."""
    started = time.monotonic()
    _trace(f"impor {name} mulai")
    module = importlib.import_module(name)
    elapsed = time.monotonic() - started
    detail = f"{elapsed:.2f}s"
    extra = _module_detail(module)
    if extra:
        detail += " " + extra
    _trace(f"impor {name} selesai", detail)
    return module


def _trace_environment() -> None:
    """Trace the interpreter/bundle layout to diagnose frozen-app hangs."""
    try:
        detail = (
            f"python={sys.version.split()[0]} platform={sys.platform} "
            f"frozen={bool(getattr(sys, 'frozen', False))} "
            f"exe={sys.executable} cwd={os.getcwd()} "
            f"sys_path_entries={len(sys.path)}"
        )
    except Exception:
        detail = "tidak diketahui"
    _trace("lingkungan", detail)


def _trace_dll_candidates() -> None:
    """Trace whether ONNX Runtime/NumPy DLLs are present in the bundle."""
    parts = []
    try:
        base = getattr(sys, "_MEIPASS", None)
        if base:
            root = Path(base)
            for relative in (
                "onnxruntime/capi/onnxruntime_pybind11_state.pyd",
                "onnxruntime/capi/onnxruntime.dll",
                "onnxruntime/capi/onnxruntime_providers_shared.dll",
                "onnxruntime.dll",
            ):
                target = root / relative
                parts.append(f"{relative}="
                             f"{'ada' if target.is_file() else 'tidak'}")
            for relative in ("numpy.libs", "_soundfile_data"):
                folder = root / relative
                if folder.is_dir():
                    names = sorted(item.name for item in folder.glob("*.dll"))
                    parts.append(f"{relative}=[{','.join(names)}]")
        system_root = os.environ.get("SystemRoot") or r"C:\Windows"
        system_ort = Path(system_root) / "System32" / "onnxruntime.dll"
        parts.append("System32/onnxruntime.dll="
                     f"{'ada' if system_ort.is_file() else 'tidak'}")
    except Exception as exc:
        parts.append(f"gagal={type(exc).__name__}")
    _trace("kandidat DLL", " ".join(parts) or "tidak ada data")


def _dump_thread_stacks(label: str) -> None:
    """Dump Python stacks of all other threads when a trace watchdog fires."""
    try:
        names = {thread.ident: thread.name for thread in threading.enumerate()}
        current = threading.get_ident()
        for ident, frame in list(sys._current_frames().items()):
            if ident == current:
                continue
            stack = "".join(traceback.format_stack(frame)).strip()
            _trace(f"stack {names.get(ident, '?')} ({label})",
                   "\n" + stack)
    except Exception:
        pass


def _start_trace_watchdog(label: str, interval: float = 15.0):
    """Start a daemon stack dumper under trace; returns an idempotent stop."""
    if not _trace_enabled():
        return lambda: None
    stop = threading.Event()

    def run() -> None:
        elapsed = 0.0
        while not stop.wait(interval):
            elapsed += interval
            _trace(f"watchdog {label} belum selesai setelah {elapsed:.0f} dtk")
            _dump_thread_stacks(label)

    threading.Thread(target=run, name="tts-trace-watchdog",
                     daemon=True).start()
    return stop.set


def _import_engine_module() -> Any:
    """Import ``supertonic``; trace mode imports dependencies stepwise."""
    if not _trace_enabled():
        return importlib.import_module(SUPERTONIC_MODULE)
    for dependency in ("numpy", "onnxruntime"):
        _trace_import(dependency)
    started = time.monotonic()
    _trace("impor supertonic mulai")
    module = importlib.import_module(SUPERTONIC_MODULE)
    elapsed = time.monotonic() - started
    _trace("impor supertonic selesai",
           f"{elapsed:.2f}s " + _engine_versions(module))
    return module


# --------------------------------------------------------------------------
# Language and folders
# --------------------------------------------------------------------------
def parse_tts_language(value: Any) -> str:
    """Return the canonical TTS locale (``id-ID`` or ``en-US``) or raise.

    Accepts ``id``/``id-ID`` and ``en``/``en-US`` (case-insensitive and with
    underscores); anything else is rejected.
    """
    text = str(value or "").strip().lower().replace("_", "-")
    if text in ("id", "id-id"):
        return "id-ID"
    if text in ("en", "en-us"):
        return "en-US"
    raise TTSError(
        "Bahasa TTS hanya mendukung bahasa Indonesia (id-ID) dan Inggris (en-US)")


def normalize_tts_language(value: Any) -> str:
    try:
        return parse_tts_language(value)
    except TTSError:
        return TTS_LANGUAGE


def sdk_language(language: Any) -> str:
    """Map a canonical YurLaps locale to the Supertonic SDK language code."""
    canonical = parse_tts_language(language)
    return "id" if canonical == "id-ID" else "en"


def _tts_root() -> Path:
    override = (os.environ.get("YURLAPS_TTS_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    return default_data_dir() / "tts"


def _assets_complete(folder: Path) -> bool:
    try:
        return all((folder / relative).is_file()
                   for relative in REQUIRED_ASSET_FILES)
    except OSError:
        return False


def _bundled_assets_candidates() -> list[Path]:
    candidates = [Path(__file__).resolve().parent / "tts_voices"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "app" / "tts_voices")
    root = app_root()
    candidates.extend([
        root / "app" / "tts_voices",
        root / "_internal" / "app" / "tts_voices",
    ])
    return candidates


def bundled_assets_dir() -> Optional[Path]:
    """Return the first complete bundled Supertonic asset folder, if any."""
    for candidate in _bundled_assets_candidates():
        if _assets_complete(candidate):
            return candidate
    return None


def assets_dir() -> Path:
    override = (os.environ.get("YURLAPS_TTS_ASSETS") or "").strip()
    if override:
        return Path(override).expanduser()
    bundled_override = (os.environ.get("YURLAPS_TTS_BUNDLED") or "").strip()
    if bundled_override:
        return Path(bundled_override).expanduser()
    bundled = bundled_assets_dir()
    if bundled is not None:
        return bundled
    return _tts_root() / "supertonic"


def cache_dir() -> Path:
    env = (os.environ.get("YURLAPS_TTS_CACHE") or "").strip()
    return Path(env).expanduser() if env else _tts_root() / "cache"


def model_path(directory: Optional[Path] = None) -> Path:
    folder = Path(directory) if directory is not None else assets_dir()
    return folder / "onnx" / "vector_estimator.onnx"


# --------------------------------------------------------------------------
# Text sanitizing for the model vocabulary
# --------------------------------------------------------------------------
_TTS_CHAR_REPLACEMENTS = {
    "\u2013": "-", "\u2011": "-", "\u2014": "-", "\u00af": " ",
    "_": " ", "\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'",
    "\u00b4": "'", "`": "'", "[": " ", "]": " ", "|": " ", "/": " ",
    "#": " ", "\u2192": " ", "\u2190": " ", "@": " ", "\\": " ",
    "\u00a9": " ", "\u2665": " ", "\u2606": " ", "\u2661": " ",
    "\u200b": "", "\u200c": "", "\u200d": "", "\u2060": "", "\ufeff": "",
}
_TTS_SAFE_PUNCTUATION = frozenset(".,;:!?'\"()-+=%&*<>^~{}")
_VARIATION_SELECTORS = frozenset(
    [chr(code) for code in range(0xFE00, 0xFE10)]
    + [chr(code) for code in range(0xE0100, 0xE01F0)]
)
_INDEXER_SUPPORTED_LOCK = threading.Lock()
_INDEXER_SUPPORTED_CACHE: dict[str, tuple[int, frozenset[str]]] = {}


def _indexer_supported_chars() -> Optional[frozenset[str]]:
    """Karakter yang benar-benar punya indeks di model, jika aset tersedia."""
    path = assets_dir() / "onnx" / "unicode_indexer.json"
    try:
        stat = path.stat()
    except OSError:
        return None
    key = str(path)
    with _INDEXER_SUPPORTED_LOCK:
        cached = _INDEXER_SUPPORTED_CACHE.get(key)
        if cached and cached[0] == stat.st_mtime_ns:
            return cached[1]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list) or len(raw) < 128:
            return None
        supported = frozenset(
            chr(index) for index, mapped in enumerate(raw[:0x110000])
            if isinstance(mapped, int) and not isinstance(mapped, bool)
            and mapped >= 0
        )
    except (OSError, ValueError, TypeError):
        return None
    if not supported:
        return None
    with _INDEXER_SUPPORTED_LOCK:
        _INDEXER_SUPPORTED_CACHE[key] = (stat.st_mtime_ns, supported)
    return supported


def _fallback_tts_char_allowed(ch: str) -> bool:
    if ch in _TTS_SAFE_PUNCTUATION:
        return True
    category = unicodedata.category(ch)
    return category.startswith(("L", "N")) or category in ("Mn", "Mc")


def sanitize_tts_text(text: Any) -> str:
    """Buang karakter yang tidak didukung model agar tidak jadi suara aneh.

    Supertonic tidak menormalisasi angka; pembersihan ini hanya menyisakan
    huruf, angka, tanda baca aman, dan tanda diakritik yang ada di kosakata
    model. Spasi dirapikan agar kata tidak menempel setelah simbol dibuang.
    """
    raw = unicodedata.normalize("NFKD", str(text or ""))
    supported = _indexer_supported_chars()
    pieces: list[str] = []
    for ch in raw:
        if ch in _VARIATION_SELECTORS:
            continue
        replacement = _TTS_CHAR_REPLACEMENTS.get(ch)
        if replacement is not None:
            pieces.append(replacement)
            continue
        if ch.isspace():
            pieces.append(" ")
            continue
        category = unicodedata.category(ch)
        if category.startswith("C") or category in ("Zl", "Zp"):
            continue
        if supported is not None:
            pieces.append(ch if ch in supported else " ")
        elif _fallback_tts_char_allowed(ch):
            pieces.append(ch)
        else:
            pieces.append(" ")
    cleaned = re.sub(r"\s+", " ", "".join(pieces)).strip()
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return cleaned


def voices_path(directory: Optional[Path] = None) -> Path:
    folder = Path(directory) if directory is not None else assets_dir()
    return folder / "voice_styles" / "M1.json"


# --------------------------------------------------------------------------
# Voice catalog and selection
# --------------------------------------------------------------------------
def voice_catalog() -> list[dict]:
    return [{
        "id": item["id"],
        "name": item["name"],
        "gender": item["gender"],
        "default": item["id"] == DEFAULT_VOICE,
    } for item in VOICE_CATALOG]


def get_voice(voice_id: str) -> dict:
    wanted = str(voice_id or "").strip()
    if wanted:
        for voice in voice_catalog():
            if voice["id"] == wanted:
                return voice
    raise TTSError("Suara Supertonic tidak ditemukan")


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
# Supertonic runtime
# --------------------------------------------------------------------------
def _module_installed() -> bool:
    try:
        return importlib.util.find_spec(SUPERTONIC_MODULE) is not None
    except Exception:
        return False


def _assets_present(folder: Path) -> tuple[bool, bool]:
    model_ok = all((folder / relative).is_file()
                   for relative in MODEL_ASSET_FILES)
    voices_ok = all((folder / relative).is_file()
                    for relative in VOICE_ASSET_FILES)
    return model_ok, voices_ok


def runtime_info(refresh: bool = False) -> dict:
    global _RUNTIME_CACHE
    with _RUNTIME_LOCK:
        if _RUNTIME_CACHE is not None and not refresh:
            return dict(_RUNTIME_CACHE)
        module = _module_installed()
        model_ok, voices_ok = _assets_present(assets_dir())
        available = bool(module and model_ok and voices_ok)
        if not module:
            detail = "Mesin Supertonic belum terpasang"
        elif not model_ok:
            detail = "Model Supertonic belum tersedia"
        elif not voices_ok:
            detail = "File suara Supertonic belum tersedia"
        else:
            detail = "Supertonic siap dipakai"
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
    """Import ``supertonic`` and lazily construct ``TTS(model_dir=...)``."""
    global _ENGINE, _ENGINE_KEY
    _trace("memuat engine")
    with _ENGINE_LOCK:
        folder = assets_dir()
        if not _module_installed():
            raise TTSError("Mesin Supertonic belum terpasang")
        model_ok, voices_ok = _assets_present(folder)
        if not model_ok:
            raise TTSError("Model Supertonic belum tersedia")
        if not voices_ok:
            raise TTSError("File suara Supertonic belum tersedia")
        try:
            resolved = folder.resolve()
            key = (str(resolved),) + tuple(
                (relative, (folder / relative).stat().st_mtime_ns)
                for relative in REQUIRED_ASSET_FILES)
        except OSError:
            raise TTSError("Model Supertonic belum tersedia")
        if _ENGINE is not None and _ENGINE_KEY == key:
            _trace("engine memakai cache", str(folder))
            return _ENGINE
        stop_watchdog = _start_trace_watchdog("memuat engine")
        try:
            _trace_environment()
            _trace_dll_candidates()
            module = _import_engine_module()
            engine_cls = getattr(module, "TTS", None)
            if engine_cls is None:
                raise TTSError("Mesin Supertonic belum terpasang")
            _trace("inisialisasi TTS mulai",
                   f"model={SUPERTONIC_MODEL} dir={folder}")
            engine = engine_cls(model=SUPERTONIC_MODEL, model_dir=str(folder),
                                auto_download=False)
            _trace("inisialisasi TTS selesai")
        except TTSError:
            raise
        except Exception as exc:
            _trace("engine gagal dimuat",
                   f"{type(exc).__name__}: {str(exc)[:200]}")
            raise TTSError("Supertonic gagal dimuat: " + str(exc)[:200])
        finally:
            stop_watchdog()
        _ENGINE = engine
        _ENGINE_KEY = key
        return engine


def _samples_to_wav(samples: Any, sample_rate: Any) -> bytes:
    """Convert Supertonic float samples into mono 16-bit PCM WAV bytes."""
    try:
        rate = int(sample_rate)
    except (TypeError, ValueError):
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    if not 8000 <= rate <= 192000:
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    if samples is None:
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    try:
        shape = getattr(samples, "shape", None)
        if shape is not None:
            dims = tuple(shape)
            if len(dims) != 2 or dims[0] != 1 or dims[1] <= 0:
                raise TTSError(
                    "Supertonic tidak menghasilkan audio WAV yang valid")
            row = samples[0]
        else:
            row = samples
        # Supertonic returns a numpy float array shaped (1, N); iterating
        # avoids a hard numpy import and also works with plain lists in tests.
        pcm = array.array("h")
        append = pcm.append
        count = 0
        for sample in row:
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
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    if count <= 0:
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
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
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    return data


def _synthesize_uncached(text: str, voice_id: str, rate: float,
                         language: str = TTS_LANGUAGE) -> bytes:
    _trace("sintesis mulai",
           f"voice={voice_id} lang={language} rate={rate} "
           f"chars={len(text) if isinstance(text, str) else '?'}")
    engine = _load_engine()
    speed = _clamp_rate(rate)
    lang = sdk_language(language)
    try:
        _trace("gaya suara mulai", voice_id)
        style = engine.get_voice_style(voice_id)
        _trace("gaya suara siap", voice_id)
        _trace("engine.synthesize mulai",
               f"lang={lang} steps={SUPERTONIC_TOTAL_STEPS} speed={speed:.2f}")
        result = engine.synthesize(
            text, voice_style=style, total_steps=SUPERTONIC_TOTAL_STEPS,
            speed=speed, lang=lang)
        _trace("engine.synthesize selesai",
               f"hasil={type(result).__name__}")
    except Exception as exc:
        _trace("sintesis gagal",
               f"{type(exc).__name__}: {str(exc)[:200]}")
        raise TTSError("Supertonic gagal membuat suara: " + str(exc)[:200])
    if not isinstance(result, (tuple, list)) or len(result) < 2:
        _trace("hasil sintesis tidak valid")
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    _trace("konversi WAV mulai",
           f"sample_rate={getattr(engine, 'sample_rate', None)!r}")
    data = _samples_to_wav(result[0], getattr(engine, "sample_rate", None))
    _trace("konversi WAV selesai", f"bytes={len(data)}")
    return data


# --------------------------------------------------------------------------
# Cache and synthesis
# --------------------------------------------------------------------------
def _cache_filename(voice_id: str, rate: float, text: str,
                    language: str = TTS_LANGUAGE) -> str:
    canonical = normalize_tts_language(language)
    voice_hash = hashlib.sha256(voice_id.encode("utf-8")).hexdigest()[:12]
    payload = f"{canonical}\n{rate:.2f}\n{text}".encode("utf-8")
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
               rate: float = 1.0,
               language: str = TTS_LANGUAGE) -> bytes:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        raise TTSError("Teks TTS kosong")
    text = sanitize_tts_text(text)
    if not text:
        raise TTSError("Teks TTS kosong")
    if len(text) > MAX_TTS_TEXT_LENGTH:
        raise TTSError("Teks TTS terlalu panjang")
    canonical = parse_tts_language(language)
    voice = get_voice(voice_id or DEFAULT_VOICE)
    rate_value = _clamp_rate(rate)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / _cache_filename(voice["id"], rate_value, text, canonical)
    if target.is_file():
        try:
            data = target.read_bytes()
            if _valid_wav(data):
                _trace("cache WAV dipakai", target.name)
                return data
        except OSError:
            pass
    with _SYNTH_LOCK:
        if target.is_file():
            try:
                data = target.read_bytes()
                if _valid_wav(data):
                    _trace("cache WAV dipakai", target.name)
                    return data
            except OSError:
                pass
        _trace("menyiapkan sintesis",
               f"voice={voice['id']} lang={canonical} rate={rate_value:.2f}")
        data = _synthesize_uncached(text, voice["id"], rate_value, canonical)
        if not _valid_wav(data):
            raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
        tmp = target.with_name(target.name + "." + uuid.uuid4().hex[:8] + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        _prune_cache()
        _trace("cache WAV disimpan", target.name)
        return data


def synthesize_for_language(text: str, cfg: Any,
                            language: Any = TTS_LANGUAGE,
                            voice_id: Optional[str] = None) -> tuple[bytes, dict]:
    canonical = parse_tts_language(language)
    chosen = voice_id or selected_voice_id(cfg)
    voice = get_voice(chosen)
    rate = _clamp_rate(getattr(cfg, "tts_rate", 1.0))
    _trace("permintaan sintesis",
           f"voice={voice['id']} lang={canonical} rate={rate:.2f}")
    data = synthesize(text, voice["id"], rate, canonical)
    return data, voice


def status(cfg: Any = None) -> dict:
    runtime = runtime_info(refresh=True)
    voices = voice_catalog()
    configured = getattr(cfg, "tts_language", TTS_LANGUAGE) if cfg is not None else TTS_LANGUAGE
    return {
        "language": normalize_tts_language(configured),
        "runtime": runtime,
        "voices": voices,
        "default_voice": DEFAULT_VOICE,
        "selected": selected_voice_id(cfg),
    }
