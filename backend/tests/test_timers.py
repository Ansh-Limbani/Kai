from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from kai_backend.database import Database
from kai_backend.tasks import TaskManager


def _iso(seconds_from_now: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)).isoformat()


async def _manager(tmp_path: Path) -> tuple[TaskManager, list[dict], list[str]]:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []
    notified: list[str] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    async def notify(msg: str) -> None:
        notified.append(msg)

    return TaskManager(db, broadcast, notifier=notify), events, notified


@pytest.mark.asyncio
async def test_schedule_persists_timer_for_restart(tmp_path: Path) -> None:
    tasks, _events, _notified = await _manager(tmp_path)
    res = await tasks.schedule_timer("Drink water", 30)
    assert res["ok"] is True
    assert res["timer_id"]

    timer = tasks.db.get_timer(res["timer_id"])
    assert timer is not None
    assert timer["status"] == "scheduled"
    assert timer["label"] == "Drink water"
    assert timer["task_id"] == res["task_id"]

    await tasks.cancel_task(res["task_id"])
    await asyncio.sleep(0.05)
    assert tasks.db.get_timer(res["timer_id"])["status"] == "cancelled"


@pytest.mark.asyncio
async def test_restore_rearms_future_timer(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.save_timer("timer-1", "Stand up", _iso(30), conversation_id=None, task_id="old-task")

    events: list[dict] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    tasks = TaskManager(db, broadcast)
    restored = await tasks.restore_timers()
    assert restored == 1

    timer = db.get_timer("timer-1")
    assert timer["status"] == "scheduled"
    assert timer["task_id"] != "old-task"
    active_ids = {t["id"] for t in tasks.get_active_tasks()}
    assert timer["task_id"] in active_ids

    await tasks.cancel_task(timer["task_id"])
    await asyncio.sleep(0.05)
    assert db.get_timer("timer-1")["status"] == "cancelled"


@pytest.mark.asyncio
async def test_restore_fires_overdue_timer_immediately(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.save_timer("timer-overdue", "Call back", _iso(-2), conversation_id=None, task_id=None)

    noticed: list[str] = []
    events: list[dict] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    async def notify(msg: str) -> None:
        noticed.append(msg)

    tasks = TaskManager(db, broadcast, notifier=notify)
    assert await tasks.restore_timers() == 1

    for _ in range(100):
        if noticed:
            break
        await asyncio.sleep(0.02)
    assert any("Call back" in msg for msg in noticed)
    assert db.get_timer("timer-overdue")["status"] == "fired"


@pytest.mark.asyncio
async def test_restore_expires_very_old_reminders(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.save_timer("old", "Ancient", _iso(-8 * 86400), conversation_id=None, task_id=None)

    async def broadcast(_ev: dict) -> None:
        await asyncio.sleep(0)

    tasks = TaskManager(db, broadcast)
    assert await tasks.restore_timers(max_age_days=7) == 0
    assert db.get_timer("old")["status"] == "expired"


@pytest.mark.asyncio
async def test_restore_marks_invalid_timestamp(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    db.save_timer("bad", "Broken", "not-a-date", conversation_id=None, task_id=None)

    async def broadcast(_ev: dict) -> None:
        await asyncio.sleep(0)

    tasks = TaskManager(db, broadcast)
    assert await tasks.restore_timers() == 0
    assert db.get_timer("bad")["status"] == "invalid"


@pytest.mark.asyncio
async def test_timer_fires_and_records_fired_status(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    noticed: list[str] = []

    async def broadcast(_ev: dict) -> None:
        await asyncio.sleep(0)

    async def notify(msg: str) -> None:
        noticed.append(msg)

    tasks = TaskManager(db, broadcast, notifier=notify)
    res = await tasks.schedule_timer("Quick", 1)
    for _ in range(150):
        if noticed:
            break
        await asyncio.sleep(0.02)

    assert any("Quick" in msg for msg in noticed)
    assert db.get_timer(res["timer_id"])["status"] == "fired"
    persisted = db.get_task(res["task_id"])
    assert persisted is not None
    assert persisted["status"] == "completed"
