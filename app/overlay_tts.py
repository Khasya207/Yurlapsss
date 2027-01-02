"""Video TTS cues and audio-track assembly for post-race overlay videos.

The announcement semantics intentionally mirror ``app/static/sounds.js``
(``handleRaceEvent``) so that a saved race video speaks the same names,
positions, best laps and finish calls as the live race did.  Beeps and horn
are live-only effects and are never included in the MP4 audio track.

All wording is derived from the current *global* Sound settings at render
time (language, voice, speed, announcement modes).  There are no separate
overlay TTS settings.
"""
from __future__ import annotations

import io
import math
import wave
from typing import Any, Callable, Optional

AUDIO_GAP_MS = 90

_EN_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven",
            "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
            "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty",
            "seventy", "eighty", "ninety"]
_ID_BASIC = ["nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh",
             "delapan", "sembilan", "sepuluh", "sebelas"]


def _english(language: Any) -> bool:
    return str(language or "").strip().lower().startswith("en")


def spell_english_number(value: Any) -> str:
    try:
        n = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return str(value)
    if n < 0:
        return "minus " + spell_english_number(-n)
    if n < 20:
        return _EN_ONES[n]
    if n < 100:
        tens, rest = divmod(n, 10)
        return _EN_TENS[tens] + (" " + _EN_ONES[rest] if rest else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _EN_ONES[hundreds] + " hundred" + (
            " " + spell_english_number(rest) if rest else "")
    for size, name in ((10**12, "trillion"), (10**9, "billion"),
                       (10**6, "million"), (10**3, "thousand")):
        if n >= size:
            q, rest = divmod(n, size)
            return spell_english_number(q) + " " + name + (
                " " + spell_english_number(rest) if rest else "")
    return str(n)


def spell_indonesian_number(value: Any) -> str:
    try:
        n = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return str(value)
    if n < 0:
        return "minus " + spell_indonesian_number(-n)
    if n < 12:
        return _ID_BASIC[n]
    if n < 20:
        return _ID_BASIC[n - 10] + " belas"
    if n < 100:
        tens, rest = divmod(n, 10)
        return _ID_BASIC[tens] + " puluh" + (
            " " + _ID_BASIC[rest] if rest else "")
    if n < 200:
        return "seratus" + (
            " " + spell_indonesian_number(n % 100) if n % 100 else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _ID_BASIC[hundreds] + " ratus" + (
            " " + spell_indonesian_number(rest) if rest else "")
    if n < 2000:
        return "seribu" + (
            " " + spell_indonesian_number(n % 1000) if n % 1000 else "")
    for size, name in ((10**12, "triliun"), (10**9, "miliar"),
                       (10**6, "juta"), (10**3, "ribu")):
        if n >= size:
            q, rest = divmod(n, size)
            return spell_indonesian_number(q) + " " + name + (
                " " + spell_indonesian_number(rest) if rest else "")
    return str(n)


def spell_number(value: Any, language: str = "id-ID") -> str:
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)
    if not math.isfinite(n):
        return str(value)
    english = _english(language)
    speller = spell_english_number if english else spell_indonesian_number
    whole = int(n)
    text = speller(whole)
    fraction = ""
    if n != whole:
        raw = ("%.6f" % abs(n - whole)).split(".", 1)[1].rstrip("0")
        fraction = raw
    if fraction:
        digits = " ".join(speller(int(ch)) for ch in fraction)
        text += (" point " if english else " koma ") + digits
    return text


def time_words(lap_ms: Any, language: str = "id-ID") -> str:
    try:
        raw = float(lap_ms)
    except (TypeError, ValueError, OverflowError):
        return ""
    if not math.isfinite(raw):
        return ""
    ms = max(0, int(round(raw)))
    whole = ms // 1000
    fraction = ("%03d" % (ms % 1000)).rstrip("0")
    english = _english(language)
    speller = spell_english_number if english else spell_indonesian_number
    text = speller(whole)
    if fraction:
        digits = " ".join(speller(int(ch)) for ch in fraction)
        text += (" point " if english else " koma ") + digits
    return text


def countdown_words(value: Any, language: str = "id-ID") -> str:
    try:
        index = float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)
    if math.isfinite(index) and index == int(index) and index >= 0:
        return spell_number(int(index), language)
    return str(value)


def best_lap_text(name: str, lap_ms: Any, language: str = "id-ID") -> str:
    if _english(language):
        return f"{name} best lap {time_words(lap_ms, language)} seconds"
    return f"{name} lap terbaik {time_words(lap_ms, language)} detik"


