"""Local Piper TTS runtime, voice catalog, and synthesized-audio cache.

Piper is the only cloud-free TTS provider in YurLaps.  Voices are a pair of
files (``<name>.onnx`` + ``<name>.onnx.json``) stored under the user's data
directory.  The browser asks ``/api/tts/synthesize`` for a WAV and falls back
to a locale-matched browser voice only when this local runtime fails.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Optional

from .config import app_root, default_data_dir

SUPPORTED_LANGUAGES = ("id-ID", "en-US")
LANGUAGE_NAMES = {"id-ID": "Indonesia", "en-US": "English"}
DEFAULT_VOICES = {
    "id-ID": "id_ID-news_tts-medium.onnx",
    "en-US": "en_US-lessac-medium.onnx",
}

MAX_VOICE_MODEL_BYTES = 160 * 1024 * 1024      # generous for medium models
MAX_VOICE_CONFIG_BYTES = 2 * 1024 * 1024
MAX_STAGING_AGE_SECONDS = 3600
MAX_TTS_TEXT_LENGTH = 600
CACHE_MAX_FILES = 400
CACHE_MAX_BYTES = 200 * 1024 * 1024

_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*\.onnx$")


class TTSError(ValueError):
    """Safe, operator-facing TTS error (translated by the API layer)."""


class VoiceConflictError(TTSError):
    """A voice with the same file name already exists."""


_SYNTH_LOCK = threading.Lock()
_STAGING_LOCK = threading.Lock()
_RUNTIME_LOCK = threading.Lock()
_RUNTIME_CACHE: Optional[dict] = None
_LOADED_VOICES: dict[tuple[str, str, float], Any] = {}


# --------------------------------------------------------------------------
# Languages and folders
# --------------------------------------------------------------------------
def parse_tts_language(value: Any) -> str:
    """Return canonical app TTS locale (id-ID / en-US) or raise."""
    text = str(value or "").strip().lower().replace("_", "-")
    if text.startswith("en"):
        return "en-US"
    if text.startswith("id"):
        return "id-ID"
    raise TTSError("Bahasa TTS harus Indonesia (id-ID) atau Inggris (en-US)")


def normalize_tts_language(value: Any) -> str:
    try:
        return parse_tts_language(value)
    except TTSError:
        return "id-ID"


def _tts_root() -> Path:
    override = (os.environ.get("YURLAPS_TTS_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    return default_data_dir() / "tts"


def voices_dir() -> Path:
    return _tts_root() / "voices"


def cache_dir() -> Path:
    env = (os.environ.get("YURLAPS_TTS_CACHE") or "").strip()
    return Path(env).expanduser() if env else _tts_root() / "cache"


def _staging_root() -> Path:
    return _tts_root() / "staging"


def _voice_location(voice_id: str, directory: Optional[Path] = None) -> Path:
    directory = Path(directory) if directory is not None else voices_dir()
    name = str(voice_id or "")
    if not _VOICE_ID_RE.match(name) or "/" in name or "\\" in name or ".." in name:
        raise TTSError("Nama voice Piper tidak valid")
    target = (directory / name).resolve()
    try:
        target.relative_to(directory.resolve())
    except ValueError:
        raise TTSError("Nama voice Piper tidak valid")
    return target


def _config_location(model_path: Path) -> Path:
    return model_path.with_name(model_path.name + ".json")


def bundled_voices_dir() -> Path:
    """Folder voice bawaan yang ikut paket aplikasi."""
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


def ensure_bundled_voices(target_dir: Optional[Path] = None) -> list[str]:
    """Salin voice bawaan yang belum ada ke folder voice pengguna.

    File pengguna dengan nama sama tidak pernah ditimpa.  Fungsi ini idempoten;
    daftar nama file yang baru disalin dikembalikan untuk diagnosis/test.
    """
    source_dir = bundled_voices_dir()
    if not source_dir.is_dir():
        return []
    destination = Path(target_dir) if target_dir is not None else voices_dir()
    destination.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for language in SUPPORTED_LANGUAGES:
        voice_id = DEFAULT_VOICES[language]
        for suffix in ("", ".json"):
            source = source_dir / (voice_id + suffix)
            target = destination / (voice_id + suffix)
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
# Voice validation and catalog
# --------------------------------------------------------------------------
def _locale_from_value(value: Any, *, filename: bool = False) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    if filename:
        stem = Path(raw).name
        match = re.match(r"^(id|en)(?:[._-]|$)", stem, re.IGNORECASE)
        if not match:
            return None
        prefix = match.group(1).lower()
        return "id-ID" if prefix == "id" else "en-US"
    lowered = raw.lower()
    if lowered.startswith("id"):
        return "id-ID"
    if lowered.startswith("en"):
        return "en-US"
    return None


def _config_locale(config: dict, filename: str) -> tuple[Optional[str], str]:
    """Detect locale from the Piper JSON first, then from the file name."""
    config_locale, raw_locale = None, ""
    lang = config.get("language")
    candidates: list[Any] = []
    if isinstance(lang, dict):
        candidates.extend([lang.get("code"), lang.get("family"), lang.get("name")])
    elif isinstance(lang, str):
        candidates.append(lang)
    espeak = config.get("espeak")
    if isinstance(espeak, dict):
        candidates.append(espeak.get("voice"))
    for candidate in candidates:
        found = _locale_from_value(candidate)
        if found:
            config_locale, raw_locale = found, str(candidate)
            break
    file_locale = _locale_from_value(filename, filename=True)
    if config_locale and file_locale and config_locale != file_locale:
        raise TTSError("Bahasa nama file tidak cocok dengan konfigurasi voice")
    return config_locale or file_locale, raw_locale


def validate_voice_config(config: Any, filename: str) -> dict:
    if not isinstance(config, dict) or not config:
        raise TTSError("Konfigurasi voice harus objek JSON")
    audio = config.get("audio")
    sample_rate: Optional[int] = None
    if isinstance(audio, dict):
        try:
            sample_rate = int(audio.get("sample_rate"))
        except (TypeError, ValueError):
            sample_rate = None
    if not sample_rate or not 1000 <= sample_rate <= 192000:
        raise TTSError("Konfigurasi voice tidak memuat audio.sample_rate yang valid")
    language, locale = _config_locale(config, filename)
    if not language:
        raise TTSError("Voice harus berbahasa Indonesia (id) atau Inggris (en)")
    return {
        "language": language,
        "locale": locale or ("id_ID" if language == "id-ID" else "en_US"),
        "sample_rate": sample_rate,
    }


def _read_voice_config(path: Path, filename: str) -> dict:
    if not path.is_file():
        raise TTSError("File konfigurasi .onnx.json tidak ditemukan")
    if path.stat().st_size > MAX_VOICE_CONFIG_BYTES:
        raise TTSError("File konfigurasi voice terlalu besar")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        raise TTSError("File konfigurasi voice bukan JSON yang valid")
    return validate_voice_config(config, filename)


def _voice_meta(model_path: Path, filename: Optional[str] = None) -> dict:
    filename = filename or model_path.name
    config = _read_voice_config(_config_location(model_path), filename)
    sample_rate = config["sample_rate"]
    return {
        "id": model_path.name,
        "name": model_path.stem,
        "file": model_path.name,
        "config_file": model_path.name + ".json",
        "language": config["language"],
        "language_name": LANGUAGE_NAMES.get(config["language"], config["language"]),
        "locale": config["locale"],
        "sample_rate": sample_rate,
        "size": model_path.stat().st_size,
    }


def scan_voices(directory: Optional[Path] = None) -> list[dict]:
    folder = Path(directory) if directory is not None else voices_dir()
    if not folder.is_dir():
        return []
    voices = []
    for model_path in sorted(folder.glob("*.onnx")):
        if not model_path.is_file():
            continue
        try:
            voices.append(_voice_meta(model_path))
        except TTSError:
            continue
    voices.sort(key=lambda item: (item["language"], item["name"].lower()))
    return voices


def get_voice(voice_id: str, directory: Optional[Path] = None) -> dict:
    model_path = _voice_location(voice_id, directory)
    if not model_path.is_file():
        raise TTSError("Voice Piper tidak ditemukan")
    return _voice_meta(model_path)


# --------------------------------------------------------------------------
# Selection per language
# --------------------------------------------------------------------------
def configured_voice_map(cfg: Any) -> dict[str, str]:
    """Normalize ``cfg.tts_voice_map`` into id-ID / en-US keys."""
    raw = getattr(cfg, "tts_voice_map", None)
    result = {"id-ID": "", "en-US": ""}
    if isinstance(raw, dict):
        for key, value in raw.items():
            try:
                canonical = parse_tts_language(key)
            except TTSError:
                continue
            if isinstance(value, str) and value.strip():
                result[canonical] = value.strip()
    return result


def selected_voice_for(cfg: Any, language: str,
                       directory: Optional[Path] = None) -> Optional[dict]:
    canonical = normalize_tts_language(language)
    voices = [v for v in scan_voices(directory) if v["language"] == canonical]
    if not voices:
        return None
    by_id = {v["id"]: v for v in voices}
    mapping = configured_voice_map(cfg)
    wanted = mapping.get(canonical)
    if wanted and wanted in by_id:
        return by_id[wanted]
    # Legacy single-voice value only applies when its locale matches.
    legacy = str(getattr(cfg, "tts_voice", "") or "").strip()
    if legacy and legacy in by_id:
        return by_id[legacy]
    default_id = DEFAULT_VOICES.get(canonical)
    if default_id and default_id in by_id:
        return by_id[default_id]
    return voices[0]


def effective_selection(cfg: Any, directory: Optional[Path] = None) -> dict[str, str]:
    result = {"id-ID": "", "en-US": ""}
    for language in SUPPORTED_LANGUAGES:
        voice = selected_voice_for(cfg, language, directory)
        if voice:
            result[language] = voice["id"]
    return result


# --------------------------------------------------------------------------
# Upload staging / install / delete
# --------------------------------------------------------------------------
def _cleanup_staging(now: Optional[float] = None) -> None:
    folder = _staging_root()
    if not folder.is_dir():
        return
    now = now or time.time()
    for child in folder.iterdir():
        if not child.is_dir():
            continue
        try:
            if now - child.stat().st_mtime > MAX_STAGING_AGE_SECONDS:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def begin_upload() -> str:
    upload_id = uuid.uuid4().hex
    with _STAGING_LOCK:
        _cleanup_staging()
        folder = _staging_root() / upload_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.json").write_text("{}", encoding="utf-8")
    return upload_id


def _upload_folder(upload_id: str) -> Path:
    key = str(upload_id or "")
    if not _UPLOAD_ID_RE.match(key):
        raise TTSError("ID unggahan voice tidak valid")
    return _staging_root() / key


def _read_meta(folder: Path) -> dict:
    try:
        value = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def save_upload_part(upload_id: str, kind: str, filename: str, data: bytes) -> dict:
    kind = str(kind or "").lower()
    if kind not in ("model", "config"):
        raise TTSError("Jenis file voice harus model atau config")
    name = Path(str(filename or "").replace("\\", "/")).name
    if not name or name in (".", ".."):
        raise TTSError("Nama file voice tidak valid")
    if kind == "model":
        if not name.lower().endswith(".onnx"):
            raise TTSError("File model harus berekstensi .onnx")
        if len(data) > MAX_VOICE_MODEL_BYTES:
            raise TTSError("Ukuran model Piper maksimal 160 MB")
        if len(data) < 1024:
            raise TTSError("File model Piper tidak valid")
        if data[:1] in (b"<", b"{") or data[:3] == b"\xef\xbb\xbf":
            raise TTSError("File model Piper tidak valid")
    else:
        if not name.lower().endswith(".onnx.json"):
            raise TTSError("File konfigurasi harus berekstensi .onnx.json")
        if len(data) > MAX_VOICE_CONFIG_BYTES:
            raise TTSError("File konfigurasi voice terlalu besar")
    folder = _upload_folder(upload_id)
    if not folder.is_dir():
        raise TTSError("Unggahan voice tidak ditemukan atau sudah kedaluwarsa")
    with _STAGING_LOCK:
        meta = _read_meta(folder)
        target = folder / ("model.bin" if kind == "model" else "config.json")
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        meta[kind] = {"name": name, "size": len(data)}
        (folder / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"kind": kind, "name": name, "size": len(data)}


def _discard_upload(upload_id: str) -> None:
    try:
        folder = _upload_folder(upload_id)
    except TTSError:
        return
    shutil.rmtree(folder, ignore_errors=True)


def finish_upload(upload_id: str, *, replace: bool = False,
                  directory: Optional[Path] = None) -> dict:
    folder = _upload_folder(upload_id)
    if not folder.is_dir():
        raise TTSError("Unggahan voice tidak ditemukan atau sudah kedaluwarsa")
    with _STAGING_LOCK:
        meta = _read_meta(folder)
        model_meta = meta.get("model") if isinstance(meta.get("model"), dict) else None
        config_meta = meta.get("config") if isinstance(meta.get("config"), dict) else None
        if not model_meta or not config_meta:
            raise TTSError("Unggah file .onnx dan .onnx.json terlebih dahulu")
        model_name = str(model_meta.get("name") or "")
        config_name = str(config_meta.get("name") or "")
        if not model_name.lower().endswith(".onnx") or \
                not config_name.lower().endswith(".onnx.json") or \
                config_name[:-len(".onnx.json")] != model_name[:-len(".onnx")]:
            raise TTSError("Nama file .onnx dan .onnx.json harus sama")
        model_source = folder / "model.bin"
        config_source = folder / "config.json"
        if not model_source.is_file() or not config_source.is_file():
            raise TTSError("Unggah file .onnx dan .onnx.json terlebih dahulu")
        model_bytes = model_source.read_bytes()
        config_bytes = config_source.read_bytes()
        if len(model_bytes) < 1024 or len(model_bytes) > MAX_VOICE_MODEL_BYTES:
            raise TTSError("Ukuran model Piper tidak valid")
        if model_bytes[:1] in (b"<", b"{") or model_bytes[:3] == b"\xef\xbb\xbf":
            raise TTSError("File model Piper tidak valid")
        if len(config_bytes) > MAX_VOICE_CONFIG_BYTES:
            raise TTSError("File konfigurasi voice terlalu besar")
        try:
            config_data = json.loads(config_bytes.decode("utf-8"))
        except Exception:
            raise TTSError("File konfigurasi voice bukan JSON yang valid")
        validate_voice_config(config_data, model_name)
        target_dir = Path(directory) if directory is not None else voices_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        target_model = _voice_location(model_name, target_dir)
        target_config = _config_location(target_model)
        if (target_model.exists() or target_config.exists()) and not replace:
            raise VoiceConflictError("Voice dengan nama yang sama sudah ada")
        token = uuid.uuid4().hex[:8]
        temp_model = target_model.with_name(target_model.name + f".{token}.tmp")
        temp_config = target_config.with_name(target_config.name + f".{token}.tmp")
        try:
            temp_model.write_bytes(model_bytes)
            temp_config.write_bytes(config_bytes)
            temp_config.replace(target_config)
            temp_model.replace(target_model)
        except Exception:
            for temp in (temp_model, temp_config):
                try:
                    temp.unlink()
                except OSError:
                    pass
            raise
    _discard_upload(upload_id)
    return get_voice(model_name, target_dir)


def delete_voice(voice_id: str, cfg: Any = None,
                 directory: Optional[Path] = None) -> dict:
    target_dir = Path(directory) if directory is not None else voices_dir()
    model_path = _voice_location(voice_id, target_dir)
    if not model_path.is_file():
        raise TTSError("Voice Piper tidak ditemukan")
    meta = _voice_meta(model_path)
    config_path = _config_location(model_path)
    try:
        model_path.unlink()
    except OSError:
        raise TTSError("Voice Piper tidak dapat dihapus")
    try:
        config_path.unlink()
    except OSError:
        pass
    # Remove cached WAVs belonging to this voice.
    prefix = hashlib.sha256(model_path.name.encode("utf-8")).hexdigest()[:12] + "-"
    cache = cache_dir()
    if cache.is_dir():
        for item in cache.glob(prefix + "*.wav"):
            try:
                item.unlink()
            except OSError:
                pass
    if cfg is not None:
        mapping = configured_voice_map(cfg)
        changed = False
        if str(getattr(cfg, "tts_voice", "") or "") == model_path.name:
            cfg.tts_voice = ""
            changed = True
        for language, selected in list(mapping.items()):
            if selected == model_path.name:
                mapping[language] = ""
                changed = True
        if changed:
            cfg.tts_voice_map = {k: v for k, v in mapping.items() if v}
            cfg.save()
    return meta


def prune_staging() -> None:
    with _STAGING_LOCK:
        _cleanup_staging()


# --------------------------------------------------------------------------
# Piper runtime
# --------------------------------------------------------------------------
def _piper_cli() -> Optional[list[str]]:
    configured = (os.environ.get("YURLAPS_PIPER_BIN") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return [str(candidate)]
        found = shutil.which(configured)
        if found:
            return [found]
    for name in ("piper_tts", "piper"):
        found = shutil.which(name)
        if found:
            return [found]
    return None


def runtime_info(refresh: bool = False) -> dict:
    global _RUNTIME_CACHE
    with _RUNTIME_LOCK:
        if _RUNTIME_CACHE is not None and not refresh:
            return dict(_RUNTIME_CACHE)
        python_module = None
        for name in ("piper_tts", "piper"):
            try:
                spec = importlib.util.find_spec(name)
            except Exception:
                spec = None
            if spec is not None:
                python_module = name
                break
        cli = _piper_cli()
        available = bool(python_module or cli)
        engine = ""
        if python_module:
            engine = "python:" + python_module
        elif cli:
            engine = "cli:" + Path(cli[0]).name
        info = {
            "available": available,
            "engine": engine,
            "python_module": python_module or "",
            "cli": bool(cli),
            "detail": ("Piper siap dipakai" if available
                       else "Mesin Piper belum terpasang"),
        }
        _RUNTIME_CACHE = info
        return dict(info)


def _python_voice_api():
    for module_name in ("piper_tts", "piper"):
        try:
            module = importlib.import_module(module_name)
        except Exception:
            continue
        voice_cls = getattr(module, "PiperVoice", None)
        if voice_cls is None:
            continue
        synth_cls = getattr(module, "SynthesisConfig", None)
        if synth_cls is None:
            for import_name in (module_name + ".config", "piper.config"):
                try:
                    config_module = importlib.import_module(import_name)
                except Exception:
                    continue
                synth_cls = getattr(config_module, "SynthesisConfig", None)
                if synth_cls is not None:
                    break
        return module_name, voice_cls, synth_cls
    return None


def _synthesize_with_python(text: str, model_path: Path,
                            length_scale: float) -> Optional[bytes]:
    api = _python_voice_api()
    if not api:
        return None
    module_name, voice_cls, synth_cls = api
    try:
        mtime = model_path.stat().st_mtime
    except OSError:
        return None
    cache_key = (module_name, str(model_path), mtime)
    voice = _LOADED_VOICES.get(cache_key)
    if voice is None:
        voice = voice_cls.load(str(model_path))
        # Keep at most a handful of heavy models in memory.
        if len(_LOADED_VOICES) >= 4:
            _LOADED_VOICES.pop(next(iter(_LOADED_VOICES)))
        _LOADED_VOICES[cache_key] = voice
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        synth_config = None
        if synth_cls is not None:
            try:
                synth_config = synth_cls(length_scale=length_scale)
            except TypeError:
                try:
                    synth_config = synth_cls(length_scale=length_scale,
                                             volume=1.0)
                except Exception:
                    synth_config = None
        try:
            if synth_config is not None:
                try:
                    voice.synthesize_wav(text, wav_file,
                                         syn_config=synth_config)
                except TypeError:
                    voice.synthesize_wav(text, wav_file)
            else:
                voice.synthesize_wav(text, wav_file)
        except AttributeError:
            voice.synthesize(text, wav_file)
    data = buffer.getvalue()
    if len(data) > 44 and data[:4] == b"RIFF":
        return data
    return None


def _run_cli(command: list[str], text: str, model_path: Path,
             out_path: Path, length_scale: float,
             scale_flag: str = "--length-scale") -> tuple[int, bytes, bytes]:
    cmd = list(command) + [
        "--model", str(model_path),
        "--output_file", str(out_path),
        scale_flag, f"{length_scale:.3f}",
    ]
    proc = subprocess.run(
        cmd, input=(text + "\n").encode("utf-8"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    return proc.returncode, proc.stdout, proc.stderr


def _synthesize_with_cli(text: str, model_path: Path,
                         length_scale: float) -> Optional[bytes]:
    command = _piper_cli()
    if not command:
        return None
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(cache), prefix="piper-") as temp_dir:
        out_path = Path(temp_dir) / "speech.wav"
        proc = _run_cli(command, text, model_path, out_path, length_scale)
        stderr = proc[2]
        if proc[0] != 0 and (b"unrecognized arguments" in stderr
                             or b"unknown option" in stderr.lower()):
            out_path.unlink(missing_ok=True)
            proc = _run_cli(command, text, model_path, out_path, length_scale,
                            "--length_scale")
            stderr = proc[2]
        if proc[0] == 0:
            if out_path.is_file():
                data = out_path.read_bytes()
                if len(data) > 44 and data[:4] == b"RIFF":
                    return data
            if len(proc[1]) > 44 and proc[1][:4] == b"RIFF":
                return proc[1]
            return None
        message = stderr.decode("utf-8", "replace").strip().splitlines()
        detail = message[-1] if message else "exit code %s" % proc[0]
        raise TTSError("Piper gagal membuat suara: " + detail[:200])


def _synthesize_uncached(text: str, model_path: Path,
                         length_scale: float) -> bytes:
    last_error: Optional[Exception] = None
    if _python_voice_api():
        try:
            data = _synthesize_with_python(text, model_path, length_scale)
            if data:
                return data
            last_error = TTSError("Piper tidak menghasilkan audio")
        except Exception as exc:
            last_error = exc
    if _piper_cli():
        try:
            data = _synthesize_with_cli(text, model_path, length_scale)
            if data:
                return data
            last_error = TTSError("Piper tidak menghasilkan audio")
        except Exception as exc:
            last_error = exc
    if last_error is None:
        raise TTSError("Mesin Piper belum terpasang")
    if isinstance(last_error, TTSError):
        raise last_error
    raise TTSError("Piper gagal membuat suara: " + str(last_error)[:200])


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


def synthesize(text: str, voice_id: str, rate: float = 1.0,
               directory: Optional[Path] = None) -> bytes:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        raise TTSError("Teks TTS kosong")
    if len(text) > MAX_TTS_TEXT_LENGTH:
        raise TTSError("Teks TTS terlalu panjang")
    voice = get_voice(voice_id, directory)
    model_path = _voice_location(voice_id, directory)
    try:
        rate_value = float(rate)
    except (TypeError, ValueError):
        rate_value = 1.0
    rate_value = max(0.5, min(2.0, rate_value))
    length_scale = round(1.0 / rate_value, 3)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / _cache_filename(voice["id"], rate_value, text)
    if target.is_file():
        try:
            data = target.read_bytes()
            if len(data) > 44 and data[:4] == b"RIFF":
                return data
        except OSError:
            pass
    with _SYNTH_LOCK:
        if target.is_file():
            try:
                data = target.read_bytes()
                if len(data) > 44 and data[:4] == b"RIFF":
                    return data
            except OSError:
                pass
        data = _synthesize_uncached(text, model_path, length_scale)
        if not data or len(data) <= 44 or data[:4] != b"RIFF":
            raise TTSError("Piper tidak menghasilkan audio WAV yang valid")
        tmp = target.with_name(target.name + "." + uuid.uuid4().hex[:8] + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        _prune_cache()
        return data


def synthesize_for_language(text: str, cfg: Any, language: Any,
                            voice_id: Optional[str] = None) -> tuple[bytes, dict]:
    canonical = parse_tts_language(language)
    if not runtime_info()["available"]:
        raise TTSError("Mesin Piper belum terpasang")
    if voice_id:
        voice = get_voice(voice_id)
        if voice["language"] != canonical:
            raise TTSError("Voice Piper tidak cocok dengan bahasa TTS")
    else:
        voice = selected_voice_for(cfg, canonical)
        if voice is None:
            raise TTSError("Voice Piper untuk bahasa ini belum dipasang")
    rate = max(0.5, min(2.0, float(getattr(cfg, "tts_rate", 1.0) or 1.0)))
    data = synthesize(text, voice["id"], rate)
    return data, voice


def status(cfg: Any = None) -> dict:
    runtime = runtime_info(refresh=True)
    voices = scan_voices()
    payload = {
        "runtime": runtime,
        "voices": voices,
        "languages": {
            "id-ID": {
                "name": LANGUAGE_NAMES["id-ID"],
                "voices": [v for v in voices if v["language"] == "id-ID"],
            },
            "en-US": {
                "name": LANGUAGE_NAMES["en-US"],
                "voices": [v for v in voices if v["language"] == "en-US"],
            },
        },
    }
    if cfg is not None:
        payload["selected"] = effective_selection(cfg)
        payload["voice_map"] = configured_voice_map(cfg)
    return payload
