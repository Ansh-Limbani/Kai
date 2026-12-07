from __future__ import annotations

import re
from typing import Iterable

_GUJ_RE = re.compile(r"[\u0A80-\u0AFF]")
_DEV_RE = re.compile(r"[\u0900-\u097F]")

# Spoken Romanized indicators when Whisper/user writes Hinglish or Gujlish in Latin script
_GUJLISH_HINTS = (
    "khol", "kholo", "kholi", "kholi de", "kholi aap", "bandh", "bandh kari", "chalu kar",
    "mokal", "moklo", "mokl", "mokli", "mokali", "batav", "batavo", "batavi", "padi de",
    "maro", "maru", "mari", "tamne", "tame", "ane", "pachi", "vanch", "vancho",
    "kem cho", "kem chhe", "namaste", "shodh", "shodho", "karo", "kari", "che", "chhe", "hu",
    "hatu", "mummy ne", "mom ne", "dabba", "dabi", "jamni", "baju", "chalav",
    "ketlu", "ketli", "ketlo", "avaj", "vadhar", "vadhari", "ghatad", "ochho", "ochhu", "yaad", "rakh",
    "rakhje", "muki", "muki de", "nu timer", "no timer", "lagav", "nakh", "samay", "ganu", "geet", "sambhal",
)
_HINGLISH_HINTS = (
    "kholo", "khol", "band kar", "bhejo", "bhej", "dikhao", "batao",
    "mera", "meri", "mere", "tum", "aap", "aur", "phir", "fir",
    "karo", "kar", "check kar", "dhundho", "khojo", "chalao", "sunno",
    "kaise ho", "ko whatsapp", "ko discord", "pe message", "par message",
)

# Unambiguously Gujarati words when Whisper bleeds Gujarati into Devanagari script
_GUJ_IN_DEV_CUES = (
    "मोकल", "मोकलो", "मोकली", "मोकलजे", "अने", "पछी", "केम छो", "मारुं", "तमे", "तमने",
    "तमारुं", "तामारुं", "छे", "छो", "हतुं", "नथी", "आपो", "आपजो", "खोली दे", "खोली आप",
    "खोली नाख", "खोल्यु", "खोल्युं", "बंद करी", "मूकी दे", "राखी दे", "वांचो", "शोधो",
    "डाबी", "जमणी", "केटलुं", "केटली", "केटलो", "वधार", "वधारो", "वधारी",
    "घटाड", "घटाडो", "घटाडी", "ओछो", "याद राख", "शूं", "शुं",
    "गोठवी", "सांभल", "काइ", "काई",
)
GUJ_CUE_IN_DEV_RE = re.compile(
    r"(?<![\u0900-\u097F])(?:"
    + "|".join(re.escape(cue).replace(r"\ ", r"\s+") for cue in _GUJ_IN_DEV_CUES)
    + r")(?![\u0900-\u097F])"
)

# Safe Devanagari (\u0900-\u097F) -> Gujarati (\u0A80-\u0AFF) character table
# Built without unassigned Gujarati codepoints so bleed recovery never creates invalid glyphs.
_DEV_TO_GUJ_OVERRIDES: dict[int, str] = {
    0x0900: "ઁ",  # inverted candrabindu -> candrabindu
    0x0904: "અ",  # short A -> A
    0x090E: "એ",  # short E -> E
    0x0912: "ઓ",  # short O -> O
    0x0929: "ન",  # nnna -> na
    0x0931: "ર",  # rra -> ra
    0x0934: "ળ",  # llla -> lla
    0x093A: "ે",
    0x093B: "ો",
    0x093C: "",   # strip Devanagari nukta cleanly
    0x0946: "ે",
    0x094A: "ો",
    0x094E: "ે",
    0x094F: "ો",
    0x0951: "",
    0x0952: "",
    0x0953: "",
    0x0954: "",
    0x0955: "ે",
    0x0956: "ુ",
    0x0957: "ૂ",
    0x0958: "ક",  # qa -> ka
    0x0959: "ખ",  # khha -> kha
    0x095A: "ગ",  # ghha -> ga
    0x095B: "જ",  # za -> ja
    0x095C: "ડ",  # dddha -> dda
    0x095D: "ઢ",  # rha -> ddha
    0x095E: "ફ",  # fa -> pha
    0x095F: "ય",  # yya -> ya
    0x0964: ".",  # danda
    0x0965: ".",  # double danda
    0x0972: "અ",
    0x0973: "ઓ",
    0x0974: "ઓ",
    0x0975: "ઔ",
    0x0976: "ઉ",
    0x0977: "ઊ",
    0x0978: "ડ",
}
DEV_TO_GUJ_TRANS: dict[int, str] = {}
for _cp in range(0x0900, 0x0980):
    if _cp in _DEV_TO_GUJ_OVERRIDES:
        DEV_TO_GUJ_TRANS[_cp] = _DEV_TO_GUJ_OVERRIDES[_cp]
    else:
        DEV_TO_GUJ_TRANS[_cp] = chr(_cp + 0x0180)


def transliterate_devanagari_to_gujarati(text: str) -> str:
    """Character-level Devanagari-to-Gujarati transliteration without unassigned codepoints."""
    return (text or "").translate(DEV_TO_GUJ_TRANS)

