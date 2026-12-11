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


@pytest.mark.asyncio
async def test_long_conversation_uses_latest_messages_and_strips_think(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    db.set_api_key("Groq", "gsk_mocked")

    conv = db.create_conversation("Long Chat")
    for idx in range(1, 51):
        role = "user" if idx % 2 == 1 else "assistant"
        db.add_message(conv["id"], role, f"message number {idx}")

    # Verify DB returns latest 20 in ascending chronological order
    latest = db.list_messages(conv["id"], limit=20)
    assert len(latest) == 20
    assert latest[0]["content"] == "message number 31"
    assert latest[-1]["content"] == "message number 50"

    captured_payloads: list[dict] = []

    class _StreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"<think>check math</think>4"}}]}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, _method, _url, headers=None, json=None):
            captured_payloads.append(json or {})
            return _StreamResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _Client)
    reply = await orch.handle_user_message(conversation_id=conv["id"], text="What is 2 + 2?", source="main")
    assert reply["content"] == "4"
    sent_msgs = captured_payloads[-1]["messages"]
    assert sent_msgs[-1]["role"] == "user"
    assert sent_msgs[-1]["content"] == "What is 2 + 2?"
    assert all("message number 1" != m.get("content") for m in sent_msgs)


@pytest.mark.asyncio
async def test_tool_use_failed_retry_and_text_tool_call_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    db.set_api_key("Groq", "gsk_mocked")

    call_count = 0
    seen_payloads: list[dict] = []

    class _StreamResp:
        def __init__(self, idx: int) -> None:
            self.idx = idx
            self.status_code = 400 if idx == 1 else 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self) -> bytes:
            return b'{"error":{"message":"Failed to call a function.","code":"tool_use_failed"}}'

        async def aiter_lines(self):
            if self.idx == 2:
                yield 'data: {"choices":[{"delta":{"content":"<tool_call>{\\"name\\": \\"list_running_apps\\", \\"arguments\\": {}}</tool_call>"}}]}'
            else:
                yield 'data: {"choices":[{"delta":{"content":"Checked running apps."}}]}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, _method, _url, headers=None, json=None):
            nonlocal call_count
            call_count += 1
            seen_payloads.append(json or {})
            return _StreamResp(call_count)

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _Client)
    monkeypatch.setattr(
        "kai_backend.tools.apps.list_running_apps",
        lambda q="": {"ok": True, "apps": [{"process": "Code.exe", "pids": [101], "has_window": True, "windows": []}], "count": 1},
    )
    # Rebind imported symbol inside registry module
    monkeypatch.setattr(
        "kai_backend.tools.registry.list_running_apps",
        lambda q="": {"ok": True, "apps": [{"process": "Code.exe", "pids": [101], "has_window": True, "windows": []}], "count": 1},
    )

    conv = db.create_conversation("Recovery")
    msg = await orch.handle_user_message(conversation_id=conv["id"], text="focus on running apps", source="main")
    # Ensure "focus on ..." was NOT hijacked by fast-path and retry kept tools enabled
    assert call_count == 3
    assert "tools" in seen_payloads[1]
    assert msg["tool_calls"][0]["name"] == "list_running_apps"
    assert msg["content"] == "Checked running apps."


def test_app_catalog_and_launch_desktop_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.tools import apps
    from kai_backend.tools.app_catalog import clean_app_query, lookup_app_spec, score_name_match

    cleaned, hints = clean_app_query("OpenChat GPT as desktop app")
    assert hints["wants_desktop"] is True
    assert lookup_app_spec("ChatGPT desktop app").id == "chatgpt"
    assert lookup_app_spec("OpenChat GPT").id == "chatgpt"
    assert lookup_app_spec("vs code").id == "vscode"
    assert score_name_match("discord", "Discord") > score_name_match("discord", "Uninstall Discord")

    launched_cmds: list[list[str]] = []
    opened_urls: list[str] = []

    class _FakeProc:
        def poll(self):
            return None

    monkeypatch.setattr("kai_backend.tools.apps._get_shortcut_apps", lambda refresh=False: [("Uninstall ChatGPT", "C:/bad.lnk")])
    monkeypatch.setattr("kai_backend.tools.apps._get_app_paths_exes", lambda refresh=False: {})
    monkeypatch.setattr(
        "kai_backend.tools.apps._get_installed_uwp_apps",
        lambda refresh=False: [("ChatGPT", "OpenAI.Codex_2p2nqsd0c76g0!App"), ("Antigravity", "electron.app.Antigravity")],
    )
    monkeypatch.setattr("kai_backend.tools.apps._find_windows", lambda target: [])
    monkeypatch.setattr("kai_backend.tools.apps.subprocess.Popen", lambda args, **kw: launched_cmds.append(list(args)) or _FakeProc())
    monkeypatch.setattr("kai_backend.tools.apps.open_url", lambda url: opened_urls.append(url) or {"ok": True, "url": url, "message": f"Opened {url}"})

    # Desktop app takes priority over web URL
    res = apps.launch_application("chatgpt")
    assert res["ok"] is True
    assert launched_cmds[-1] == ["explorer.exe", "shell:AppsFolder\\OpenAI.Codex_2p2nqsd0c76g0!App"]
    assert opened_urls == []

    # Explicit web hint uses web fallback
    res_web = apps.launch_application("chatgpt in browser")
    assert res_web["ok"] is True
    assert opened_urls[-1] == "https://chatgpt.com/"


@pytest.mark.asyncio
async def test_close_application_safety_verification_and_permission_toggle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.tools import apps

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    sec = SecurityGate(db, cap)

    # No matching window/process -> returns ok=False immediately without confirmation
    monkeypatch.setattr("kai_backend.tools.apps._find_windows", lambda target: [])
    monkeypatch.setattr("kai_backend.tools.apps.list_running_processes", lambda: [{"pid": 100, "parent_pid": 4, "name": "explorer.exe"}])
    res_none = await apps.close_application("nonexistent_app_xyz", security=sec)
    assert res_none["ok"] is False
    assert len(events) == 0

    # Protected OS process explorer.exe cannot be terminated
    res_prot = await apps.close_application("explorer", force=True, security=sec)
    assert res_prot["ok"] is False

    # Turn off confirm_external_actions -> graceful close auto-approves & verifies closed window
    settings = db.get_settings()
    settings.permissions.confirm_external_actions = False
    db.save_settings(settings)

    posted: list[int] = []
    window_alive = {"v": True}

    monkeypatch.setattr(
        "kai_backend.tools.apps._find_windows",
        lambda target: [{"hwnd": 9991, "title": "Untitled - Notepad", "pid": 4321, "real_pid": 4321, "process": "notepad.exe", "real_process": "notepad.exe"}],
    )
    monkeypatch.setattr("kai_backend.tools.apps.win32gui.PostMessage", lambda hwnd, msg, wp, lp: posted.append(hwnd) or window_alive.update(v=False))
    monkeypatch.setattr("kai_backend.tools.apps.win32gui.IsWindow", lambda hwnd: window_alive["v"])
    monkeypatch.setattr("kai_backend.tools.apps.win32gui.IsWindowVisible", lambda hwnd: window_alive["v"])

    res_close = await apps.close_application("notepad", force=False, security=sec)
    assert res_close["ok"] is True
    assert res_close["closed_windows"] == 1
    assert posted == [9991]
    assert len(sec.list_pending()) == 0


@pytest.mark.asyncio
async def test_control_window_snap_minimize_others_and_compound_routing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.tools import computer_control as cc

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    settings = db.get_settings()
    settings.permissions.confirm_external_actions = False
    db.save_settings(settings)

    fake_wins = [
        {"hwnd": 101, "title": "main.py - Visual Studio Code", "pid": 11, "real_pid": 11, "process": "Code.exe", "real_process": "Code.exe", "class_name": "Chrome_WidgetWin_1", "minimized": False, "maximized": False, "state": "normal", "is_active": True, "z_order": 0},
        {"hwnd": 202, "title": "Untitled - Notepad", "pid": 22, "real_pid": 22, "process": "notepad.exe", "real_process": "notepad.exe", "class_name": "Notepad", "minimized": False, "maximized": False, "state": "normal", "is_active": False, "z_order": 1},
    ]
    moved: list[tuple[int, int, int, int, int]] = []
    shown: list[tuple[int, int]] = []

    monkeypatch.setattr("kai_backend.tools.computer_control.list_windows", lambda **kw: list(fake_wins))
    monkeypatch.setattr("kai_backend.tools.computer_control._get_monitor_work_area", lambda hwnd: (0, 0, 1920, 1040))
    monkeypatch.setattr("kai_backend.tools.computer_control._is_iconic", lambda hwnd: False)
    monkeypatch.setattr("kai_backend.tools.computer_control._is_zoomed", lambda hwnd: False)
    monkeypatch.setattr("kai_backend.tools.computer_control.win32gui.MoveWindow", lambda hwnd, x, y, w, h, repaint: moved.append((hwnd, x, y, w, h)))
    monkeypatch.setattr("kai_backend.tools.computer_control.win32gui.ShowWindow", lambda hwnd, cmd: shown.append((hwnd, cmd)))
    monkeypatch.setattr("kai_backend.tools.computer_control._bring_to_front", lambda hwnd: True)

    snap_res = await cc.control_window("vs code", "snap_left", security=sec)
    assert snap_res["ok"] is True
    assert moved[-1] == (101, 0, 0, 960, 1040)

    min_res = await cc.control_window("vs code", "minimize_others", security=sec)
    assert min_res["ok"] is True
    assert min_res["minimized_others"] == 1
    assert (202, 6) in shown  # SW_MINIMIZE == 6

    # Verify close reports honestly when app stays open (e.g. unsaved prompt)
    monkeypatch.setattr("kai_backend.tools.computer_control.win32gui.PostMessage", lambda *a: None)
    monkeypatch.setattr("kai_backend.tools.computer_control.win32gui.IsWindow", lambda hwnd: True)
    monkeypatch.setattr("kai_backend.tools.computer_control.win32gui.IsWindowVisible", lambda hwnd: True)
    close_stay = await cc.control_window("notepad", "close", security=sec)
    assert close_stay["ok"] is False
    assert "stayed open" in close_stay["error"].lower()

    # Verify compound command bypasses fast-path and reaches LLM
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    db.set_api_key("Groq", "gsk_mocked")
    llm_called = {"count": 0}

    class _StreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"Handled compound command."}}]}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            llm_called["count"] += 1
            return _StreamResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _Client)
    conv = db.create_conversation("Compound")
    reply = await orch.handle_user_message(conversation_id=conv["id"], text="close chrome and open notepad", source="main")
    assert llm_called["count"] == 1
    assert reply["content"] == "Handled compound command."


def test_app_catalog_does_not_hijack_multi_intent_sentences() -> None:
    from kai_backend.tools.app_catalog import score_name_match

    assert score_name_match("discord", "Discord") == 1.0
    assert score_name_match("discord message krunal5082 in direct message send hi", "Discord") < 0.72
    assert score_name_match("chatgpt make prompt of needora backend", "ChatGPT") < 0.72


@pytest.mark.asyncio
async def test_deep_electron_read_screen_and_ocr_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.tools import computer_control as cc

    class _Rect:
        def __init__(self, l: int, t: int, r: int, b: int) -> None:
            self.left, self.top, self.right, self.bottom = l, t, r, b

        def width(self) -> int:
            return self.right - self.left

        def height(self) -> int:
            return self.bottom - self.top

    class _FakeCtrl:
        def __init__(self, name: str, ctype: str, children: list["_FakeCtrl"] | None = None, bounds=(10, 10, 200, 40), val: str = "") -> None:
            self.Name = name
            self.ControlTypeName = ctype
            self._children = children or []
            self.BoundingRectangle = _Rect(*bounds)
            self._val = val

        def GetChildren(self):
            return list(self._children)

        def GetValuePattern(self):
            if not self._val:
                return None

            class _VP:
                Value = self._val

            return _VP()

    # Build a 9-level deep Electron-style wrapper chain (previous depth < 5 missed this completely!)
    leaf_input = _FakeCtrl("Message @krunal5082", "EditControl", bounds=(300, 900, 1100, 950))
    leaf_item = _FakeCtrl("krunal5082", "ListItemControl", bounds=(80, 240, 240, 275))
    node = _FakeCtrl("app-mount", "GroupControl", [leaf_item, leaf_input])
    for i in range(7):
        node = _FakeCtrl("", "PaneControl", [node])
    root_win = _FakeCtrl("Friends - Discord", "WindowControl", [node])

    class _FakeAuto:
        class UIAutomationInitializerInThread:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        @staticmethod
        def ControlFromHandle(_hwnd: int):
            return root_win

        @staticmethod
        def GetRootControl():
            return root_win

    monkeypatch.setattr(cc, "auto", _FakeAuto)
    monkeypatch.setattr(
        cc,
        "_find_window",
        lambda title: {"hwnd": 777, "title": "Friends - Discord", "minimized": False, "class_name": "Chrome_WidgetWin_1", "bounds": {"left": 0, "top": 0, "right": 1200, "bottom": 1000}},
    )
    monkeypatch.setattr(cc, "capture_window_image", lambda hwnd, bounds=None: object())
    monkeypatch.setattr(
        cc,
        "ocr_image",
        lambda img, offset_x=0, offset_y=0: {
            "ok": True,
            "text": "Direct Messages\nkrunal5082",
            "lines": ["Direct Messages", "krunal5082"],
            "words": [{"text": "krunal5082", "bounds": [80, 240, 180, 260], "center": [130, 250]}],
        },
    )

    res = cc._read_screen_sync("Discord")
    assert res["ok"] is True
    assert "krunal5082" in res["visible_text"]
    assert "Message @krunal5082" in res["visible_text"]
    assert any(e["name"] == "Message @krunal5082" for e in res["interactive_elements"])


@pytest.mark.asyncio
async def test_antigravity_timeout_fallback_and_project_window_matching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from kai_backend.tools import antigravity as ag

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    proj_dir = tmp_path / "Needora"
    (proj_dir / "src" / "app" / "api").mkdir(parents=True)
    (proj_dir / "package.json").write_text('{"name":"needora"}', encoding="utf-8")
    (proj_dir / "src" / "app" / "api" / "route.ts").write_text("export async function POST() {}", encoding="utf-8")
    db.create_project("Needora", str(proj_dir))

    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)

    # Simulate httpx.ReadTimeout (str(exc) == "") during compose_prompt_text -> must NOT fail!
    async def failing_compose(_instr: str) -> str:
        raise httpx.ReadTimeout("")

    prep = await ag.prepare_antigravity_prompt(
        "Build Needora backend",
        project_name_or_path="Needora",
        memory=mem,
        ai_compose=failing_compose,
        task_manager=tasks,
    )
    assert prep["ok"] is True
    assert "Needora" in prep["prompt"]

    # Verify _find_antigravity_window picks the Needora window over kai window
    monkeypatch.setattr(
        ag,
        "list_windows",
        lambda include_kai=False: [
            {"hwnd": 11, "title": "kai - Antigravity", "process": "Antigravity.exe", "real_process": "Antigravity.exe"},
            {"hwnd": 22, "title": "Needora - Antigravity", "process": "Antigravity.exe", "real_process": "Antigravity.exe"},
        ],
    )
    win = ag._find_antigravity_window("Needora")
    assert win is not None and win["hwnd"] == 22

    # When Needora window is not open, _find_antigravity_window("Needora") must NOT wrongly return kai window
    monkeypatch.setattr(
        ag,
        "list_windows",
        lambda include_kai=False: [
            {"hwnd": 11, "title": "kai - Antigravity", "process": "Antigravity.exe", "real_process": "Antigravity.exe"},
        ],
    )
    assert ag._find_antigravity_window("Needora") is None


@pytest.mark.asyncio
async def test_security_task_auto_approve_and_voice_glossary(tmp_path: Path) -> None:
    from kai_backend.voice.engine import VoiceEngine

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.create_project("Needora", str(tmp_path / "Needora"))
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    sec = SecurityGate(db, cap)

    async def approve_all_next() -> None:
        while not sec.list_pending():
            await asyncio.sleep(0.01)
        sec.resolve_confirmation(sec.list_pending()[0]["id"], approved=True, approve_all_for_task=True)

    t = asyncio.create_task(approve_all_next())
    d1 = await sec.request_confirmation(
        tool_name="ask_chatgpt",
        title="Ask ChatGPT",
        description="Step 1",
        conversation_id="conv-1",
    )
    await t
    assert d1["approved"] is True

    # Second external UI action in same conversation should auto-approve without blocking
    d2 = await sec.request_confirmation(
        tool_name="send_to_antigravity",
        title="Send to Antigravity",
        description="Step 2",
        conversation_id="conv-1",
    )
    assert d2["approved"] is True

    sec.clear_task_auto_approve("conv-1")
    assert "conv-1" not in sec._task_auto_approve_convs

    # Verify Whisper glossary prompt includes registered projects & desktop apps
    ve = VoiceEngine(db=db, broadcaster=cap, on_command=lambda t, l: asyncio.sleep(0))
    prompt = ve._build_whisper_prompt()
    assert "Needora" in prompt
    assert "Discord" in prompt
    assert "ChatGPT" in prompt
    assert "Antigravity" in prompt


