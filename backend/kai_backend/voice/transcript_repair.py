from __future__ import annotations

import difflib
import re
from typing import Any, Iterable

from ..multilingual import GUJ_CUE_IN_DEV_RE, transliterate_devanagari_to_gujarati


_COMMON_ASR_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bchat\s+g\s*p\s*t\b", re.IGNORECASE), "ChatGPT"),
    (re.compile(r"\banti[-\s]+gravity\b", re.IGNORECASE), "Antigravity"),
    (re.compile(r"\bwhat'?s\s*app\b|\bwatt?s\s*app\b", re.IGNORECASE), "WhatsApp"),
    (re.compile(r"\bvs\s*code\b", re.IGNORECASE), "VS Code"),
    (re.compile(r"\bmicrosoft\s+teams\b", re.IGNORECASE), "Microsoft Teams"),
    (re.compile(r"\byou\s+tube\b", re.IGNORECASE), "YouTube"),
    (re.compile(r"\bdis\s+cord\b", re.IGNORECASE), "Discord"),
    (re.compile(r"\btele\s+gram\b", re.IGNORECASE), "Telegram"),
    (re.compile(r"\bscreen\s+shot\b", re.IGNORECASE), "screenshot"),
)

_GUJ_ASR_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Common Gujarati app/command/kinship phonetic slips
    (re.compile(r"વ્?હોટ્?સ\s*એપ|વોટ્?સ\s*અપ|વોટસેપ|વટ્સએપ|વૉટ્સઍપ|વાટ્સએપ"), "વોટ્સએપ"),
    (re.compile(r"(?:ચેટ|ચૅટ|શેટ)\s*જી\s*પી\s*(?:ટી|ડી)"), "ચેટજીપીટી"),
    (re.compile(r"એન્ટ[િી]\s*ગ્રેવ[િી]ટ[િી]"), "એન્ટિગ્રેવિટી"),
    (re.compile(r"ગુગલ\s+ક્ર[ોૉ]મ"), "ગૂગલ ક્રોમ"),
    (re.compile(r"ક્રૉમ|કરોમ"), "ક્રોમ"),
    (re.compile(r"ન[ોૉ]ટ\s*પેડ"), "નોટપેડ"),
    (re.compile(r"ફાયર\s*ફોક્સ"), "ફાયરફોક્સ"),
    (re.compile(r"પાવર\s*શેલ"), "પાવરશેલ"),
    (re.compile(r"(?:વી|બી|વિ)\s*એસ\s*(?:કોડ|કોર્ટ)"), "વીએસ કોડ"),
    (re.compile(r"ડ[િી]સ્?કોર્?[ડટ]"), "ડિસ્કોર્ડ"),
    (re.compile(r"ય[ુૂ]\s*ટ્ય?[ુૂ]બ"), "યુટ્યુબ"),
    (re.compile(r"ટેલ[િી]\s*ગ્રામ"), "ટેલિગ્રામ"),
    (re.compile(r"સ્ક્ર[િી]ન\s*(?:શોટ|શોર્ટ|સોટ)"), "સ્ક્રીનશોટ"),
    (re.compile(r"કેલ્?ક્યુ?લેટર"), "કેલ્ક્યુલેટર"),
    (re.compile(r"મ[િી]ન[િી]મા[ઇઈ]ઝ"), "મિનિમાઇઝ"),
    (re.compile(r"મેક્સ[િી]મા[ઇઈ]ઝ"), "મેક્સિમાઇઝ"),
    (re.compile(r"વોલ્?[યુૂ]મ|વોલમ"), "વોલ્યુમ"),
    (re.compile(r"ટા[ઇઈ]મર|ટાયમર"), "ટાઇમર"),
    (re.compile(r"ફોલ્?ડર"), "ફોલ્ડર"),
    (re.compile(r"મેસે[જઝસ]"), "મેસેજ"),
    (re.compile(r"મમ્મિ|મમી"), "મમ્મી"),
    (re.compile(r"પપા"), "પપ્પા"),
    (re.compile(r"^(?:હે|હૈ)\s+(?:કાઈ|કાય|કઈ|ગાઈ|કાય્)\b"), "હે કાય"),
)

