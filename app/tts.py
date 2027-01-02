"""Local offline Supertonic 3 TTS runtime, voice catalog, bank, and cache.

Supertonic is the only cloud-free TTS provider in YurLaps.  It supports
Indonesian (``id-ID``) and English (``en-US``) announcements with four
built-in voices (``F1``/``F2`` female and ``M1``/``M2`` male).  Fixed phrases,
number words, and countdown clips come from a versioned pre-rendered bank
rendered at normal speed (1.0); only driver names and missing bank clips are
synthesized at runtime.  The browser asks ``/api/tts/assemble`` for assembled
WAV audio at 1.0 and applies the configured playback rate itself.
"""
from __future__ import annotations

import array
import hashlib
import importlib
import importlib.util
import io
import json
import math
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
SUPERTONIC_HF_REVISION = "724fb5abbf5502583fb520898d45929e62f02c0b"
SUPERTONIC_TOTAL_STEPS = 8
BANK_FORMAT_VERSION = 1
BANK_DIR_NAME = "bank"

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

# Built-in Supertonic 3 voices.  The browser renders the catalog directly
# and saves the chosen id in ``cfg.tts_voice``.
VOICE_CATALOG = (
    {"id": "F1", "name": "Wanita 1", "gender": "female"},
    {"id": "F2", "name": "Wanita 2", "gender": "female"},
    {"id": "M1", "name": "Pria 1", "gender": "male"},
    {"id": "M2", "name": "Pria 2", "gender": "male"},
)
# Older configs may still hold retired voice ids; map them to the surviving
# four-voice catalog instead of resetting to the default voice.
LEGACY_VOICE_MIGRATION = {
    "F3": "F1", "F4": "F1", "F5": "F1",
    "M3": "M1", "M4": "M1", "M5": "M1",
}
VOICE_IDS = tuple(item["id"] for item in VOICE_CATALOG)
VOICE_ASSET_FILES = tuple(f"voice_styles/{voice_id}.json" for voice_id in VOICE_IDS)
REQUIRED_ASSET_FILES = MODEL_ASSET_FILES + VOICE_ASSET_FILES

MAX_TTS_TEXT_LENGTH = 600
CACHE_MAX_FILES = 400
CACHE_MAX_BYTES = 200 * 1024 * 1024

_RATE_MIN = 0.7
# Supertonic pronunciation becomes unclear above normal speed; cap at 1.0.
_RATE_MAX = 1.0

# Fixed announcement phrases rendered into the bank.  Keys are stable across
# languages and are sent by the browser/overlay cue builders.
PHRASE_CATALOG = {
    "id-ID": {
        "lap": "lap",
        "best_lap": "lap terbaik",
        "position": "posisi",
        "last_lap": "lap terakhir",
        "finished": "selesai",
        "time_up": "waktu habis",
        "race_finished": "Balapan selesai",
        "practice_end": "Waktu latihan habis",
        "sound_test": "Tes suara YurLaps",
        "seconds": "detik",
        "second": "detik",
        "minutes": "menit",
        "minute": "menit",
        "remaining": "sisa waktu",
        "transponder": "transponder",
    },
    "en-US": {
        "lap": "lap",
        "best_lap": "best lap",
        "position": "position",
        "last_lap": "last lap",
        "finished": "finished",
        "time_up": "time is up",
        "race_finished": "Race finished",
        "practice_end": "Practice time is up",
        "sound_test": "YurLaps sound test",
        "seconds": "seconds",
        "second": "second",
        "minutes": "minutes",
        "minute": "minute",
        "remaining": "remaining",
        "transponder": "transponder",
    },
}
PHRASE_KEYS = tuple(PHRASE_CATALOG[TTS_LANGUAGE].keys())

# Number vocabulary rendered as individual bank word clips.  The spelling
# itself matches ``overlay_tts.spell_number``/``time_words``.
NUMBER_WORDS = {
    "en-US": (
        "zero", "one", "two", "three", "four", "five", "six", "seven",
        "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
        "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
        "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty",
        "ninety", "hundred", "thousand", "million", "billion", "trillion",
        "minus", "point",
    ),
    "id-ID": (
        "nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh",
        "delapan", "sembilan", "sepuluh", "sebelas", "belas", "puluh",
        "ratus", "seratus", "ribu", "seribu", "juta", "miliar", "triliun",
        "minus", "koma",
    ),
}
COUNTDOWN_MAX_CLIP = 15

