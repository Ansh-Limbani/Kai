from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kai_backend.config import (
    KaiFullSettings,
    PermissionProfile,
    dpapi_protect,
    dpapi_unprotect,
)
from kai_backend.database import Database
from kai_backend.main import create_app
from kai_backend.memory import MemoryManager
from kai_backend.security import SecurityGate, check_permission, is_shell_command_blocked
from kai_backend.tasks import TaskManager
from kai_backend.tools.filesystem import copy_path_verified, inspect_project_dir, search_files
from kai_backend.voice.wake_word import WakeWordGate


def test_dpapi_roundtrip_and_legacy_migration(tmp_path: Path) -> None:
    secret = "gsk_test_roundtrip_secret_value"
    protected = dpapi_protect(secret.encode("utf-8"))
    assert dpapi_unprotect(protected).decode("utf-8") == secret

    # Simulate legacy .NET WPF settings.bin protected by Windows DPAPI
    legacy = {
        "Provider": {"Provider": "Groq", "Model": "llama-3.3-70b-versatile", "ApiKey": secret},
        "Permissions": {
            "AllowApplicationLaunch": True,
            "AllowFileOperations": True,
            "AllowBrowserOpen": False,
            "AllowShellCommands": True,
            "AllowElevatedOperations": False,
        },
    }
    (tmp_path / "settings.bin").write_bytes(dpapi_protect(json.dumps(legacy).encode("utf-8")))

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    settings = db.get_settings()
    assert settings.ai.provider == "Groq"
    # Retired llama-3.3-70b-versatile auto-upgrades to active Groq default model
    assert settings.ai.model == "openai/gpt-oss-20b"
    assert settings.permissions.allow_browser_open is False
    assert settings.permissions.allow_shell_commands is True
    assert db.get_api_key("Groq") == secret
    # Privacy check: background mic listener defaults to OFF even after migration
    assert settings.voice.background_listening is False
    assert settings.voice.speak_text_replies is True


def test_conversations_projects_memories_crud(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)

    proj = db.create_project("Needora", str(tmp_path / "Needora"), "E-commerce app")
    conv = db.create_conversation("Build homepage", project_id=proj["id"])
    db.add_message(conv["id"], "user", "Let's design the hero section", source="companion")
    db.add_message(conv["id"], "assistant", "Here is the layout plan", source="main")

    results = db.list_conversations(query="hero", project_id=proj["id"])
    assert len(results) == 1
    assert results[0]["message_count"] == 2

    mem.remember("framework", "Next.js 16 + Tailwind CSS", scope="project", project_id=proj["id"])
    ctx = mem.build_context_block(project_id=proj["id"])
    assert "Needora" in ctx
    assert "Next.js 16" in ctx


def test_security_permissions_and_blocklist() -> None:
    assert is_shell_command_blocked("shutdown /s /t 0")
    assert is_shell_command_blocked("rm -rf /")
    assert is_shell_command_blocked("format C:")
    assert not is_shell_command_blocked("git status")

    perms = PermissionProfile(allow_file_operations=False, allow_shell_commands=False)
    assert check_permission("copy_path", perms) is not None
    assert check_permission("run_shell_command", perms) is not None
    assert check_permission("launch_application", perms) is None


def test_wake_word_gate_states() -> None:
    gate = WakeWordGate("hey kai", sensitivity=0.65)
    assert gate.accept("open notepad").kind == "ignored"

    w = gate.accept("Hey KAI")
    assert w.kind == "wake_word"
    assert gate.is_awake is True

    cmd = gate.accept("open my Needora project")
    assert cmd.kind == "command"
    assert cmd.command == "open my Needora project"
    assert gate.is_awake is False

    inline = gate.accept("Hey Kay, copy Needora from D drive to C drive")
    assert inline.kind == "command"
    assert inline.command == "copy Needora from D drive to C drive"

    gate.accept("hey kai")
    assert gate.accept("stop listening").kind == "sleep"
    assert gate.is_awake is False