@pytest.mark.asyncio
async def test_discord_and_chatgpt_prompt_workflows_route_through_orchestrator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    needora_dir = tmp_path / "Needora"
    (needora_dir / "src" / "app" / "api").mkdir(parents=True)
    (needora_dir / "package.json").write_text('{"name":"needora"}', encoding="utf-8")
    db.create_project("Needora", str(needora_dir))

    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    db.set_api_key("Groq", "gsk_mocked")

    # Fast-path must NOT intercept multi-step Discord or ChatGPT->Antigravity requests
    assert (
        await orch._try_local_fast_path(
            "open discord message krunal5082 in direct message send hi",
            conversation_id="c1",
            project_id=None,
        )
        is None
    )
    assert (
        await orch._try_local_fast_path(
            "open chatgpt and make prompt of needora backend and send it over to needora antigravity chat and send it",
            conversation_id="c1",
            project_id=None,
        )
        is None
    )

    dm_calls: list[tuple[str, str]] = []
    chatgpt_calls: list[str] = []
    ag_calls: list[tuple[str, str | None, bool]] = []

    async def fake_dm(recipient, message, **kw):
        dm_calls.append((recipient, message))
        return {"ok": True, "message": f'Sent Discord DM "{message}" to {recipient}.'}

    async def fake_chatgpt(prompt, **kw):
        chatgpt_calls.append(prompt)
        return {"ok": True, "response": "Build the Needora backend APIs with Next.js App Router, Zod validation, and PostgreSQL."}

    async def fake_send_ag(prompt, *, project_name_or_path=None, submit=False, **kw):
        ag_calls.append((prompt, project_name_or_path, submit))
        return {"ok": True, "submitted": submit, "window_title": "Needora - Antigravity", "message": "Placed and submitted prompt."}

    monkeypatch.setattr("kai_backend.tools.registry.send_discord_dm", fake_dm)
    monkeypatch.setattr("kai_backend.tools.registry.ask_chatgpt", fake_chatgpt)
    monkeypatch.setattr("kai_backend.tools.registry.send_to_antigravity_controlled", fake_send_ag)

    step_idx = 0

    class _StreamResp:
        status_code = 200

        def __init__(self, idx: int) -> None:
            self.idx = idx

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            if self.idx == 1:
                yield 'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"send_discord_dm","arguments":"{\\"recipient\\": \\"krunal5082\\", \\"message\\": \\"hi\\"}"}}]}}]}'
            elif self.idx == 2:
                yield 'data: {"choices":[{"delta":{"content":"Sent hi to krunal5082 on Discord."}}]}'
            elif self.idx == 3:
                yield 'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c2","function":{"name":"ask_chatgpt","arguments":"{\\"prompt\\": \\"Create a complete backend prompt for Needora\\"}"}}]}}]}'
            elif self.idx == 4:
                yield 'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c3","function":{"name":"prepare_and_send_to_antigravity","arguments":"{\\"goal\\": \\"Build the Needora backend APIs with Next.js App Router, Zod validation, and PostgreSQL.\\", \\"project\\": \\"Needora\\", \\"use_exact_prompt\\": true, \\"submit\\": true}"}}]}}]}'
            else:
                yield 'data: {"choices":[{"delta":{"content":"Generated the Needora backend prompt in ChatGPT and sent it to Needora Antigravity."}}]}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            nonlocal step_idx
            step_idx += 1
            return _StreamResp(step_idx)

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _Client)
    conv = db.create_conversation("Workflows")

    r1 = await orch.handle_user_message(
        conversation_id=conv["id"],
        text="open discord message krunal5082 in direct message send hi",
        source="voice",
    )
    assert dm_calls == [("krunal5082", "hi")]
    assert "krunal5082" in r1["content"]

    r2 = await orch.handle_user_message(
        conversation_id=conv["id"],
        text="open chatgpt and make prompt of needora backend and send it over to needora antigravity chat and send it",
        source="main",
    )
    assert len(chatgpt_calls) == 1
    assert ag_calls == [("Build the Needora backend APIs with Next.js App Router, Zod validation, and PostgreSQL.", "Needora", True)]
    assert "Antigravity" in r2["content"]


def test_discord_dm_sync_verifies_recipient_and_chatgpt_copy_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.tools import workflows as wf

    class _FakeAuto:
        sent_keys: list[str] = []

        class UIAutomationInitializerInThread:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        @staticmethod
        def ControlFromHandle(_hwnd: int):
            return object()

        @staticmethod
        def SendKeys(keys: str, waitTime: float = 0.02):
            _FakeAuto.sent_keys.append(keys)

    monkeypatch.setattr(wf, "auto", _FakeAuto)
    monkeypatch.setattr(wf, "_bring_to_front", lambda hwnd: True)
    monkeypatch.setattr(wf, "_activate_uia_item", lambda item, focus_only=False: (True, "Mock", (100, 100)))
    monkeypatch.setattr(wf, "_perform_click", lambda x, y: None)

    pasted: list[tuple[str, bool, bool]] = []
    monkeypatch.setattr(wf, "_paste_text_sync", lambda text, clear_first=False, press_enter=False: pasted.append((text, clear_first, press_enter)))

    # 1. Discord DM: Quick Switcher finds no matching contact -> must fail honestly without pressing Enter
    monkeypatch.setattr(
        wf,
        "_ensure_desktop_window",
        lambda name, timeout_sec=8.0: {"hwnd": 303, "title": "Friends - Discord", "bounds": {"left": 0, "top": 0, "right": 1200, "bottom": 800}},
    )
    monkeypatch.setattr(wf.win32gui, "GetWindowText", lambda hwnd: "Friends - Discord")
    monkeypatch.setattr(
        wf,
        "_collect_uia_fast",
        lambda root, max_scan=1800, timeout_sec=2.5: [
            {"type": "EditControl", "name": "Where would you like to go?", "focused": True, "offscreen": False, "bounds": [300, 200, 700, 240]},
            {"type": "TextControl", "name": "No results found", "offscreen": False, "bounds": [300, 260, 700, 300]},
        ],
    )
    monkeypatch.setattr(wf, "capture_window_image", lambda hwnd, bounds=None: None)
    bad_dm = wf._send_discord_dm_sync("unknown_user_999", "hi")
    assert bad_dm["ok"] is False
    assert "Could not find Discord user" in bad_dm["error"]
    assert not any(t[0] == "hi" for t in pasted)

    # 2. Discord DM: Quick Switcher matches krunal5082 (even when DM display name differs!) -> sends message cleanly
    pasted.clear()
    _FakeAuto.sent_keys.clear()
    discord_state = {"in_dm": False}

    def fake_discord_scan(root, max_scan=1800, timeout_sec=2.5):
        if discord_state["in_dm"]:
            return [
                {"type": "EditControl", "name": "Message @Krunal", "offscreen": False, "bounds": [320, 730, 1080, 780], "value": ""},
            ]
        if any(t[0] == "krunal5082" for t in pasted):
            return [
                {"type": "EditControl", "name": "Where would you like to go?", "focused": True, "offscreen": False, "bounds": [300, 200, 700, 240]},
                {"type": "ListItemControl", "name": "Krunal @krunal5082", "offscreen": False, "bounds": [300, 260, 700, 300]},
            ]
        if "{Ctrl}k" in _FakeAuto.sent_keys:
            return [{"type": "EditControl", "name": "Where would you like to go?", "focused": True, "offscreen": False, "bounds": [300, 200, 700, 240]}]
        return [
            {"type": "ButtonControl", "name": "Find or start a conversation", "offscreen": False, "bounds": [40, 40, 220, 75]},
            {"type": "TextControl", "name": "Friends", "offscreen": False},
        ]

    def fake_discord_activate(item, focus_only=False):
        if "krunal5082" in str(item.get("name", "")).lower():
            discord_state["in_dm"] = True
        return True, "Mock", (100, 100)

    monkeypatch.setattr(wf, "_collect_uia_fast", fake_discord_scan)
    monkeypatch.setattr(wf, "_activate_uia_item", fake_discord_activate)
    monkeypatch.setattr(wf.win32gui, "GetWindowText", lambda hwnd: "@Krunal - Discord" if discord_state["in_dm"] else "Friends - Discord")
    monkeypatch.setattr(wf.time, "sleep", lambda _s: None)
    good_dm = wf._send_discord_dm_sync("krunal5082", "hi")
    assert good_dm["ok"] is True
    assert ("hi", False, True) in pasted

    # 3. ChatGPT Ask & Copy extraction
    pasted.clear()
    clip_state = {"val": ""}
    monkeypatch.setattr(wf, "_set_clipboard_text", lambda text: clip_state.update(val=text))
    monkeypatch.setattr(wf, "_get_clipboard_text", lambda: clip_state["val"])

    cg_scan = {"n": 0}

    def fake_chatgpt_scan(root, max_scan=1800, timeout_sec=2.5):
        cg_scan["n"] += 1
        if cg_scan["n"] <= 2:
            return [
                {"type": "ButtonControl", "name": "New chat", "offscreen": False, "bounds": [20, 40, 120, 75]},
                {"type": "EditControl", "name": "Ask anything", "offscreen": False, "bounds": [300, 680, 900, 760], "value": ""},
            ]
        return [
            {"type": "EditControl", "name": "Ask anything", "offscreen": False, "bounds": [300, 680, 900, 760], "value": ""},
            {"type": "TextControl", "name": "Use Next.js Route Handlers with PostgreSQL and Zod.", "offscreen": False},
            {"type": "ButtonControl", "name": "Copy", "offscreen": False, "bounds": [340, 500, 370, 530]},
        ]

    def fake_activate_chatgpt(item, focus_only=False):
        if item.get("name") == "Copy":
            clip_state["val"] = "Build Needora backend with Next.js Route Handlers, Zod schemas, and PostgreSQL."
        return True, "Mock", (100, 100)

    monkeypatch.setattr(wf, "_collect_uia_fast", fake_chatgpt_scan)
    monkeypatch.setattr(wf, "_activate_uia_item", fake_activate_chatgpt)
    monkeypatch.setattr(wf.win32gui, "GetWindowText", lambda hwnd: "ChatGPT")
    monkeypatch.setattr(wf.time, "sleep", lambda _s: None)

    cg_res = wf._ask_chatgpt_sync("Make prompt for Needora backend", True, 15.0)
    assert cg_res["ok"] is True
    assert cg_res["method"] == "ChatGPT.CopyButton"
    assert "PostgreSQL" in cg_res["response"]


@pytest.mark.asyncio
async def test_wake_word_domains_folders_system_tools_and_multitask_management(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from kai_backend.main import create_app
    from kai_backend.tools.apps import _normalize_domain_or_localhost, launch_application
    from kai_backend.tools.filesystem import list_directory, write_text_file_controlled
    from kai_backend.tools.system_tools import get_system_info, search_web_browser
    from kai_backend.voice.wake_word import WakeWordGate

    # 1. Enhanced wake word variants & filler handling
    gate = WakeWordGate("hey kai", sensitivity=0.65)
    assert gate.accept("please hey kai open discord").command == "open discord"
    assert gate.accept("Kai, open Chrome").command == "open Chrome"
    assert gate.accept("okay kai read screen").command == "read screen"

    # 2. Domain / localhost / directory / write_file
    assert _normalize_domain_or_localhost("github.com/openai") == "https://github.com/openai"
    assert _normalize_domain_or_localhost("localhost:3000") == "http://localhost:3000"
    opened_urls: list[str] = []
    monkeypatch.setattr("kai_backend.tools.apps.open_url", lambda u: opened_urls.append(u) or {"ok": True, "url": u, "message": f"Opened {u}"})
    assert launch_application("github.com")["ok"] is True
    assert opened_urls[-1] == "https://github.com"

    # search_web_browser
    monkeypatch.setattr("kai_backend.tools.system_tools.open_url", lambda u: opened_urls.append(u) or {"ok": True, "url": u, "message": f"Opened {u}"})
    sw = search_web_browser("nextjs 16", engine="github")
    assert sw["ok"] is True and "github.com/search?q=nextjs+16" in opened_urls[-1]

    # system info & list_directory & write_file
    sys_info = get_system_info()
    assert sys_info["ok"] is True and sys_info["cpu_logical_cores"] >= 1
    assert isinstance(sys_info["disks"], list)

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []
    notified: list[str] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    async def on_notify(msg: str) -> None:
        notified.append(msg)

    tasks = TaskManager(db, cap, notifier=on_notify)
    sec = SecurityGate(db, cap)

    target_file = tmp_path / "notes" / "todo.txt"
    async def approve_once() -> None:
        while not sec.list_pending():
            await asyncio.sleep(0.01)
        sec.resolve_confirmation(sec.list_pending()[0]["id"], approved=True)

    t_w = asyncio.create_task(approve_once())
    w_res = await write_text_file_controlled(str(target_file), "hello kai", security=sec)
    await t_w
    assert w_res["ok"] is True and target_file.read_text(encoding="utf-8") == "hello kai"

    ls_res = list_directory(str(tmp_path / "notes"))
    assert ls_res["ok"] is True and ls_res["entries"][0]["name"] == "todo.txt"

    # 3. Timer / reminder scheduling & multi-task cancellation + clear_completed
    rem = await tasks.schedule_timer("Check build", 1.0)
    assert rem["ok"] is True
    rem2 = await tasks.schedule_timer("Later task", 30.0)
    assert len(tasks.get_active_tasks()) == 2
    assert await tasks.cancel_task(rem2["task_id"]) is True
    await asyncio.sleep(1.35)
    assert any("Check build" in n for n in notified)
    assert len(tasks.get_active_tasks()) == 0
    cleared = await tasks.clear_completed()
    assert cleared >= 2

    # 4. Concurrent multi-task runs on same conversation + parallel tool batching
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    db.set_api_key("Groq", "gsk_mocked")

    # Multi-tool batch creates tracked TaskItem and runs tools concurrently
    call_idx = 0

    class _BatchResp:
        status_code = 200

        def __init__(self, idx: int) -> None:
            self.idx = idx

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            if self.idx == 1:
                yield 'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"b1","function":{"name":"get_system_info","arguments":"{}"}},{"index":1,"id":"b2","function":{"name":"list_tasks","arguments":"{\\"status\\":\\"all\\"}"}}]}}]}'
            else:
                yield 'data: {"choices":[{"delta":{"content":"Both checks completed concurrently."}}]}'
            yield "data: [DONE]"

    class _BatchClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            nonlocal call_idx
            call_idx += 1
            return _BatchResp(call_idx)

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _BatchClient)
    conv = db.create_conversation("Multi")
    res_batch = await orch.handle_user_message(
        conversation_id=conv["id"],
        text="check system info and list tasks",
        source="main",
    )
    assert len(res_batch["tool_calls"]) == 2
    assert "Both checks completed concurrently." in res_batch["content"]
    assert any(e.get("type") == "task_updated" and "Multi-action workflow" in (e.get("task") or {}).get("title", "") for e in events)

    # 5. API endpoints for task management & voice toggle
    app = create_app(data_dir=tmp_path / "api", api_token="tok-1")
    with TestClient(app) as client:
        hdr = {"Authorization": "Bearer tok-1"}
        r_cancel = client.post("/api/tasks/cancel-all", headers=hdr)
        assert r_cancel.status_code == 200 and r_cancel.json()["ok"] is True
        r_clear = client.delete("/api/tasks/completed", headers=hdr)
        assert r_clear.status_code == 200 and r_clear.json()["ok"] is True


