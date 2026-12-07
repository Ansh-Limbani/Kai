"""Utterance assembly helpers for the voice pipeline.

The capture loop uses these pure helpers to decide whether a silence gap is a
real end-of-sentence or just a natural pause in the middle of a clause. Keeping
the heuristics pure (no I/O, no model calls) makes them cheap enough to run on
every endpoint candidate and easy to unit-test.

Languages covered: English, Gujarati (native script + romanized/Gujlish) and
Hindi (native script + romanized/Hinglish). Mixed-language tails are handled by
looking only at the final token(s).
"""

from __future__ import annotations

import re
import unicodedata

# Words that, when spoken last, strongly suggest the clause continues.
# Deliberately excludes ambiguous pronouns ("this", "that") and words that
# commonly END a complete sentence ("so", "well", "me") to avoid delaying
# execution of valid short commands.
_TRAILING_INCOMPLETE_TOKENS: frozenset[str] = frozenset(
    {
        # English connectives / determiners / prepositions / fillers
        "and", "or", "but", "then", "with", "without", "to", "for", "from",
        "of", "in", "into", "on", "at", "by", "about", "the", "a", "an",
        "my", "your", "our", "their", "his", "her", "its", "like", "than",
        "as", "because", "if", "when", "while", "which", "who", "whose",
        "plus", "also", "um", "umm", "uh", "uhh", "hmm", "hmmm", "er", "erm",
        # Gujarati - romanized
        "ane", "ne", "ke", "ma", "thi", "par", "pan", "mate", "pachi",
        "kemke", "etle", "jo", "je", "jevu", "jevi", "jevo", "sudhi",
        # Gujarati - native script
        "અને", "ને", "કે", "માં", "થી", "પર", "પણ", "માટે", "પછી",
        "કેમકે", "એટલે", "જે", "જેવું", "જેવી", "જેવો", "સુધી",
        # Hindi - romanized
        "aur", "ki", "ka", "ko", "mein", "se", "lekin", "toh", "phir", "kyunki",
        "wala", "wale", "wali", "matlab", "tak",
        # Hindi - native script
        "और", "कि", "के", "को", "में", "से", "पर", "लेकिन", "तो", "फिर",
        "क्योंकि", "जो", "वाला", "वाले", "वाली", "मतलब", "तक",
    }
)

# Trailing punctuation that unambiguously signals an unfinished clause.
_CONTINUATION_PUNCTUATION = (",", "，", "、", "...", "…", "—", "-", ":")

# Terminal punctuation that signals the speaker finished a thought.
_TERMINAL_PUNCTUATION = (".", "!", "?", "।", "॥")

_FILLER_RE = re.compile(r"\b(?:u+m+|u+h+|h+m+|e+r+m?|a+h+)\b", re.IGNORECASE)
_NON_WORD_RE = re.compile(r"[^\w\u0900-\u097F\u0A80-\u0AFF]+")
_EDGE_PUNCT_RE = re.compile(r"^[\s\.\!\?।।,;:…\-—]+|[\s\.\!\?।।,;:…\-—]+$")


def normalize_transcript(text: str) -> str:
    """Collapse whitespace and strip edge punctuation without changing wording."""
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = " ".join(normalized.split())
    return _EDGE_PUNCT_RE.sub("", normalized).strip()


def looks_incomplete(text: str) -> bool:
    """Return True when the transcript ends like a clause that is still going.

    This is a heuristic, not a promise: callers must combine it with their own
    time/size budgets so a genuinely finished sentence is never held forever.
    """
    raw = (text or "").strip()
    if not raw:
        return False

    # Explicit continuation punctuation (ellipsis, comma, dash, colon).
    if raw.endswith(("...", "…")):
        return True
    if raw.endswith(_CONTINUATION_PUNCTUATION) and not raw.endswith(("?", "!", "।", "॥")):
        return True

    core = normalize_transcript(raw)
    if not core:
        return False

    tail = core.split()[-1].lower()
    return tail in _TRAILING_INCOMPLETE_TOKENS


def merge_overlapping_transcripts(previous: str, new: str) -> str:
    """Join two transcriptions of overlapping audio without repeating words.

    Handles the common cases produced by overlapping audio windows: the new
    transcript contains the previous one, the previous one already contains the
    new one, or they share a word-level overlap at the seam.
    """
    left = normalize_transcript(previous)
    right = normalize_transcript(new)
    if not left:
        return right
    if not right:
        return left

    left_low = left.lower()
    right_low = right.lower()
    # One transcript is wholly contained in the other: keep the longer one.
    if right_low in left_low:
        return left
    if left_low in right_low:
        return right

    left_words = left.split()
    right_words = right.split()
    max_overlap = min(len(left_words), len(right_words), 12)
    for count in range(max_overlap, 0, -1):
        if [w.lower() for w in left_words[-count:]] == [w.lower() for w in right_words[:count]]:
            return " ".join(left_words + right_words[count:])
    return f"{left} {right}"


def dedupe_key(text: str) -> str:
    """Stable comparison key for duplicate-suppression (case/punctuation/fillers)."""
    lowered = unicodedata.normalize("NFKC", text or "").lower()
    lowered = _FILLER_RE.sub(" ", lowered)
    lowered = _NON_WORD_RE.sub(" ", lowered)
    return " ".join(lowered.split())
