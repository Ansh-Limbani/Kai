from __future__ import annotations

import re
from typing import Iterable

_GUJ_RE = re.compile(r"[\u0A80-\u0AFF]")
_DEV_RE = re.compile(r"[\u0900-\u097F]")

# Spoken Romanized indicators when Whisper/user writes Hinglish or Gujlish in Latin script
_GUJLISH_HINTS = (
    "khol", "kholo", "bandh", "mokal", "moklo", "mokl", "batav", "batavo",
    "maro", "maru", "mari", "tamne", "tame", "ane", "pachi", "kem cho",
    "namaste", "shodh", "shodho", "karo", "che", "hu", "mummy ne", "mom ne",
    "dabba", "dabi", "jamni", "baju", "chalav",
)
_HINGLISH_HINTS = (
    "kholo", "khol", "band kar", "bhejo", "bhej", "dikhao", "batao",
    "mera", "meri", "mere", "tum", "aap", "aur", "phir", "fir",
    "karo", "kar", "check kar", "dhundho", "khojo", "chalao", "sunno",
    "kaise ho", "ko whatsapp", "ko discord", "pe message", "par message",
)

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
    ("નોટપેડ", "Notepad"),
    ("કેલ્ક્યુલેટર", "Calculator"),
    ("ટર્મિનલ", "Terminal"),
    ("ફાઈલ એક્સપ્લોરર", "File Explorer"),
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
    ("સ્ક્રીનશોટ", "screenshot"),
    ("સ્ક્રીન", "screen"),
    ("વિન્ડોઝ", "windows"),
    ("વિન્ડો", "window"),
    ("ક્લિપબોર્ડ", "clipboard"),
    ("ટાયમર", "timer"),
    ("ટાઇમર", "timer"),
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

_GUJ_GREETINGS = {"નમસ્તે", "નમસ્કાર", "કેમ છો", "હાય", "હેલો", "સુપ્રભાત"}
_HI_GREETINGS = {"नमस्ते", "नमस्कार", "कैसे हो", "कैसे हैं", "क्या हाल", "हेलो", "सुप्रभात"}
_MIX_GREETINGS = {"kem cho", "kaise ho", "kya haal", "namaste", "namaskar", "hello bhai", "hi bhai"}


def detect_user_language(text: str) -> str:
    """Detect whether user input is Gujarati ('gu'), Hindi ('hi'), mixed Roman ('gujlish'/'hinglish'), or English."""
    raw = (text or "").strip()
    if not raw:
        return "en"
    gu_count = len(_GUJ_RE.findall(raw))
    hi_count = len(_DEV_RE.findall(raw))
    if gu_count >= 2 or (gu_count > 0 and gu_count >= hi_count):
        return "gu"
    if hi_count >= 2 or hi_count > 0:
        return "hi"
    low = f" {raw.lower()} "
    guj_score = sum(1 for tok in _GUJLISH_HINTS if f" {tok} " in low or f" {tok}" in low)
    hi_score = sum(1 for tok in _HINGLISH_HINTS if f" {tok} " in low or f" {tok}" in low)
    if guj_score >= 2 or (guj_score == 1 and hi_score == 0 and any(w in low for w in (" mokal", " moklo", " ane ", " pachi ", " batav", " ne "))):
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