@pytest.mark.asyncio
async def test_universal_app_discovery_uia_child_fallback_and_tiling(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools import app_catalog, apps, computer_control
    from kai_backend.tools.registry import ToolExecutor

    # 1. Extended App Catalog + Uninstall registry discovery
    assert app_catalog.lookup_app_spec("android studio") is not None
    assert app_catalog.lookup_app_spec("windows update") is not None
    fake_exe = tmp_path / "CustomStudio.exe"
    fake_exe.write_text("exe", encoding="utf-8")
    monkeypatch.setattr(
        apps,
        "_get_uninstall_registry_apps",
        lambda: [("Custom Studio Pro", str(fake_exe))],
    )
    apps._APP_PATHS_CACHE = (0.0, {})
    installed = apps.list_installed_apps(query="Custom Studio Pro")["apps"]
    assert any("Custom Studio Pro" in row["name"] for row in installed)

    # 2. SendKeys chord normalization
    assert computer_control._normalize_sendkeys_chord("Ctrl+Shift+Esc") == "{Ctrl}{Shift}{ESC}"
    assert computer_control._normalize_sendkeys_chord("Ctrl+Backspace") == "{Ctrl}{BACK}"
    assert computer_control._normalize_sendkeys_chord("Alt+PageDown") == "{Alt}{PAGEDOWN}"

    # 3. UWP / WebView2 child HWND UIA fallback + focused_element
    class _FakeChildCtrl:
        def __init__(self, ctype: str, name: str, *, focused: bool = False, rect=(100, 120, 400, 160)):
            self.ControlTypeName = ctype
            self.Name = name
            self._focused = focused
            self.BoundingRectangle = SimpleNamespace(
                left=rect[0], top=rect[1], right=rect[2], bottom=rect[3],
                width=lambda: rect[2] - rect[0], height=lambda: rect[3] - rect[1],
            )
            self.CachedHasKeyboardFocus = focused

        def GetValuePattern(self):
            return None

        def GetLegacyIAccessiblePattern(self):
            return None

        def GetChildren(self):
            return []

    class _FakeRootCtrl:
        def GetChildren(self):
            return []

    root_obj = _FakeRootCtrl()
    child_items = [
        {
            "type": "EditControl",
            "name": "Search chats",
            "interactive": True,
            "offscreen": False,
            "focused": True,
            "enabled": True,
            "bounds": [120, 80, 420, 115],
            "center": [270, 97],
        },
        {
            "type": "ButtonControl",
            "name": "Send",
            "interactive": True,
            "offscreen": False,
            "focused": False,
            "enabled": True,
            "bounds": [500, 600, 560, 640],
            "center": [530, 620],
        },
    ]
    class _FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_auto = SimpleNamespace(
        UIAutomationInitializerInThread=lambda: _FakeCtx(),
        ControlFromHandle=lambda h: object() if h == 777 else root_obj,
        GetRootControl=lambda: root_obj,
        SendKeys=lambda *a, **k: None,
    )
    monkeypatch.setattr(computer_control, "auto", fake_auto)
    monkeypatch.setattr(computer_control, "_get_window_class", lambda hwnd: "ApplicationFrameWindow")
    monkeypatch.setattr(computer_control, "_enumerate_child_hwnds", lambda hwnd, limit=8: [777])
    monkeypatch.setattr(
        computer_control,
        "_collect_uia_fast",
        lambda ctrl, **kw: child_items if ctrl is not root_obj else [],
    )
    monkeypatch.setattr(
        computer_control,
        "_find_window",
        lambda q: {
            "hwnd": 101 if "left" in q.lower() or "whatsapp" in q.lower() or "chrome" in q.lower() else 202,
            "title": "WhatsApp" if "whatsapp" in q.lower() else ("Chrome" if "chrome" in q.lower() else "VS Code"),
            "minimized": False,
            "bounds": {"left": 10, "top": 20, "right": 810, "bottom": 620},
        },
    )
    monkeypatch.setattr("kai_backend.tools.ocr.capture_window_image", lambda *a, **k: None)

    screen = computer_control._read_screen_sync("WhatsApp", include_ocr=False)
    assert screen["ok"] is True
    assert screen["element_count"] == 2
    assert screen["focused_element"]["name"] == "Search chats"

    # 4. Right click, double click, targeted horizontal scroll, mouse drag, and tile_windows
    mouse_calls: list[tuple] = []

    class _FakeUser32:
        def SetCursorPos(self, x, y):
            mouse_calls.append(("pos", x, y))

        def mouse_event(self, flags, dx, dy, data, extra):
            mouse_calls.append(("event", hex(flags), data))

    fake_windll = SimpleNamespace(user32=_FakeUser32())
    monkeypatch.setattr(computer_control.ctypes, "windll", fake_windll)
    monkeypatch.setattr(computer_control, "_bring_to_front", lambda hwnd: True)

    scroll_res = computer_control.scroll_screen("right", 3, window_title="Chrome")
    assert scroll_res["ok"] is True
    assert ("pos", 410, 320) in mouse_calls
    assert ("event", "0x1000", 360) in mouse_calls

    mouse_calls.clear()
    computer_control._perform_click(150, 250, button="right")
    assert ("event", "0x8", 0) in mouse_calls and ("event", "0x10", 0) in mouse_calls

    mouse_calls.clear()
    computer_control._perform_click(150, 250, button="double")
    assert [c for c in mouse_calls if c[0] == "event"].count(("event", "0x2", 0)) == 2

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions.confirm_external_actions = False
    db.save_settings(s)
    sec = SecurityGate(db, lambda ev: asyncio.sleep(0))
    mem = MemoryManager(db)
    tasks = TaskManager(db, lambda ev: asyncio.sleep(0))
    ex = ToolExecutor(db=db, memory=mem, tasks=tasks, security=sec)

    drag_res = await ex.execute("mouse_drag", {"start_x": 10, "start_y": 20, "end_x": 110, "end_y": 120})
    assert drag_res["ok"] is True
    assert drag_res["to"] == [110, 120]

    snaps: list[tuple[int, str]] = []
    monkeypatch.setattr(computer_control, "_snap_window", lambda hwnd, mode: (snaps.append((hwnd, mode)) is None, f"Snapped {mode}"))
    tile_res = await ex.execute("tile_windows", {"left_window": "Chrome", "right_window": "VS Code"})
    assert tile_res["ok"] is True
    assert snaps == [(101, "left"), (202, "right")]


@pytest.mark.asyncio
async def test_universal_app_message_and_ui_sequence(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools import workflows
    from kai_backend.tools.registry import ToolExecutor

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions.confirm_external_actions = False
    db.save_settings(s)
    sec = SecurityGate(db, lambda ev: asyncio.sleep(0))
    mem = MemoryManager(db)
    tasks = TaskManager(db, lambda ev: asyncio.sleep(0))
    ex = ToolExecutor(db=db, memory=mem, tasks=tasks, security=sec)

    class _FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_auto = SimpleNamespace(
        UIAutomationInitializerInThread=lambda: _FakeCtx(),
        ControlFromHandle=lambda h: object(),
        SendKeys=lambda *a, **k: None,
    )
    monkeypatch.setattr(workflows, "auto", fake_auto)
    monkeypatch.setattr(
        workflows,
        "_ensure_desktop_window",
        lambda name, timeout_sec=8.0: {
            "hwnd": 404,
            "title": "WhatsApp",
            "class_name": "ApplicationFrameWindow",
            "bounds": {"left": 0, "top": 0, "right": 1200, "bottom": 800},
        },
    )
    monkeypatch.setattr(workflows, "_bring_to_front", lambda hwnd: True)
    monkeypatch.setattr(workflows.win32gui, "GetWindowText", lambda hwnd: "WhatsApp")

    wa_items = [
        {"type": "EditControl", "name": "Search input textbox", "bounds": [40, 80, 260, 110], "offscreen": False},
        {"type": "ListItemControl", "name": "Krunal", "bounds": [40, 180, 260, 240], "offscreen": False},
        {"type": "EditControl", "name": "Type a message", "bounds": [380, 720, 1080, 770], "offscreen": False},
    ]
    monkeypatch.setattr(workflows, "_collect_window_uia_items", lambda *a, **k: wa_items)
    monkeypatch.setattr(workflows, "_activate_uia_item", lambda item, **k: (True, "UIA.Click", (500, 740)))
    pasted: list[tuple[str, bool]] = []
    monkeypatch.setattr(workflows, "_paste_text_sync", lambda text, clear_first=False, press_enter=False: pasted.append((text, press_enter)))

    wa_res = await ex.execute(
        "send_app_message",
        {"app_name": "WhatsApp", "recipient": "Krunal", "message": "Reached office"},
    )
    assert wa_res["ok"] is True
    assert wa_res["app"] == "WhatsApp"
    assert ("Reached office", True) in pasted

    # run_ui_sequence
    monkeypatch.setattr(workflows, "_find_window", lambda q: {"hwnd": 404, "title": "Notepad", "minimized": False})
    monkeypatch.setattr(workflows, "_click_ui_sync", lambda *a, **k: {"ok": True, "element": "Save"})
    monkeypatch.setattr(workflows, "_read_screen_sync", lambda *a, **k: {"ok": True, "window_title": "Notepad", "visible_text": "Saved doc"})
    seq_res = await ex.execute(
        "run_ui_sequence",
        {
            "window_title": "Notepad",
            "steps": [
                {"action": "click", "element_name": "File"},
                {"action": "type", "text": "hello world", "press_enter": True},
                {"action": "hotkey", "keys": "Ctrl+S"},
                {"action": "read_screen"},
            ],
        },
    )
    assert seq_res["ok"] is True
    assert seq_res["completed_steps"] == 4


@pytest.mark.asyncio
async def test_grep_edit_file_info_forget_and_vision_fallback(tmp_path: Path, monkeypatch) -> None:
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.voice.engine import VoiceEngine

    proj = tmp_path / "demo_proj"
    proj.mkdir()
    (proj / "node_modules").mkdir()
    (proj / "node_modules" / "ignored.js").write_text("TARGET_TOKEN_123", encoding="utf-8")
    src_file = proj / "app.py"
    src_file.write_text("def greet():\n    return 'TARGET_TOKEN_123'\n", encoding="utf-8")

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions.confirm_destructive_actions = False
    db.save_settings(s)
    db.set_api_key("Groq", "fake-groq-key")
    db.set_api_key("NVIDIA", "fake-nvidia-key")
    db.create_project("DemoProj", str(proj))
    mem = MemoryManager(db)
    mem.remember("krunal_discord", "krunal5082")
    mem.remember("secret_token", "do-not-leak-to-whisper")

    sec = SecurityGate(db, lambda ev: asyncio.sleep(0))
    tasks = TaskManager(db, lambda ev: asyncio.sleep(0))
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=lambda ev: asyncio.sleep(0))

    # 1. grep_files skips node_modules and finds app.py
    grep_res = await orch.tools.execute("grep_files", {"query": "TARGET_TOKEN_123", "path_or_project": "DemoProj"})
    assert grep_res["ok"] is True
    assert grep_res["match_count"] == 1
    assert grep_res["matches"][0]["line"] == 2

    # 2. edit_file & file_info
    bad_edit = await orch.tools.execute("edit_file", {"path": str(src_file), "old_text": "MISSING", "new_text": "X"})
    assert bad_edit["ok"] is False
    ok_edit = await orch.tools.execute("edit_file", {"path": str(src_file), "old_text": "TARGET_TOKEN_123", "new_text": "UPDATED_VAL"})
    assert ok_edit["ok"] is True
    assert "UPDATED_VAL" in src_file.read_text(encoding="utf-8")

    info_res = await orch.tools.execute("file_info", {"path": str(src_file)})
    assert info_res["ok"] is True and info_res["line_count"] == 2

    # 3. forget_fact by key
    forget_res = await orch.tools.execute("forget_fact", {"key_or_id": "secret_token"})
    assert forget_res["ok"] is True
    assert not any(m["key"] == "secret_token" for m in db.list_memories())

    # 4. analyze_screen_with_vision (with vision LLM + OCR fallback)
    shot_file = tmp_path / "screen.png"
    shot_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    monkeypatch.setattr(
        "kai_backend.tools.computer_control.capture_screenshot",
        lambda *a, **k: {"ok": True, "path": str(shot_file), "window_title": "Demo", "width": 1280, "height": 720},
    )

    class _FakeResp:
        status_code = 200
        text = "ok"

        def json(self):
            return {"choices": [{"message": {"content": "I see a Submit button at the bottom right."}}]}

    class _FakeAsyncClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kwargs):
            return _FakeResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _FakeAsyncClient)
    vis_res = await orch.tools.execute("analyze_screen_with_vision", {"question": "Where is Submit?"})
    assert vis_res["ok"] is True
    assert vis_res["method"] == "VisionLLM"
    assert "Submit button" in vis_res["analysis"]

    # 5. Voice Whisper prompt includes non-secret memory glossary
    ve = VoiceEngine(db=db, broadcaster=lambda ev: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    prompt = ve._build_whisper_prompt()
    assert "krunal5082" in prompt
    assert "DemoProj" in prompt
    assert "do-not-leak-to-whisper" not in prompt

    # 6. Multi-provider fallback when primary fails with HTTP 503
    called_urls: list[str] = []

    class _FallbackStreamResp:
        def __init__(self, url: str):
            self.url = url
            self.status_code = 503 if "groq.com" in url else 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aread(self):
            return b"service unavailable"

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"Answered via secondary provider."}}]}'
            yield "data: [DONE]"

    class _FallbackClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, method, url, **kwargs):
            called_urls.append(url)
            return _FallbackStreamResp(url)

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _FallbackClient)
    conv = db.create_conversation("Fallback")
    fb_msg = await orch.handle_user_message(conversation_id=conv["id"], text="say hi")
    assert "secondary provider" in fb_msg["content"]
    assert any("groq.com" in u for u in called_urls)
    assert any("nvidia.com" in u for u in called_urls)


@pytest.mark.asyncio
async def test_jarvis_intelligence_fast_paths_pronouns_nlu_and_auto_memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.voice.engine import VoiceEngine
    from kai_backend.voice.wake_word import WakeWordGate

    # 1. JARVIS wake-word variants + UK Ryan JARVIS voice listing
    gate = WakeWordGate("hey kai", sensitivity=0.65)
    assert gate.accept("Hey Jarvis").kind == "wake_word"
    assert gate.accept("Jarvis, open Chrome").command == "open Chrome"
    assert gate.accept("yo kai read screen").command == "read screen"
    assert gate.accept("stop jarvis").kind == "sleep"

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions.confirm_external_actions = False
    db.save_settings(s)
    db.create_project("Needora", str(tmp_path / "Needora"))
    mem = MemoryManager(db)
    sec = SecurityGate(db, lambda ev: asyncio.sleep(0))
    tasks = TaskManager(db, lambda ev: asyncio.sleep(0))

    spoken_chunks: list[str] = []
    ve = VoiceEngine(db=db, broadcaster=lambda ev: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    assert any(v["id"] == "en-GB-RyanNeural" for v in ve.list_voices())

    orch = AiOrchestrator(
        db=db,
        memory=mem,
        tasks=tasks,
        security=sec,
        broadcaster=lambda ev: asyncio.sleep(0),
        tts_begin_turn=lambda: 1,
        tts_enqueue=lambda txt, _ep: spoken_chunks.append(txt),
    )

    # 2. Auto-memory extracts safe facts & skips secrets
    orch._auto_extract_memory("call me Ansh")
    orch._auto_extract_memory("my api key is supersecret123")
    mems = db.list_memories()
    assert any(m["key"] == "user_name" and m["content"] == "Ansh" for m in mems)
    assert not any("supersecret123" in m["content"] for m in mems)

    # 3. NLU typo / phonetic hints + live situational desktop context
    hints = orch._build_nlu_hints("open wattsapp for need aura")
    assert "Needora" in hints
    assert "WhatsApp" in hints

    monkeypatch.setattr("kai_backend.tools.computer_control.list_windows", lambda include_kai=False: [{"title": "Visual Studio Code", "minimized": False}])
    conv = db.create_conversation("JarvisCtx")
    payload = orch._build_llm_messages(conv["id"], None, "openai/gpt-oss-20b", [], fallback_user_text="check wattsapp")
    assert "[Live Situational Context]" in payload[0]["content"]
    assert "Visual Studio Code" in payload[0]["content"]
    assert "WhatsApp" in payload[0]["content"]

    # 4. Instant fast-paths (battery, timer, tile, clipboard) & pronoun follow-ups ("snap it left", "close it")
    batt = await orch.handle_user_message(conversation_id=conv["id"], text="Jarvis, can you check my battery?")
    assert "RAM" in batt["content"] and batt["tool_calls"][0]["name"] == "get_system_info"

    tmr = await orch.handle_user_message(conversation_id=conv["id"], text="remind me in 20 seconds to check build")
    assert "check build" in tmr["content"].lower()
    assert len(tasks.get_active_tasks()) == 1
    await tasks.cancel_all()

    monkeypatch.setattr("kai_backend.tools.registry.get_clipboard_text", lambda: {"ok": True, "text": "hello-clip"})
    clip = await orch.handle_user_message(conversation_id=conv["id"], text="read clipboard")
    assert "hello-clip" in clip["content"]

    monkeypatch.setattr("kai_backend.tools.computer_control._find_window", lambda q: {"hwnd": 11 if "chrome" in q.lower() else 22, "title": "Chrome" if "chrome" in q.lower() else "VS Code", "minimized": False, "bounds": {"left": 0, "top": 0, "right": 800, "bottom": 600}})
    monkeypatch.setattr("kai_backend.tools.computer_control._find_windows", lambda q: [{"hwnd": 11 if "chrome" in q.lower() else 22, "title": "Chrome" if "chrome" in q.lower() else "VS Code", "minimized": False, "bounds": {"left": 0, "top": 0, "right": 800, "bottom": 600}}])
    snaps: list[tuple[int, str]] = []
    monkeypatch.setattr("kai_backend.tools.computer_control._snap_window", lambda h, m: (snaps.append((h, m)) is None, f"Snapped {m}"))
    monkeypatch.setattr("kai_backend.tools.computer_control._bring_to_front", lambda h: True)
    tile_msg = await orch.handle_user_message(conversation_id=conv["id"], text="tile Chrome and VS Code")
    assert snaps == [(11, "left"), (22, "right")]
    assert tile_msg["tool_calls"][0]["name"] == "tile_windows"

    monkeypatch.setattr("kai_backend.tools.registry.launch_application", lambda target, new_window=False, wait_for_window=3.0: {"ok": True, "matched_name": "Chrome", "message": "Opened Chrome."})
    await orch.handle_user_message(conversation_id=conv["id"], text="open Chrome")
    snaps.clear()
    snap_it = await orch.handle_user_message(conversation_id=conv["id"], text="snap it left")
    assert snap_it["tool_calls"][0]["arguments"]["target"] == "Chrome"
    assert snaps == [(11, "snap_left")]

    # 5. Speech sanitization & instant short first-sentence TTS onset
    clean_spoken = AiOrchestrator._speech_friendly_text(r"Check [Needora](https://example.com/a/b) in D:\projects\Needora\app.py")
    assert clean_spoken == "Check Needora in app.py"

    db.set_api_key("Groq", "gsk_mock")

    class _FastSpeechResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"On it. "}}]}'
            yield 'data: {"choices":[{"delta":{"content":"Everything is ready for you."}}]}'
            yield "data: [DONE]"

    class _FastClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, *a, **k):
            return _FastSpeechResp()

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _FastClient)
    conv2 = db.create_conversation("VoiceTTS")
    await orch.handle_user_message(conversation_id=conv2["id"], text="status update", source="voice", speak_reply=True)
    assert any(chunk == "On it." for chunk in spoken_chunks)