# Multi-word & script phrase replacements (ordered longest-first cleanly inside normalize function)
_APP_AND_NOUN_MAP: tuple[tuple[str, str], ...] = (
    # Gujarati script apps & desktop concepts
    ("ગૂગલ ક્રોમ", "Chrome"),
    ("ક્રોમ બ્રાઉઝર", "Chrome"),
    ("ક્રોમ", "Chrome"),
    ("વોટ્સએપ", "WhatsApp"),
    ("વોટસએપ", "WhatsApp"),
    ("વોટ્સઅપ", "WhatsApp"),
    ("વ્હોટ્સએપ", "WhatsApp"),
    ("વાટ્સએપ", "WhatsApp"),
    ("ડિસ્કોર્ડ", "Discord"),
    ("ટેલિગ્રામ", "Telegram"),
    ("સ્લેક", "Slack"),
    ("માઈક્રોસોફ્ટ ટીમ્સ", "Microsoft Teams"),
    ("ટીમ્સ", "Microsoft Teams"),
    ("ચેટજીપીટી", "ChatGPT"),
    ("ચેટ જીપીટી", "ChatGPT"),
    ("એન્ટિગ્રેવિટી", "Antigravity"),
    ("એન્ટીગ્રેવિટી", "Antigravity"),
    ("વીએસ કોડ", "VS Code"),
    ("વિઝ્યુઅલ સ્ટુડિયો કોડ", "VS Code"),
    ("એન્ડ્રોઇડ સ્ટુડિયો", "Android Studio"),
    ("નોટપેડ", "Notepad"),
    ("કેલ્ક્યુલેટર", "Calculator"),
    ("ટર્મિનલ", "Terminal"),
    ("પાવરશેલ", "PowerShell"),
    ("ફાઈલ એક્સપ્લોરર", "File Explorer"),
    ("ફાઇલ એક્સપ્લોરર", "File Explorer"),
    ("સેટિંગ્સ", "Settings"),
    ("સેટિંગ", "Settings"),
    ("સ્પોટિફાય", "Spotify"),
    ("ફાયરફોક્સ", "Firefox"),
    ("ડાઉનલોડ્સ", "Downloads"),
    ("ડાઉનલોડ", "Downloads"),
    ("ડોક્યુમેન્ટ્સ", "Documents"),
    ("ડોક્યુમેન્ટ", "Documents"),
    ("દસ્તાવેજો", "Documents"),
    ("પિક્ચર્સ", "Pictures"),
    ("ડેસ્કટોપ", "Desktop"),
    ("ફાઈલો", "files"),
    ("ફાઇલો", "files"),
    ("ફાઈલ", "file"),
    ("ફાઇલ", "file"),
    ("મમ્મી", "Mom"),
    ("મમ્મા", "Mom"),
    ("પપ્પા", "Dad"),
    ("પિતાજી", "Dad"),
    ("બેટરી", "battery"),
    ("ચાર્જિંગ", "battery"),
    ("સીપીયુ", "cpu"),
    ("રેમ", "ram"),
    ("મેમરી", "memory"),
    ("ડિસ્ક", "disk"),
    ("સિસ્ટમ ઇન્ફો", "system info"),
    ("સિસ્ટમ માહિતી", "system info"),
    ("સ્ક્રીનશોટ", "screenshot"),
    ("ફુલ સ્ક્રીન", "full screen"),
    ("સ્ક્રીન", "screen"),
    ("વિન્ડોઝ", "windows"),
    ("વિન્ડો", "window"),
    ("ક્લિપબોર્ડ", "clipboard"),
    ("ટાયમર", "timer"),
    ("ટાઇમર", "timer"),
    ("એલાર્મ", "timer"),
    ("ટાસ્કો", "tasks"),
    ("ટાસ્ક", "task"),
    ("વર્કફ્લો", "workflow"),
    ("ફોલ્ડર", "folder"),
    ("પ્રોજેક્ટ", "project"),
    ("વોલ્યુમ", "volume"),
    ("અવાજ", "volume"),
    ("ડાબી બાજુ", "left"),
    ("જમણી બાજુ", "right"),
    ("ઉપર", "top"),
    ("નીચે", "bottom"),
    # Hindi Devanagari script apps & desktop concepts
    ("गूगल क्रोम", "Chrome"),
    ("क्रोम ब्राउज़र", "Chrome"),
    ("क्रोम", "Chrome"),
    ("व्हाट्सएप", "WhatsApp"),
    ("व्हाट्सऐप", "WhatsApp"),
    ("व्हॉट्सएप", "WhatsApp"),
    ("वाट्सएप", "WhatsApp"),
    ("डिस्कॉर्ड", "Discord"),
    ("टेलीग्राम", "Telegram"),
    ("स्लैक", "Slack"),
    ("माइक्रोसॉफ्ट टीम्स", "Microsoft Teams"),
    ("टीम्स", "Microsoft Teams"),
    ("चैटजीपीटी", "ChatGPT"),
    ("चैट जीपीटी", "ChatGPT"),
    ("एंटीग्रैविटी", "Antigravity"),
    ("वीएस कोड", "VS Code"),
    ("नोटपैड", "Notepad"),
    ("कैलकुलेटर", "Calculator"),
    ("टर्मिनल", "Terminal"),
    ("फाइल एक्सप्लोरर", "File Explorer"),
    ("मम्मी", "Mom"),
    ("माँ", "Mom"),
    ("मां", "Mom"),
    ("पापा", "Dad"),
    ("बैटरी", "battery"),
    ("सीपीयू", "cpu"),
    ("रैम", "ram"),
    ("मेमोरी", "memory"),
    ("डिस्क", "disk"),
    ("सिस्टम इन्फो", "system info"),
    ("स्क्रीनशॉट", "screenshot"),
    ("क्लिपबोर्ड", "clipboard"),
    ("टाइमर", "timer"),
    ("टास्क", "task"),
    ("वर्कफ़्लो", "workflow"),
    ("फ़ोल्डर", "folder"),
    ("फोल्डर", "folder"),
    ("प्रोजेक्ट", "project"),
    ("वॉल्यूम", "volume"),
    ("आवाज़", "volume"),
    ("बाएँ", "left"),
    ("दाएँ", "right"),
    ("बाएं", "left"),
    ("दाएं", "right"),
    # Romanized Hindi / Gujarati & canonical app variations
    ("wattsapp", "WhatsApp"),
    ("watsapp", "WhatsApp"),
    ("whatsap", "WhatsApp"),
    ("whatsapp", "WhatsApp"),
    ("discord", "Discord"),
    ("telegram", "Telegram"),
    ("slack", "Slack"),
    ("chatgpt", "ChatGPT"),
    ("antigravity", "Antigravity"),
    ("chrome", "Chrome"),
    ("youtube", "YouTube"),
    ("mummy", "Mom"),
    ("mummi", "Mom"),
    ("mamma", "Mom"),
    ("pappa", "Dad"),
    ("avaj", "volume"),
    ("awaaz", "volume"),
    ("awaz", "volume"),
)