def _normalize_single_clause(clause: str) -> str:
    s = _replace_known_nouns(clause.strip().strip(".,!?|।"))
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
    # Pattern A: "<app> open/khol and <recipient> ne/ko <msg> mokal/bhej"
    m_app_msg = re.match(
        r"^(?:open\s+|launch\s+)?(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:ખોલ(?:ો|ી\s+ને)?|ખોલોને|જઈ\s*ને|જઈને|ચાલુ\s+કર(?:ો)?|खोल(?:ो|ें|कर)?|चालू\s+कर(?:ो)?|khol(?:o)?|open)?\s*(?:અને|પછી|और|फिर|ane|pachi|aur|phir|and)?\s*(.+?)\s*(?:ને|નો|પર|માં|માટે|को|पर|पे|में|के\s+लिए|ne|ko|par|pe)\s+(.+?)\s*(?:મેસેજ\s+|મેસેज\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ)?|લખ(?:ો|ી\s+દે)?|કહે(?:જો|જે|ી\s+દે)?|કર(?:ો|ી\s+દે)?|भेज(?:ो|ें|देना)?|कर(?:ो|दो)?|लिख(?:ो)?|mokal(?:o|i\s+de)?|moklo|bhej(?:o)?|send(?:\s+karo?)?|message(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_app_msg:
        app_n, rec, msg = m_app_msg.group(1).strip(), m_app_msg.group(2).strip(), _translate_short_msg_body(m_app_msg.group(3))
        rec = re.sub(r"\s+(?:ને|को|ne|ko)$", "", rec, flags=re.IGNORECASE).strip()
        return f"open {app_n} and message {rec} {msg}"

    # Pattern B: "<recipient> ne/ko <app> par/pe <msg> mokal/bhej"
    m_rec_app = re.match(
        r"^(.+?)\s*(?:ને|को|ne|ko)\s+(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:પર|માં|માટે|પરથી|पर|पे|में|par|pe|on)\s+(.+?)\s*(?:મેસેज\s+|મેસેજ\s+|मैसेज\s+|मेसेज\s+|message\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ)?|કહ(?:ે|ેજો|ેજે|ો)?|લખ(?:ો|ી\s+દે)?|કર(?:ો|ી\s+દે)?|भेज(?:ो|ें|ना)?|कर(?:ो)?|mokl(?:o|i\s+de|i\s+aap)?|mokal(?:o|i\s+de|i\s+aap)?|bhej(?:o)?|send(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_rec_app:
        rec, app_n, msg = m_rec_app.group(1).strip(), m_rec_app.group(2).strip(), _translate_short_msg_body(m_rec_app.group(3))
        return f"open {app_n} and message {rec} {msg}"

    # Pattern C: "<app> par/pe <recipient> ko/ne <msg> bhej/mokal"
    m_app_first = re.match(
        r"^(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)\s*(?:પર|માં|पर|पे|में|par|pe|on)\s+(.+?)\s*(?:ને|को|ne|ko)\s+(.+?)\s*(?:મેસેજ\s+|मैसेज\s+|मेसेज\s+|message\s+)?(?:મોકલ(?:ો|જે|ી\s+દે|ી\s+આપ)?|કહ(?:ે|ેજો|ેજે|ો)?|લખ(?:ો|ી\s+દે)?|भेज(?:ो|ें)?|कर(?:ो)?|mokl(?:o|i\s+de|i\s+aap)?|mokal(?:o|i\s+de|i\s+aap)?|bhej(?:o)?|send(?:\s+karo?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_app_first:
        app_n, rec, msg = m_app_first.group(1).strip(), m_app_first.group(2).strip(), _translate_short_msg_body(m_app_first.group(3))
        return f"open {app_n} and message {rec} {msg}"

    # 2. System telemetry / battery / CPU / RAM
    if any(k in low for k in ("battery", "cpu", "ram", "memory", "disk", "system info")) and any(
        v in low for v in ("ચેક", "બતાવ", "કેટલી", "કેટલું", "તપાસ", "चेक", "दिखाओ", "बताओ", "कितनी", "check", "batav", "batao", "dikhao", "status")
    ):
        return "check system info"

    # 3. Screenshot / Screen Read / Clipboard
    if "screenshot" in low and any(v in low for v in ("લે", "લો", "પાડ", "ખેંચ", "ले", "लो", "खींच", "take", "le", "lo", "kar")):
        return "take screenshot"
    if "screen" in low and any(v in low for v in ("વાંચ", "જો", "બતાવ", "ખુલ્લું", "સમજાવ", "देख", "पढ़", "बता", "read", "see", "what")):
        return "read screen"
    if "clipboard" in low and any(v in low for v in ("વાંચ", "બતાવ", "શું", "पढ़", "दिखा", "read", "batav", "dikha", "show")):
        return "read clipboard"

    # 4. Find tasks / Health audit
    if ("task" in low or "tasks" in low) and any(
        v in low for v in ("શોધ", "બતાવ", "લખેલા", "ફેલ", "ચાલુ", "दिखाओ", "खोजो", "ढूंढो", "फेल", "batav", "dikhao", "dhundho", "find", "list")
    ):
        if any(f in low for f in ("ફેલ", "નિષ્ફળ", "fail", "फेल")):
            return "find failed tasks"
        if any(r in low for r in ("ચાલુ", "running", "चालू")):
            return "find running tasks"
        return "find tasks"

    # 5. Live online research ('<topic> online shodh/khojo/search kar')
    m_res = re.match(
        r"^(?:ઓનલાઇન|ઑનલાઇન|વેબ\s+પર|ગૂગલ\s+પર|ऑनलाइन|वेब\s+पर|गूगल\s+पर|online|google\s+par|web\s+par)?\s*(.+?)\s+(?:વિશે\s+|પર\s+|के\s+बारे\s+में\s+)?(?:ઓનલાઇન\s+|ऑनलाइन\s+|online\s+)?(?:શોધ(?:ો)?|સર્ચ\s+કર(?:ો)?|માહિતી\s+લાવ(?:ો)?|ખોજ(?:ો)?|खोज(?:ो|ें)?|ढूंढ(?:ो|ें)?|सर्च\s+कर(?:ो|ें)?|shodh(?:o)?|dhundh(?:o)?|search\s+kar(?:o)?|research(?:\s+kar(?:o)?)?)$",
        s,
        re.IGNORECASE,
    )
    if m_res and len(m_res.group(1).strip()) >= 2 and not re.search(
        r"\s+(?:અને|और|ane|aur)\s+", m_res.group(1), re.IGNORECASE
    ):
        topic = re.sub(r"^(?:about|for|માટે|કે)\s+", "", m_res.group(1).strip(), flags=re.IGNORECASE)
        return f"research {topic} online"

    # 6. ChatGPT / YouTube / Timer / Memory natural Gujarati & Hindi patterns (verb-before-topic OR verb-final)
    m_gpt = re.match(
        r"^(?:open\s+)?ChatGPT\s+(?:પર|માં|ને|થી|से|को|में|पर|par|pe|se|ne)?\s*(?:પૂછ(?:ો|ી\s+જો)?|લખ(?:ો)?|બનાવ(?:ો)?|કહ(?:ે|ો)|पूछ(?:ो|ें)?|लिख(?:ो)?|बनाओ|puch(?:o)?|pooch(?:o)?|bol(?:o)?|ask)?\s*(.+?)\s*(?:પૂછ(?:ો|ી\s+જો)?|લખ(?:ો)?|બનાવ(?:ો)?|કહ(?:ે|ો)|पूछ(?:ो|ें)?|लिख(?:ो)?|बनाओ|puch(?:o)?|pooch(?:o)?|bol(?:o)?|ask(?:\s+kar(?:o)?)?)?$",
        s,
        re.IGNORECASE,
    )
    if m_gpt and len(m_gpt.group(1).strip()) >= 2 and re.search(
        r"(?:પૂછ|લખ|બનાવ|કહ|पूछ|लिख|बनाओ|puch|pooch|bol|ask)", s, re.IGNORECASE
    ):
        topic_gpt = re.sub(r"^(?:કે|कि|ke|ki)\s+", "", m_gpt.group(1).strip(), flags=re.IGNORECASE)
        return f"ask chatgpt {topic_gpt}"

    m_yt = re.match(
        r"^(?:યુટ્યુબ|યૂટ્યુબ|यूट्यूब|youtube)\s+(?:પર|માં|पर|पे|में|par|pe|on)\s+(.+?)(?:\s+(?:ચલાવ(?:ો)?|વગાડ(?:ો)?|શોધ(?:ો)?|મૂક(?:ો)?|सर्च\s+कर(?:ो)?|चलाओ|बजाओ|खोजो|chalao|bajao|shodh(?:o)?|search(?:\s+kar(?:o)?)?|play(?:\s+kar(?:o)?)?))?$",
        s,
        re.IGNORECASE,
    )
    if m_yt and len(m_yt.group(1).strip()) >= 2:
        return f"search youtube for {m_yt.group(1).strip()}"

    m_tmr = re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:સેકન્ડ|સેકંડ|सेकंड|सेकेंड|second|sec|s)\s*(?:નો|નું|ની|કા|के|की|का)?\s*timer\s*(?:મૂક(?:ો|ી\s+દે|ી\s+આપ)?|રાખ(?:ો)?|લગાવ(?:ો|ી\s+દે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?)?$",
        s,
        re.IGNORECASE,
    )
    if m_tmr:
        return f"set a timer for {m_tmr.group(1)} seconds"
    m_tmr_min = re.match(
        r"^(\d+(?:\.\d+)?)\s*(?:મિનિટ|मिनट|minute|min|m)\s*(?:નો|નું|ની|કા|के|की|का)?\s*timer\s*(?:મૂક(?:ો|ી\s+દે|ી\s+આપ)?|રાખ(?:ો)?|લગાવ(?:ો|ી\s+દે)?|लगाओ|सेट\s+करो|set\s+kar(?:o)?)?$",
        s,
        re.IGNORECASE,
    )
    if m_tmr_min:
        return f"set a timer for {m_tmr_min.group(1)} minutes"

    # 7. Snap / Tile side by side
    m_tile = re.match(
        r"^(.+?)\s+(?:અને|और|ane|aur)\s+(.+?)\s+(?:બાજુ\s+બાજુ|સાથે\s+ગોઠવ|સાઈડ\s+બાય\s+સાઈડ|साथ\s+में\s+लगाओ|बगल\s+में\s+रखो|baju\s+baju|side\s+by\s+side).*$",
        s,
        re.IGNORECASE,
    )
    if m_tile:
        return f"tile {m_tile.group(1).strip()} and {m_tile.group(2).strip()}"

    m_snap = re.match(
        r"^(.+?)\s+(?:ને|કો|को|ne|ko)?\s*(left|right|top|bottom)\s+(?:બાજુ\s+|तरफ\s+)?(?:રાખ(?:ો)?|મૂક(?:ો)?|સેટ\s+કર|रख(?:ो)?|कर(?:ो)?|rakh(?:o)?|kar(?:o)?|snap)$",
        s,
        re.IGNORECASE,
    )
    if m_snap:
        return f"snap {m_snap.group(1).strip()} {m_snap.group(2).lower()}"

    # 7. Open / Close / Focus desktop app or project folder (supports casual "ખોલી આપ / ખોલી દે / ખોલવું છે")
    m_open = re.match(
        r"^(?:મારું|મારો|મારી|मेरा|मेरी|मेरे|maro|maru|mari|mera|meri)?\s*(.+?)\s+(?:ખોલ(?:ો|જે|વું\s+છે|ી\s+દે|ી\s+આપ)?|ચાલુ\s+કર(?:ો|જે|ી\s+દે|ી\s+આપ)?|શરૂ\s+કર(?:ો|વું\s+છે)?|ઓપન\s+કર(?:ો|ી\s+દે)?|खोल(?:ो|ें|ना|दो)?|चालू\s+कर(?:ो|ें|दो)?|शुरू\s+कर(?:ो)?|khol(?:o|de|vu\s+che|i\s+de|i\s+aap)?|chalu\s+kar(?:o)?|open\s+kar(?:o)?)$",
        s,
        re.IGNORECASE,
    )
    if m_open and len(m_open.group(1).strip()) >= 2:
        target = m_open.group(1).strip()
        target = re.sub(r"\s+(?:ને|કો|को|ne|ko)$", "", target, flags=re.IGNORECASE).strip()
        return f"open {target}"

    m_close = re.match(
        r"^(?:બધા\s+|સભી\s+)?(.+?)\s+(?:બંધ\s+કર(?:ો|જે|ી\s+દે|ી\s+નાખ)?|ક્લોઝ\s+કર(?:ો)?|बंद\s+कर(?:ो|ें|दो)?|bandh?\s+kar(?:o|de|i\s+de)?|close\s+kar(?:o)?)$",
        s,
        re.IGNORECASE,
    )
    if m_close and len(m_close.group(1).strip()) >= 2:
        target = re.sub(r"\s+(?:ને|કો|को|ne|ko)$", "", m_close.group(1).strip(), flags=re.IGNORECASE).strip()
        return f"close {target}"

    # 8. Volume / Media
    if "volume" in low:
        if any(w in low for w in ("વધાર", "ઉપર", "बढ़ा", "ऊपर", "badha", "vadhar", "up")):
            return "volume up"
        if any(w in low for w in ("ઘટાડ", "ઓછો", "નીચે", "कम", "नीचे", "ghatad", "kam", "down")):
            return "volume down"
        if any(w in low for w in ("બંધ", "મ્યૂટ", "म्यूट", "बंद", "mute", "bandh")):
            return "mute volume"

    return s


def normalize_multilingual_command(text: str) -> dict[str, str]:
    """
    Detect language ('gu', 'hi', 'gujlish', 'hinglish', 'en') and normalize spoken/typed
    Gujarati/Hindi/mixed orders into clean canonical multi-step English intents where applicable.
    """
    raw = re.sub(r"\s+", " ", (text or "").strip())
    lang = detect_user_language(raw)
    if not raw:
        return {"original": "", "language": "en", "normalized": "", "is_greeting": ""}

    low_clean = raw.lower().rstrip(".,!?|। ").strip()
    if low_clean in _GUJ_GREETINGS:
        return {"original": raw, "language": "gu", "normalized": "hey", "is_greeting": "gu"}
    if low_clean in _HI_GREETINGS:
        return {"original": raw, "language": "hi", "normalized": "hey", "is_greeting": "hi"}
    if low_clean in _MIX_GREETINGS:
        return {"original": raw, "language": lang, "normalized": "hey", "is_greeting": lang}

    if lang == "en" and not _GUJ_RE.search(raw) and not _DEV_RE.search(raw):
        return {"original": raw, "language": "en", "normalized": raw, "is_greeting": ""}

    # Keep 'open <app> and <msg>' intact inside single clause while splitting top-level multi-task chains
    # First protect 'open <chat_app> ane/aur ... mokal/bhej' when it's a single clause, OR normalize per comma/connector
    parts = re.split(
        r"\s*[;\n]+\s*|,\s+|\s+(?:અને\s+પછી|અને\s+સાથે|પછી|તથા|સાથે\s+જ|और\s+फिर|और\s+साथ\s+ही|फिर|तथा|अलावा|ane\s+pachi|aur\s+phir|phir)\s+",
        raw,
        flags=re.IGNORECASE,
    )
    # Also split simple 'X અને Y' / 'X और Y' if NOT a messaging single command
    if len(parts) == 1:
        single_test = _normalize_single_clause(parts[0])
        if single_test != parts[0] and not (_GUJ_RE.search(single_test) or _DEV_RE.search(single_test)):
            return {"original": raw, "language": lang, "normalized": single_test, "is_greeting": ""}
        # Try splitting on 'અને' / 'और' / 'ane' / 'aur' for multi-task execution
        sub_parts = re.split(r"\s+(?:અને|और|ane|aur)\s+", raw, flags=re.IGNORECASE)
        if len(sub_parts) >= 2:
            norm_subs = [_normalize_single_clause(p) for p in sub_parts if p.strip()]
            # Coalesce 'open WhatsApp' + 'message Mom hi' cleanly
            merged: list[str] = []
            i = 0
            while i < len(norm_subs):
                cur = norm_subs[i]
                if i + 1 < len(norm_subs) and re.match(r"^open\s+(WhatsApp|Discord|Telegram|Slack|Microsoft Teams)$", cur, re.IGNORECASE) and any(
                    v in norm_subs[i + 1].lower() for v in ("મમ્મી", "mom", "મોકલ", "mokal", "bhej", "message", "ને", "કો")
                ):
                    merged.append(_normalize_single_clause(f"{sub_parts[i]} and {sub_parts[i + 1]}"))
                    i += 2
                    continue
                merged.append(cur)
                i += 1
            joined = ", ".join(merged) if len(merged) >= 2 else merged[0]
            return {"original": raw, "language": lang, "normalized": joined, "is_greeting": ""}

    normalized_clauses = [_normalize_single_clause(p) for p in parts if p.strip()]
    joined = ", ".join(normalized_clauses) if len(normalized_clauses) >= 2 else (normalized_clauses[0] if normalized_clauses else raw)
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