@pytest.mark.asyncio
async def test_voice_audio_conditioning_whisper_v3_and_phonetic_repair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import numpy as np
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.voice import engine as ve_mod
    from kai_backend.voice.engine import VoiceEngine, _condition_audio_for_stt, _resample_int16
    from kai_backend.voice.transcript_repair import repair_transcript

    # 1. Resampling (48kHz -> 16kHz) & signal conditioning (quiet speech normalized, silence untouched)
    src_48k = (1800.0 * np.sin(np.linspace(0, 60 * np.pi, 4800)) + 250.0).astype(np.int16)
    res_16k = _resample_int16(src_48k, 48000, 16000)
    assert len(res_16k) == 1600
    conditioned = _condition_audio_for_stt(res_16k, 16000)
    assert int(np.max(np.abs(conditioned))) >= 18000
    quiet_noise = np.full(1600, 25, dtype=np.int16)
    assert int(np.max(np.abs(_condition_audio_for_stt(quiet_noise, 16000)))) <= 35

    # 2. Phonetic transcript repair (real user mistakes like exam tech / X and tech -> Haxiontech, no false positives)
    repaired_1 = repair_transcript("message exam tech hi", projects=["Haxiontech", "Needora"])
    assert repaired_1 == "message Haxiontech hi"
    repaired_2 = repair_transcript("send x and tech update", projects=["Haxiontech"])
    assert repaired_2 == "send Haxiontech update"
    repaired_3 = repair_transcript("open need aura and chat gpt", projects=["Needora"])
    assert repaired_3 == "open Needora and ChatGPT"
    assert repair_transcript("i have an exam today", projects=["Haxiontech"]) == "i have an exam today"

    # 3. Verbose JSON hallucination rejection vs clean acceptance
    noise_payload = {"text": "you", "segments": [{"no_speech_prob": 0.88, "avg_logprob": -1.2}]}
    assert VoiceEngine._extract_verified_whisper_text(noise_payload, audio_samples=8000) == ""
    valid_payload = {"text": "open chrome", "segments": [{"no_speech_prob": 0.04, "avg_logprob": -0.25}]}
    assert VoiceEngine._extract_verified_whisper_text(valid_payload, audio_samples=16000) == "open chrome"
    legacy_payload = {"text": "legacy json works"}
    assert VoiceEngine._extract_verified_whisper_text(legacy_payload, audio_samples=16000) == "legacy json works"

    # 4. Groq transcribe_audio uses whisper-large-v3 first, falls back to turbo, respects stt_language='auto', and repairs entities
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.set_api_key("Groq", "gsk_mock")
    db.create_project("Haxiontech", str(tmp_path / "Haxiontech"))
    ve = VoiceEngine(db=db, broadcaster=lambda ev: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))

    seen_calls: list[dict] = []

    class _MockWhisperResp:
        def __init__(self, status: int, body: dict):
            self.status_code = status
            self._body = body

        def json(self):
            return self._body

    class _MockSttClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kwargs):
            data = kwargs.get("data") or {}
            seen_calls.append(dict(data))
            if data.get("model") == "whisper-large-v3":
                return _MockWhisperResp(503, {})
            return _MockWhisperResp(
                200,
                {
                    "text": "message exam tech hi",
                    "segments": [{"no_speech_prob": 0.05, "avg_logprob": -0.3}],
                },
            )

    monkeypatch.setattr(ve_mod.httpx, "AsyncClient", _MockSttClient)
    s = db.get_settings()
    s.voice.stt_language = "auto"
    db.save_settings(s)

    out_text = await ve.transcribe_audio((1000 * np.sin(np.linspace(0, 10 * np.pi, 16000))).astype(np.int16))
    assert out_text == "message Haxiontech hi"
    assert seen_calls[0]["model"] == "whisper-large-v3"
    assert seen_calls[1]["model"] == "whisper-large-v3-turbo"
    assert seen_calls[0]["response_format"] == "verbose_json"
    assert "language" not in seen_calls[0]

    # 5. Orchestrator NLU hints also pick up phonetic project hints
    mem = MemoryManager(db)
    sec = SecurityGate(db, lambda ev: asyncio.sleep(0))
    tasks = TaskManager(db, lambda ev: asyncio.sleep(0))
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=lambda ev: asyncio.sleep(0))
    assert "Haxiontech" in orch._build_nlu_hints("message exam tech hi")


@pytest.mark.asyncio
async def test_antigravity_project_selection_chatgpt_streaming_wait_and_wake_gating(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    import numpy as np
    from kai_backend.database import Database
    from kai_backend.tools import antigravity as ag, workflows as wf
    from kai_backend.voice.engine import VoiceEngine

    # 1. Antigravity selects project in UIA Launchpad/Hub + uses OCR fallback when chat panel is inaccessible via UIA
    monkeypatch.setattr(ag.time, "sleep", lambda _s: None)
    monkeypatch.setattr(ag, "_bring_to_front", lambda _h: True)
    clicked_pts: list[tuple[int, int]] = []
    monkeypatch.setattr(ag, "_perform_click", lambda x, y: clicked_pts.append((x, y)))
    pasted_ag: list[tuple[str, bool, bool]] = []
    monkeypatch.setattr(ag, "_paste_text_sync", lambda txt, clear_first=False, press_enter=False: pasted_ag.append((txt, clear_first, press_enter)))

    ag_state = {"project_opened": False}
    sent_keys_ag: list[str] = []

    class _FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_ag_auto = SimpleNamespace(
        UIAutomationInitializerInThread=lambda: _FakeCtx(),
        ControlFromHandle=lambda _h: object(),
        SendKeys=lambda k, **kw: sent_keys_ag.append(k),
    )
    monkeypatch.setattr(ag, "auto", fake_ag_auto)
    monkeypatch.setattr(
        ag,
        "list_windows",
        lambda include_kai=False: [
            {
                "hwnd": 505,
                "title": "Needora - Antigravity" if ag_state["project_opened"] else "Antigravity",
                "process": "Antigravity.exe",
                "real_process": "Antigravity.exe",
                "bounds": {"left": 0, "top": 0, "right": 1400, "bottom": 900},
            }
        ],
    )

    def fake_ag_scan(_root, **_kw):
        if not ag_state["project_opened"]:
            return [
                {"type": "ListItemControl", "name": "Needora", "bounds": [120, 220, 320, 260], "offscreen": False},
            ]
        # Inside workspace, simulate Chromium WebView2 with NO EditControl exposed in UIA -> must hit OCR fallback!
        return [
            {"type": "ButtonControl", "name": "Explorer", "bounds": [10, 80, 48, 120], "offscreen": False},
        ]

    def fake_ag_activate(item, focus_only=False):
        if "needora" in str(item.get("name") or "").lower():
            ag_state["project_opened"] = True
        return True, "Mock", (180, 240)

    monkeypatch.setattr(ag, "_collect_uia_fast", fake_ag_scan)
    monkeypatch.setattr(ag, "_collect_window_uia_items", lambda *a, **k: [])
    monkeypatch.setattr(ag, "_activate_uia_item", fake_ag_activate)
    monkeypatch.setattr(ag, "capture_window_image", lambda *a, **k: object())
    monkeypatch.setattr(ag, "ocr_image", lambda *a, **k: {"ok": True, "text": "Agent Ask anything", "lines": ["Ask anything"], "words": []})
    monkeypatch.setattr(ag, "find_ocr_text_center", lambda res, phrase: (1180, 820, "Ask anything") if "ask anything" in phrase.lower() else None)

    placed = ag._place_prompt_in_antigravity_sync("Build Needora backend", submit=True, project_name="Needora", project_path=None)
    assert placed["ok"] is True
    assert placed["method"] == "OCR.ChatComposer"
    assert (1180, 820) in clicked_pts
    assert any("Build Needora backend" in p[0] for p in pasted_ag)

    # 2. ChatGPT sync waits through chrome labels ('11:09 PM', 'Latest response', 'Full access') and Stop streaming until new Copy appears!
    assert wf._extract_chatgpt_uia_response(
        [
            {"type": "TextControl", "name": "11:09 PM", "offscreen": False},
            {"type": "TextControl", "name": "Latest response", "offscreen": False},
            {"type": "TextControl", "name": "Full access", "offscreen": False},
        ],
        "Build prompt",
    ) == ""

    monkeypatch.setattr(wf.time, "sleep", lambda _s: None)
    monkeypatch.setattr(wf, "_ensure_desktop_window", lambda *a, **k: {"hwnd": 606, "title": "ChatGPT", "bounds": {"left": 0, "top": 0, "right": 1100, "bottom": 850}})
    monkeypatch.setattr(wf, "_bring_to_front", lambda _h: True)
    monkeypatch.setattr(wf.win32gui, "GetWindowText", lambda _h: "ChatGPT")
    monkeypatch.setattr(wf, "auto", fake_ag_auto)
    monkeypatch.setattr(wf, "_paste_text_sync", lambda *a, **k: None)

    clip_buf = {"val": ""}
    monkeypatch.setattr(wf, "_set_clipboard_text", lambda v: clip_buf.update(val=v))
    monkeypatch.setattr(wf, "_get_clipboard_text", lambda: clip_buf["val"])

    cg_step = {"n": 0}

    def fake_cg_wait_scan(_root, **_kw):
        cg_step["n"] += 1
        n = cg_step["n"]
        if n <= 2:
            return [
                {"type": "ButtonControl", "name": "New chat", "offscreen": False},
                {"type": "EditControl", "name": "Ask anything", "offscreen": False, "bounds": [300, 720, 900, 780]},
                {"type": "TextControl", "name": "11:09 PM", "offscreen": False},
                {"type": "TextControl", "name": "Latest response", "offscreen": False},
                {"type": "TextControl", "name": "Full access", "offscreen": False},
            ]
        if n <= 5:
            # Polls 1-2: still generating! Must NOT break early even if chrome text repeats!
            return [
                {"type": "EditControl", "name": "Ask anything", "offscreen": False, "bounds": [300, 720, 900, 780]},
                {"type": "TextControl", "name": "11:09 PM", "offscreen": False},
                {"type": "TextControl", "name": "Latest response", "offscreen": False},
                {"type": "ButtonControl", "name": "Stop streaming", "offscreen": False},
            ]
        return [
            {"type": "EditControl", "name": "Ask anything", "offscreen": False, "bounds": [300, 720, 900, 780]},
            {"type": "TextControl", "name": "Build prompt", "offscreen": False},
            {"type": "TextControl", "name": "Here is the complete Needora backend prompt with Auth and Postgres.", "offscreen": False},
            {"type": "ButtonControl", "name": "Copy", "offscreen": False, "bounds": [350, 560, 390, 595]},
        ]

    monkeypatch.setattr(wf, "_collect_uia_fast", fake_cg_wait_scan)
    monkeypatch.setattr(wf, "_collect_window_uia_items", lambda *a, **k: [])
    monkeypatch.setattr(
        wf,
        "_activate_uia_item",
        lambda item, focus_only=False: (
            clip_buf.update(val="Complete Needora Backend Prompt Ready") if item.get("name") == "Copy" else None,
            "Mock",
            (360, 570),
        )[1:] if False else (True, "Mock", (360, 570)) if item.get("name") != "Copy" else (clip_buf.update(val="Complete Needora Backend Prompt Ready") is None, "Mock", (360, 570)),
    )
    cg_out = wf._ask_chatgpt_sync("Build prompt", True, 30.0)
    assert cg_out["ok"] is True
    assert cg_out["method"] == "ChatGPT.CopyButton"
    assert cg_out["response"] == "Complete Needora Backend Prompt Ready"
    assert cg_step["n"] >= 6

    # 3. VoiceEngine strict wake-word gating ignores ambient chatter ("other things") after command unless Live Voice or pending confirmation
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    heard_cmds: list[str] = []
    pending_state = {"pending": False}

    async def on_cmd(txt: str, _live: bool) -> None:
        heard_cmds.append(txt)

    ve = VoiceEngine(
        db=db,
        broadcaster=lambda _e: asyncio.sleep(0),
        on_command=on_cmd,
        has_pending_confirmation=lambda: pending_state["pending"],
    )
    ve._live_voice = False
    transcripts = iter(["Hey Kai, open Chrome", "MAN BULLE KYO phone background chatter", "yes"])

    async def fake_stt(_audio):
        return next(transcripts)

    monkeypatch.setattr(ve, "transcribe_audio", fake_stt)
    sample_audio = np.ones(16000, dtype=np.int16) * 1500
    await ve._handle_utterance(sample_audio)  # Valid wake-word command -> executes "open Chrome" and closes free window
    await ve._handle_utterance(sample_audio)  # Background speech right afterward -> IGNORED!
    pending_state["pending"] = True
    await ve._handle_utterance(sample_audio)  # Pending confirmation active -> "yes" IS accepted!

    assert heard_cmds == ["open Chrome", "yes"]


@pytest.mark.asyncio
async def test_autonomous_mode_skips_all_confirmations_while_keeping_blocklist(tmp_path: Path) -> None:
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.security import SecurityGate, is_shell_command_blocked

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))

    # Enable full autonomous access as requested by user
    s = db.get_settings()
    s.permissions = PermissionProfile(
        allow_application_launch=True,
        allow_file_operations=True,
        allow_browser_open=True,
        allow_screen_reading=True,
        allow_ui_automation=True,
        allow_antigravity_integration=True,
        allow_shell_commands=True,
        allow_elevated_operations=True,
        confirm_destructive_actions=False,
        confirm_external_actions=False,
        autonomous_mode=True,
    )
    db.save_settings(s)

    for tname in ("send_to_antigravity", "ask_chatgpt", "send_discord_dm", "edit_file", "copy_path", "run_shell_command", "click_ui_element"):
        res = await sec.request_confirmation(
            tool_name=tname,
            title=f"Auto {tname}",
            description="Autonomous check",
            details={"prompt": "test"},
        )
        assert res["approved"] is True
        assert sec.list_pending() == []

    # Catastrophic OS commands remain blocked regardless of autonomous_mode
    assert is_shell_command_blocked("format C:") is True
    assert is_shell_command_blocked("rm -rf /") is True


def test_is_mostly_black_rejects_flat_uniform_surface() -> None:
    from PIL import Image, ImageDraw
    from kai_backend.tools.ocr import _is_mostly_black

    black_img = Image.new("RGB", (64, 64), (0, 0, 0))
    flat_grey_dwm = Image.new("RGB", (64, 64), (36, 36, 36))
    real_ui = Image.new("RGB", (64, 64), (24, 24, 24))
    ImageDraw.Draw(real_ui).rectangle([10, 10, 48, 28], fill=(240, 240, 240))

    assert _is_mostly_black(black_img) is True
    assert _is_mostly_black(flat_grey_dwm) is True
    assert _is_mostly_black(real_ui) is False


@pytest.mark.asyncio
async def test_ui_lock_timeout_recovers_without_deadlocking_subsequent_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import kai_backend.tools.registry as reg_mod
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)

    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    mem = MemoryManager(db)
    executor = reg_mod.ToolExecutor(db=db, memory=mem, tasks=tasks, security=sec)

    monkeypatch.setattr(reg_mod, "_UI_LOCK_WAIT_SEC", 0.05)
    monkeypatch.setattr(reg_mod, "_ui_timeout_for", lambda _n: 0.05)

    calls = {"n": 0}

    async def fake_dispatch(name: str, args: dict, *, conversation_id=None, project_id=None):
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(0.25)
            return {"ok": True}
        return {"ok": True, "window": args.get("target")}

    monkeypatch.setattr(executor, "_dispatch", fake_dispatch)

    first = await executor.execute("control_window", {"target": "WhatsApp", "operation": "focus"})
    assert first["ok"] is False
    assert "Timed out" in first["error"]
    assert not executor._ui_lock.locked()

    second = await executor.execute("control_window", {"target": "Chrome", "operation": "focus"})
    assert second == {"ok": True, "window": "Chrome"}


def test_whatsapp_new_chat_phone_digits_and_send_button_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    import types
    import kai_backend.tools.workflows as wf

    class DummyControl:
        def GetScrollItemPattern(self):
            return None

    activated: list[str] = []
    pasted: list[tuple[str, bool]] = []
    sent_keys: list[str] = []
    state = {"stage": "initial"}

    fake_win = {"hwnd": 777, "title": "WhatsApp", "class_name": "ApplicationFrameWindow", "bounds": {"left": 0, "top": 0, "right": 1200, "bottom": 800}}
    monkeypatch.setattr(wf, "_ensure_desktop_window", lambda *_a, **_k: fake_win)
    monkeypatch.setattr(wf, "_bring_to_front", lambda *_a, **_k: True)
    monkeypatch.setattr(wf, "capture_window_image", lambda *_a, **_k: None)
    monkeypatch.setattr(wf.win32gui, "GetWindowText", lambda _h: "WhatsApp")

    class FakeAuto:
        @staticmethod
        def UIAutomationInitializerInThread():
            class _Ctx:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            return _Ctx()

        @staticmethod
        def ControlFromHandle(_h):
            return DummyControl()

        @staticmethod
        def SendKeys(keys: str, waitTime: float = 0.0):
            sent_keys.append(keys)

    monkeypatch.setattr(wf, "auto", FakeAuto)

    def fake_activate(item, *, focus_only: bool = False, button: str = "left"):
        name = str(item.get("name") or "")
        activated.append(name)
        if name == "New chat":
            state["stage"] = "new_chat"
        elif name in ("Mom ❤️", "+91 99098 80788"):
            state["stage"] = "chat_open"
        elif name == "Send":
            state["stage"] = "sent"
        return True, "click", (100, 100)

    def fake_paste(text: str, *, clear_first: bool = False, press_enter: bool = False):
        pasted.append((text, press_enter))
        if not press_enter:
            state["stage"] = "search_results"
        elif state["stage"] == "chat_open":
            state["stage"] = "leftover_text"

    monkeypatch.setattr(wf, "_activate_uia_item", fake_activate)
    monkeypatch.setattr(wf, "_paste_text_sync", fake_paste)

    def fake_scan_mom(_root, _max_scan: int = 900, _timeout: float = 1.3, **_kwargs):
        st = state["stage"]
        if st == "initial":
            return [
                {"name": "New chat", "type": "ButtonControl", "bounds": [120, 70, 180, 100], "offscreen": False},
                {"name": "Type a message", "type": "EditControl", "bounds": [500, 720, 1100, 760], "offscreen": False},
            ]
        if st == "new_chat":
            return [
                {"name": "Search name or number", "type": "EditControl", "bounds": [80, 110, 320, 145], "offscreen": False},
            ]
        if st == "search_results":
            return [
                {"name": "Search name or number", "type": "EditControl", "bounds": [80, 110, 320, 145], "offscreen": False},
                {"name": "Mom ❤️", "type": "ListItemControl", "bounds": [80, 210, 320, 260], "offscreen": False},
            ]
        if st == "chat_open":
            return [
                {"name": "Mom ❤️", "type": "TextControl", "bounds": [500, 70, 620, 95], "offscreen": False},
                {"name": "Type a message", "type": "EditControl", "bounds": [500, 720, 1100, 760], "offscreen": False},
            ]
        return [
            {"name": "Type a message", "type": "EditControl", "bounds": [500, 720, 1100, 760], "value": "hi", "offscreen": False},
            {"name": "Send", "type": "ButtonControl", "bounds": [1120, 720, 1170, 760], "offscreen": False},
        ]

    monkeypatch.setattr(wf, "_collect_uia_fast", fake_scan_mom)

    res_mom = wf._send_chat_app_message_sync("whatsapp", "mom", "hi")
    assert res_mom["ok"] is True
    assert "New chat" in activated
    assert "Mom ❤️" in activated
    assert "Send" in activated
    assert ("hi", True) in pasted

    # Phone number normalization test (+91 99098 80788 matches 9909880788)
    state["stage"] = "new_chat"
    activated.clear()
    pasted.clear()

    def fake_scan_phone(_root, _max_scan: int = 900, _timeout: float = 1.3, **_kwargs):
        st = state["stage"]
        if st == "new_chat":
            return [{"name": "Search name or number", "type": "EditControl", "bounds": [80, 110, 320, 145], "offscreen": False}]
        if st == "search_results":
            return [
                {"name": "Search name or number", "type": "EditControl", "bounds": [80, 110, 320, 145], "offscreen": False},
                {"name": "+91 99098 80788", "type": "ListItemControl", "bounds": [80, 210, 320, 260], "offscreen": False},
            ]
        if st == "chat_open":
            return [
                {"name": "+91 99098 80788", "type": "TextControl", "bounds": [500, 70, 680, 95], "offscreen": False},
                {"name": "Type a message", "type": "EditControl", "bounds": [500, 720, 1100, 760], "offscreen": False},
            ]
        return [{"name": "Type a message", "type": "EditControl", "bounds": [500, 720, 1100, 760], "value": "", "offscreen": False}]

    monkeypatch.setattr(wf, "_collect_uia_fast", fake_scan_phone)
    res_phone = wf._send_chat_app_message_sync("whatsapp", "9909880788", "hi")
    assert res_phone["ok"] is True
    assert "+91 99098 80788" in activated


