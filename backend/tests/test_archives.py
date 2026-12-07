from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

from kai_backend.tools.filesystem import (
    compress_archive,
    extract_archive,
    find_duplicate_files,
)


def test_finds_duplicate_files_by_content(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.txt").write_text("same content", encoding="utf-8")
    (tmp_path / "two.txt").write_text("same content", encoding="utf-8")
    (tmp_path / "different.txt").write_text("other", encoding="utf-8")

    result = find_duplicate_files(str(tmp_path), min_bytes=1)
    assert result["ok"] is True
    assert result["duplicate_groups"] == 1
    assert result["duplicate_files"] == 2
    group = result["groups"][0]
    assert group["file_count"] == 2
    assert group["wasted_bytes"] == len("same content")


def test_duplicate_scan_respects_min_bytes_and_skips_build_dirs(tmp_path: Path) -> None:
    (tmp_path / "tiny1.txt").write_text("x", encoding="utf-8")
    (tmp_path / "tiny2.txt").write_text("x", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "a.js").write_text("same", encoding="utf-8")
    (tmp_path / "node_modules" / "b.js").write_text("same", encoding="utf-8")

    result = find_duplicate_files(str(tmp_path), min_bytes=10)
    assert result["ok"] is True
    assert result["duplicate_groups"] == 0
    assert result["scanned_files"] == 0


def test_compress_zip_and_refuse_overwrite(tmp_path: Path) -> None:
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hi')", encoding="utf-8")
    (source / "notes.txt").write_text("notes", encoding="utf-8")
    archive = tmp_path / "bundle.zip"

    result = compress_archive([str(source)], str(archive))
    assert result["ok"] is True
    assert result["files"] == 2
    assert archive.exists()

    with zipfile.ZipFile(archive) as zf:
        names = {n.replace("\\", "/") for n in zf.namelist()}
    assert any(name.endswith("main.py") for name in names)
    assert any(name.endswith("notes.txt") for name in names)

    again = compress_archive([str(source)], str(archive))
    assert again["ok"] is False
    assert "already exists" in again["error"]


def test_compress_tar_gz_roundtrip(tmp_path: Path) -> None:
    source = tmp_path / "data"
    source.mkdir()
    (source / "a.txt").write_text("alpha", encoding="utf-8")
    archive = tmp_path / "data.tar.gz"

    created = compress_archive([str(source)], str(archive))
    assert created["ok"] is True
    assert tarfile.is_tarfile(archive)

    out = tmp_path / "out"
    extracted = extract_archive(str(archive), str(out))
    assert extracted["ok"] is True
    assert extracted["extracted_files"] == 1
    assert (out / "data" / "a.txt").read_text(encoding="utf-8") == "alpha"


def test_zip_slip_paths_are_skipped(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("ok.txt", "fine")
        zf.writestr("../escape.txt", "bad")
        zf.writestr("nested/../../escape2.txt", "bad")

    out = tmp_path / "extract"
    result = extract_archive(str(archive), str(out))
    assert result["ok"] is True
    assert result["extracted_files"] == 1
    assert (out / "ok.txt").read_text() == "fine"
    assert not (tmp_path / "escape.txt").exists()
    assert not (tmp_path / "escape2.txt").exists()
    assert len(result["skipped_unsafe"]) == 2


def test_bare_gz_destination_becomes_tar_gz(tmp_path: Path) -> None:
    source = tmp_path / "log.txt"
    source.write_text("line", encoding="utf-8")
    dest = tmp_path / "backup.gz"

    result = compress_archive([str(source)], str(dest))
    assert result["ok"] is True
    assert result["path"].endswith(".tar.gz")
    assert tarfile.is_tarfile(result["path"])


def test_missing_archive_and_missing_compress_paths_report_errors(tmp_path: Path) -> None:
    assert extract_archive(str(tmp_path / "nope.zip"), str(tmp_path / "out"))["ok"] is False
    result = compress_archive([str(tmp_path / "ghost.txt")], str(tmp_path / "x.zip"))
    assert result["ok"] is False
    assert "not found" in result["error"].lower()
    assert compress_archive([], str(tmp_path / "empty.zip"))["ok"] is False
