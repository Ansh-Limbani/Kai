from __future__ import annotations

import asyncio

import pytest

from kai_backend.retry import (
    IDEMPOTENT_TOOLS,
    execute_with_retry,
    is_transient_failure,
    should_retry,
)


class _Recorder:
    def __init__(self, results: list[dict]) -> None:
        self.results = results
        self.calls = 0

    async def __call__(self) -> dict:
        result = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return result


def test_transient_failure_detection() -> None:
    assert is_transient_failure({"ok": False, "error": "Request timed out"}) is True
    assert is_transient_failure({"ok": False, "error": "device busy"}) is True
    assert is_transient_failure({"ok": False, "error": "rate limit exceeded"}) is True
    assert is_transient_failure({"ok": False, "error": "File not found"}) is False
    assert is_transient_failure({"ok": True}) is False
    assert is_transient_failure(None) is False


def test_should_retry_refuses_side_effects() -> None:
    assert should_retry("read_file", {"ok": False, "error": "timed out"}, 1) is True
    assert should_retry("write_file", {"ok": False, "error": "timed out"}, 1) is False
    assert should_retry("send_app_message", {"ok": False, "error": "busy"}, 1) is False
    assert should_retry("read_file", {"ok": False, "error": "timed out"}, 3) is False
    assert should_retry("read_file", {"ok": False, "error": "not found"}, 1) is False
    assert should_retry("some_unknown_tool", {"ok": False, "error": "timed out"}, 1) is False


def test_only_known_idempotent_tools_are_retryable() -> None:
    for name in ("read_file", "list_directory", "get_system_info", "search_web"):
        assert name in IDEMPOTENT_TOOLS
    for name in ("write_file", "edit_file", "run_shell_command", "click_ui_element", "compress_archive"):
        assert name not in IDEMPOTENT_TOOLS


@pytest.mark.asyncio
async def test_retries_transient_failure_then_succeeds() -> None:
    runner = _Recorder([{"ok": False, "error": "connection reset"}, {"ok": True, "content": "done"}])
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    result, attempts = await execute_with_retry(runner, "read_file", base_delay=0.25, sleep=fake_sleep)
    assert result["ok"] is True
    assert attempts == 2
    assert runner.calls == 2
    assert delays == [0.25]


@pytest.mark.asyncio
async def test_backoff_doubles_and_stops_at_max_attempts() -> None:
    runner = _Recorder([{"ok": False, "error": "timed out"}])
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    result, attempts = await execute_with_retry(
        runner, "search_web", max_attempts=3, base_delay=0.5, sleep=fake_sleep
    )
    assert result["ok"] is False
    assert attempts == 3
    assert runner.calls == 3
    assert delays == [0.5, 1.0]


@pytest.mark.asyncio
async def test_side_effect_tool_is_never_retried() -> None:
    runner = _Recorder([{"ok": False, "error": "timed out"}, {"ok": True}])
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    result, attempts = await execute_with_retry(runner, "write_file", sleep=fake_sleep)
    assert result["ok"] is False
    assert attempts == 1
    assert runner.calls == 1
    assert delays == []


@pytest.mark.asyncio
async def test_non_transient_error_is_not_retried() -> None:
    runner = _Recorder([{"ok": False, "error": "File not found"}, {"ok": True}])
    result, attempts = await execute_with_retry(runner, "read_file", sleep=None)
    assert result["error"] == "File not found"
    assert attempts == 1
    assert runner.calls == 1


@pytest.mark.asyncio
async def test_success_on_first_try_never_sleeps() -> None:
    runner = _Recorder([{"ok": True}])
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    result, attempts = await execute_with_retry(runner, "read_file", sleep=fake_sleep)
    assert result["ok"] is True
    assert attempts == 1
    assert delays == []


@pytest.mark.asyncio
async def test_default_sleep_path_is_awaited(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercises the real asyncio.sleep branch without a measurable delay."""
    monkeypatch.setattr(asyncio, "sleep", lambda _s: _immediate())
    runner = _Recorder([{"ok": False, "error": "busy"}, {"ok": True}])
    result, attempts = await execute_with_retry(runner, "get_system_info", base_delay=0.001)
    assert result["ok"] is True
    assert attempts == 2


async def _immediate() -> None:
    return None