@pytest.mark.asyncio
async def test_open_whatsapp_fast_path_and_nonblocking_voice_queue(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.voice.engine import VoiceEngine

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)

    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    mem = MemoryManager(db)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=lambda _e: asyncio.sleep(0))

    recorded: list[tuple[str, dict]] = []

    async def fake_exec(name: str, args: dict, **_kw):
        recorded.append((name, args))
        return {"ok": True, "message": f"Sent WhatsApp message \"{args['message']}\" to {args['recipient']}."}

    monkeypatch.setattr(orch.tools, "execute", fake_exec)
    conv = db.create_conversation("WhatsApp Fast Path")
    msg = await orch.handle_user_message(conversation_id=conv["id"], text="open whatsapp and then message mom hi")
    assert ("send_app_message", {"app_name": "WhatsApp", "recipient": "mom", "message": "hi"}) in recorded
    assert "mom" in msg["content"].lower()

    # Verify non-blocking concurrent voice queue preserves order without blocking command execution
    s.voice.wake_word_enabled = False
    db.save_settings(s)
    started_cmds: list[str] = []
    cmd_release = asyncio.Event()

    async def fake_cmd(text: str, _live: bool) -> None:
        started_cmds.append(text)
        await cmd_release.wait()

    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=fake_cmd)
    ve._live_voice = True
    seq = iter(["open chrome", "open whatsapp and message mom hi"])

    async def fake_stt(_audio):
        return next(seq)

    monkeypatch.setattr(ve, "transcribe_audio", fake_stt)
    sample = np.ones(16000, dtype=np.int16) * 1500
    await ve._enqueue_utterance(sample)
    await ve._enqueue_utterance(sample)
    await asyncio.sleep(0.05)
    assert started_cmds == ["open chrome", "open whatsapp and message mom hi"]
    cmd_release.set()
    await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_research_web_and_named_workflows_and_find_tasks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import kai_backend.tools.system_tools as st
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools.registry import ToolExecutor

    proj_dir = tmp_path / "NeedoraProj"
    proj_dir.mkdir()
    (proj_dir / "main.py").write_text("# TODO: wire webhook verification\nprint('ok')\n", encoding="utf-8")

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)
    db.create_project("NeedoraProj", str(proj_dir), "demo")

    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    mem = MemoryManager(db)
    executor = ToolExecutor(db=db, memory=mem, tasks=tasks, security=sec)

    # Seed tasks for find_tasks search
    t1 = await tasks.create_task("Needora backend deploy", ["Build API"])
    await tasks.fail_task(t1["id"], "Port 8000 busy")
    t2 = await tasks.create_task("WhatsApp hello", ["Open WhatsApp"])
    await tasks.complete_task(t2["id"], "Sent")

    found_fail = await executor.execute("find_tasks", {"query": "Needora", "status": "failed"})
    assert found_fail["ok"] is True
    assert found_fail["count"] == 1
    assert found_fail["tasks"][0]["id"] == t1["id"]

    # Mock DDG research_web + webpage fetch
    class _FakeResp:
        def __init__(self, url: str, status: int, text: str = "", json_data=None):
            self.url = url
            self.status_code = status
            self.text = text
            self._json = json_data

        def json(self):
            return self._json

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url: str, **kw):
            if "api.duckduckgo.com" in url:
                return _FakeResp(url, 200, json_data={"AbstractText": "FastAPI supports async WebSockets natively.", "AbstractURL": "https://fastapi.tiangolo.com/ws", "Heading": "FastAPI"})
            html_doc = '<a class="result__a" href="https://example.org/fastapi-guide">FastAPI Auth Guide</a><a class="result__snippet">Use OAuth2 with JWT tokens cleanly.</a>'
            return _FakeResp(url, 200, text=html_doc)

    monkeypatch.setattr(st.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setattr(st, "fetch_webpage_text", lambda url, max_chars=2200: asyncio.sleep(0, result={"ok": True, "url": url, "title": "FastAPI Auth Guide", "text": "Extracted OAuth2 details."}))

    rw = await executor.execute("research_web", {"query": "FastAPI WebSockets", "max_results": 4, "fetch_top": 1})
    assert rw["ok"] is True
    assert "FastAPI supports async WebSockets" in rw["instant_answer"]
    assert any("example.org" in r["url"] for r in rw["results"])

    # Workflows
    wfs = await executor.execute("list_workflows", {})
    assert wfs["ok"] is True and wfs["count"] >= 5

    scan = await executor.execute("run_workflow", {"workflow_name": "project_deep_scan", "target": "NeedoraProj"})
    assert scan["ok"] is True
    assert scan["todo_count"] >= 1


@pytest.mark.asyncio
async def test_multi_task_decomposer_splits_and_runs_parallel_subworkers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.subworkers import decompose_multi_task_command
    from kai_backend.tasks import TaskManager

    # Verify cohesive workflows are NOT wrongly split
    assert decompose_multi_task_command("open discord message krunal5082 in direct message send hi") == []
    assert decompose_multi_task_command("open chatgpt and make prompt of needora backend and send it over to needora antigravity chat") == []

    # Verify genuine multi-task command splits into specialized workers
    specs = decompose_multi_task_command("open Chrome, check my system info, and research FastAPI WebSockets online")
    assert len(specs) == 3
    assert [s["specialty"] for s in specs] == ["desktop_ops", "workflow_runner", "web_researcher"]

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)
    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)
    launched: list[str] = []
    monkeypatch.setattr("kai_backend.tools.registry.launch_application", lambda target, new_window=False, wait_for_window=3.0: launched.append(target) or {"ok": True, "matched_name": target, "message": f"Launched {target}."})

    conv = db.create_conversation("ParallelWorkers")
    msg = await orch.handle_user_message(
        conversation_id=conv["id"],
        text="check my system info, find all tasks, and open Chrome",
    )
    assert launched == ["Chrome"]
    assert "3 parallel sub-workers" in msg["content"]
    assert any(ev.get("type") == "subworkers_started" for ev in events)
    assert any(ev.get("type") == "subworkers_completed" for ev in events)


def test_semantic_tool_pruning_keeps_schemas_compact_and_focused() -> None:
    from kai_backend.tools.registry import OPENAI_TOOLS_SCHEMA, select_tools_for_query

    comms = select_tools_for_query("message mom hi", specialist="comms_worker", include_subworkers=False)
    comms_names = {t["function"]["name"] for t in comms}
    assert "send_app_message" in comms_names and "send_discord_dm" in comms_names
    assert len(comms) < 12 < len(OPENAI_TOOLS_SCHEMA)

    sup = select_tools_for_query("research python asyncio docs online")
    sup_names = {t["function"]["name"] for t in sup}
    assert "research_web" in sup_names
    assert "dispatch_subworkers" in sup_names
    assert len(sup) < len(OPENAI_TOOLS_SCHEMA)


@pytest.mark.asyncio
async def test_anti_hallucination_and_circuit_breaker_stops_fake_sent_loops(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager

    # 1. Truth verification overrides false 'Sent' claim
    honest = AiOrchestrator._enforce_truthful_reply(
        'Sent Discord DM "Hi" to dharm08058.\n[Tools used: fake]',
        [{"name": "send_discord_dm", "arguments": {"recipient": "Dharmo", "message": "Hi"}, "result": {"ok": False, "error": "Could not find Discord user 'Dharmo'."}}],
    )
    assert "Could not complete" in honest
    assert "[Tools used:" not in honest

    # 2. Circuit breaker stops after 2 failing Discord attempts instead of looping 9 times
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)
    db.set_api_key("Groq", "gsk_mocked")
    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    mem = MemoryManager(db)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=lambda _e: asyncio.sleep(0))

    attempt_names: list[str] = []

    async def fake_fail_dispatch(name: str, args: dict, **_kw):
        if name in ("send_discord_dm", "send_app_message"):
            attempt_names.append(str(args.get("recipient")))
            return {"ok": False, "error": f"Could not find Discord user '{args.get('recipient')}'."}
        return {"ok": True}

    monkeypatch.setattr(orch.tools, "execute", fake_fail_dispatch)

    step = {"n": 0}

    class _LoopResp:
        status_code = 200

        def __init__(self, idx: int) -> None:
            self.idx = idx

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aiter_lines(self):
            names = ("Dharmo", "Dharma", "Karma", "DharmX")
            pick = names[min(self.idx - 1, len(names) - 1)]
            yield f'data: {{"choices":[{{"delta":{{"tool_calls":[{{"index":0,"id":"c{self.idx}","function":{{"name":"send_discord_dm","arguments":"{{\\"recipient\\": \\"{pick}\\", \\"message\\": \\"Hi\\"}}"}}}}]}}}}]}}'
            yield "data: [DONE]"

    class _LoopClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, *a, **k):
            step["n"] += 1
            return _LoopResp(step["n"])

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _LoopClient)
    conv = db.create_conversation("AntiLoop")
    reply = await orch.handle_user_message(conversation_id=conv["id"], text="send discord message to Dharmo saying Hi")
    assert len(attempt_names) == 2
    assert "Could not find Discord user" in reply["content"]


def test_voice_echo_suppression_wake_dedup_and_contact_repair(tmp_path: Path) -> None:
    from kai_backend.database import Database
    from kai_backend.voice.engine import VoiceEngine
    from kai_backend.voice.transcript_repair import repair_transcript

    # Repeated mic wake echo collapses cleanly
    dedup = repair_transcript("Hello Hey KAI Hello KAI Hello KAI Hey KAI!")
    assert dedup.lower().count("kai") == 1

    # Saved 5-char Indian name 'Dharm' repairs phonetic ASR slip 'Dharmo' cleanly
    repaired = repair_transcript("send message to Dharmo", contacts_and_facts=["Dharm"])
    assert "Dharm" in repaired and "Dharmo" not in repaired

    # VoiceEngine suppresses its own recent TTS output captured back via mic
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    s = db.get_settings()
    s.voice.tts_enabled = True
    s.voice.tts_muted = False
    db.save_settings(s)
    ve.enqueue_speech("Ready. Give me an order or multiple tasks at once.")
    assert ve._is_tts_self_echo("Give me an order or multiple tasks") is True
    assert ve._is_tts_self_echo("open WhatsApp and message mom hi") is False


@pytest.mark.asyncio
async def test_gujarati_hindi_multilingual_wake_and_command_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.config import PermissionProfile
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.multilingual import normalize_multilingual_command
    from kai_backend.security import SecurityGate
    from kai_backend.subworkers import decompose_multi_task_command
    from kai_backend.tasks import TaskManager
    from kai_backend.voice.wake_word import WakeWordGate

    # 1. WakeWordGate recognizes Gujarati, Hindi & Romanized wake variants
    gate = WakeWordGate("hey kai", sensitivity=0.65)
    assert gate.accept("હે કાય ક્રોમ ખોલ").command == "ક્રોમ ખોલ"
    assert gate.accept("हे काई क्रोम खोलो").command == "क्रोम खोलो"
    assert gate.accept("કાઈ, વોટ્સએપ ખોલ").command == "વોટ્સએપ ખોલ"

    # 2. Gujarati / Hindi / Gujlish intent normalization + multi-task parallel decomposition
    n_gu = normalize_multilingual_command("વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ")
    assert n_gu["language"] == "gu"
    assert n_gu["normalized"].lower() == "open whatsapp and message mom hi"

    n_hi = normalize_multilingual_command("मम्मी को व्हाट्सएप पर हाय भेजो")
    assert n_hi["language"] == "hi"
    assert n_hi["normalized"].lower() == "open whatsapp and message mom hi"

    n_gujlish = normalize_multilingual_command("whatsapp khol ane mummy ne hi mokal")
    assert n_gujlish["language"] == "gujlish"
    assert n_gujlish["normalized"].lower() == "open whatsapp and message mom hi"

    n_multi = normalize_multilingual_command("ક્રોમ ખોલ, મારું સીપીયુ અને બેટરી ચેક કરો, અને ઓનલાઇન ફાસ્ટએપીઆઈ શોધો")
    sub_specs = decompose_multi_task_command(n_multi["normalized"])
    assert len(sub_specs) == 3
    assert [s["specialty"] for s in sub_specs] == ["desktop_ops", "workflow_runner", "web_researcher"]

    # 3. End-to-end orchestrator executes Gujarati WhatsApp order & instant Gujarati greeting
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.permissions = PermissionProfile(autonomous_mode=True)
    db.save_settings(s)
    orch = AiOrchestrator(db=db, memory=MemoryManager(db), tasks=TaskManager(db, lambda _e: asyncio.sleep(0)), security=SecurityGate(db, lambda _e: asyncio.sleep(0)), broadcaster=lambda _e: asyncio.sleep(0))

    conv = db.create_conversation("Gujarati")
    greet = await orch.handle_user_message(conversation_id=conv["id"], text="નમસ્તે")
    assert "તૈયાર છું" in greet["content"]

    exec_calls: list[tuple[str, dict]] = []

    async def fake_exec(name: str, args: dict, **_kw):
        exec_calls.append((name, args))
        return {"ok": True, "message": f"Sent {args.get('app_name', '')} message to {args.get('recipient', '')}."}

    monkeypatch.setattr(orch.tools, "execute", fake_exec)
    gu_msg = await orch.handle_user_message(conversation_id=conv["id"], text="વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ")
    assert ("send_app_message", {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}) in exec_calls
    assert "Mom" in gu_msg["content"]


def test_script_aware_tts_and_multilingual_whisper_prompt(tmp_path: Path) -> None:
    from kai_backend.database import Database
    from kai_backend.multilingual import expand_recipient_aliases
    from kai_backend.voice.engine import VoiceEngine

    assert VoiceEngine._pick_voice_for_text("તમારું કામ થઈ ગયું છે.", "en-US-AriaNeural") == "gu-IN-DhwaniNeural"
    assert VoiceEngine._pick_voice_for_text("आपका काम पूरा हो गया है।", "en-US-AriaNeural") == "hi-IN-SwaraNeural"
    assert VoiceEngine._pick_voice_for_text("Chrome opened.", "en-US-AriaNeural") == "en-US-AriaNeural"
    assert "Mom" in expand_recipient_aliases("મમ્મી") and "Mummy" in expand_recipient_aliases("મમ્મી")

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    voice_ids = {v["id"] for v in ve.list_voices()}
    assert {"gu-IN-DhwaniNeural", "hi-IN-SwaraNeural", "en-US-AriaNeural"}.issubset(voice_ids)
    w_prompt = ve._build_whisper_prompt()
    assert "હે કાય" in w_prompt and "हे काई" in w_prompt


