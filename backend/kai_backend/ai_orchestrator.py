from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from .config import PROVIDER_CATALOG, KaiFullSettings
from .database import Database
from .memory import MemoryManager
from .security import SecurityGate
from .tasks import TaskManager
from .tools.registry import OPENAI_TOOLS_SCHEMA, ToolExecutor

VISION_MODEL_HINTS = ("vision", "scout", "maverick", "gpt-4o", "gpt-4.1", "gemini", "claude", "llava", "qwen2.5-vl")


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
        self.tools = ToolExecutor(
            db=db,
            memory=memory,
            tasks=tasks,
            security=security,
            ai_compose=self.compose_prompt_text,
        )
        self._active_runs: dict[str, asyncio.Task[Any]] = {}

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

    async def compose_prompt_text(self, instruction: str) -> str:
        settings = self.db.get_settings()
        url, model, api_key = self._resolve_provider_endpoint(settings)
        if not api_key and settings.ai.provider != "Ollama":
            return instruction
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": instruction}],
            "temperature": 0.25,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "").strip()

    async def cancel_conversation_run(self, conversation_id: str) -> bool:
        task = self._active_runs.get(conversation_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    async def cancel_all_runs(self) -> None:
        for task in list(self._active_runs.values()):
            if not task.done():
                task.cancel()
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

        # Auto-title first message
        history = self.db.list_messages(conversation_id)
        if len(history) <= 1 and conv["title"] in ("New Chat", "Companion Chat", ""):
            clean_title = re.sub(r"\s+", " ", text.strip())[:48] or "New Chat"
            updated_conv = self.db.update_conversation(conversation_id, title=clean_title)
            if updated_conv:
                await self.broadcast({"type": "conversation_updated", "conversation": updated_conv})

        assistant_msg = self.db.add_message(conversation_id, "assistant", "", source=source)
        await self.broadcast({"type": "message_created", "conversation_id": conversation_id, "message": assistant_msg})

        await self.broadcast(
            {
                "type": "companion_status",
                "state": "thinking",
                "message": "Give me a second, I'm thinking.",
            }
        )

        current_task = asyncio.current_task()
        if current_task:
            self._active_runs[conversation_id] = current_task

        speech_epoch: int | None = None
        if speak_reply and self.tts_begin_turn is not None:
            speech_epoch = self.tts_begin_turn()

        try:
            final_text, tool_records, streamed_speech = await self._run_agent_turn(
                conversation_id=conversation_id,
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
                spoken = self._speech_friendly_text(final_text)
                if spoken:
                    await self.tts_callback(spoken)
            return saved or assistant_msg
        except asyncio.CancelledError:
            cancelled_text = "Request cancelled."
            saved = self.db.update_message(assistant_msg["id"], content=cancelled_text)
            await self.broadcast({"type": "chat_stream_done", "conversation_id": conversation_id, "message": saved})
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Cancelled."})
            return saved or assistant_msg
        except Exception as exc:
            err_text = f"I ran into an error while processing that request: {exc}"
            saved = self.db.update_message(assistant_msg["id"], content=err_text)
            await self.broadcast({"type": "chat_stream_done", "conversation_id": conversation_id, "message": saved})
            await self.broadcast({"type": "companion_status", "state": "error", "message": "Something went wrong."})
            return saved or assistant_msg
        finally:
            self._active_runs.pop(conversation_id, None)

    async def _run_agent_turn(
        self,
        *,
        conversation_id: str,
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

        # Deterministic local fast-path for instant Windows operations or when no API key is set
        fast = await self._try_local_fast_path(user_text, conversation_id=conversation_id, project_id=project_id)
        if fast is not None:
            reply, tool_records = fast
            await self._emit_stream_delta(conversation_id, assistant_msg_id, reply)
            return reply, tool_records, False

        if not api_key and settings.ai.provider != "Ollama":
            msg = (
                "No API key is configured for "
                f"**{settings.ai.provider}** yet. Open **Settings -> AI & Models** to add a key, "
                "or ask me local Windows commands like `open Notepad`, `take a screenshot`, `open folder Needora`, or `copy <source> to <destination>`."
            )
            await self._emit_stream_delta(conversation_id, assistant_msg_id, msg)
            return msg, [], False

        messages_payload = self._build_llm_messages(conversation_id, project_id, model, attachments, voice_mode=voice_mode)
        tool_records: list[dict[str, Any]] = []
        accumulated_text = ""
        did_stream_tts = False

        for _step in range(6):
            if self.security.emergency_stop_event.is_set():
                raise asyncio.CancelledError()

            content_chunk, tool_calls, step_streamed_tts = await self._call_llm_streaming(
                url=url,
                model=model,
                api_key=api_key,
                temperature=settings.ai.temperature,
                messages=messages_payload,
                conversation_id=conversation_id,
                assistant_msg_id=assistant_msg_id,
                prefix_text=accumulated_text,
                speak_epoch=speech_epoch if (speak_reply and self.tts_enqueue is not None) else None,
            )
            did_stream_tts = did_stream_tts or step_streamed_tts
            if content_chunk:
                accumulated_text = (accumulated_text + ("\n\n" if accumulated_text else "") + content_chunk).strip()

            if not tool_calls:
                return accumulated_text or "Done.", tool_calls_or_empty(tool_records), did_stream_tts

            # Append assistant tool call turn
            messages_payload.append(
                {
                    "role": "assistant",
                    "content": content_chunk or None,
                    "tool_calls": tool_calls,
                }
            )

            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                raw_args = tc["function"].get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}

                await self.broadcast(
                    {
                        "type": "companion_status",
                        "state": "working",
                        "message": f"Running {fn_name.replace('_', ' ')}...",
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

                result = await self.tools.execute(
                    fn_name,
                    parsed_args,
                    conversation_id=conversation_id,
                    project_id=project_id,
                )
                record = {
                    "id": tc.get("id"),
                    "name": fn_name,
                    "arguments": parsed_args,
                    "result": result,
                }
                tool_records.append(record)
                await self.broadcast(
                    {
                        "type": "tool_call_finished",
                        "conversation_id": conversation_id,
                        "message_id": assistant_msg_id,
                        "record": record,
                    }
                )

                messages_payload.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id") or fn_name,
                        "content": json.dumps(result, default=str)[:8000],
                    }
                )

        return accumulated_text or "Completed tool actions.", tool_records, did_stream_tts

    def _build_llm_messages(
        self,
        conversation_id: str,
        project_id: str | None,
        model: str,
        latest_attachments: list[dict[str, Any]],
        *,
        voice_mode: bool = False,
    ) -> list[dict[str, Any]]:
        memory_ctx = self.memory.build_context_block(project_id=project_id)
        project_info = self.db.get_project(project_id) if project_id else None
        supports_vision = any(hint in model.lower() for hint in VISION_MODEL_HINTS)

        system_prompt = (
            "You are KAI, an intelligent Windows Desktop Companion & AI Agent.\n"
            "You exist both as a full desktop chat workspace and as a live animated floating companion.\n"
            "You have real Windows tools to launch/close/control apps, capture screenshots, inspect UI Automation trees, "
            "click/type/scroll safely, search/copy/move/rename files with verification, inspect code projects, and prepare prompts for Google Antigravity.\n"
            "RULES:\n"
            "1. Never claim an action succeeded unless the tool returned ok=true.\n"
            "2. For Antigravity tasks, use prepare_and_send_to_antigravity so the user can review the prompt and submit it.\n"
            "3. Keep answers clear, accurate, concise, and formatted in clean Markdown.\n"
        )
        if voice_mode:
            system_prompt += (
                "4. This turn is in REAL-TIME VOICE CHAT: reply naturally and concisely in 1-3 crisp spoken sentences "
                "(no markdown tables or long bullet dumps unless explicitly asked).\n"
            )
        if project_info:
            system_prompt += f"\nActive project context: {project_info['name']} at {project_info['root_path']}\n"
        if memory_ctx:
            system_prompt += f"\n{memory_ctx}\n"

        history = self.db.list_messages(conversation_id, limit=40)
        payload: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for idx, msg in enumerate(history[:-1]):  # exclude empty assistant placeholder at end
            if msg["role"] not in ("user", "assistant"):
                continue
            text = msg["content"] or ""
            msg_attachments = msg.get("attachments") or (latest_attachments if idx == len(history) - 2 else [])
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
            full_text = text + ("\n" + "\n".join(text_extras) if text_extras else "")
            if image_parts and msg["role"] == "user":
                payload.append(
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": full_text}, *image_parts],
                    }
                )
            elif full_text.strip():
                payload.append({"role": msg["role"], "content": full_text})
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
    ) -> tuple[str, list[dict[str, Any]], bool]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in url:
            headers["HTTP-Referer"] = "https://kai.desktop"
            headers["X-Title"] = "KAI Desktop"

        for include_tools in (True, False):
            body: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "stream": True,
            }
            if include_tools:
                body["tools"] = OPENAI_TOOLS_SCHEMA
                body["tool_choice"] = "auto"

            content_parts: list[str] = []
            tool_acc: dict[int, dict[str, Any]] = {}
            speech_buf = ""
            in_think = False
            did_stream_tts = False

            async with httpx.AsyncClient(timeout=60.0) as client:
                async with client.stream("POST", url, headers=headers, json=body) as resp:
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="replace")
                        if include_tools and resp.status_code in (400, 404, 422) and any(
                            k in err_body.lower() for k in ("tool", "function", "support")
                        ):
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
                            await self._emit_stream_delta(
                                conversation_id,
                                assistant_msg_id,
                                prefix_text + ("\n\n" if prefix_text else "") + "".join(content_parts),
                            )

                            # Instant sentence-by-sentence TTS queue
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
                                        m = re.search(r"(.{18,}?(?:[.!?](?:\s|$)|\n))", speech_buf)
                                        if not m:
                                            break
                                        sentence = self._speech_friendly_text(m.group(1))
                                        speech_buf = speech_buf[m.end() :]
                                        if sentence:
                                            self.tts_enqueue(sentence, speak_epoch)
                                            did_stream_tts = True

                        for tc_delta in delta.get("tool_calls") or []:
                            idx = int(tc_delta.get("index", 0))
                            entry = tool_acc.setdefault(
                                idx,
                                {"id": tc_delta.get("id") or f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                            fn = tc_delta.get("function") or {}
                            if fn.get("name"):
                                entry["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["function"]["arguments"] += fn["arguments"]

            tool_calls = [tool_acc[k] for k in sorted(tool_acc.keys())]
            if not tool_calls and speak_epoch is not None and self.tts_enqueue is not None and speech_buf.strip() and not in_think:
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

    async def _try_local_fast_path(
        self,
        text: str,
        *,
        conversation_id: str,
        project_id: str | None,
    ) -> tuple[str, list[dict[str, Any]]] | None:
        cmd = text.strip()
        low = cmd.lower().rstrip(".!?")

        if low in ("help", "what can you do"):
            return (
                "I'm **KAI**, your Windows desktop companion & AI agent. I can:\n"
                "- Open, switch, minimize, maximize, or close apps & URLs\n"
                "- Take screenshots and read visible window content\n"
                "- Search, copy (with byte verification), move, rename, and open folders\n"
                "- Inspect local projects (like Needora) and prepare prompts for Google Antigravity\n"
                "- Chat, remember facts across sessions, and respond to **Hey KAI** when listening is enabled",
                [],
            )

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
            reply = f"{res['message']} Saved to `{res['path']}`." if res.get("ok") else res.get("error", "Screenshot failed.")
            return reply, [rec]

        m_win = re.match(r"^(focus|switch to|minimize|maximize|restore|close)\s+(?:the\s+)?(.+)$", cmd, re.IGNORECASE)
        if m_win:
            op = "focus" if m_win.group(1).lower().startswith("switch") else m_win.group(1).lower()
            target = m_win.group(2).strip().rstrip(".!?")
            res = await self.tools.execute("control_window", {"target": target, "operation": op}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "local-win", "name": "control_window", "arguments": {"target": target, "operation": op}, "result": res}
            reply = res.get("message") if res.get("ok") else res.get("error", "Window action failed.")
            return str(reply), [rec]

        m_open = re.match(r"^(?:open|launch|start)\s+(.+)$", cmd, re.IGNORECASE)
        if m_open and not any(w in low for w in ("and ", "then ", "prompt", "antigravity to")):
            target = m_open.group(1).strip().rstrip(".!?")
            if re.match(r"^https?://", target, re.IGNORECASE):
                res = await self.tools.execute("open_url", {"url": target}, conversation_id=conversation_id, project_id=project_id)
                rec = {"id": "local-url", "name": "open_url", "arguments": {"url": target}, "result": res}
                return str(res.get("message") or res.get("error")), [rec]
            # Check if user is asking to open a known project folder
            if "project" in low or "folder" in low:
                clean = re.sub(r"\b(my|the|project|folder)\b", "", target, flags=re.IGNORECASE).strip()
                if clean:
                    res = await self.tools.execute("open_folder", {"path": clean}, conversation_id=conversation_id, project_id=project_id)
                    if res.get("ok"):
                        rec = {"id": "local-folder", "name": "open_folder", "arguments": {"path": clean}, "result": res}
                        return str(res.get("message")), [rec]
            res = await self.tools.execute("launch_application", {"target": target}, conversation_id=conversation_id, project_id=project_id)
            if res.get("ok"):
                rec = {"id": "local-launch", "name": "launch_application", "arguments": {"target": target}, "result": res}
                return str(res.get("message")), [rec]
            # Fall back to LLM if not a simple app name!

        return None

    @staticmethod
    def _compact_bubble_summary(text: str) -> str:
        clean = re.sub(r"[`*_#]+", "", text or "").strip()
        first_line = clean.splitlines()[0] if clean else "Need help with anything else?"
        return (first_line[:92] + "…") if len(first_line) > 95 else first_line

    @staticmethod
    def _speech_friendly_text(text: str) -> str:
        clean = re.sub(r"<think>[\s\S]*?</think>", " ", text)
        clean = re.sub(r"```[\s\S]*?```", " Code snippet omitted. ", clean)
        clean = re.sub(r"[`*_#>\[\]()]+", " ", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:600]


def tool_calls_or_empty(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return items