_KINSHIP_FALLBACKS: dict[str, tuple[str, ...]] = {
    "mom": ("Mom", "Mummy", "Maa", "Mother", "Amma", "મમ્મી", "मम्मी"),
    "મમ્મી": ("Mom", "Mummy", "Maa", "મમ્મી"),
    "मम्मी": ("Mom", "Mummy", "Maa", "मम्मी"),
    "mummy": ("Mummy", "Mom", "Maa"),
    "dad": ("Dad", "Papa", "Father", "પપ્પા", "पापा"),
    "પપ્પા": ("Dad", "Papa", "પપ્પા"),
    "पापा": ("Dad", "Papa", "पापा"),
}

_GUJ_GREETINGS = {"નમસ્તે", "નમસ્કાર", "કેમ છો", "તમે કેમ છો", "હાય", "હેલો", "સુપ્રભાત", "મજામાં"}
_HI_GREETINGS = {"नमस्ते", "नमस्कार", "कैसे हो", "कैसे हैं", "क्या हाल", "हेलो", "सुप्रभात"}
_MIX_GREETINGS = {"kem cho", "kem chhe", "maja ma", "kaise ho", "kya haal", "namaste", "namaskar", "hello bhai", "hi bhai"}


def has_gujarati_cues(text: str) -> bool:
    """Return True only when explicit Gujarati script or uniquely Gujarati words appear."""
    if not text:
        return False
    if _GUJ_RE.search(text):
        return True
    return bool(GUJ_CUE_IN_DEV_RE.search(text))


_has_gujarati_cues = has_gujarati_cues


def _recover_devanagari_bleed(text: str) -> str:
    """Convert Devanagari script bleed into Gujarati ONLY when Gujarati cues are present."""
    if not text or not _DEV_RE.search(text) or not has_gujarati_cues(text):
        return text
    # First translate known Devanagari app/concept nouns (e.g. व्हाट्सएप -> WhatsApp, मम्मी -> Mom)
    # before character-level transliteration so English names are preserved cleanly.
    # Guard homograph "मां": only treat leading "मां" before "ने"/"को" as Mom; postpositional "मां" becomes "માં".
    out = re.sub(
        r"^(?:(?:अरे\s+काई|हे\s+का(?:य|ई))\s+)?मां(?=\s+(?:ने|को)(?![\u0900-\u097F]))",
        lambda m: m.group(0)[:-2] + " Mom ",
        text,
    )
    for src, dst in _APP_AND_NOUN_MAP:
        if _DEV_RE.search(src) and src != "मां":
            out = out.replace(src, f" {dst} ")
    out = transliterate_devanagari_to_gujarati(out)
    return re.sub(r"\s+", " ", out).strip()


def detect_user_language(text: str) -> str:
    """Detect whether user input is Gujarati ('gu'), Hindi ('hi'), mixed Roman ('gujlish'/'hinglish'), or English."""
    raw = (text or "").strip()
    if not raw:
        return "en"
    gu_count = len(_GUJ_RE.findall(raw))
    hi_count = len(_DEV_RE.findall(raw))
    if _has_gujarati_cues(raw) and (gu_count > 0 or hi_count > 0):
        return "gu"
    if gu_count >= 2 or (gu_count > 0 and gu_count >= hi_count):
        return "gu"
    if hi_count >= 2 or hi_count > 0:
        return "hi"
    low = f" {raw.lower()} "
    guj_score = sum(1 for tok in _GUJLISH_HINTS if f" {tok} " in low or f" {tok}" in low)
    hi_score = sum(1 for tok in _HINGLISH_HINTS if f" {tok} " in low or f" {tok}" in low)
    if guj_score >= 2 or (guj_score == 1 and hi_score == 0 and any(w in low for w in (" mokal", " moklo", " mokli", " ane ", " pachi ", " batav", " ne ", " chhe", " muki", " kholi", " vadhar", " ghatad"))):
        return "gujlish"
    if hi_score >= 2 or (hi_score == 1 and any(w in low for w in (" bhejo", " bhej", " dikhao", " batao", " aur ", " kholo", " karo"))):
        return "hinglish"
    return "en"


def expand_recipient_aliases(recipient: str) -> tuple[str, ...]:
    """Return ordered fallback names for kinship / Indian-script contact names (e.g. 'મમ્મી'/'Mom'/'Mummy')."""
    clean = (recipient or "").strip()
    if not clean:
        return ()
    low = clean.lower()
    out: list[str] = [clean]
    for cand in _KINSHIP_FALLBACKS.get(low, ()):
        if cand not in out:
            out.append(cand)
    return tuple(out)


_DIGIT_TRANS = str.maketrans("૦૧૨૩૪૫૬૭૮૯०१२३४५६७८९", "01234567890123456789")