@pytest.mark.asyncio
async def test_indic_training_engine_chatgpt_teacher_and_finetune_export(tmp_path: Path) -> None:
    import json
    from kai_backend.database import Database
    from kai_backend.tools.registry import OPENAI_TOOLS_SCHEMA, ToolExecutor
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.training import IndicTrainingEngine

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    valid_names = {str(t["function"]["name"]) for t in OPENAI_TOOLS_SCHEMA}
    trainer = IndicTrainingEngine(db, valid_names)

    stats = db.get_training_stats()
    assert stats["total"] >= 25
    assert trainer.retrieve_similar("ક્રોમ ખોલ", top_k=2)[0]["tool_name"] == "launch_application"

    # Mock free ChatGPT Desktop teacher returning mixed Gujarati/Hindi JSON (including 1 invalid tool that must be rejected!)
    async def fake_chatgpt_teacher(_prompt: str):
        return {
            "ok": True,
            "response": json.dumps([
                {
                    "language": "gu",
                    "utterance": "વિઝ્યુઅલ સ્ટુડિયો કોડ ખોલી આપ",
                    "normalized_intent": "open VS Code",
                    "tool_name": "launch_application",
                    "arguments": {"target": "VS Code"},
                    "assistant_reply": "વીએસ કોડ ખોલી દીધું છે.",
                },
                {
                    "language": "hi",
                    "utterance": "अवैध टूल टेस्ट",
                    "normalized_intent": "invalid tool",
                    "tool_name": "nonexistent_dangerous_tool",
                    "arguments": {},
                },
            ], ensure_ascii=False),
        }

    tr_res = await trainer.train_from_teacher(
        topic="code editors",
        count=4,
        source="chatgpt_desktop",
        ask_chatgpt_fn=fake_chatgpt_teacher,
    )
    assert tr_res["ok"] is True
    assert tr_res["added_count"] == 1
    assert tr_res["rejected_count"] == 1
    assert trainer.retrieve_similar("વિઝ્યુઅલ સ્ટુડિયો કોડ", top_k=2)[0]["utterance"] == "વિઝ્યુઅલ સ્ટુડિયો કોડ ખોલી આપ"

    # Manual teach tool + cloud-only export bundle (ChatML JSONL + Free Colab QLoRA script, no local Ollama build)
    executor = ToolExecutor(db=db, memory=MemoryManager(db), tasks=TaskManager(db, lambda _e: asyncio.sleep(0)), security=SecurityGate(db, lambda _e: asyncio.sleep(0)), training_engine=trainer)
    taught = await executor.execute("teach_kai", {"utterance": "મારું કમ્પ્યુટર માહિતી આપ", "tool_name": "get_system_info", "arguments": {}, "language": "gu"})
    assert taught["ok"] is True

    exp = await executor.execute("export_finetune_dataset", {})
    assert exp["ok"] is True
    assert exp["cloud_only"] is True
    assert "modelfile_path" not in exp
    jsonl_p = Path(exp["jsonl_path"])
    colab_p = Path(exp["colab_script_path"])
    assert jsonl_p.exists() and len(jsonl_p.read_text(encoding="utf-8").splitlines()) >= 40
    assert "FastLanguageModel" in colab_p.read_text(encoding="utf-8")


def test_live_api_training_stats_and_teach_endpoints(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from kai_backend.main import create_app

    app = create_app(data_dir=tmp_path, api_token="secret-tok")
    client = TestClient(app)
    hdrs = {"Authorization": "Bearer secret-tok"}

    st = client.get("/api/training/stats", headers=hdrs)
    assert st.status_code == 200 and st.json()["total"] >= 40

    taught = client.post(
        "/api/training/teach",
        headers=hdrs,
        json={"utterance": "હાય મોકલો મમ્મીને", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}},
    )
    assert taught.status_code == 200 and taught.json()["ok"] is True

    exp = client.post("/api/training/export", headers=hdrs, json={"format": "chatml_colab"})
    assert exp.status_code == 200 and exp.json()["ok"] is True
    assert exp.json()["cloud_only"] is True


@pytest.mark.asyncio
async def test_cloud_only_teacher_skips_ollama_and_trains_indic(tmp_path: Path, monkeypatch) -> None:
    import json
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.multilingual import normalize_multilingual_command
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager

    # Verify enhanced Gujarati & Hindi ChatGPT/YouTube/timer normalization
    g_chat = normalize_multilingual_command("ચેટજીપીટી ને પૂછ python script")
    assert g_chat["language"] == "gu" and "ask chatgpt" in g_chat["normalized"]
    h_yt = normalize_multilingual_command("यूट्यूब पर lo-fi music")
    assert h_yt["language"] == "hi" and "youtube" in h_yt["normalized"]

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    s = db.get_settings()
    s.ai.provider = "Ollama"
    s.ai.model = "llama3.2"
    db.save_settings(s)
    db.set_api_key("OpenRouter", "or-free-key-test")

    called_urls: list[str] = []

    class FakeResp:
        status_code = 200
        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps([
                                {
                                    "language": "hi",
                                    "utterance": "मम्मी को व्हाट्सएप पर शुभ रात्रि बोलो",
                                    "normalized_intent": "send message to Mom on WhatsApp saying good night",
                                    "tool_name": "send_app_message",
                                    "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "good night"},
                                    "assistant_reply": "मम्मी को व्हाट्सएप पर शुभ रात्रि भेज दिया।",
                                }
                            ], ensure_ascii=False)
                        }
                    }
                ]
            }

    class FakeClient:
        def __init__(self, **_kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **_kw):
            called_urls.append(url)
            return FakeResp()

    import kai_backend.ai_orchestrator as aio_mod
    monkeypatch.setattr(aio_mod.httpx, "AsyncClient", FakeClient)

    async def noop_bcast(_ev): return None
    orch = AiOrchestrator(db=db, memory=MemoryManager(db), tasks=TaskManager(db, noop_bcast), security=SecurityGate(db, noop_bcast), broadcaster=noop_bcast)

    res = await orch.tools.execute("train_kai_from_ai", {"topic": "messaging", "count": 4, "source": "cloud_free"})
    assert res["ok"] is True
    assert res["source"].startswith("cloud_free:OpenRouter")
    assert called_urls and all("127.0.0.1" not in u and "11434" not in u for u in called_urls)


def test_gujarati_joined_postpositions_numerals_and_whisper_prompt(tmp_path: Path) -> None:
    from kai_backend.database import Database
    from kai_backend.multilingual import normalize_multilingual_command
    from kai_backend.tools.registry import select_tools_for_query
    from kai_backend.voice.engine import VoiceEngine

    # Glued Gujarati suffixes, Gujarati numerals, tile 'બાજુ' protection, and Gujlish 'mokli de'
    assert normalize_multilingual_command("મમ્મીને વોટ્સએપમાં હાય મોકલી દે")["normalized"] == "open WhatsApp and message Mom hi"
    assert normalize_multilingual_command("ક્રોમ અને વીએસ કોડ બાજુ બાજુ ગોઠવી આપ")["normalized"] == "tile Chrome and VS Code"
    assert normalize_multilingual_command("૫ મિનિટનું ટાઇમર મૂકી દે")["normalized"] == "set a timer for 5 minutes"
    assert normalize_multilingual_command("mummy ne whatsapp par hi mokli de")["normalized"] == "open WhatsApp and message Mom hi"
    assert normalize_multilingual_command("ડિસ્કોર્ડમાં ધર્મને હેલો કહો")["normalized"] == "open Discord and message ધર્મ hello"

    # Gujarati cue retention in tool pruning
    pruned_gu_msgs = {t["function"]["name"] for t in select_tools_for_query("મમ્મીને વોટ્સએપમાં હાય મોકલ")}
    assert "send_app_message" in pruned_gu_msgs
    pruned_gu_sys = {t["function"]["name"] for t in select_tools_for_query("બેટરી અને સીપીયુ કેટલું છે")}
    assert "get_system_info" in pruned_gu_sys

    # Language-pure Gujarati Whisper prompt (must NOT bleed Devanagari characters into gu decoding)
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    gu_prompt = ve._build_whisper_prompt("gu")
    assert "હે કાય" in gu_prompt and "વોટ્સએપ" in gu_prompt
    assert not any("\u0900" <= ch <= "\u097f" for ch in gu_prompt)

    # Trilingual offline core lexicon & stemmer + tool execution
    from kai_backend.tools.registry import OPENAI_TOOLS_SCHEMA, ToolExecutor
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager

    ex = ToolExecutor(
        db=db,
        memory=MemoryManager(db),
        tasks=TaskManager(db, lambda _e: asyncio.sleep(0)),
        security=SecurityGate(db, lambda _e: asyncio.sleep(0)),
    )
    assert any(t["function"]["name"] == "lookup_dictionary" for t in OPENAI_TOOLS_SCHEMA)
    lu_gu = ex.lexicon.lookup("સંગીત")
    assert lu_gu["ok"] is True and any("music" in m["translations"] for m in lu_gu["matches"])
    lu_en = ex.lexicon.lookup("computer")
    assert lu_en["ok"] is True and any(m["lang_pair"] == "en_gu" for m in lu_en["matches"])
    assert ex.lexicon.extract_text_glosses("મારું સંગીત વધાર").get("સંગીત") == "music"


@pytest.mark.asyncio
async def test_orphaned_task_reap_cancel_and_delete_endpoint(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from kai_backend.database import Database, utc_now
    from kai_backend.main import create_app
    from kai_backend.tasks import TaskManager

    # Seed an orphaned in_progress task left over from an interrupted run
    db_pre = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    now_s = utc_now()
    db_pre.save_task({
        "id": "tsk_orphan_01",
        "conversation_id": "conv_old",
        "title": "WhatsApp message to 9909880788",
        "status": "in_progress",
        "progress": 0,
        "current_step": "Open WhatsApp",
        "summary": "",
        "error": "",
        "steps": [{"id": "s1", "step_index": 0, "label": "Open WhatsApp", "status": "in_progress", "detail": ""}],
        "created_at": now_s,
        "updated_at": now_s,
    })

    # Reaping on TaskManager initialization clears stale zombie tasks cleanly
    async def noop_b(_e): return None
    tm = TaskManager(db_pre, noop_b)
    reaped = db_pre.get_task("tsk_orphan_01")
    assert reaped is not None and reaped["status"] == "cancelled"

    # Non-active DB task seeded after startup can still be cancelled directly and deleted via API
    app = create_app(data_dir=tmp_path, api_token="sec")
    client = TestClient(app)
    client.app.state.db.save_task({
        "id": "tsk_db_only",
        "conversation_id": "conv_old",
        "title": "Stuck background check",
        "status": "in_progress",
        "progress": 10,
        "current_step": "Checking",
        "summary": "",
        "error": "",
        "steps": [{"id": "s2", "step_index": 0, "label": "Checking", "status": "in_progress", "detail": ""}],
        "created_at": now_s,
        "updated_at": now_s,
    })
    hdrs = {"Authorization": "Bearer sec"}
    c_res = client.post("/api/tasks/tsk_db_only/cancel", headers=hdrs)
    assert c_res.status_code == 200 and c_res.json()["ok"] is True
    assert client.app.state.db.get_task("tsk_db_only")["status"] == "cancelled"

    d_res = client.delete("/api/tasks/tsk_db_only", headers=hdrs)
    assert d_res.status_code == 200 and d_res.json()["ok"] is True
    assert client.app.state.db.get_task("tsk_db_only") is None


@pytest.mark.asyncio
async def test_gujarati_inltk_export_and_portable_intent_model_import(tmp_path: Path) -> None:
    import csv
    import json
    from fastapi.testclient import TestClient
    from kai_backend.main import create_app
    from kai_backend.training import _char_ngram_vector

    app = create_app(data_dir=tmp_path, api_token="guj-tok")
    client = TestClient(app)
    hdrs = {"Authorization": "Bearer guj-tok"}

    exp = client.post("/api/training/export", headers=hdrs, json={"format": "gujarati_inltk_colab"})
    assert exp.status_code == 200
    body = exp.json()
    assert body["ok"] is True
    assert body["cloud_only"] is True
    assert body["gujarati_example_count"] >= 20
    assert body["gujarati_labels_count"] >= 10

    train_csv = Path(body["gujarati_csv_path"])
    valid_csv = Path(body["gujarati_valid_csv_path"])
    labels_json = Path(body["gujarati_labels_path"])
    colab_py = Path(body["gujarati_colab_script_path"])
    assert train_csv.exists() and valid_csv.exists() and labels_json.exists() and colab_py.exists()

    with train_csv.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) >= 15
    assert all(r["language"] in ("gu", "gujlish") for r in rows)
    assert any(r["label"] == "launch_application" for r in rows)

    labels_meta = json.loads(labels_json.read_text(encoding="utf-8"))
    assert labels_meta["source_repo"] == "https://github.com/goru001/nlp-for-gujarati"
    assert "launch_application" in labels_meta["labels"]

    script_txt = colab_py.read_text(encoding="utf-8")
    assert "setup('gu')" in script_txt
    assert "goru001/nlp-for-gujarati" in script_txt
    assert "kai_gujarati_intent_model.json" in script_txt
    # Also verify generated Colab script is valid Python syntax
    compile(script_txt, str(colab_py), "exec")

    # Build a synthetic Colab-exported portable intent model and hot-load it via API
    chrome_feats = {k: round(v * 6.0, 4) for k, v in _char_ngram_vector("ક્રોમ ખોલો").items()}
    sys_feats = {k: round(v * 6.0, 4) for k, v in _char_ngram_vector("મારું સીપીયુ અને બેટરી ચેક કરો").items()}
    imp = client.post(
        "/api/training/import-intent-model",
        headers=hdrs,
        json={
            "model_type": "gujarati_inltk_distilled_linear",
            "source_repo": "https://github.com/goru001/nlp-for-gujarati",
            "labels": ["launch_application", "get_system_info"],
            "validation_accuracy": 0.95,
            "weights": {
                "launch_application": chrome_feats,
                "get_system_info": sys_feats,
            },
            "biases": {"launch_application": 0.0, "get_system_info": 0.0},
        },
    )
    assert imp.status_code == 200 and imp.json()["loaded"] is True

    stats = client.get("/api/training/stats", headers=hdrs).json()
    assert stats["gujarati_intent_model"]["loaded"] is True
    assert stats["gujarati_intent_model"]["validation_accuracy"] == 0.95

    status_tool = await app.state.orchestrator.tools.execute("training_status", {"query": "ક્રોમ ખોલો"})
    assert status_tool["ok"] is True
    assert status_tool["intent_predictions"][0]["tool_name"] == "launch_application"
    assert status_tool["intent_predictions"][0]["confidence"] > 0.5


@pytest.mark.asyncio
async def test_gujarati_voice_stt_fallbacks_gibberish_retry_and_unicode_echo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types
    import numpy as np
    from kai_backend.config import VoiceSettings
    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.voice import engine as ve_mod
    from kai_backend.voice.engine import VoiceEngine

    # 1. VoiceSettings supports 'gu_en' bilingual STT mode
    assert VoiceSettings(stt_language="gu_en").stt_language == "gu_en"

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    db.create_project("Haxiontech", str(tmp_path / "Haxiontech"))
    mem.remember("fact_dev_contact", "रमेश", scope="global")
    mem.remember("fact_guj_contact", "ધર્મ", scope="global")
    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))

    # 2. Whisper prompts for 'gu' and 'gu_en' emit ZERO Devanagari (\u0900-\u097F), while 'auto' includes both GU & HI
    for lang_mode in ("gu", "gu_en"):
        prompt = ve._build_whisper_prompt(lang_mode)
        assert "હે કાય" in prompt
        assert not any("\u0900" <= ch <= "\u097f" for ch in prompt)
    auto_prompt = ve._build_whisper_prompt("auto")
    assert "હે કાય" in auto_prompt and "हे काई" in auto_prompt

    # 3. _is_suspicious_stt_output detects gibberish, foreign scripts, Devanagari bleed, and low logprob
    assert ve._is_suspicious_stt_output("fuewufhew", target_lang="auto") is True
    assert ve._is_suspicious_stt_output("ક્રોમ привет", target_lang="gu") is True
    assert ve._is_suspicious_stt_output("مرحبا بك", target_lang="auto") is True
    assert ve._is_suspicious_stt_output("你好世界", target_lang="auto") is True
    assert ve._is_suspicious_stt_output("क्रोम खोलो", target_lang="gu") is True
    assert ve._is_suspicious_stt_output("વોટ્સએપ और मम्मी", target_lang="gu_en") is True
    assert ve._is_suspicious_stt_output(
        "ક્રોમ ખોલો",
        target_lang="gu",
        payload={"text": "ક્રોમ ખોલો", "segments": [{"avg_logprob": -1.35}]},
    ) is True
    assert ve._is_suspicious_stt_output("open Chrome and check Haxiontech", target_lang="auto") is False
    assert ve._is_suspicious_stt_output("strengths", target_lang="auto") is False
    assert ve._is_suspicious_stt_output("ક્રોમ ખોલી દે", target_lang="gu_en") is False

    # 4. Zero-key Google SpeechRecognition ('gu-IN') fallback when Groq/OpenAI keys are absent
    sr_calls: list[str] = []

    class _FakeUnknownValueError(Exception):
        pass

    class _FakeRequestError(Exception):
        pass

    class _FakeAudioData:
        def __init__(self, raw_bytes: bytes, sample_rate: int, sample_width: int):
            self.raw_bytes = raw_bytes
            self.sample_rate = sample_rate
            self.sample_width = sample_width

    class _FakeRecognizer:
        def recognize_google(self, _audio_data, language: str = "en-US"):
            sr_calls.append(language)
            if language == "gu-IN":
                return "વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ"
            raise _FakeUnknownValueError()

    fake_sr = types.SimpleNamespace(
        Recognizer=_FakeRecognizer,
        AudioData=_FakeAudioData,
        UnknownValueError=_FakeUnknownValueError,
        RequestError=_FakeRequestError,
    )
    monkeypatch.setitem(sys.modules, "speech_recognition", fake_sr)
    monkeypatch.setattr(ve, "_transcribe_windows_sapi", lambda _audio: "")

    speech_pcm = (2200 * np.sin(np.linspace(0, 24 * np.pi, 16000))).astype(np.int16)
    s = db.get_settings()
    s.voice.stt_engine = "auto"
    s.voice.stt_language = "gu"
    db.save_settings(s)

    zero_key_out = await ve.transcribe_audio(speech_pcm)
    assert zero_key_out == "વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ"
    assert sr_calls == ["gu-IN"]

    # 5. Whisper 'auto' gibberish ('fuewufhew') -> automatic Whisper 'gu' retry (pure Gujarati prompt)
    db.set_api_key("Groq", "gsk_mock_gu")
    whisper_requests: list[dict] = []
    sr_calls.clear()

    class _FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    scenario = {"mode": "auto_gibberish_then_gu_ok"}

    class _FakeAsyncClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kwargs):
            data = dict(kwargs.get("data") or {})
            whisper_requests.append(data)
            if scenario["mode"] == "auto_gibberish_then_gu_ok":
                if "language" not in data:
                    return _FakeResp(200, {"text": "fuewufhew", "segments": [{"no_speech_prob": 0.05, "avg_logprob": -0.35}]})
                return _FakeResp(200, {"text": "વોટ્સ અપ ખોલો", "segments": [{"no_speech_prob": 0.04, "avg_logprob": -0.22}]})
            if scenario["mode"] == "gu_en_bleed_then_sr":
                if data.get("model") == "whisper-large-v3":
                    return _FakeResp(200, {"text": "क्रोम खोली दे", "segments": [{"no_speech_prob": 0.05, "avg_logprob": -0.3}]})
                return _FakeResp(200, {"text": "مرحبا", "segments": [{"no_speech_prob": 0.05, "avg_logprob": -0.3}]})
            return _FakeResp(200, {"text": "open Chrome", "segments": [{"no_speech_prob": 0.02, "avg_logprob": -0.15}]})

    monkeypatch.setattr(ve_mod.httpx, "AsyncClient", _FakeAsyncClient)

    s.voice.stt_language = "auto"
    db.save_settings(s)
    retried_out = await ve.transcribe_audio(speech_pcm)
    assert retried_out == "વોટ્સએપ ખોલો"
    assert "language" not in whisper_requests[0]
    assert whisper_requests[1]["language"] == "gu"
    assert not any("\u0900" <= ch <= "\u097f" for ch in whisper_requests[1]["prompt"])
    assert sr_calls == []

    # 6. 'gu_en' maps to Whisper 'gu' (never 'gu_en'), and if Whisper stays suspicious -> Google 'gu-IN' fallback
    whisper_requests.clear()
    sr_calls.clear()
    scenario["mode"] = "gu_en_bleed_then_sr"
    s.voice.stt_language = "gu_en"
    db.save_settings(s)
    sr_fallback_out = await ve.transcribe_audio(speech_pcm)
    assert sr_fallback_out == "વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ"
    assert all(req.get("language") == "gu" for req in whisper_requests)
    assert "gu-IN" in sr_calls

    # 7. Clean 'auto' English passes straight through without retry or Google SR
    whisper_requests.clear()
    sr_calls.clear()
    scenario["mode"] = "clean_auto_en"
    s.voice.stt_language = "auto"
    db.save_settings(s)
    en_out = await ve.transcribe_audio(speech_pcm)
    assert en_out == "open Chrome"
    assert len(whisper_requests) == 1
    assert "language" not in whisper_requests[0]
    assert sr_calls == []

    # 8. _is_tts_self_echo tokenizes Unicode Gujarati and Hindi without blocking genuine short Gujarati commands
    s.voice.tts_enabled = True
    s.voice.tts_muted = False
    db.save_settings(s)
    ve.enqueue_speech("તમારું ક્રોમ બ્રાઉઝર અને વોટ્સએપ ખોલી દીધું છે.")
    assert ve._is_tts_self_echo("ક્રોમ બ્રાઉઝર અને વોટ્સએપ ખોલી") is True
    assert ve._is_tts_self_echo("તમારું ક્રોમ બ્રાઉઝર") is True
    assert ve._is_tts_self_echo("બેટરી ચેક કરો") is False
    assert ve._is_tts_self_echo("વોલ્યુમ વધારી દે") is False

    ve.enqueue_speech("आपका काम पूरा हो गया है और क्रोम खोल दिया है।")
    assert ve._is_tts_self_echo("काम पूरा हो गया है") is True
    assert ve._is_tts_self_echo("नोटपैड बंद करो") is False


