from __future__ import annotations

from pathlib import Path

from kai_backend.verification import verify_tool_result, verify_tool_results


def test_tool_failure_is_failed() -> None:
    result = verify_tool_result("write_file", {"path": "x"}, {"ok": False, "error": "denied"})
    assert result.state == "failed"
    assert "denied" in result.detail


def test_file_write_is_verified_only_when_path_exists(tmp_path: Path) -> None:
    real = tmp_path / "notes.txt"
    real.write_text("hello", encoding="utf-8")
    ok = verify_tool_result("write_file", {"path": str(real)}, {"ok": True})
    assert ok.state == "verified"
    assert str(real) in ok.detail

    missing = verify_tool_result("write_file", {"path": str(tmp_path / "ghost.txt")}, {"ok": True})
    assert missing.state == "unverified"
    assert "does not exist" in missing.detail


def test_copy_uses_destination_key(tmp_path: Path) -> None:
    dst = tmp_path / "copy.bin"
    dst.write_bytes(b"x")
    result = verify_tool_result("copy_path", {"src": "a", "dst": str(dst)}, {"ok": True, "destination": str(dst)})
    assert result.state == "verified"


def test_explicit_verified_flag_wins() -> None:
    yes = verify_tool_result("move_path", {}, {"ok": True, "verified": True})
    assert yes.state == "verified"
    no = verify_tool_result("move_path", {}, {"ok": True, "verified": False, "verify_error": "hash mismatch"})
    assert no.state == "unverified"
    assert "hash mismatch" in no.detail


def test_launch_verified_only_when_window_confirmed() -> None:
    confirmed = verify_tool_result("launch_application", {}, {"ok": True, "window_title": "Chrome"})
    assert confirmed.state == "verified"
    running = verify_tool_result("launch_application", {}, {"ok": True, "already_running": True})
    assert running.state == "verified"
    unconfirmed = verify_tool_result("launch_application", {}, {"ok": True, "launched": "chrome.exe"})
    assert unconfirmed.state == "unverified"


def test_window_tools_check_window_state() -> None:
    assert verify_tool_result("control_window", {}, {"ok": True, "window": "Notepad"}).state == "verified"
    assert verify_tool_result("control_window", {}, {"ok": True}).state == "unverified"


def test_non_dict_result_is_unverified() -> None:
    assert verify_tool_result("search_files", {}, "plain text").state == "unverified"
    assert verify_tool_result("search_files", {}, None).state == "unverified"


def test_default_success_is_verified_report() -> None:
    result = verify_tool_result("get_system_info", {}, {"ok": True, "cpu": 10})
    assert result.state == "verified"


def test_report_aggregates_and_summarizes() -> None:
    records = [
        {"name": "get_system_info", "arguments": {}, "result": {"ok": True}},
        {"name": "launch_application", "arguments": {}, "result": {"ok": True, "launched": "x"}},
        {"name": "write_file", "arguments": {"path": "missing"}, "result": {"ok": False, "error": "nope"}},
    ]
    report = verify_tool_results(records)
    assert report.total == 3
    assert report.verified == 1
    assert report.unverified == 1
    assert report.failed == 1
    assert report.summary() == "1/3 actions verified"
    assert "1 unconfirmed" in report.detail()
    assert "1 failed" in report.detail()
