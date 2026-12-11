from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .ai_orchestrator import AiOrchestrator
from .config import PROVIDER_CATALOG, KaiFullSettings, get_app_data_dir, get_windows_package_family_name
from .database import Database
from .memory import MemoryManager
from .security import SecurityGate
from .tasks import TaskManager
from .voice.engine import VoiceEngine

MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


class WsHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._clients)
        dead: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)


class ChatRequest(BaseModel):
    conversation_id: str | None = None
    text: str
    attachments: list[dict[str, Any]] = []
    source: str = "main"
    speak_reply: bool = False


class ConversationCreate(BaseModel):
    title: str = "New Chat"
    project_id: str | None = None


class ConversationPatch(BaseModel):
    title: str | None = None
    project_id: str | None = None
    clear_project: bool = False
    pinned: bool | None = None


class ProjectCreate(BaseModel):
    name: str
    root_path: str
    description: str = ""


class MemoryCreate(BaseModel):
    key: str
    content: str
    scope: str = "global"
    project_id: str | None = None


class ApiKeyUpdate(BaseModel):
    provider: str
    api_key: str


class ProviderTestRequest(BaseModel):
    provider: str
    model: str
    api_key: str = ""
    custom_base_url: str = ""


class ConfirmationResolve(BaseModel):
    approved: bool
    edited_payload: dict[str, Any] = {}
    reason: str = ""
    approve_all_for_task: bool = False


class TeachPhraseRequest(BaseModel):
    utterance: str
    tool_name: str
    arguments: dict[str, Any] = {}
    normalized_intent: str = ""
    language: str = ""
    assistant_reply: str = ""


class TrainGenerateRequest(BaseModel):
    topic: str = "Gujarati & Hindi Windows commands, WhatsApp/Discord messaging, web research, and multi-tasking"
    languages: list[str] = ["gu", "hi", "gujlish", "hinglish"]
    count: int = 12
    source: str = "auto"


class ExportFinetuneRequest(BaseModel):
    format: str = "all"


class ImportIntentModelRequest(BaseModel):
    model_type: str = "gujarati_inltk_distilled_linear"
    source_repo: str = "https://github.com/goru001/nlp-for-gujarati"
    labels: list[str] = []
    validation_accuracy: float = 0.0
    weights: dict[str, dict[str, float]]
    biases: dict[str, float] = {}


class TrainLocalGujaratiRequest(BaseModel):
    epochs: int = Field(default=24, ge=1, le=200)
    lr: float = Field(default=0.25, gt=0.0, le=5.0)
    l2: float = Field(default=1e-3, ge=0.0, le=1.0)


class TrainBrowserCorpusRequest(BaseModel):
    include_github: bool = True
    include_wikipedia: bool = True
    include_lexicon: bool = True
    open_browser: bool = False
    browser_url: str = ""


class CompanionStatusPayload(BaseModel):
    state: str
    message: str = ""


class VoiceTestSpeakRequest(BaseModel):
    text: str = "નમસ્તે! હું કાય છું, ગુજરાતીમાં મદદ કરવા તૈયાર છું."
    voice: str = ""
    lang_hint: str = "gu"


