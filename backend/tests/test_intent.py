from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kai_backend.ai_orchestrator import AiOrchestrator
from kai_backend.database import Database
from kai_backend.intent import (
    build_correction_hint,
    classify_intent,
    detect_cancellation,
    detect_correction,
)
from kai_backend.memory import MemoryManager
from kai_backend.security import SecurityGate
from kai_backend.tasks import TaskManager


@pytest.mark.parametrize(
    "text",
    [
        "No, I meant Edge.",
        "I said the other window",
        "not Chrome, but Edge",
        "open Edge instead",
        "change it to Notepad",
        "that's not what I asked",
        "ના, એજ ખોલો",
        "એના બદલે Edge ખોલો",
        "नहीं, मुझे Edge चाहिए",
        "Chrome ki jagah Edge kholo",
        "Chrome ke bajay Edge",
    ],
)
def test_detect_correction_multilingual(text: str) -> None:
    assert detect_correction(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "open Chrome",
        "Chrome kholo",
        "મને આજે ત્રણ કામ ગોઠવો",
        "What does floating mean?",
        "take a screenshot",
        "",
    ],
)
def test_complete_requests_are_not_corrections(text: str) -> None:
    assert detect_correction(text) is False


@pytest.mark.parametrize(
    "text",
    ["cancel this", "never mind", "રદ કરો", "इसे रद्द करो"],
)
def test_detect_cancellation(text: str) -> None:
    assert detect_cancellation(text) is True


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("no, I meant Edge", "correction"),
        ("cancel this", "cancellation"),
        ("yes", "confirmation"),
        ("What does floating mean?", "question"),
        ("explain drawdown", "question"),
        ("શું થયું છે?", "question"),
        ("open Chrome", "command"),
    ],
)
def test_classify_intent(text: str, kind: str) -> None:
    assert classify_intent(text) == kind


def test_build_correction_hint_anchors_previous_instruction() -> None:
    history = [
        {"role": "user", "content": "open Chrome"},
        {"role": "assistant", "content": "Opening Chrome."},
        {"role": "user", "content": "no, I meant Edge"},
    ]
    hint = build_correction_hint("no, I meant Edge", history)
    assert "[User Correction]" in hint
    assert "open Chrome" in hint
    assert build_correction_hint("open Chrome", history) == ""


@pytest.mark.asyncio
async def test_orchestrator_prompt_includes_correction_block(tmp_path: Path) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    mem = MemoryManager(db)

    async def cap(_ev: dict) -> None:
        await asyncio.sleep(0)

    tasks = TaskManager(db, cap)
    sec = SecurityGate(db, cap)
    orch = AiOrchestrator(db=db, memory=mem, tasks=tasks, security=sec, broadcaster=cap)

    conv = db.create_conversation("Voice Session")
    db.add_message(conv["id"], "user", "open Chrome")
    db.add_message(conv["id"], "assistant", "Opening Chrome.")
    db.add_message(conv["id"], "user", "no, I meant Edge")

    messages = orch._build_llm_messages(
        conv["id"],
        None,
        "openai/gpt-oss-20b",
        [],
        fallback_user_text="no, I meant Edge",
        voice_mode=True,
    )
    system = messages[0]["content"]
    assert "[User Correction]" in system
    assert "open Chrome" in system