@pytest.mark.asyncio
async def test_verified_directory_copy_and_task_sync(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def capture(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, capture)
    security = SecurityGate(db, capture)

    src_dir = tmp_path / "src_proj" / "Needora"
    (src_dir / "src").mkdir(parents=True)
    (src_dir / "package.json").write_text('{"name":"needora"}', encoding="utf-8")
    (src_dir / "src" / "page.tsx").write_text("export default function Page() { return null; }", encoding="utf-8")
    dst_root = tmp_path / "C_drive"
    dst_root.mkdir()

    async def auto_approve() -> None:
        while not security.list_pending():
            await asyncio.sleep(0.02)
        cid = security.list_pending()[0]["id"]
        security.resolve_confirmation(cid, approved=True)

    approver = asyncio.create_task(auto_approve())
    result = await copy_path_verified(
        str(src_dir),
        str(dst_root),
        task_manager=tasks,
        security=security,
        memory=mem,
    )
    await approver

    assert result["ok"] is True
    assert result["verified_files"] == 2
    assert (dst_root / "Needora" / "src" / "page.tsx").exists()

    bubbles = [e for e in events if e.get("type") == "companion_status"]
    assert any(b.get("state") == "working" for b in bubbles)
    assert any(b.get("state") == "success" and "copied" in b.get("message", "").lower() for b in bubbles)

    # Verify search & inspect helpers
    found = search_files("page", root=str(dst_root))
    assert any("page.tsx" in item["name"] for item in found)
    inspected = inspect_project_dir(dst_root / "Needora")
    assert inspected["exists"] is True
    assert "package.json" in inspected["key_configs"]


def test_api_auth_and_shared_state(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path, api_token="secret-token-123")
    with TestClient(app) as client:
        # Unauthenticated request is rejected
        unauth = client.get("/api/state")
        assert unauth.status_code == 401

        headers = {"Authorization": "Bearer secret-token-123"}
        state_resp = client.get("/api/state", headers=headers)
        assert state_resp.status_code == 200
        body = state_resp.json()
        assert body["voice"]["background_listening"] is False
        assert len(body["conversations"]) >= 1

        # Settings update works without restart
        settings = KaiFullSettings.model_validate(body["settings"])
        settings.companion.size = 112
        settings.companion.animation_intensity = "lively"
        put_resp = client.put("/api/settings", headers=headers, json=settings.model_dump())
        assert put_resp.status_code == 200
        assert put_resp.json()["settings"]["companion"]["size"] == 112


def test_local_api_hardening_for_cors_and_attachments(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from kai_backend.main import MAX_ATTACHMENT_BYTES, create_app

    app = create_app(data_dir=tmp_path, api_token="local-token")
    with TestClient(app) as client:
        evil_preflight = client.options(
            "/api/state",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert evil_preflight.headers.get("access-control-allow-origin") is None

        allowed_preflight = client.options(
            "/api/state",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert allowed_preflight.status_code == 200
        assert allowed_preflight.headers.get("access-control-allow-origin") == "http://tauri.localhost"

        oversized = client.post(
            "/api/attachments/upload",
            headers={
                "Authorization": "Bearer local-token",
                "Content-Length": str(MAX_ATTACHMENT_BYTES + 1),
            },
            files={"file": ("large.txt", b"not actually large", "text/plain")},
        )
        assert oversized.status_code == 413
        assert list((tmp_path / "attachments").glob("*")) == []

        small = client.post(
            "/api/attachments/upload",
            headers={"Authorization": "Bearer local-token"},
            files={"file": ("notes.txt", b"safe attachment", "text/plain")},
        )
        assert small.status_code == 200
        assert small.json()["size"] == len(b"safe attachment")


def test_hey_kai_never_auto_starts_without_explicit_opt_in_and_syncs_stop(tmp_path: Path) -> None:
    from kai_backend.main import create_app

    # Simulate stale DB where background_listening was left True from an earlier session
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.voice.background_listening = True
    s.voice.auto_start_wake_word = False
    db.save_settings(s)

    app = create_app(data_dir=tmp_path, api_token="tok-wake")
    with TestClient(app) as client:
        hdrs = {"Authorization": "Bearer tok-wake"}
        st = client.get("/api/state", headers=hdrs).json()
        assert st["voice"]["background_listening"] is False
        assert st["settings"]["voice"]["background_listening"] is False
        assert st["voice"]["mic_active"] is False

        # Emergency stop persists background_listening=False
        s2 = KaiFullSettings.model_validate(st["settings"])
        s2.voice.background_listening = True
        db.save_settings(s2)
        em = client.post("/api/emergency-stop", headers=hdrs)
        assert em.status_code == 200
        assert db.get_settings().voice.background_listening is False


@pytest.mark.asyncio
async def test_ai_short_spoken_summary_and_gujarati_voice_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.voice.engine import VoiceEngine

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))

    spoken_calls: list[tuple[str, str]] = []

    async def fake_tts(txt: str, *, lang_hint: str = "") -> None:
        spoken_calls.append((txt, lang_hint))

    orch = AiOrchestrator(
        db=db,
        memory=mem,
        tasks=tasks,
        security=sec,
        broadcaster=lambda _e: asyncio.sleep(0),
        tts_callback=fake_tts,
    )
    # Bundled pre-trained Gujarati intent model is loaded automatically on fresh DB
    assert orch.trainer.get_intent_model_status()["loaded"] is True

    # Voice selection chooses Gujarati neural voice for Gujarati script and Gujlish lang_hint
    assert VoiceEngine._pick_voice_for_text("તમારું કામ થઈ ગયું છે.", "en-US-AriaNeural") == "gu-IN-DhwaniNeural"
    assert VoiceEngine._pick_voice_for_text("Chrome kholi didhu chhe.", "en-US-AriaNeural", lang_hint="gujlish", gujarati_voice="gu-IN-NiranjanNeural") == "gu-IN-NiranjanNeural"

    # Long completed task reply gets condensed via AI into 1 short spoken sentence
    db.set_api_key("Groq", "gsk_mock_summary")

    class _MockResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {"message": {"content": "I inspected your Needora project and fixed the failing API route."}}
                ]
            }

    class _MockClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return _MockResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _MockClient)
    long_reply = (
        "I inspected your entire Needora backend repository across 18 TypeScript files, verified the Prisma schema, "
        "fixed three missing validation checks in route.ts, updated the unit test suite, and confirmed all 42 checks pass.\n"
        "- File 1: D:\\projects\\Needora\\src\\app\\api\\route.ts\n"
        "- File 2: D:\\projects\\Needora\\tests\\api.test.ts"
    )
    short_spoken = await orch._summarize_for_speech(
        user_text="check and fix Needora API",
        reply_text=long_reply,
        user_lang="en",
        tool_records=[{"name": "inspect_project", "result": {"ok": True}}],
    )
    assert short_spoken == "I inspected your Needora project and fixed the failing API route."
    assert len(short_spoken) < 120