# Small inserted silences when concatenating bank/name clips at normal speed.
ASSEMBLE_PART_GAP_MS = 80
ASSEMBLE_WORD_GAP_MS = 30

_SYNTH_LOCK = threading.Lock()
_BANK_KEY_RE = re.compile(r"^[a-z0-9_-]+$")
_BANK_KINDS = ("phrase", "word", "countdown")
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_CACHE: Optional[dict] = None
_ENGINE_LOCK = threading.Lock()
_ENGINE: Any = None
_ENGINE_KEY: Optional[tuple] = None
_TRACE_STARTED = time.monotonic()

_WARMUP_LOCK = threading.Lock()
_WARMUP_THREAD: Optional[threading.Thread] = None
_WARMUP_KEY: Optional[tuple] = None
_WARMUP_DONE_KEY: Optional[tuple] = None
_WARMUP_ERROR = ""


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
# Versioned pre-rendered bank
# --------------------------------------------------------------------------
def bank_version() -> str:
    """Return the bank asset revision for the pinned model revision.

    Invalidated by the model name, the pinned Hugging Face revision, and the
    bank format version.  Language, voice, and phrase key form the rest of
    the path; playback speed is never part of the key.
    """
    raw = (f"{SUPERTONIC_MODEL}|{SUPERTONIC_HF_REVISION}|"
           f"bank-v{BANK_FORMAT_VERSION}")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{SUPERTONIC_MODEL}-{digest}"


def _bundled_bank_roots() -> list[Path]:
    return [candidate / BANK_DIR_NAME for candidate in _bundled_assets_candidates()]


def bundled_bank_dir() -> Optional[Path]:
    """Return the bundled bank folder for the current asset revision."""
    version = bank_version()
    for root in _bundled_bank_roots():
        folder = root / version
        try:
            if folder.is_dir():
                return folder
        except OSError:
            continue
    return None


def runtime_bank_root() -> Path:
    """Runtime bank root where lazy/missing clips are written."""
    return _tts_root() / BANK_DIR_NAME


def bank_roots() -> list[Path]:
    """Search order: bundled candidates first, then the runtime bank."""
    version = bank_version()
    roots = [root / version for root in _bundled_bank_roots()]
    roots.append(runtime_bank_root() / version)
    return roots


def runtime_bank_dir(language: Any = TTS_LANGUAGE,
                     voice_id: Optional[str] = None) -> Path:
    lang = normalize_tts_language(language)
    voice = get_voice(voice_id or DEFAULT_VOICE)["id"]
    return runtime_bank_root() / bank_version() / lang / voice


def _bank_relative(kind: str, key: Any) -> Path:
    if kind not in _BANK_KINDS:
        raise TTSError("Jenis klip bank TTS tidak valid")
    text = str(key or "")
    if not _BANK_KEY_RE.fullmatch(text):
        raise TTSError("Kunci klip bank TTS tidak valid")
    return Path(kind) / (text + ".wav")


def bank_clip_candidates(kind: str, key: Any, language: Any,
                         voice_id: Optional[str] = None) -> list[Path]:
    relative = _bank_relative(kind, key)
    lang = normalize_tts_language(language)
    voice = get_voice(voice_id or DEFAULT_VOICE)["id"]
    return [root / lang / voice / relative for root in bank_roots()]


def bank_clip_path(kind: str, key: Any, language: Any,
                   voice_id: Optional[str] = None) -> Optional[Path]:
    for candidate in bank_clip_candidates(kind, key, language, voice_id):
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def bank_read(kind: str, key: Any, language: Any,
              voice_id: Optional[str] = None) -> Optional[bytes]:
    """Read one valid WAV clip from the bundled or runtime bank."""
    for candidate in bank_clip_candidates(kind, key, language, voice_id):
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if _valid_wav(data):
            return data
    return None


