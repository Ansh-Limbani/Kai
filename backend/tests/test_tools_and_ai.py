from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kai_backend.ai_orchestrator import AiOrchestrator
from kai_backend.config import KaiFullSettings
from kai_backend.database import Database
from kai_backend.memory import MemoryManager
from kai_backend.security import SecurityGate
from kai_backend.tasks import TaskManager
from kai_backend.tools.antigravity import prepare_antigravity_prompt
from kai_backend.tools.computer_control import capture_screenshot, list_windows, read_screen
from kai_backend.tools.filesystem import (
    create_directory,
    move_path_verified,
    read_text_file,
    rename_path_verified,
    resolve_project_or_path,
)


def test_windows_native_list_windows_and_screenshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KAI_DATA_DIR", str(tmp_path))
    wins = list_windows()
    assert isinstance(wins, list)
    shot = capture_screenshot("desktop")
    assert "ok" in shot
    if shot["ok"]:
        assert Path(shot["path"]).exists()
        assert shot["width"] > 0 and shot["height"] > 0
    else:
        assert "error" in shot


@pytest.mark.asyncio
async def test_windows_read_screen_runs_cleanly() -> None:
    res = await read_screen()
    assert "ok" in res
    if res["ok"]:
        assert "window_title" in res
        assert isinstance(res["elements"], list)


@pytest.mark.asyncio
async def test_filesystem_create_move_rename_and_read(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)

    d = create_directory(str(tmp_path / "alpha"))
    assert d["ok"] is True
    file_a = tmp_path / "alpha" / "hello.txt"
    file_a.write_text("line1\nline2\nline3", encoding="utf-8")

    read_res = read_text_file(str(file_a), start_line=2, max_lines=2)
    assert read_res["ok"] is True
    assert "2: line2" in read_res["content"]

    # Test rename with confirmation
    async def approve_next() -> None:
        while not sec.list_pending():
            await asyncio.sleep(0.01)
        sec.resolve_confirmation(sec.list_pending()[0]["id"], approved=True)

    t1 = asyncio.create_task(approve_next())
    ren = await rename_path_verified(str(file_a), "world.txt", security=sec)
    await t1
    assert ren["ok"] is True
    assert (tmp_path / "alpha" / "world.txt").exists()

    # Test move with confirmation
    dest_dir = tmp_path / "beta"
    dest_dir.mkdir()
    t2 = asyncio.create_task(approve_next())
    mov = await move_path_verified(str(tmp_path / "alpha" / "world.txt"), str(dest_dir), task_manager=tasks, security=sec, memory=mem)
    await t2
    assert mov["ok"] is True
    assert (dest_dir / "world.txt").exists()