# Devanagari-to-Gujarati command/app/postposition repair (applied ONLY in Gujarati context)
_DEV_TO_GUJ_PHRASES: tuple[tuple[str, str], ...] = (
    ("हे काई", "હે કાય"),
    ("हे काय", "હે કાય"),
    ("अरे काई", "અરે કાઈ"),
    ("केम छो", "કેમ છો"),
    ("गूगल क्रोम", "ગૂગલ ક્રોમ"),
    ("क्रोम ब्राउज़र", "ક્રોમ"),
    ("क्रोम", "ક્રોમ"),
    ("व्हाट्सएप", "વોટ્સએપ"),
    ("व्हाट्सऐप", "વોટ્સએપ"),
    ("वाट्सएप", "વોટ્સએપ"),
    ("डिस्कॉर्ड", "ડિસ્કોર્ડ"),
    ("टेलीग्राम", "ટેલિગ્રામ"),
    ("माइक्रोसॉफ्ट टीम्स", "માઈક્રોસોફ્ટ ટીમ્સ"),
    ("चैटजीपीटी", "ચેટજીપીટી"),
    ("चैट जीपीटी", "ચેટજીપીટી"),
    ("एंटीग्रैविटी", "એન્ટિગ્રેવિટી"),
    ("वीएस कोड", "વીએસ કોડ"),
    ("यूट्यूब", "યુટ્યુબ"),
    ("नोटपैड", "નોટપેડ"),
    ("कैलकुलेटर", "કેલ્ક્યુલેટર"),
    ("टर्मिनल", "ટર્મિનલ"),
    ("फाइल एक्सप्लोरर", "ફાઈલ એક્સપ્લોરર"),
    ("स्क्रीनशॉट", "સ્ક્રીનશોટ"),
    ("क्लिपबोर्ड", "ક્લિપબોર્ડ"),
    ("वॉल्यूम", "વોલ્યુમ"),
    ("टाइमर", "ટાઇમર"),
    ("बैटरी", "બેટરી"),
    ("सीपीयू", "સીપીયુ"),
    ("मेमोरी", "મેમરી"),
    ("फ़ोल्डर", "ફોલ્ડર"),
    ("फोल्डर", "ફોલ્ડર"),
    ("फ़ाइल", "ફાઈલ"),
    ("फाइल", "ફાઈલ"),
    ("मम्मी", "મમ્મી"),
    ("माँ", "મમ્મી"),
    ("पापा", "પપ્પા"),
    ("मेसेज", "મેસેજ"),
    ("मैसेज", "મેસેજ"),
    ("संदेश", "સંદેશ"),
    ("खोली दे", "ખોલી દે"),
    ("खोलो", "ખોલો"),
    ("खोल", "ખોલ"),
    ("बंद करो", "બંધ કરો"),
    ("बंद कर", "બંધ કર"),
    ("मोकलो", "મોકલો"),
    ("मोकल", "મોકલ"),
    ("भेजो", "મોકલો"),
    ("भेज", "મોકલ"),
    ("चेक करो", "ચેક કરો"),
    ("बताओ", "બતાવો"),
    ("दिखाओ", "બતાવો"),
    ("अने", "અને"),
    ("और", "અને"),
    ("हाय", "હાય"),
    ("हेलो", "હેલો"),
    ("छे", "છે"),
    ("छो", "છો"),
    ("हवे", "હવે"),
    ("पछी", "પછી"),
    ("माटे", "માટે"),
    ("में", "માં"),
    ("पर", "પર"),
    ("को", "ને"),
    ("ने", "ને"),
    ("से", "થી"),
)