def bank_write(kind: str, key: Any, language: Any, voice_id: Optional[str],
               data: bytes) -> Path:
    """Atomically write a lazy-synthesized clip into the runtime bank only."""
    if not _valid_wav(data):
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    target = runtime_bank_dir(language, voice_id) / _bank_relative(kind, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + "." + uuid.uuid4().hex[:8] + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return target


def phrase_text(language: Any, key: Any) -> str:
    lang = parse_tts_language(language)
    name = str(key or "")
    phrases = PHRASE_CATALOG[lang]
    if name not in phrases:
        raise TTSError("Bagian TTS tidak valid")
    return phrases[name]


def countdown_text(value: Any, language: Any = TTS_LANGUAGE) -> str:
    from . import overlay_tts
    return overlay_tts.countdown_words(value, language)


def static_bank_clips(language: Any) -> list[tuple[str, str, str]]:
    """Return ``(kind, key, text)`` for every fixed clip of a language."""
    lang = parse_tts_language(language)
    items: list[tuple[str, str, str]] = []
    for key, text in PHRASE_CATALOG[lang].items():
        items.append(("phrase", key, text))
    for token in NUMBER_WORDS[lang]:
        items.append(("word", token, token))
    for value in range(COUNTDOWN_MAX_CLIP + 1):
        items.append(("countdown", str(value), countdown_text(value, lang)))
    return items


def bank_status(cfg: Any = None) -> dict:
    """Report bank readiness for the configured language/voice pair."""
    configured = (getattr(cfg, "tts_language", TTS_LANGUAGE)
                  if cfg is not None else TTS_LANGUAGE)
    language = normalize_tts_language(configured)
    voice = selected_voice_id(cfg)
    clips = static_bank_clips(language)
    present = 0
    for kind, key, _text in clips:
        if bank_read(kind, key, language, voice) is not None:
            present += 1
    total = len(clips)
    return {
        "version": bank_version(),
        "language": language,
        "voice": voice,
        "ready": total > 0 and present == total,
        "present": present,
        "total": total,
        "bundled": bundled_bank_dir() is not None,
        "runtime_dir": str(runtime_bank_dir(language, voice)),
    }


def _bank_clip_or_synth(kind: str, key: str, text: str, language: str,
                        voice_id: str) -> bytes:
    """Return a bank clip; lazily synthesize and persist it when missing."""
    data = bank_read(kind, key, language, voice_id)
    if data is not None:
        return data
    with _SYNTH_LOCK:
        data = bank_read(kind, key, language, voice_id)
        if data is not None:
            return data
        _trace("bank klip belum ada", f"{kind}/{key} lang={language} voice={voice_id}")
        data = _synthesize_uncached(text, voice_id, 1.0, language)
        if not _valid_wav(data):
            raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
        try:
            bank_write(kind, key, language, voice_id, data)
            _trace("bank klip disimpan", f"{kind}/{key} lang={language} voice={voice_id}")
        except OSError:
            pass
        return data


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


def migrate_voice_id(value: Any) -> str:
    """Map retired F3–F5/M3–M5 ids to the surviving four-voice catalog."""
    wanted = str(value or "").strip()
    if not wanted:
        return ""
    upper = wanted.upper()
    return LEGACY_VOICE_MIGRATION.get(upper, upper)


def get_voice(voice_id: Any) -> dict:
    wanted = migrate_voice_id(voice_id)
    if wanted:
        for voice in voice_catalog():
            if voice["id"] == wanted:
                return voice
    raise TTSError("Suara Supertonic tidak ditemukan")


def selected_voice_id(cfg: Any = None) -> str:
    """Return the configured voice id, falling back to the built-in default."""
    raw = getattr(cfg, "tts_voice", "") if cfg is not None else ""
    wanted = migrate_voice_id(raw)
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
    """Test helper: drop cached runtime/engine/warmup state."""
    global _RUNTIME_CACHE, _ENGINE, _ENGINE_KEY
    global _WARMUP_THREAD, _WARMUP_KEY, _WARMUP_DONE_KEY, _WARMUP_ERROR
    with _RUNTIME_LOCK:
        _RUNTIME_CACHE = None
    with _ENGINE_LOCK:
        _ENGINE = None
        _ENGINE_KEY = None
    with _WARMUP_LOCK:
        _WARMUP_THREAD = None
        _WARMUP_KEY = None
        _WARMUP_DONE_KEY = None
        _WARMUP_ERROR = ""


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
def _cache_filename(voice_id: str, text: str,
                    language: str = TTS_LANGUAGE) -> str:
    """Runtime cache key: bank revision + language + voice + text (no rate).

    Playback speed is applied by the player and never changes the rendered
    audio, so it must not create a separate cache entry.
    """
    canonical = normalize_tts_language(language)
    voice = get_voice(voice_id)["id"]
    payload = (f"{bank_version()}\n{canonical}\n{voice}\n{text}"
               .encode("utf-8"))
    voice_hash = hashlib.sha256(voice.encode("utf-8")).hexdigest()[:12]
    return (voice_hash + "-" + hashlib.sha256(payload).hexdigest()[:32]
            + ".wav")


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
    """Synthesize arbitrary text (driver names) and cache it.

    ``rate`` is accepted for compatibility but ignored: every WAV is rendered
    at normal speed (1.0) and the player applies ``tts_rate``.
    """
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
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / _cache_filename(voice["id"], text, canonical)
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
               f"voice={voice['id']} lang={canonical} rate=1.00")
        data = _synthesize_uncached(text, voice["id"], 1.0, canonical)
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
    _trace("permintaan sintesis",
           f"voice={voice['id']} lang={canonical} rate=1.00")
    data = synthesize(text, voice["id"], 1.0, canonical)
    return data, voice


