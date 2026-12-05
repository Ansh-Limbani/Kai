from __future__ import annotations

import csv
import io
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

import httpx

from .config import get_app_data_dir

_GUJ_WORD_RE = re.compile(r"[\u0A80-\u0AFF]{2,}")
_DEV_WORD_RE = re.compile(r"[\u0900-\u097F]{2,}")

# Verified public open-source GitHub raw dictionary sources
ONLINE_DICTIONARY_SOURCES: dict[str, str] = {
    "en_freq": "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/en/en_50k.txt",
    "gu_freq": "https://raw.githubusercontent.com/jishnu7/dictionaries/master/languages/gu/wordfreq.txt",
    "hi_freq": "https://raw.githubusercontent.com/jishnu7/dictionaries/master/languages/hi/wordfreq.txt",
    "en_gu_dict": "https://raw.githubusercontent.com/monk-blade/kindle_gujarati_dictionary/master/src/tabular_dict/guj_deduped_orig.txt",
    "en_hi_dict": "https://raw.githubusercontent.com/bdrillard/english-hindi-dictionary/master/English-Hindi%20Dictionary.csv",
    "gu_common": "https://raw.githubusercontent.com/JackShannon/1000-most-common-words/master/1000-most-common-gujarati-words.txt",
}

# Built-in fast offline trilingual core (en <-> gu <-> hi) for instant desktop commands & offline fallback
_CORE_TRILINGUAL_SEED: tuple[tuple[str, str, str, str], ...] = (
    # (english, gujarati, hindi, pos)
    ("open", "ખોલવું, ખોલો, ચાલુ કરવું", "खोलना, खोलो, शुरू करना", "verb"),
    ("close", "બંધ કરવું, બંધ કરો", "बंद करना, बंद करो", "verb"),
    ("send", "મોકલવું, મોકલો, મોકલી દેવું", "भेजना, भेजो, प्रेषित करना", "verb"),
    ("message", "સંદેશ, મેસેજ, સંદેશો", "संदेश, मेसेज, खबर", "noun"),
    ("write", "લખવું, લખો, ટાઈપ કરવું", "लिखना, लिखो, टाइप करना", "verb"),
    ("read", "વાંચવું, વાંચો, જોવું", "पढ़ना, पढ़ो, देखना", "verb"),
    ("search", "શોધવું, શોધો, તપાસવું", "खोजना, ढूँढना, तलाश करना", "verb"),
    ("find", "શોધી કાઢવું, મેળવવું", "ढूँढना, पाना, प्राप्त करना", "verb"),
    ("check", "તપાસવું, ચેક કરવું, જોવું", "जाँचना, चेक करना, देखना", "verb"),
    ("show", "બતાવવું, બતાવો, દર્શાવવું", "दिखाना, दिखाओ, प्रदर्शित करना", "verb"),
    ("music", "સંગીત, ગીત, ગાણું", "संगीत, गाना, धुन", "noun"),
    ("song", "ગીત, ગાણું, ભજન", "गाना, गीत", "noun"),
    ("play", "વગાડવું, ચલાવવું, રમવું", "बजाना, चलाना, खेलना", "verb"),
    ("picture", "તસવીર, ફોટો, ચિત્ર", "तस्वीर, फोटो, चित्र", "noun"),
    ("screenshot", "સ્ક્રીનશોટ, સ્ક્રીનની તસવીર", "स्क्रीनशॉट, स्क्रीन की तस्वीर", "noun"),
    ("screen", "સ્ક્રીન, પડદો", "स्क्रीन, पर्दा", "noun"),
    ("sound", "અવાજ, ધ્વનિ, વોલ્યુમ", "आवाज़, ध्वनि, वॉल्यूम", "noun"),
    ("volume", "અવાજ, વોલ્યુમ, ધ્વનિનું પ્રમાણ", "आवाज़, वॉल्यूम", "noun"),
    ("increase", "વધારવું, ઊંચું કરવું", "बढ़ाना, ज़्यादा करना", "verb"),
    ("decrease", "ઘટાડવું, ઓછું કરવું", "घटाना, कम करना", "verb"),
    ("weather", "હવામાન, મોસમ, વાતાવરણ", "मौसम, जलवायु", "noun"),
    ("news", "સમાચાર, ખબર, તાજા સમાચાર", "समाचार, खबर, न्यूज़", "noun"),
    ("document", "દસ્તાવેજ, કાગળ, ફાઈલ", "दस्तावेज़, कागज़, फ़ाइल", "noun"),
    ("file", "ફાઈલ, દસ્તાવેજ", "फ़ाइल, दस्तावेज़", "noun"),
    ("folder", "ફોલ્ડર, ડિરેક્ટરી", "फ़ोल्डर, डायरेक्टरी", "noun"),
    ("time", "સમય, ટાઈમ, ઘડિયાળ", "समय, वक्त, घड़ी", "noun"),
    ("date", "તારીખ, દિવસ", "तारीख, दिनांक", "noun"),
    ("timer", "ટાઇમર, ઘડિયાળનું એલાર્મ", "टाइमर, अलार्म", "noun"),
    ("battery", "બેટરી, ચાર્જિંગ, પાવર", "बैटरी, चार्जिंग, पावर", "noun"),
    ("computer", "કમ્પ્યુટર, પીસી, લેપટોપ", "कंप्यूटर, पीसी, लैपटॉप", "noun"),
    ("help", "મદદ, સહાય, સહાયતા", "मदद, सहायता", "noun"),
    ("hello", "નમસ્તે, કેમ છો, હેલો", "नमस्ते, हेलो, कैसे हो", "interj"),
    ("thanks", "આભાર, ધન્યવાદ, થેંક્યુ", "धन्यवाद, शुक्रिया", "noun"),
    ("understand", "સમજવું, સમજી જવું", "समझना, बूझना", "verb"),
    ("explain", "સમજાવવું, વિગતે કહેવું", "समझाना, विस्तार से बताना", "verb"),
    ("translate", "ભાષાંતર કરવું, અનુવાદ કરવો", "अनुवाद करना, भाषांतर करना", "verb"),
    ("fast", "ઝડપી, ફટાફટ, જલ્દી", "तेज़, जल्दी, फटाफट", "adj"),
    ("window", "વિન્ડો, બારી", "विंडो, खिड़की", "noun"),
    ("mother", "મમ્મી, માતા, મમ્મા, મા", "मम्मी, माता, माँ", "noun"),
    ("father", "પપ્પા, પિતાજી, પિતા", "पापा, पिताजी, पिता", "noun"),
    ("friend", "મિત્ર, દોસ્ત, ભાઈબંધ", "दोस्त, मित्र", "noun"),
    ("code", "કોડ, પ્રોગ્રામ, સોફ્ટવેર", "कोड, प्रोग्राम", "noun"),
    ("work", "કામ, કાર્ય, ટાસ્ક", "काम, कार्य", "noun"),
    ("cancel", "રદ કરવું, બંધ કરવું, રહેવા દેવું", "रद्द करना, बंद करना, रहने देना", "verb"),
    ("remember", "યાદ રાખવું, સંભારવું", "याद रखना, स्मरण करना", "verb"),
    ("forget", "ભૂલી જવું, કાઢી નાખવું", "भूल जाना, हटा देना", "verb"),
    ("question", "પ્રશ્ન, સવાલ", "प्रश्न, सवाल", "noun"),
    ("answer", "જવાબ, ઉત્તર", "उत्तर, जवाब", "noun"),
    ("dictionary", "શબ્દકોશ, ડિક્શનરી", "शब्दकोश, डिक्शनरी", "noun"),
)


