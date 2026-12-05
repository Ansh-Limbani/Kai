from __future__ import annotations

from collections import Counter
import json
import math
import re
from typing import Any, Awaitable, Callable

from .database import Database
from .multilingual import detect_user_language
from .security import is_shell_command_blocked

SEED_TRAINING_EXAMPLES: list[dict[str, Any]] = [
    # --- Gujarati (Native Script) ---
    {"language": "gu", "utterance": "ક્રોમ ખોલો", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "ક્રોમ ખોલી દીધું છે!"},
    {"language": "gu", "utterance": "નોટપેડ બંધ કરો", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "નોટપેડ બંધ કરી દીધું છે."},
    {"language": "gu", "utterance": "વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "વોટ્સએપ પર મમ્મીને હાય મોકલી દીધું છે!"},
    {"language": "gu", "utterance": "મમ્મી ને વોટ્સએપ પર હાય મેસેજ મોકલો", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "વોટ્સએપ પર મમ્મીને હાય મોકલી દીધું છે."},
    {"language": "gu", "utterance": "ડિસ્કોર્ડ પર ધર્મ ને હાય મોકલો", "normalized_intent": "send Discord DM hi to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "hi"}, "assistant_reply": "ડિસ્કોર્ડ પર ધર્મને હાય મોકલી દીધું છે."},
    {"language": "gu", "utterance": "મારું સીપીયુ અને બેટરી ચેક કરો", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "તમારી સિસ્ટમની માહિતી તૈયાર છે."},
    {"language": "gu", "utterance": "સ્ક્રીનશોટ લો", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "ડેસ્કટોપનો સ્ક્રીનશોટ લઈ લીધો છે."},
    {"language": "gu", "utterance": "મારા ટાસ્ક બતાવો", "normalized_intent": "find tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "all"}, "assistant_reply": "તમારા ટાસ્કની યાદી આ રહી."},
    {"language": "gu", "utterance": "ફેલ થયેલા ટાસ્ક શોધો", "normalized_intent": "find failed tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "failed"}, "assistant_reply": "નિષ્ફળ ટાસ્ક શોધી લીધા છે."},
    {"language": "gu", "utterance": "ઓનલાઇન ફાસ્ટએપીઆઈ વિશે શોધો", "normalized_intent": "research FastAPI online", "tool_name": "research_web", "arguments": {"query": "FastAPI best practices", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ઓનલાઇન માહિતી મેળવી લીધી છે."},
    {"language": "gu", "utterance": "ક્રોમ અને વીએસ કોડ બાજુ બાજુ ગોઠવો", "normalized_intent": "tile Chrome and VS Code", "tool_name": "tile_windows", "arguments": {"left_window": "Chrome", "right_window": "VS Code"}, "assistant_reply": "બંને વિન્ડો બાજુ બાજુ ગોઠવી દીધી છે."},
    {"language": "gu", "utterance": "સિસ્ટમ હેલ્થ ઓડિટ ચલાવો", "normalized_intent": "run workflow system_health_audit", "tool_name": "run_workflow", "arguments": {"workflow_name": "system_health_audit"}, "assistant_reply": "સિસ્ટમ હેલ્થ ઓડિટ પૂર્ણ થયું."},
    {"language": "gu", "utterance": "ચેટજીપીટી ને પૂછ કે નીડોરા બેકેન્ડ આર્કિટેક્ચર કેવું હોવું જોઈએ", "normalized_intent": "ask chatgpt about Needora backend architecture", "tool_name": "ask_chatgpt", "arguments": {"prompt": "Design a clean backend architecture for Needora"}, "assistant_reply": "ચેટજીપીટી પાસેથી જવાબ મેળવી લીધો છે."},
    {"language": "gu", "utterance": "૫ મિનિટનું ટાઇમર મુકો", "normalized_intent": "set a timer for 5 minutes", "tool_name": "schedule_timer", "arguments": {"label": "Timer", "seconds": 300}, "assistant_reply": "૫ મિનિટનું ટાઇમર લગાવી દીધું છે."},
    {"language": "gu", "utterance": "યુટ્યુબ પર લોફી મ્યુઝિક ચલાવો", "normalized_intent": "search youtube for lofi music", "tool_name": "search_web", "arguments": {"query": "lofi music", "engine": "youtube"}, "assistant_reply": "યુટ્યુબ પર લોફી મ્યુઝિક ખોલી દીધું છે."},
    {"language": "gu", "utterance": "મારી સ્ક્રીન વાંચો અને સમજાવો શું ખુલ્લું છે", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "સ્ક્રીન વાંચી લીધી છે."},
    {"language": "gu", "utterance": "ક્લિપબોર્ડ વાંચો", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "ક્લિપબોર્ડમાં રહેલું લખાણ આ રહ્યું."},
    {"language": "gu", "utterance": "ક્રોમ ખોલ, મારું સીપીયુ ચેક કર, અને ઓનલાઇન પાઈથન શોધ", "normalized_intent": "open Chrome, check system info, research Python online", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}, {"role": "Research", "goal": "research Python online"}]}, "assistant_reply": "ત્રણેય સબ-વર્કર્સે કામ એકસાથે પૂરું કર્યું!"},

    # --- Gujarati-English (Gujlish) ---
    {"language": "gujlish", "utterance": "whatsapp khol ane mummy ne hi mokal", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "WhatsApp par Mom ne hi mokli didhu chhe."},
    {"language": "gujlish", "utterance": "chrome khol ne mari battery check kar", "normalized_intent": "open Chrome, check system info", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}]}, "assistant_reply": "Chrome kholi didhu ane battery check kari lidhi."},
    {"language": "gujlish", "utterance": "needora project deep scan kar", "normalized_intent": "run workflow project_deep_scan on Needora", "tool_name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": "Needora"}, "assistant_reply": "Needora project scan complete thayo."},
    {"language": "gujlish", "utterance": "volume vadhare kar", "normalized_intent": "volume up", "tool_name": "control_media", "arguments": {"action": "volume_up", "steps": 3}, "assistant_reply": "Volume vadhari didhu chhe."},
    {"language": "gujlish", "utterance": "chatgpt thi needora no prompt banav ane antigravity ma mokal", "normalized_intent": "open chatgpt and make prompt for needora and send to antigravity", "tool_name": "run_workflow", "arguments": {"workflow_name": "chatgpt_to_antigravity", "target": "Needora", "query": "Create complete Needora prompt", "submit": True}, "assistant_reply": "ChatGPT thi prompt lai ne Antigravity ma mokli didhu."},

    # --- Hindi (Devanagari Script) ---
    {"language": "hi", "utterance": "क्रोम खोलो", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "क्रोम खोल दिया गया है!"},
    {"language": "hi", "utterance": "नोटपैड बंद करो", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "नोटपैड बंद कर दिया गया है।"},
    {"language": "hi", "utterance": "व्हाट्सएप खोलो और मम्मी को हाय भेजो", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "व्हाट्सएप पर मम्मी को हाय भेज दिया है।"},
    {"language": "hi", "utterance": "मम्मी को व्हाट्सएप पर हाय मेसेज भेजो", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "व्हाट्सएप पर मम्मी को हाय भेज दिया है।"},
    {"language": "hi", "utterance": "डिस्कॉर्ड पर धर्म को हेलो भेजो", "normalized_intent": "send Discord DM hello to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "hello"}, "assistant_reply": "डिस्कॉर्ड पर धर्म को हेलो भेज दिया है।"},
    {"language": "hi", "utterance": "मेरा सीपीयू और बैटरी चेक करो", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "आपके सिस्टम की जानकारी तैयार है।"},
    {"language": "hi", "utterance": "स्क्रीनशॉट लो", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "स्क्रीनशॉट ले लिया गया है।"},
    {"language": "hi", "utterance": "मेरे टास्क दिखाओ", "normalized_intent": "find tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "all"}, "assistant_reply": "आपके टास्क की सूची यह रही।"},
    {"language": "hi", "utterance": "फेल हुए टास्क दिखाओ", "normalized_intent": "find failed tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "failed"}, "assistant_reply": "फेल हुए टास्क की सूची तैयार है।"},
    {"language": "hi", "utterance": "ऑनलाइन पायथन एसिंक के बारे में खोजो", "normalized_intent": "research python async online", "tool_name": "research_web", "arguments": {"query": "python async best practices", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ऑनलाइन रिसर्च पूरी हो गई है।"},
    {"language": "hi", "utterance": "क्रोम और वीएस कोड साथ में लगाओ", "normalized_intent": "tile Chrome and VS Code", "tool_name": "tile_windows", "arguments": {"left_window": "Chrome", "right_window": "VS Code"}, "assistant_reply": "दोनों विंडो साथ में लगा दी गई हैं।"},
    {"language": "hi", "utterance": "नीडोरा प्रोजेक्ट स्कैन करो", "normalized_intent": "run workflow project_deep_scan on Needora", "tool_name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": "Needora"}, "assistant_reply": "नीडोरा प्रोजेक्ट का स्कैन पूरा हो गया।"},
    {"language": "hi", "utterance": "चैटजीपीटी से पूछो कि एपीआई कैसे बनाएं", "normalized_intent": "ask chatgpt how to build API", "tool_name": "ask_chatgpt", "arguments": {"prompt": "How to build a production REST API cleanly"}, "assistant_reply": "चैटजीपीटी से जवाब मिल गया है।"},
    {"language": "hi", "utterance": "५ मिनट का टाइमर लगाओ", "normalized_intent": "set a timer for 5 minutes", "tool_name": "schedule_timer", "arguments": {"label": "Timer", "seconds": 300}, "assistant_reply": "५ मिनट का टाइमर सेट कर दिया है।"},
    {"language": "hi", "utterance": "यूट्यूब पर कोडिंग म्यूजिक चलाओ", "normalized_intent": "search youtube for coding music", "tool_name": "search_web", "arguments": {"query": "coding music", "engine": "youtube"}, "assistant_reply": "यूट्यूब पर सर्च खोल दिया गया है।"},

    # --- Hinglish (Hindi-English Mixed) ---
    {"language": "hinglish", "utterance": "whatsapp kholo aur mom ko hi bhejo", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "WhatsApp pe Mom ko hi bhej diya hai."},
    {"language": "hinglish", "utterance": "chrome kholo, cpu check karo aur fastapi online search karo", "normalized_intent": "open Chrome, check system info, research FastAPI online", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}, {"role": "Research", "goal": "research FastAPI online"}]}, "assistant_reply": "Teeno sub-workers parallel run karke complete kar diye hain."},
    {"language": "hinglish", "utterance": "chatgpt se needora ka prompt banwao aur antigravity me bhejo", "normalized_intent": "open chatgpt and make prompt for needora and send to antigravity", "tool_name": "run_workflow", "arguments": {"workflow_name": "chatgpt_to_antigravity", "target": "Needora", "query": "Create complete architecture prompt for Needora", "submit": True}, "assistant_reply": "ChatGPT se prompt banakar Antigravity me bhej diya hai."},
    {"language": "hinglish", "utterance": "clipboard dikhao", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "Clipboard ka content yeh raha."},
    {"language": "hinglish", "utterance": "discord pe krunal ko hi bhejo", "normalized_intent": "send Discord DM hi to krunal", "tool_name": "send_discord_dm", "arguments": {"recipient": "krunal", "message": "hi"}, "assistant_reply": "Discord pe krunal ko hi bhej diya hai."},
]