# --------------------------------------------------------------------------
# Structured announcement assembly (bank clips + cached names)
# --------------------------------------------------------------------------
MAX_ASSEMBLE_PARTS = 64


def _wav_decode_mono16(data: Any) -> tuple[int, array.array]:
    """Decode a PCM WAV into ``(sample_rate, mono16_samples)``."""
    if not _valid_wav(data):
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    try:
        with wave.open(io.BytesIO(bytes(data)), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            rate = reader.getframerate()
            frames = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError, OSError, ValueError, TypeError):
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    if channels < 1 or not 8000 <= rate <= 192000 or width not in (1, 2, 3, 4):
        raise TTSError("Supertonic tidak menghasilkan audio WAV yang valid")
    if width == 2:
        samples = array.array("h")
        usable = len(frames) - (len(frames) % 2)
        samples.frombytes(frames[:usable])
        if sys.byteorder == "big":
            samples.byteswap()
    elif width == 1:
        samples = array.array("h", ((byte - 128) << 8 for byte in frames))
    elif width == 3:
        samples = array.array("h")
        for index in range(0, len(frames) - 2, 3):
            value = (frames[index] | (frames[index + 1] << 8)
                     | (frames[index + 2] << 16))
            if value & 0x800000:
                value -= 0x1000000
            samples.append(value >> 8)
    else:
        wide = array.array("i")
        usable = len(frames) - (len(frames) % 4)
        wide.frombytes(frames[:usable])
        if sys.byteorder == "big":
            wide.byteswap()
        samples = array.array("h", (value >> 16 for value in wide))
    if channels > 1:
        mono = array.array("h")
        for index in range(0, len(samples) - channels + 1, channels):
            total = 0
            for channel in range(channels):
                total += samples[index + channel]
            mono.append(int(total / channels))
        samples = mono
    return rate, samples


def _wav_encode_mono16(rate: int, samples: array.array) -> bytes:
    pcm = array.array("h", samples)
    if sys.byteorder == "big":
        pcm.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(int(rate))
        wav_file.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _resample_mono16(samples: array.array, src_rate: int,
                     dst_rate: int) -> array.array:
    if src_rate == dst_rate or len(samples) < 2:
        return samples
    count = max(1, int(round(len(samples) * float(dst_rate) / src_rate)))
    out = array.array("h")
    step = float(src_rate) / float(dst_rate)
    last = len(samples) - 1
    for index in range(count):
        position = index * step
        base = int(position)
        if base >= last:
            out.append(samples[last])
            continue
        fraction = position - base
        first = samples[base]
        second = samples[base + 1]
        out.append(int(round(first + (second - first) * fraction)))
    return out


