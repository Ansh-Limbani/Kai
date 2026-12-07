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


def test_write_content_must_match(tmp_path: Path) -> None:
    target = tmp_path / "plan.md"
    target.write_text("hello\nworld", encoding="utf-8")
    match = verify_tool_result("write_file", {"path": str(target), "content": "hello\nworld"}, {"ok": True})
    assert match.state == "verified"

    mismatch = verify_tool_result("write_file", {"path": str(target), "content": "different"}, {"ok": True})
    assert mismatch.state == "unverified"
    assert "does not match" in mismatch.detail


def test_edit_checks_new_and_old_text(tmp_path: Path) -> None:
    target = tmp_path / "code.py"
    target.write_text("value = 2", encoding="utf-8")
    ok = verify_tool_result(
        "edit_file",
        {"path": str(target), "old_text": "value = 1", "new_text": "value = 2"},
        {"ok": True},
    )
    assert ok.state == "verified"

    stale = verify_tool_result(
        "edit_file",
        {"path": str(target), "old_text": "value = 2", "new_text": "value = 3"},
        {"ok": True},
    )
    assert stale.state == "unverified"
    assert "not present" in stale.detail


def test_copy_detects_content_mismatch(tmp_path: Path) -> None:
    src = tmp_path / "src.txt"
    src.write_text("alpha", encoding="utf-8")
    same = tmp_path / "same.txt"
    same.write_text("alpha", encoding="utf-8")
    different = tmp_path / "different.txt"
    different.write_text("beta", encoding="utf-8")

    good = verify_tool_result("copy_path", {"source": str(src), "destination": str(same)}, {"ok": True})
    assert good.state == "verified"

    bad = verify_tool_result("copy_path", {"source": str(src), "destination": str(different)}, {"ok": True})
    assert bad.state == "unverified"
    assert "differ" in bad.detail


def test_move_requires_source_gone(tmp_path: Path) -> None:
    src = tmp_path / "old.txt"
    src.write_text("x", encoding="utf-8")
    dst = tmp_path / "new.txt"
    dst.write_text("x", encoding="utf-8")

    still_there = verify_tool_result("move_path", {"source": str(src), "destination": str(dst)}, {"ok": True})
    assert still_there.state == "unverified"
    assert "source still exists" in still_there.detail.lower()

    src.unlink()
    moved = verify_tool_result("move_path", {"source": str(src), "destination": str(dst)}, {"ok": True})
    assert moved.state == "verified"


def test_create_directory_checks_it_is_a_directory(tmp_path: Path) -> None:
    folder = tmp_path / "project"
    folder.mkdir()
    assert verify_tool_result("create_directory", {"path": str(folder)}, {"ok": True}).state == "verified"

    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    assert verify_tool_result("create_directory", {"path": str(file_path)}, {"ok": True}).state == "unverified"


def test_archive_verifiers(tmp_path: Path) -> None:
    import tarfile
    import zipfile

    good = tmp_path / "bundle.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("a.txt", "a")
    assert verify_tool_result("compress_archive", {}, {"ok": True, "path": str(good)}).state == "verified"

    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    assert verify_tool_result("compress_archive", {}, {"ok": True, "path": str(broken)}).state == "unverified"

    tar_path = tmp_path / "data.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        pass
    assert verify_tool_result("compress_archive", {}, {"ok": True, "path": str(tar_path)}).state == "verified"


def test_extract_requires_files_on_disk(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    empty = verify_tool_result("extract_archive", {}, {"ok": True, "path": str(out), "extracted_files": 1})
    assert empty.state == "unverified"

    (out / "file.txt").write_text("x", encoding="utf-8")
    populated = verify_tool_result("extract_archive", {}, {"ok": True, "path": str(out), "extracted_files": 1})
    assert populated.state == "verified"


def test_shell_and_unknown_effects_are_not_trusted() -> None:
    shell = verify_tool_result("run_shell_command", {"command": "python build.py"}, {"ok": True, "returncode": 0})
    assert shell.state == "unverified"
    assert "not independently verified" in shell.detail

    unknown = verify_tool_result("future_tool", {}, {"ok": True})
    assert unknown.state == "unverified"

    read_only = verify_tool_result("get_system_info", {}, {"ok": True})
    assert read_only.state == "verified"


def test_registry_covers_core_tools() -> None:
    from kai_backend.verification import registered_verifiers

    expected = {
        "write_file",
        "edit_file",
        "copy_path",
        "move_path",
        "rename_path",
        "create_directory",
        "compress_archive",
        "extract_archive",
    }
    assert expected <= registered_verifiers()