_GUJARATI_CANONICAL_VOCAB: tuple[str, ...] = (
    "વોટ્સએપ", "ક્રોમ", "ડિસ્કોર્ડ", "ટેલિગ્રામ", "ચેટજીપીટી", "એન્ટિગ્રેવિટી",
    "યુટ્યુબ", "નોટપેડ", "કેલ્ક્યુલેટર", "ટર્મિનલ", "સ્ક્રીનશોટ", "ક્લિપબોર્ડ",
    "વોલ્યુમ", "ટાઇમર", "બેટરી", "મેમરી", "ફોલ્ડર", "ફાઈલ", "પ્રોજેક્ટ",
    "ડાઉનલોડ્સ", "ડોક્યુમેન્ટ્સ", "ડેસ્કટોપ", "ફાયરફોક્સ", "પાવરશેલ",
    "મિનિમાઇઝ", "મેક્સિમાઇઝ", "રિસ્ટોર", "અનમ્યૂટ", "મ્યૂટ",
    "મમ્મી", "પપ્પા", "મિત્ર", "દોસ્ત", "સંગીત", "હવામાન", "સમાચાર",
    "કમ્પ્યુટર", "લેપટોપ", "વિન્ડો", "મેસેજ", "સંદેશો", "ખોલો", "ખોલ", "ખોલી",
    "બંધ", "મોકલો", "મોકલ", "મોકલી", "બતાવો", "બતાવ", "બતાવી", "શોધો", "શોધ", "શોધી",
    "વધારો", "ઘટાડો", "તપાસો", "સમજાવો", "લખો", "વાંચો", "કરો", "કરી", "આપો", "આપ",
    "નમસ્તે", "નમસ્કાર", "ધન્યવાદ", "આભાર", "શબ્દકોશ", "સમય", "તારીખ", "અવાજ",
)

_GUJ_CUE_IN_DEV_RE = GUJ_CUE_IN_DEV_RE
_GUJ_TOKEN_RE = re.compile(r"^([\u0A80-\u0AFF]{3,})([.,!?;:]*)$")
_GUJ_POSTPOSITIONS = ("માંથી", "નું", "ને", "પર", "થી", "માં", "નો", "ની", "ના")
_GUJ_MATRA_SUFFIXES = ("ા", "િ", "ી", "ુ", "ૂ", "ે", "ૈ", "ો", "ૌ", "ં")
_DEV_CHAR_RE = re.compile(r"[\u0900-\u097F]")
_GUJ_CHAR_RE = re.compile(r"[\u0A80-\u0AFF]")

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


def _gujarati_phonetic_key(word: str) -> str:
    """Normalize common Gujarati matra/sibilant/nasal ASR confusions for fuzzy matching."""
    s = (word or "").strip()
    for a, b in (
        ("ી", "િ"),
        ("ૂ", "ુ"),
        ("ૈ", "ે"),
        ("ૌ", "ો"),
        ("ૉ", "ો"),
        ("ૅ", "ે"),
        ("શ", "સ"),
        ("ષ", "સ"),
        ("ણ", "ન"),
        ("ળ", "લ"),
        ("ં", ""),
        ("ઃ", ""),
    ):
        s = s.replace(a, b)
    return s


def _repair_devanagari_bleed(text: str, *, target_lang: str) -> str:
    """Convert Devanagari ASR bleed into Gujarati ONLY when Gujarati context/target is active."""
    if not _DEV_CHAR_RE.search(text):
        return text
    lang = (target_lang or "auto").strip().lower()
    is_gu_ctx = (
        lang in ("gu", "gu_en")
        or bool(_GUJ_CHAR_RE.search(text))
        or bool(_GUJ_CUE_IN_DEV_RE.search(text))
    )
    if not is_gu_ctx:
        return text

    # Guard homograph "मां": only treat leading "मां" before "ने"/"को" as "મમ્મી"; postpositional "मां" becomes "માં".
    out = re.sub(
        r"^(?:(?:अरे\s+काई|हे\s+का(?:य|ई))\s+)?मां(?=\s+(?:ने|को)(?![\u0900-\u097F]))",
        lambda m: m.group(0)[:-2] + "મમ્મી",
        text,
    )
    for src, dst in _DEV_TO_GUJ_PHRASES:
        out = re.sub(
            rf"(?<![\u0900-\u097F]){re.escape(src)}(?![\u0900-\u097F])",
            dst,
            out,
        )
    if _DEV_CHAR_RE.search(out):
        out = transliterate_devanagari_to_gujarati(out)
    return re.sub(r"\s+", " ", out).strip()


