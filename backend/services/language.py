"""Multilingual script + code-mix detection and per-call language state."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LANGUAGE_MAP: dict[str, str] = {
    "hi-IN": "Hindi",
    "en-IN": "English",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "bn-IN": "Bengali",
    "kn-IN": "Kannada",
}

_SCRIPT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[\u0900-\u097F]"), "hi-IN"),  # Devanagari (Hindi / Marathi)
    (re.compile(r"[\u0B80-\u0BFF]"), "ta-IN"),  # Tamil
    (re.compile(r"[\u0C00-\u0C7F]"), "te-IN"),  # Telugu
    (re.compile(r"[\u0C80-\u0CFF]"), "kn-IN"),  # Kannada
    (re.compile(r"[\u0A80-\u0AFF]"), "gu-IN"),  # Gujarati
    (re.compile(r"[\u0980-\u09FF]"), "bn-IN"),  # Bengali
]

_MARATHI_WORDS = {"आहे", "आहेत", "नाही", "काय", "कसे", "मला", "तुम्ही", "होय", "धन्यवाद", "कृपया"}

_HINGLISH_WORDS = {
    "haan", "nahi", "kya", "kaise", "kitna", "kitne", "batao", "bataiye",
    "theek", "accha", "acha", "bilkul", "zaroor", "shukriya", "dhanyawad",
    "namaste", "bhai", "chahiye", "milega", "karna", "hoga", "hai", "hain",
}
_LATIN_RE = re.compile(r"[A-Za-z]")


def detect_language(text: str) -> str:
    """Detect Indian language from Unicode script, or Hinglish/English from Latin text."""
    for pattern, code in _SCRIPT_PATTERNS:
        if pattern.search(text):
            if code == "hi-IN":
                devanagari_words = set(re.findall(r"[\u0900-\u097F]+", text))
                if devanagari_words & _MARATHI_WORDS:
                    return "mr-IN"
            return code

    words = set(re.findall(r"[a-z]+", text.lower()))
    if len(words & _HINGLISH_WORDS) >= 2:
        return "hi-IN"
    return "en-IN"


def is_code_mixed(text: str) -> bool:
    """True when text mixes an Indian script with Latin letters or Hinglish words."""
    has_indic = any(p.search(text) for p, _ in _SCRIPT_PATTERNS)
    has_latin = bool(_LATIN_RE.search(text))
    if has_indic and has_latin:
        return True
    words = set(re.findall(r"[a-z]+", text.lower()))
    return bool(words & _HINGLISH_WORDS) and bool(words - _HINGLISH_WORDS)


@dataclass
class LanguageState:
    """Tracks active language and code-mixing across turns of a single call."""

    current_language: str = "en-IN"
    is_code_mixed: bool = False
    history: list[str] = field(default_factory=list)

    def update(self, transcript: str) -> str:
        detected = detect_language(transcript)
        self.current_language = detected
        self.is_code_mixed = is_code_mixed(transcript)
        self.history.append(detected)
        return detected
