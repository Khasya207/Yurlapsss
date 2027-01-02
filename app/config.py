"""Konfigurasi YurLaps.

Semua setelan disimpan sebagai JSON di folder data pengguna, sehingga file .exe
bisa diletakkan di mana saja (termasuk USB stick).
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path

APP_NAME = "YurLaps"
LEGACY_APP_NAME = "StintLab"   # folder data lama (0.2.x) → dimigrasikan otomatis
APP_VERSION = "2.0.1"
DECODER_GAIN_MIN_DB = 0.0
DECODER_GAIN_MAX_DB = 49.0
DECODER_GAIN_DEFAULT_DB = 20.0


def clamp_decoder_gain(value: object,
                       default: float = DECODER_GAIN_DEFAULT_DB) -> float:
    """Return a finite tuner gain clamped to the supported 0..49 dB range."""
    try:
        gain = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        gain = default
    if gain != gain or gain in (float("inf"), float("-inf")):
        gain = default
    return max(DECODER_GAIN_MIN_DB, min(DECODER_GAIN_MAX_DB, gain))


def _decoder_extra_args(raw: str) -> list[str]:
    """Argumen tambahan decoder tanpa semua override ``-g``/``-gXX``."""
    parts = (raw or "").split()
    kept: list[str] = []
    i = 0
    while i < len(parts):
        tok = parts[i]
        if tok == "-g":
            if i + 1 < len(parts) and not parts[i + 1].startswith("-"):
                i += 2
            else:
                i += 1
            continue
        if tok.startswith("-g") and len(tok) > 2:
            i += 1
            continue
        kept.append(tok)
        i += 1
    return kept


def default_data_dir() -> Path:
    """Folder data: %APPDATA%/YurLaps di Windows, ~/.yurlaps di OS lain.

    Bisa dioverride lewat env var YURLAPS_DATA (alias lama: STINTLAB_DATA),
    berguna untuk mode portable.
    """
    env = os.environ.get("YURLAPS_DATA") or os.environ.get("STINTLAB_DATA")
    if env:
        return Path(env).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    return Path.home() / ".yurlaps"


def migrate_legacy_data() -> None:
    """Pindahkan data dari folder lama (StintLab) ke folder baru (YurLaps).

    Nama aplikasi berubah, tapi data pengguna (config.json + .sqlite3)
    tidak boleh hilang: disalin sekali, folder lama dibiarkan utuh.
    """
    import shutil

    if os.environ.get("YURLAPS_DATA") or os.environ.get("STINTLAB_DATA"):
        return                                  # folder ditentukan sendiri
    try:
        new_dir = default_data_dir()
        old_dir = (Path(os.environ.get("APPDATA") or "") / LEGACY_APP_NAME
                   if os.name == "nt" else Path.home() / ".stintlab")
        if new_dir.exists() or not old_dir.is_dir():
            return
        new_dir.mkdir(parents=True, exist_ok=True)
        for name in ("config.json", "stintlab.sqlite3"):
            src = old_dir / name
            if src.exists():
                shutil.copy2(src, new_dir / name)
        # nama file basis data ikut berganti
        if (new_dir / "stintlab.sqlite3").exists() and \
                not (new_dir / "yurlaps.sqlite3").exists():
            (new_dir / "stintlab.sqlite3").rename(new_dir / "yurlaps.sqlite3")
    except Exception:
        pass                                    # migrasi gagal bukan alasan app mati


def app_root() -> Path:
    """Folder root aplikasi (berguna saat dibundel PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass
class TransponderMapping:
    """Data personal sebuah transponder."""

    transponder_id: int
    transponder_type: str = "YUL"
    driver: str = ""
    car: str = ""
    class_name: str = ""
    note: str = ""

    @property
    def display_name(self) -> str:
        return self.driver or f"#{self.transponder_id}"


@dataclass
class Config:
    # --- decoder -----------------------------------------------------------
    zmq_endpoint: str = "tcp://127.0.0.1:5556"
    decoder_name: str = "YurLaps Decoder"

    # --- manajemen decoder (opsional, Windows) -----------------------------
    manage_decoder: bool = True        # YurLaps yang menjalankan decoder sendiri
    decoder_exe: str = ""              # kosong = cari otomatis / unduh dari GitHub
    decoder_args: str = ""             # argumen tambahan (bebas, mis. "-s data")
    decoder_gain: float = DECODER_GAIN_DEFAULT_DB  # -g <0..49> tuner gain (dB)
    decoder_bias_tee: bool = False     # -b bias tee +4.5 V
    decoder_direct_sampling: bool = False  # -D direct sampling Q-branch
    decoder_device_serial: str = ""    # -d <serial> (kosong = dongle pertama)
    decoder_devices: dict[str, dict] = field(default_factory=dict)  # serial -> enabled, gain
    decoder_use_system_clock: bool = False  # -t pakai jam sistem
    decoder_monitor: bool = False      # -m monitor mode (cetak frame)
    decoder_auto_download: bool = False # hanya YurLapsDecoder bawaan paket
    decoder_restart_max_delay: int = 30  # detik, batas backoff restart
    decoder_idle_restart: int = 15     # detik tanpa data ZMQ -> restart decoder

    # --- driver SDR (opsional) --------------------------------------------
    # Kosong = deteksi otomatis semua ID decoder yang didukung (0BDA:2838 dan
    # 0BDA:2832). Nilai lama 0x2838/0x2832 tetap diperluas ke semua ID supaya
    # config.json lama tidak membatasi deteksi ke satu PID. Field dipertahankan
    # untuk kompatibilitas config.
    driver_vid: str = ""
    driver_pid: str = ""
    driver_check_on_start: bool = True

    # --- pembaruan --------------------------------------------------------
    auto_check_updates: bool = True
    update_manifest_url: str = ""      # kosong = pakai repo default di updater.py

    # --- perilaku stint ----------------------------------------------------
    idle_split_seconds: int = 120     # idle -> stint ditutup, lap berikut = stint baru
    min_lap_seconds: float = 1.5      # lap lebih cepat dari ini diabaikan (ghost)
    beep_on_lap: bool = True
    announce_lap_times: bool = True   # suara "lap 12, 8 detik 45"
    beep_volume: float = 0.6
    beep_duration_ms: int = 80
    # Race audio policy.  Browser/desktop presentation reads these values;
    # timing itself remains independent from audio availability.
    sound_passing: bool = True
    sound_ignore: bool = True
    sound_countdown: bool = True
    horn_enabled: bool = True
    horn_file: str = "builtin"
    announce_driver: bool = False
    announce_position_change: bool = False
    announce_position_mode: str = "off"  # off / passing / changed
    announce_lap: bool = False
    announce_best_lap: bool = False
    announce_best_lap_mode: str = "interval"  # off / interval / immediate
    announce_best_lap_every: int = 3
    announce_last_lap: bool = False
    announce_finish: bool = True
    announce_practice_lap: bool = True
    announce_time_up: bool = True
    announce_remaining_scope: str = "off"  # off / first / all
    tts_rate: float = 1.0
    tts_voice: str = "M1"
    tts_language: str = "id-ID"

    # --- antarmuka ---------------------------------------------------------
    ui_language: str = "id"          # id | en (TTS language stays separate)

    # --- overlay video global (v2) ----------------------------------------
    # Gaya overlay MP4 layar hijau yang dipakai bersama semua sesi. Disimpan
    # sebagai dict JSON; validasi/isi default ada di app.overlay.overlay_settings.
    overlay: dict = field(default_factory=dict)

    # --- server lokal ------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8080
    access_token: str = ""            # kosong = tanpa token (LAN tertutup)

    # --- sinkronisasi online (opsional) -----------------------------------
    online_enabled: bool = False
    online_mode: str = "push"         # "push" (kirim ke website) | "pull" (website ambil)
    online_url: str = ""              # cth: https://hasil.klubku.id
    online_token: str = ""
    online_track: str = ""
    sync_interval: float = 2.0

    # --- identitas ---------------------------------------------------------
    # Empty until a real track/event is selected or synced from the club.
    # Keeping these blank prevents first launch from looking like a demo.
    track_name: str = ""
    event_name: str = ""

    mappings: dict[str, TransponderMapping] = field(default_factory=dict)

    # ----------------------------------------------------------------------
    def effective_decoder_args(self) -> list[str]:
        """Argumen baris perintah final untuk YurLapsDecoder.

        Gain dan opsi radio disusun dari setelan terstruktur (0..49 dB),
        sedangkan ``decoder_args`` hanya untuk tambahan bebas. Semua token
        ``-g``/``-gXX`` di ``decoder_args`` dibuang agar tidak menimpa gain
        terstruktur.
        """
        gain = clamp_decoder_gain(self.decoder_gain)
        args: list[str] = ["-g", "%g" % gain]
        if self.decoder_bias_tee:
            args.append("-b")
        if self.decoder_direct_sampling:
            args.append("-D")
        serial = (self.decoder_device_serial or "").strip()
        if serial:
            args += ["-d", serial]
        if self.decoder_use_system_clock:
            args.append("-t")
        if self.decoder_monitor:
            args.append("-m")
        try:
            port = int(self.zmq_endpoint.rsplit(":", 1)[1])
            if self.zmq_endpoint.startswith("tcp://127.0.0.1:") and 1024 <= port <= 65535:
                args += ["-p", str(port)]
        except (IndexError, TypeError, ValueError):
            pass
        args += _decoder_extra_args(self.decoder_args)
        return args

    # ----------------------------------------------------------------------
    @staticmethod
    def path() -> Path:
        return default_data_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        p = cls.path()
        if not p.exists():
            cfg = cls()
            cfg.save()
            return cfg
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        maps = {}
        for key, val in (data.pop("mappings", None) or {}).items():
            try:
                m = TransponderMapping(
                    transponder_id=int(val.get("transponder_id", key)),
                    transponder_type=val.get("transponder_type", "YUL"),
                    driver=val.get("driver", ""),
                    car=val.get("car", ""),
                    class_name=val.get("class_name", ""),
                    note=val.get("note", ""),
                )
                maps[str(m.transponder_id)] = m
            except Exception:
                continue
        cfg = cls(**data)
        cfg.mappings = maps
        changed = "decoder_gain" not in raw
        raw_gain = raw.get("decoder_gain") if "decoder_gain" in raw else None
        legacy_gain = None
        # migrasi 0.2.x: opsi radio/gain dulu hanya ada di string decoder_args
        raw_args = (cfg.decoder_args or "").strip()
        if raw_args:
            parts = raw_args.split()
            kept: list[str] = []
            i = 0
            while i < len(parts):
                tok = parts[i]
                if tok == "-g":
                    if i + 1 < len(parts) and not parts[i + 1].startswith("-"):
                        try:
                            legacy_gain = float(parts[i + 1])
                        except ValueError:
                            pass
                        i += 2
                    else:
                        i += 1
                    continue
                if tok.startswith("-g") and len(tok) > 2:
                    try:
                        legacy_gain = float(tok[2:])
                    except ValueError:
                        pass
                    i += 1
                    continue
                if tok in ("-b", "-D", "-t", "-m"):
                    setattr(cfg, {"-b": "decoder_bias_tee",
                                  "-D": "decoder_direct_sampling",
                                  "-t": "decoder_use_system_clock",
                                  "-m": "decoder_monitor"}[tok], True)
                    i += 1
                    continue
                if tok == "-d" and i + 1 < len(parts):
                    cfg.decoder_device_serial = parts[i + 1]
                    i += 2
                    continue
                if tok == "-p" and i + 1 < len(parts):
                    try:
                        port = int(parts[i + 1])
                        if 1024 <= port <= 65535:
                            cfg.zmq_endpoint = f"tcp://127.0.0.1:{port}"
                    except ValueError:
                        pass
                    i += 2
                    continue
                kept.append(tok)
                i += 1
            migrated = " ".join(kept)
            if migrated != cfg.decoder_args:
                cfg.decoder_args = migrated
                changed = True
        gain_source = raw_gain if raw_gain is not None else legacy_gain
        if gain_source is None:
            gain_source = cfg.decoder_gain
        new_gain = clamp_decoder_gain(gain_source, default=DECODER_GAIN_DEFAULT_DB)
        if raw_gain is None or raw_gain != new_gain:
            changed = True
        cfg.decoder_gain = new_gain
        clean_devices: dict[str, dict] = {}
        for serial, profile in (cfg.decoder_devices or {}).items():
            if not isinstance(profile, dict):
                changed = True
                continue
            enabled = bool(profile.get("enabled", False))
            device_gain = clamp_decoder_gain(profile.get("gain", cfg.decoder_gain),
                                             default=cfg.decoder_gain)
            clean = {"enabled": enabled, "gain": device_gain}
            if profile != clean:
                changed = True
            clean_devices[str(serial)] = clean
        if clean_devices != cfg.decoder_devices:
            changed = True
        cfg.decoder_devices = clean_devices
        if cfg.decoder_device_serial and cfg.decoder_device_serial not in cfg.decoder_devices:
            cfg.decoder_devices[cfg.decoder_device_serial] = {
                "enabled": True, "gain": cfg.decoder_gain}
            changed = True
        cfg._migrate_tts(raw)
        from .overlay import overlay_settings
        try:
            overlay = overlay_settings(raw.get("overlay"))
        except ValueError:
            overlay = overlay_settings(None)
        if overlay != getattr(cfg, "overlay", None):
            cfg.overlay = overlay
            changed = True
        if changed:
            cfg.save()
        return cfg

    def _migrate_tts(self, raw: dict) -> None:
        """Migrate legacy Piper/Kokoro TTS settings to Supertonic 3.

        Old configs may contain ``tts_voice_map``, Piper/Kokoro voice ids in
        ``tts_voice``, invalid ``tts_language`` values, and an out-of-range
        ``tts_rate``.  Normalise them and persist once so the removed keys
        disappear from ``config.json``.
        """
        from .tts import (DEFAULT_VOICE, TTSError, _clamp_rate, get_voice,
                          normalize_tts_language)
        changed = False
        if "tts_voice_map" in raw:
            changed = True
        language = normalize_tts_language(self.tts_language)
        if self.tts_language != language:
            self.tts_language = language
            changed = True
        try:
            voice = get_voice(self.tts_voice)
            voice_id = voice["id"]
        except TTSError:
            voice_id = DEFAULT_VOICE
        if self.tts_voice != voice_id:
            self.tts_voice = voice_id
            changed = True
        rate = float(_clamp_rate(self.tts_rate))
        if not isinstance(self.tts_rate, float) or self.tts_rate != rate:
            self.tts_rate = rate
            changed = True
        if changed:
            self.save()

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    # ----------------------------------------------------------------------
    def mapping_for(self, transponder_id: int) -> TransponderMapping:
        key = str(int(transponder_id))
        m = self.mappings.get(key)
        if m is None:
            m = TransponderMapping(transponder_id=int(transponder_id))
            self.mappings[key] = m
        return m

    def driver_name(self, transponder_id: int) -> str:
        return self.mapping_for(transponder_id).display_name
