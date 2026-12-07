from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from kai_backend.database import Database
from kai_backend.voice.engine import VoiceEngine
from kai_backend.voice.utterance import (
    dedupe_key,
    looks_incomplete,
    merge_overlapping_transcripts,
    normalize_transcript,
)


@pytest.mark.parametrize(
    "text",
    [
        "open my project folder and",
        "Open VS Code and then",
        "Take a screenshot of",
        "મારે આ project માં",
        "ભાઈ, મારે આ project માં",
        "મને એક સિસ્ટમ જોઈએ જે",
        "मुझे एक सिस्टम चाहिए जो",
        "Chrome kholo ane",
        "mujhe is application ka",
        "open downloads,",
        "find the latest python file...",
    ],
)
def test_looks_incomplete_detects_mid_clause_tails(text: str) -> None:
    assert looks_incomplete(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "open Chrome",
        "Chrome kholo",
        "ક્રોમ ખોલો",
        "मुझे एक सिस्टम चाहिए जो मेरा पूरा कंप्यूटर कंट्रोल कर सके",
        "What is this?",
        "Please open Notepad.",
        "yes",
        "no",
        "",
        "   ",
    ],
)
def test_looks_incomplete_accepts_complete_sentences(text: str) -> None:
    assert looks_incomplete(text) is False


def test_normalize_transcript_strips_edge_punctuation_but_keeps_words() -> None:
    assert normalize_transcript("  Hey   KAI, open Chrome!  ") == "Hey KAI, open Chrome"


def test_merge_overlapping_transcripts_handles_word_seams() -> None:
    assert (
        merge_overlapping_transcripts("open my project folder", "project folder and run")
        == "open my project folder and run"
    )
    assert merge_overlapping_transcripts("open chrome", "open chrome and edge") == "open chrome and edge"
    assert merge_overlapping_transcripts("open chrome and", "open chrome") == "open chrome and"
    assert merge_overlapping_transcripts("", "hello") == "hello"
    assert merge_overlapping_transcripts("hello", "") == "hello"
    assert merge_overlapping_transcripts("one two", "three four") == "one two three four"


def test_dedupe_key_normalizes_case_punctuation_and_fillers() -> None:
    assert dedupe_key("Open Chrome!") == dedupe_key("open chrome")
    assert dedupe_key("Hey Kai, um, open Chrome") == dedupe_key("hey kai open chrome")
    assert dedupe_key("ક્રોમ ખોલો") == dedupe_key("ક્રોમ ખોલો!")


def _make_engine(tmp_path: Path) -> tuple[VoiceEngine, list[str], list[dict]]:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    heard: list[str] = []
    events: list[dict] = []

    async def on_cmd(text: str, _live: bool) -> None:
        heard.append(text)

    async def cap(ev: dict) -> None:
        events.append(ev)

    ve = VoiceEngine(db=db, broadcaster=cap, on_command=on_cmd)
    ve._live_voice = True
    return ve, heard, events


@pytest.mark.asyncio
async def test_mid_clause_endpoint_holds_command_until_resume(tmp_path: Path) -> None:
    ve, heard, events = _make_engine(tmp_path)

    async def fake_stt(audio: np.ndarray) -> str:
        if len(audio) < 30000:
            return "open my project folder and"
        return "open my project folder and find the latest python file"

    ve.transcribe_audio = fake_stt  # type: ignore[method-assign]
    first = np.ones(16000, dtype=np.int16) * 900
    await ve._handle_utterance(first)

    assert heard == [], "A mid-clause transcript must not execute as a command"
    assert any(
        e.get("type") == "voice_partial_transcript" and e.get("incomplete") is True for e in events
    ), "The held partial utterance must be surfaced to the UI"

    held = ve._take_continuation_for_resume()
    assert held is not None
    resumed = np.concatenate([held, np.ones(16000, dtype=np.int16) * 900])
    await ve._handle_utterance(resumed)

    assert heard == ["open my project folder and find the latest python file"]


@pytest.mark.asyncio
async def test_continuation_timeout_executes_held_utterance(tmp_path: Path) -> None:
    ve, heard, _events = _make_engine(tmp_path)

    async def fake_stt(_audio: np.ndarray) -> str:
        return "open my project folder and"

    ve.transcribe_audio = fake_stt  # type: ignore[method-assign]
    await ve._handle_utterance(np.ones(16000, dtype=np.int16) * 900)
    assert heard == []

    cont = ve._continuation
    assert cont is not None
    cont["deadline"] = time.monotonic() - 1  # force the window to expire now
    await ve._continuation_timeout(cont["seq"], False)

    assert heard == ["open my project folder and"]


@pytest.mark.asyncio
async def test_duplicate_final_utterance_is_suppressed(tmp_path: Path) -> None:
    ve, heard, events = _make_engine(tmp_path)

    async def fake_stt(_audio: np.ndarray) -> str:
        return "open chrome"

    ve.transcribe_audio = fake_stt  # type: ignore[method-assign]
    audio = np.ones(16000, dtype=np.int16) * 900
    await ve._handle_utterance(audio)
    await ve._handle_utterance(audio)

    assert heard == ["open chrome"]
    assert any(e.get("message") == "Duplicate utterance ignored." for e in events)
