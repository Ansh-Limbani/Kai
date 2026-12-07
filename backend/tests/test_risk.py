from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kai_backend.database import Database
from kai_backend.security import RiskLevel, SecurityGate, classify_tool_risk


@pytest.mark.parametrize(
    "tool",
    ["read_file", "read_document", "get_system_info", "list_running_apps", "launch_application", "capture_screenshot"],
)
def test_low_risk_tools(tool: str) -> None:
    assert classify_tool_risk(tool) is RiskLevel.LOW


@pytest.mark.parametrize(
    "tool",
    ["copy_path", "rename_path", "click_ui_element", "send_app_message", "tile_windows", "set_clipboard"],
)
def test_medium_risk_tools(tool: str) -> None:
    assert classify_tool_risk(tool) is RiskLevel.MEDIUM


@pytest.mark.parametrize("tool", ["write_file", "edit_file", "run_shell_command"])
def test_high_risk_tools(tool: str) -> None:
    assert classify_tool_risk(tool) is RiskLevel.HIGH


def test_argument_escalation() -> None:
    assert classify_tool_risk("close_application", {"force": True}) is RiskLevel.HIGH
    assert classify_tool_risk("copy_path", {"overwrite": True}) is RiskLevel.HIGH
    assert classify_tool_risk("write_file", {"path": "C:\\Windows\\System32\\drivers\\etc\\hosts"}) is RiskLevel.HIGH


def test_critical_operations_are_blocked_even_without_details() -> None:
    assert classify_tool_risk("format_disk") is RiskLevel.CRITICAL
    assert classify_tool_risk("modify_boot_config") is RiskLevel.CRITICAL
    assert classify_tool_risk("run_shell_command", {"command": "format C:"}) is RiskLevel.CRITICAL
    assert classify_tool_risk("run_shell_command", {"command": "bcdedit /set testsigning on"}) is RiskLevel.CRITICAL


def test_unknown_tool_defaults_to_medium() -> None:
    assert classify_tool_risk("some_future_tool") is RiskLevel.MEDIUM


@pytest.mark.asyncio
async def test_critical_operation_refused_and_audited(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)

    gate = SecurityGate(db, broadcast)
    result = await gate.request_confirmation(
        tool_name="run_shell_command",
        title="Format a drive",
        description="format D:",
        details={"command": "format D:"},
    )
    assert result["approved"] is False
    assert result["blocked"] is True
    assert result["risk"] == "critical"
    assert gate.list_pending() == []

    assert "Blocked critical operation" in result["reason"]
    assert any(e.get("type") == "confirmation_blocked" for e in events)
    audit = db.list_audit_log(limit=5)
    assert audit[0]["decision"] == "blocked_critical"
    assert audit[0]["risk"] == "critical"


@pytest.mark.asyncio
async def test_confirmation_payload_includes_risk(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []

    async def broadcast(ev: dict) -> None:
        events.append(ev)
        if ev.get("type") == "confirmation_required":
            gate.resolve_confirmation(ev["confirmation"]["id"], True)

    gate = SecurityGate(db, broadcast)
    result = await gate.request_confirmation(
        tool_name="write_file",
        title="Write config",
        description="Write a file",
        details={"path": str(tmp_path / "out.txt")},
    )
    assert result["approved"] is True
    payload = next(e["confirmation"] for e in events if e.get("type") == "confirmation_required")
    assert payload["risk"] == "high"


@pytest.mark.asyncio
async def test_autonomous_mode_still_cannot_bypass_critical(tmp_path: Path) -> None:
    from kai_backend.config import PermissionProfile

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    settings = db.get_settings()
    settings.permissions = PermissionProfile(autonomous_mode=True, confirm_destructive_actions=False)
    db.save_settings(settings)

    async def broadcast(_ev: dict) -> None:
        await asyncio.sleep(0)

    gate = SecurityGate(db, broadcast)
    result = await gate.request_confirmation(
        tool_name="run_shell_command",
        title="Wipe drive",
        description="rm -rf /",
        details={"command": "rm -rf /"},
    )
    assert result["approved"] is False
    assert result["blocked"] is True