@pytest.mark.asyncio
async def test_prepare_antigravity_prompt_inspects_project(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    proj_dir = tmp_path / "Needora"
    (proj_dir / "src" / "app").mkdir(parents=True)
    (proj_dir / "package.json").write_text('{"name":"needora","dependencies":{"next":"16.0.0"}}', encoding="utf-8")
    (proj_dir / "src" / "app" / "page.tsx").write_text("export default function Home() {}", encoding="utf-8")
    db.create_project("Needora", str(proj_dir), "Needora frontend")

    resolved = resolve_project_or_path("Needora", mem)
    assert resolved == proj_dir.resolve()

    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    captured_instruction = ""

    async def fake_compose(instr: str) -> str:
        nonlocal captured_instruction
        captured_instruction = instr
        return "Build the Needora Next.js 16 homepage in src/app/page.tsx with responsive hero and catalog grid."

    res = await prepare_antigravity_prompt(
        "build the Needora homepage",
        project_name_or_path="Needora",
        memory=mem,
        ai_compose=fake_compose,
        task_manager=tasks,
    )
    assert res["ok"] is True
    assert "Needora" in captured_instruction
    assert "src\\app\\page.tsx" in captured_instruction or "src/app/page.tsx" in captured_instruction
    assert "Needora Next.js 16 homepage" in res["prompt"]


@pytest.mark.asyncio
async def test_orchestrator_shared_conversation_and_emergency_stop(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)

    conv = db.create_conversation("Companion Chat")
    msg = await orch.handle_user_message(conversation_id=conv["id"], text="help", source="companion")
    assert "KAI" in msg["content"]

    all_msgs = db.list_messages(conv["id"])
    assert len(all_msgs) == 2
    assert all_msgs[0]["source"] == "companion"

    # Verify emergency stop cancels pending confirmation cleanly
    pending_task = asyncio.create_task(
        sec.request_confirmation(tool_name="copy_path", title="Confirm", description="Test", conversation_id=conv["id"])
    )
    await asyncio.sleep(0.05)
    sec.trigger_emergency_stop()
    res = await pending_task
    assert res["approved"] is False
    assert "Emergency stop" in res["reason"]


@pytest.mark.asyncio
async def test_fast_path_needora_copy_and_streaming_mock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)

    needora_src = tmp_path / "Needora"
    needora_src.mkdir()
    (needora_src / "README.md").write_text("# Needora", encoding="utf-8")
    db.create_project("Needora", str(needora_src))

    dst_parent = tmp_path / "TargetDrive"
    dst_parent.mkdir()
    conv = db.create_conversation("Voice Session")

    async def approve() -> None:
        while not sec.list_pending():
            await asyncio.sleep(0.01)
        sec.resolve_confirmation(sec.list_pending()[0]["id"], approved=True)

    t = asyncio.create_task(approve())
    msg = await orch.handle_user_message(
        conversation_id=conv["id"],
        text=f"copy Needora from D: to {dst_parent}",
        source="voice",
    )
    await t
    assert "Copied and verified" in msg["content"]
    assert (dst_parent / "Needora" / "README.md").exists()

    # Verify streaming path using mocked SSE response
    db.set_api_key("Groq", "gsk_mocked_for_test")

    class _FakeStreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"Hello "}}]}'
            yield 'data: {"choices":[{"delta":{"content":"from KAI!"}}]}'
            yield "data: [DONE]"

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _FakeClient)
    streamed = await orch.handle_user_message(conversation_id=conv["id"], text="Summarize what Needora does", source="main")
    assert streamed["content"] == "Hello from KAI!"
    assert any(e.get("type") == "chat_stream_delta" for e in events)


@pytest.mark.asyncio
async def test_streaming_sentence_tts_and_tool_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.config import PROVIDER_CATALOG

    assert "nvidia/nemotron-3.5-lightning-30b-a3b" in PROVIDER_CATALOG["NVIDIA"]["models"]
    assert "nvidia/nemotron-3.5-lightning:free" in PROVIDER_CATALOG["OpenRouter"]["models"]

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    spoken_chunks: list[tuple[str, int]] = []
    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(
        db=db,
        memory=mem,
        tasks=tasks,
        security=sec,
        broadcaster=cap,
        tts_begin_turn=lambda: 7,
        tts_enqueue=lambda txt, ep: spoken_chunks.append((txt, ep)),
    )
    db.set_api_key("OpenRouter", "sk-or-test")
    s = db.get_settings()
    s.ai.provider = "OpenRouter"
    s.ai.model = "google/gemma-4-31b-it:free"
    db.save_settings(s)

    seen_tools_flags: list[bool] = []

    class _StreamResp:
        def __init__(self, has_tools: bool) -> None:
            self.has_tools = has_tools
            self.status_code = 400 if has_tools else 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self) -> bytes:
            return b'{"error":"Tool calling is not supported on this model"}'

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"First sentence is ready! "}}]}'
            yield 'data: {"choices":[{"delta":{"content":"Second sentence follows."}}]}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, _method, _url, headers=None, json=None):
            has_tools = "tools" in (json or {})
            seen_tools_flags.append(has_tools)
            return _StreamResp(has_tools)

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _Client)
    conv = db.create_conversation("Voice Test")
    msg = await orch.handle_user_message(
        conversation_id=conv["id"],
        text="Explain quickly",
        source="voice",
        speak_reply=True,
    )
    assert seen_tools_flags == [True, False]
    assert "First sentence is ready!" in msg["content"]
    assert len(spoken_chunks) >= 2
    assert all(ep == 7 for _, ep in spoken_chunks)