def _concat_wav_items(items: list[tuple[bytes, int]],
                      drop_last_gap: bool = True) -> bytes:
    """Concatenate WAV clips (normalized to mono16 at the first rate) with gaps."""
    if not items:
        raise TTSError("Teks TTS kosong")
    base_rate: Optional[int] = None
    merged = array.array("h")
    last_index = len(items) - 1
    for index, (wav, gap_ms) in enumerate(items):
        rate, samples = _wav_decode_mono16(wav)
        if base_rate is None:
            base_rate = rate
        elif rate != base_rate:
            samples = _resample_mono16(samples, rate, base_rate)
        merged.extend(samples)
        if (index != last_index or not drop_last_gap) and gap_ms > 0:
            silence = int(round(base_rate * float(gap_ms) / 1000.0))
            merged.extend(array.array("h", [0]) * silence)
    if base_rate is None:
        raise TTSError("Teks TTS kosong")
    return _wav_encode_mono16(base_rate, merged)


def _part_value(part: dict, *names: str) -> Any:
    for name in names:
        if name in part and part[name] is not None:
            return part[name]
    return None


def _finite_part_number(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        raise TTSError("Bagian TTS tidak valid")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TTSError("Bagian TTS tidak valid")
    if not math.isfinite(number):
        raise TTSError("Bagian TTS tidak valid")
    return number


def _phrase_clip(key: str, language: str, voice_id: str) -> bytes:
    text = phrase_text(language, key)
    return _bank_clip_or_synth("phrase", key, text, language, voice_id)


def _word_clip(token: str, language: str, voice_id: str) -> bytes:
    return _bank_clip_or_synth("word", token, token, language, voice_id)


def _number_word_tokens(value: Any, language: str) -> Optional[list[str]]:
    """Return bank word tokens for a spelled number, or None if unsupported."""
    from . import overlay_tts
    words = overlay_tts.spell_number(value, language).split()
    if not words:
        return None
    allowed = NUMBER_WORDS[language]
    if any(token not in allowed for token in words):
        return None
    return words


def _number_clips(value: Any, language: str, voice_id: str) -> list[bytes]:
    tokens = _number_word_tokens(value, language)
    if tokens is not None:
        return [_word_clip(token, language, voice_id) for token in tokens]
    from . import overlay_tts
    spoken = overlay_tts.spell_number(value, language)
    return [synthesize(spoken, voice_id, 1.0, language)]


def _time_clips(value: Any, language: str, voice_id: str) -> list[bytes]:
    from . import overlay_tts
    spoken = overlay_tts.time_words(value, language)
    if not spoken:
        raise TTSError("Bagian TTS tidak valid")
    tokens = spoken.split()
    allowed = NUMBER_WORDS[language]
    if all(token in allowed for token in tokens):
        return [_word_clip(token, language, voice_id) for token in tokens]
    return [synthesize(spoken, voice_id, 1.0, language)]


def _remaining_clips(ms: float, language: str, voice_id: str) -> list[bytes]:
    from . import overlay_tts
    canonical = parse_tts_language(language)
    if ms >= 60000:
        count = int(round(ms / 60000.0))
        unit_key = "minute" if count == 1 else "minutes"
    else:
        count = int(round(ms / 1000.0))
        unit_key = "second" if count == 1 else "seconds"
    tokens = _number_word_tokens(count, language)
    if tokens is None:
        spoken = overlay_tts.remaining_words(ms, language)
        return [synthesize(spoken, voice_id, 1.0, language)]
    if canonical == "en-US":
        sequence = ([("word", token) for token in tokens]
                    + [("phrase", unit_key), ("phrase", "remaining")])
    else:
        sequence = ([("phrase", "remaining")]
                    + [("word", token) for token in tokens]
                    + [("phrase", unit_key)])
    return [
        _phrase_clip(key, language, voice_id) if kind == "phrase"
        else _word_clip(key, language, voice_id)
        for kind, key in sequence
    ]


def _part_kind(part: dict) -> str:
    kind = str(part.get("kind") or part.get("type") or "").strip().lower()
    if kind:
        return kind
    for key_name, kind_name in (("phrase", "phrase"),
                                ("countdown", "countdown"),
                                ("remaining", "remaining"),
                                ("time", "time"),
                                ("number", "number"),
                                ("name", "name"),
                                ("text", "text")):
        if key_name in part:
            return kind_name
    return ""


def _resolve_part_clips(part: dict, language: str,
                        voice_id: str) -> list[bytes]:
    kind = _part_kind(part)
    if kind in ("name", "text"):
        raw = _part_value(part, "text", "name")
        text = re.sub(r"\s+", " ", str(raw or "")).strip()
        if not text:
            return []
        if len(text) > MAX_TTS_TEXT_LENGTH:
            raise TTSError("Teks TTS terlalu panjang")
        # Names and free text are the only runtime-synthesized clips.
        return [synthesize(text, voice_id, 1.0, language)]
    if kind == "phrase":
        key = _part_value(part, "key", "phrase")
        if key is None:
            raise TTSError("Bagian TTS tidak valid")
        return [_phrase_clip(str(key), language, voice_id)]
    if kind == "countdown":
        raw = _part_value(part, "value", "countdown")
        number = _finite_part_number(raw)
        if number < 0:
            raise TTSError("Bagian TTS tidak valid")
        whole = int(number)
        if number == whole and whole <= COUNTDOWN_MAX_CLIP:
            key = str(whole)
            text = countdown_text(whole, language)
            return [_bank_clip_or_synth("countdown", key, text, language,
                                        voice_id)]
        return _number_clips(number, language, voice_id)
    if kind == "number":
        raw = _part_value(part, "value", "number")
        return _number_clips(_finite_part_number(raw), language, voice_id)
    if kind == "time":
        raw = _part_value(part, "value", "time", "ms")
        return _time_clips(_finite_part_number(raw), language, voice_id)
    if kind == "remaining":
        raw = _part_value(part, "remaining", "value", "ms")
        return _remaining_clips(_finite_part_number(raw), language, voice_id)
    raise TTSError("Bagian TTS tidak valid")


def assemble(parts: Any, voice_id: Optional[str] = None,
             language: str = TTS_LANGUAGE) -> bytes:
    """Assemble an announcement from structured parts at normal speed (1.0).

    Each part is a dict with a ``kind`` (or ``type``):

    * ``name``/``text`` – driver name or free text (runtime synthesis + cache)
    * ``phrase`` + ``key`` – fixed bank phrase
    * ``number`` + ``value`` – spelled number from bank word clips
    * ``time`` + ``value`` (ms) – lap time words from bank word clips
    * ``remaining`` + ``value`` (ms) – localized remaining-time phrase
    * ``countdown`` + ``value`` – whole clip 0–15, else spelled number

    Bank clips are read from the bundled/runtime bank and lazily synthesized
    when missing.  Playback speed is never applied here; the player does it.
    """
    canonical = parse_tts_language(language)
    voice = get_voice(voice_id or DEFAULT_VOICE)
    voice = voice["id"]
    if not isinstance(parts, (list, tuple)):
        raise TTSError("Bagian TTS tidak valid")
    if not parts:
        raise TTSError("Teks TTS kosong")
    if len(parts) > MAX_ASSEMBLE_PARTS:
        raise TTSError("Teks TTS terlalu panjang")
    groups: list[list[bytes]] = []
    for part in parts:
        if not isinstance(part, dict):
            raise TTSError("Bagian TTS tidak valid")
        clips = _resolve_part_clips(part, canonical, voice)
        if clips:
            groups.append(clips)
    if not groups:
        raise TTSError("Teks TTS kosong")
    items: list[tuple[bytes, int]] = []
    for clips in groups:
        last_clip = len(clips) - 1
        for index, wav in enumerate(clips):
            gap = (ASSEMBLE_PART_GAP_MS if index == last_clip
                   else ASSEMBLE_WORD_GAP_MS)
            items.append((wav, gap))
    return _concat_wav_items(items)


def assemble_for_language(parts: Any, cfg: Any,
                          language: Any = TTS_LANGUAGE,
                          voice_id: Optional[str] = None) -> tuple[bytes, dict]:
    canonical = parse_tts_language(language)
    chosen = voice_id or selected_voice_id(cfg)
    voice = get_voice(chosen)
    _trace("permintaan asembling",
           f"voice={voice['id']} lang={canonical} parts="
           f"{len(parts) if isinstance(parts, (list, tuple)) else '?'}")
    data = assemble(parts, voice["id"], canonical)
    return data, voice


def _engine_loaded() -> bool:
    with _ENGINE_LOCK:
        return _ENGINE is not None


def status(cfg: Any = None) -> dict:
    runtime = runtime_info(refresh=True)
    runtime["engine_loaded"] = _engine_loaded()
    voices = voice_catalog()
    configured = (getattr(cfg, "tts_language", TTS_LANGUAGE)
                  if cfg is not None else TTS_LANGUAGE)
    bank = bank_status(cfg)
    return {
        "language": normalize_tts_language(configured),
        "runtime": runtime,
        "voices": voices,
        "default_voice": DEFAULT_VOICE,
        "selected": selected_voice_id(cfg),
        "engine_loaded": runtime["engine_loaded"],
        "bank": bank,
        "bank_version": bank["version"],
        "bank_ready": bank["ready"],
    }


# --------------------------------------------------------------------------
# Background warmup
# --------------------------------------------------------------------------
def _warmup_run(key: tuple, language: str, voice_id: str) -> None:
    global _WARMUP_DONE_KEY, _WARMUP_ERROR, _WARMUP_THREAD
    try:
        if not runtime_info(refresh=True).get("available"):
            raise TTSError("Mesin Supertonic belum terpasang")
        _load_engine()
        for kind, clip_key, text in static_bank_clips(language):
            _bank_clip_or_synth(kind, clip_key, text, language, voice_id)
        with _WARMUP_LOCK:
            _WARMUP_DONE_KEY = key
            _WARMUP_ERROR = ""
        _trace("warmup selesai", f"lang={language} voice={voice_id}")
    except Exception as exc:
        with _WARMUP_LOCK:
            _WARMUP_ERROR = str(exc)[:200]
        _trace("warmup gagal", f"{type(exc).__name__}: {str(exc)[:160]}")
    finally:
        with _WARMUP_LOCK:
            if _WARMUP_THREAD is threading.current_thread():
                _WARMUP_THREAD = None


def warmup(cfg: Any = None, *, sync: Optional[bool] = None) -> bool:
    """Load the engine and fill the configured bank in the background.

    Non-blocking by default; idempotent per bank revision/language/voice.
    Pass ``sync=True`` (or set ``YURLAPS_TTS_WARMUP_SYNC=1``) to run inline
    for tests or tools.  Returns True when a warmup was started/completed.
    """
    global _WARMUP_THREAD, _WARMUP_ERROR
    language = normalize_tts_language(
        getattr(cfg, "tts_language", TTS_LANGUAGE)
        if cfg is not None else TTS_LANGUAGE)
    voice_id = selected_voice_id(cfg)
    key = (bank_version(), language, voice_id)
    if sync is None:
        sync = (os.environ.get("YURLAPS_TTS_WARMUP_SYNC") or "").strip().lower() in (
            "1", "true", "yes", "on")
    if not runtime_info(refresh=True).get("available"):
        with _WARMUP_LOCK:
            if _WARMUP_DONE_KEY == key:
                return False
            _WARMUP_ERROR = "Mesin Supertonic belum terpasang"
        return False
    with _WARMUP_LOCK:
        if _WARMUP_DONE_KEY == key:
            return False
        if _WARMUP_THREAD is not None and _WARMUP_THREAD.is_alive():
            return False
        _WARMUP_ERROR = ""
    if sync:
        _warmup_run(key, language, voice_id)
        return True
    thread = threading.Thread(target=_warmup_run, args=(key, language, voice_id),
                              name="tts-warmup", daemon=True)
    with _WARMUP_LOCK:
        _WARMUP_THREAD = thread
    thread.start()
    return True


def warmup_status() -> dict:
    with _WARMUP_LOCK:
        thread = _WARMUP_THREAD
        return {
            "running": bool(thread is not None and thread.is_alive()),
            "done": _WARMUP_DONE_KEY is not None,
            "error": _WARMUP_ERROR,
        }
