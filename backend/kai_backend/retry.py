"""Bounded retry for transient tool failures.

Retries are deliberately narrow. Only known idempotent (read-only) tools are
retried, and only when the error text looks transient (timeout, busy device,
rate limit, connection reset). Anything that changes the filesystem, sends a
message, clicks, types, or runs a shell command is never retried, because a
second attempt could duplicate a real-world side effect.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

MAX_ATTEMPTS = 3
BASE_DELAY_SECONDS = 0.5

# Tools that can be called twice without changing anything.
IDEMPOTENT_TOOLS = frozenset(
    {
        "get_system_info",
        "get_running_apps",
        "list_installed_apps",
        "list_running_apps",
        "list_windows",
        "list_directory",
        "list_tasks",
        "find_tasks",
        "list_workflows",
        "search_files",
        "grep_files",
        "read_file",
        "read_document",
        "file_info",
        "inspect_project",
        "find_duplicates",
        "get_clipboard",
        "capture_screenshot",
        "read_screen",
        "analyze_screen_with_vision",
        "search_web",
        "fetch_webpage",
        "research_web",
        "lookup_dictionary",
        "training_status",
        "wait_seconds",
    }
)

_TRANSIENT_MARKERS = (
    "timed out",
    "timeout",
    "temporarily",
    "try again",
    "temporarily unavailable",
    "rate limit",
    "too many requests",
    "connection reset",
    "connection aborted",
    "connection refused",
    "could not connect",
    "network error",
    "service unavailable",
    "resource busy",
    "device busy",
    "busy",
    "eagain",
    "winerror 100",
)


def _error_text(result: dict[str, Any]) -> str:
    return " ".join(
        str(result.get(key) or "") for key in ("error", "message", "reason")
    ).lower()


def is_transient_failure(result: Any) -> bool:
    if not isinstance(result, dict) or result.get("ok") is not False:
        return False
    text = _error_text(result)
    return any(marker in text for marker in _TRANSIENT_MARKERS)


def should_retry(tool_name: str, result: Any, attempt: int, max_attempts: int = MAX_ATTEMPTS) -> bool:
    """Return True only for a safe, transient failure with attempts remaining."""
    if attempt >= max_attempts:
        return False
    if tool_name not in IDEMPOTENT_TOOLS:
        return False
    return is_transient_failure(result)


async def execute_with_retry(
    run: Callable[[], Awaitable[dict[str, Any]]],
    tool_name: str,
    *,
    max_attempts: int = MAX_ATTEMPTS,
    base_delay: float = BASE_DELAY_SECONDS,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> tuple[dict[str, Any], int]:
    """Run ``run`` and retry safe transient failures with exponential backoff.

    Returns the last result and the number of attempts made. A tool that
    succeeds first time returns ``(result, 1)`` and never sleeps.
    """
    pause = sleep or asyncio.sleep
    attempts = max(1, int(max_attempts))
    result: dict[str, Any] = {"ok": False, "error": "Tool was never executed."}
    for attempt in range(1, attempts + 1):
        result = await run()
        if not should_retry(tool_name, result, attempt, attempts):
            return result, attempt
        await pause(base_delay * (2 ** (attempt - 1)))
    return result, attempts