def _char_ngram_vector(text: str) -> dict[str, float]:
    clean = re.sub(r"\s+", " ", (text or "").lower().strip())
    if not clean:
        return {}
    padded = f" {clean} "
    counts: Counter[str] = Counter()
    for i in range(max(0, len(padded) - 2)):
        counts[padded[i : i + 3]] += 1.0
    for tok in re.findall(r"[^\s.,!?|।]+", clean):
        if len(tok) >= 2:
            counts[f"w:{tok}"] += 2.0
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: v / norm for k, v in counts.items()}


def _cosine_sim(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return float(sum(v * b[k] for k, v in a.items() if k in b))


def _extract_json_array(raw: str) -> list[dict[str, Any]]:
    txt = re.sub(r"<think>[\s\S]*?</think>", "", (raw or "")).strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE | re.MULTILINE).strip()
    m_arr = re.search(r"\[[\s\S]*\]", txt)
    if m_arr:
        try:
            parsed = json.loads(m_arr.group(0))
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            pass
    try:
        top = json.loads(txt)
        if isinstance(top, dict):
            for val in top.values():
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    items: list[dict[str, Any]] = []
    idx = 0
    while idx < len(txt):
        pos = txt.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end = decoder.raw_decode(txt, pos)
            if isinstance(obj, dict) and "utterance" in obj and "tool_name" in obj:
                items.append(obj)
            idx = max(pos + 1, end)
        except json.JSONDecodeError:
            idx = pos + 1
    return items