def indic_word_stems(word: str) -> list[str]:
    """Generate ordered morphological root candidates for Gujarati & Hindi inflections."""
    clean = (word or "").strip(" .,!?|।\"'()[]{}:;")
    if not clean:
        return []
    out: list[str] = [clean]
    if _GUJ_WORD_RE.search(clean):
        suffixes = (
            "વામાં", "વાથી", "વાનું", "વાનો", "વાની",
            "માંથી", "વાળા", "વાળી", "વાળું",
            "ીને", "ઈને", "ેલું", "ેલો", "ેલી",
            "વું", "વી", "વો", "તા", "તી", "તું", "યો", "યા", "યું",
            "માં", "થી", "પર", "ને", "નું", "નો", "ની", "ના", "ઓ",
            "ો", "ી", "ું", "ે", "ા",
        )
        for suf in suffixes:
            if clean.endswith(suf) and len(clean) - len(suf) >= 2:
                stem = clean[: -len(suf)]
                if stem not in out:
                    out.append(stem)
                if (stem + "વું") not in out and suf in ("ો", "ી", "ું", "ે", "ા", "ીને", "યું", "યો", "યા"):
                    out.append(stem + "વું")
    elif _DEV_WORD_RE.search(clean):
        suffixes = (
            "वाले", "वाली", "वाला", "करना", "करके",
            "ियाँ", "ियां", "ों", "ें", "ता", "ती", "ते",
            "ना", "नी", "ने", "का", "की", "के", "को", "में", "से",
            "ा", "ी", "े", "ो",
        )
        for suf in suffixes:
            if clean.endswith(suf) and len(clean) - len(suf) >= 2:
                stem = clean[: -len(suf)]
                if stem not in out:
                    out.append(stem)
                if (stem + "ना") not in out and suf in ("ा", "ी", "े", "ो", "करके"):
                    out.append(stem + "ना")
    else:
        low = clean.lower()
        out = [low]
        for suf in ("ings", "ing", "ied", "ies", "ed", "es", "s"):
            if low.endswith(suf) and len(low) - len(suf) >= 3:
                stem = low[: -len(suf)]
                if suf == "ied":
                    stem += "y"
                elif suf == "ies":
                    stem += "y"
                if stem not in out:
                    out.append(stem)
    return out


