from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from .database import ACTIVE_TASK_STATUSES, Database, utc_now


class TaskCancelledError(Exception):
    pass


# Canonical task states. `in_progress` is the persisted name for RUNNING; it is kept
# because the database, tool schemas and existing UI already use it.
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})
# A blocked task is still visible and resumable, so it stays in the active set.
ACTIVE_STATUSES = frozenset(ACTIVE_TASK_STATUSES)


class TaskManager:
    """Shared task activity state machine backing both chat Tool Activity Cards and the Mascot Status Bubble."""

    def __init__(
        self,
        db: Database,
        broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
        notifier: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.broadcast = broadcaster
        self.notifier = notifier
        self._active: dict[str, dict[str, Any]] = {}
        self._bg_handles: dict[str, asyncio.Task[Any]] = {}
        self._cancelled_ids: set[str] = set()
        # Pause gates: presence of an unset Event means the task must wait.
        self._pause_gates: dict[str, asyncio.Event] = {}
        self._lock = asyncio.Lock()
        self.db.reap_orphaned_tasks()

    def is_cancelled(self, task_id: str) -> bool:
        return task_id in self._cancelled_ids

    def check_cancelled(self, task_id: str) -> None:
        if task_id in self._cancelled_ids:
            raise TaskCancelledError("Task was cancelled by user.")

    async def wait_if_paused(self, task_id: str) -> None:
        """Cooperative pause point for long-running workers.

        Call between subtasks. Returns immediately unless the task is paused;
        raises ``TaskCancelledError`` when the task was cancelled while paused.
        """
        while True:
            gate = self._pause_gates.get(task_id)
            if gate is None:
                break
            await gate.wait()
        self.check_cancelled(task_id)

    async def create_task(
        self,
        title: str,
        step_labels: list[str],
        *,
        conversation_id: str | None = None,
        bubble_message: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        tid = uuid.uuid4().hex[:12]
        steps = [
            {
                "id": f"{tid}-{i}",
                "step_index": i,
                "label": label,
                "status": "in_progress" if i == 0 else "pending",
                "detail": "",
            }
            for i, label in enumerate(step_labels)
        ]
        task: dict[str, Any] = {
            "id": tid,
            "conversation_id": conversation_id,
            "title": title,
            "status": "in_progress",
            "progress": 0,
            "current_step": step_labels[0] if step_labels else title,
            "summary": "",
            "error": "",
            "steps": steps,
            "created_at": now,
            "updated_at": now,
        }
        async with self._lock:
            self._active[tid] = task
        self.db.save_task(task)
        await self._emit_task(task, bubble_message or (step_labels[0] if step_labels else title), mascot_state="working")
        return task

    async def update_step(
        self,
        task_id: str,
        step_index: int,
        status: str,
        *,
        detail: str = "",
        progress: int | None = None,
        bubble_message: str | None = None,
        mascot_state: str = "working",
    ) -> dict[str, Any] | None:
        self.check_cancelled(task_id)
        async with self._lock:
            task = self._active.get(task_id)
            if not task:
                return None
            steps = task["steps"]
            if 0 <= step_index < len(steps):
                steps[step_index]["status"] = status
                if detail:
                    steps[step_index]["detail"] = detail
                if status == "done" and step_index + 1 < len(steps) and steps[step_index + 1]["status"] == "pending":
                    steps[step_index + 1]["status"] = "in_progress"
                    task["current_step"] = steps[step_index + 1]["label"]
                elif status == "in_progress":
                    task["current_step"] = steps[step_index]["label"]
            if progress is not None:
                task["progress"] = max(0, min(100, int(progress)))
            elif steps:
                done_count = sum(1 for s in steps if s["status"] in ("done", "skipped"))
                task["progress"] = int((done_count / len(steps)) * 100)
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in steps]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, bubble_message or snapshot["current_step"], mascot_state=mascot_state)
        return snapshot

    async def pause_task(self, task_id: str) -> dict[str, Any] | None:
        """Pause a running task. Workers block at ``wait_if_paused`` checkpoints."""
        if task_id in self._pause_gates:
            return self._active.get(task_id)
        gate = asyncio.Event()
        self._pause_gates[task_id] = gate
        async with self._lock:
            task = self._active.get(task_id)
            if not task or task["status"] in TERMINAL_STATUSES:
                self._pause_gates.pop(task_id, None)
                return None
            task["paused_from"] = task["status"]
            task["status"] = "paused"
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, "Paused. Say resume when you want me to continue.", mascot_state="paused")
        return snapshot

    async def resume_task(self, task_id: str) -> dict[str, Any] | None:
        gate = self._pause_gates.pop(task_id, None)
        if gate is not None:
            gate.set()
        async with self._lock:
            task = self._active.get(task_id)
            if not task:
                return None
            if task["status"] != "paused":
                return dict(task)
            task["status"] = task.get("paused_from") or "in_progress"
            task.pop("paused_from", None)
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, "Resumed.", mascot_state="working")
        return snapshot

    async def begin_verification(
        self,
        task_id: str,
        *,
        detail: str = "Checking the result...",
        step_index: int | None = None,
    ) -> dict[str, Any] | None:
        """Move a task (or one step) into VERIFYING before it can complete."""
        if task_id in self._pause_gates:
            await self.wait_if_paused(task_id)
        self.check_cancelled(task_id)
        async with self._lock:
            task = self._active.get(task_id)
            if not task or task["status"] in TERMINAL_STATUSES:
                return None
            if step_index is not None and 0 <= step_index < len(task["steps"]):
                task["steps"][step_index]["status"] = "verifying"
                task["current_step"] = task["steps"][step_index]["label"]
            else:
                task["current_step"] = "Verifying results"
            task["status"] = "verifying"
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, detail or "Verifying the result...", mascot_state="verifying")
        return snapshot

    async def mark_needs_approval(self, task_id: str, reason: str) -> dict[str, Any] | None:
        """Park a task until the user approves a risky operation."""
        async with self._lock:
            task = self._active.get(task_id)
            if not task or task["status"] in TERMINAL_STATUSES:
                return None
            task["status"] = "needs_approval"
            task["approval_reason"] = reason
            task["current_step"] = "Waiting for approval"
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, reason or "I need your approval to continue.", mascot_state="waiting_approval")
        return snapshot

    async def resolve_approval(self, task_id: str, approved: bool, *, reason: str = "") -> dict[str, Any] | None:
        task = self._active.get(task_id)
        if task is None:
            return None
        if not approved:
            await self.mark_blocked(task_id, reason or "Approval denied by user.")
            return self._active.get(task_id)
        async with self._lock:
            task = self._active.get(task_id)
            if not task or task["status"] in TERMINAL_STATUSES:
                return None
            task["status"] = "in_progress"
            task.pop("approval_reason", None)
            task["updated_at"] = utc_now()
            if task["steps"]:
                for step in task["steps"]:
                    if step["status"] in ("pending", "in_progress"):
                        step["status"] = "in_progress"
                        task["current_step"] = step["label"]
                        break
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, "Approved. Continuing.", mascot_state="working")
        return snapshot

    async def mark_blocked(self, task_id: str, reason: str) -> dict[str, Any] | None:
        """Task cannot proceed without user action, but is not silently failed."""
        async with self._lock:
            task = self._active.get(task_id)
            if not task or task["status"] in TERMINAL_STATUSES:
                return None
            task["status"] = "blocked"
            task["error"] = reason
            task["summary"] = reason
            task["current_step"] = "Blocked"
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, reason or "Blocked.", mascot_state="error")
        return snapshot

    async def complete_task(self, task_id: str, summary: str, *, bubble_message: str | None = None) -> dict[str, Any] | None:
        async with self._lock:
            task = self._active.get(task_id)
            if not task:
                return None
            for s in task["steps"]:
                if s["status"] in ("pending", "in_progress", "verifying"):
                    s["status"] = "skipped" if s["status"] == "pending" else "done"
            task["status"] = "completed"
            task["progress"] = 100
            task["current_step"] = "Completed"
            task["summary"] = summary
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
            self._active.pop(task_id, None)
            self._pause_gates.pop(task_id, None)
        self.db.save_task(snapshot)
        await self._emit_task(snapshot, bubble_message or summary or "Task completed successfully.", mascot_state="success")
        return snapshot

    async def fail_task(self, task_id: str, error: str, *, cancelled: bool = False) -> dict[str, Any] | None:
        async with self._lock:
            task = self._active.get(task_id)
            if not task:
                return None
            for s in task["steps"]:
                if s["status"] in ("in_progress", "verifying"):
                    s["status"] = "cancelled" if cancelled else "failed"
            task["status"] = "cancelled" if cancelled else "failed"
            task["error"] = error
            task["summary"] = error
            task["current_step"] = "Cancelled" if cancelled else "Failed"
            task["updated_at"] = utc_now()
            snapshot = dict(task)
            snapshot["steps"] = [dict(s) for s in task["steps"]]
            self._active.pop(task_id, None)
            self._pause_gates.pop(task_id, None)
        self.db.save_task(snapshot)
        await self._emit_task(
            snapshot,
            error or ("Task cancelled." if cancelled else "Task could not be completed."),
            mascot_state="idle" if cancelled else "error",
        )
        return snapshot

    async def cancel_task(self, task_id: str) -> bool:
        self._cancelled_ids.add(task_id)
        pending_timer = self.db.get_timer_by_task(task_id)
        if pending_timer:
            self.db.update_timer_status(str(pending_timer["id"]), "cancelled")
        gate = self._pause_gates.pop(task_id, None)
        if gate is not None:
            gate.set()
        bg = self._bg_handles.pop(task_id, None)
        if bg and not bg.done():
            bg.cancel()
        if task_id in self._active:
            await self.fail_task(task_id, "Cancelled by user.", cancelled=True)
            return True
        persisted = self.db.get_task(task_id)
        if persisted and persisted.get("status") in ACTIVE_STATUSES:
            for s in persisted.get("steps") or []:
                if s.get("status") in ("in_progress", "verifying"):
                    s["status"] = "cancelled"
            persisted["status"] = "cancelled"
            persisted["error"] = "Cancelled by user."
            persisted["summary"] = "Cancelled by user."
            persisted["current_step"] = "Cancelled"
            persisted["updated_at"] = utc_now()
            self.db.save_task(persisted)
            await self._emit_task(persisted, "Cancelled by user.", mascot_state="idle")
            return True
        return False

    async def cancel_all(self) -> int:
        ids = set(self._active.keys())
        for row in self.db.list_tasks(limit=80):
            if row.get("status") in ACTIVE_STATUSES and row.get("id"):
                ids.add(str(row["id"]))
        for tid in ids:
            await self.cancel_task(tid)
        return len(ids)

    async def delete_task(self, task_id: str) -> bool:
        await self.cancel_task(task_id)
        deleted = self.db.delete_task(task_id)
        if deleted:
            await self.broadcast({"type": "task_deleted", "task_id": task_id})
        return deleted

    async def clear_completed(self) -> int:
        removed = self.db.clear_completed_tasks()
        await self.broadcast({"type": "tasks_cleared", "removed": removed})
        return removed

    async def schedule_timer(
        self,
        label: str,
        seconds: float,
        *,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        clean_label = (label or "Timer").strip()
        duration = max(1.0, min(86400.0, float(seconds)))
        timer_id = uuid.uuid4().hex[:14]
        due_at = datetime.now(timezone.utc) + timedelta(seconds=duration)
        task = await self.create_task(
            f"Reminder: {clean_label}",
            [f"Wait {int(duration)}s", f"Notify: {clean_label}"],
            conversation_id=conversation_id,
            bubble_message=f"Timer set: {clean_label} ({int(duration)}s)",
        )
        tid = task["id"]
        self.db.save_timer(
            timer_id,
            clean_label,
            due_at.isoformat(),
            conversation_id=conversation_id,
            task_id=tid,
        )
        self._start_timer_worker(timer_id, tid, clean_label, due_at, duration)
        return {
            "ok": True,
            "task_id": tid,
            "timer_id": timer_id,
            "label": clean_label,
            "seconds": int(duration),
            "message": f"Scheduled reminder '{clean_label}' in {int(duration)} seconds.",
        }

    async def restore_timers(self, *, max_age_days: int = 7) -> int:
        """Re-arm reminders persisted before shutdown; expire very old ones."""
        restored = 0
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, int(max_age_days)))
        for timer in self.db.list_pending_timers():
            timer_id = str(timer.get("id") or "")
            try:
                due_at = datetime.fromisoformat(str(timer.get("due_at") or ""))
            except ValueError:
                self.db.update_timer_status(timer_id, "invalid")
                continue
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=timezone.utc)
            label = str(timer.get("label") or "Timer")
            if due_at < cutoff:
                self.db.update_timer_status(timer_id, "expired")
                continue
            remaining = max(0.0, (due_at - datetime.now(timezone.utc)).total_seconds())
            task = await self.create_task(
                f"Reminder: {label}",
                [f"Wait {int(remaining)}s", f"Notify: {label}"],
                conversation_id=timer.get("conversation_id"),
                bubble_message=f"Restored reminder: {label}",
            )
            self.db.update_timer_status(timer_id, "scheduled", task_id=task["id"])
            self._start_timer_worker(timer_id, task["id"], label, due_at, remaining or 1.0)
            restored += 1
        return restored

    def _start_timer_worker(
        self,
        timer_id: str,
        task_id: str,
        label: str,
        due_at: datetime,
        total_seconds: float,
    ) -> None:
        async def _timer_worker() -> None:
            final_status = "cancelled"
            try:
                while True:
                    self.check_cancelled(task_id)
                    remaining = (due_at - datetime.now(timezone.utc)).total_seconds()
                    if remaining <= 0:
                        break
                    await asyncio.sleep(min(1.0, remaining))
                    pct = int(((total_seconds - max(0.0, remaining)) / max(total_seconds, 1.0)) * 90)
                    async with self._lock:
                        t_obj = self._active.get(task_id)
                        if t_obj:
                            t_obj["progress"] = pct
                            t_obj["current_step"] = f"{int(max(0, round(remaining)))}s remaining"
                            t_obj["updated_at"] = utc_now()
                            snap = dict(t_obj)
                            snap["steps"] = [dict(s) for s in t_obj["steps"]]
                        else:
                            snap = None
                    if snap is not None and (int(remaining) % 5 == 0 or remaining <= 1):
                        self.db.save_task(snap)
                        await self.broadcast({"type": "task_updated", "task": snap})
                await self.update_step(task_id, 0, "done", progress=95)
                msg = f"Reminder: {label}"
                await self.complete_task(task_id, msg, bubble_message=msg)
                await self.broadcast({"type": "companion_status", "state": "notification", "message": msg, "task_id": task_id})
                if self.notifier is not None:
                    await self.notifier(msg)
                final_status = "fired"
            except (asyncio.CancelledError, TaskCancelledError):
                final_status = "cancelled"
            except Exception as exc:
                final_status = "failed"
                await self.broadcast(
                    {"type": "task_updated", "task": {"id": task_id, "status": "failed", "error": str(exc)[:200]}}
                )
            finally:
                self.db.update_timer_status(timer_id, final_status)
                self._bg_handles.pop(task_id, None)

        self._bg_handles[task_id] = asyncio.create_task(_timer_worker())

    def get_active_tasks(self) -> list[dict[str, Any]]:
        return list(self._active.values())

    async def _emit_task(self, task: dict[str, Any], bubble_text: str, *, mascot_state: str) -> None:
        await self.broadcast({"type": "task_updated", "task": task})
        await self.broadcast(
            {
                "type": "companion_status",
                "state": mascot_state,
                "message": bubble_text,
                "task_id": task["id"],
                "task_status": task["status"],
                "progress": task["progress"],
            }
        )