def position_phrase(name: str, position: Any, language: str = "id-ID") -> str:
    if _english(language):
        return f"{name} position {spell_number(position, language)}"
    return f"{name} posisi {spell_number(position, language)}"


def last_lap_phrase(name: str, position: Any, language: str = "id-ID") -> str:
    where = ""
    if position:
        where = ((" position " if _english(language) else " posisi ")
                 + spell_number(position, language))
    if _english(language):
        return f"{name}{where} last lap"
    return f"{name}{where} lap terakhir"


def finish_phrase(name: str, language: str = "id-ID") -> str:
    return f"{name} finished" if _english(language) else f"{name} selesai"


def time_up_phrase(name: str, language: str = "id-ID") -> str:
    if _english(language):
        return f"{name} time is up" if name else "Time is up"
    return f"{name} waktu habis" if name else "Waktu habis"


def race_finish_phrase(language: str = "id-ID") -> str:
    return "Race finished" if _english(language) else "Balapan selesai"


def remaining_words(threshold: Any, language: str = "id-ID") -> str:
    try:
        ms = float(threshold)
    except (TypeError, ValueError, OverflowError):
        ms = 0.0
    if ms >= 60000:
        count = int(round(ms / 60000.0))
        spoken = spell_number(count, language)
        if _english(language):
            return f"{spoken} {'minute' if count == 1 else 'minutes'} remaining"
        return f"sisa waktu {spoken} menit"
    count = int(round(ms / 1000.0))
    spoken = spell_number(count, language)
    if _english(language):
        return f"{spoken} {'second' if count == 1 else 'seconds'} remaining"
    return f"sisa waktu {spoken} detik"


def _name(event: dict) -> str:
    return str(event.get("tts_name") or "").strip()


