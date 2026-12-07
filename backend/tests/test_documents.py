from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

from kai_backend.tools.filesystem import read_document


def _write_docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)


def test_reads_plain_text_document(tmp_path: Path) -> None:
    doc = tmp_path / "notes.md"
    doc.write_text("# Title\n\nHello KAI", encoding="utf-8")
    result = read_document(str(doc))
    assert result["ok"] is True
    assert result["kind"] == "text"
    assert "Hello KAI" in result["content"]
    assert result["truncated"] is False


def test_reads_docx_without_extra_dependencies(tmp_path: Path) -> None:
    doc = tmp_path / "resume.docx"
    _write_docx(doc, ["Ansh Limbani", "Python engineer"])
    result = read_document(str(doc))
    assert result["ok"] is True
    assert result["kind"] == "docx"
    assert "Ansh Limbani" in result["content"]
    assert "Python engineer" in result["content"]


def test_truncates_long_documents(tmp_path: Path) -> None:
    doc = tmp_path / "long.txt"
    doc.write_text("x" * 5000, encoding="utf-8")
    result = read_document(str(doc), max_chars=1000)
    assert result["ok"] is True
    assert result["truncated"] is True
    assert len(result["content"]) == 1000


def test_missing_and_unsupported_files_report_clearly(tmp_path: Path) -> None:
    missing = read_document(str(tmp_path / "ghost.pdf"))
    assert missing["ok"] is False
    assert "not found" in missing["error"].lower()

    binary = tmp_path / "data.bin"
    binary.write_bytes(b"\x00\x01")
    unsupported = read_document(str(binary))
    assert unsupported["ok"] is False
    assert "unsupported" in unsupported["error"].lower()


def test_corrupt_docx_is_reported_not_raised(tmp_path: Path) -> None:
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not a zip")
    result = read_document(str(broken))
    assert result["ok"] is False
    assert "could not read" in result["error"].lower()


@pytest.mark.skipif(importlib.util.find_spec("pypdf") is not None, reason="pypdf installed")
def test_pdf_without_optional_extra_explains_install(tmp_path: Path) -> None:
    fake = tmp_path / "doc.pdf"
    fake.write_bytes(b"%PDF-1.4 fake")
    result = read_document(str(fake))
    assert result["ok"] is False
    assert "backend[docs]" in result["error"]


def test_tool_executor_dispatches_read_document(tmp_path: Path) -> None:
    import asyncio

    from kai_backend.database import Database
    from kai_backend.memory import MemoryManager
    from kai_backend.security import SecurityGate
    from kai_backend.tasks import TaskManager
    from kai_backend.tools.registry import ToolExecutor

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)

    async def broadcast(_ev: dict) -> None:
        await asyncio.sleep(0)

    tasks = TaskManager(db, broadcast)
    executor = ToolExecutor(db=db, memory=MemoryManager(db), tasks=tasks, security=SecurityGate(db, broadcast))
    doc = tmp_path / "plan.txt"
    doc.write_text("ship it", encoding="utf-8")

    result = asyncio.run(executor.execute("read_document", {"path": str(doc)}))
    assert result["ok"] is True
    assert "ship it" in result["content"]
