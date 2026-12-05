from __future__ import annotations

import difflib
import re
from typing import Iterable


_COMMON_ASR_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bchat\s+g\s*p\s*t\b", re.IGNORECASE), "ChatGPT"),
    (re.compile(r"\banti[-\s]+gravity\b", re.IGNORECASE), "Antigravity"),
    (re.compile(r"\bwhat'?s\s*app\b|\bwatts?\s*app\b", re.IGNORECASE), "WhatsApp"),
    (re.compile(r"\bvs\s*code\b", re.IGNORECASE), "VS Code"),
    (re.compile(r"\bmicrosoft\s+teams\b", re.IGNORECASE), "Microsoft Teams"),
)

_STOP_WORDS = {
    "a", "an", "the", "in", "on", "at", "to", "for", "of", "and", "or",
    "open", "close", "send", "message", "hello", "hi", "hey", "kai",
    "jarvis", "today", "tomorrow", "file", "folder", "app", "screen",
    "window", "what", "which", "whom", "with", "from", "into", "over",
}


def phonetic_key(text: str) -> str:
    """Reduce a word or phrase to a normalized phonetic consonant skeleton."""
    s = re.sub(r"[^a-z0-9]", "", (text or "").lower().strip())
    for a, b in (
        ("tion", "shn"),
        ("sion", "shn"),
        ("x", "ks"),
        ("ph", "f"),
        ("ch", "k"),
        ("ck", "k"),
        ("qu", "kw"),
        ("ce", "se"),
        ("ci", "si"),
        ("cy", "sy"),
        ("c", "k"),
        ("z", "s"),
        ("y", "i"),
    ):
        s = s.replace(a, b)
    s = s.replace("h", "")
    s = re.sub(r"[aeiou]", "", s)
    return re.sub(r"([a-z])\1+", r"\1", s)


def phrase_similarity(phrase: str, target: str) -> tuple[float, float, float]:
    """Return (char_ratio, phonetic_ratio, weighted_blend) between phrase and target."""
    p_clean = re.sub(r"[^a-z0-9]", "", (phrase or "").lower())
    t_clean = re.sub(r"[^a-z0-9]", "", (target or "").lower())
    if not p_clean or not t_clean:
        return 0.0, 0.0, 0.0
    r_char = difflib.SequenceMatcher(None, p_clean, t_clean).ratio()
    pk = phonetic_key(phrase)
    tk = phonetic_key(target)
    r_phon = difflib.SequenceMatcher(None, pk, tk).ratio() if (pk and tk) else 0.0
    blend = 0.35 * r_char + 0.65 * r_phon
    return r_char, r_phon, blend


def repair_transcript(
    text: str,
    *,
    projects: Iterable[str] = (),
    contacts_and_facts: Iterable[str] = (),
    known_word_freq: Any = None,
) -> str:
    """Repair high-confidence STT phonetic slips against known apps, projects, and user contacts."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""

    # Collapse repeated mic/echo wake loops like "Hello Hey KAI Hello KAI Hey KAI!"
    cleaned = re.sub(
        r"\b(?:hello|hi|hey)\s+(?=(?:hello|hi|hey)\s+(?:kai|jarvis|jarvus)\b)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b((?:hello|hi|hey)\s+(?:kai|jarvis|jarvus))(?:\s+(?:hello|hi|hey)\s+(?:kai|jarvis|jarvus))+\b",
        r"\1",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    for pat, repl in _COMMON_ASR_REWRITES:
        cleaned = pat.sub(repl, cleaned)

    entities: list[str] = []
    seen_ent: set[str] = set()
    for raw in [*projects, *contacts_and_facts]:
        val = str(raw or "").strip()
        low = val.lower()
        compact = re.sub(r"[^a-z0-9]", "", low)
        if not val or len(compact) < 4 or low in seen_ent or low in _STOP_WORDS:
            continue
        seen_ent.add(low)
        entities.append(val)

    if not entities:
        return cleaned

    tokens = cleaned.split(" ")
    n = len(tokens)
    out: list[str] = []
    i = 0
    while i < n:
        best_span = 0
        best_entity = ""
        best_blend = 0.0
        for span in (4, 3, 2, 1):
            if i + span > n:
                continue
            chunk_tokens = tokens[i : i + span]
            if any(re.sub(r"[^a-z0-9]", "", t.lower()) == "" for t in chunk_tokens):
                continue
            if span == 1 and re.sub(r"[^a-z0-9]", "", chunk_tokens[0].lower()) in _STOP_WORDS:
                continue
            # Never start or end a multi-word replacement on a stop word like "in", "to", "open", "message"
            first_word = re.sub(r"[^a-z0-9]", "", chunk_tokens[0].lower())
            last_word = re.sub(r"[^a-z0-9]", "", chunk_tokens[-1].lower())
            if span > 1 and (first_word in _STOP_WORDS or last_word in _STOP_WORDS):
                continue

            raw_chunk = " ".join(chunk_tokens)
            stripped_chunk = raw_chunk.rstrip(".,!?;:")
            chunk_compact = re.sub(r"[^a-z0-9]", "", stripped_chunk.lower())
            if len(chunk_compact) < 4:
                continue
            if any(stripped_chunk.lower() == ent.lower() for ent in entities):
                continue
            if span == 1 and callable(known_word_freq):
                freq_val = known_word_freq(stripped_chunk, "en")
                if freq_val >= 2500:
                    continue

            for ent in entities:
                ent_compact = re.sub(r"[^a-z0-9]", "", ent.lower())
                if span == 1 and len(ent_compact) < 4:
                    continue
                r_char, r_phon, blend = phrase_similarity(stripped_chunk, ent)
                # Guard: short 4-5 char contacts require very tight phonetic + character alignment
                if len(ent_compact) < 6:
                    confident = r_char >= 0.78 and r_phon >= 0.85
                else:
                    confident = (r_phon >= 0.78 and blend >= 0.71 and r_char >= 0.50) or (r_char >= 0.84)
                if confident and blend > best_blend:
                    best_blend = blend
                    best_span = span
                    trailing = raw_chunk[len(stripped_chunk) :]
                    best_entity = ent + trailing

        if best_span > 0 and best_entity:
            out.append(best_entity)
            i += best_span
        else:
            out.append(tokens[i])
            i += 1

    return " ".join(out)
