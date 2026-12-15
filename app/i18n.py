"""One UI-language layer for the web UI, API messages, and native window.

The application is Indonesian by default.  English is a presentation layer:
driver names, track names, class names, TTS language, and stored results are
never translated.  Source strings stay Indonesian so an older config remains
valid and missing translations fall back to the original text.

Both Python and the browser consume the same tables.  Pattern replacements use
``{1}`` placeholders instead of regex backreferences so the rules are portable.
"""
from __future__ import annotations

import re
from typing import Iterable

from .i18n_en import EXACT, PATTERNS

SUPPORTED = {"id": "Indonesia", "en": "English"}


def normalize_language(value) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("en"):
        return "en"
    return "id"


def _compile_patterns() -> list[tuple[re.Pattern, str]]:
    return [(re.compile(pattern), replacement) for pattern, replacement in PATTERNS]


_COMPILED = _compile_patterns()


def _expand(template: str, match: re.Match) -> str:
    def replace(part: re.Match) -> str:
        index = int(part.group(1))
        if index < 1 or index > match.re.groups:
            return ""
        return match.group(index) or ""
    return re.sub(r"\{([0-9]+)\}", replace, template)


def translate(text, language="id") -> str:
    """Translate one complete UI string, preserving surrounding whitespace."""
    if normalize_language(language) != "en" or not isinstance(text, str) or not text:
        return text
    match = re.match(r"^(\s*)(.*?)(\s*)$", text, re.S)
    if not match:
        return text
    leading, core, trailing = match.groups()
    if not core:
        return text
    key = " ".join(core.split())
    exact = EXACT.get(key)
    if exact is not None:
        return leading + exact + trailing
    for pattern, replacement in _COMPILED:
        found = pattern.match(key)
        if found:
            return leading + _expand(replacement, found) + trailing
    return text


def translate_all(values: Iterable[str], language="id") -> list[str]:
    return [translate(value, language) for value in values]


def dictionary(language="id") -> dict:
    """Tables for the browser. Indonesian needs no table at all."""
    if normalize_language(language) != "en":
        return {"language": "id", "exact": {}, "patterns": []}
    return {
        "language": "en",
        "exact": dict(EXACT),
        "patterns": [[pattern, replacement] for pattern, replacement in PATTERNS],
    }