def _best_gujarati_candidate(
    word: str,
    *,
    candidates: list[str],
    known_word_freq: Any,
) -> str:
    best_cand = ""
    best_score = 0.0
    w_phon = _gujarati_phonetic_key(word)
    for cand in candidates:
        if abs(len(word) - len(cand)) > 2:
            continue
        # Never strip a valid trailing Gujarati vowel matra inflection or joined postposition
        if word.startswith(cand):
            rem = word[len(cand):]
            if rem in _GUJ_MATRA_SUFFIXES or rem in _GUJ_POSTPOSITIONS:
                continue
        r_char = difflib.SequenceMatcher(None, word, cand).ratio()
        r_phon = difflib.SequenceMatcher(None, w_phon, _gujarati_phonetic_key(cand)).ratio()
        if (r_char >= 0.78 and r_phon >= 0.84) or (r_phon == 1.0 and r_char >= 0.72):
            score = 0.55 * r_char + 0.45 * r_phon
            if callable(known_word_freq):
                try:
                    if int(known_word_freq(cand, "gu") or 0) > 0:
                        score += 0.05
                except Exception:
                    pass
            if score > best_score:
                best_score = score
                best_cand = cand
    return best_cand


def _repair_gujarati_tokens(
    text: str,
    *,
    guj_entities: list[str],
    known_word_freq: Any = None,
) -> str:
    """Fuzzy-repair unknown Gujarati ASR slips against user entities and canonical Gujarati vocab."""
    if not _GUJ_CHAR_RE.search(text):
        return text
    candidates: list[str] = []
    seen: set[str] = set()
    for cand in [*guj_entities, *_GUJARATI_CANONICAL_VOCAB]:
        if cand and cand not in seen and _GUJ_CHAR_RE.search(cand):
            seen.add(cand)
            candidates.append(cand)
    if not candidates:
        return text

    tokens = text.split(" ")
    out: list[str] = []
    for tok in tokens:
        m = _GUJ_TOKEN_RE.match(tok)
        if not m:
            out.append(tok)
            continue
        word, trailing = m.group(1), m.group(2)
        if word in seen:
            out.append(tok)
            continue
        if callable(known_word_freq):
            try:
                if int(known_word_freq(word, "gu") or 0) > 0:
                    out.append(tok)
                    continue
            except Exception:
                pass

        # Preserve valid inflected forms (cand + matra or cand + joined Gujarati postposition)
        exact_inflected = False
        for cand in candidates:
            if word.startswith(cand):
                rem = word[len(cand):]
                if rem in _GUJ_MATRA_SUFFIXES or rem in _GUJ_POSTPOSITIONS:
                    exact_inflected = True
                    break
        if exact_inflected:
            out.append(tok)
            continue

        # Check joined Gujarati postposition on stem (e.g., "ધરમેશને" -> "ધર્મેશને")
        repaired_pp = ""
        for pp in _GUJ_POSTPOSITIONS:
            if word.endswith(pp) and len(word) - len(pp) >= 3:
                stem = word[: -len(pp)]
                if stem in seen:
                    repaired_pp = word
                    break
                if callable(known_word_freq):
                    try:
                        if int(known_word_freq(stem, "gu") or 0) > 0:
                            repaired_pp = word
                            break
                    except Exception:
                        pass
                stem_match = _best_gujarati_candidate(stem, candidates=candidates, known_word_freq=known_word_freq)
                if stem_match:
                    repaired_pp = stem_match + pp
                    break
        if repaired_pp:
            out.append(repaired_pp + trailing)
            continue

        best_cand = _best_gujarati_candidate(word, candidates=candidates, known_word_freq=known_word_freq)
        out.append((best_cand + trailing) if best_cand else tok)
    return " ".join(out)


def repair_transcript(
    text: str,
    *,
    projects: Iterable[str] = (),
    contacts_and_facts: Iterable[str] = (),
    known_word_freq: Any = None,
    target_lang: str = "auto",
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

    cleaned = _repair_devanagari_bleed(cleaned, target_lang=target_lang)

    for pat, repl in _GUJ_ASR_REWRITES:
        cleaned = pat.sub(repl, cleaned)

    entities: list[str] = []
    guj_entities: list[str] = []
    seen_ent: set[str] = set()
    for raw in [*projects, *contacts_and_facts]:
        val = str(raw or "").strip()
        if not val:
            continue
        if _GUJ_CHAR_RE.search(val) and len(val) >= 3 and val not in guj_entities:
            guj_entities.append(val)
        low = val.lower()
        compact = re.sub(r"[^a-z0-9]", "", low)
        if len(compact) < 4 or low in seen_ent or low in _STOP_WORDS:
            continue
        seen_ent.add(low)
        entities.append(val)

    cleaned = _repair_gujarati_tokens(cleaned, guj_entities=guj_entities, known_word_freq=known_word_freq)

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