class TrilingualLexicon:
    """
    Fast indexed SQLite dictionary spanning Gujarati, Hindi, and English vocabularies.
    Zero local GPU heat — powers offline/online lookup, voice spelling protection, and NLU glossing.
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else get_app_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "lexicon_en_hi_gu.db"
        self._init_schema()
        self._seed_core_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lang_pair TEXT NOT NULL,
                    headword TEXT NOT NULL,
                    headword_norm TEXT NOT NULL,
                    pos TEXT NOT NULL DEFAULT '',
                    translations TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'core',
                    rank INTEGER NOT NULL DEFAULT 999999
                );
                CREATE INDEX IF NOT EXISTS idx_entries_lookup ON entries(lang_pair, headword_norm);

                CREATE TABLE IF NOT EXISTS vocab (
                    lang TEXT NOT NULL,
                    word TEXT NOT NULL,
                    word_norm TEXT NOT NULL,
                    freq INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (lang, word_norm)
                );
                CREATE INDEX IF NOT EXISTS idx_vocab_lang_norm ON vocab(lang, word_norm);

                CREATE TABLE IF NOT EXISTS sync_meta (
                    source_key TEXT PRIMARY KEY,
                    row_count INTEGER NOT NULL,
                    synced_at TEXT NOT NULL
                );
                """
            )

    def _seed_core_if_empty(self) -> None:
        with self._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
            if cnt > 0:
                return
            rows: list[tuple[str, str, str, str, str, str, int]] = []
            voc_rows: list[tuple[str, str, str, int]] = []
            for rank, (en_w, gu_w, hi_w, pos) in enumerate(_CORE_TRILINGUAL_SEED, 1):
                rows.append(("en_gu", en_w, en_w.lower(), pos, gu_w, "core", rank))
                rows.append(("en_hi", en_w, en_w.lower(), pos, hi_w, "core", rank))
                voc_rows.append(("en", en_w, en_w.lower(), 10000 - rank))
                for tok in [p.strip() for p in gu_w.split(",") if p.strip()]:
                    rows.append(("gu_en", tok, tok, pos, en_w, "core", rank))
                    voc_rows.append(("gu", tok, tok, 10000 - rank))
                    for root in indic_word_stems(tok):
                        voc_rows.append(("gu", root, root, 9000 - rank))
                for tok in [p.strip() for p in hi_w.split(",") if p.strip()]:
                    rows.append(("hi_en", tok, tok, pos, en_w, "core", rank))
                    voc_rows.append(("hi", tok, tok, 10000 - rank))
            conn.executemany(
                "INSERT INTO entries(lang_pair, headword, headword_norm, pos, translations, source, rank) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.executemany(
                "INSERT OR REPLACE INTO vocab(lang, word, word_norm, freq) VALUES (?, ?, ?, ?)",
                voc_rows,
            )

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            by_pair = {
                str(r["lang_pair"]): int(r["c"])
                for r in conn.execute("SELECT lang_pair, COUNT(*) AS c FROM entries GROUP BY lang_pair").fetchall()
            }
            by_vocab = {
                str(r["lang"]): int(r["c"])
                for r in conn.execute("SELECT lang, COUNT(*) AS c FROM vocab GROUP BY lang").fetchall()
            }
            synced = {
                str(r["source_key"]): int(r["row_count"])
                for r in conn.execute("SELECT source_key, row_count FROM sync_meta").fetchall()
            }
        return {
            "db_path": str(self.db_path),
            "entries_total": sum(by_pair.values()),
            "entries_by_pair": by_pair,
            "vocab_total": sum(by_vocab.values()),
            "vocab_by_lang": by_vocab,
            "synced_sources": synced,
        }

    def lookup(self, term: str, *, source_lang: str = "auto", limit: int = 6) -> dict[str, Any]:
        """Look up definitions/translations across English, Gujarati, and Hindi offline in <1ms."""
        clean = (term or "").strip()
        if not clean:
            return {"ok": False, "error": "Empty lookup term.", "matches": []}

        src = source_lang.lower().strip()
        if src == "auto":
            if _GUJ_WORD_RE.search(clean):
                src = "gu"
            elif _DEV_WORD_RE.search(clean):
                src = "hi"
            else:
                src = "en"

        stems = indic_word_stems(clean)
        pairs = (
            ("en_gu", "en_hi")
            if src == "en"
            else (("gu_en",) if src == "gu" else ("hi_en",))
        )

        matches: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        with self._connect() as conn:
            for pair in pairs:
                for cand in stems:
                    rows = conn.execute(
                        "SELECT lang_pair, headword, pos, translations, source FROM entries "
                        "WHERE lang_pair = ? AND headword_norm = ? ORDER BY rank ASC LIMIT ?",
                        (pair, cand.lower() if src == "en" else cand, limit),
                    ).fetchall()
                    for r in rows:
                        key = (str(r["lang_pair"]), str(r["headword"]), str(r["translations"]))
                        if key in seen:
                            continue
                        seen.add(key)
                        matches.append({
                            "lang_pair": str(r["lang_pair"]),
                            "headword": str(r["headword"]),
                            "pos": str(r["pos"]),
                            "translations": str(r["translations"]),
                            "source": str(r["source"]),
                        })
                    if len(matches) >= limit * len(pairs):
                        break
        return {
            "ok": len(matches) > 0,
            "term": clean,
            "detected_lang": src,
            "matches": matches[: limit * 2],
        }

    def is_known_vocab(self, word: str, lang: str | None = None) -> int:
        """Return corpus frequency (>0) if word or its stem exists in online/core dictionary."""
        clean = (word or "").strip(" .,!?|।\"'")
        if not clean:
            return 0
        cands = indic_word_stems(clean)
        with self._connect() as conn:
            for stem in cands:
                norm = stem.lower() if (lang == "en" or (lang is None and stem.isascii())) else stem
                if lang:
                    row = conn.execute(
                        "SELECT freq FROM vocab WHERE lang = ? AND word_norm = ? LIMIT 1",
                        (lang, norm),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT freq FROM vocab WHERE word_norm = ? ORDER BY freq DESC LIMIT 1",
                        (norm,),
                    ).fetchone()
                if row:
                    return int(row["freq"])
        return 0

    def extract_text_glosses(self, text: str, *, max_words: int = 8) -> dict[str, str]:
        """Resolve Gujarati/Hindi content words in an utterance into compact English dictionary meanings."""
        glosses: dict[str, str] = {}
        if not text:
            return glosses
        skip_gu = {"અને", "છે", "હું", "તું", "તમે", "આ", "એ", "મારે", "મારા", "મારી", "મારું", "ને", "માં", "પર", "થી", "કે", "શું"}
        skip_hi = {"और", "है", "हैं", "मैं", "तुम", "आप", "यह", "वह", "मेरा", "मेरी", "मेरे", "को", "में", "पर", "से", "कि", "क्या"}
        tokens = re.findall(r"[\u0A80-\u0AFF]{2,}|[\u0900-\u097F]{2,}", text)
        for tok in tokens:
            if tok in skip_gu or tok in skip_hi or tok in glosses:
                continue
            res = self.lookup(tok, source_lang="gu" if _GUJ_WORD_RE.search(tok) else "hi", limit=2)
            if res["ok"] and res["matches"]:
                meanings = ", ".join(m["translations"].split(",")[0].strip() for m in res["matches"][:2])
                if meanings:
                    glosses[tok] = meanings
            if len(glosses) >= max_words:
                break
        return glosses

    async def sync_online_dictionaries(
        self,
        *,
        max_vocab_per_lang: int = 50000,
        max_bilingual_entries: int = 120000,
    ) -> dict[str, Any]:
        """Download and index open Gujarati, Hindi, and English dictionaries from public GitHub sources."""
        import datetime

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        downloaded: dict[str, int] = {}

        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            en_freq_txt = ""
            gu_freq_txt = ""
            hi_freq_txt = ""
            en_gu_txt = ""
            en_hi_csv = ""
            gu_comm_txt = ""

            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["en_freq"])
                if r.status_code == 200:
                    en_freq_txt = r.text
            except Exception:
                pass
            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["gu_freq"])
                if r.status_code == 200:
                    gu_freq_txt = r.text
            except Exception:
                pass
            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["hi_freq"])
                if r.status_code == 200:
                    hi_freq_txt = r.text
            except Exception:
                pass
            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["en_gu_dict"])
                if r.status_code == 200:
                    en_gu_txt = r.text
            except Exception:
                pass
            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["en_hi_dict"])
                if r.status_code == 200:
                    en_hi_csv = r.text
            except Exception:
                pass
            try:
                r = await client.get(ONLINE_DICTIONARY_SOURCES["gu_common"])
                if r.status_code == 200:
                    gu_comm_txt = r.text
            except Exception:
                pass

        with self._connect() as conn:
            # 1. Frequency Vocabularies (EN / GU / HI)
            vocab_batch: list[tuple[str, str, str, int]] = []
            for key, lang_code, raw_txt, strip_punct in (
                ("en_freq", "en", en_freq_txt, False),
                ("gu_freq", "gu", gu_freq_txt, True),
                ("hi_freq", "hi", hi_freq_txt, True),
            ):
                if not raw_txt:
                    continue
                cnt = 0
                for ln in raw_txt.splitlines():
                    parts = ln.strip().split()
                    if not parts:
                        continue
                    w = parts[0].strip(".,!?|।\"'()[]{}:;") if strip_punct else parts[0].strip()
                    if len(w) < 2:
                        continue
                    if lang_code == "gu" and not _GUJ_WORD_RE.search(w):
                        continue
                    if lang_code == "hi" and not _DEV_WORD_RE.search(w):
                        continue
                    try:
                        freq = int(parts[1]) if len(parts) > 1 else max(1, 50000 - cnt)
                    except ValueError:
                        freq = max(1, 50000 - cnt)
                    wnorm = w.lower() if lang_code == "en" else w
                    vocab_batch.append((lang_code, w, wnorm, freq))
                    cnt += 1
                    if cnt >= max_vocab_per_lang:
                        break
                downloaded[key] = cnt

            if gu_comm_txt:
                gcnt = 0
                for rank, ln in enumerate(gu_comm_txt.splitlines(), 1):
                    w = ln.strip().strip(".,!?|।")
                    if _GUJ_WORD_RE.search(w):
                        vocab_batch.append(("gu", w, w, max(500, 15000 - rank * 10)))
                        gcnt += 1
                downloaded["gu_common"] = gcnt

            if vocab_batch:
                conn.executemany(
                    "INSERT INTO vocab(lang, word, word_norm, freq) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(lang, word_norm) DO UPDATE SET freq = MAX(vocab.freq, excluded.freq)",
                    vocab_batch,
                )

            # 2. English <-> Gujarati Dictionary (GujaratiLexicon tabular dict)
            if en_gu_txt:
                conn.execute("DELETE FROM entries WHERE source = 'guj_lexicon'")
                gu_rows: list[tuple[str, str, str, str, str, str, int]] = []
                gu_rev_map: dict[str, list[str]] = {}
                rank_gu = 0
                for ln in en_gu_txt.splitlines():
                    if "\t" not in ln:
                        continue
                    en_part, gu_part = ln.split("\t", 1)
                    en_w = en_part.strip()
                    gu_w = gu_part.strip()
                    if not en_w or not gu_w or en_w.startswith("-"):
                        continue
                    rank_gu += 1
                    gu_rows.append(("en_gu", en_w, en_w.lower(), "", gu_w, "guj_lexicon", rank_gu))
                    if len(en_w.split()) <= 2:
                        for piece in re.split(r"[,;/]", gu_w):
                            g_tok = piece.strip().strip("()")
                            if _GUJ_WORD_RE.search(g_tok) and len(g_tok) <= 32:
                                bucket = gu_rev_map.setdefault(g_tok, [])
                                if en_w not in bucket and len(bucket) < 5:
                                    bucket.append(en_w)
                    if rank_gu >= max_bilingual_entries:
                        break
                for rev_idx, (gu_tok, en_list) in enumerate(gu_rev_map.items(), 1):
                    gu_rows.append(("gu_en", gu_tok, gu_tok, "", ", ".join(en_list), "guj_lexicon", rev_idx))
                conn.executemany(
                    "INSERT INTO entries(lang_pair, headword, headword_norm, pos, translations, source, rank) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    gu_rows,
                )
                downloaded["en_gu_dict"] = rank_gu
                downloaded["gu_en_reverse"] = len(gu_rev_map)

            # 3. English <-> Hindi Dictionary CSV
            if en_hi_csv:
                conn.execute("DELETE FROM entries WHERE source = 'en_hi_csv'")
                hi_rows: list[tuple[str, str, str, str, str, str, int]] = []
                hi_rev_map: dict[str, list[str]] = {}
                hi_grouped: dict[tuple[str, str], list[str]] = {}
                reader = csv.reader(io.StringIO(en_hi_csv))
                next(reader, None)  # skip header
                rank_hi = 0
                for row in reader:
                    if len(row) < 2:
                        continue
                    en_w = row[0].strip()
                    hi_w = row[1].strip()
                    pos = row[2].strip() if len(row) > 2 else ""
                    if not en_w or not hi_w or en_w.startswith(" "):
                        continue
                    rank_hi += 1
                    g_key = (en_w, pos)
                    bucket_hi = hi_grouped.setdefault(g_key, [])
                    if hi_w not in bucket_hi and len(bucket_hi) < 5:
                        bucket_hi.append(hi_w)
                    if len(en_w.split()) <= 2 and _DEV_WORD_RE.search(hi_w):
                        for piece in re.split(r"[,;/]", hi_w):
                            h_tok = piece.strip()
                            if _DEV_WORD_RE.search(h_tok) and len(h_tok) <= 32:
                                rb = hi_rev_map.setdefault(h_tok, [])
                                if en_w not in rb and len(rb) < 5:
                                    rb.append(en_w)
                    if rank_hi >= max_bilingual_entries:
                        break
                for idx_h, ((en_w, pos), meanings) in enumerate(hi_grouped.items(), 1):
                    hi_rows.append(("en_hi", en_w, en_w.lower(), pos, ", ".join(meanings), "en_hi_csv", idx_h))
                for idx_r, (hi_tok, en_list) in enumerate(hi_rev_map.items(), 1):
                    hi_rows.append(("hi_en", hi_tok, hi_tok, "", ", ".join(en_list), "en_hi_csv", idx_r))
                conn.executemany(
                    "INSERT INTO entries(lang_pair, headword, headword_norm, pos, translations, source, rank) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    hi_rows,
                )
                downloaded["en_hi_dict"] = len(hi_grouped)
                downloaded["hi_en_reverse"] = len(hi_rev_map)

            for sk, rc in downloaded.items():
                conn.execute(
                    "INSERT OR REPLACE INTO sync_meta(source_key, row_count, synced_at) VALUES (?, ?, ?)",
                    (sk, rc, now_iso),
                )

        return {"ok": sum(downloaded.values()) > 0, "downloaded": downloaded, **self.get_stats()}
