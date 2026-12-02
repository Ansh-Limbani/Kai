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
