from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable

from .config import PermissionProfile
from .database import Database, utc_now


class RiskLevel(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


BLOCKED_SHELL_FRAGMENTS = (
    "format ",
    "format.com",
    "diskpart",
    "shutdown",
    "restart-computer",
    "stop-computer",
    "remove-item -recurse",
    "rm -rf",
    "del /s",
    "del /f",
    "rmdir /s",
    "rd /s",
    "reg delete",
    "takeown",
    "icacls",
    "cipher /w",
    "bcdedit",
    "vssadmin delete",
)


def is_shell_command_blocked(command: str) -> bool:
    normalized = re.sub(r"\s+", " ", (command or "").strip().lower())
    if not normalized:
        return True
    return any(fragment in normalized for fragment in BLOCKED_SHELL_FRAGMENTS)


def check_permission(tool_name: str, permissions: PermissionProfile) -> str | None:
    if tool_name in ("launch_application", "launch_terminal", "control_window", "close_application") and not permissions.allow_application_launch:
        return "Application and window control is disabled in KAI Permissions."
    if tool_name in ("open_url",) and not permissions.allow_browser_open:
        return "Browser actions are disabled in KAI Permissions."
    if tool_name in ("copy_path", "move_path", "rename_path", "create_directory", "open_folder", "search_files", "read_file", "inspect_project") and not permissions.allow_file_operations:
        return "File operations are disabled in KAI Permissions."
    if tool_name in ("capture_screenshot", "read_screen") and not permissions.allow_screen_reading:
        return "Screen reading & screenshots are disabled in KAI Permissions."
    if tool_name in ("click_ui_element", "type_text", "press_hotkey", "scroll_screen") and not permissions.allow_ui_automation:
        return "UI input automation is disabled in KAI Permissions."
    if tool_name in ("prepare_antigravity_prompt", "send_to_antigravity") and not permissions.allow_antigravity_integration:
        return "Antigravity integration is disabled in KAI Permissions."
    if tool_name in ("run_shell_command",) and not permissions.allow_shell_commands:
        return "Shell command execution is disabled in KAI Permissions."
    return None


@dataclass
class PendingConfirmation:
    id: str
    task_id: str | None
    conversation_id: str | None
    tool_name: str
    title: str
    description: str
    details: dict[str, Any]
    created_at: str
    future: asyncio.Future[dict[str, Any]] = field(repr=False)


class SecurityGate:
    """Manages permissions, interactive confirmation gates, audit logging, and emergency stop."""

    def __init__(self, db: Database, broadcaster: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self.db = db
        self.broadcast = broadcaster
        self._pending: dict[str, PendingConfirmation] = {}
        self.emergency_stop_event = asyncio.Event()

    def trigger_emergency_stop(self) -> None:
        self.emergency_stop_event.set()
        for pending in list(self._pending.values()):
            if not pending.future.done():
                pending.future.set_result({"approved": False, "reason": "Emergency stop triggered"})
        self._pending.clear()
        self.db.log_audit("emergency_stop", "User triggered emergency stop", RiskLevel.SAFE.value, "cancelled")

    def clear_emergency_stop(self) -> None:
        self.emergency_stop_event.clear()

    def list_pending(self) -> list[dict[str, Any]]:
        return [
            {
                "id": p.id,
                "task_id": p.task_id,
                "conversation_id": p.conversation_id,
                "tool_name": p.tool_name,
                "title": p.title,
                "description": p.description,
                "details": p.details,
                "created_at": p.created_at,
            }
            for p in self._pending.values()
        ]

    async def request_confirmation(
        self,
        *,
        tool_name: str,
        title: str,
        description: str,
        details: dict[str, Any] | None = None,
        task_id: str | None = None,
        conversation_id: str | None = None,
        timeout_seconds: float = 180.0,
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        cid = uuid.uuid4().hex[:12]
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        pending = PendingConfirmation(
            id=cid,
            task_id=task_id,
            conversation_id=conversation_id,
            tool_name=tool_name,
            title=title,
            description=description,
            details=details or {},
            created_at=utc_now(),
            future=fut,
        )
        self._pending[cid] = pending
        await self.broadcast(
            {
                "type": "confirmation_required",
                "confirmation": {
                    "id": cid,
                    "task_id": task_id,
                    "conversation_id": conversation_id,
                    "tool_name": tool_name,
                    "title": title,
                    "description": description,
                    "details": pending.details,
                    "created_at": pending.created_at,
                },
            }
        )
        try:
            decision = await asyncio.wait_for(fut, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            decision = {"approved": False, "reason": "Confirmation timed out"}
        finally:
            self._pending.pop(cid, None)
            await self.broadcast({"type": "confirmation_resolved", "id": cid, "approved": bool(decision.get("approved"))})

        self.db.log_audit(
            tool_name,
            description,
            RiskLevel.CONFIRM.value,
            "approved" if decision.get("approved") else f"denied:{decision.get('reason', '')}",
        )
        return decision

    def resolve_confirmation(self, confirmation_id: str, approved: bool, edited_payload: dict[str, Any] | None = None, reason: str = "") -> bool:
        pending = self._pending.get(confirmation_id)
        if not pending or pending.future.done():
            return False
        pending.future.set_result(
            {
                "approved": approved,
                "edited_payload": edited_payload or {},
                "reason": reason or ("Approved by user" if approved else "Denied by user"),
            }
        )
        return True
