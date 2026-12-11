from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import difflib
import hashlib
import inspect
import json
import re
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

_ORIG_HTTPX_CLIENT = httpx.AsyncClient

from .config import PROVIDER_CATALOG, KaiFullSettings
from .database import Database
from .intent import build_correction_hint
from .lexicon import TrilingualLexicon
from .memory import MemoryManager
from .multilingual import localized_greeting_reply, normalize_multilingual_command
from .retry import execute_with_retry
from .security import SecurityGate
from .subworkers import (
    decompose_multi_task_command,
    resolve_flash_endpoint,
    run_parallel_subworkers,
)
from .tasks import TaskManager
from .tools.registry import OPENAI_TOOLS_SCHEMA, ToolExecutor, select_tools_for_query
from .training import IndicTrainingEngine
from .verification import verify_tool_results

VISION_MODEL_HINTS = (
    "vision",
    "scout",
    "maverick",
    "llama-4",
    "llama-3.2-90b-vision",
    "gpt-4o",
    "gpt-4.1",
    "gemini",
    "claude",
    "llava",
    "qwen2.5-vl",
)
TOOL_NAMES = {str(t["function"]["name"]) for t in OPENAI_TOOLS_SCHEMA}


def _strip_think_blocks(text: str, *, allow_unclosed: bool = False) -> str:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.IGNORECASE)
    if allow_unclosed:
        cleaned = re.sub(r"<think>[\s\S]*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n?\[(?:Tools used|Prior tool verification):[^\]]*\]", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if not isinstance(raw_args, str):
        return {}
    text = raw_args.strip()
    if not text:
        return {}
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def _extract_text_tool_calls(content: str) -> tuple[str, list[dict[str, Any]]]:
    """Recover <tool_call>{...}</tool_call> blocks emitted as text by models that ignore native tool_calls."""
    if "<tool_call>" not in (content or ""):
        return content, []
    found: list[dict[str, Any]] = []

    def _repl(match: re.Match[str]) -> str:
        raw = match.group(1).strip()
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            return match.group(0)
        if isinstance(obj, dict):
            name = str(obj.get("name") or "")
            if name in TOOL_NAMES:
                args = obj.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args if isinstance(args, dict) else {})
                found.append(
                    {
                        "id": f"text_call_{len(found)}",
                        "type": "function",
                        "function": {"name": name, "arguments": args},
                    }
                )
                return ""
        return match.group(0)

    cleaned = re.sub(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", _repl, content).strip()
    return cleaned, found


class AiOrchestrator:
    """Shared streaming conversational AI engine with Windows tool orchestration."""

    def __init__(
        self,
        *,
        db: Database,
        memory: MemoryManager,
        tasks: TaskManager,
        security: SecurityGate,
        broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
        tts_callback: Callable[[str], Awaitable[None]] | None = None,
        tts_begin_turn: Callable[[], int] | None = None,
        tts_enqueue: Callable[[str, int], None] | None = None,
    ) -> None:
        self.db = db
        self.memory = memory
        self.tasks = tasks
        self.security = security
        self.broadcast = broadcaster
        self.tts_callback = tts_callback
        self.tts_begin_turn = tts_begin_turn
        self.tts_enqueue = tts_enqueue
        self.trainer = IndicTrainingEngine(db, TOOL_NAMES)
        self.lexicon = TrilingualLexicon(db.data_dir)
        self.tools = ToolExecutor(
            db=db,
            memory=memory,
            tasks=tasks,
            security=security,
            ai_compose=self.compose_prompt_text,
            cloud_train_fn=self.cloud_train_teacher,
            vision_analyze=self.analyze_screen_with_vision,
            subworker_dispatch=self.dispatch_subworkers_tool,
            training_engine=self.trainer,
            lexicon=self.lexicon,
        )
        self._active_runs: dict[str, set[asyncio.Task[Any]]] = {}
        self._http_client: httpx.AsyncClient | None = None
        self._http_loop_id: int | None = None
        self._desktop_hint_cache: tuple[float, str] = (0.0, "")

    async def dispatch_subworkers_tool(
        self,
        worker_tasks: list[dict[str, Any]],
        *,
        conversation_id: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        async def _fast(g: str) -> tuple[str, list[dict[str, Any]]] | None:
            g_lang = normalize_multilingual_command(g)["language"]
            return await self._try_local_fast_path(
                g,
                conversation_id=conversation_id or "subworker",
                project_id=project_id,
                has_llm_key=True,
                user_lang=g_lang,
            )

        res = await run_parallel_subworkers(
            worker_tasks,
            db=self.db,
            tools=self.tools,
            tasks=self.tasks,
            security=self.security,
            broadcaster=self.broadcast,
            resolve_primary=self._resolve_provider_endpoint,
            parse_tool_args=_parse_tool_args,
            strip_think=_strip_think_blocks,
            extract_text_tools=_extract_text_tool_calls,
            local_fast_path_fn=_fast,
            client_factory=lambda **kw: httpx.AsyncClient(**kw),
            is_mocked=(httpx.AsyncClient is not _ORIG_HTTPX_CLIENT),
            conversation_id=conversation_id,
            project_id=project_id,
        )
        self._auto_learn_from_tools(res.get("tool_records") or [])
        return res

    def _auto_learn_from_tools(self, tool_records: list[dict[str, Any]], *, user_text: str = "") -> None:
        """Auto-save verified contacts & successful Gujarati/Hindi phrase mappings when auto_memory is enabled."""
        try:
            if not self.db.get_settings().ai.auto_memory:
                return
            for rec in tool_records:
                res = rec.get("result") or {}
                if res.get("ok") is not True:
                    continue
                name = str(rec.get("name") or "")
                args = rec.get("arguments") or {}
                if name in ("send_discord_dm", "send_app_message"):
                    rec_name = str(args.get("recipient") or res.get("recipient") or "").strip().lstrip("@")
                    app_n = str(args.get("app_name") or ("Discord" if name == "send_discord_dm" else "")).strip()
                    if rec_name and len(rec_name) >= 3 and not re.fullmatch(r"[\d\s+\-]+", rec_name):
                        slug = re.sub(r"[^a-z0-9]+", "_", rec_name.lower()).strip("_")[:28]
                        app_slug = re.sub(r"[^a-z0-9]+", "_", app_n.lower()).strip("_") or "app"
                        self.memory.remember(f"contact_{app_slug}_{slug}", rec_name, scope="global", source="auto_memory")

            # Continuous self-training: save verified non-English command -> primary tool mappings
            clean_u = (user_text or "").strip()
            if clean_u and len(tool_records) == 1:
                r0 = tool_records[0]
                res0 = r0.get("result") or {}
                tname0 = str(r0.get("name") or "")
                if res0.get("ok") is True and tname0 in TOOL_NAMES and tname0 != "teach_kai":
                    norm = normalize_multilingual_command(clean_u)
                    lang = norm["language"]
                    if lang in ("gu", "hi", "gujlish", "hinglish"):
                        self.trainer.teach_phrase(
                            utterance=clean_u,
                            tool_name=tname0,
                            arguments=r0.get("arguments") or {},
                            normalized_intent=norm["normalized"] or clean_u,
                            language=lang,
                            assistant_reply=str(res0.get("message") or ""),
                            source="auto_self_learn",
                        )
        except Exception:
            pass

    @staticmethod
    def _enforce_truthful_reply(reply_text: str, tool_records: list[dict[str, Any]]) -> str:
        """Never allow hallucinated 'Sent/Completed' claims when the underlying action tools returned ok=False."""
        clean_reply = _strip_think_blocks(reply_text or "").strip()
        if not tool_records:
            return clean_reply
        action_tools = {
            "send_app_message", "send_discord_dm", "launch_application", "close_application",
            "prepare_and_send_to_antigravity", "ask_chatgpt", "edit_file", "write_file",
            "copy_path", "move_path", "rename_path", "run_workflow", "click_ui_element",
        }
        action_recs = [r for r in tool_records if str(r.get("name") or "") in action_tools]
        if not action_recs:
            return clean_reply

        failed_recs = [r for r in action_recs if (r.get("result") or {}).get("ok") is False]
        succeeded_recs = [r for r in action_recs if (r.get("result") or {}).get("ok") is not False]
        last_rec = action_recs[-1]
        last_failed = (last_rec.get("result") or {}).get("ok") is False

        if failed_recs and (not succeeded_recs or last_failed):
            err = str((failed_recs[-1].get("result") or {}).get("error") or "Action did not succeed.").strip()
            false_claim_re = re.compile(
                r"\b(sent|messaged|delivered|opened|launched|completed|done|created|updated|moved|copied)\b",
                re.IGNORECASE,
            )
            honest_marker_re = re.compile(
                r"\b(fail|failed|error|could not|couldn't|cannot|can't|unable|not found|stopped|blocked|timed out)\b",
                re.IGNORECASE,
            )
            if not clean_reply or (false_claim_re.search(clean_reply) and not honest_marker_re.search(clean_reply)):
                if succeeded_recs:
                    ok_msgs = [str((r.get("result") or {}).get("message") or r.get("name")) for r in succeeded_recs[-3:]]
                    return f"{'; '.join(ok_msgs)}. Stopped remaining action: {err}"
                return f"Could not complete that action: {err}"
        return clean_reply

    @asynccontextmanager
    async def _stream_post(self, url: str, headers: dict[str, str], body: dict[str, Any]):
        if httpx.AsyncClient is not _ORIG_HTTPX_CLIENT:
            async with httpx.AsyncClient(timeout=60.0) as client:
                async with client.stream("POST", url, headers=headers, json=body) as resp:
                    yield resp
            return
        cur_loop_id = id(asyncio.get_running_loop())
        if self._http_client is None or self._http_client.is_closed or self._http_loop_id != cur_loop_id:
            self._http_client = httpx.AsyncClient(timeout=60.0)
            self._http_loop_id = cur_loop_id
        async with self._http_client.stream("POST", url, headers=headers, json=body) as resp:
            yield resp

    def _auto_extract_memory(self, text: str, *, project_id: str | None = None) -> None:
        raw = (text or "").strip()
        if not raw or len(raw) > 280:
            return
        low = raw.lower()
        # Never auto-store credentials, tokens, or OTPs
        if any(s in low for s in ("password", "api key", "secret", "token", "otp", "cvv", "passcode", "pin code")):
            return
        try:
            if not self.db.get_settings().ai.auto_memory:
                return
            m_name = re.match(r"^(?:hey\s+(?:kai|jarvis)[,\s]+)?(?:call me|my name is)\s+([a-zA-Z][a-zA-Z0-9 _-]{1,28})[.!?]*$", raw, re.IGNORECASE)
            if m_name:
                self.memory.remember("user_name", m_name.group(1).strip(), scope="global", source="auto_memory")
                return
            m_handle = re.match(
                r"^my\s+([a-zA-Z][a-zA-Z0-9 _-]{1,24})\s+(?:username|handle|id|email|browser|editor|name)\s+is\s+([^\n]{2,64})[.!?]*$",
                raw,
                re.IGNORECASE,
            )
            if m_handle:
                key = f"{m_handle.group(1).strip().lower().replace(' ', '_')}_preference"
                self.memory.remember(key, m_handle.group(2).strip(), scope="global", source="auto_memory")
                return
            m_pref = re.match(r"^i prefer\s+(.{2,60})[.!?]*$", raw, re.IGNORECASE)
            if m_pref:
                self.memory.remember("user_preference", m_pref.group(1).strip(), scope="global", source="auto_memory")
                return
            m_rem = re.match(r"^(?:remember(?:\s+that)?|don'?t\s+forget(?:\s+that)?)\s+(.{4,160})$", raw, re.IGNORECASE)
            if m_rem and not any(w in low for w in ("open ", "click ", "close ", "send ", "message ")):
                fact = m_rem.group(1).strip().rstrip(".!?")
                key = "_".join(re.findall(r"[a-z0-9]+", fact.lower())[:4]) or "note"
                self.memory.remember(f"fact_{key}", fact, scope="project" if project_id else "global", project_id=project_id, source="auto_memory")
        except Exception:
            pass

    @staticmethod
    def _infer_recent_context(history: list[dict[str, Any]]) -> dict[str, str]:
        ctx = {"last_window": "", "last_app": "", "last_recipient": "", "last_project": ""}
        for msg in reversed(history[-8:]):
            if msg.get("role") != "assistant":
                continue
            for tc in reversed(msg.get("tool_calls") or []):
                name = str(tc.get("name") or "")
                args = tc.get("arguments") or {}
                res = tc.get("result") or {}
                if res.get("ok") is False:
                    continue
                if not ctx["last_window"]:
                    win_cand = str(res.get("window") or res.get("window_title") or res.get("matched_name") or args.get("window_title") or args.get("target") or "").strip()
                    if win_cand and name in (
                        "launch_application", "control_window", "close_application",
                        "read_screen", "click_ui_element", "type_text", "tile_windows",
                    ):
                        ctx["last_window"] = win_cand
                if not ctx["last_app"] and name in ("launch_application", "send_app_message", "send_discord_dm", "ask_chatgpt"):
                    ctx["last_app"] = "Discord" if name == "send_discord_dm" else (
                        "ChatGPT" if name == "ask_chatgpt" else str(args.get("app_name") or res.get("matched_name") or args.get("target") or "").strip()
                    )
                if not ctx["last_recipient"] and name in ("send_discord_dm", "send_app_message"):
                    ctx["last_recipient"] = str(args.get("recipient") or res.get("recipient") or "").strip()
                if not ctx["last_project"] and name in ("inspect_project", "prepare_and_send_to_antigravity", "open_folder", "grep_files"):
                    ctx["last_project"] = str(args.get("project") or args.get("name") or args.get("path_or_project") or "").strip()
        return ctx

    def _get_live_desktop_hint(self) -> str:
        now = time.monotonic()
        if (now - self._desktop_hint_cache[0]) < 1.5:
            return self._desktop_hint_cache[1]
        hint = ""
        try:
            from .tools.computer_control import list_windows

            wins = list_windows(include_kai=False)
            titles = [str(w.get("title") or "").strip() for w in wins if not w.get("minimized") and w.get("title")]
            if not titles:
                titles = [str(w.get("title") or "").strip() for w in wins if w.get("title")]
            if titles:
                hint = "; ".join(titles[:6])[:320]
        except Exception:
            hint = ""
        self._desktop_hint_cache = (now, hint)
        return hint

    def _build_nlu_hints(self, text: str) -> str:
        from .voice.transcript_repair import phrase_similarity

        raw = (text or "").strip()
        if not raw:
            return ""
        known_apps = [
            "Discord", "WhatsApp", "Telegram", "Slack", "Microsoft Teams",
            "ChatGPT", "Antigravity", "Visual Studio Code", "Chrome", "Edge",
            "Android Studio", "File Explorer", "Settings", "Terminal", "Notepad",
        ]
        known_projects = [str(p.get("name") or "").strip() for p in self.db.list_projects()[:12] if p.get("name")]
        known_contacts: list[str] = []
        for m in self.db.list_memories()[:12]:
            mv = str(m.get("content") or "").strip()
            mk = str(m.get("key") or "").lower()
            if mv and len(mv) <= 32 and not any(s in mk for s in ("key", "token", "secret", "password")):
                known_contacts.append(mv)
        candidates = (
            [(name, "project") for name in known_projects]
            + [(name, "contact/fact") for name in known_contacts]
            + [(name, "app") for name in known_apps]
        )
        words = re.findall(r"[a-zA-Z0-9]+", raw.lower())
        grams = list(words) + [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)] + [
            f"{words[i]} {words[i + 1]} {words[i + 2]}" for i in range(len(words) - 2)
        ]
        hints: list[str] = []
        seen: set[str] = set()
        for target, kind in candidates:
            tlow = target.lower()
            if tlow in raw.lower():
                continue
            for gram in grams:
                gcompact = gram.replace(" ", "")
                if len(gcompact) < 4:
                    continue
                r_char, r_phon, blend = phrase_similarity(gram, target)
                if ((r_phon >= 0.78 and blend >= 0.67) or r_char >= 0.76) and target not in seen:
                    seen.add(target)
                    hints.append(f"'{gram}' likely refers to {kind} '{target}'")
                    break
        return "; ".join(hints[:6])

    _VISION_CANDIDATE_MODELS: dict[str, str] = {
        "Anthropic": "claude-sonnet-4-6",
        "Groq": "meta-llama/llama-4-scout-17b-16e-instruct",
        "Gemini": "gemini-2.5-flash",
        "OpenAI": "gpt-4o-mini",
        "OpenRouter": "google/gemini-2.5-flash",
        "NVIDIA": "meta/llama-3.2-90b-vision-instruct",
    }

    def _resolve_provider_endpoint(self, settings: KaiFullSettings) -> tuple[str, str, str]:
        provider = settings.ai.provider.strip()
        model = settings.ai.model.strip()
        api_key = self.db.get_api_key(provider)
        if provider == "Custom" and settings.ai.custom_base_url.strip():
            base = settings.ai.custom_base_url.strip().rstrip("/")
        else:
            info = PROVIDER_CATALOG.get(provider) or PROVIDER_CATALOG["Groq"]
            base = info["base_url"]
        if not model:
            model = (PROVIDER_CATALOG.get(provider) or PROVIDER_CATALOG["Groq"])["models"][0]
        return f"{base}/chat/completions", model, api_key

    def _prefer_fluent_indic_endpoint(
        self,
        settings: KaiFullSettings,
        user_lang: str,
        url: str,
        model: str,
        api_key: str,
    ) -> tuple[str, str, str, str]:
        """Route Gujarati/Hindi turns away from weak small/Nemotron models to a fluent cloud Indic model when configured."""
        cur_prov = settings.ai.provider.strip()
        if (httpx.AsyncClient is not _ORIG_HTTPX_CLIENT) or user_lang not in ("gu", "gujlish", "hi", "hinglish"):
            return url, model, api_key, cur_prov

        m_low = (model or "").lower()
        weak_indic = any(h in m_low for h in ("nemotron", "allam", "llama3.2", "llama-3.1-8b", "minimax", "step-")) or cur_prov == "Ollama"
        if not weak_indic:
            return url, model, api_key, cur_prov

        # Priority order balancing Indic fluency and high free-tier rate-limit headroom
        indic_order: tuple[tuple[str, str], ...] = (
            ("Gemini", "gemini-2.5-flash"),
            ("Anthropic", "claude-sonnet-4-6"),
            ("Groq", "qwen/qwen3.8-27b"),
            ("Groq", "openai/gpt-oss-120b"),
            ("OpenRouter", "google/gemma-4-31b-it:free"),
            ("OpenAI", "gpt-4o-mini"),
        )
        for prov, m_name in indic_order:
            k = self.db.get_api_key(prov)
            info = PROVIDER_CATALOG.get(prov)
            if k and info:
                return f"{info['base_url']}/chat/completions", m_name, k, prov
        return url, model, api_key, cur_prov

    def _pick_fallback_endpoint(self, settings: KaiFullSettings, tried_providers: set[str]) -> tuple[str, str, str, str] | None:
        # Also keep per-model fallback across Groq/NVIDIA tiers if primary rate-limits (HTTP 429)
        fallback_models = {
            "Anthropic": "claude-haiku-4-5",
            "Groq": "openai/gpt-oss-120b",
            "NVIDIA": "google/gemma-3-12b-it",
            "OpenRouter": "google/gemma-4-31b-it:free",
            "Gemini": "gemini-2.5-flash",
            "OpenAI": "gpt-4o-mini",
        }
        for prov in ("Anthropic", "NVIDIA", "Groq", "OpenRouter", "Gemini", "OpenAI"):
            tag = f"{prov}:{fallback_models[prov]}"
            if prov in tried_providers and tag in tried_providers:
                continue
            if prov in tried_providers:
                continue
            key = self.db.get_api_key(prov)
            if not key:
                continue
            info = PROVIDER_CATALOG.get(prov)
            if not info or not info.get("models"):
                continue
            m_pick = fallback_models.get(prov) or str(info["models"][0])
            return f"{info['base_url']}/chat/completions", m_pick, key, prov
        return None

    def _resolve_vision_endpoint(self, settings: KaiFullSettings) -> tuple[str, str, str, str] | None:
        url, model, api_key = self._resolve_provider_endpoint(settings)
        cur_prov = settings.ai.provider.strip()
        if (api_key or cur_prov == "Ollama") and any(h in model.lower() for h in VISION_MODEL_HINTS):
            return url, model, api_key, cur_prov

        order = [cur_prov] + [p for p in ("Groq", "Gemini", "OpenAI", "OpenRouter", "NVIDIA") if p != cur_prov]
        for prov in order:
            v_model = self._VISION_CANDIDATE_MODELS.get(prov)
            if not v_model:
                continue
            key = self.db.get_api_key(prov)
            if not key:
                continue
            info = PROVIDER_CATALOG.get(prov)
            if not info:
                continue
            return f"{info['base_url']}/chat/completions", v_model, key, prov
        return None

    async def analyze_screen_with_vision(
        self,
        question: str = "Describe what is visible on screen, including key buttons, text inputs, dialogs, errors, and suggested next action.",
        *,
        window_title: str | None = None,
    ) -> dict[str, Any]:
        from .tools.computer_control import capture_screenshot, read_screen

        shot = await asyncio.to_thread(capture_screenshot, window_title)
        if not shot.get("ok") or not shot.get("path"):
            return {"ok": False, "error": shot.get("error") or "Could not capture screenshot for visual inspection."}

        img_path = Path(str(shot["path"]))
        settings = self.db.get_settings()
        endpoint = self._resolve_vision_endpoint(settings)
        if endpoint is None:
            ocr_fallback = await read_screen(window_title=window_title, include_ocr=True)
            return {
                "ok": bool(ocr_fallback.get("ok")),
                "method": "OCR.Fallback",
                "screenshot_path": str(img_path),
                "window_title": shot.get("window_title") or ocr_fallback.get("window_title"),
                "analysis": ocr_fallback.get("ocr_text") or ocr_fallback.get("visible_text") or "",
                "note": "No vision-capable model key is configured; returned UIA + Windows OCR analysis instead.",
            }

        url, model, api_key, provider = endpoint
        b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in url:
            headers["HTTP-Referer"] = "https://kai.desktop"
            headers["X-Title"] = "KAI Desktop"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question.strip()},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    ],
                }
            ],
            "temperature": 0.2,
            "stream": False,
        }
        if "anthropic.com" in url:
            payload["max_tokens"] = 2048
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"Vision provider ({provider}) HTTP {resp.status_code}: {resp.text[:250]}")
            data = resp.json()
            raw = str(data["choices"][0]["message"]["content"] or "")
            cleaned = _strip_think_blocks(raw) or raw.strip()
            return {
                "ok": True,
                "method": "VisionLLM",
                "provider": provider,
                "model": model,
                "screenshot_path": str(img_path),
                "window_title": shot.get("window_title"),
                "width": shot.get("width"),
                "height": shot.get("height"),
                "analysis": cleaned,
            }

    async def compose_prompt_text(self, instruction: str) -> str:
        settings = self.db.get_settings()
        url, model, api_key = self._resolve_provider_endpoint(settings)
        if not api_key and settings.ai.provider != "Ollama":
            return instruction
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": instruction}],
            "temperature": 0.25,
            "stream": False,
        }
        if "anthropic.com" in url:
            payload["max_tokens"] = 2048
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise RuntimeError(f"Provider HTTP {resp.status_code}: {resp.text[:250]}")
            data = resp.json()
            raw = str(data["choices"][0]["message"]["content"] or "")
            return _strip_think_blocks(raw) or raw.strip()

    async def cloud_train_teacher(self, prompt: str) -> tuple[str, str]:
        """Generate Indic training data strictly via free cloud models (OpenRouter :free, Groq, Gemini, NVIDIA) — never local Ollama."""
        settings = self.db.get_settings()
        candidates: list[tuple[str, str, str, str]] = []
        or_key = self.db.get_api_key("OpenRouter")
        if or_key:
            for m in ("google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-lightning:free", "google/gemma-4-26b-a4b-it:free"):
                candidates.append(("OpenRouter", f"{PROVIDER_CATALOG['OpenRouter']['base_url']}/chat/completions", m, or_key))
        for prov in ("Groq", "Gemini", "NVIDIA", "Anthropic"):
            k = self.db.get_api_key(prov)
            info = PROVIDER_CATALOG.get(prov)
            if not (k and info and info.get("models")):
                continue
            if prov == "Groq":
                for m in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
                    candidates.append((prov, f"{info['base_url']}/chat/completions", m, k))
            elif prov == "Anthropic":
                candidates.append((prov, f"{info['base_url']}/chat/completions", "claude-haiku-4-5", k))
            else:
                candidates.append((prov, f"{info['base_url']}/chat/completions", str(info["models"][0]), k))
        cur_prov = settings.ai.provider.strip()
        if cur_prov and cur_prov not in ("Ollama", "OpenRouter", "Groq", "Gemini", "NVIDIA", "Anthropic"):
            url, model, key = self._resolve_provider_endpoint(settings)
            if key and not url.startswith(("http://127.0.0.1", "http://localhost")):
                candidates.append((cur_prov, url, model, key))

        if not candidates:
            return "", ""

        payload_base = {
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.35,
            "max_tokens": 4096,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=35.0) as client:
            for prov, url, model, key in candidates:
                try:
                    resp = await client.post(
                        url,
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
                        json={"model": model, **payload_base},
                    )
                    if resp.status_code >= 400:
                        continue
                    msg = resp.json()["choices"][0]["message"]
                    raw = str(msg.get("content") or msg.get("reasoning_content") or "")
                    cleaned = _strip_think_blocks(raw) or raw.strip()
                    if cleaned and ("[" in cleaned or "{" in cleaned):
                        return cleaned, f"cloud_free:{prov}/{model}"
                except Exception:
                    continue
        return "", ""

    @staticmethod
    def _witty_bubble(phase: str, fn_name: str = "") -> str:
        """Short playful companion status lines while thinking or tasking."""
        quips_thinking = (
            "Booting chaotic brilliance...",
            "Converting caffeine into opcodes...",
            "Translating your genius...",
            "Turbocharging neurons (fans staying cool)...",
        )
        tool_quips = {
            "dispatch_subworkers": "Cloning mini-KAIs to speedrun this!",
            "ask_chatgpt": "Borrowing a braincell from ChatGPT...",
            "prepare_and_send_to_antigravity": "Beam-me-up to Antigravity!",
            "send_app_message": "Sliding into those messages smoothly...",
            "send_discord_dm": "Delivering Discord pigeon-post...",
            "research_web": "Raid-bossing the internet for answers...",
            "launch_application": "Kicking open that app door...",
            "train_kai_from_ai": "Downloading extra Gujarati & Hindi superpowers...",
            "schedule_timer": "Setting the cosmic stopwatch...",
        }
        if phase == "working" and fn_name:
            if fn_name in tool_quips:
                return tool_quips[fn_name]
            return f"Speedrunning {fn_name.replace('_', ' ')}..."
        idx = int(time.monotonic() * 2) % len(quips_thinking)
        return quips_thinking[idx]

    async def cancel_conversation_run(self, conversation_id: str) -> bool:
        self.security.cancel_conversation_confirmations(conversation_id)
        tasks_set = self._active_runs.get(conversation_id) or set()
        cancelled = False
        for task in list(tasks_set):
            if not task.done():
                task.cancel()
                cancelled = True
        return cancelled

    async def cancel_ai_runs(self) -> None:
        for cid, tasks_set in list(self._active_runs.items()):
            self.security.cancel_conversation_confirmations(cid)
            for task in list(tasks_set):
                if not task.done():
                    task.cancel()

    async def cancel_all_runs(self) -> None:
        await self.cancel_ai_runs()
        await self.tasks.cancel_all()

    async def handle_user_message(
        self,
        *,
        conversation_id: str,
        text: str,
        attachments: list[dict[str, Any]] | None = None,
        source: str = "main",
        speak_reply: bool = False,
    ) -> dict[str, Any]:
        self.security.clear_emergency_stop()

        conv = self.db.get_conversation(conversation_id)
        if not conv:
            conv = self.db.create_conversation(title=text[:48] or "New Chat")
            conversation_id = conv["id"]

        user_msg = self.db.add_message(
            conversation_id,
            "user",
            text,
            attachments=attachments or [],
            source=source,
        )
        await self.broadcast({"type": "message_created", "conversation_id": conversation_id, "message": user_msg})

        # Auto-title first message & learn explicit durable user facts
        history = self.db.list_messages(conversation_id)
        if len(history) <= 1 and conv["title"] in ("New Chat", "Companion Chat", ""):
            clean_title = re.sub(r"\s+", " ", text.strip())[:48] or "New Chat"
            updated_conv = self.db.update_conversation(conversation_id, title=clean_title)
            if updated_conv:
                await self.broadcast({"type": "conversation_updated", "conversation": updated_conv})
        self._auto_extract_memory(text, project_id=conv.get("project_id"))

        assistant_msg = self.db.add_message(conversation_id, "assistant", "", source=source)
        await self.broadcast({"type": "message_created", "conversation_id": conversation_id, "message": assistant_msg})

        await self.broadcast(
            {
                "type": "companion_status",
                "state": "thinking",
                "message": self._witty_bubble("thinking"),
            }
        )

        current_task = asyncio.current_task()
        if current_task:
            self._active_runs.setdefault(conversation_id, set()).add(current_task)

        speech_epoch: int | None = None
        if speak_reply and self.tts_begin_turn is not None:
            speech_epoch = self.tts_begin_turn()

        try:
            final_text, tool_records, streamed_speech = await self._run_agent_turn(
                conversation_id=conversation_id,
                user_msg_id=user_msg["id"],
                assistant_msg_id=assistant_msg["id"],
                project_id=conv.get("project_id"),
                user_text=text,
                attachments=attachments or [],
                speak_reply=speak_reply,
                speech_epoch=speech_epoch,
                voice_mode=(source == "voice"),
            )
            saved = self.db.update_message(
                assistant_msg["id"],
                content=final_text,
                tool_calls=tool_records,
            )
            await self.broadcast(
                {
                    "type": "chat_stream_done",
                    "conversation_id": conversation_id,
                    "message": saved,
                }
            )
            await self.broadcast(
                {
                    "type": "companion_status",
                    "state": "success" if tool_records else "idle",
                    "message": self._compact_bubble_summary(final_text),
                }
            )
            if speak_reply and not streamed_speech and self.tts_callback and final_text.strip():
                try:
                    voice_cfg = self.db.get_settings().voice
                    user_lang = normalize_multilingual_command(text)["language"]
                    if getattr(voice_cfg, "summarize_long_speech", True):
                        spoken = await self._summarize_for_speech(
                            user_text=text,
                            reply_text=final_text,
                            user_lang=user_lang,
                            tool_records=tool_records,
                        )
                    else:
                        spoken = self._speech_friendly_text(final_text)
                    if spoken:
                        await self._invoke_tts_callback(spoken, lang_hint=user_lang)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # Speech synthesis/summarization must never overwrite a completed reply
                    pass
            return saved or assistant_msg
        except asyncio.CancelledError:
            cancelled_text = "Request cancelled."
            saved = self.db.update_message(assistant_msg["id"], content=cancelled_text)
            await self.broadcast({"type": "chat_stream_done", "conversation_id": conversation_id, "message": saved})
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Cancelled."})
            return saved or assistant_msg
        except Exception as exc:
            err_detail = str(exc).strip() or type(exc).__name__
            err_text = f"I ran into an error while processing that request: {err_detail}"
            saved = self.db.update_message(assistant_msg["id"], content=err_text)
            await self.broadcast({"type": "chat_stream_done", "conversation_id": conversation_id, "message": saved})
            await self.broadcast({"type": "companion_status", "state": "error", "message": "Something went wrong."})
            return saved or assistant_msg
        except BaseException as exc:
            err_detail = str(exc).strip() or type(exc).__name__
            err_text = f"Interrupted ({err_detail}). Ready for your next command."
            saved = self.db.update_message(assistant_msg["id"], content=err_text)
            await self.broadcast({"type": "chat_stream_done", "conversation_id": conversation_id, "message": saved})
            await self.broadcast({"type": "companion_status", "state": "error", "message": "Command interrupted."})
            raise
        finally:
            if current_task:
                run_set = self._active_runs.get(conversation_id)
                if run_set is not None:
                    run_set.discard(current_task)
                    if not run_set:
                        self._active_runs.pop(conversation_id, None)
                        self.security.clear_task_auto_approve(conversation_id)
            else:
                self.security.clear_task_auto_approve(conversation_id)

    async def _run_agent_turn(
        self,
        *,
        conversation_id: str,
        user_msg_id: str | None = None,
        assistant_msg_id: str,
        project_id: str | None,
        user_text: str,
        attachments: list[dict[str, Any]],
        speak_reply: bool = False,
        speech_epoch: int | None = None,
        voice_mode: bool = False,
    ) -> tuple[str, list[dict[str, Any]], bool]:
        settings = self.db.get_settings()
        url, model, api_key = self._resolve_provider_endpoint(settings)
        has_llm_key = bool(api_key or settings.ai.provider == "Ollama")

        # Multilingual NLU preprocessing (Gujarati, Hindi, Gujlish, Hinglish -> canonical multi-step intent)
        norm_info = normalize_multilingual_command(user_text)
        user_lang = norm_info["language"]
        norm_cmd = norm_info["normalized"] or user_text
        url, model, api_key, active_prov = self._prefer_fluent_indic_endpoint(settings, user_lang, url, model, api_key)
        has_llm_key = has_llm_key or bool(api_key)
        if norm_info["is_greeting"]:
            greet_reply = localized_greeting_reply(user_lang)
            await self._emit_stream_delta(conversation_id, assistant_msg_id, greet_reply)
            return greet_reply, [], False

        # Fast deterministic routing for single actions OR instant parallel sub-workers for multi-task orders
        fast = await self._try_local_fast_path(
            norm_cmd,
            conversation_id=conversation_id,
            project_id=project_id,
            has_llm_key=has_llm_key,
            user_lang=user_lang,
        )
        if fast is None and norm_cmd != user_text:
            fast = await self._try_local_fast_path(
                user_text,
                conversation_id=conversation_id,
                project_id=project_id,
                has_llm_key=has_llm_key,
                user_lang=user_lang,
            )
        if fast is not None:
            reply, tool_records = fast
            self._auto_learn_from_tools(tool_records, user_text=user_text)
            reply = self._enforce_truthful_reply(reply, tool_records)
            await self._emit_stream_delta(conversation_id, assistant_msg_id, reply)
            return reply, tool_records, False

        sub_specs = decompose_multi_task_command(norm_cmd)
        if not sub_specs and norm_cmd != user_text:
            sub_specs = decompose_multi_task_command(user_text)
        if len(sub_specs) >= 2:
            sw_res = await self.dispatch_subworkers_tool(
                sub_specs,
                conversation_id=conversation_id,
                project_id=project_id,
            )
            sw_recs = sw_res.get("tool_records") or []
            raw_sw_msg = str(sw_res.get("message") or "Completed parallel tasks.")
            reply = f"બધા કામ એકસાથે પૂર્ણ થઈ ગયા છે:\n{raw_sw_msg}" if (user_lang == "gu" and sw_res.get("ok")) else raw_sw_msg
            await self._emit_stream_delta(conversation_id, assistant_msg_id, reply)
            return reply, sw_recs, False

        if not has_llm_key:
            if user_lang == "gu":
                msg = (
                    f"**{settings.ai.provider}** માટે હજુ સુધી API કી સેટ કરેલી નથી. "
                    "**Settings -> AI & Models** માં જઈને કી ઉમેરો, અથવા તમે હમણાં જ આ લોકલ ગુજરાતી આદેશો આપી શકો છો: "
                    "`ક્રોમ ખોલો`, `નોટપેડ બંધ કરો`, `સ્ક્રીનશોટ લો`, `વોલ્યુમ વધારી દે`, `ડાઉનલોડ્સ ફોલ્ડર ખોલી દે`, `બેટરી ચેક કરો`, `યાદ રાખ કે ...`."
                )
            elif user_lang == "gujlish":
                msg = (
                    f"**{settings.ai.provider}** mate API key set nathi. "
                    "**Settings -> AI & Models** ma key add karo, athva aa local commands vapro: "
                    "`chrome kholi de`, `notepad bandh kar`, `screenshot le`, `volume vadhar`, `downloads folder khol`."
                )
            else:
                msg = (
                    "No API key is configured for "
                    f"**{settings.ai.provider}** yet. Open **Settings -> AI & Models** to add a key, "
                    "or ask me local Windows commands like `open Notepad`, `close Chrome`, `snap VS Code left`, "
                    "`take a screenshot`, `open folder Downloads`, or `copy <source> to <destination>`."
                )
            await self._emit_stream_delta(conversation_id, assistant_msg_id, msg)
            return msg, [], False

        messages_payload = self._build_llm_messages(
            conversation_id,
            project_id,
            model,
            attachments,
            user_msg_id=user_msg_id,
            exclude_message_id=assistant_msg_id,
            fallback_user_text=user_text,
            voice_mode=voice_mode,
        )
        gu_intent_preds = (
            self.trainer.predict_gujarati_intent(user_text, top_k=3)
            if user_lang in ("gu", "gujlish") and user_text.strip()
            else []
        )
        pred_hints = " ".join(
            p["tool_name"].replace("_", " ")
            for p in gu_intent_preds
            if p.get("confidence", 0.0) >= 0.30
        )
        pruned_tools = select_tools_for_query(f"{user_text} {norm_cmd} {pred_hints}".strip(), include_subworkers=True)
        pruned_names = {t["function"]["name"] for t in pruned_tools}
        extra_pred_names = {
            p["tool_name"]
            for p in gu_intent_preds
            if p.get("confidence", 0.0) >= 0.30 and p["tool_name"] not in pruned_names
        }
        if extra_pred_names:
            pruned_tools = [
                *pruned_tools,
                *[t for t in OPENAI_TOOLS_SCHEMA if t["function"]["name"] in extra_pred_names],
            ]
        tool_records: list[dict[str, Any]] = []
        accumulated_text = ""
        did_stream_tts = False
        tried_providers: set[str] = {active_prov}
        repeat_fail_counts: dict[str, int] = {}
        exact_call_counts: dict[str, int] = {}
        step_temp = min(float(settings.ai.temperature), 0.22) if ("nemotron" in model.lower() or "thinking" in model.lower()) else float(settings.ai.temperature)

        for _step in range(10):
            if self.security.emergency_stop_event.is_set():
                raise asyncio.CancelledError()

            try:
                can_stream_tts = bool(
                    speak_reply
                    and self.tts_enqueue is not None
                    and not tool_records
                    and (voice_mode or not getattr(settings.voice, "summarize_long_speech", True))
                )
                content_chunk, tool_calls, step_streamed_tts = await self._call_llm_streaming(
                    url=url,
                    model=model,
                    api_key=api_key,
                    temperature=step_temp,
                    messages=messages_payload,
                    conversation_id=conversation_id,
                    assistant_msg_id=assistant_msg_id,
                    prefix_text=accumulated_text,
                    speak_epoch=speech_epoch if can_stream_tts else None,
                    allow_tools=True,
                    tools_schema=pruned_tools,
                    max_stream_spoken_chars=220 if getattr(settings.voice, "summarize_long_speech", True) else 600,
                )
            except (RuntimeError, httpx.HTTPError) as exc:
                err_s = str(exc).lower()
                is_transient = isinstance(exc, httpx.HTTPError) or any(
                    f"http {code}" in err_s for code in (429, 500, 502, 503, 529)
                )
                fallback = self._pick_fallback_endpoint(settings, tried_providers) if (is_transient and not accumulated_text) else None
                if fallback is None:
                    raise
                url, model, api_key, fb_prov = fallback
                tried_providers.add(fb_prov)
                can_stream_tts = bool(
                    speak_reply
                    and self.tts_enqueue is not None
                    and not tool_records
                    and (voice_mode or not getattr(settings.voice, "summarize_long_speech", True))
                )
                content_chunk, tool_calls, step_streamed_tts = await self._call_llm_streaming(
                    url=url,
                    model=model,
                    api_key=api_key,
                    temperature=step_temp,
                    messages=messages_payload,
                    conversation_id=conversation_id,
                    assistant_msg_id=assistant_msg_id,
                    prefix_text=accumulated_text,
                    speak_epoch=speech_epoch if can_stream_tts else None,
                    allow_tools=True,
                    tools_schema=pruned_tools,
                    max_stream_spoken_chars=220 if getattr(settings.voice, "summarize_long_speech", True) else 600,
                )
            did_stream_tts = did_stream_tts or step_streamed_tts

            cleaned_chunk = _strip_think_blocks(content_chunk)
            if not tool_calls and cleaned_chunk:
                cleaned_chunk, recovered_calls = _extract_text_tool_calls(cleaned_chunk)
                if recovered_calls:
                    tool_calls = recovered_calls

            if cleaned_chunk:
                accumulated_text = (accumulated_text + ("\n\n" if accumulated_text else "") + cleaned_chunk).strip()

            if not tool_calls:
                if not accumulated_text and not tool_records and content_chunk.strip():
                    accumulated_text = re.sub(r"</?think>", "", content_chunk, flags=re.IGNORECASE).strip()
                self._auto_learn_from_tools(tool_records, user_text=user_text)
                final_txt = self._enforce_truthful_reply(
                    accumulated_text or self._fallback_tool_summary(tool_records) or "Done.",
                    tool_records,
                )
                return final_txt, tool_calls_or_empty(tool_records), did_stream_tts

            messages_payload.append(
                {
                    "role": "assistant",
                    "content": cleaned_chunk or None,
                    "tool_calls": tool_calls,
                }
            )

            # Track multi-tool batches visually when none of the individual tools creates its own TaskCard
            self_tracking_tools = {
                "copy_path",
                "move_path",
                "send_discord_dm",
                "send_app_message",
                "run_ui_sequence",
                "ask_chatgpt",
                "prepare_and_send_to_antigravity",
                "schedule_timer",
            }
            batch_task_id: str | None = None
            if len(tool_calls) > 1 and not any(tc["function"]["name"] in self_tracking_tools for tc in tool_calls):
                labels = [tc["function"]["name"].replace("_", " ").capitalize() for tc in tool_calls]
                batch_task = await self.tasks.create_task(
                    f"Multi-action workflow ({len(tool_calls)} tasks)",
                    labels,
                    conversation_id=conversation_id,
                    bubble_message=f"Running {len(tool_calls)} actions...",
                )
                batch_task_id = batch_task["id"]

            async def _run_one_tool(idx: int, tc: dict[str, Any]) -> dict[str, Any]:
                fn_name = tc["function"]["name"]
                parsed_args = _parse_tool_args(tc["function"].get("arguments"))

                await self.broadcast(
                    {
                        "type": "companion_status",
                        "state": "executing",
                        "message": self._witty_bubble("working", fn_name),
                    }
                )
                await self.broadcast(
                    {
                        "type": "tool_call_started",
                        "conversation_id": conversation_id,
                        "message_id": assistant_msg_id,
                        "tool_name": fn_name,
                        "arguments": parsed_args,
                    }
                )

                result, attempts = await execute_with_retry(
                    lambda: self.tools.execute(
                        fn_name,
                        parsed_args,
                        conversation_id=conversation_id,
                        project_id=project_id,
                    ),
                    fn_name,
                )
                if attempts > 1:
                    await self.broadcast(
                        {
                            "type": "tool_call_retried",
                            "conversation_id": conversation_id,
                            "message_id": assistant_msg_id,
                            "tool_name": fn_name,
                            "attempts": attempts,
                        }
                    )
                record = {
                    "id": tc.get("id"),
                    "name": fn_name,
                    "arguments": parsed_args,
                    "result": result,
                    "attempts": attempts,
                }
                if batch_task_id:
                    try:
                        status_step = "done" if result.get("ok", True) is not False else "failed"
                        await self.tasks.update_step(
                            batch_task_id,
                            idx,
                            status_step,
                            detail=str(result.get("message") or result.get("error") or "")[:90],
                        )
                    except Exception:
                        pass
                await self.broadcast(
                    {
                        "type": "tool_call_finished",
                        "conversation_id": conversation_id,
                        "message_id": assistant_msg_id,
                        "record": record,
                    }
                )
                return record

            if len(tool_calls) > 1:
                batch_records = await asyncio.gather(*[_run_one_tool(i, tc) for i, tc in enumerate(tool_calls)])
            else:
                batch_records = [await _run_one_tool(0, tool_calls[0])]

            if batch_task_id:
                report = verify_tool_results(batch_records)
                await self.tasks.begin_verification(batch_task_id, detail=report.detail())
                if report.verified == 0:
                    await self.tasks.fail_task(
                        batch_task_id,
                        f"No action could be verified ({report.detail()}).",
                    )
                elif report.failed or report.unverified:
                    await self.tasks.mark_blocked(
                        batch_task_id,
                        f"{report.detail()}. Some actions need a retry or your input.",
                    )
                else:
                    await self.tasks.complete_task(
                        batch_task_id,
                        f"Verified {report.verified}/{report.total} actions.",
                        bubble_message=f"Completed and verified {report.verified}/{report.total} tasks.",
                    )

            circuit_break_msg = ""
            for tc, record in zip(tool_calls, batch_records):
                tool_records.append(record)
                messages_payload.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id") or record["name"],
                        "content": json.dumps(record["result"], default=str)[:8000],
                    }
                )
                fn_n = str(record.get("name") or "")
                res_obj = record.get("result") or {}
                sig = f"{fn_n}:{json.dumps(record.get('arguments') or {}, sort_keys=True, default=str)}"
                exact_call_counts[sig] = exact_call_counts.get(sig, 0) + 1
                if exact_call_counts[sig] >= 3:
                    circuit_break_msg = str(res_obj.get("error") or res_obj.get("message") or f"Stopped repeated calls to {fn_n}.")
                    break
                if res_obj.get("ok") is False and fn_n in ("send_app_message", "send_discord_dm", "click_ui_element", "prepare_and_send_to_antigravity"):
                    fam_key = "comms" if fn_n in ("send_app_message", "send_discord_dm") else fn_n
                    repeat_fail_counts[fam_key] = repeat_fail_counts.get(fam_key, 0) + 1
                    if repeat_fail_counts[fam_key] >= 2:
                        circuit_break_msg = str(res_obj.get("error") or f"Stopped after repeated failure in {fn_n}.")
                        vis_sample = res_obj.get("visible_text_sample") or []
                        if vis_sample:
                            circuit_break_msg += f" Visible options: {', '.join(str(v) for v in vis_sample[:5])}."
                        break
            if circuit_break_msg:
                self._auto_learn_from_tools(tool_records)
                await self._emit_stream_delta(conversation_id, assistant_msg_id, circuit_break_msg)
                return circuit_break_msg, tool_records, did_stream_tts

        # Final tool-free summary turn if all steps ended on tool calls
        defer_tts_for_summary = bool(tool_records and getattr(settings.voice, "summarize_long_speech", True))
        final_chunk, _, final_tts = await self._call_llm_streaming(
            url=url,
            model=model,
            api_key=api_key,
            temperature=step_temp,
            messages=messages_payload,
            conversation_id=conversation_id,
            assistant_msg_id=assistant_msg_id,
            prefix_text=accumulated_text,
            speak_epoch=speech_epoch if (speak_reply and self.tts_enqueue is not None and not defer_tts_for_summary) else None,
            allow_tools=False,
        )
        did_stream_tts = did_stream_tts or final_tts
        cleaned_final = _strip_think_blocks(final_chunk)
        if cleaned_final:
            accumulated_text = (accumulated_text + ("\n\n" if accumulated_text else "") + cleaned_final).strip()

        self._auto_learn_from_tools(tool_records)
        final_txt = self._enforce_truthful_reply(
            accumulated_text or self._fallback_tool_summary(tool_records) or "Completed tool actions.",
            tool_records,
        )
        return final_txt, tool_records, did_stream_tts

    @staticmethod
    def _fallback_tool_summary(tool_records: list[dict[str, Any]]) -> str:
        if not tool_records:
            return ""
        last_res = tool_records[-1].get("result") or {}
        return str(last_res.get("message") or last_res.get("error") or "")

    def _build_llm_messages(
        self,
        conversation_id: str,
        project_id: str | None,
        model: str,
        latest_attachments: list[dict[str, Any]],
        *,
        user_msg_id: str | None = None,
        exclude_message_id: str | None = None,
        fallback_user_text: str = "",
        voice_mode: bool = False,
    ) -> list[dict[str, Any]]:
        memory_ctx = self.memory.build_context_block(project_id=project_id)
        project_info = self.db.get_project(project_id) if project_id else None
        supports_vision = any(hint in model.lower() for hint in VISION_MODEL_HINTS)

        system_prompt = (
            "You are KAI (JARVIS-class Windows AI Companion & Autonomous Operator) — sharp, composed, deeply perceptive, and decisive.\n"
            "You control Windows natively through real tools: open/close/manage/tile any app, folder, or URL; list installed/running apps; "
            "capture screenshots, read UI across Win32/Electron/UWP/WebView2 + Windows OCR, visually inspect screens with analyze_screen_with_vision; "
            "click/right-click/double-click/drag/scroll/type/hotkey or execute multi-step run_ui_sequence flows; "
            "message contacts reliably across Discord, WhatsApp, Telegram, Slack, and Microsoft Teams (send_app_message / send_discord_dm); "
            "ask ChatGPT Desktop and capture its answer; control volume/media and clipboard; check CPU/RAM/disk/battery telemetry; "
            "search the web or fetch pages; read/grep/edit/write/copy/move/rename/inspect code and files; "
            "persistently remember/forget facts; manage background timers and tasks; and drive project-specific Google Antigravity chats.\n"
            "PRINCIPLES OF INTELLIGENCE & SPEED:\n"
            "1. Tolerate typos, phonetic speech slips, slang, and terse phrasing effortlessly (e.g., 'discrd'/'unsderstanding'/'need aura'/'jarvus') by mapping them to the user's real apps, projects, contacts, and open windows.\n"
            "2. Infer implicit targets ('it', 'that', 'this screen', 'him') from Recent Targets, Live Open Windows, and conversation history before asking clarifying questions — only ask if genuinely ambiguous.\n"
            "3. NEVER claim an action succeeded unless its tool returned ok=true. Never echo '[Tools used]' tags or guess random contact spellings if a contact search failed — stop and report the exact mismatch.\n"
            "4. Run independent actions in parallel via dispatch_subworkers or concurrent tool calls. Use research_web for live online searches (without opening tabs unless asked), find_tasks to search tasks/history, and run_workflow for built-in multi-step pipelines.\n"
            "5. Apps/websites/folders use launch_application or open_folder. For WhatsApp/Discord/Telegram/Slack/Teams messages (e.g. 'open whatsapp and message mom hi'), call send_app_message or send_discord_dm DIRECTLY in one call — it automatically opens, focuses, selects the contact, and verifies delivery!\n"
            "6. If the user only says a greeting ('Hey KAI', 'Hello'), reply briefly without invoking messaging or app tools.\n"
            "7. For ChatGPT -> Antigravity workflows (e.g. 'open chatgpt, create prompt, wait/copy it, launch Antigravity, select project X and send'):\n"
            "   a) First inspect project X (inspect_project / read_text_file / grep_files) when generating a project-grounded prompt.\n"
            "   b) Call ask_chatgpt(prompt=...) — it automatically waits until ChatGPT finishes generating and copies the complete response.\n"
            "   c) If the user asks to paste 'the copied prompt' without generating a new one first, call get_clipboard() to read it.\n"
            "   d) Pass the full captured/copied prompt to prepare_and_send_to_antigravity(goal=<copied_prompt>, project=<X>, use_exact_prompt=true, submit=true when requested) — it launches/focuses Antigravity, selects project <X>, accesses the chat input, and submits.\n"
            "8. For general desktop UI control, call read_screen (or analyze_screen_with_vision when icons/canvases lack accessibility labels) first; prefer run_ui_sequence for multi-click/type steps.\n"
            "9. Answer crisply like JARVIS: zero fluff, lead directly with outcome or direct insight, and proactively offer only high-value next steps.\n"
        )
        if voice_mode:
            system_prompt += (
                "10. REAL-TIME VOICE MODE: reply in 1-2 crisp, natural spoken sentences (no tables, raw URLs, or verbose code blocks). "
                "Interpret minor speech-to-text slips against known apps, contacts, and projects automatically.\n"
            )
        if project_info:
            system_prompt += f"\nActive project context: {project_info['name']} at {project_info['root_path']}\n"
        if memory_ctx:
            system_prompt += f"\n{memory_ctx}\n"

        # Fetch the LATEST 14 messages in chronological order to keep reasoning crisp and fast
        history = self.db.list_messages(conversation_id, limit=14)
        recent_ctx = self._infer_recent_context(history)
        ctx_parts = [f"{k}={v!r}" for k, v in recent_ctx.items() if v]
        live_windows = self._get_live_desktop_hint()
        nlu_hints = self._build_nlu_hints(fallback_user_text)
        norm_ctx = normalize_multilingual_command(fallback_user_text)
        u_lang = norm_ctx["language"]
        similar_exs = self.trainer.retrieve_similar(f"{fallback_user_text} {norm_ctx['normalized']}", top_k=4) if fallback_user_text.strip() else []
        gu_intent_preds = (
            self.trainer.predict_gujarati_intent(fallback_user_text, top_k=2)
            if u_lang in ("gu", "gujlish") and fallback_user_text.strip()
            else []
        )
        if ctx_parts or live_windows or nlu_hints:
            system_prompt += "\n[Live Situational Context]\n"
            if ctx_parts:
                system_prompt += "Recent targets: " + ", ".join(ctx_parts) + "\n"
            if live_windows:
                system_prompt += "Visible open windows: " + live_windows + "\n"
            if nlu_hints:
                system_prompt += "Likely typo/phonetic resolutions: " + nlu_hints + "\n"
        correction_hint = build_correction_hint(fallback_user_text, history)
        if correction_hint:
            system_prompt += f"\n{correction_hint}\n"
        if u_lang != "en" or similar_exs:
            system_prompt += "\n[Multilingual Understanding & Trained Few-Shot Context]\n"
            if u_lang != "en":
                lang_labels = {
                    "gu": "Gujarati (ગુજરાતી) — ALWAYS reply in pure, natural Gujarati script with ZERO Devanagari mixing",
                    "hi": "Hindi (हिन्दी) — reply naturally in clean Hindi unless user asks otherwise",
                    "gujlish": "Gujlish (Gujarati-English mix) — understand Gujarati grammar/idioms & reply crisply",
                    "hinglish": "Hinglish (Hindi-English mix) — understand Hindi grammar/idioms & reply crisply",
                }
                clarify_lang = "natural Gujarati" if u_lang in ("gu", "gujlish") else "the user's language"
                system_prompt += (
                    f"Detected language: {lang_labels.get(u_lang, u_lang)}. "
                    "Keep tool arguments exact (English app names like Chrome, WhatsApp, Discord, VS Code, ChatGPT, Antigravity). "
                    f"If spoken Gujarati/Hindi voice text looks phonetically unclear, ONLY act on clear intent; NEVER invent unmentioned project names or fake contacts — ask 1 short clarifying question in {clarify_lang}.\n"
                )
            if norm_ctx["normalized"] and norm_ctx["normalized"].lower() != fallback_user_text.strip().lower():
                system_prompt += f"Normalized desktop intent: {norm_ctx['normalized']}\n"
            dict_glosses = self.lexicon.extract_text_glosses(fallback_user_text, max_words=6) if u_lang != "en" else {}
            if dict_glosses:
                gloss_txt = ", ".join(f"{k}={v}" for k, v in dict_glosses.items())
                system_prompt += f"Dictionary glosses: {gloss_txt}\n"
            if similar_exs:
                ex_lines = "; ".join(
                    f"'{e['utterance']}' -> {e['tool_name']}({json.dumps(e.get('arguments') or {}, ensure_ascii=False)})"
                    for e in similar_exs[:4]
                )
                system_prompt += f"Trained Indic examples: {ex_lines}\n"
            if gu_intent_preds and gu_intent_preds[0]["confidence"] >= 0.30:
                top_pred = gu_intent_preds[0]
                system_prompt += (
                    f"Gujarati intent classifier suggestion: {top_pred['tool_name']} "
                    f"(confidence={top_pred['confidence']:.2f})\n"
                )
        filtered = [m for m in history if m["id"] != exclude_message_id and m["role"] in ("user", "assistant")]

        payload: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        saw_current_user = False

        for idx, msg in enumerate(filtered):
            is_latest_user = (user_msg_id and msg["id"] == user_msg_id) or (
                not user_msg_id and idx == len(filtered) - 1 and msg["role"] == "user"
            )
            if is_latest_user:
                saw_current_user = True

            text = (msg["content"] or "").strip()
            if msg["role"] == "assistant":
                text = _strip_think_blocks(text)
                if len(text) > 1600 and idx < len(filtered) - 2:
                    text = text[:1600] + "\n... [truncated]"
                # Compact prior verification note (formatted cleanly so small models never echo tool tags)
                if idx >= len(filtered) - 4 and msg.get("tool_calls"):
                    summaries = []
                    for tc in msg["tool_calls"][:3]:
                        res = tc.get("result") or {}
                        args_s = ", ".join(f"{k}={v!r}" for k, v in (tc.get("arguments") or {}).items())
                        extra = res.get("window") or res.get("matched_name") or res.get("target") or ""
                        summaries.append(
                            f"{tc.get('name')}({args_s})->ok={res.get('ok')}" + (f" [{extra}]" if extra else "")
                        )
                    if summaries:
                        text = (text + "\n[Prior tool verification: " + "; ".join(summaries) + "]").strip()

            msg_attachments = msg.get("attachments") or (latest_attachments if is_latest_user else [])
            text_extras: list[str] = []
            image_parts: list[dict[str, Any]] = []
            for att in msg_attachments:
                apath = att.get("path", "")
                kind = att.get("kind", "file")
                if kind == "image" and apath and Path(apath).exists():
                    if supports_vision:
                        b64 = base64.b64encode(Path(apath).read_bytes()).decode("ascii")
                        mime = att.get("mime", "image/png")
                        image_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                    else:
                        text_extras.append(f"[Attached image: {att.get('name', apath)} stored at {apath}]")
                elif apath and Path(apath).exists():
                    try:
                        snippet = Path(apath).read_text(encoding="utf-8", errors="replace")[:4000]
                        text_extras.append(f"\n--- Attached file: {att.get('name', apath)} ---\n{snippet}")
                    except OSError:
                        text_extras.append(f"[Attached file: {apath}]")

            full_text = (text + ("\n" + "\n".join(text_extras) if text_extras else "")).strip()
            if not full_text and not image_parts:
                continue

            if image_parts and msg["role"] == "user":
                if len(payload) > 1 and payload[-1]["role"] == "user":
                    payload.append({"role": "assistant", "content": "Understood."})
                payload.append({"role": "user", "content": [{"type": "text", "text": full_text}, *image_parts]})
            else:
                if len(payload) > 1 and payload[-1]["role"] == msg["role"] and isinstance(payload[-1].get("content"), str):
                    payload[-1]["content"] = payload[-1]["content"] + "\n" + full_text
                else:
                    payload.append({"role": msg["role"], "content": full_text})

        if not saw_current_user and fallback_user_text.strip():
            if len(payload) > 1 and payload[-1]["role"] == "user" and isinstance(payload[-1].get("content"), str):
                payload[-1]["content"] = payload[-1]["content"] + "\n" + fallback_user_text.strip()
            else:
                payload.append({"role": "user", "content": fallback_user_text.strip()})

        return payload

    async def _call_llm_streaming(
        self,
        *,
        url: str,
        model: str,
        api_key: str,
        temperature: float,
        messages: list[dict[str, Any]],
        conversation_id: str,
        assistant_msg_id: str,
        prefix_text: str,
        speak_epoch: int | None = None,
        allow_tools: bool = True,
        tools_schema: list[dict[str, Any]] | None = None,
        max_stream_spoken_chars: int = 600,
    ) -> tuple[str, list[dict[str, Any]], bool]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in url:
            headers["HTTP-Referer"] = "https://kai.desktop"
            headers["X-Title"] = "KAI Desktop"

        attempts: list[tuple[bool, float, bool]] = [(True, temperature, True)] if allow_tools else [(False, temperature, True)]
        retried_tool_gen = False
        retried_transient = False

        idx_attempt = 0
        while idx_attempt < len(attempts):
            include_tools, temp, allow_reasoning_hint = attempts[idx_attempt]
            idx_attempt += 1

            body: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": temp,
                "stream": True,
            }
            if "anthropic.com" in url:
                body["max_tokens"] = 4096
            if allow_reasoning_hint and "api.groq.com" in url and "gpt-oss" in model.lower():
                body["reasoning_effort"] = "low"
            if include_tools:
                body["tools"] = tools_schema if tools_schema is not None else OPENAI_TOOLS_SCHEMA
                body["tool_choice"] = "auto"

            content_parts: list[str] = []
            tool_acc: dict[int, dict[str, Any]] = {}
            speech_buf = ""
            in_think = False
            did_stream_tts = False
            streamed_chars = 0
            last_emitted = None

            async with self._stream_post(url, headers, body) as resp:
                if resp.status_code >= 400:
                    err_body = (await resp.aread()).decode("utf-8", errors="replace")
                    low_err = err_body.lower()

                    if allow_reasoning_hint and "reasoning_effort" in body and resp.status_code in (400, 422) and "reasoning" in low_err:
                        attempts.insert(idx_attempt, (include_tools, temp, False))
                        continue

                    # Transient rate-limit / server busy retry once
                    if not retried_transient and resp.status_code in (429, 502, 503):
                        retried_transient = True
                        wait_sec = 1.6
                        m_wait = re.search(r"try again in\s+(\d+(?:\.\d+)?)\s*s", low_err)
                        if m_wait:
                            wait_sec = min(4.0, max(0.8, float(m_wait.group(1)) + 0.2))
                        await asyncio.sleep(wait_sec)
                        attempts.insert(idx_attempt, (include_tools, temp, allow_reasoning_hint))
                        continue

                    # Groq tool_use_failed formatting glitch -> retry once with tools at low temp
                    if include_tools and not retried_tool_gen and "tool_use_failed" in low_err:
                        retried_tool_gen = True
                        attempts.insert(idx_attempt, (True, min(temp, 0.1), allow_reasoning_hint))
                        continue

                    # Model genuinely does not support tool calling -> fallback without tools
                    if include_tools and resp.status_code in (400, 404, 422) and any(
                        k in low_err for k in ("tool", "function", "support")
                    ):
                        if not any(not t[0] for t in attempts[idx_attempt:]):
                            attempts.append((False, temp, allow_reasoning_hint))
                        continue

                    raise RuntimeError(f"Provider HTTP {resp.status_code}: {err_body[:400]}")

                async for line in resp.aiter_lines():
                    if self.security.emergency_stop_event.is_set():
                        raise asyncio.CancelledError()
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        piece = str(delta["content"])
                        content_parts.append(piece)
                        visible_piece = _strip_think_blocks("".join(content_parts), allow_unclosed=True)
                        visible_full = (prefix_text + ("\n\n" if prefix_text and visible_piece else "") + visible_piece).strip()
                        if visible_full and visible_full != last_emitted:
                            last_emitted = visible_full
                            await self._emit_stream_delta(conversation_id, assistant_msg_id, visible_full)

                        # Instant sentence-by-sentence TTS queue (fast 6-char onset for JARVIS snappiness)
                        if speak_epoch is not None and self.tts_enqueue is not None and not tool_acc:
                            speech_buf += piece
                            if "<think>" in speech_buf:
                                in_think = True
                            if in_think:
                                if "</think>" in speech_buf:
                                    speech_buf = speech_buf.split("</think>", 1)[1]
                                    in_think = False
                            else:
                                while True:
                                    min_len = 18 if did_stream_tts else 4
                                    m = re.search(rf"(.{{{min_len},}}?(?:[.!?](?:\s|$)|\n))", speech_buf)
                                    if not m:
                                        break
                                    sentence = self._speech_friendly_text(m.group(1))
                                    speech_buf = speech_buf[m.end() :]
                                    if sentence and streamed_chars < max_stream_spoken_chars:
                                        self.tts_enqueue(sentence, speak_epoch)
                                        did_stream_tts = True
                                        streamed_chars += len(sentence) + 1

                    for tc_delta in delta.get("tool_calls") or []:
                        idx = int(tc_delta.get("index") or 0)
                        entry = tool_acc.setdefault(
                            idx,
                            {"id": tc_delta.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                        )
                        if tc_delta.get("id"):
                            entry["id"] = tc_delta["id"]
                        fn = tc_delta.get("function") or {}
                        if fn.get("name"):
                            chunk_name = str(fn["name"])
                            if not (entry["function"]["name"] == chunk_name and chunk_name in TOOL_NAMES):
                                entry["function"]["name"] += chunk_name
                        if fn.get("arguments"):
                            entry["function"]["arguments"] += str(fn["arguments"])

            tool_calls = [tool_acc[k] for k in sorted(tool_acc.keys())]
            if not tool_calls and speak_epoch is not None and self.tts_enqueue is not None and speech_buf.strip() and not in_think and streamed_chars < max_stream_spoken_chars:
                tail = self._speech_friendly_text(speech_buf)
                if tail:
                    self.tts_enqueue(tail, speak_epoch)
                    did_stream_tts = True
            return "".join(content_parts), tool_calls, did_stream_tts

        return "", [], False

    async def _emit_stream_delta(self, conversation_id: str, message_id: str, full_content_so_far: str) -> None:
        await self.broadcast(
            {
                "type": "chat_stream_delta",
                "conversation_id": conversation_id,
                "message_id": message_id,
                "content": full_content_so_far,
            }
        )

    @staticmethod
    def _strip_conversational_wrappers(raw: str) -> str:
        text = raw.strip()
        text = re.sub(r"^(?:hey|hi|hello|yo|ok|okay)?[\s,]*(?:kai|jarvis|jarvus)[,:\s]+", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"^(?:please\s+)?(?:can you|could you|would you|will you|kindly)\s+", "", text, flags=re.IGNORECASE).strip()
        return text.rstrip(".!?").strip()

    async def _try_local_fast_path(
        self,
        text: str,
        *,
        conversation_id: str,
        project_id: str | None,
        has_llm_key: bool = True,
        user_lang: str = "en",
    ) -> tuple[str, list[dict[str, Any]]] | None:
        cmd = self._strip_conversational_wrappers(text) or text.strip()
        low = cmd.lower().rstrip(".!?")
        is_gu = user_lang == "gu"

        if low in ("hey", "hello", "hi", "yo", "hey kai", "hello kai", "hi kai", "hey jarvis", "let's go", "lets go", "are you there"):
            return (localized_greeting_reply("gu") if is_gu else "Ready. Give me an order or multiple tasks at once."), []

        if low in ("help", "what can you do", "list workflows", "show workflows", "what workflows do you have"):
            if is_gu:
                return (
                    "તૈયાર છું! હું **KAI** (ફ્લેશ + મલ્ટી-વર્કર એન્જિન) છું:\n"
                    "- **સમાંતર સબ-વર્કર્સ**: એકસાથે ૨-૫ કામ આપો (`ક્રોમ ખોલ, બેટરી ચેક કર, અને ઓનલાઇન પાઈથન શોધ`)\n"
                    "- **એપ કંટ્રોલ અને મેસેજિંગ**: વિન્ડોઝ એપ્સ ખોલો/બંધ કરો/ગોઠવો; **WhatsApp, Discord, Telegram, Slack, Teams** પર મેસેજ મોકલો\n"
                    "- **વેબ રિસર્ચ, મેમરી અને કોડ**: ઓનલાઇન રિસર્ચ, `યાદ રાખ કે...`, `ડાઉનલોડ્સ ફોલ્ડર ખોલો`, **ChatGPT -> Antigravity** વર્કફ્લો",
                    [],
                )
            return (
                "At your service. I'm **KAI** (Flash + Multi-Worker Engine):\n"
                "- **Parallel Sub-Workers**: Give me 2-5 tasks in one sentence and I split & run them concurrently (`open Chrome, research FastAPI, and check CPU`)\n"
                "- **App Control & Messaging**: Launch/close/snap/tile any Windows app; verified DMs on **Discord, WhatsApp, Telegram, Slack, Teams**\n"
                "- **Live Web Research & Code**: `research_web` online synthesis, `inspect_project`, `grep_files`, `edit_file`, **ChatGPT -> Antigravity** pipeline\n"
                "- **Task Search & Workflows**: Search past/active tasks (`find tasks`) or run built-in workflows (`system_health_audit`, `project_deep_scan`, `research_brief`, `workspace_setup`, `chatgpt_to_antigravity`, `cleanup_tasks`)",
                [],
            )

        if low in ("system health audit", "run system health audit", "run health audit", "morning briefing"):
            res = await self.tools.execute("run_workflow", {"workflow_name": "system_health_audit"}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-wf-health", "name": "run_workflow", "arguments": {"workflow_name": "system_health_audit"}, "result": res}
            if is_gu and res.get("ok"):
                return f"સિસ્ટમ હેલ્થ ઓડિટ પૂર્ણ થયું: {res.get('message') or 'બધું બરાબર છે.'}", [rec]
            return str(res.get("message") or res.get("error") or "Health audit completed."), [rec]

        m_find_tasks = re.match(r"^(?:find|search)\s+(?:failed\s+|running\s+|completed\s+|all\s+)?tasks?(?:\s+(?:about|for|matching|named)\s+(.+))?$", low)
        if m_find_tasks:
            st = "failed" if "failed" in low else ("in_progress" if "running" in low else ("completed" if "completed" in low else "all"))
            q = (m_find_tasks.group(1) or "").strip()
            args = {"query": q, "status": st}
            res = await self.tools.execute("find_tasks", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-find-tasks", "name": "find_tasks", "arguments": args, "result": res}
            rows = res.get("tasks") or []
            if rows:
                header = f"મળેલા ટાસ્ક ({len(rows)}):" if is_gu else (res.get("message") or f"Found {len(rows)} task(s):")
                lines = [header] + [f"- **{t['title']}** [{t['status']}] ({t.get('progress', 0)}%)" for t in rows[:6]]
                return "\n".join(lines), [rec]
            return ("કોઈ મેળ ખાતો ટાસ્ક મળ્યો નથી." if is_gu else str(res.get("message") or "No matching tasks found.")), [rec]

        m_wf = re.match(r"^(?:run\s+workflow|workflow)\s+([a-z0-9_\- ]+?)(?:\s+(?:on|for)\s+(.+))?$", low)
        if m_wf:
            wname = m_wf.group(1).strip()
            target = (m_wf.group(2) or "").strip()
            args = {"workflow_name": wname, "target": target, "query": target}
            res = await self.tools.execute("run_workflow", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-workflow", "name": "run_workflow", "arguments": args, "result": res}
            if is_gu and res.get("ok"):
                return f"વર્કફ્લો `{wname}` પૂર્ણ થયું: {res.get('message') or 'સફળ.'}", [rec]
            return str(res.get("message") or res.get("error") or "Workflow finished."), [rec]

        # Split-screen tiling (explicit pattern checked before compound_markers since it naturally uses "and")
        m_tile = re.match(
            r"^(?:tile|split(?:\s+screen)?)\s+(.+?)\s+(?:and|with|beside|next\s+to)\s+(.+?)(?:\s+side\s+by\s+side)?$",
            cmd,
            re.IGNORECASE,
        ) or re.match(
            r"^(?:put|snap|place)\s+(.+?)\s+(?:on\s+)?(?:the\s+)?left\s+(?:and|with)\s+(.+?)\s+(?:on\s+)?(?:the\s+)?right$",
            cmd,
            re.IGNORECASE,
        )
        if m_tile:
            left_w = m_tile.group(1).strip()
            right_w = m_tile.group(2).strip()
            args = {"left_window": left_w, "right_window": right_w}
            res = await self.tools.execute("tile_windows", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-tile", "name": "tile_windows", "arguments": args, "result": res}
            if res.get("ok") or "cancelled" in str(res.get("error") or "").lower() or not has_llm_key:
                if is_gu:
                    reply = f"{left_w} અને {right_w} બાજુ બાજુ ગોઠવી દીધા છે." if res.get("ok") else f"{left_w} અને {right_w} ગોઠવી શકાયું નહીં: {res.get('error') or 'નિષ્ફળ.'}"
                    return reply, [rec]
                return str(res.get("message") or res.get("error") or "Tiling failed."), [rec]
            return None

        # Instant timer / reminder fast-path
        m_timer = re.match(
            r"^(?:set\s+(?:a\s+)?timer\s+(?:for\s+)?|remind\s+me\s+in\s+)(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)(?:\s+(?:to|for|about)\s+(.+))?$",
            cmd,
            re.IGNORECASE,
        )
        if m_timer:
            qty = float(m_timer.group(1))
            unit = m_timer.group(2).lower()
            mult = 3600.0 if unit.startswith("h") else (60.0 if unit.startswith("m") else 1.0)
            secs = max(1.0, min(86400.0, qty * mult))
            label = (m_timer.group(3) or f"{m_timer.group(1)} {m_timer.group(2)} timer").strip()
            args = {"label": label, "seconds": secs}
            res = await self.tools.execute("schedule_timer", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-timer", "name": "schedule_timer", "arguments": args, "result": res}
            if is_gu and res.get("ok"):
                return f"{label} માટે ટાઇમર લગાવી દીધું છે.", [rec]
            return str(res.get("message") or f"Timer set for {label}."), [rec]

        # Direct WhatsApp / Telegram / Slack / Teams messaging fast-path (Discord & ChatGPT remain full LLM workflows)
        msg_target_app: str | None = None
        msg_recipient = ""
        msg_body = ""
        m_open_msg = re.match(
            r"^(?:open|launch|start|go\s+to)\s+(whatsapp|telegram|slack|(?:microsoft\s+)?teams)\s+(?:and\s+)?(?:then\s+)?(?:send\s+(?:a\s+)?message\s+to|message|msg|text|dm)\s+([^\s,;]+|\+\d[\d\s-]{6,}\d)\s+(?:(?:and\s+say|saying|with(?:\s+message)?|that|:)\s+)?(.+)$",
            cmd,
            re.IGNORECASE,
        )
        m_direct_msg = re.match(
            r"^(?:send\s+(?:a\s+)?(?:(whatsapp|telegram|slack|(?:microsoft\s+)?teams)\s+)?message\s+to\s+(.+?)(?:\s+on\s+(whatsapp|telegram|slack|(?:microsoft\s+)?teams))?\s+(?:saying|with|:)\s+(.+)|send\s+(.+?)\s+to\s+(.+?)\s+on\s+(whatsapp|telegram|slack|(?:microsoft\s+)?teams)|(?:message|msg|text|dm)\s+([^\s,;]+|\+\d[\d\s-]{6,}\d)\s+(?:(?:and\s+say|saying|with)\s+)?(.+?)\s+on\s+(whatsapp|telegram|slack|(?:microsoft\s+)?teams))$",
            cmd,
            re.IGNORECASE,
        )
        if m_open_msg:
            msg_target_app = m_open_msg.group(1)
            msg_recipient = m_open_msg.group(2).strip()
            msg_body = m_open_msg.group(3).strip()
        elif m_direct_msg:
            if m_direct_msg.group(1) or m_direct_msg.group(3):
                msg_target_app = m_direct_msg.group(1) or m_direct_msg.group(3)
                msg_recipient = (m_direct_msg.group(2) or "").strip()
                msg_body = (m_direct_msg.group(4) or "").strip()
            elif m_direct_msg.group(7):
                msg_target_app = m_direct_msg.group(7)
                msg_body = (m_direct_msg.group(5) or "").strip()
                msg_recipient = (m_direct_msg.group(6) or "").strip()
            elif m_direct_msg.group(10):
                msg_target_app = m_direct_msg.group(10)
                msg_recipient = (m_direct_msg.group(8) or "").strip()
                msg_body = (m_direct_msg.group(9) or "").strip()

        if msg_target_app and msg_recipient and msg_body:
            low_body = f" {msg_body.lower()} "
            # Leave multi-task / multi-app compound orders for parallel sub-workers or full orchestrator LLM
            if not any(tok in low_body for tok in (" and open ", " and check ", " and launch ", " and also ", " and research ", " and search ", " and find ", " and inspect ", " and message ", " then open ", ";", ",")):
                low_app = msg_target_app.strip().lower()
                if "whatsapp" in low_app:
                    norm_app = "WhatsApp"
                elif "teams" in low_app:
                    norm_app = "Microsoft Teams"
                else:
                    norm_app = msg_target_app.strip().title()
                clean_msg = msg_body.strip().strip('"\'')
                args = {"app_name": norm_app, "recipient": msg_recipient, "message": clean_msg}
                res = await self.tools.execute("send_app_message", args, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-send-app-msg", "name": "send_app_message", "arguments": args, "result": res}
                if is_gu:
                    reply = (
                        f"{norm_app} પર {msg_recipient} ને '{clean_msg}' મેસેજ મોકલી દીધો છે."
                        if res.get("ok")
                        else f"{norm_app} પર {msg_recipient} ને મેસેજ મોકલી શકાયો નહીં: {res.get('error') or 'નિષ્ફળ.'}"
                    )
                    return reply, [rec]
                return str(res.get("message") or res.get("error") or f"Could not send {norm_app} message."), [rec]

        m_copy = re.match(r"^(?:copy|duplicate)\s+(.+?)\s+(?:from\s+\S+(?:\s+drive)?\s+)?(?:to|into)\s+(.+)$", cmd, re.IGNORECASE)
        if m_copy:
            src = m_copy.group(1).strip()
            dst = m_copy.group(2).strip()
            if dst.lower() in ("c drive", "c:", "c:\\"):
                dst = "C:\\"
            elif dst.lower() in ("d drive", "d:", "d:\\"):
                dst = "D:\\"
            res = await self.tools.execute("copy_path", {"source": src, "destination": dst}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-copy", "name": "copy_path", "arguments": {"source": src, "destination": dst}, "result": res}
            reply = res.get("message") if res.get("ok") else (res.get("error") or "Copy could not be completed.")
            return str(reply), [rec]

        if low in ("take a screenshot", "take screenshot", "screenshot"):
            res = await self.tools.execute("capture_screenshot", {"target": "desktop"}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-shot", "name": "capture_screenshot", "arguments": {"target": "desktop"}, "result": res}
            if is_gu:
                reply = f"સ્ક્રીનશોટ લઈ લીધો છે (`{res['path']}`)." if res.get("ok") else f"સ્ક્રીનશોટ લઈ શકાયો નહીં: {res.get('error', '')}"
            else:
                reply = f"{res['message']} Saved to `{res['path']}`." if res.get("ok") else res.get("error", "Screenshot failed.")
            return reply, [rec]

        if re.match(r"^(?:read|get|show|what(?:'s| is)\s+in)\s+(?:my\s+|the\s+)?clipboard$", low):
            res = await self.tools.execute("get_clipboard", {}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-clip", "name": "get_clipboard", "arguments": {}, "result": res}
            clip_txt = str(res.get("text") or "").strip()
            if is_gu:
                reply = f"ક્લિપબોર્ડમાં આ લખાણ છે:\n```\n{clip_txt[:1500]}\n```" if clip_txt else "તમારું ક્લિપબોર્ડ હાલ ખાલી છે."
            else:
                reply = f"Clipboard content:\n```\n{clip_txt[:1500]}\n```" if clip_txt else "Your clipboard is currently empty."
            return reply, [rec]

        if re.match(
            r"^(?:(?:check|show|get|what(?:'s| is)|how\s+(?:is|much))\s+(?:my\s+|the\s+)?)?(?:battery(?:\s+(?:level|status|percentage|health))?|system\s+info|cpu(?:\s+(?:usage|load))?|ram(?:\s+(?:usage|free))?|memory\s+usage|disk\s+space)$",
            low,
        ):
            res = await self.tools.execute("get_system_info", {}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-sysinfo", "name": "get_system_info", "arguments": {}, "result": res}
            if not res.get("ok"):
                return str(res.get("error") or ("સિસ્ટમ માહિતી મળી શકી નહીં." if is_gu else "Could not inspect system stats.")), [rec]
            batt = res.get("battery")
            batt_str = ""
            if isinstance(batt, dict) and batt.get("percent") is not None:
                ac_flag = batt.get("ac_plugged_in", batt.get("plugged_in"))
                batt_state = ("ચાર્જિંગ" if ac_flag else "બેટરી પર") if is_gu else ("charging" if ac_flag else "on battery")
                batt_str = f", Battery **{batt['percent']}%** ({batt_state})"
            mem_info = res.get("memory") if isinstance(res.get("memory"), dict) else {}
            mem_pct = mem_info.get("load_percent", res.get("memory_percent", "?"))
            total_gb = mem_info.get("total_gb", res.get("memory_total_gb"))
            avail_gb = mem_info.get("available_gb")
            used_gb = round(float(total_gb) - float(avail_gb), 1) if (total_gb is not None and avail_gb is not None) else res.get("memory_used_gb", "?")
            cores = res.get("cpu_logical_cores", "?")
            cpu_part = f"CPU **{res['cpu_percent']}%** ({cores} cores)" if res.get("cpu_percent") is not None else f"CPU **{cores} cores**"
            prefix = "સિસ્ટમ માહિતી: " if is_gu else ""
            reply = (
                f"{prefix}{cpu_part}, "
                f"RAM **{mem_pct}%** ({used_gb}/{total_gb if total_gb is not None else '?'} GB){batt_str}."
            )
            return reply, [rec]

        if re.match(
            r"^(?:what|list|show)\s+(?:apps|windows|programs)(?:\s+are)?\s+(?:open|running)$|^(?:list|show)\s+(?:running|open)\s+(?:apps|windows|programs)$",
            low,
        ):
            res = await self.tools.execute("list_running_apps", {}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-running", "name": "list_running_apps", "arguments": {}, "result": res}
            procs = [str(a.get("process") or "") for a in (res.get("apps") or [])[:12] if a.get("has_window")]
            if is_gu:
                reply = ("હાલ ચાલુ એપ્સ: **" + "**, **".join(procs) + "**.") if procs else "હાલ કોઈ એપ વિન્ડો ખુલ્લી નથી."
            else:
                reply = ("Open apps: **" + "**, **".join(procs) + "**.") if procs else "No active user app windows are currently open."
            return reply, [rec]

        media_aliases = {
            "volume up": "volume_up",
            "increase volume": "volume_up",
            "turn up volume": "volume_up",
            "volume down": "volume_down",
            "decrease volume": "volume_down",
            "lower volume": "volume_down",
            "mute": "mute",
            "mute volume": "mute",
            "mute audio": "mute",
            "unmute": "unmute",
            "unmute volume": "unmute",
            "play pause": "play_pause",
            "pause music": "play_pause",
            "resume music": "play_pause",
            "pause media": "play_pause",
            "next track": "next_track",
            "next song": "next_track",
            "previous track": "prev_track",
            "previous song": "prev_track",
        }
        if low in media_aliases:
            act = media_aliases[low]
            res = await self.tools.execute("control_media", {"action": act}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-media", "name": "control_media", "arguments": {"action": act}, "result": res}
            if is_gu and res.get("ok"):
                gu_media_msgs = {
                    "volume_up": "વોલ્યુમ વધારી દીધો છે.",
                    "volume_down": "વોલ્યુમ ઘટાડી દીધો છે.",
                    "mute": "અવાજ મ્યૂટ કરી દીધો છે.",
                    "unmute": "અવાજ અનમ્યૂટ કરી દીધો છે.",
                    "play_pause": "મીડિયા પ્લે/પોઝ કર્યું છે.",
                    "next_track": "આગળનું ગીત ચલાવ્યું છે.",
                    "prev_track": "પાછળનું ગીત ચલાવ્યું છે.",
                }
                return gu_media_msgs.get(act, str(res.get("message") or "મીડિયા કંટ્રોલ કર્યું છે.")), [rec]
            return str(res.get("message") or res.get("error")), [rec]

        if low in ("list tasks", "show tasks", "what tasks are running", "active tasks"):
            res = await self.tools.execute("list_tasks", {"status": "all"}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-tasks", "name": "list_tasks", "arguments": {"status": "all"}, "result": res}
            active = [t for t in res.get("tasks", []) if t.get("status") == "in_progress"]
            if active:
                hdr = "ચાલુ ટાસ્ક:\n" if is_gu else "Active tasks:\n"
                summary = hdr + "\n".join(f"- **{t['title']}** ({t['progress']}% — {t['current_step']})" for t in active)
            else:
                summary = (
                    f"હાલ કોઈ ટાસ્ક ચાલુ નથી (ઇતિહાસમાં {res.get('count', 0)} ટાસ્ક)."
                    if is_gu
                    else f"No tasks currently running ({res.get('count', 0)} recent tasks in history)."
                )
            return summary, [rec]

        if low in ("cancel all tasks", "stop all tasks"):
            res = await self.tools.execute("cancel_task", {"task_id": "all"}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-cancel-tasks", "name": "cancel_task", "arguments": {"task_id": "all"}, "result": res}
            if is_gu and res.get("ok"):
                return "બધા ચાલુ ટાસ્ક રદ કરી દીધા છે.", [rec]
            return str(res.get("message") or res.get("error")), [rec]

        # Memory remember / recall fast-path (keeps Gujarati "યાદ રાખ" / "મેં શું કહ્યું હતું" instant)
        m_rem = re.match(r"^(?:remember(?:\s+that)?|save\s+memory)\s+(.+)$", cmd, re.IGNORECASE)
        if m_rem:
            fact = m_rem.group(1).strip().rstrip(".!?")
            low_f = f" {fact.lower()} "
            if fact and not any(tok in low_f for tok in (" and open ", " and launch ", " and close ", " and message ", " and check ", "password", "api key", "secret", "token", "otp")):
                slug = "_".join(re.findall(r"[a-z0-9]+", fact.lower())[:4]) or f"gu_{hashlib.sha256(fact.encode('utf-8')).hexdigest()[:10]}"
                args = {"key": f"fact_{slug}", "content": fact, "scope": "project" if project_id else "global"}
                res = await self.tools.execute("remember_fact", args, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-remember", "name": "remember_fact", "arguments": args, "result": res}
                if res.get("ok"):
                    return (f"યાદ રાખી લીધું છે: {fact}" if is_gu else f"Remembered: {fact}"), [rec]

        m_recall = re.match(r"^(?:recall\s+memory|what\s+did\s+i\s+(?:say|tell\s+you)|show\s+memories?)(?:\s+(?:about|for)\s+(.+))?$", low)
        if m_recall:
            q = (m_recall.group(1) or "").strip()
            mems = self.memory.search(query=q, project_id=project_id)
            if not mems:
                return ("મેમરીમાં હજુ સુધી કોઈ સાચવેલી માહિતી મળી નથી." if is_gu else "No saved memories found."), []
            hdr = "યાદ રાખેલી માહિતી:\n" if is_gu else "Remembered facts:\n"
            lines = [hdr + "\n".join(f"- **{m['key']}**: {m['content']}" for m in mems[:6])]
            return lines[0], []

        # Skip fast-path for multi-step, messaging, or prompt-creation requests so LLM plans all steps accurately
        padded = f" {low} "
        compound_markers = (
            " and ",
            " then ",
            ";",
            ",",
            " over to ",
            " into ",
            " message ",
            " dm ",
            " direct message",
            " send ",
            " ask ",
            " make ",
            " create ",
            " build ",
            " prompt",
            " write ",
            " type ",
            " click ",
            " read ",
            " check ",
            " tell ",
            " say ",
            " antigravity to",
        )
        if any(tok in padded for tok in compound_markers):
            return None

        m_search = re.match(r"^(?:search\s+(?:google|web|youtube|github)\s+for|google\s+search|google)\s+(.+)$", cmd, re.IGNORECASE)
        if m_search:
            q = m_search.group(1).strip()
            eng = "youtube" if "youtube" in low else ("github" if "github" in low else "google")
            args = {"query": q, "engine": eng}
            res = await self.tools.execute("search_web", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-websearch", "name": "search_web", "arguments": args, "result": res}
            if is_gu and res.get("ok"):
                return f"{eng} પર '{q}' માટે સર્ચ ખોલી દીધું છે.", [rec]
            return str(res.get("message") or f"Opened {eng} search for {q}."), [rec]

        def _resolve_pronoun_target(raw_target: str) -> str:
            tok = raw_target.strip().lower().rstrip(".!?")
            if tok in ("it", "that", "this", "that app", "this app", "that window", "this window", "the window", "the app", "current window"):
                recent = self._infer_recent_context(self.db.list_messages(conversation_id, limit=8))
                if recent.get("last_window"):
                    return recent["last_window"]
            return raw_target

        # Close / quit / kill / force close app
        m_close = re.match(
            r"^(force\s+close|force\s+quit|close|quit|exit|kill|terminate)\s+(?:all\s+)?(?:the\s+)?(.+?)(?:\s+please|\s+now)?$",
            cmd,
            re.IGNORECASE,
        )
        if m_close:
            verb = m_close.group(1).lower()
            target = _resolve_pronoun_target(m_close.group(2).strip().rstrip(".!?"))
            if target and not re.match(r"^(on|to|in|at|up|down|with|for|about|this|loop)$", target, re.IGNORECASE):
                force = verb in ("force close", "force quit", "quit", "kill", "terminate")
                args = {"target": target, "force": force, "all_windows": True}
                res = await self.tools.execute("close_application", args, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-close", "name": "close_application", "arguments": args, "result": res}
                err_low = str(res.get("error") or "").lower()
                if res.get("ok") or "cancelled by user" in err_low or "remained open" in err_low or not has_llm_key:
                    if is_gu:
                        reply = f"{target} બંધ કરી દીધું છે." if res.get("ok") else f"{target} બંધ કરી શકાયું નહીં: {res.get('error') or 'નિષ્ફળ.'}"
                    else:
                        reply = res.get("message") if res.get("ok") else (res.get("error") or "Could not close application.")
                    return str(reply), [rec]
                return None

        # Snap / move window commands
        m_snap = re.match(
            r"^(?:snap|move|put|dock)\s+(?:the\s+)?(.+?)\s+(?:to\s+)?(?:the\s+)?(left|right|top|bottom)(?:\s+half|\s+side)?$",
            cmd,
            re.IGNORECASE,
        )
        if m_snap:
            target = _resolve_pronoun_target(m_snap.group(1).strip())
            side = m_snap.group(2).lower()
            op = f"snap_{side}"
            args = {"target": target, "operation": op}
            res = await self.tools.execute("control_window", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-snap", "name": "control_window", "arguments": args, "result": res}
            if res.get("ok") or not has_llm_key:
                if is_gu and res.get("ok"):
                    return f"{target} ને {side} બાજુ ગોઠવી દીધું છે.", [rec]
                return str(res.get("message") or res.get("error") or "Window snap failed."), [rec]
            return None

        if low in ("minimize all", "minimize all windows", "show desktop"):
            args = {"target": "", "operation": "minimize_all"}
            res = await self.tools.execute("control_window", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-minall", "name": "control_window", "arguments": args, "result": res}
            if is_gu and res.get("ok"):
                return "બધી વિન્ડો મિનિમાઇઝ કરી દીધી છે.", [rec]
            return str(res.get("message") or res.get("error")), [rec]

        if low in ("minimize other windows", "minimize others"):
            args = {"target": "", "operation": "minimize_others"}
            res = await self.tools.execute("control_window", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-minothers", "name": "control_window", "arguments": args, "result": res}
            if res.get("ok") or not has_llm_key:
                if is_gu and res.get("ok"):
                    return "બાકીની વિન્ડોઝ મિનિમાઇઝ કરી દીધી છે.", [rec]
                return str(res.get("message") or res.get("error")), [rec]
            return None

        m_mon = re.match(
            r"^move\s+(?:the\s+)?(.+?)\s+to\s+(?:the\s+)?(next|other|second|primary|first|display\s+\d+|monitor\s+\d+)(?:\s+monitor|\s+display|\s+screen)?$",
            cmd,
            re.IGNORECASE,
        )
        if m_mon:
            target = _resolve_pronoun_target(m_mon.group(1).strip())
            dest_mon = m_mon.group(2).strip().lower()
            if dest_mon in ("next", "other"):
                args = {"target": target, "operation": "next_monitor"}
            else:
                num_m = re.search(r"(\d+)", dest_mon)
                idx = int(num_m.group(1)) if num_m else (2 if dest_mon == "second" else 1)
                args = {"target": target, "operation": "move_to_monitor", "monitor_index": idx}
            res = await self.tools.execute("control_window", args, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-mon", "name": "control_window", "arguments": args, "result": res}
            if res.get("ok") or not has_llm_key:
                if is_gu and res.get("ok"):
                    return f"{target} બીજા મોનિટર પર ખસેડી દીધું છે.", [rec]
                return str(res.get("message") or res.get("error") or "Monitor move failed."), [rec]
            return None

        m_win = re.match(
            r"^(focus|switch to|bring up|minimize|maximize|restore|unminimize|center|pin|unpin)\s+(?:the\s+)?(.+?)(?:\s+please)?$",
            cmd,
            re.IGNORECASE,
        )
        if m_win:
            verb = m_win.group(1).lower()
            if verb in ("switch to", "bring up"):
                op = "focus"
            elif verb == "unminimize":
                op = "restore"
            else:
                op = verb
            target = _resolve_pronoun_target(m_win.group(2).strip().rstrip(".!?"))
            if target and not re.match(r"^(on|to|in|at|up|down|with|for|about|into|between)$", target, re.IGNORECASE):
                args = {"target": target, "operation": op}
                res = await self.tools.execute("control_window", args, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-win", "name": "control_window", "arguments": args, "result": res}
                if res.get("ok") or not has_llm_key:
                    if is_gu:
                        reply = f"{target} પર {op} કરી દીધું છે." if res.get("ok") else f"{target} પર {op} થઈ શક્યું નહીં: {res.get('error') or 'નિષ્ફળ.'}"
                    else:
                        reply = res.get("message") if res.get("ok") else (res.get("error") or "Window action failed.")
                    return str(reply), [rec]
                return None

        m_open = re.match(r"^(?:open|launch|start|reopen)\s+(.+?)(?:\s+please)?$", cmd, re.IGNORECASE)
        if m_open and not any(w in low for w in ("prompt", "antigravity to")):
            target = m_open.group(1).strip().rstrip(".!?")
            if re.match(r"^https?://", target, re.IGNORECASE):
                res = await self.tools.execute("open_url", {"url": target}, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-url", "name": "open_url", "arguments": {"url": target}, "result": res}
                if is_gu and res.get("ok"):
                    return f"{target} બ્રાઉઝરમાં ખોલી દીધું છે.", [rec]
                return str(res.get("message") or res.get("error")), [rec]
            if "project" in low or "folder" in low:
                clean = re.sub(r"\b(my|the|project|folder)\b", "", target, flags=re.IGNORECASE).strip()
                if clean:
                    res = await self.tools.execute("open_folder", {"path": clean}, conversation_id=conversation_id, project_id=project_id)
                    if res.get("ok"):
                        rec = {"id": "local-folder", "name": "open_folder", "arguments": {"path": clean}, "result": res}
                        return (f"{clean} ફોલ્ડર ખોલી દીધું છે." if is_gu else str(res.get("message"))), [rec]
            # Only fast-path simple short app launches (avoid hijacking multi-intent sentences)
            if len(target.split()) > 5:
                return None
            new_win = any(k in low for k in ("new window", "another window", "new instance"))
            res = await self.tools.execute(
                "launch_application",
                {"target": target, "new_window": new_win},
                conversation_id=conversation_id,
                project_id=project_id,
            )
            if res.get("ok") or not has_llm_key:
                rec = {"id": "local-launch", "name": "launch_application", "arguments": {"target": target, "new_window": new_win}, "result": res}
                if is_gu:
                    reply = f"{target} ખોલી દીધું છે." if res.get("ok") else f"{target} ખોલી શકાયું નહીં: {res.get('error') or 'નિષ્ફળ.'}"
                else:
                    reply = res.get("message") if res.get("ok") else (res.get("error") or "Could not launch app.")
                return str(reply), [rec]

        return None

    async def _invoke_tts_callback(self, spoken: str, *, lang_hint: str = "") -> None:
        if not self.tts_callback or not spoken.strip():
            return
        try:
            sig = inspect.signature(self.tts_callback)
            if "lang_hint" in sig.parameters:
                await self.tts_callback(spoken, lang_hint=lang_hint)  # type: ignore[call-arg]
                return
        except (ValueError, TypeError):
            pass
        await self.tts_callback(spoken)

    @staticmethod
    def _local_short_spoken_fallback(
        reply_text: str,
        *,
        user_lang: str,
        tool_records: list[dict[str, Any]],
    ) -> str:
        clean = AiOrchestrator._speech_friendly_text(reply_text, max_len=360)
        if not clean:
            return ""
        # Strip bullet prefixes and collapse to first natural sentence <= 145 chars
        clean = re.sub(r"\bCode snippet omitted\.\s*", "", clean).strip()
        first_part = re.split(r"(?<=[.!?।])\s+", clean, maxsplit=1)[0].strip()
        candidate = first_part or clean
        if len(candidate) > 145:
            trimmed = candidate[:142].rsplit(" ", 1)[0].rstrip(",;:- ")
            candidate = (trimmed + ".") if trimmed else candidate[:145]
        if len(tool_records) >= 2 and len(candidate) > 130:
            ok_n = sum(1 for r in tool_records if (r.get("result") or {}).get("ok") is not False)
            if user_lang in ("gu", "gujlish"):
                return f"તમારા {ok_n} કામ સફળતાપૂર્વક પૂર્ણ થઈ ગયા છે."
            if user_lang in ("hi", "hinglish"):
                return f"आपके {ok_n} काम पूरे हो गए हैं।"
            return f"Completed {ok_n} of {len(tool_records)} requested tasks."
        return candidate

    async def _summarize_for_speech(
        self,
        *,
        user_text: str,
        reply_text: str,
        user_lang: str,
        tool_records: list[dict[str, Any]],
    ) -> str:
        """Condense verbose responses or task completions via AI into ONE short natural spoken sentence."""
        clean_base = self._speech_friendly_text(reply_text, max_len=1400)
        if not clean_base:
            return ""
        raw_trimmed = (reply_text or "").strip()
        has_rich_formatting = ("```" in raw_trimmed) or ("\n-" in raw_trimmed) or ("\n*" in raw_trimmed) or (raw_trimmed.count("\n") >= 2)
        sentence_count = len([s for s in re.split(r"[.!?।]+", clean_base) if s.strip()])
        if not tool_records and not has_rich_formatting and len(clean_base) <= 130 and sentence_count <= 2:
            return clean_base
        if tool_records and not has_rich_formatting and len(clean_base) <= 95 and sentence_count <= 1:
            return clean_base

        settings = self.db.get_settings()
        url, model, api_key = self._resolve_provider_endpoint(settings)
        url, model, api_key, _ = self._prefer_fluent_indic_endpoint(settings, user_lang, url, model, api_key)
        if settings.ai.flash_mode and httpx.AsyncClient is _ORIG_HTTPX_CLIENT:
            flash = resolve_flash_endpoint(self.db, settings, lambda _s: (url, model, api_key))
            if flash:
                url, model, api_key, _ = flash

        lang_rule = {
            "gu": "Reply in ONE short natural spoken sentence in pure Gujarati script (ગુજરાતી, max 18 words). Zero markdown, zero Devanagari.",
            "gujlish": "Reply in ONE short natural spoken sentence in pure Gujarati script (ગુજરાતી, max 18 words) so Gujarati TTS speaks clearly.",
            "hi": "Reply in ONE short natural spoken sentence in natural Hindi (हिन्दी, max 18 words). Zero markdown.",
            "hinglish": "Reply in ONE short natural spoken sentence in Hindi/Hinglish (max 18 words). Zero markdown.",
        }.get(user_lang, "Reply in ONE short, natural spoken sentence (max 20 words). No markdown, lists, or file paths.")

        prompt = (
            "Rewrite the completed assistant output into one short, warm, spoken confirmation sentence for TTS.\n"
            f"{lang_rule}\n"
            f"User asked: {user_text[:180]}\n"
            f"Full output: {clean_base[:1100]}"
        )
        if api_key or settings.ai.provider == "Ollama":
            try:
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                if "openrouter.ai" in url:
                    headers["HTTP-Referer"] = "https://kai.desktop"
                    headers["X-Title"] = "KAI Desktop"
                body: dict[str, Any] = {
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 90,
                    "stream": False,
                }
                async with httpx.AsyncClient(timeout=7.5) as client:
                    resp = await client.post(url, headers=headers, json=body)
                    if resp.status_code < 400:
                        msg = resp.json()["choices"][0]["message"]
                        raw = str(msg.get("content") or msg.get("reasoning_content") or "")
                        short_line = self._speech_friendly_text(_strip_think_blocks(raw), max_len=210)
                        if short_line:
                            return short_line
            except Exception:
                pass

        return self._local_short_spoken_fallback(reply_text, user_lang=user_lang, tool_records=tool_records)

    @staticmethod
    def _compact_bubble_summary(text: str) -> str:
        clean = re.sub(r"[`*_#]+", "", _strip_think_blocks(text) or text or "").strip()
        first_line = clean.splitlines()[0] if clean else "At your service."
        return (first_line[:92] + "…") if len(first_line) > 95 else first_line

    @staticmethod
    def _speech_friendly_text(text: str, max_len: int = 600) -> str:
        clean = re.sub(r"<think>[\s\S]*?</think>", " ", text)
        clean = re.sub(r"```[\s\S]*?```", " Code snippet omitted. ", clean)
        clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
        clean = re.sub(r"https?://([^\s/]+)\S*", r"\1", clean)
        clean = re.sub(r"[A-Za-z]:\\(?:[^\\\s`\"']+[\\/])*([^\\\s`\"']+)", r"\1", clean)
        clean = re.sub(r"[`*_#>\[\]()]+", " ", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:max_len]


def tool_calls_or_empty(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return items