def _on(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def _eq(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _numeric_part_value(value: Any) -> Optional[float]:
    number = _eq(value)
    if number is None or isinstance(value, bool):
        return None
    if number == int(number):
        return int(number)
    return number


# Structured parts mirror app/static/sounds.js and /api/tts/assemble:
# fixed phrases/number words/countdown/remaining/time come from the bank;
# only driver names (``name``) are synthesized at runtime.
def _name_part(text: Any) -> dict:
    return {"kind": "name", "text": str(text or "").strip()}


def _phrase_part(key: str) -> dict:
    return {"kind": "phrase", "key": key}


def _number_part(value: Any, language: str) -> dict:
    number = _numeric_part_value(value)
    if number is None:
        return {"kind": "text", "text": spell_number(value, language)}
    return {"kind": "number", "value": number}


def _time_part(lap_ms: Any) -> dict:
    number = _eq(lap_ms)
    if number is None:
        return {"kind": "text", "text": time_words(lap_ms)}
    return {"kind": "time", "value": number}


def _remaining_part(threshold: Any, language: str) -> dict:
    number = _eq(threshold)
    if number is None:
        return {"kind": "text", "text": remaining_words(threshold, language)}
    return {"kind": "remaining", "value": number}


def _countdown_part(value: Any, language: str) -> dict:
    number = _numeric_part_value(value)
    if number is None:
        return {"kind": "text", "text": countdown_words(value, language)}
    return {"kind": "countdown", "value": number}


def _position_parts(name: str, position: Any, language: str) -> list[dict]:
    return [_name_part(name), _phrase_part("position"),
            _number_part(position, language)]


def _best_lap_parts(name: str, lap_ms: Any) -> list[dict]:
    return [_name_part(name), _phrase_part("best_lap"),
            _time_part(lap_ms), _phrase_part("seconds")]


def build_tts_cues(timeline: dict, sound: dict) -> list[dict]:
    """Return ordered cues ``{t_ms, text, kind, parts}`` for one timeline."""
    if not isinstance(timeline, dict):
        return []
    cfg = timeline.get("cfg") if isinstance(timeline.get("cfg"), dict) else {}
    if cfg.get("sound") is False or cfg.get("sound") == 0:
        return []
    language = str(sound.get("tts_language") or "id-ID")
    english = _english(language)
    position_mode = str(sound.get("announce_position_mode") or "off")
    best_mode = str(sound.get("announce_best_lap_mode") or "off")
    raw_every = sound.get("announce_best_lap_every")
    if raw_every is None or raw_every == "":
        best_every = 3
    else:
        try:
            best_every = int(raw_every)
        except (TypeError, ValueError):
            best_every = 1
        if best_every < 1:
            best_every = 1
    staggered = str(cfg.get("start_mode") or "grid") == "staggered"
    stagger_mode = str(cfg.get("stagger_mode") or "manual")
    live_position = (not staggered) and position_mode != "off"
    remaining_scope = str(sound.get("announce_remaining_scope") or "off")

    events = [item for item in (timeline.get("events") or [])
              if isinstance(item, dict) and isinstance(item.get("event"), dict)]
    events.sort(key=lambda item: (int(item.get("t") or 0), int(item["event"].get("id") or 0)))

    cues: list[dict] = []
    pending_best: Optional[dict] = None

    def add(t_ms: Any, text: str, kind: str = "",
            parts: Optional[list[dict]] = None) -> None:
        text = str(text or "").strip()
        if not text:
            return
        try:
            t = max(0, int(t_ms))
        except (TypeError, ValueError):
            t = 0
        if not parts:
            parts = [{"kind": "text", "text": text}]
        cues.append({"t_ms": t, "text": text, "kind": kind, "parts": parts})

    for item in events:
        event = item["event"]
        try:
            item_t = int(item.get("t") or 0)
        except (TypeError, ValueError):
            item_t = 0
        kind = str(event.get("kind") or "")
        name = _name(event)
        if kind == "countdown":
            if _on(sound.get("sound_countdown")):
                add(item_t, countdown_words(event.get("value"), language), kind,
                    [_countdown_part(event.get("value"), language)])
        elif kind == "stagger_call":
            if _on(sound.get("announce_driver")) and name:
                add(item_t, name, kind, [_name_part(name)])
        elif kind == "driver_passing":
            if event.get("origin"):
                if staggered and stagger_mode != "auto":
                    add(item_t, name, kind, [_name_part(name)])
                continue
            if not name or event.get("finished") or event.get("last_lap"):
                continue
            texts: list[str] = []
            parts: list[dict] = [_name_part(name)]
            if event.get("position") and position_mode == "passing" and live_position:
                texts.append(("position " if english else "posisi ")
                             + spell_number(event.get("position"), language))
                parts += [_phrase_part("position"),
                          _number_part(event.get("position"), language)]
            if _on(sound.get("announce_lap")) and event.get("lap") is not None:
                texts.append("lap " + spell_number(event.get("lap"), language))
                parts += [_phrase_part("lap"),
                          _number_part(event.get("lap"), language)]
            if texts:
                add(item_t, name + " " + " ".join(texts), kind, parts)
        elif kind == "position_change":
            if live_position and position_mode == "changed" and name:
                add(item_t, position_phrase(name, event.get("position"), language), kind,
                    _position_parts(name, event.get("position"), language))
        elif kind == "best_lap":
            if best_mode == "immediate":
                if name:
                    add(item_t, best_lap_text(name, event.get("lap_ms"), language), kind,
                        _best_lap_parts(name, event.get("lap_ms")))
            elif best_mode == "interval":
                pending_best = event
        elif kind == "lap":
            try:
                global_lap = int(event.get("global_lap") or 0)
            except (TypeError, ValueError):
                global_lap = 0
            if pending_best and best_mode == "interval" and global_lap > 0 \
                    and global_lap % best_every == 0:
                pname = _name(pending_best)
                if pname:
                    add(item_t, best_lap_text(pname, pending_best.get("lap_ms"), language), kind,
                        _best_lap_parts(pname, pending_best.get("lap_ms")))
                pending_best = None
        elif kind == "last_lap":
            if _on(sound.get("announce_last_lap")) and name:
                where = event.get("position") if live_position else None
                parts = [_name_part(name)]
                if where:
                    parts += [_phrase_part("position"),
                              _number_part(where, language)]
                parts.append(_phrase_part("last_lap"))
                add(item_t, last_lap_phrase(name, where, language), kind, parts)
        elif kind == "driver_finish":
            if _on(sound.get("announce_finish")) and name:
                add(item_t, finish_phrase(name, language), kind,
                    [_name_part(name), _phrase_part("finished")])
        elif kind == "time_up":
            if _on(sound.get("announce_time_up")):
                parts = ([_name_part(name)] if name else []) + [_phrase_part("time_up")]
                add(item_t, time_up_phrase(name, language), kind, parts)
        elif kind == "time_remaining":
            if remaining_scope != "off":
                if staggered and remaining_scope == "first" and not event.get("first_started"):
                    continue
                threshold = event.get("threshold_ms")
                if threshold is None:
                    threshold = event.get("remaining_ms")
                words = remaining_words(threshold, language)
                parts = ([_name_part(name)] if name else []) + [
                    _remaining_part(threshold, language)]
                add(item_t, (name + " " if name else "") + words, kind, parts)
        elif kind == "finish":
            if _on(sound.get("announce_finish")):
                add(item_t, race_finish_phrase(language), kind,
                    [_phrase_part("race_finished")])
                for row in event.get("results") or []:
                    if not isinstance(row, dict):
                        continue
                    rname = _name(row)
                    if rname and row.get("position"):
                        add(item_t, position_phrase(rname, row.get("position"), language), kind,
                            _position_parts(rname, row.get("position"), language))
    cues.sort(key=lambda cue: cue["t_ms"])
    return cues


# ---------------------------------------------------------------------------
# Audio assembly
# ---------------------------------------------------------------------------
class AudioError(RuntimeError):
    pass


def _wav_info(data: bytes) -> tuple[int, int, bytes]:
    with wave.open(io.BytesIO(data), "rb") as reader:
        channels = reader.getnchannels()
        width = reader.getsampwidth()
        rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())
    return rate, channels, frames


def _to_mono16(frames: bytes, channels: int) -> bytes:
    if channels <= 1:
        return frames
    import array
    samples = array.array("h")
    samples.frombytes(frames)
    out = array.array("h")
    if channels == 2:
        for i in range(0, len(samples) - 1, 2):
            out.append(int((samples[i] + samples[i + 1]) / 2))
    else:
        for i in range(0, len(samples) - channels + 1, channels):
            out.append(int(sum(samples[i:i + channels]) / channels))
    return out.tobytes()


def _resample(frames: bytes, src_rate: int, dst_rate: int) -> bytes:
    if src_rate == dst_rate or not frames:
        return frames
    try:
        import audioop
        converted, _ = audioop.ratecv(frames, 2, 1, src_rate, dst_rate, None)
        return converted
    except Exception:
        ratio = dst_rate / float(src_rate)
        count = int(len(frames) / 2 * ratio)
        out = bytearray()
        for i in range(count):
            src = min(len(frames) // 2 - 1, int(i / ratio))
            out += frames[src * 2:src * 2 + 2]
        return bytes(out)


def default_synth(text: str, language: str, voice: str, rate: float = 1.0) -> bytes:
    """Synthesize free text at normal speed (1.0) for the overlay track.

    ``rate`` is accepted for backwards compatibility but ignored: the WAV is
    always rendered at 1.0 and the offline time-stretch applies ``tts_rate``.
    """
    from . import tts
    return tts.synthesize(text, voice_id=voice, rate=1.0, language=language)


def default_assemble(parts, language: str, voice: str) -> bytes:
    """Assemble structured cue parts from the bank at normal speed (1.0)."""
    from . import tts
    return tts.assemble(parts, voice_id=voice, language=language)


def _stretch_pcm_mono16(frames: bytes, sample_rate: int, speed: float) -> bytes:
    """Pitch-preserving WSOLA time-stretch for mono16 PCM.

    ``speed`` is the playback rate (0.7–1.0): values below 1.0 lengthen the
    audio without changing its pitch.  Uses ~40 ms Hann frames with 50%
    overlap; the analysis hop is ``hs * speed`` and each frame is aligned to
    the natural continuation of the previous frame via a decimated (±12 ms)
    cross-correlation search.
    """
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return frames
    if not math.isfinite(speed) or speed >= 0.9999 or speed <= 0.05:
        return frames
    if not frames or len(frames) < 4 or sample_rate <= 0:
        return frames
    import operator
    import sys
    from array import array
    samples = array("h")
    samples.frombytes(frames[:len(frames) - (len(frames) % 2)])
    if sys.byteorder == "big":
        samples.byteswap()
    n_in = len(samples)
    if n_in < 2:
        return frames
    frame = int(round(sample_rate * 0.040))
    if frame % 2:
        frame += 1
    if frame < 64:
        frame = 64
    hs = frame // 2
    ha = max(1, int(round(hs * speed)))
    tolerance = max(0, int(round(sample_rate * 0.012)))
    decim = 16
    out_len = max(hs, int(round(n_in / speed)))
    window = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / frame))
              for i in range(frame)]
    pad = tolerance + frame + hs + decim
    padded = array("h", samples)
    padded.extend([0] * pad)
    n_pad = len(padded)
    acc = [0.0] * (out_len + frame + hs + 8)
    mul = operator.mul
    prev_start = 0
    k = 0
    while True:
        out_pos = k * hs
        if out_pos >= out_len:
            break
        if k == 0:
            start = 0
        else:
            nominal = int(round(k * ha))
            target_start = prev_start + hs
            target_dec = padded[target_start:target_start + hs:decim]
            lo = max(0, nominal - tolerance)
            hi = min(max(0, n_pad - frame), nominal + tolerance)
            if hi < lo:
                hi = lo
            best_start = min(max(nominal, lo), hi)
            best_score = None
            if len(target_dec) > 0:
                for cand in range(lo, hi + 1, decim):
                    seg = padded[cand:cand + hs:decim]
                    score = sum(map(mul, target_dec, seg))
                    if best_score is None or score > best_score:
                        best_score = score
                        best_start = cand
            start = best_start
        prev_start = start
        for i in range(frame):
            acc[out_pos + i] += padded[start + i] * window[i]
        k += 1
    out = array("h")
    limit = min(out_len, len(acc))
    for i in range(limit):
        value = int(round(acc[i]))
        if value > 32767:
            value = 32767
        elif value < -32768:
            value = -32768
        out.append(value)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def build_audio_track(timeline: dict, sound: dict, work_dir,
                      *, synth: Optional[Callable[[str, str, str, float], bytes]] = None,
                      assemble: Optional[Callable[[list, str, str], bytes]] = None):
    """Render cues at 1.0 and write ``audio.wav`` into ``work_dir``.

    Returns ``(info_or_none, cues, warnings)``.  Missing TTS runtime is not
    fatal: the overlay still renders as a silent MP4 and a warning is
    returned.  When no announcement produces a cue, no audio is written.

    Fixed cue parts are rendered through ``assemble`` (default
    :func:`default_assemble`, which uses the pre-rendered bank); tests may
    inject a fake ``synth(text, language, voice, 1.0)`` hook instead.  The
    configured ``tts_rate`` is applied afterwards with a pitch-preserving
    WSOLA time-stretch, never during synthesis.
    """
    from pathlib import Path
    cues = build_tts_cues(timeline or {}, sound or {})
    if not cues:
        return None, [], []
    language = str(sound.get("tts_language") or "id-ID")
    voice = str(sound.get("tts_voice") or "M1")
    try:
        rate = max(0.7, min(1.0, float(sound.get("tts_rate") or 1.0)))
    except (TypeError, ValueError):
        rate = 1.0
    clips: list[tuple[int, int, bytes]] = []
    target_rate = None
    warnings: list[str] = []
    for cue in cues:
        try:
            if assemble is not None:
                parts = cue.get("parts") or [{"kind": "text", "text": cue["text"]}]
                wav = assemble(parts, language, voice)
            elif synth is not None:
                wav = synth(cue["text"], language, voice, 1.0)
            else:
                parts = cue.get("parts") or [{"kind": "text", "text": cue["text"]}]
                wav = default_assemble(parts, language, voice)
            clip_rate, channels, frames = _wav_info(wav)
            frames = _to_mono16(frames, channels)
            if target_rate is None:
                target_rate = clip_rate
            frames = _resample(frames, clip_rate, target_rate)
            if rate < 0.9999:
                frames = _stretch_pcm_mono16(frames, target_rate, rate)
            duration_ms = int(round(len(frames) / 2 * 1000.0 / target_rate))
            if duration_ms <= 0:
                continue
            clips.append((cue["t_ms"], duration_ms, frames))
        except Exception as exc:
            warnings.append("TTS video tidak tersedia: " + str(exc)[:160])
            return None, cues, warnings
    if not clips:
        return None, cues, []
    # Sequential scheduling: announcements never overlap, matching the live
    # FIFO queue.  A late cue is delayed just enough for the previous line.
    timeline_ms = int((timeline or {}).get("duration_ms") or 0)
    cursor = 0
    placed: list[tuple[int, bytes]] = []
    total_ms = 0
    for t_ms, duration_ms, frames in clips:
        start = max(int(t_ms), cursor + (AUDIO_GAP_MS if cursor else 0))
        placed.append((start, frames))
        cursor = start + duration_ms
        total_ms = cursor
    # Keep a small tail so the last word is never clipped by the video end.
    total_ms = max(total_ms + 300, timeline_ms)
    total_samples = int(total_ms * target_rate / 1000.0) + 8
    offsets = [int(start_ms * target_rate / 1000.0) * 2 for start_ms, _ in placed]
    needed = max([total_samples * 2] + [
        offset + len(frames) for offset, (_, frames) in zip(offsets, placed)])
    pcm = bytearray(needed)
    for offset, (_, frames) in zip(offsets, placed):
        pcm[offset:offset + len(frames)] = frames
    total_ms = int(math.ceil(needed / 2.0 * 1000.0 / target_rate))
    folder = Path(work_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "audio.wav"
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(target_rate)
        writer.writeframes(bytes(pcm))
    info = {
        "path": str(target),
        "sample_rate": target_rate,
        "duration_ms": total_ms,
        "last_cue_end_ms": cursor,
        "cues": len(clips),
        "texts": [cue["text"] for cue in cues],
    }
    return info, cues, warnings
