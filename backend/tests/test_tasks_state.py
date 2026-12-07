from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kai_backend.database import Database
from kai_backend.memory import MemoryManager
from kai_backend.security import SecurityGate
from kai_backend.tasks import TaskCancelledError, TaskManager
from kai_backend.tools.registry import ToolExecutor


def _make(tmp_path: Path) -> tuple[TaskManager, list[dict]]:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    return TaskManager(db, broadcast), events


def _companion_states(events: list[dict]) -> list[str]:
    return [e.get("state") for e in events if e.get("type") == "companion_status"]


@pytest.mark.asyncio
async def test_task_lifecycle_reaches_verifying_then_completed(tmp_path: Path) -> None:
    tasks, events = _make(tmp_path)
    task = await tasks.create_task("Fix the app", ["Locate", "Patch", "Launch"])
    tid = task["id"]
    assert task["status"] == "in_progress"

    await tasks.update_step(tid, 0, "done")
    verifying = await tasks.begin_verification(tid, detail="Checking the launch...")
    assert verifying is not None
    assert verifying["status"] == "verifying"
    assert "verifying" in _companion_states(events)

    done = await tasks.complete_task(tid, "All good.")
    assert done is not None
    assert done["status"] == "completed"
    # The active step closes as done; untouched pending steps are recorded as
    # skipped rather than claimed as completed.
    assert [s["status"] for s in done["steps"]] == ["done", "done", "skipped"]
    assert tasks.get_active_tasks() == []


@pytest.mark.asyncio
async def test_update_step_progress_counts_skipped_as_complete(tmp_path: Path) -> None:
    tasks, _ = _make(tmp_path)
    task = await tasks.create_task("Two steps", ["One", "Two"])
    tid = task["id"]
    await tasks.update_step(tid, 0, "skipped")
    snapshot = await tasks.update_step(tid, 1, "done")
    assert snapshot is not None
    assert snapshot["progress"] == 100


@pytest.mark.asyncio
async def test_pause_blocks_worker_until_resume(tmp_path: Path) -> None:
    tasks, events = _make(tmp_path)
    task = await tasks.create_task("Long job", ["Work"])
    tid = task["id"]

    paused = await tasks.pause_task(tid)
    assert paused is not None and paused["status"] == "paused"
    assert "paused" in _companion_states(events)

    reached: list[bool] = []

    async def worker() -> None:
        await tasks.wait_if_paused(tid)
        reached.append(True)

    handle = asyncio.create_task(worker())
    await asyncio.sleep(0.05)
    assert reached == []

    resumed = await tasks.resume_task(tid)
    assert resumed is not None and resumed["status"] == "in_progress"
    await asyncio.wait_for(handle, timeout=1.0)
    assert reached == [True]


@pytest.mark.asyncio
async def test_cancel_releases_paused_worker_with_cancelled_error(tmp_path: Path) -> None:
    tasks, _ = _make(tmp_path)
    task = await tasks.create_task("Long job", ["Work"])
    tid = task["id"]
    await tasks.pause_task(tid)

    async def worker() -> None:
        await tasks.wait_if_paused(tid)

    handle = asyncio.create_task(worker())
    await asyncio.sleep(0.02)
    assert await tasks.cancel_task(tid) is True
    with pytest.raises(TaskCancelledError):
        await asyncio.wait_for(handle, timeout=1.0)
    assert tasks.get_active_tasks() == []


@pytest.mark.asyncio
async def test_needs_approval_then_approve_resumes(tmp_path: Path) -> None:
    tasks, events = _make(tmp_path)
    task = await tasks.create_task("Delete files", ["Confirm", "Delete"])
    tid = task["id"]

    parked = await tasks.mark_needs_approval(tid, "Deleting 4 files needs approval.")
    assert parked is not None
    assert parked["status"] == "needs_approval"
    assert "waiting_approval" in _companion_states(events)

    approved = await tasks.resolve_approval(tid, True)
    assert approved is not None
    assert approved["status"] == "in_progress"
    assert approved["current_step"] == "Confirm"


@pytest.mark.asyncio
async def test_denied_approval_blocks_without_losing_task(tmp_path: Path) -> None:
    tasks, _ = _make(tmp_path)
    task = await tasks.create_task("Delete files", ["Confirm", "Delete"])
    tid = task["id"]
    await tasks.mark_needs_approval(tid, "Approve deletion?")

    blocked = await tasks.resolve_approval(tid, False, reason="Denied by user.")
    assert blocked is not None
    assert blocked["status"] == "blocked"
    assert blocked["error"] == "Denied by user."
    assert tasks.get_active_tasks()[0]["status"] == "blocked"


@pytest.mark.asyncio
async def test_orphaned_paused_and_verifying_tasks_are_reaped(tmp_path: Path) -> None:
    tasks, _ = _make(tmp_path)
    paused = await tasks.create_task("Paused job", ["A"])
    verifying = await tasks.create_task("Verifying job", ["B"])
    await tasks.pause_task(paused["id"])
    await tasks.begin_verification(verifying["id"])

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    assert db.reap_orphaned_tasks() >= 2
    assert db.get_task(paused["id"])["status"] == "cancelled"
    assert db.get_task(verifying["id"])["status"] == "cancelled"


@pytest.mark.asyncio
async def test_clear_completed_keeps_active_states(tmp_path: Path) -> None:
    tasks, _ = _make(tmp_path)
    finished = await tasks.create_task("Finished", ["A"])
    await tasks.complete_task(finished["id"], "ok")
    active = await tasks.create_task("Active", ["B"])
    await tasks.pause_task(active["id"])

    removed = await tasks.clear_completed()
    assert removed == 1
    tasks.db.get_task(finished["id"]) is None
    assert tasks.db.get_task(active["id"])["status"] == "paused"


@pytest.mark.asyncio
async def test_tool_layer_pauses_and_resumes_all(tmp_path: Path) -> None:
    tasks, events = _make(tmp_path)

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    db = tasks.db
    executor = ToolExecutor(
        db=db,
        memory=MemoryManager(db),
        tasks=tasks,
        security=SecurityGate(db, broadcast),
    )
    first = await tasks.create_task("First job", ["A"])
    second = await tasks.create_task("Second job", ["B"])

    paused = await executor.execute("pause_task", {"task_id": "all"})
    assert paused["ok"] is True
    assert paused["paused"] == 2
    assert {t["status"] for t in tasks.get_active_tasks()} == {"paused"}

    resumed = await executor.execute("resume_task", {"task_id": "all"})
    assert resumed["ok"] is True
    assert resumed["resumed"] == 2
    assert {t["status"] for t in tasks.get_active_tasks()} == {"in_progress"}
    assert db.get_task(first["id"])["status"] == "in_progress"
    assert db.get_task(second["id"])["status"] == "in_progress"

    missing = await executor.execute("pause_task", {"task_id": "nope"})
    assert missing["ok"] is False