def _replace_known_nouns(text: str) -> str:
    out = (text or "").translate(_DIGIT_TRANS)
    # Detach joined Gujarati postpositions (e.g. "મમ્મીને", "વોટ્સએપમાં", "ધર્મને") when safe (skip verb participles -ીને/-ઈને)
    out = re.sub(
        r"([A-Za-z0-9\u0A80-\u0AFF]{2,})(માં|પર|થી)(?=\s|$|[.,!?])",
        r"\1 \2",
        out,
    )
    out = re.sub(
        r"([A-Za-z0-9\u0A80-\u0AFF]{2,})(?<!ી)(?<!ઈ)(ને)(?=\s|$|[.,!?])",
        r"\1 \2",
        out,
    )
    for src, dst in _APP_AND_NOUN_MAP:
        if _GUJ_RE.search(src) or _DEV_RE.search(src):
            out = out.replace(src, f" {dst} ")
        else:
            out = re.sub(rf"\b{re.escape(src)}\b", dst, out, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", out).strip()


def _translate_short_msg_body(msg: str) -> str:
    mlow = (msg or "").strip()
    trans = {
        "હાય": "hi",
        "હાઈ": "hi",
        "હાઇ": "hi",
        "हाय": "hi",
        "હેલો": "hello",
        "હેલ્લો": "hello",
        "हेलो": "hello",
        "કેમ છો": "kem cho",
        "ગુડ મોર્નિંગ": "good morning",
        "સુપ્રભાત": "good morning",
        "ગુડ નાઈટ": "good night",
        "શુભ રાત્રિ": "good night",
        "થેન્ક્યુ": "thank you",
    }
    return trans.get(mlow, mlow)


_GUJ_NUM_WORDS: dict[str, str] = {
    "એક": "1",
    "બે": "2",
    "ત્રણ": "3",
    "ચાર": "4",
    "પાંચ": "5",
    "છ": "6",
    "સાત": "7",
    "આઠ": "8",
    "નવ": "9",
    "દસ": "10",
    "પંદર": "15",
    "વીસ": "20",
    "ત્રીસ": "30",
    "ek": "1",
    "be": "2",
    "tran": "3",
    "char": "4",
    "panch": "5",
    "paanch": "5",
    "das": "10",
}


def _replace_guj_num_words(text: str) -> str:
    out = text
    for word, dig in _GUJ_NUM_WORDS.items():
        if _GUJ_RE.search(word):
            out = re.sub(rf"(?<!\S){re.escape(word)}(?=\s+(?:સેકન્ડ|સેકંડ|મિનિટ|કલાક))", dig, out)
        else:
            out = re.sub(rf"\b{re.escape(word)}\b(?=\s+(?:second|sec|minute|min|hour|hr))", dig, out, flags=re.IGNORECASE)
    return out


def _normalize_single_clause(clause: str, *, allow_dev_bleed_recovery: bool = False) -> str:
    work = clause.strip().strip(".,!?|।")
    if allow_dev_bleed_recovery or (_DEV_RE.search(work) and _has_gujarati_cues(work)):
        work = _recover_devanagari_bleed(work)
    s = _replace_known_nouns(work)
    # Strip natural Gujarati/Hindi conversational filler prefixes & clause-joiner remnants (", અને ...")
    for _ in range(2):
        s = re.sub(
            r"^(?:અને|और|ane|aur|જરા|જરીક|પ્લીઝ|કૃપા\s+કરીને|પ્લીસ|ભાઈ|ઝટ|ફટાફટ|એવું\s+કર(?:ો)?|એક\s+કામ\s+કર(?:ો)?|ऐसा\s+कर(?:ो)?|एक\s+काम\s+कर(?:ो)?|please|zara|bhai)\s+",
            "",
            s,
            flags=re.IGNORECASE,
        ).strip()
        s = re.sub(r"^(?:મારે|મારા\s+માટે|મને|હું)\s+", "", s, flags=re.IGNORECASE).strip()
    low = s.lower()

    # Check if already clean English tool phrasing
    if not (_GUJ_RE.search(s) or _DEV_RE.search(s) or detect_user_language(s) in ("gujlish", "hinglish")):
        return s

    # 1. Direct messaging patterns in Gujarati / Hindi / Gujlish / Hinglish
    # Pattern C (checked before Pattern A because "<app> par/ma <rec> ne ..." is more specific than optional verbs):
    m_app_first = re.match(
        r"^(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:પર|માં|पर|पे|में|par|pe|on)\s+(.+?)\s*(?:ને|को|ne|ko)\s+(.+?)\s*(?:મેસેજ\s+|मैसेज\s+|मेसेज\s+|message\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|કહ(?:ે|ો|ેજો|ેજે|ી\s+દે)?|લખ(?:ો|જે|ી\s+દે)?|भेज(?:ो|ें)?|कर(?:ो)?|mokl(?:o|i\s+de|i\s+aap|i\s+nakh)?|mokal(?:o|je|i\s+de|i\s+aap|i\s+nakh)?|mokali\s+(?:de|aap)|bhej(?:o)?|send(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_app_first:
        app_n, rec, msg = m_app_first.group(1).strip(), m_app_first.group(2).strip(), _translate_short_msg_body(m_app_first.group(3))
        return f"open {app_n} and message {rec} {msg}"

    # Pattern A: "<app> open/khol and <recipient> ne/ko <msg> mokal/bhej"
    m_app_msg = re.match(
        r"^(?:open\s+|launch\s+)?(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:ખોલ(?:ો|ી\s+ને|ી\s+દે|ી\s+આપ)?|ખોલોને|જઈ\s*ને|જઈને|ચાલુ\s+કર(?:ો|ી\s+દે)?|खोल(?:ो|ें|कर)?|चालू\s+कर(?:ो)?|khol(?:o|i\s+de)?|open)?\s*(?:અને|પછી|और|फिर|ane|pachi|aur|phir|and)?\s*(.+?)\s*(?:ને|નો|પર|માં|માટે|को|पर|पे|में|के\s+लिए|ne|ko|par|pe)\s+(.+?)\s*(?:મેસેજ\s+|મેસેज\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|લખ(?:ો|જે|ી\s+દે|ી\s+આપ)?|કહ(?:ે|ો|ેજો|ેજે|ી\s+દે)?|કર(?:ો|ી\s+દે|ી\s+આપ)?|भेज(?:ो|ें|देना)?|कर(?:ो|दो)?|लिख(?:ो)?|mokal(?:o|je|i\s+de|i\s+aap|i\s+nakh)?|mokl(?:o|i\s+de|i\s+aap)?|bhej(?:o)?|send(?:\s+karo?)?|message(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_app_msg:
        app_n, rec, msg = m_app_msg.group(1).strip(), m_app_msg.group(2).strip(), _translate_short_msg_body(m_app_msg.group(3))
        rec = re.sub(r"^(?:માં|પર|par|pe|on)\s+", "", rec, flags=re.IGNORECASE).strip()
        rec = re.sub(r"\s+(?:ને|को|ne|ko)$", "", rec, flags=re.IGNORECASE).strip()
        return f"open {app_n} and message {rec} {msg}"

    # Pattern B: "<recipient> ne/ko <app> par/pe <msg> mokal/bhej"
    m_rec_app = re.match(
        r"^(.+?)\s*(?:ને|को|ne|ko)\s+(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:પર|માં|માટે|પરથી|पर|पे|में|par|pe|on)\s+(.+?)\s*(?:મેસેज\s+|મેસેજ\s+|मैसेज\s+|मेसेज\s+|message\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|કહ(?:ે|ો|ેજો|ેજે|ી\s+દે)?|લખ(?:ો|જે|ી\s+દે|ી\s+આપ)?|કર(?:ો|ી\s+દે)?|भेज(?:ो|ें|ना)?|कर(?:ो)?|mokl(?:o|i\s+de|i\s+aap|i\s+nakh)?|mokal(?:o|je|i\s+de|i\s+aap|i\s+nakh)?|mokali\s+(?:de|aap)|bhej(?:o)?|send(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_rec_app:
        rec, app_n, msg = m_rec_app.group(1).strip(), m_rec_app.group(2).strip(), _translate_short_msg_body(m_rec_app.group(3))
        return f"open {app_n} and message {rec} {msg}"

    # 2. System telemetry / battery / CPU / RAM / disk
    if any(k in low for k in ("battery", "cpu", "ram", "memory", "disk", "system info")) and any(
        v in low
        for v in (
            "ચેક", "બતાવ", "કેટલી", "કેટલું", "કેટલો", "કેવી", "તપાસ", "સ્ટેટસ", "આપ", "જણાવ",
            "चेक", "दिखाओ", "बताओ", "कितनी", "कितना",
            "check", "batav", "batao", "dikhao", "status", "ketli", "ketlu", "ketlo", "kevi",
        )
    ):
        return "check system info"

    # 3. Screenshot / Screen Read / Clipboard
    if "screenshot" in low and any(v in low for v in ("લે", "લો", "પાડ", "ખેંચ", "ले", "लो", "खींच", "take", "le", "lo", "kar", "pad", "padi")):
        return "take screenshot"
    if "screen" in low and any(v in low for v in ("વાંચ", "જો", "બતાવ", "ખુલ્લું", "સમજાવ", "देख", "पढ़", "बता", "read", "see", "what", "vanch", "vancho")):
        return "read screen"
    if "clipboard" in low and any(v in low for v in ("વાંચ", "બતાવ", "શું", "पढ़", "दिखा", "read", "batav", "dikha", "show", "shu")):
        return "read clipboard"

    # 4. Volume / Mute / Media (checked BEFORE generic open/close so "અવાજ બંધ કર" -> mute volume)
    if "volume" in low:
        if any(w in low for w in ("વધાર", "ઉપર", "ઊંચો", "તેજ", "ફુલ", "बढ़ा", "ऊपर", "badha", "vadhar", "up", "high")):
            return "volume up"
        if any(w in low for w in ("ઘટાડ", "ઓછો", "ઓછું", "નીચે", "ધીમ", "कम", "नीचे", "ghatad", "ochho", "kam", "down", "low")):
            return "volume down"
        if any(w in low for w in ("અનમ્યૂટ", "અનમ્યુટ", "ચાલુ", "ખોલ", "શરૂ", "अनम्यूट", "unmute", "chalu", "on")):
            return "unmute volume"
        if any(w in low for w in ("બંધ", "મ્યૂટ", "મ્યુટ", "बंद", "म्यूट", "mute", "bandh", "off")):
            return "mute volume"
    if any(w in low for w in ("અનમ્યૂટ", "અનમ્યુટ", "unmute")):
        return "unmute volume"
    if any(w in low for w in ("મ્યૂટ", "મ્યુટ")) or re.search(r"\bmute\b", low):
        return "mute volume"
    if any(w in low for w in ("આગળનું ગીત", "આગળનું સોંગ", "નેક્સ્ટ ગીત", "નેક્સ્ટ સોંગ", "નેક્સ્ટ ટ્રેક", "aagal nu git", "next song", "next track")):
        return "next track"
    if any(w in low for w in ("પાછળનું ગીત", "પાછલું ગીત", "પ્રિવિયસ ગીત", "પ્રિવિયસ સોંગ", "પ્રિવિયસ ટ્રેક", "pachhal nu git", "previous song", "previous track")):
        return "previous track"
    if not any(yt in low for yt in ("youtube", "યુટ્યુબ", "યૂટ્યુબ", "यूट्यूब")) and any(w in low for w in ("ગીત", "ગાણું", "મ્યુઝિક", "સંગીત", "સોંગ", "ટ્રેક", "music", "song", "ganu", "git")) and any(
        v in low for v in ("ચલાવ", "વગાડ", "પોઝ", "રોક", "થોભાવ", "બંધ", "ચાલુ", "play", "pause", "resume", "chalav", "vagad", "rok", "bandh")
    ):
        return "play pause"

    # 5. Memory remember / recall
    if any(
        p in low
        for p in (
            "મેં શું કહ્યું હતું", "મેં શું યાદ રાખવા", "મેં શું સેવ કર્યું", "મારી મેમરી બતાવ",
            "મેમરી બતાવ", "યાદ કરેલી માહિતી", "શું યાદ છે",
            "me shu kahyu hatu", "shu yaad rakh", "mari memory", "memory batav",
        )
    ):
        return "recall memory"
    m_rem_lead = re.match(
        r"^(?:યાદ\s+રાખ(?:ો|જે|જો|ી\s+લે|ી\s+લેજે)?|નોંધી\s+લે(?:જો)?|સેવ\s+કર(?:ો|ી\s+રાખ|ી\s+લે)?|yaad\s+rakh(?:o|je|i\s+le)?|yad\s+rakh(?:o|je)?)\s*(?:કે|ke|that)?\s*(.+)$",
        s,
        re.IGNORECASE,
    )
    if m_rem_lead and len(m_rem_lead.group(1).strip()) >= 2:
        return f"remember that {m_rem_lead.group(1).strip()}"
    m_rem_tail = re.match(
        r"^(.+?)\s+(?:યાદ\s+રાખ(?:ો|જે|જો|ી\s+લે|ી\s+લેજે)?|સેવ\s+કર(?:ી\s+રાખ|ી\s+લે)?|yaad\s+rakh(?:o|je)?|yad\s+rakh(?:o|je)?)$",
        s,
        re.IGNORECASE,
    )
    if m_rem_tail and len(m_rem_tail.group(1).strip()) >= 2:
        return f"remember that {m_rem_tail.group(1).strip()}"

    # 6. Find tasks / Health audit
    if ("task" in low or "tasks" in low) and any(
        v in low for v in ("શોધ", "બતાવ", "લખેલા", "ફેલ", "ચાલુ", "दिखाओ", "खोजो", "ढूंढो", "फेल", "batav", "dikhao", "dhundho", "find", "list")
    ):
        if any(f in low for f in ("ફેલ", "નિષ્ફળ", "fail", "फेल")):
            return "find failed tasks"
        if any(r in low for r in ("ચાલુ", "running", "चालू")):
            return "find running tasks"
        return "find tasks"

    # 7. YouTube / Google / Web search & Live online research
    m_yt = re.match(
        r"^(?:યુટ્યુબ|યૂટ્યુબ|यूट्यूब|youtube)\s+(?:પર|માં|पर|पे|में|par|pe|on)\s+(.+?)(?:\s+(?:ચલાવ(?:ો|ી\s+દે)?|વગાડ(?:ો|ી\s+દે)?|શોધ(?:ો|ી\s+દે|ી\s+આપ)?|મૂક(?:ો|ી\s+દે)?|બતાવ(?:ો)?|सर्च\s+कर(?:ो)?|चलाओ|बजाओ|खोजो|chalao|chalavi\s+de|bajao|shodh(?:o)?|search(?:\s+kar(?:o)?)?|play(?:\s+kar(?:o|i\s+de)?)?))?$",
        s,
        re.IGNORECASE,
    )
    if m_yt and len(m_yt.group(1).strip()) >= 2:
        return f"search youtube for {m_yt.group(1).strip()}"

    m_ggl = re.match(
        r"^(?:ગૂગલ|google)\s+(?:પર|માં|માટે|par|pe|on)\s+(.+?)\s+(?:શોધ(?:ો|ી\s+દે|ી\s+આપ)?|સર્ચ\s+કર(?:ો|ી\s+દે|ી\s+આપ)?|ખોજ(?:ો)?|બતાવ(?:ો)?|shodh(?:o)?|search(?:\s+kar(?:o)?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_ggl and len(m_ggl.group(1).strip()) >= 2:
        return f"search google for {m_ggl.group(1).strip()}"

    m_res = re.match(
        r"^(?:ઓનલાઇન|ઑનલાઇન|વેબ\s+પર|ગૂગલ\s+પર|ऑनलाइन|वेब\s+पर|गूगल\s+पर|online|google\s+par|web\s+par)?\s*(.+?)\s+(?:વિશે\s+|પર\s+|के\s+बारे\s+में\s+)?(?:ઓનલાઇન\s+|ऑनलाइन\s+|online\s+)?(?:શોધ(?:ો|ી\s+આપ|ી\s+દે)?|સર્ચ\s+કર(?:ો|ી\s+દે|ી\s+આપ)?|માહિતી\s+લાવ(?:ો|ી\s+આપ)?|ખોજ(?:ો)?|खोज(?:ो|ें)?|ढूंढ(?:ो|ें)?|सर्च\s+कर(?:ो|ें)?|shodh(?:o)?|dhundh(?:o)?|search\s+kar(?:o)?|research(?:\s+kar(?:o)?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_res and len(m_res.group(1).strip()) >= 2 and not re.search(
        r"\s+(?:અને|और|ane|aur)\s+", m_res.group(1), re.IGNORECASE
    ):
        topic = re.sub(r"^(?:about|for|માટે|કે)\s+", "", m_res.group(1).strip(), flags=re.IGNORECASE)
        return f"research {topic} online"

    # 8. ChatGPT / Antigravity workflows
    if ("chatgpt" in low and "antigravity" in low) and any(w in low for w in ("પ્રોમ્પ્ટ", "prompt", "બનાવ", "banav", "મોકલ", "mokal")):
        m_proj = re.search(r"([A-Za-z0-9._-]+)\s*(?:નો|નું|project|પ્રોજેક્ટ|no)\s*(?:પ્રોમ્પ્ટ|prompt)", s, re.IGNORECASE)
        if m_proj:
            return f"open chatgpt and make prompt for {m_proj.group(1)} and send to antigravity"
        return "open chatgpt and make prompt and send to antigravity"

    m_gpt = re.match(
        r"^(?:open\s+)?ChatGPT\s+(?:પર|માં|ને|થી|से|को|में|पर|par|pe|se|ne)?\s*(?:પૂછ(?:ો|ી\s+જો|ી\s+લે)?|લખ(?:ો|ી\s+દે)?|બનાવ(?:ો)?|કહ(?:ે|ો)|पूछ(?:ो|ें)?|लिख(?:ो)?|बनाओ|puch(?:o)?|pooch(?:o)?|bol(?:o)?|ask)?\s*(.+?)\s*(?:પૂછ(?:ો|ી\s+જો|ી\s+લે)?|લખ(?:ો|ી\s+દે)?|બનાવ(?:ો)?|કહ(?:ે|ો)|पूछ(?:ो|ें)?|लिख(?:ो)?|बनाओ|puch(?:o)?|pooch(?:o)?|bol(?:o)?|ask(?:\s+kar(?:o)?)?)?$",
        s,
        re.IGNORECASE,
    )
    if m_gpt and len(m_gpt.group(1).strip()) >= 2 and re.search(
        r"(?:પૂછ|લખ|બનાવ|કહ|पूछ|लिख|बनाओ|puch|pooch|bol|ask)", s, re.IGNORECASE
    ):
        topic_gpt = re.sub(r"^(?:કે|कि|ke|ki)\s+", "", m_gpt.group(1).strip(), flags=re.IGNORECASE)
        return f"ask chatgpt {topic_gpt}"

    # 9. Timer (supports Gujarati number words + casual endings)
    s_num = _replace_guj_num_words(s)
    m_tmr = re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:સેકન્ડ|સેકંડ|सेकंड|सेकेंड|second|sec|s)\s*(?:નો|નું|ની|પછી|કા|के|की|का|nu|no)?\s*(?:timer\s*)?(?:મૂક(?:ો|જે|ી\s+દે|ી\s+આપ)?|રાખ(?:ો|ી\s+દે)?|લગાવ(?:ો|ી\s+દે)?|યાદ\s+અપાવ(?:ો|જે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?|muki\s+de|muko|rakh(?:o)?)$",
        s_num,
        re.IGNORECASE,
    ) or re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:સેકન્ડ|સેકંડ|सेकंड|सेकेंड|second|sec|s)\s*(?:નો|નું|ની|કા|के|की|का|nu|no)?\s*timer\s*(?:મૂક(?:ો|જે|ી\s+દે|ી\s+આપ)?|રાખ(?:ો|ી\s+દે)?|લગાવ(?:ો|ી\s+દે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?)?$",
        s_num,
        re.IGNORECASE,
    )
    if m_tmr:
        return f"set a timer for {m_tmr.group(1)} seconds"
    m_tmr_min = re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:મિનિટ|मिनट|minute|min|m)\s*(?:નો|નું|ની|પછી|કા|के|की|का|nu|no)?\s*(?:timer\s*)?(?:મૂક(?:ો|જે|ી\s+દે|ી\s+આપ)?|રાખ(?:ો|ી\s+દે)?|લગાવ(?:ો|ી\s+દે)?|યાદ\s+અપાવ(?:ો|જે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?|muki\s+de|muko|rakh(?:o)?)$",
        s_num,
        re.IGNORECASE,
    ) or re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:મિનિટ|मिनट|minute|min|m)\s*(?:નો|નું|ની|કા|के|की|का|nu|no)?\s*timer\s*(?:મૂક(?:ો|જે|ી\s+દે|ી\s+આપ)?|રાખ(?:ો|ી\s+દે)?|લગાવ(?:ો|ી\s+દે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?)?$",
        s_num,
        re.IGNORECASE,
    )
    if m_tmr_min:
        return f"set a timer for {m_tmr_min.group(1)} minutes"

    # 10. Window management: tile, snap, minimize all, minimize, maximize, restore, focus
    m_tile = re.match(
        r"^(.+?)\s+(?:અને|और|ane|aur)\s+(.+?)\s+(?:બાજુ\s+બાજુ|સાથે\s+ગોઠવ|સાઈડ\s+બાય\s+સાઈડ|साथ\s+में\s+लगाओ|बगल\s+में\s+रखो|baju\s+baju|side\s+by\s+side).*$",
        s,
        re.IGNORECASE,
    )
    if m_tile:
        return f"tile {m_tile.group(1).strip()} and {m_tile.group(2).strip()}"

    m_snap = re.match(
        r"^(.+?)\s+(?:ને|કો|को|ne|ko)?\s*(left|right|top|bottom)\s+(?:બાજુ\s+|तरफ\s+)?(?:રાખ(?:ો|ી\s+દે)?|મૂક(?:ો|ી\s+દે)?|ગોઠવ(?:ો|ી\s+દે)?|સેટ\s+કર(?:ો|ી\s+દે)?|रख(?:ो)?|कर(?:ो)?|rakh(?:o|i\s+de)?|muki\s+de|kar(?:o)?|snap)$",
        s,
        re.IGNORECASE,
    )
    if m_snap:
        return f"snap {m_snap.group(1).strip()} {m_snap.group(2).lower()}"

    if any(p in low for p in ("બધી વિન્ડો મિનિમાઇઝ", "બધી window મિનિમાઇઝ", "બધી વિન્ડોઝ નીચે", "બધી windows નીચે", "badhi window minimize", "desktop બતાવ", "desktop batav")) or re.fullmatch(
        r"(?:desktop\s+(?:બતાવ(?:ો)?|ખોલો\s+નહીં|batav(?:o)?))", low
    ):
        return "minimize all windows"

    m_win_op = re.match(
        r"^(.+?)\s+(?:ને\s+|પર\s+|ne\s+|par\s+)?(?:"
        r"(મિનિમાઇઝ|મિનિમાઈઝ|નાનું|નાની|નીચે\s+મૂક|minimize)|"
        r"(મેક્સિમાઇઝ|મેક્સિમાઈઝ|મોટું|મોટી|ફુલ\s*(?:સ્ક્રીન|screen)|full\s+screen|maximize)|"
        r"(રિસ્ટોર|પાછું\s+લાવ|restore)|"
        r"(ફોકસ|સામે\s+લાવ|આગળ\s+લાવ|focus)"
        r")\s*(?:કર(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|દે|આપ|લાવ(?:ો)?|kar(?:o|i\s+de|i\s+aap)?|de)?$",
        s,
        re.IGNORECASE,
    )
    if m_win_op and len(m_win_op.group(1).strip()) >= 2:
        target_w = re.sub(r"\s+(?:ને|કો|को|ne|ko|વિન્ડો|window)$", "", m_win_op.group(1).strip(), flags=re.IGNORECASE).strip()
        if target_w:
            if m_win_op.group(2):
                return f"minimize {target_w}"
            if m_win_op.group(3):
                return f"maximize {target_w}"
            if m_win_op.group(4):
                return f"restore {target_w}"
            if m_win_op.group(5):
                return f"focus {target_w}"

    # 11. Open / Close desktop app or folder (supports casual "ખોલી આપ / ખોલી દે / ખોલી નાખ / બંધ કરી દે")
    m_open = re.match(
        r"^(?:મારું|મારો|મારી|मेरा|मेरी|मेरे|maro|maru|mari|mera|meri)?\s*(.+?)\s+(?:ખોલ(?:ો|જે|વું\s+છે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|ચાલુ\s+કર(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|શરૂ\s+કર(?:ો|વું\s+છે|ી\s+દે)?|ઓપન\s+કર(?:ો|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|खोल(?:ो|ें|ना|दो)?|चालू\s+कर(?:ो|ें|दो)?|शुरू\s+कर(?:ो)?|khol(?:o|de|je|vu\s+che|i\s+de|i\s+aap|i\s+nakh)?|chalu\s+kar(?:o|i\s+de)?|open\s+kar(?:o|i\s+de|i\s+aap)?)$",
        s,
        re.IGNORECASE,
    )
    if m_open and len(m_open.group(1).strip()) >= 2:
        target = m_open.group(1).strip()
        target = re.sub(r"\s+(?:ને|કો|को|ne|ko)$", "", target, flags=re.IGNORECASE).strip()
        if target in ("Downloads", "Desktop", "Documents", "Pictures") and "folder" not in target.lower():
            return f"open {target} folder"
        return f"open {target}"

    m_close = re.match(
        r"^(?:બધા\s+|સભી\s+)?(.+?)\s+(?:બંધ\s+કર(?:ો|જે|ી\s+દે|ી\s+આપ|ી\s+નાખ)?|ક્લોઝ\s+કર(?:ો|ી\s+દે|ી\s+નાખ)?|बंद\s+कर(?:ो|ें|दो)?|bandh?\s+kar(?:o|de|i\s+de|i\s+nakh)?|close\s+kar(?:o|i\s+de)?)$",
        s,
        re.IGNORECASE,
    )
    if m_close and len(m_close.group(1).strip()) >= 2:
        target = re.sub(r"\s+(?:ને|કો|को|ne|ko)$", "", m_close.group(1).strip(), flags=re.IGNORECASE).strip()
        return f"close {target}"

    return s


_ACTIONABLE_PREFIXES = (
    "open ", "close ", "check ", "take ", "read ", "volume ", "mute ", "unmute ",
    "next ", "previous ", "play ", "remember ", "recall ", "find ", "search ",
    "research ", "ask ", "set a timer ", "tile ", "snap ", "minimize ", "maximize ",
    "restore ", "focus ", "cancel ", "stop ",
)


def _is_actionable_normalized_clause(clause: str) -> bool:
    low = (clause or "").strip().lower()
    return low.startswith(_ACTIONABLE_PREFIXES)


def normalize_multilingual_command(text: str) -> dict[str, str]:
    """
    Detect language ('gu', 'hi', 'gujlish', 'hinglish', 'en') and normalize spoken/typed
    Gujarati/Hindi/mixed orders into clean canonical multi-step English intents where applicable.
    """
    raw = re.sub(r"\s+", " ", (text or "").strip())
    lang = detect_user_language(raw)
    if not raw:
        return {"original": "", "language": "en", "normalized": "", "is_greeting": ""}

    work_raw = _recover_devanagari_bleed(raw) if (lang == "gu" and _DEV_RE.search(raw)) else raw

    low_clean = work_raw.lower().rstrip(".,!?|। ").strip()
    if low_clean in _GUJ_GREETINGS:
        return {"original": raw, "language": "gu", "normalized": "hey", "is_greeting": "gu"}
    if low_clean in _HI_GREETINGS:
        return {"original": raw, "language": "hi", "normalized": "hey", "is_greeting": "hi"}
    if low_clean in _MIX_GREETINGS:
        return {"original": raw, "language": lang, "normalized": "hey", "is_greeting": lang}

    if lang == "en" and not _GUJ_RE.search(work_raw) and not _DEV_RE.search(work_raw):
        return {"original": raw, "language": "en", "normalized": raw, "is_greeting": ""}

    # Keep 'open <app> and <msg>' intact inside single clause while splitting top-level multi-task chains
    parts = re.split(
        r"\s*[;\n]+\s*|,\s+|\s+(?:અને\s+પછી|અને\s+સાથે|પછી|તથા|સાથે\s+જ|और\s+फिर|और\s+साथ\s+ही|फिर|तथा|अलावा|ane\s+pachi|aur\s+phir|phir)\s+",
        work_raw,
        flags=re.IGNORECASE,
    )
    # Also split simple 'X અને Y' / 'X और Y' if NOT a messaging single command
    if len(parts) == 1:
        sub_parts = re.split(r"\s+(?:અને|और|ane|aur)\s+", work_raw, flags=re.IGNORECASE)
        merged: list[str] = []
        if len(sub_parts) >= 2:
            norm_subs = [_normalize_single_clause(p, allow_dev_bleed_recovery=(lang == "gu")) for p in sub_parts if p.strip()]
            # Coalesce 'open WhatsApp' + 'message Mom hi' cleanly
            i = 0
            while i < len(norm_subs):
                cur = norm_subs[i]
                if i + 1 < len(norm_subs) and re.match(r"^open\s+(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)$", cur, re.IGNORECASE) and any(
                    v in norm_subs[i + 1].lower() for v in ("મમ્મી", "mom", "મોકલ", "mokal", "bhej", "message", "ને", "કો")
                ):
                    merged.append(_normalize_single_clause(f"{sub_parts[i]} and {sub_parts[i + 1]}", allow_dev_bleed_recovery=(lang == "gu")))
                    i += 2
                    continue
                merged.append(cur)
                i += 1
            if len(merged) == 1 and _is_actionable_normalized_clause(merged[0]):
                return {"original": raw, "language": lang, "normalized": merged[0], "is_greeting": ""}
            if len(merged) >= 2 and all(_is_actionable_normalized_clause(m) for m in merged):
                return {"original": raw, "language": lang, "normalized": ", ".join(merged), "is_greeting": ""}

        single_test = _normalize_single_clause(parts[0], allow_dev_bleed_recovery=(lang == "gu"))
        if single_test != parts[0] and not (_GUJ_RE.search(single_test) or _DEV_RE.search(single_test)):
            return {"original": raw, "language": lang, "normalized": single_test, "is_greeting": ""}

        if len(sub_parts) >= 2 and merged:
            joined = ", ".join(merged) if len(merged) >= 2 else merged[0]
            return {"original": raw, "language": lang, "normalized": joined, "is_greeting": ""}

    normalized_clauses = [_normalize_single_clause(p, allow_dev_bleed_recovery=(lang == "gu")) for p in parts if p.strip()]
    joined = ", ".join(normalized_clauses) if len(normalized_clauses) >= 2 else (normalized_clauses[0] if normalized_clauses else work_raw)
    return {"original": raw, "language": lang, "normalized": joined, "is_greeting": ""}


def localized_greeting_reply(lang: str) -> str:
    if lang == "gu":
        return "તૈયાર છું! બોલો, શું કામ કરવું છે? (તમે ગુજરાતી, હિન્દી કે મિક્સ ભાષામાં એકસાથે ૨-૩ કામ પણ કહી શકો છો.)"
    if lang == "hi":
        return "तैयार हूँ! बताइए क्या करना है? (आप हिन्दी, गुजराती या मिक्स भाषा में एक साथ २-३ काम भी दे सकते हैं।)"
    if lang == "gujlish":
        return "Ready chhu! Bolo shu karvu chhe — ek sathe 2-3 task pan aapi shako chho."
    if lang == "hinglish":
        return "Taiyaar hoon! Bolo kya karna hai — ek saath 2-3 tasks bhi de sakte ho."
    return "Ready. Give me an order or multiple tasks at once."