def _sync_windows_startup(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    pfn = get_windows_package_family_name()
    if pfn:
        startup_cmd = f'explorer.exe shell:AppsFolder\\{pfn}!KAIDesktop'
    else:
        exe_path = os.environ.get("KAI_EXECUTABLE_PATH")
        if not exe_path or not Path(exe_path).exists():
            return
        startup_cmd = f'"{exe_path}" --background'
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as key:
            if enabled:
                winreg.SetValueEx(key, "KAI", 0, winreg.REG_SZ, startup_cmd)
            else:
                try:
                    winreg.DeleteValue(key, "KAI")
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def create_app(data_dir: Path | None = None, api_token: str | None = None) -> FastAPI:
    expected_token = api_token if api_token is not None else os.environ.get("KAI_API_TOKEN", "")
    hub = WsHub()
    db = Database(data_dir=data_dir)
    db.prune_auto_detected_projects()
    memory = MemoryManager(db)

    latest_companion: dict[str, Any] = {
        "state": "idle",
        "message": "Hi, I'm KAI! I'm here to help you.",
    }

    async def broadcast_with_companion_cache(event: dict[str, Any]) -> None:
        if event.get("type") == "companion_status":
            latest_companion["state"] = event.get("state", "idle")
            if event.get("message") is not None:
                latest_companion["message"] = event["message"]
        await hub.broadcast(event)

    orchestrator_holder: dict[str, AiOrchestrator] = {}
    voice_holder: dict[str, VoiceEngine] = {}

    async def notify_reminder(msg: str) -> None:
        v = voice_holder.get("voice")
        cfg = db.get_settings().voice
        if v and cfg.tts_enabled and not cfg.tts_muted:
            await v.speak(msg, lang_hint=cfg.stt_language if cfg.stt_language in ("gu", "hi") else "")

    tasks = TaskManager(db, broadcast_with_companion_cache, notifier=notify_reminder)
    security = SecurityGate(db, broadcast_with_companion_cache)

    async def handle_voice_command(text: str, _live: bool = False) -> None:
        pending = security.list_pending()
        if pending:
            low = text.strip().lower().rstrip(".!?,")
            approve_all_phrases = {"allow all", "approve all", "yes allow all", "do it all", "always allow", "allow all sir"}
            approve_phrases = {"yes", "yes sir", "yeah", "yep", "ok", "okay", "approve", "approved", "allow", "confirm", "affirmative", "go ahead", "do it", "send it", "proceed"}
            deny_phrases = {"no", "nope", "cancel", "deny", "don't", "dont", "abort", "reject"}
            target_conf = pending[-1]
            if low in approve_all_phrases:
                security.resolve_confirmation(target_conf["id"], True, approve_all_for_task=True)
                return
            if low in approve_phrases:
                security.resolve_confirmation(target_conf["id"], True)
                return
            if low in deny_phrases:
                security.resolve_confirmation(target_conf["id"], False, reason="Cancelled by voice")
                return

        orch = orchestrator_holder["orch"]
        convs = db.list_conversations()
        cid = convs[0]["id"] if convs else db.create_conversation("Voice Session")["id"]
        voice_cfg = db.get_settings().voice
        await orch.handle_user_message(
            conversation_id=cid,
            text=text,
            source="voice",
            speak_reply=voice_cfg.tts_enabled and not voice_cfg.tts_muted,
        )

    async def handle_barge_in() -> None:
        orch = orchestrator_holder.get("orch")
        if orch:
            await orch.cancel_ai_runs()

    voice = VoiceEngine(
        db=db,
        broadcaster=broadcast_with_companion_cache,
        on_command=handle_voice_command,
        on_barge_in=handle_barge_in,
        has_pending_confirmation=lambda: bool(security.list_pending()),
    )
    voice_holder["voice"] = voice

    orch = AiOrchestrator(
        db=db,
        memory=memory,
        tasks=tasks,
        security=security,
        broadcaster=broadcast_with_companion_cache,
        tts_callback=voice.speak,
        tts_begin_turn=voice.begin_speech_turn,
        tts_enqueue=voice.enqueue_speech,
    )
    orchestrator_holder["orch"] = orch

    def require_auth(authorization: str | None = Header(default=None), token: str | None = Query(default=None)) -> None:
        if not expected_token:
            return
        bearer = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
        if bearer == expected_token or token == expected_token:
            return
        raise HTTPException(status_code=401, detail="Unauthorized")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        loop = asyncio.get_running_loop()
        voice.bind_loop(loop)
        # Re-arm reminders saved before the last shutdown.
        await tasks.restore_timers()
        # Never auto-enable Hey KAI / background mic on startup unless user explicitly enabled auto_start_wake_word
        cur_settings = db.get_settings()
        if cur_settings.voice.auto_start_wake_word and cur_settings.voice.background_listening:
            await voice.start_background_listening()
        elif cur_settings.voice.background_listening:
            cur_settings.voice.background_listening = False
            db.save_settings(cur_settings)
        yield
        await voice.stop_background_listening(persist=False)
        voice.stop_speaking()

    app = FastAPI(title="KAI Backend", version="1.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.db = db
    app.state.memory = memory
    app.state.tasks = tasks
    app.state.security = security
    app.state.orchestrator = orch
    app.state.voice = voice
    app.state.hub = hub

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": "1.1.0"}

    @app.get("/api/state", dependencies=[Depends(require_auth)])
    def get_bootstrap_state() -> dict[str, Any]:
        convs = db.list_conversations()
        if not convs:
            convs = [db.create_conversation("Welcome to KAI")]
        return {
            "settings": db.get_settings().model_dump(),
            "provider_catalog": PROVIDER_CATALOG,
            "configured_providers": db.list_configured_providers(),
            "projects": db.list_projects(),
            "conversations": convs,
            "tasks": db.list_tasks(limit=30),
            "pending_confirmations": security.list_pending(),
            "voice": voice.get_status(),
            "companion": latest_companion,
        }

    # --- Settings ---
    @app.get("/api/settings", dependencies=[Depends(require_auth)])
    def get_settings() -> dict[str, Any]:
        return {
            "settings": db.get_settings().model_dump(),
            "configured_providers": db.list_configured_providers(),
            "provider_catalog": PROVIDER_CATALOG,
        }

    @app.put("/api/settings", dependencies=[Depends(require_auth)])
    async def update_settings(payload: KaiFullSettings) -> dict[str, Any]:
        saved = db.save_settings(payload)
        _sync_windows_startup(saved.companion.startup_with_windows)
        await voice.apply_settings()
        await broadcast_with_companion_cache(
            {
                "type": "settings_updated",
                "settings": saved.model_dump(),
                "configured_providers": db.list_configured_providers(),
            }
        )
        return {"settings": saved.model_dump(), "configured_providers": db.list_configured_providers()}

    @app.post("/api/settings/api-key", dependencies=[Depends(require_auth)])
    async def set_api_key(payload: ApiKeyUpdate) -> dict[str, Any]:
        db.set_api_key(payload.provider, payload.api_key)
        configured = db.list_configured_providers()
        await broadcast_with_companion_cache({"type": "providers_updated", "configured_providers": configured})
        return {"ok": True, "configured_providers": configured}

    @app.get("/api/providers/{provider}/models", dependencies=[Depends(require_auth)])
    async def fetch_provider_models(provider: str) -> dict[str, Any]:
        fallback = list((PROVIDER_CATALOG.get(provider) or {}).get("models", []))
        info = PROVIDER_CATALOG.get(provider)
        if not info:
            return {"models": fallback, "live": False}
        base = info["base_url"]
        api_key = db.get_api_key(provider)
        headers: dict[str, str] = {}
        if api_key:
            if provider == "Anthropic":
                headers["x-api-key"] = api_key
                headers["anthropic-version"] = "2023-06-01"
            else:
                headers["Authorization"] = f"Bearer {api_key}"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{base}/models", headers=headers)
                if resp.status_code != 200:
                    return {"models": fallback, "live": False}
                raw_ids = [str(m.get("id", "")) for m in resp.json().get("data", []) if m.get("id")]
                # Filter non-chat models (whisper, tts/orpheus, guard, embed, clip)
                skip_tokens = ("whisper", "orpheus", "guard", "embed", "nvclip", "safety", "synthetic-video")
                chat_ids = [mid for mid in raw_ids if not any(tok in mid.lower() for tok in skip_tokens)]
                if provider == "OpenRouter":
                    # Prioritize curated models + free models at top for instant usability
                    free_top = [m for m in chat_ids if m.endswith(":free")][:25]
                    merged = list(dict.fromkeys([*fallback, *free_top, *chat_ids[:60]]))
                    return {"models": merged, "live": True}
                merged = list(dict.fromkeys([*fallback, *sorted(chat_ids)]))
                return {"models": merged, "live": True}
        except Exception:
            return {"models": fallback, "live": False}

    @app.post("/api/providers/test", dependencies=[Depends(require_auth)])
    async def test_provider_connection(payload: ProviderTestRequest) -> dict[str, Any]:
        provider = payload.provider.strip()
        model = payload.model.strip()
        api_key = payload.api_key.strip() or db.get_api_key(provider)
        if provider == "Custom" and payload.custom_base_url.strip():
            base = payload.custom_base_url.strip().rstrip("/")
        else:
            info = PROVIDER_CATALOG.get(provider) or PROVIDER_CATALOG["Groq"]
            base = info["base_url"]
        if not api_key and provider != "Ollama":
            return {"ok": False, "error": f"No API key configured for {provider}."}
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if provider == "OpenRouter":
            headers["HTTP-Referer"] = "https://kai.desktop"
            headers["X-Title"] = "KAI Desktop"
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": "Say KAI ready in 2 words."}],
                        "max_tokens": 120,
                    },
                )
                ms = round((time.perf_counter() - t0) * 1000)
                if resp.status_code >= 400:
                    return {"ok": False, "latency_ms": ms, "error": f"HTTP {resp.status_code}: {resp.text[:250]}"}
                choices = resp.json().get("choices") or []
                msg_obj = (choices[0].get("message") or {}) if choices else {}
                content = str(msg_obj.get("content") or msg_obj.get("reasoning_content") or "").strip()
                return {"ok": True, "latency_ms": ms, "reply": content or "Connected"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # --- Projects ---
    @app.get("/api/projects", dependencies=[Depends(require_auth)])
    def list_projects() -> list[dict[str, Any]]:
        return db.list_projects()

    @app.post("/api/projects", dependencies=[Depends(require_auth)])
    async def create_project(payload: ProjectCreate) -> dict[str, Any]:
        name = payload.name.strip()
        raw_path = payload.root_path.strip().strip('"')
        if not name or not raw_path:
            raise HTTPException(status_code=400, detail="Project name and folder path are required.")
        folder = Path(raw_path).expanduser()
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail="Choose an existing folder for this project.")
        norm_path = str(folder.resolve())
        proj = db.create_project(name, norm_path, payload.description)
        await broadcast_with_companion_cache({"type": "projects_updated", "projects": db.list_projects()})
        return proj

    @app.post("/api/system/pick-folder", dependencies=[Depends(require_auth)])
    async def pick_folder_dialog() -> dict[str, Any]:
        """Open a native Windows folder chooser so users can attach any project directory."""

        def _pick_sync() -> str:
            if sys.platform == "win32":
                ps_script = (
                    "Add-Type -AssemblyName System.Windows.Forms; "
                    "$owner = New-Object System.Windows.Forms.Form; "
                    "$owner.TopMost = $true; $owner.StartPosition = 'Manual'; $owner.Location = New-Object System.Drawing.Point(-32000, -32000); "
                    "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
                    "$dlg.Description = 'Select a project folder for KAI'; "
                    "$dlg.ShowNewFolderButton = $true; "
                    "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }; "
                    "$owner.Dispose()"
                )
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-STA", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    creationflags=creation_flags,
                )
                return (proc.stdout or "").strip()
            if sys.platform == "darwin":
                proc = subprocess.run(
                    ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select a project folder for KAI")'],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                return (proc.stdout or "").strip() if proc.returncode == 0 else ""
            for cmd in (
                ["zenity", "--file-selection", "--directory", "--title=Select a project folder for KAI"],
                ["kdialog", "--getexistingdirectory", str(Path.home())],
            ):
                if shutil.which(cmd[0]):
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    return (proc.stdout or "").strip() if proc.returncode == 0 else ""
            return ""

        try:
            selected = await asyncio.to_thread(_pick_sync)
        except Exception as exc:
            return {"ok": False, "cancelled": False, "error": str(exc)}
        if not selected:
            return {"ok": False, "cancelled": True, "path": "", "name": ""}
        p = Path(selected)
        return {"ok": True, "cancelled": False, "path": str(p), "name": p.name or str(p)}

    @app.delete("/api/projects/{project_id}", dependencies=[Depends(require_auth)])
    async def delete_project(project_id: str) -> dict[str, Any]:
        ok = db.delete_project(project_id)
        await broadcast_with_companion_cache({"type": "projects_updated", "projects": db.list_projects()})
        return {"ok": ok}

    # --- Conversations & Chat ---
    @app.get("/api/conversations", dependencies=[Depends(require_auth)])
    def list_conversations(q: str = "", project_id: str | None = None) -> list[dict[str, Any]]:
        return db.list_conversations(query=q, project_id=project_id)

    @app.post("/api/conversations", dependencies=[Depends(require_auth)])
    async def create_conversation(payload: ConversationCreate) -> dict[str, Any]:
        conv = db.create_conversation(payload.title, payload.project_id)
        await broadcast_with_companion_cache({"type": "conversation_created", "conversation": conv})
        return conv

    @app.patch("/api/conversations/{conversation_id}", dependencies=[Depends(require_auth)])
    async def patch_conversation(conversation_id: str, payload: ConversationPatch) -> dict[str, Any]:
        conv = db.update_conversation(
            conversation_id,
            title=payload.title,
            project_id=payload.project_id,
            clear_project=payload.clear_project,
            pinned=payload.pinned,
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        await broadcast_with_companion_cache({"type": "conversation_updated", "conversation": conv})
        return conv

    @app.delete("/api/conversations/{conversation_id}", dependencies=[Depends(require_auth)])
    async def remove_conversation(conversation_id: str) -> dict[str, Any]:
        ok = db.delete_conversation(conversation_id)
        await broadcast_with_companion_cache({"type": "conversation_deleted", "conversation_id": conversation_id})
        return {"ok": ok}

    @app.get("/api/conversations/{conversation_id}/messages", dependencies=[Depends(require_auth)])
    def list_messages(conversation_id: str) -> list[dict[str, Any]]:
        return db.list_messages(conversation_id)

    @app.post("/api/chat", dependencies=[Depends(require_auth)])
    async def post_chat(payload: ChatRequest) -> dict[str, Any]:
        cid = payload.conversation_id
        if not cid:
            convs = db.list_conversations()
            cid = convs[0]["id"] if convs else db.create_conversation("New Chat")["id"]

        voice_cfg = db.get_settings().voice
        should_speak = payload.speak_reply or (
            voice_cfg.tts_enabled and not voice_cfg.tts_muted and voice_cfg.speak_text_replies
        )

        async def _run() -> None:
            await orch.handle_user_message(
                conversation_id=cid,
                text=payload.text,
                attachments=payload.attachments,
                source=payload.source,
                speak_reply=should_speak,
            )

        asyncio.create_task(_run())
        return {"ok": True, "conversation_id": cid}

    @app.post("/api/chat/{conversation_id}/cancel", dependencies=[Depends(require_auth)])
    async def cancel_chat(conversation_id: str) -> dict[str, Any]:
        cancelled = await orch.cancel_conversation_run(conversation_id)
        voice.stop_speaking()
        return {"ok": cancelled}

    # --- Attachments & Safe Local File Preview ---
    @app.post("/api/attachments/upload", dependencies=[Depends(require_auth)])
    async def upload_attachment(
        file: UploadFile = File(...),
        content_length: int | None = Header(default=None),
    ) -> dict[str, Any]:
        if content_length is not None and content_length > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail="Attachment is too large. The limit is 25 MB.")
        att_dir = db.data_dir / "attachments"
        att_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(file.filename or "attachment").name
        dest = att_dir / f"{uuid.uuid4().hex[:8]}-{safe_name}"
        total = 0
        try:
            with dest.open("wb") as fh:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_ATTACHMENT_BYTES:
                        raise HTTPException(status_code=413, detail="Attachment is too large. The limit is 25 MB.")
                    fh.write(chunk)
        except HTTPException:
            dest.unlink(missing_ok=True)
            raise
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        ctype = file.content_type or ""
        is_image = ctype.startswith("image/") or dest.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        return {
            "id": uuid.uuid4().hex[:10],
            "name": safe_name,
            "path": str(dest),
            "mime": ctype or "application/octet-stream",
            "kind": "image" if is_image else "file",
            "size": total,
        }

    @app.get("/api/files", dependencies=[Depends(require_auth)])
    def serve_kai_file(path: str) -> FileResponse:
        target = Path(path).resolve()
        allowed_root = db.data_dir.resolve()
        try:
            target.relative_to(allowed_root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Access restricted to KAI data directory")
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(target)

    # --- Memories ---
    @app.get("/api/memories", dependencies=[Depends(require_auth)])
    def list_memories(project_id: str | None = None, q: str = "") -> list[dict[str, Any]]:
        return memory.search(query=q, project_id=project_id)

    @app.post("/api/memories", dependencies=[Depends(require_auth)])
    async def create_memory(payload: MemoryCreate) -> dict[str, Any]:
        mem = memory.remember(payload.key, payload.content, scope=payload.scope, project_id=payload.project_id, source="user")
        await broadcast_with_companion_cache({"type": "memories_updated"})
        return mem

    @app.delete("/api/memories/{memory_id}", dependencies=[Depends(require_auth)])
    async def remove_memory(memory_id: str) -> dict[str, Any]:
        ok = memory.forget(memory_id)
        await broadcast_with_companion_cache({"type": "memories_updated"})
        return {"ok": ok}

    # --- Tasks, Workflows, Confirmations & Emergency Stop ---
    @app.get("/api/tasks", dependencies=[Depends(require_auth)])
    def list_tasks(conversation_id: str | None = None, q: str = "", status: str = "all") -> list[dict[str, Any]]:
        if q.strip() or (status and status.lower() != "all"):
            return db.search_tasks(q, status=status, limit=40)
        return db.list_tasks(conversation_id=conversation_id)

    @app.get("/api/workflows", dependencies=[Depends(require_auth)])
    def list_builtin_workflows() -> dict[str, Any]:
        from .tools.workflows import list_workflows
        return list_workflows()

    # --- Multilingual Self-Training & Fine-Tuning Studio ---
    @app.get("/api/training/stats", dependencies=[Depends(require_auth)])
    def get_training_stats() -> dict[str, Any]:
        stats = db.get_training_stats()
        return {"ok": True, **stats, "gujarati_intent_model": orch.trainer.get_intent_model_status()}

    @app.get("/api/training/examples", dependencies=[Depends(require_auth)])
    def list_training_examples(language: str = "", q: str = "", limit: int = 100) -> list[dict[str, Any]]:
        return db.list_training_examples(language=language, query=q, limit=limit)

    @app.post("/api/training/teach", dependencies=[Depends(require_auth)])
    def teach_phrase_api(payload: TeachPhraseRequest) -> dict[str, Any]:
        return orch.trainer.teach_phrase(
            utterance=payload.utterance,
            tool_name=payload.tool_name,
            arguments=payload.arguments,
            normalized_intent=payload.normalized_intent,
            language=payload.language,
            assistant_reply=payload.assistant_reply,
        )

    @app.post("/api/training/generate", dependencies=[Depends(require_auth)])
    async def generate_training_api(payload: TrainGenerateRequest) -> dict[str, Any]:
        return await orch.tools.execute(
            "train_kai_from_ai",
            {
                "topic": payload.topic,
                "languages": payload.languages,
                "count": payload.count,
                "source": payload.source,
            },
        )

    @app.post("/api/training/export", dependencies=[Depends(require_auth)])
    async def export_training_api(payload: ExportFinetuneRequest | None = None) -> dict[str, Any]:
        fmt = payload.format if payload else "all"
        return orch.trainer.export_finetune_bundle(export_format=fmt)

    @app.post("/api/training/import-intent-model", dependencies=[Depends(require_auth)])
    async def import_intent_model_api(payload: ImportIntentModelRequest) -> dict[str, Any]:
        return orch.trainer.import_gujarati_intent_model(payload.model_dump())

    @app.post("/api/training/train-gujarati-local", dependencies=[Depends(require_auth)])
    async def train_gujarati_local_api(payload: TrainLocalGujaratiRequest | None = None) -> dict[str, Any]:
        req = payload or TrainLocalGujaratiRequest()
        res = orch.trainer.train_local_gujarati_classifier(
            epochs=req.epochs,
            lr=req.lr,
            l2=req.l2,
        )
        return {**res, "gujarati_intent_model": orch.trainer.get_intent_model_status()}

    @app.post("/api/training/train-browser", dependencies=[Depends(require_auth)])
    async def train_browser_corpus_api(payload: TrainBrowserCorpusRequest | None = None) -> dict[str, Any]:
        req = payload or TrainBrowserCorpusRequest()
        res = await orch.trainer.train_from_browser_corpus(
            include_github=req.include_github,
            include_wikipedia=req.include_wikipedia,
            include_lexicon=req.include_lexicon,
            open_browser=req.open_browser,
            browser_url=req.browser_url,
            lexicon=orch.lexicon,
        )
        return {**res, "gujarati_intent_model": orch.trainer.get_intent_model_status()}

    @app.post("/api/tasks/{task_id}/cancel", dependencies=[Depends(require_auth)])
    async def cancel_task(task_id: str) -> dict[str, Any]:
        ok = await tasks.cancel_task(task_id)
        return {"ok": ok}

    @app.post("/api/tasks/{task_id}/pause", dependencies=[Depends(require_auth)])
    async def pause_task(task_id: str) -> dict[str, Any]:
        task = await tasks.pause_task(task_id)
        return {"ok": task is not None, "task": task}

    @app.post("/api/tasks/{task_id}/resume", dependencies=[Depends(require_auth)])
    async def resume_task(task_id: str) -> dict[str, Any]:
        task = await tasks.resume_task(task_id)
        return {"ok": task is not None, "task": task}

    @app.post("/api/tasks/cancel-all", dependencies=[Depends(require_auth)])
    async def cancel_all_tasks() -> dict[str, Any]:
        count = await tasks.cancel_all()
        return {"ok": True, "cancelled": count}

    @app.delete("/api/tasks/completed", dependencies=[Depends(require_auth)])
    async def clear_completed_tasks() -> dict[str, Any]:
        removed = await tasks.clear_completed()
        return {"ok": True, "removed": removed}

    @app.delete("/api/tasks/{task_id}", dependencies=[Depends(require_auth)])
    async def delete_task_api(task_id: str) -> dict[str, Any]:
        deleted = await tasks.delete_task(task_id)
        return {"ok": deleted}

    @app.post("/api/confirmations/{confirmation_id}/resolve", dependencies=[Depends(require_auth)])
    def resolve_confirmation(confirmation_id: str, payload: ConfirmationResolve) -> dict[str, Any]:
        ok = security.resolve_confirmation(
            confirmation_id,
            payload.approved,
            payload.edited_payload,
            payload.reason,
            approve_all_for_task=payload.approve_all_for_task,
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Confirmation request not found or already resolved")
        return {"ok": True}

    @app.post("/api/emergency-stop", dependencies=[Depends(require_auth)])
    async def emergency_stop() -> dict[str, Any]:
        security.trigger_emergency_stop()
        await orch.cancel_all_runs()
        voice.stop_speaking()
        await voice.stop_live_voice()
        await voice.stop_background_listening()
        await broadcast_with_companion_cache(
            {
                "type": "companion_status",
                "state": "idle",
                "message": "Emergency stop activated. All tasks and audio stopped.",
            }
        )
        return {"ok": True}

    # --- Voice Endpoints ---
    @app.get("/api/voice/status", dependencies=[Depends(require_auth)])
    def voice_status() -> dict[str, Any]:
        return voice.get_status()

    @app.get("/api/voice/health", dependencies=[Depends(require_auth)])
    def voice_health(probe: bool = False) -> dict[str, Any]:
        return voice.check_audio_permissions(probe_stream=probe)

    @app.post("/api/voice/test-mic", dependencies=[Depends(require_auth)])
    async def voice_test_mic() -> dict[str, Any]:
        res = await asyncio.to_thread(voice.test_microphone)
        if res.get("permission_required"):
            await broadcast_with_companion_cache(
                {
                    "type": "permission_required",
                    "kind": "microphone",
                    "reason": res.get("reason") or "Microphone permission is required.",
                    "health": res,
                }
            )
        return res

    @app.get("/api/voice/devices", dependencies=[Depends(require_auth)])
    def voice_devices() -> list[dict[str, Any]]:
        return voice.list_input_devices()

    @app.get("/api/voice/voices", dependencies=[Depends(require_auth)])
    def voice_list() -> list[dict[str, str]]:
        return voice.list_voices()

    @app.post("/api/voice/live/start", dependencies=[Depends(require_auth)])
    async def voice_live_start() -> dict[str, Any]:
        return await voice.start_live_voice()

    @app.post("/api/voice/live/stop", dependencies=[Depends(require_auth)])
    async def voice_live_stop() -> dict[str, Any]:
        return await voice.stop_live_voice()

    @app.post("/api/voice/live/toggle", dependencies=[Depends(require_auth)])
    async def voice_live_toggle() -> dict[str, Any]:
        return await voice.toggle_live_voice()

    @app.post("/api/voice/background/start", dependencies=[Depends(require_auth)])
    async def voice_bg_start() -> dict[str, Any]:
        return await voice.start_background_listening()

    @app.post("/api/voice/background/stop", dependencies=[Depends(require_auth)])
    async def voice_bg_stop() -> dict[str, Any]:
        s = db.get_settings()
        s.voice.background_listening = False
        db.save_settings(s)
        res = await voice.stop_background_listening()
        await broadcast_with_companion_cache({"type": "settings_updated", "settings": s.model_dump(), "configured_providers": db.list_configured_providers()})
        return res

    @app.post("/api/voice/ptt/start", dependencies=[Depends(require_auth)])
    async def voice_ptt_start() -> dict[str, Any]:
        return await voice.start_push_to_talk()

    @app.post("/api/voice/ptt/stop", dependencies=[Depends(require_auth)])
    async def voice_ptt_stop() -> dict[str, Any]:
        return await voice.stop_push_to_talk()

    @app.post("/api/voice/speak/stop", dependencies=[Depends(require_auth)])
    async def voice_speak_stop() -> dict[str, Any]:
        voice.stop_speaking()
        await broadcast_with_companion_cache({"type": "voice_status", "status": voice.get_status()})
        return {"ok": True}

    @app.post("/api/voice/test-speak", dependencies=[Depends(require_auth)])
    async def voice_test_speak(payload: VoiceTestSpeakRequest | None = None) -> dict[str, Any]:
        req = payload or VoiceTestSpeakRequest()
        s = db.get_settings()
        if req.voice.strip():
            if req.voice.startswith("gu-IN-"):
                s.voice.gujarati_tts_voice = req.voice.strip()
            else:
                s.voice.tts_voice = req.voice.strip()
        was_muted = s.voice.tts_muted
        if was_muted:
            s.voice.tts_muted = False
        s.voice.tts_enabled = True
        db.save_settings(s)
        await broadcast_with_companion_cache(
            {"type": "settings_updated", "settings": s.model_dump(), "configured_providers": db.list_configured_providers()}
        )
        await voice.speak(req.text, lang_hint=req.lang_hint)
        return {"ok": True, "text": req.text, "status": voice.get_status()}

    @app.post("/api/voice/mute", dependencies=[Depends(require_auth)])
    async def voice_toggle_mute(muted: bool | None = None) -> dict[str, Any]:
        s = db.get_settings()
        s.voice.tts_muted = (not s.voice.tts_muted) if muted is None else bool(muted)
        if s.voice.tts_muted:
            voice.stop_speaking()
        db.save_settings(s)
        await broadcast_with_companion_cache({"type": "settings_updated", "settings": s.model_dump(), "configured_providers": db.list_configured_providers()})
        await broadcast_with_companion_cache({"type": "voice_status", "status": voice.get_status()})
        return voice.get_status()

    @app.post("/api/companion/state", dependencies=[Depends(require_auth)])
    async def set_companion_state(payload: CompanionStatusPayload) -> dict[str, Any]:
        await broadcast_with_companion_cache(
            {
                "type": "companion_status",
                "state": payload.state,
                "message": payload.message,
            }
        )
        return latest_companion

    # --- WebSocket Events ---
    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket, token: str | None = Query(default=None)) -> None:
        if expected_token and token != expected_token:
            await websocket.close(code=1008)
            return
        await hub.connect(websocket)
        try:
            await websocket.send_json({"type": "connected", "companion": latest_companion, "voice": voice.get_status()})
            while True:
                # Keepalive / optional ping
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
        except WebSocketDisconnect:
            pass
        finally:
            await hub.disconnect(websocket)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="KAI Python Backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("KAI_PORT", "18420")))
    args = parser.parse_args()
    app = create_app()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
