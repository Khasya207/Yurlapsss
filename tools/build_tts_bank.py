"""Pre-render the versioned Supertonic 3 announcement bank.

The bank stores every fixed announcement phrase, number word, and countdown
clip for each supported language and voice, always rendered at normal speed
(1.0).  Playback speed is applied by the player and is never part of the bank
key.

Layout written below ``--dest`` (default ``app/tts_voices/bank``)::

    <bank_version>/<language>/<voice>/phrase/<key>.wav
    <bank_version>/<language>/<voice>/word/<token>.wav
    <bank_version>/<language>/<voice>/countdown/<n>.wav

Examples::

    # Render all 8 packs (id-ID/en-US x F1/F2/M1/M2) into the bundled bank.
    python tools/build_tts_bank.py

    # Re-render only one language/voice pair.
    python tools/build_tts_bank.py --language id-ID --voice M1 --force

    # Verify an existing bundled bank without synthesizing.
    python tools/build_tts_bank.py --verify-only
    python tools/build_tts_bank.py --verify-only --dest desktop/engine/_internal/app/tts_voices/bank
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = ROOT / "app" / "tts_voices" / "bank"


def _load_tts():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import tts
    return tts


def target_path(tts, dest, kind: str, key: str, language: str, voice: str,
                *, version: str | None = None) -> Path:
    """Return the bundled-bank path for one clip."""
    revision = version or tts.bank_version()
    return Path(dest) / revision / language / voice / kind / (key + ".wav")


def _selected_languages(tts, languages) -> list[str]:
    if not languages:
        return list(tts.SUPPORTED_LANGUAGES)
    selected: list[str] = []
    for raw in languages:
        canonical = tts.parse_tts_language(raw)
        if canonical not in selected:
            selected.append(canonical)
    return selected


def _selected_voices(tts, voices) -> list[str]:
    if not voices:
        return list(tts.VOICE_IDS)
    selected: list[str] = []
    for raw in voices:
        voice = tts.get_voice(raw)["id"]
        if voice not in selected:
            selected.append(voice)
    return selected


def _default_render(tts, language: str, voice: str):
    """Load the runtime and return a 1.0-speed synthesizer for the bank."""
    info = tts.runtime_info(refresh=True)
    if not info.get("available"):
        raise RuntimeError(
            "Supertonic belum tersedia: "
            + str(info.get("detail") or "runtime tidak siap"))
    tts._load_engine()

    def render(kind: str, key: str, text: str) -> bytes:
        data = tts._synthesize_uncached(text, voice, 1.0, language)
        if not tts._valid_wav(data):
            raise RuntimeError(
                f"Supertonic tidak menghasilkan WAV valid untuk {kind}/{key}")
        return data

    return render


def verify_bank(tts, dest, languages=None, voices=None) -> dict:
    """Validate that every static clip exists and is a valid WAV.

    Returns ``{checked, errors, version}``; ``errors`` lists human-readable
    paths/reasons.  Raises ``RuntimeError`` if nothing is selected.
    """
    selected_languages = _selected_languages(tts, languages)
    selected_voices = _selected_voices(tts, voices)
    version = tts.bank_version()
    checked = 0
    errors: list[str] = []
    for language in selected_languages:
        clips = tts.static_bank_clips(language)
        for voice in selected_voices:
            for kind, key, _text in clips:
                checked += 1
                path = target_path(tts, dest, kind, key, language, voice,
                                   version=version)
                if not path.is_file():
                    errors.append(f"{path} tidak ada")
                    continue
                try:
                    data = path.read_bytes()
                except OSError as exc:
                    errors.append(f"{path}: {exc}")
                    continue
                if not tts._valid_wav(data):
                    errors.append(f"{path} bukan WAV valid")
    return {"checked": checked, "errors": errors, "version": version}


def build_bank(tts, dest=DEFAULT_DEST, *, languages=None, voices=None,
               force: bool = False, verify_only: bool = False,
               render=None, log=print) -> dict:
    """Render or verify the bundled bank; returns a summary dict.

    ``render`` may be injected by tests as ``render(kind, key, text) -> wav``;
    by default the real Supertonic engine renders each missing clip at 1.0.
    Existing valid clips are skipped unless ``force`` is set.  ``verify_only``
    never synthesizes.
    """
    selected_languages = _selected_languages(tts, languages)
    selected_voices = _selected_voices(tts, voices)
    version = tts.bank_version()
    if verify_only:
        report = verify_bank(tts, dest, selected_languages, selected_voices)
        if report["errors"]:
            raise RuntimeError(
                "Bank TTS tidak lengkap: " + "; ".join(report["errors"][:5])
                + (f" (+{len(report['errors']) - 5} lagi)"
                   if len(report["errors"]) > 5 else ""))
        log(f"OK: {report['checked']} klip bank valid ({version}).")
        return {"written": 0, "skipped": report["checked"],
                "checked": report["checked"], "version": version,
                "errors": []}
    written = 0
    skipped = 0
    for language in selected_languages:
        clips = tts.static_bank_clips(language)
        for voice in selected_voices:
            call = render if render is not None else _default_render(
                tts, language, voice)
            for kind, key, text in clips:
                path = target_path(tts, dest, kind, key, language, voice,
                                   version=version)
                if not force and path.is_file():
                    try:
                        existing = path.read_bytes()
                    except OSError:
                        existing = b""
                    if tts._valid_wav(existing):
                        skipped += 1
                        continue
                log(f"  ..  {language}/{voice}/{kind}/{key}: {text!r}")
                data = call(kind, key, text)
                if not tts._valid_wav(data):
                    raise RuntimeError(
                        f"Supertonic tidak menghasilkan WAV valid untuk "
                        f"{language}/{voice}/{kind}/{key}")
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + "."
                                     + uuid.uuid4().hex[:8] + ".tmp")
                tmp.write_bytes(data)
                tmp.replace(path)
                written += 1
            log(f"OK: paket {language}/{voice} selesai "
                f"({written} ditulis, {skipped} dilewati).")
    log(f"OK: bank TTS {version} siap "
        f"({written} ditulis, {skipped} dilewati).")
    return {"written": written, "skipped": skipped,
            "checked": written + skipped, "version": version, "errors": []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render bank pengumuman Supertonic 3 YurLaps (kecepatan 1.0)")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST,
                        help="folder akar bank (default: app/tts_voices/bank)")
    parser.add_argument("--language", action="append", default=None,
                        help="bahasa bank (id-ID / en-US); boleh diulang")
    parser.add_argument("--voice", action="append", default=None,
                        help="suara bank (F1/F2/M1/M2); boleh diulang")
    parser.add_argument("--force", action="store_true",
                        help="render ulang walau klip sudah valid")
    parser.add_argument("--verify-only", action="store_true",
                        help="hanya verifikasi bank yang ada, tanpa sintesis")
    args = parser.parse_args(argv)
    tts = _load_tts()
    print("Menyiapkan bank pengumuman Supertonic 3 ...")
    try:
        build_bank(tts, args.dest, languages=args.language, voices=args.voice,
                   force=args.force, verify_only=args.verify_only)
    except Exception as exc:
        print(f"GAGAL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
