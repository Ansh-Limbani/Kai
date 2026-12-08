from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kai_backend.database import Database
from kai_backend.voice.engine import VoiceEngine


def _engine(tmp_path: Path) -> VoiceEngine:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)

    async def broadcaster(_ev: dict) -> None:
        await asyncio.sleep(0)

    async def on_command(_text: str, _non_blocking: bool) -> None:
        await asyncio.sleep(0)

    return VoiceEngine(db=db, broadcaster=broadcaster, on_command=on_command)


def test_capture_supervisor_reconnects_after_interruption(tmp_path: Path, monkeypatch) -> None:
    ve = _engine(tmp_path)
    monkeypatch.setattr(VoiceEngine, "MIC_RETRY_BASE_SECONDS", 0.01)
    monkeypatch.setattr(VoiceEngine, "MIC_RETRY_MAX_SECONDS", 0.02)
    events: list[dict] = []
    monkeypatch.setattr(ve, "_emit_sync", events.append)

    calls: list[int] = []

    def fake_session() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("device unplugged")
        ve._running = False  # simulate a later clean stop

    monkeypatch.setattr(ve, "_audio_capture_session", fake_session)
    ve._running = True
    ve._audio_capture_loop()

    assert len(calls) == 2, "supervisor must retry after a microphone failure"
    errors = [e for e in events if e.get("type") == "voice_error"]
    assert errors and "device unplugged" in errors[0]["error"]
    assert any(e.get("message") == "Microphone reconnected." for e in events if e.get("type") == "companion_status")


def test_capture_supervisor_does_not_start_when_stopped(tmp_path: Path, monkeypatch) -> None:
    ve = _engine(tmp_path)
    calls: list[int] = []
    monkeypatch.setattr(ve, "_audio_capture_session", lambda: calls.append(1))
    ve._running = False
    ve._audio_capture_loop()
    assert calls == []


@pytest.mark.asyncio
async def test_audio_permissions_block_emits_permission_required(tmp_path: Path, monkeypatch) -> None:
    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    events: list[dict] = []

    async def broadcaster(ev: dict) -> None:
        events.append(ev)

    async def on_command(_text: str, _non_blocking: bool) -> None:
        await asyncio.sleep(0)

    ve = VoiceEngine(db=db, broadcaster=broadcaster, on_command=on_command)
    monkeypatch.setattr(VoiceEngine, "_windows_mic_consent", staticmethod(lambda: ("denied", "Microphone blocked in Windows Privacy.")))
    res = await ve.start_live_voice()
    assert res["ok"] is False
    assert res["permission_required"] is True
    assert res["kind"] == "microphone"
    assert any(e.get("type") == "permission_required" and e.get("kind") == "microphone" for e in events)