def test_gujarati_transcript_repair_and_lexicon_lookup() -> None:
    from kai_backend.voice.transcript_repair import repair_transcript

    # 1. Gujarati ASR phonetic slips (apps, kinship, commands)
    assert repair_transcript("વોટ્સ અપ ખોલો") == "વોટ્સએપ ખોલો"
    assert repair_transcript("વ્હોટ્સ એપ ખોલો") == "વોટ્સએપ ખોલો"
    assert repair_transcript("શેટ જીપીટી ને પૂછ") == "ચેટજીપીટી ને પૂછ"
    assert repair_transcript("સ્ક્રિન સોટ લે") == "સ્ક્રીનશોટ લે"
    assert repair_transcript("મમ્મિ ને મેસેઝ મોકલ") == "મમ્મી ને મેસેજ મોકલ"
    assert repair_transcript("વી એસ કોર્ટ ખોલો") == "વીએસ કોડ ખોલો"

    # 2. Devanagari-to-Gujarati command repair when Gujarati cues or gu/gu_en target_lang are active
    repaired_cued = repair_transcript("अरे काई व्हाट्सएप अने मम्मी ने हाय मोकल", target_lang="auto")
    assert "વોટ્સએપ" in repaired_cued and "મમ્મી" in repaired_cued and "મોકલ" in repaired_cued
    assert not any("\u0900" <= ch <= "\u097f" for ch in repaired_cued)

    repaired_target_gu = repair_transcript("क्रोम खोलो", target_lang="gu")
    assert repaired_target_gu == "ક્રોમ ખોલો"
    assert not any("\u0900" <= ch <= "\u097f" for ch in repaired_target_gu)

    # 3. Pure Hindi is preserved untouched under 'auto' and 'hi'
    hindi_cmd = "व्हाट्सएप खोलो और मम्मी को हाय भेजो"
    assert repair_transcript(hindi_cmd, target_lang="auto") == hindi_cmd
    assert repair_transcript(hindi_cmd, target_lang="hi") == hindi_cmd

    # 4. known_word_freq Gujarati lookup protects known Gujarati words and helps fuzzy repair
    seen_queries: list[tuple[str, str]] = []

    def fake_known_word_freq(word: str, lang: str = "en") -> int:
        seen_queries.append((word, lang))
        if lang == "gu" and word in {"સાચાશબ્દ", "સંગીત", "કેલ્ક્યુલેટર"}:
            return 500
        return 0

    # 'સાચાશબ્દ' is marked known in Gujarati lexicon so fuzzy matcher leaves it alone
    assert repair_transcript("સાચાશબ્દ બતાવ", known_word_freq=fake_known_word_freq) == "સાચાશબ્દ બતાવ"
    assert ("સાચાશબ્દ", "gu") in seen_queries

    # Unknown Gujarati slip 'સંગિત' repairs to canonical/known Gujarati 'સંગીત', and entity 'ધર્મેશ' repairs 'ધરમેશ'
    assert repair_transcript("સંગિત ચલાવ", known_word_freq=fake_known_word_freq) == "સંગીત ચલાવ"
    assert repair_transcript("ધરમેશ ને મેસેજ મોકલ", contacts_and_facts=["ધર્મેશ"]) == "ધર્મેશ ને મેસેજ મોકલ"

    # 5. English phonetic repair regression preserved
    assert repair_transcript("message exam tech hi", projects=["Haxiontech"]) == "message Haxiontech hi"


def test_expanded_gujarati_multilingual_normalization() -> None:
    from kai_backend.multilingual import normalize_multilingual_command

    # 1. Casual Gujarati verb endings (ખોલી દે / આપ / નાખ / બંધ કરી દે / નાખ)
    assert normalize_multilingual_command("ક્રોમ ખોલી દે")["normalized"] == "open Chrome"
    assert normalize_multilingual_command("નોટપેડ ખોલી આપ")["normalized"] == "open Notepad"
    assert normalize_multilingual_command("વીએસ કોડ ખોલી નાખ")["normalized"] == "open VS Code"
    assert normalize_multilingual_command("ક્રોમ બંધ કરી દે")["normalized"] == "close Chrome"
    assert normalize_multilingual_command("નોટપેડ બંધ કરી નાખ")["normalized"] == "close Notepad"

    # 2. Volume / Mute / Media controls
    assert normalize_multilingual_command("અવાજ વધારી દે")["normalized"] == "volume up"
    assert normalize_multilingual_command("વોલ્યુમ ઓછો કરી આપ")["normalized"] == "volume down"
    assert normalize_multilingual_command("અવાજ મ્યૂટ કરી નાખ")["normalized"] == "mute volume"
    assert normalize_multilingual_command("અવાજ અનમ્યૂટ કરી દે")["normalized"] == "unmute volume"
    assert normalize_multilingual_command("આગળનું ગીત ચલાવો")["normalized"] == "next track"
    assert normalize_multilingual_command("પાછળનું ગીત ચલાવો")["normalized"] == "previous track"
    assert normalize_multilingual_command("ગીત પોઝ કરી દે")["normalized"] == "play pause"

    # 3. Folder / file open
    assert normalize_multilingual_command("ડાઉનલોડ્સ ફોલ્ડર ખોલી દે")["normalized"] == "open Downloads folder"
    assert normalize_multilingual_command("ડોક્યુમેન્ટ્સ ફોલ્ડર ખોલી આપ")["normalized"] == "open Documents folder"
    assert normalize_multilingual_command("ડેસ્કટોપ ખોલી દે")["normalized"] == "open Desktop folder"
    assert normalize_multilingual_command("README.md ફાઈલ ખોલી દે")["normalized"] == "open README.md file"

    # 4. Memory remember / recall
    rem = normalize_multilingual_command("યાદ રાખ કે મને બ્લેક કોફી ગમે છે")
    assert rem["language"] == "gu" and rem["normalized"] == "remember that મને બ્લેક કોફી ગમે છે"
    assert normalize_multilingual_command("મેં શું કહ્યું હતું")["normalized"] == "recall memory"

    # 5. Web / YouTube / Google search
    assert normalize_multilingual_command("ગૂગલ પર પાઈથન ટ્યુટોરિયલ શોધી દે")["normalized"] == "search google for પાઈથન ટ્યુટોરિયલ"
    assert normalize_multilingual_command("યુટ્યુબ પર લોફી મ્યુઝિક ચલાવી દે")["normalized"] == "search youtube for લોફી મ્યુઝિક"
    assert normalize_multilingual_command("ઓનલાઇન ગુજરાતી એનએલપી વિશે શોધી આપ")["normalized"] == "research ગુજરાતી એનએલપી online"

    # 6. Window snap / minimize / minimize all
    assert normalize_multilingual_command("ક્રોમ ને left બાજુ રાખી દે")["normalized"] == "snap Chrome left"
    assert normalize_multilingual_command("વીએસ કોડ ને નાનું કરી દે")["normalized"] == "minimize VS Code"
    assert normalize_multilingual_command("બધી વિન્ડો મિનિમાઇઝ કરી દે")["normalized"] == "minimize all windows"

    # 7. Timer (numerals & Gujarati number words)
    assert normalize_multilingual_command("૫ મિનિટનું ટાઇમર મૂકી દે")["normalized"] == "set a timer for 5 minutes"
    assert normalize_multilingual_command("બે મિનિટનું ટાઇમર મૂકી દે")["normalized"] == "set a timer for 2 minutes"
    assert normalize_multilingual_command("૩૦ સેકન્ડનું ટાઇમર લગાવી દે")["normalized"] == "set a timer for 30 seconds"

    # 8. System info
    assert normalize_multilingual_command("બેટરી અને સીપીયુ ચેક કરી આપ")["normalized"] == "check system info"

    # 9. ChatGPT / Antigravity
    assert normalize_multilingual_command("ચેટજીપીટી ને પૂછ ફાસ્ટએપીઆઈ વિશે")["normalized"] == "ask chatgpt ફાસ્ટએપીઆઈ વિશે"
    ag = normalize_multilingual_command("ચેટજીપીટી થી MyApp નો પ્રોમ્પ્ટ બનાવ અને એન્ટિગ્રેવિટી માં મોકલ")
    assert ag["normalized"] == "open chatgpt and make prompt for MyApp and send to antigravity"

    # 10. Devanagari-bleed recovery with Gujarati cues vs pure Hindi preservation
    bleed = normalize_multilingual_command("क्रोम खोली दे")
    assert bleed["language"] == "gu" and bleed["normalized"] == "open Chrome"
    bleed_msg = normalize_multilingual_command("मम्मी ने व्हाट्सएप पर हाय मोकली दे")
    assert bleed_msg["language"] == "gu" and bleed_msg["normalized"] == "open WhatsApp and message Mom hi"

    pure_hi = normalize_multilingual_command("मम्मी को व्हाट्सएप पर हाय भेजो")
    assert pure_hi["language"] == "hi" and pure_hi["normalized"] == "open WhatsApp and message Mom hi"
    assert normalize_multilingual_command("मेरा सीपीयू और बैटरी चेक करो")["language"] == "hi"


@pytest.mark.asyncio
async def test_gujarati_local_classifier_browser_corpus_endpoints_and_orchestrator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import httpx
    from fastapi.testclient import TestClient
    from kai_backend import training as tr_mod
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.database import Database
    from kai_backend.lexicon import TrilingualLexicon
    from kai_backend.main import create_app
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools.registry import OPENAI_TOOLS_SCHEMA
    from kai_backend.training import IndicTrainingEngine, SEED_TRAINING_EXAMPLES

    valid_names = {str(t["function"]["name"]) for t in OPENAI_TOOLS_SCHEMA}

    # 1. SEED_TRAINING_EXAMPLES has >= 45 Gujarati + Gujlish entries, all schema-valid
    gu_seeds = [row for row in SEED_TRAINING_EXAMPLES if row["language"] in ("gu", "gujlish")]
    assert len(gu_seeds) >= 45

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    trainer = IndicTrainingEngine(db, valid_names)
    for row in SEED_TRAINING_EXAMPLES:
        ok, err_or_payload = trainer.validate_candidate(row)
        assert ok is True, f"Invalid seed {row['utterance']}: {err_or_payload}"

    # 2. Local zero-GPU NumPy Gujarati classifier training, persistence & hot-load prediction
    local_res = trainer.train_local_gujarati_classifier(epochs=24)
    assert local_res["ok"] is True
    assert local_res["model_type"] == "gujarati_local_numpy_linear"
    assert local_res["labels_count"] >= 10
    assert local_res["train_count"] > 0 and local_res["valid_count"] > 0
    assert 0.35 <= local_res["validation_accuracy"] <= 1.0
    model_file = Path(local_res["path"])
    assert model_file.exists() and model_file.name == "kai_gujarati_intent_model.json"
    assert trainer.get_intent_model_status()["loaded"] is True

    assert trainer.predict_gujarati_intent("ક્રોમ ખોલો", top_k=2)[0]["tool_name"] == "launch_application"
    assert trainer.predict_gujarati_intent("બેટરી અને સીપીયુ ચેક કરો", top_k=2)[0]["tool_name"] == "get_system_info"
    assert trainer.predict_gujarati_intent("અવાજ ઓછો કરી દે", top_k=2)[0]["tool_name"] == "control_media"

    # 3. Browser/web corpus training — online mocked (GitHub + Gujarati Wikipedia + Lexicon)
    class _MockWebResp:
        def __init__(self, status_code: int, text: str, json_data: dict | None = None, content_type: str = "application/json"):
            self.status_code = status_code
            self.text = text
            self._json = json_data
            self.headers = {"content-type": content_type}

        def json(self):
            return self._json if self._json is not None else {}

    class _MockOnlineHttpClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url: str, **_kw):
            if "api.github.com" in url:
                return _MockWebResp(200, '{"topics":["gujarati","nlp"]}', {"topics": ["gujarati", "nlp"]})
            if "raw.githubusercontent.com" in url:
                return _MockWebResp(200, "ગુજરાતી ભાષા અને કમ્પ્યુટર શિક્ષણ માટે મોડેલ", content_type="text/plain")
            if "gu.wikipedia.org" in url:
                return _MockWebResp(
                    200,
                    '{"title":"ગુજરાત","extract":"ગુજરાત ભારતનું પશ્ચિમી રાજ્ય છે અને ગુજરાતી તેની ભાષા છે."}',
                    {"title": "ગુજરાત", "extract": "ગુજરાત ભારતનું પશ્ચિમી રાજ્ય છે અને ગુજરાતી તેની ભાષા છે."},
                )
            return _MockWebResp(404, "")

    monkeypatch.setattr(tr_mod.httpx, "AsyncClient", _MockOnlineHttpClient)
    opened_urls: list[str] = []
    monkeypatch.setattr(tr_mod, "open_url", lambda u: opened_urls.append(u) or {"ok": True, "url": u})

    lex = TrilingualLexicon(tmp_path)
    s_perm = db.get_settings()
    s_perm.permissions.allow_browser_open = False
    db.save_settings(s_perm)

    online_res = await trainer.train_from_browser_corpus(
        include_github=True,
        include_wikipedia=True,
        include_lexicon=True,
        open_browser=True,
        lexicon=lex,
    )
    assert online_res["ok"] is True
    assert online_res["added_count"] > 0
    assert online_res["model_retrained"] is True
    assert online_res["fetched_terms_count"] > 0
    assert "github:goru001/nlp-for-gujarati" in online_res["sources_used"]
    assert "wikipedia:gu" in online_res["sources_used"]
    assert "lexicon:trilingual_gu" in online_res["sources_used"]
    assert online_res["browser_opened"] is False
    assert opened_urls == []

    # 4. Browser/web corpus training — offline network failure fallback + permitted browser open
    class _OfflineHttpClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url: str, **_kw):
            raise httpx.ConnectError("offline", request=httpx.Request("GET", url))

    monkeypatch.setattr(tr_mod.httpx, "AsyncClient", _OfflineHttpClient)
    s_perm.permissions.allow_browser_open = True
    db.save_settings(s_perm)

    offline_res = await trainer.train_from_browser_corpus(
        include_github=True,
        include_wikipedia=True,
        include_lexicon=False,
        open_browser=True,
        browser_url="https://github.com/goru001/nlp-for-gujarati",
    )
    assert offline_res["ok"] is True
    assert offline_res["added_count"] > 0
    assert offline_res["model_retrained"] is True
    assert offline_res["browser_opened"] is True
    assert opened_urls == ["https://github.com/goru001/nlp-for-gujarati"]

    # 5. Authenticated FastAPI endpoints for local + browser Gujarati training
    api_app = create_app(data_dir=tmp_path / "api_data", api_token="guj-sec-tok")
    client = TestClient(api_app)
    hdrs = {"Authorization": "Bearer guj-sec-tok"}

    assert client.post("/api/training/train-gujarati-local").status_code == 401
    assert client.post("/api/training/train-browser", json={}).status_code == 401

    local_api = client.post("/api/training/train-gujarati-local", headers=hdrs, json={"epochs": 16})
    assert local_api.status_code == 200
    local_body = local_api.json()
    assert local_body["ok"] is True
    assert local_body["gujarati_intent_model"]["loaded"] is True

    browser_api = client.post(
        "/api/training/train-browser",
        headers=hdrs,
        json={"include_github": True, "include_wikipedia": True, "include_lexicon": True, "open_browser": False},
    )
    assert browser_api.status_code == 200
    browser_body = browser_api.json()
    assert browser_body["ok"] is True
    assert browser_body["model_retrained"] is True
    assert browser_body["gujarati_intent_model"]["loaded"] is True

    stats_api = client.get("/api/training/stats", headers=hdrs)
    assert stats_api.status_code == 200
    assert stats_api.json()["gujarati_intent_model"]["loaded"] is True

    # 6. End-to-end AiOrchestrator Gujarati execution & natural Gujarati reply
    orch_db = Database(db_path=tmp_path / "orch.db", data_dir=tmp_path / "orch_data")
    orch_s = orch_db.get_settings()
    orch_s.permissions.autonomous_mode = True
    orch_db.save_settings(orch_s)
    orch = AiOrchestrator(
        db=orch_db,
        memory=MemoryManager(orch_db),
        tasks=TaskManager(orch_db, lambda _e: asyncio.sleep(0)),
        security=SecurityGate(orch_db, lambda _e: asyncio.sleep(0)),
        broadcaster=lambda _e: asyncio.sleep(0),
    )
    orch.trainer.train_local_gujarati_classifier(epochs=16)
    conv = orch_db.create_conversation("Gujarati E2E")

    # Greeting in Gujarati
    greet = await orch.handle_user_message(conversation_id=conv["id"], text="કેમ છો")
    assert "તૈયાર છું" in greet["content"]

    # Memory remember & recall in Gujarati
    mem_save = await orch.handle_user_message(conversation_id=conv["id"], text="યાદ રાખ કે મારું ફેવરિટ એડિટર VS Code છે")
    assert "યાદ રાખી લીધું છે" in mem_save["content"]
    assert not any("\u0900" <= ch <= "\u097f" for ch in mem_save["content"])

    mem_recall = await orch.handle_user_message(conversation_id=conv["id"], text="મેં શું કહ્યું હતું")
    assert "યાદ રાખેલી માહિતી" in mem_recall["content"] and "VS Code" in mem_recall["content"]

    # Gujarati tool execution via mocked executor (volume up + folder open) with natural Gujarati replies
    exec_calls: list[tuple[str, dict]] = []

    async def fake_tool_exec(name: str, args: dict, **_kw):
        exec_calls.append((name, args))
        if name == "control_media":
            return {"ok": True, "message": "Adjusted volume_up."}
        if name == "open_folder":
            return {"ok": True, "message": f"Opened folder {args.get('path', '')}."}
        return {"ok": True, "message": "Done."}

    monkeypatch.setattr(orch.tools, "execute", fake_tool_exec)
    vol_reply = await orch.handle_user_message(conversation_id=conv["id"], text="અવાજ વધારી દે")
    assert ("control_media", {"action": "volume_up"}) in exec_calls
    assert "વોલ્યુમ વધારી દીધો છે" in vol_reply["content"]

    folder_reply = await orch.handle_user_message(conversation_id=conv["id"], text="ડાઉનલોડ્સ ફોલ્ડર ખોલી દે")
    assert ("open_folder", {"path": "Downloads"}) in exec_calls
    assert "Downloads" in folder_reply["content"] and "ખોલી દીધું છે" in folder_reply["content"]

    # Mocked LLM turn verifies Gujarati intent prediction + natural Gujarati reply
    import kai_backend.ai_orchestrator as aio_mod

    orch_db.set_api_key("Groq", "gsk_mock_orch")
    captured_llm_payloads: list[dict] = []

    class _FakeLlmStreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"તમારી સિસ્ટમની માહિતી અને મદદ માટે હું તૈયાર છું!"}}]}'
            yield "data: [DONE]"

    class _FakeLlmResp:
        status_code = 200

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "તમારી સિસ્ટમની માહિતી અને મદદ માટે હું તૈયાર છું!",
                        }
                    }
                ]
            }

    class _FakeLlmClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def stream(self, _method, _url, **kwargs):
            captured_llm_payloads.append(dict(kwargs.get("json") or {}))
            return _FakeLlmStreamResp()

        async def post(self, url, **kwargs):
            captured_llm_payloads.append(dict(kwargs.get("json") or {}))
            return _FakeLlmResp()

    monkeypatch.setattr(aio_mod.httpx, "AsyncClient", _FakeLlmClient)
    llm_reply = await orch.handle_user_message(conversation_id=conv["id"], text="તમે ગુજરાતીમાં મને કેવી રીતે મદદ કરી શકો છો?")
    assert "તૈયાર છું" in llm_reply["content"]
    assert not any("\u0900" <= ch <= "\u097f" for ch in llm_reply["content"])
    sys_prompt = captured_llm_payloads[0]["messages"][0]["content"]
    assert "Gujarati" in sys_prompt and "ZERO Devanagari mixing" in sys_prompt