class IndicTrainingEngine:
    """
    Zero-Heat Cloud Self-Training, Few-Shot Semantic Retriever, Free Cloud AI / ChatGPT Teacher Distiller,
    and Cloud Fine-Tuning Dataset Exporter (ChatML JSONL + Cloud Colab QLoRA script).
    Never runs local GPU/CPU weight training so laptop thermals stay cool.
    """

    def __init__(self, db: Database, valid_tool_names: set[str]) -> None:
        self.db = db
        self.valid_tool_names = set(valid_tool_names)
        self._index: list[tuple[dict[str, Any], dict[str, float]]] = []
        self.seed_defaults()
        self.rebuild_index()

    def seed_defaults(self) -> int:
        existing = {e["utterance"].lower() for e in self.db.list_training_examples(limit=1000)}
        added = 0
        for row in SEED_TRAINING_EXAMPLES:
            if row["utterance"].lower() in existing:
                continue
            self.db.upsert_training_example(
                language=row["language"],
                utterance=row["utterance"],
                normalized_intent=row["normalized_intent"],
                tool_name=row["tool_name"],
                arguments=row["arguments"],
                assistant_reply=row["assistant_reply"],
                source="seed",
                verified=True,
            )
            added += 1
        return added

    def rebuild_index(self) -> int:
        rows = self.db.list_training_examples(limit=1500)
        self._index = [
            (r, _char_ngram_vector(f"{r['utterance']} {r['normalized_intent']} {r['tool_name'].replace('_', ' ')}"))
            for r in rows
        ]
        return len(self._index)

    def retrieve_similar(self, query: str, *, top_k: int = 5, min_score: float = 0.20) -> list[dict[str, Any]]:
        q_vec = _char_ngram_vector(query)
        if not q_vec or not self._index:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for row, vec in self._index:
            sc = _cosine_sim(q_vec, vec)
            if sc >= min_score:
                scored.append((sc, row))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{**item, "score": round(sc, 3)} for sc, item in scored[:top_k]]

    def validate_candidate(self, cand: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
        utt = " ".join(str(cand.get("utterance") or "").strip().split())
        tool = str(cand.get("tool_name") or "").strip()
        args = cand.get("arguments")
        norm = str(cand.get("normalized_intent") or utt).strip()
        lang = str(cand.get("language") or detect_user_language(utt)).strip().lower()
        lang_map = {
            "gujarati": "gu",
            "hindi": "hi",
            "english": "en",
            "gujarati-english": "gujlish",
            "hindi-english": "hinglish",
        }
        lang = lang_map.get(lang, lang)
        reply = str(cand.get("assistant_reply") or "").strip()
        if not utt or len(utt) < 3:
            return False, "Missing utterance."
        if tool not in self.valid_tool_names:
            return False, f"Unknown tool '{tool}'."
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        if tool == "run_shell_command" and is_shell_command_blocked(str(args.get("command") or "")):
            return False, "Catastrophic command blocked."
        return True, {
            "language": lang if lang in ("gu", "hi", "gujlish", "hinglish", "en") else detect_user_language(utt),
            "utterance": utt,
            "normalized_intent": norm,
            "tool_name": tool,
            "arguments": args,
            "assistant_reply": reply,
        }

    def teach_phrase(
        self,
        *,
        utterance: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        normalized_intent: str = "",
        language: str = "",
        assistant_reply: str = "",
        source: str = "user_taught",
    ) -> dict[str, Any]:
        ok, payload = self.validate_candidate({
            "utterance": utterance,
            "tool_name": tool_name,
            "arguments": arguments or {},
            "normalized_intent": normalized_intent or utterance,
            "language": language or detect_user_language(utterance),
            "assistant_reply": assistant_reply,
        })
        if not ok or not isinstance(payload, dict):
            return {"ok": False, "error": str(payload)}
        saved = self.db.upsert_training_example(**payload, source=source, verified=True)
        idx_size = self.rebuild_index()
        return {"ok": True, "example": saved, "index_size": idx_size, "message": f"Trained phrase '{saved['utterance']}' -> {saved['tool_name']} (live index: {idx_size} examples)."}

    async def train_from_teacher(
        self,
        *,
        topic: str = "daily Windows automation, WhatsApp/Discord messaging, system checks, and multi-task commands",
        languages: list[str] | None = None,
        count: int = 16,
        source: str = "auto",  # auto | chatgpt_desktop | cloud_free | teacher_llm
        ask_chatgpt_fn: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        teacher_llm_fn: Callable[[str], Awaitable[str]] | None = None,
        cloud_free_fn: Callable[[str], Awaitable[tuple[str, str]]] | None = None,
    ) -> dict[str, Any]:
        langs = languages or ["gu", "hi", "gujlish", "hinglish"]
        n_req = max(3, min(int(count), 35))
        allowed_sample = ", ".join(sorted(self.valid_tool_names))
        teacher_prompt = (
            f"Generate {n_req} realistic spoken/typed user commands for KAI (Windows AI companion) "
            f"covering: {topic}.\n"
            f"Distribute evenly across language codes: {', '.join(langs)} (Gujarati script='gu', Devanagari Hindi='hi', Gujlish='gujlish', Hinglish='hinglish').\n"
            "Use exact tool signatures when relevant:\n"
            '- launch_application: {"target": "Chrome"}\n'
            '- close_application: {"target": "Notepad"}\n'
            '- send_app_message: {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}\n'
            '- send_discord_dm: {"recipient": "username", "message": "..."}\n'
            '- ask_chatgpt: {"prompt": "..."}\n'
            '- prepare_and_send_to_antigravity: {"project": "...", "prompt": "...", "submit": true}\n'
            '- run_workflow: {"workflow_name": "chatgpt_to_antigravity|project_deep_scan|system_health_audit", "target": "..."}\n'
            '- dispatch_subworkers: {"tasks": [{"role": "Desktop", "goal": "..."}, {"role": "Research", "goal": "..."}]}\n'
            '- research_web / search_web / capture_screenshot / read_screen / tile_windows / schedule_timer / control_media / get_system_info / find_tasks\n'
            "Respond ONLY with a compact JSON array where each object has exact keys:\n"
            '  "language" ("gu" | "hi" | "gujlish" | "hinglish"),\n'
            '  "utterance" (natural command),\n'
            '  "normalized_intent" (clean English intent),\n'
            '  "tool_name" (exact name from: ' + allowed_sample + '),\n'
            '  "arguments" (valid JSON object matching tool_name),\n'
            '  "assistant_reply" (concise witty reply in the same script/language as utterance).\n'
            "Output raw JSON array only, no markdown fences or explanation."
        )

        raw_output = ""
        used_source = source
        if source == "chatgpt_desktop":
            if ask_chatgpt_fn is None:
                return {"ok": False, "error": "ChatGPT Desktop automation callback unavailable."}
            used_source = "chatgpt_desktop"
            res = await ask_chatgpt_fn(teacher_prompt)
            if not res.get("ok"):
                return {"ok": False, "source": used_source, "error": str(res.get("error") or "ChatGPT Desktop did not return training data.")}
            raw_output = str(res.get("response") or "")
        elif source in ("cloud_free", "auto") and cloud_free_fn is not None:
            raw_output, cloud_label = await cloud_free_fn(teacher_prompt)
            used_source = cloud_label or "cloud_free"
            if not (raw_output or "").strip() and source == "auto" and ask_chatgpt_fn is not None:
                used_source = "chatgpt_desktop"
                res = await ask_chatgpt_fn(teacher_prompt)
                if res.get("ok"):
                    raw_output = str(res.get("response") or "")
        elif teacher_llm_fn is not None:
            used_source = "cloud_teacher"
            raw_output = await teacher_llm_fn(teacher_prompt)
        elif ask_chatgpt_fn is not None:
            used_source = "chatgpt_desktop"
            res = await ask_chatgpt_fn(teacher_prompt)
            if not res.get("ok"):
                return {"ok": False, "source": used_source, "error": str(res.get("error") or "ChatGPT Desktop failed.")}
            raw_output = str(res.get("response") or "")
        else:
            return {"ok": False, "error": "No free cloud AI or ChatGPT teacher configured."}

        candidates = _extract_json_array(raw_output)
        if not candidates:
            return {"ok": False, "source": used_source, "error": "Teacher response did not contain a valid JSON training array.", "raw_sample": raw_output[:300]}

        added: list[dict[str, Any]] = []
        rejected = 0
        for cand in candidates:
            ok, validated = self.validate_candidate(cand)
            if ok and isinstance(validated, dict):
                saved = self.db.upsert_training_example(**validated, source=used_source, verified=True)
                added.append(saved)
            else:
                rejected += 1

        idx_size = self.rebuild_index()
        stats = self.db.get_training_stats()
        return {
            "ok": len(added) > 0,
            "source": used_source,
            "added_count": len(added),
            "rejected_count": rejected,
            "total_examples": stats["total"],
            "index_size": idx_size,
            "by_language": stats["by_language"],
            "sample_added": [{"language": a["language"], "utterance": a["utterance"], "tool_name": a["tool_name"]} for a in added[:5]],
            "message": f"Cloud-trained & hot-reloaded {len(added)} validated Gujarati/Hindi examples via {used_source} (total bank: {stats['total']}, zero local GPU heat).",
        }

    def export_finetune_bundle(self) -> dict[str, Any]:
        """Export Cloud-Ready ChatML JSONL + Free Google Colab QLoRA notebook script (zero local GPU heat)."""
        out_dir = self.db.data_dir / "training_exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = self.db.list_training_examples(limit=1000)

        jsonl_path = out_dir / "kai_indic_toolcall_chatml.jsonl"
        sys_msg = (
            "You are KAI, a witty, hyper-intelligent Windows desktop AI companion fluent in Gujarati, Hindi, Gujlish, Hinglish, and English. "
            "Map user intent accurately to tool calls and respond concisely in the user's language."
        )
        lines: list[str] = []
        for idx, r in enumerate(rows, 1):
            call_id = f"call_tr_{idx}"
            args_str = json.dumps(r.get("arguments") or {}, ensure_ascii=False)
            reply = r.get("assistant_reply") or f"Done ({r['tool_name']})."
            record = {
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": r["utterance"]},
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {"name": r["tool_name"], "arguments": args_str},
                            }
                        ],
                    },
                    {"role": "tool", "name": r["tool_name"], "content": json.dumps({"ok": True, "intent": r["normalized_intent"]}, ensure_ascii=False)},
                    {"role": "assistant", "content": reply},
                ]
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        jsonl_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

        colab_script_path = out_dir / "train_colab_cloud_qlora.py"
        colab_script_path.write_text(
            '"""Cloud GPU (Free Google Colab T4 / Lightning.ai) QLoRA Script — upload kai_indic_toolcall_chatml.jsonl to run off-laptop."""\n'
            "def main() -> None:\n"
            "    import torch\n"
            "    from unsloth import FastLanguageModel\n"
            "    from datasets import load_dataset\n"
            "    from trl import SFTTrainer\n"
            "    from transformers import TrainingArguments\n\n"
            '    ds = load_dataset("json", data_files="kai_indic_toolcall_chatml.jsonl", split="train")\n'
            '    model, tokenizer = FastLanguageModel.from_pretrained(model_name="unsloth/Qwen2.5-7B-Instruct", max_seq_length=4096, load_in_4bit=True)\n'
            '    model = FastLanguageModel.get_peft_model(model, r=16, target_modules=["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj"], lora_alpha=16, lora_dropout=0, use_gradient_checkpointing="unsloth")\n'
            '    trainer = SFTTrainer(model=model, tokenizer=tokenizer, train_dataset=ds, dataset_text_field="messages", max_seq_length=4096, args=TrainingArguments(per_device_train_batch_size=2, gradient_accumulation_steps=4, max_steps=60, learning_rate=2e-4, fp16=not torch.cuda.is_bf16_supported(), bf16=torch.cuda.is_bf16_supported(), output_dir="outputs_kai_indic"))\n'
            "    trainer.train()\n"
            '    model.push_to_hub("kai-indic-adapter", tokenizer=tokenizer)\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n",
            encoding="utf-8",
        )

        return {
            "ok": True,
            "cloud_only": True,
            "example_count": len(rows),
            "export_dir": str(out_dir),
            "jsonl_path": str(jsonl_path),
            "colab_script_path": str(colab_script_path),
            "message": f"Exported {len(rows)} ChatML fine-tuning examples + Cloud Colab script to {out_dir} (zero local model/GPU load).",
        }
