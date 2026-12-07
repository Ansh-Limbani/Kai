"""Deterministic intent hints for the multilingual voice pipeline.

This is a *hint* layer, not a router: the orchestrator still decides what to do.
Its job is to make correction/cancellation/question intent explicit in the system
prompt so the LLM does not treat "no, I meant Edge" as an unrelated request.

Covered languages: English, Gujarati (native + romanized) and Hindi (native +
romanized), including the common code-mixed forms.
"""

from __future__ import annotations

import re
from typing import Any, Literal

IntentKind = Literal["correction", "cancellation", "confirmation", "question", "command"]

_CORRECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    # English
    re.compile(r"\b(?:no|nope)[,!\s]+(?:i\s+)?(?:meant|mean|said|wanted|asked for)\b", re.I),
    re.compile(r"\bi\s+(?:meant|mean|said)\b", re.I),
    re.compile(r"\bthat'?s\s+not\s+what\s+i\b", re.I),
    re.compile(r"\bnot\s+[^.!?\n]{1,40}\b(?:instead|but)\b", re.I),
    re.compile(r"\binstead\b", re.I),
    re.compile(r"\bchange\s+(?:it|that)\s+to\b", re.I),
    re.compile(r"\bwrong\s+(?:app|one|window|file|person)\b", re.I),
    # Gujarati - romanized / native
    re.compile(r"\bbadle\b", re.I),
    re.compile(r"\b(?:eve|em)\s+nahi\b", re.I),
    re.compile(r"\bna[n]?[,!\s]+[^.!?\n]{0,40}\b(?:joiye|karo|kar|kholo)\b", re.I),
    re.compile(r"બદલે"),
    re.compile(r"એમ\s+નહીં"),
    re.compile(r"ના[,!\s]"),
    # Hindi - romanized / native
    re.compile(r"\bbajay\b", re.I),
    re.compile(r"\bki\s+jagah\b", re.I),
    re.compile(r"\bnahi[n]?[,!\s]+[^.!?\n]{0,40}\b(?:chahiye|karo|kholo)\b", re.I),
    re.compile(r"बजाय"),
    re.compile(r"की\s+जगह"),
    re.compile(r"नहीं[,!\s]"),
)

_CANCELLATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:cancel|abort|never\s*mind|forget\s+it|stop\s+it)\b", re.I),
    re.compile(r"\b(?:radd|chhod|chhod\s+do)\b", re.I),
    re.compile(r"રદ્દ|રદ\s+કરો|છોડ"),
    re.compile(r"रद्द|छोड़"),
)

_CONFIRMATION_WORDS = frozenset(
    {
        "yes", "yeah", "yep", "ok", "okay", "approve", "approved", "confirm",
        "proceed", "go ahead", "do it", "send it", "allow", "allow all",
    }
)

_QUESTION_STARTERS = (
    "what", "why", "how", "when", "where", "who", "which", "whose", "explain",
    "define", "meaning", "tell me about", "is it", "does it", "can you explain",
    "શું", "કેમ", "કેવી", "કેવી રીતે", "ક્યાં", "ક્યારે", "સમજાવ", "અર્થ",
    "क्या", "क्यों", "कैसे", "कहाँ", "कब", "समझाओ", "मतलब",
)


def detect_correction(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    return any(pattern.search(raw) for pattern in _CORRECTION_PATTERNS)


def detect_cancellation(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    return any(pattern.search(raw) for pattern in _CANCELLATION_PATTERNS)


def classify_intent(text: str) -> IntentKind:
    """Coarse, explainable intent hint used for prompt context and tests."""
    raw = (text or "").strip()
    if not raw:
        return "command"
    if detect_correction(raw):
        return "correction"
    if detect_cancellation(raw):
        return "cancellation"
    key = re.sub(r"[^\w\s\u0900-\u097F\u0A80-\u0AFF]+", " ", raw).strip().lower()
    if key in _CONFIRMATION_WORDS:
        return "confirmation"
    if raw.endswith("?") or key.startswith(_QUESTION_STARTERS):
        return "question"
    return "command"


def build_correction_hint(text: str, history: list[dict[str, Any]] | None = None) -> str:
    """System-prompt block that anchors a correction to the previous instruction."""
    if not detect_correction(text):
        return ""
    previous = ""
    current = (text or "").strip()
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        content = str(message.get("content") or "").strip()
        if not content or content == current:
            continue
        previous = content
        break
    lines = [
        "[User Correction]",
        "The user is revising a previous instruction. Treat this as a correction to that instruction, "
        "not as a new unrelated request.",
    ]
    if previous:
        lines.append(f'Previous instruction: "{previous[:280]}"')
    lines.append(
        "Apply the revision using the recent targets/context above. Do not ask what they mean unless the "
        "correction is genuinely ambiguous; briefly confirm the revised action."
    )
    return "\n".join(lines)
