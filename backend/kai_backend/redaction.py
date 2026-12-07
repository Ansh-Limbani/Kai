"""Secret redaction for anything KAI persists.

Conversations are stored locally, but that does not make passwords, API keys and
one-time codes safe to keep. This module removes recognizable secrets before a
message or memory row is written, across English, Gujarati and Hindi phrasing.

It is deliberately conservative about normal text: only key/value constructions
around secret words and well-known token formats are touched.
"""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_SECRET_WORDS = (
    r"password|passwd|passcode|pass\s?code|pwd|otp|one[-\s]?time\s?(?:code|password)|"
    r"pin(?:\s?code)?|secret|api[-\s]?key|apikey|access[-\s]?token|auth[-\s]?token|"
    r"bearer\s?token|token|private[-\s]?key|recovery\s?code|seed\s?phrase|"
    r"પાસવર્ડ|પાસ\s?કોડ|ગુપ્ત|ટોકન|પિન|એપીઆઈ\s?કી|"
    r"पासवर्ड|पास\s?कोड|गुप्त|टोकन|पिन|एपीआई\s?की"
)

_KV_PATTERN = re.compile(
    rf"(?i)(\b(?:{_SECRET_WORDS})\b\s*(?:is|are|hai|che|chhe|છે|है|:|=|->|—|-)?\s*)"
    r"((?:\"[^\"]{1,200}\"|'[^']{1,200}'|\S{1,200}))",
)

_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"),
)

# 13-19 digits with optional spaces/dashes, e.g. card numbers.
_CARD_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def _is_probably_card(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return 13 <= len(digits) <= 19


def redact_secrets(text: str) -> str:
    """Return ``text`` with recognizable secrets replaced by ``[REDACTED]``."""
    if not text:
        return text
    cleaned = text

    def _kv(match: re.Match[str]) -> str:
        value = match.group(2)
        stripped = value.strip("\"'")
        if not stripped:
            return match.group(0)
        if stripped.lower() in {"is", "the", "a", "an", "strong", "weak", "changed", "set"}:
            return match.group(0)
        return f"{match.group(1)}{REDACTED}"

    cleaned = _KV_PATTERN.sub(_kv, cleaned)
    for pattern in _TOKEN_PATTERNS:
        cleaned = pattern.sub(REDACTED, cleaned)

    def _card(match: re.Match[str]) -> str:
        return REDACTED if _is_probably_card(match.group(0)) else match.group(0)

    cleaned = _CARD_PATTERN.sub(_card, cleaned)
    return cleaned


def contains_secrets(text: str) -> bool:
    return bool(text) and redact_secrets(text) != text
