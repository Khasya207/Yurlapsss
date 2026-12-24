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


_MAX_DEPTH = 16
_DATE_MONTHS = {"Mei": "May", "Agu": "Aug", "Okt": "Oct", "Des": "Dec"}


def _translate_dates(text: str) -> str:
    def replace(found: re.Match) -> str:
        month = _DATE_MONTHS.get(found.group(2))
        return f"{found.group(1)} {month} {found.group(3)}" if month else found.group(0)
    return re.sub(r"\b([0-9]{1,2}) (Mei|Agu|Okt|Des) ([0-9]{4})\b", replace, text)


def _expand(template: str, match: re.Match, depth: int = 0) -> str:
    def replace(part: re.Match) -> str:
        nested = bool(part.group(1))
        index = int(part.group(2))
        if index < 1 or index > match.re.groups:
            return ""
        value = match.group(index) or ""
        if nested and depth < _MAX_DEPTH:
            return _translate_key(" ".join(value.split()), depth + 1)
        return value
    return re.sub(r"\{(\??)([0-9]+)\}", replace, template)


def _translate_key(key: str, depth: int = 0) -> str:
    exact = EXACT.get(key)
    if exact is not None:
        return exact
    if depth >= _MAX_DEPTH:
        return key
    for pattern, replacement in _COMPILED:
        found = pattern.match(key)
        if found:
            return _expand(replacement, found, depth + 1)
    return key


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
    result = _translate_dates(_translate_key(key))
    if result == key:
        return text
    return leading + result + trailing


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
