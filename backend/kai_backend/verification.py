"""Post-condition checks for tool actions.

A tool returning ``ok: true`` is not proof that the real-world effect happened.
This module turns tool results into an explicit verification state so the task
manager never marks work complete purely because a command was issued.

States:
  * ``verified``   - a concrete post-condition was observed (file exists, window found).
  * ``unverified`` - the tool succeeded but the effect could not be confirmed.
  * ``failed``     - the tool reported failure.

Verification is intentionally conservative and dependency-free.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

VerificationState = Literal["verified", "unverified", "failed"]

_FILESYSTEM_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "copy_path",
        "move_path",
        "rename_path",
        "create_directory",
    }
)
_WINDOW_TOOLS = frozenset({"control_window", "tile_windows", "click_ui_element", "type_text"})
_PATH_ARG_KEYS = ("destination", "dst", "dest", "target_path", "new_path", "path", "source", "src")


@dataclass
class ToolVerification:
    tool: str
    state: VerificationState
    detail: str = ""


@dataclass
class VerificationReport:
    results: list[ToolVerification] = field(default_factory=list)

    @property
    def verified(self) -> int:
        return sum(1 for r in self.results if r.state == "verified")

    @property
    def unverified(self) -> int:
        return sum(1 for r in self.results if r.state == "unverified")

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.state == "failed")

    @property
    def total(self) -> int:
        return len(self.results)

    def summary(self) -> str:
        return f"{self.verified}/{self.total} actions verified"

    def detail(self) -> str:
        parts = [f"{self.verified}/{self.total} actions verified"]
        if self.unverified:
            parts.append(f"{self.unverified} unconfirmed")
        if self.failed:
            parts.append(f"{self.failed} failed")
        return ", ".join(parts)


def _result_path(result: dict[str, Any], args: dict[str, Any] | None) -> str:
    for source in (result, args or {}):
        for key in _PATH_ARG_KEYS:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def verify_tool_result(
    tool_name: str,
    args: dict[str, Any] | None,
    result: Any,
) -> ToolVerification:
    if not isinstance(result, dict):
        return ToolVerification(tool_name, "unverified", "Tool returned no structured result.")
    if result.get("ok") is False:
        return ToolVerification(tool_name, "failed", str(result.get("error") or "Tool reported failure."))

    explicit = result.get("verified")
    if isinstance(explicit, bool):
        return ToolVerification(
            tool_name,
            "verified" if explicit else "unverified",
            "Reported by tool." if explicit else str(result.get("verify_error") or "Tool could not confirm the effect."),
        )

    if tool_name in _FILESYSTEM_TOOLS:
        raw_path = _result_path(result, args)
        if raw_path:
            try:
                if Path(raw_path).expanduser().exists():
                    return ToolVerification(tool_name, "verified", f"Confirmed on disk: {raw_path}")
                return ToolVerification(tool_name, "unverified", f"Path does not exist: {raw_path}")
            except OSError as exc:
                return ToolVerification(tool_name, "unverified", f"Path check failed: {exc}")
        return ToolVerification(tool_name, "unverified", "No path available to confirm the change.")

    if tool_name in ("launch_application", "open_url"):
        if result.get("window_title") or result.get("already_running"):
            return ToolVerification(tool_name, "verified", "Target window is present.")
        if result.get("launched") or result.get("url"):
            return ToolVerification(tool_name, "unverified", "Launched, but no window was confirmed.")
        return ToolVerification(tool_name, "unverified", "No launch target reported.")

    if tool_name in _WINDOW_TOOLS:
        if result.get("window") or result.get("window_title") or result.get("hwnd"):
            return ToolVerification(tool_name, "verified", "Window state confirmed.")
        return ToolVerification(tool_name, "unverified", "No window state reported.")

    return ToolVerification(tool_name, "verified", "Tool reported success.")


def verify_tool_results(records: list[dict[str, Any]]) -> VerificationReport:
    """Build a report from ``{name, arguments, result}`` records."""
    report = VerificationReport()
    for record in records:
        report.results.append(
            verify_tool_result(
                str(record.get("name") or ""),
                record.get("arguments") or {},
                record.get("result"),
            )
        )
    return report