@pytest.mark.asyncio
async def test_gujarati_audit_regressions_and_boundary_cases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    import sys
    import time as time_mod
    import types
    import numpy as np
    from fastapi.testclient import TestClient
    from kai_backend import training as tr_mod
    from kai_backend.ai_orchestrator import AiOrchestrator
    from kai_backend.database import Database
    from kai_backend.main import create_app
    from kai_backend.memory import MemoryManager
    from kai_backend.multilingual import normalize_multilingual_command
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools.registry import OPENAI_TOOLS_SCHEMA
    from kai_backend.training import IndicTrainingEngine
    from kai_backend.voice.engine import VoiceEngine
    from kai_backend.voice.transcript_repair import repair_transcript

    # 1. Multi-clause "X અને Y" commands do not drop the first task when second matches unanchored rule
    assert normalize_multilingual_command("ક્રોમ ખોલો અને બેટરી ચેક કરો")["normalized"] == "open Chrome, check system info"
    assert normalize_multilingual_command("નોટપેડ ખોલો અને સ્ક્રીનશોટ લો")["normalized"] == "open Notepad, take screenshot"
    assert normalize_multilingual_command("બેટરી અને સીપીયુ ચેક કરી આપ")["normalized"] == "check system info"
    assert normalize_multilingual_command("ક્રોમ ફુલ સ્ક્રીન કરો")["normalized"] == "maximize Chrome"

    # 2. Pure Hindi words containing "छे"/"अने"/"काइ" substrings are NOT misclassified or corrupted
    for hi_text in ("अच्छे गाने चलाओ", "अनेक फाइलें दिखाओ", "पीछे वाला गाना चलाओ"):
        res_hi = normalize_multilingual_command(hi_text)
        assert res_hi["language"] == "hi", f"Expected 'hi' for {hi_text!r}, got {res_hi}"
        assert repair_transcript(hi_text, target_lang="auto") == hi_text
    assert repair_transcript("इकाई दिखाओ", target_lang="auto") == "इकाई दिखाओ"

    # Gujarati cues ending in Devanagari matra ("छे"/"छो") DO repair cleanly
    repaired_che = repair_transcript("क्रोम खोल्यु छे", target_lang="auto")
    assert repaired_che == "ક્રોમ ખોલ્યુ છે"

    # 3. Devanagari homograph "मां": locative "માં" is preserved after nouns; leading "मां ने..." maps to Mom/મમ્મી
    bleed_loc = normalize_multilingual_command("डाउनलोड्स फोल्डर मां फाईल खोली दे")
    assert bleed_loc["language"] == "gu" and "Mom" not in bleed_loc["normalized"]
    assert repair_transcript("फोल्डर मां फाइल खोली दे", target_lang="gu") == "ફોલ્ડર માં ફાઈલ ખોલી દે"
    assert repair_transcript("मां ने मेसेज मोकल", target_lang="gu") == "મમ્મી ને મેસેજ મોકલ"

    # 4. Joined 2-character Gujarati postpositions (ને/પર/થી) are preserved on apps, vocab, and contacts
    assert repair_transcript("ડિસ્કોર્ડને ખોલો") == "ડિસ્કોર્ડને ખોલો"
    assert repair_transcript("ધર્મેશને મેસેજ મોકલ", contacts_and_facts=["ધર્મેશ"]) == "ધર્મેશને મેસેજ મોકલ"
    assert repair_transcript("ટેલિગ્રામપર મેસેજ મોકલ") == "ટેલિગ્રામપર મેસેજ મોકલ"
    assert repair_transcript("ધરમેશને મેસેજ મોકલ", contacts_and_facts=["ધર્મેશ"]) == "ધર્મેશને મેસેજ મોકલ"

    # 5. Google SpeechRecognition sets operation_timeout and bounds hung requests via asyncio.wait_for
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    ve = VoiceEngine(db=db, broadcaster=lambda _e: asyncio.sleep(0), on_command=lambda *a: asyncio.sleep(0))
    seen_timeouts: list[object] = []

    class _SlowRecognizer:
        operation_timeout = None

        def recognize_google(self, _audio_data, language: str = "gu-IN"):
            seen_timeouts.append(self.operation_timeout)
            time_mod.sleep(0.3)
            return "too late"

    class _DummyAudioData:
        def __init__(self, raw_bytes: bytes, sample_rate: int, sample_width: int):
            pass

    monkeypatch.setitem(
        sys.modules,
        "speech_recognition",
        types.SimpleNamespace(
            Recognizer=_SlowRecognizer,
            AudioData=_DummyAudioData,
            UnknownValueError=Exception,
            RequestError=Exception,
        ),
    )
    speech_pcm = (2200 * np.sin(np.linspace(0, 24 * np.pi, 16000))).astype(np.int16)
    timed_out = await ve._transcribe_google_sr(speech_pcm, language="gu-IN", timeout=0.05)
    assert timed_out == ""
    assert seen_timeouts == [6.0]

    # 6. Empty classifier bank, import validation (without clobbering), and invalid browser_url fallback
    valid_names = {str(t["function"]["name"]) for t in OPENAI_TOOLS_SCHEMA}
    empty_db = Database(db_path=tmp_path / "empty.db", data_dir=tmp_path / "empty_data")
    empty_trainer = IndicTrainingEngine(empty_db, valid_names)
    with empty_db.connect() as conn:
        conn.execute("DELETE FROM training_examples")
    empty_res = empty_trainer.train_local_gujarati_classifier()
    assert empty_res["ok"] is False and empty_res["train_count"] == 0

    full_trainer = IndicTrainingEngine(db, valid_names)
    assert full_trainer.train_local_gujarati_classifier(epochs=8)["ok"] is True
    bad_import = full_trainer.import_gujarati_intent_model(
        {"weights": {"launch_application": {"ક્રો": float("nan")}}, "biases": {"launch_application": 0.0}}
    )
    assert bad_import["ok"] is False
    # Existing valid model on disk remains intact after rejected import
    assert full_trainer.load_gujarati_intent_model()["ok"] is True

    opened_urls: list[str] = []
    monkeypatch.setattr(tr_mod, "open_url", lambda u: opened_urls.append(u) or {"ok": True, "url": u})
    s_perm = db.get_settings()
    s_perm.permissions.allow_browser_open = True
    db.save_settings(s_perm)
    bad_url_res = await full_trainer.train_from_browser_corpus(
        include_github=False,
        include_wikipedia=False,
        include_lexicon=False,
        open_browser=True,
        browser_url="javascript:alert(1)",
    )
    assert bad_url_res["browser_opened"] is True
    assert bad_url_res["browser_url"] == "https://github.com/goru001/nlp-for-gujarati"
    assert opened_urls == ["https://github.com/goru001/nlp-for-gujarati"]

    # 7. FastAPI 422 Pydantic validation on /api/training/train-gujarati-local and /api/training/train-browser
    api_app = create_app(data_dir=tmp_path / "val_api", api_token="val-tok")
    client = TestClient(api_app)
    hdrs = {"Authorization": "Bearer val-tok"}
    assert client.post("/api/training/train-gujarati-local", headers=hdrs, json={"epochs": 0}).status_code == 422
    assert client.post("/api/training/train-gujarati-local", headers=hdrs, json={"lr": 99.0}).status_code == 422
    assert client.post("/api/training/train-browser", headers=hdrs, json={"include_github": "not-a-bool"}).status_code == 422

    # 8. Deterministic SHA-256 memory key for pure-Gujarati remember_fact
    orch = AiOrchestrator(
        db=db,
        memory=MemoryManager(db),
        tasks=TaskManager(db, lambda _e: asyncio.sleep(0)),
        security=SecurityGate(db, lambda _e: asyncio.sleep(0)),
        broadcaster=lambda _e: asyncio.sleep(0),
    )
    conv = db.create_conversation("Det Mem Key")
    fact_text = "મારો પ્રિય રંગ લીલો છે"
    await orch.handle_user_message(conversation_id=conv["id"], text=f"યાદ રાખ કે {fact_text}")
    expected_key = f"fact_gu_{hashlib.sha256(fact_text.encode('utf-8')).hexdigest()[:10]}"
    mems_after_first = [m for m in orch.memory.search(query="", project_id=None) if m["key"] == expected_key]
    assert len(mems_after_first) == 1
    await orch.handle_user_message(conversation_id=conv["id"], text=f"યાદ રાખ કે {fact_text}")
    mems_after_second = [m for m in orch.memory.search(query="", project_id=None) if m["key"] == expected_key]
    assert len(mems_after_second) == 1


@pytest.mark.asyncio
async def test_summarize_for_speech_with_flash_mode_and_tts_failure_preserves_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.subworkers import resolve_flash_endpoint

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    events: list[dict] = []

    async def cap(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    db.set_api_key("NVIDIA", "nvapi-test-key")
    db.set_api_key("Groq", "gsk-test-key")
    s = db.get_settings()
    s.ai.provider = "NVIDIA"
    s.ai.model = "nvidia/nemotron-3.5-lightning-30b-a3b"
    s.ai.flash_mode = True
    s.voice.summarize_long_speech = True
    s.voice.tts_enabled = True
    s.voice.tts_muted = False
    db.save_settings(s)

    # Tuple input to resolve_flash_endpoint must not crash with "'tuple' object is not callable"
    url, model, key, prov = resolve_flash_endpoint(db, s, ("https://integrate.api.nvidia.com/v1/chat/completions", "m", "k"))
    assert prov == "Groq" and "groq.com" in url

    spoken_texts: list[str] = []

    async def ok_tts(text: str, lang_hint: str = "") -> None:
        spoken_texts.append(text)

    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap, tts_callback=ok_tts)

    # Patch _ORIG_HTTPX_CLIENT check? Keep real class ref so _summarize_for_speech exercises resolve_flash_endpoint,
    # and stub _run_agent_turn to simulate a completed tool turn whose reply triggers _summarize_for_speech.
    async def fake_turn(**_kwargs):
        return (
            "Opened Brave, checked CPU usage, and summarized the project README with multiple bullet points:\n- Item 1\n- Item 2",
            [{"id": "t1", "name": "launch_application", "arguments": {"target": "Brave"}, "result": {"ok": True}}],
            False,
        )

    monkeypatch.setattr(orch, "_run_agent_turn", fake_turn)
    # Force network call inside _summarize_for_speech to fall back cleanly without external network
    class _FailAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise RuntimeError("offline")

    monkeypatch.setattr("kai_backend.ai_orchestrator.httpx.AsyncClient", _FailAsyncClient)

    conv = db.create_conversation("Speech Summary Regression")
    msg = await orch.handle_user_message(conversation_id=conv["id"], text="open brave and check cpu", source="voice", speak_reply=True)
    assert "Opened Brave" in msg["content"]
    assert "'tuple' object is not callable" not in msg["content"]
    assert spoken_texts

    # Even if tts_callback itself raises, the completed assistant reply must NEVER be overwritten
    async def broken_tts(_text: str, lang_hint: str = "") -> None:
        raise RuntimeError("audio device vanished")

    orch.tts_callback = broken_tts
    msg2 = await orch.handle_user_message(conversation_id=conv["id"], text="open brave and check cpu", source="voice", speak_reply=True)
    assert "Opened Brave" in msg2["content"]
    assert "audio device vanished" not in msg2["content"]


@pytest.mark.asyncio
async def test_train_kai_chatgpt_and_comtypes_readonly_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import kai_backend
    from kai_backend.tools.registry import ToolExecutor

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)
    tasks = TaskManager(db, lambda _e: asyncio.sleep(0))
    sec = SecurityGate(db, lambda _e: asyncio.sleep(0))
    tools = ToolExecutor(db=db, memory=mem, tasks=tasks, security=sec)

    called_kwargs: list[dict] = []

    async def fake_ask_chatgpt(prompt: str, **kwargs):
        called_kwargs.append({"prompt": prompt, **kwargs})
        return {
            "ok": True,
            "response": '[{"language": "gu", "utterance": "નોટપેડ ખોલો", "normalized_intent": "open Notepad", "tool_name": "launch_application", "arguments": {"target": "Notepad"}, "assistant_reply": "નોટપેડ ખોલી દીધું છે."}]',
            "message": "ok",
        }

    monkeypatch.setattr("kai_backend.tools.registry.ask_chatgpt", fake_ask_chatgpt)
    res = await tools.execute("train_kai_from_ai", {"source": "chatgpt_desktop", "count": 1})
    assert res["ok"] is True
    assert called_kwargs and "wait_timeout" in called_kwargs[0]
    assert "wait_seconds" not in called_kwargs[0]

    # Verify _configure_windows_com_paths sets writable comtypes cache and disables CWD log
    monkeypatch.setenv("KAI_DATA_DIR", str(tmp_path))
    kai_backend._configure_windows_com_paths()
    assert (tmp_path / "comtypes_cache").is_dir()



