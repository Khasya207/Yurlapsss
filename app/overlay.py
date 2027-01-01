"""Post-race overlay MP4: global settings, render jobs and encoding (v2).

Design
------
* Rendering never happens while a race is running.  A lightweight timeline
  (``app/timeline.py``) is captured during timing; the video is rendered on
  demand from that saved timeline plus the *current* global overlay settings
  and *current* Sound/TTS settings.
* Frames are drawn and H.264-encoded by a hidden renderer (Electron window or
  browser iframe depending on the shell) using WebCodecs.  The renderer posts
  Annex-B chunks back to this local server; the job thread then muxes the
  stream with the synthesized TTS audio track into an MP4 using a bundled
  ffmpeg executable.
* Output is always 1920x1080 @ 30 fps, H.264 + optional AAC, chroma green
  background ("layar hijau").  No WebM/ProRes/alpha output is produced.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from .config import app_root, default_data_dir
from .overlay_tts import build_audio_track
from .timeline import timeline_summary

FPS = 30
WIDTH = 1920
HEIGHT = 1080
MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB safety cap per render
RENDER_ATTACH_TIMEOUT_S = 90
RENDER_STALE_TIMEOUT_S = 240
ENCODE_TIMEOUT_S = 600

OVERLAY_PRESETS = {
    "broadcast": {
        "label": "Broadcast",
        "description": "Panel siaran klasik dengan header lebar dan baris lapang.",
    },
    "minimal": {
        "label": "Minimal",
        "description": "Tanpa panel berat; angka posisi dan nama tetap terbaca di layar hijau.",
    },
    "motorsport": {
        "label": "Motorsport",
        "description": "Aksen tegas, angka posisi besar, terasa seperti grafis balap.",
    },
}

FONT_CHOICES = ("system", "condensed", "mono")
COLUMN_KEYS = ("pos", "name", "laps", "last", "best", "gap", "total", "status")

DEFAULT_COLUMNS = {
    "pos": True,
    "name": True,
    "laps": True,
    "last": True,
    "best": True,
    "gap": True,
    "total": False,
    "status": True,
}

DEFAULT_OVERLAY = {
    "preset": "broadcast",
    "panel_color": "#0b1b2b",
    "panel_opacity": 0.88,
    "accent_color": "#00a8e8",
    "text_color": "#ffffff",
    "muted_color": "#b8c7d6",
    "highlight_color": "#ffd166",
    "font": "system",
    "radius": 18,
    "header": True,
    "show_event_name": True,
    "show_track": True,
    "show_clock": True,
    "show_target": True,
    "show_branding": True,
    "branding_text": "YurLaps",
    "columns": dict(DEFAULT_COLUMNS),
    "rows": 10,
}

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def overlay_dir() -> Path:
    folder = default_data_dir() / "overlays"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def jobs_dir() -> Path:
    folder = overlay_dir() / "jobs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def overlay_settings(raw: Any) -> dict:
    """Return a validated copy of the global overlay settings.

    Missing keys are filled from defaults.  Invalid values raise
    ``ValueError`` with a short operator-facing message so the API can answer
    400 instead of persisting broken settings.
    """
    source = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_OVERLAY)
    out["columns"] = dict(DEFAULT_COLUMNS)

    def as_bool(key: str, default: bool) -> bool:
        if key not in source:
            return default
        value = source[key]
        if isinstance(value, bool):
            return value
        raise ValueError(f"{key} harus true/false")

    def as_color(key: str, default: str) -> str:
        if key not in source:
            return default
        value = str(source[key] or "").strip()
        if not _COLOR_RE.match(value):
            raise ValueError(f"{key} harus warna hex #rrggbb")
        return value.lower()

    def as_number(key: str, low: float, high: float, *, integer: bool = False):
        if key not in source:
            return DEFAULT_OVERLAY[key]
        value = source[key]
        if isinstance(value, bool):
            raise ValueError(f"{key} harus angka")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} harus angka")
        if not math.isfinite(number) or number < low or number > high:
            raise ValueError(f"{key} di luar batas yang diizinkan")
        return int(round(number)) if integer else round(number, 3)

    preset = str(source.get("preset", DEFAULT_OVERLAY["preset"]) or "").strip().lower()
    if preset not in OVERLAY_PRESETS:
        raise ValueError("preset overlay tidak dikenal")
    out["preset"] = preset
    font = str(source.get("font", DEFAULT_OVERLAY["font"]) or "").strip().lower()
    if font not in FONT_CHOICES:
        raise ValueError("font overlay tidak dikenal")
    out["font"] = font
    out["panel_color"] = as_color("panel_color", DEFAULT_OVERLAY["panel_color"])
    out["accent_color"] = as_color("accent_color", DEFAULT_OVERLAY["accent_color"])
    out["text_color"] = as_color("text_color", DEFAULT_OVERLAY["text_color"])
    out["muted_color"] = as_color("muted_color", DEFAULT_OVERLAY["muted_color"])
    out["highlight_color"] = as_color("highlight_color", DEFAULT_OVERLAY["highlight_color"])
    out["panel_opacity"] = as_number("panel_opacity", 0.2, 1.0)
    out["radius"] = as_number("radius", 0, 40, integer=True)
    out["rows"] = as_number("rows", 3, 20, integer=True)
    for key in ("header", "show_event_name", "show_track", "show_clock",
                "show_target", "show_branding"):
        out[key] = as_bool(key, DEFAULT_OVERLAY[key])
    if "branding_text" in source:
        text = str(source.get("branding_text") or "").strip()
        if len(text) > 24:
            raise ValueError("branding_text maksimal 24 karakter")
        out["branding_text"] = text or DEFAULT_OVERLAY["branding_text"]
    columns = source.get("columns")
    if isinstance(columns, dict):
        for key in COLUMN_KEYS:
            if key in columns:
                if not isinstance(columns[key], bool):
                    raise ValueError(f"columns.{key} harus true/false")
                out["columns"][key] = columns[key]
    elif columns is not None:
        raise ValueError("columns harus objek")
    return out


def overlay_config_payload(cfg: Any) -> dict:
    return {
        "settings": overlay_settings(getattr(cfg, "overlay", None)),
        "defaults": {**DEFAULT_OVERLAY, "columns": dict(DEFAULT_COLUMNS)},
        "presets": [
            {"id": key, **value} for key, value in OVERLAY_PRESETS.items()
        ],
        "columns": list(COLUMN_KEYS),
        "fonts": list(FONT_CHOICES),
        "language": ("en" if str(getattr(cfg, "ui_language", "id") or "")
                     .strip().lower().startswith("en") else "id"),
        "output": {"width": WIDTH, "height": HEIGHT, "fps": FPS,
                   "container": "mp4", "video": "h264", "audio": "aac",
                   "background": "#00b140"},
    }


# ---------------------------------------------------------------------------
# ffmpeg discovery / encoding
# ---------------------------------------------------------------------------
def _ffmpeg_names() -> tuple[str, ...]:
    return ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",)


def find_ffmpeg() -> Optional[str]:
    """Locate the bundled ffmpeg executable (env override wins)."""
    override = (os.environ.get("YURLAPS_FFMPEG") or "").strip()
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path)
        found = shutil.which(override)
        if found:
            return found
        return None
    candidates: list[Path] = []
    exe_dir = Path(sys.executable).resolve().parent
    meipass = getattr(sys, "_MEIPASS", None)
    bases = [app_root(), exe_dir, exe_dir.parent]
    if meipass:
        bases.append(Path(meipass))
    for base in bases:
        for sub in ("ffmpeg", "ffmpeg/bin", "tools/ffmpeg", "tools/ffmpeg/bin",
                    "engine/ffmpeg", "engine/ffmpeg/bin"):
            for name in _ffmpeg_names():
                candidates.append(base / sub / name)
    seen = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return shutil.which("ffmpeg")


def encoder_status() -> dict:
    path = find_ffmpeg()
    return {"available": bool(path), "name": Path(path).name if path else "",
            "source": "bundled" if path and not (os.environ.get("YURLAPS_FFMPEG") or "").strip()
            else ("env" if path else "missing")}


def encode_mp4(ffmpeg: str, video_path: Path, audio_path: Optional[Path],
               out_path: Path) -> None:
    """Mux an Annex-B H.264 stream and optional WAV into an MP4 file."""
    base = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-fflags", "+genpts", "-f", "h264", "-framerate", str(FPS),
            "-i", str(video_path)]
    if audio_path is not None:
        base += ["-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0",
                 "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2"]
    else:
        base += ["-map", "0:v:0", "-an"]
    tail = ["-movflags", "+faststart", "-r", str(FPS), str(out_path)]
    attempts = [base + ["-c:v", "copy"] + tail,
                base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-pix_fmt", "yuv420p"] + tail]
    last_error = ""
    for command in attempts:
        try:
            if out_path.exists():
                out_path.unlink()
        except OSError:
            pass
        try:
            proc = subprocess.run(command, capture_output=True, text=True,
                                  timeout=ENCODE_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            last_error = str(exc)
            continue
        if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 256:
            return
        last_error = (proc.stderr or proc.stdout or "").strip()[-400:]
    raise RuntimeError("Encoder MP4 gagal: " + (last_error or "ffmpeg menolak stream"))


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
class OverlayError(ValueError):
    """Operator-facing overlay error."""


SOUND_KEYS = (
    "sound_passing", "sound_ignore", "sound_countdown", "horn_enabled",
    "horn_file", "announce_driver", "announce_position_change",
    "announce_best_lap", "announce_position_mode", "announce_lap",
    "announce_best_lap_mode", "announce_best_lap_every",
    "announce_last_lap", "announce_finish", "announce_practice_lap",
    "announce_time_up", "announce_remaining_scope",
    "tts_rate", "tts_voice", "tts_language", "beep_volume",
    "beep_duration_ms",
)


def sound_snapshot(cfg: Any) -> dict:
    return {key: getattr(cfg, key, None) for key in SOUND_KEYS}


def scope_key(scope: str, ref_id: str, sub_id: str = "") -> tuple[str, str, str]:
    scope = str(scope or "")
    ref_id = str(ref_id or "")
    sub_id = str(sub_id or "")
    if scope == "race":
        if not ref_id:
            raise OverlayError("id sesi wajib diisi")
        return scope, ref_id, ""
    if scope == "event_stage":
        if not ref_id or not sub_id:
            raise OverlayError("id Event dan id sesi wajib diisi")
        return scope, ref_id, sub_id
    raise OverlayError("scope overlay tidak dikenal")


class RenderJob:
    def __init__(self, *, scope: str, ref_id: str, sub_id: str, timeline: dict,
                 settings: dict, sound: dict, work_dir: Path):
        self.id = uuid.uuid4().hex
        self.scope = scope
        self.ref_id = ref_id
        self.sub_id = sub_id
        self.timeline = timeline
        self.settings = settings
        self.sound = sound
        self.work_dir = work_dir
        self.state = "queued"          # queued|preparing|rendering|encoding|ready|error
        self.progress = 0
        self.error = ""
        self.warnings: list[str] = []
        self.frames_rendered = 0
        self.total_frames = 0
        self.created_at = time.time()
        self.updated_at = self.created_at
        self.script: Optional[dict] = None
        self.audio_path: Optional[Path] = None
        self.video_path = work_dir / "video.h264"
        self.out_path: Optional[Path] = None
        self.result: Optional[dict] = None
        self.attached = False
        self.last_heartbeat = 0.0
        self.finalized = False
        self._done = threading.Event()

    def public(self) -> dict:
        data = {
            "id": self.id,
            "scope": self.scope,
            "ref_id": self.ref_id,
            "stage_id": self.sub_id,
            "state": self.state,
            "progress": int(max(0, min(100, self.progress))),
            "error": self.error,
            "warnings": list(self.warnings),
            "frames": self.frames_rendered,
            "total_frames": self.total_frames,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "done": self.state in ("ready", "error"),
        }
        if self.result:
            data["video"] = self.result
        return data


class OverlayRenderManager:
    def __init__(self, ctx: Any):
        self.ctx = ctx
        self._lock = threading.RLock()
        self._jobs: dict[str, RenderJob] = {}

    # -- job control ----------------------------------------------------
    def active_for(self, scope: str, ref_id: str, sub_id: str = "") -> Optional[RenderJob]:
        with self._lock:
            for job in self._jobs.values():
                if (job.scope, job.ref_id, job.sub_id) == (scope, ref_id, sub_id) \
                        and job.state not in ("ready", "error"):
                    return job
        return None

    def job(self, job_id: str) -> Optional[RenderJob]:
        with self._lock:
            return self._jobs.get(str(job_id))

    def start(self, scope: str, ref_id: str, sub_id: str = "") -> RenderJob:
        scope, ref_id, sub_id = scope_key(scope, ref_id, sub_id)
        club = self.ctx.club
        timeline = club.timeline(scope, ref_id, sub_id)
        if not timeline:
            raise OverlayError(
                "Sesi lama ini belum memiliki timeline. Overlay hanya dapat dibuat "
                "dari sesi yang dijalankan setelah fitur overlay tersedia.")
        if not find_ffmpeg():
            raise OverlayError(
                "Encoder video (ffmpeg) belum tersedia. Pasang build aplikasi Windows "
                "lengkap atau atur YURLAPS_FFMPEG menuju executable ffmpeg.")
        with self._lock:
            active = self.active_for(scope, ref_id, sub_id)
            if active is not None:
                raise OverlayError("Render overlay untuk sesi ini masih berjalan")
            work_dir = jobs_dir() / uuid.uuid4().hex
            work_dir.mkdir(parents=True, exist_ok=True)
            settings = overlay_settings(getattr(self.ctx.cfg, "overlay", None))
            job = RenderJob(scope=scope, ref_id=ref_id, sub_id=sub_id,
                            timeline=timeline, settings=settings,
                            sound=sound_snapshot(self.ctx.cfg), work_dir=work_dir)
            self._jobs[job.id] = job
        thread = threading.Thread(target=self._run, args=(job,),
                                  name=f"overlay-render-{job.id[:8]}", daemon=True)
        thread.start()
        return job

    def _touch(self, job: RenderJob, **updates) -> None:
        with self._lock:
            for key, value in updates.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    def script(self, job_id: str) -> dict:
        job = self.job(job_id)
        if not job:
            raise OverlayError("Job render tidak ditemukan")
        if job.script is None:
            return {"ok": True, "ready": False, "state": job.state,
                    "progress": job.progress, "error": job.error}
        self._touch(job, attached=True, last_heartbeat=time.monotonic())
        return {"ok": True, "ready": True, "script": job.script}

    def progress(self, job_id: str, frame: Any, total: Any = None) -> dict:
        job = self.job(job_id)
        if not job:
            raise OverlayError("Job render tidak ditemukan")
        try:
            frame_i = max(0, int(frame))
        except (TypeError, ValueError):
            frame_i = 0
        total_i = job.total_frames
        if total is not None:
            try:
                total_i = max(1, int(total))
            except (TypeError, ValueError):
                pass
        if not job.attached:
            self._touch(job, attached=True, last_heartbeat=time.monotonic())
        else:
            self._touch(job, last_heartbeat=time.monotonic())
        with self._lock:
            job.frames_rendered = frame_i
            if total_i:
                job.total_frames = total_i
            if job.state == "rendering":
                ratio = min(1.0, frame_i / float(total_i or 1))
                job.progress = int(15 + ratio * 75)
        return {"ok": True, "state": job.state, "progress": job.progress}

    def write_chunk(self, job_id: str, data: bytes) -> dict:
        job = self.job(job_id)
        if not job:
            raise OverlayError("Job render tidak ditemukan")
        if job.state not in ("rendering",) or job.finalized:
            raise OverlayError("Job render tidak sedang menerima video")
        job.work_dir.mkdir(parents=True, exist_ok=True)
        size = job.video_path.stat().st_size if job.video_path.exists() else 0
        if size + len(data) > MAX_VIDEO_BYTES:
            self.fail(job_id, "Ukuran video melebihi batas aman")
            raise OverlayError("Ukuran video melebihi batas aman")
        with open(job.video_path, "ab") as handle:
            handle.write(data)
        self._touch(job, last_heartbeat=time.monotonic())
        return {"ok": True, "bytes": size + len(data)}

    def finalize(self, job_id: str, frames: Any = None) -> dict:
        job = self.job(job_id)
        if not job:
            raise OverlayError("Job render tidak ditemukan")
        if frames is not None:
            try:
                job.frames_rendered = int(frames)
            except (TypeError, ValueError):
                pass
        job.finalized = True
        job._done.set()
        return {"ok": True}

    def fail(self, job_id: str, error: Any) -> dict:
        job = self.job(job_id)
        if not job:
            raise OverlayError("Job render tidak ditemukan")
        message = str(error or "Render gagal").strip()[:500] or "Render gagal"
        if job.state not in ("ready", "error"):
            self._touch(job, error=message, state="error", updated_at=time.time())
        job._done.set()
        return {"ok": True}

    # -- worker ---------------------------------------------------------
    def _run(self, job: RenderJob) -> None:
        try:
            self._touch(job, state="preparing", progress=3)
            audio_info = None
            cues: list[dict] = []
            try:
                audio_info, cues, warnings = build_audio_track(
                    job.timeline, job.sound, job.work_dir)
                job.warnings.extend(warnings)
            except Exception as exc:  # audio must never block the MP4
                job.warnings.append("TTS video dilewati: " + str(exc)[:160])
            audio_path = None
            audio_ms = 0
            if audio_info and Path(audio_info.get("path") or "").is_file():
                audio_path = Path(audio_info["path"])
                audio_ms = int(audio_info.get("duration_ms") or 0)
                job.audio_path = audio_path
            timeline_ms = int(job.timeline.get("duration_ms") or 0)
            max_ms = max(600, timeline_ms, audio_ms + 400 if audio_path else 0)
            total_frames = max(1, int(math.ceil(max_ms * FPS / 1000.0)))
            duration_ms = int(round(total_frames * 1000.0 / FPS))
            script_timeline = {
                "kind": job.timeline.get("kind") or "quick",
                "meta": job.timeline.get("meta") or {},
                "cfg": job.timeline.get("cfg") or {},
                "frames": job.timeline.get("frames") or [],
            }
            job.total_frames = total_frames
            job.script = {
                "job_id": job.id,
                "fps": FPS,
                "width": WIDTH,
                "height": HEIGHT,
                "duration_ms": duration_ms,
                "total_frames": total_frames,
                "has_audio": bool(audio_path),
                "tts_cues": len(cues),
                "timeline": script_timeline,
                "settings": job.settings,
                "language": ("en" if str(getattr(self.ctx.cfg, "ui_language", "id") or "")
                             .strip().lower().startswith("en") else "id"),
            }
            self._touch(job, state="rendering", progress=15,
                        last_heartbeat=time.monotonic())
            started = time.monotonic()
            while not job._done.wait(0.4):
                now = time.monotonic()
                if not job.attached and now - started > RENDER_ATTACH_TIMEOUT_S:
                    self.fail(job.id, "Jendela render tidak merespons. Pastikan aplikasi desktop "
                                     "atau browser mendukung encoder H.264.")
                    break
                if job.attached and now - job.last_heartbeat > RENDER_STALE_TIMEOUT_S:
                    self.fail(job.id, "Render berhenti merespons dan dibatalkan.")
                    break
            if job.error:
                raise RuntimeError(job.error)
            if not job.finalized:
                raise RuntimeError(job.error or "Render dibatalkan")
            self._touch(job, state="encoding", progress=94)
            ffmpeg = find_ffmpeg()
            if not ffmpeg:
                raise RuntimeError(
                    "Encoder video (ffmpeg) belum tersedia. Pasang build aplikasi Windows "
                    "lengkap atau atur YURLAPS_FFMPEG menuju executable ffmpeg.")
            if not job.video_path.is_file() or job.video_path.stat().st_size < 64:
                raise RuntimeError("Encoder tidak menerima stream video dari renderer.")
            out_path = overlay_dir() / f"overlay-{job.scope}-{uuid.uuid4().hex}.mp4"
            tmp_path = out_path.with_suffix(".part.mp4")
            try:
                encode_mp4(ffmpeg, job.video_path, audio_path, tmp_path)
                tmp_path.replace(out_path)
            except Exception:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass
                raise
            size = out_path.stat().st_size
            record = {
                "file_name": out_path.name,
                "size_bytes": size,
                "duration_ms": duration_ms,
                "has_audio": bool(audio_path),
                "frames": total_frames,
                "settings": job.settings,
                "warnings": list(job.warnings),
            }
            old = self.ctx.club.save_overlay_video(
                job.scope, job.ref_id, job.sub_id, record)
            if old and old != out_path.name:
                try:
                    (overlay_dir() / Path(old).name).unlink()
                except OSError:
                    pass
            job.out_path = out_path
            job.result = {
                "file_name": out_path.name,
                "url": video_url(job.scope, job.ref_id, job.sub_id),
                "size_bytes": size,
                "duration_ms": duration_ms,
                "has_audio": bool(audio_path),
                "frames": total_frames,
                "rendered_at": time.time(),
                "settings": job.settings,
                "warnings": list(job.warnings),
            }
            self._touch(job, state="ready", progress=100, error="")
            shutil.rmtree(job.work_dir, ignore_errors=True)
        except Exception as exc:
            message = str(exc) or "Render overlay gagal"
            if job.state not in ("error",):
                self._touch(job, state="error", error=message[:500],
                            updated_at=time.time())
            job._done.set()


def video_url(scope: str, ref_id: str, sub_id: str = "") -> str:
    from urllib.parse import urlencode
    query = {"scope": scope, "ref_id": ref_id}
    if sub_id:
        query["stage_id"] = sub_id
    return "/api/overlay/video?" + urlencode(query)


def overlay_status(ctx: Any, scope: str, ref_id: str, sub_id: str = "") -> dict:
    scope, ref_id, sub_id = scope_key(scope, ref_id, sub_id)
    club = ctx.club
    raw = club.timeline(scope, ref_id, sub_id)
    summary = timeline_summary(raw)
    video = club.overlay_video(scope, ref_id, sub_id)
    if video:
        path = overlay_dir() / Path(video["file_name"]).name
        if not path.is_file():
            club.delete_overlay_video(scope, ref_id, sub_id)
            video = None
    manager = getattr(ctx, "overlay", None)
    active = manager.active_for(scope, ref_id, sub_id) if manager else None
    encoder = encoder_status()
    can_render = bool(summary) and bool(encoder.get("available"))
    reason = None
    if not summary:
        reason = ("Sesi lama ini belum memiliki timeline. Overlay hanya dapat dibuat "
                  "dari sesi yang dijalankan setelah fitur overlay tersedia.")
    elif not encoder.get("available"):
        reason = ("Encoder video (ffmpeg) belum tersedia. Pasang build aplikasi Windows "
                  "lengkap atau atur YURLAPS_FFMPEG menuju executable ffmpeg.")
    public_video = None
    if video:
        public_video = {
            "url": video_url(scope, ref_id, sub_id),
            "file_name": video["file_name"],
            "size_bytes": video["size_bytes"],
            "duration_ms": video["duration_ms"],
            "has_audio": bool(video["has_audio"]),
            "frames": video["frames"],
            "rendered_at": video["rendered_at"],
            "warnings": video["warnings"],
        }
    return {
        "scope": scope,
        "ref_id": ref_id,
        "stage_id": sub_id,
        "available": bool(summary),
        "timeline": summary,
        "video": public_video,
        "job": active.public() if active else None,
        "encoder": encoder,
        "can_render": can_render,
        "reason": reason,
    }


def overlay_video_path(ctx: Any, scope: str, ref_id: str, sub_id: str = "") -> Optional[Path]:
    scope, ref_id, sub_id = scope_key(scope, ref_id, sub_id)
    video = ctx.club.overlay_video(scope, ref_id, sub_id)
    if not video:
        return None
    path = overlay_dir() / Path(video["file_name"]).name
    return path if path.is_file() else None
