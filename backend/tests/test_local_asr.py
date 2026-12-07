from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np
import pytest

from kai_backend.voice.benchmark import (
    character_error_rate,
    evaluate_manifest,
    load_manifest,
    normalize_text,
    word_error_rate,
)
from kai_backend.voice.local_asr import (
    LocalWhisperASR,
    _resample_to_16k,
    normalize_whisper_language,
)


def test_normalize_whisper_language_maps_kai_modes() -> None:
    assert normalize_whisper_language("auto") is None
    assert normalize_whisper_language("") is None
    assert normalize_whisper_language("gu_en") == "gu"
    assert normalize_whisper_language("gujlish") == "gu"
    assert normalize_whisper_language("hinglish") == "hi"
    assert normalize_whisper_language("hi") == "hi"
    assert normalize_whisper_language("klingon") is None


def test_resample_preserves_duration_ratio() -> None:
    samples = np.zeros(48000, dtype=np.int16)
    assert len(_resample_to_16k(samples, 48000)) == 16000
    assert len(_resample_to_16k(samples, 16000)) == 48000


def test_local_provider_status_shape() -> None:
    asr = LocalWhisperASR("small")
    status = asr.status()
    assert status["provider"] == "faster-whisper"
    assert status["model"] == "small"
    assert status["loaded"] is False
    assert isinstance(status["available"], bool)


def test_local_provider_reports_errors_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    asr = LocalWhisperASR("small")

    def boom() -> None:
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(asr, "_ensure_model", boom)
    text = asr.transcribe(np.zeros(16000, dtype=np.int16))
    assert text == ""
    assert "CUDA out of memory" in asr.last_error


def test_local_provider_transcribes_with_expected_options(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    class FakeSegment:
        def __init__(self, text: str) -> None:
            self.text = text

    class FakeModel:
        def transcribe(self, pcm, **kwargs):
            captured["pcm_len"] = len(pcm)
            captured.update(kwargs)
            return [FakeSegment("open chrome"), FakeSegment("and search")], None

    asr = LocalWhisperASR("small")
    monkeypatch.setattr(asr, "_ensure_model", lambda: FakeModel())
    text = asr.transcribe(
        np.ones(32000, dtype=np.int16) * 100,
        16000,
        language="gu_en",
        initial_prompt="apps: Chrome",
    )
    assert text == "open chrome and search"
    assert captured["language"] == "gu"
    assert captured["initial_prompt"] == "apps: Chrome"
    assert captured["vad_filter"] is True
    assert captured["pcm_len"] == 32000


@pytest.mark.asyncio
async def test_engine_prefers_local_asr_when_available(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kai_backend.database import Database
    from kai_backend.voice.engine import VoiceEngine

    db = Database(db_path=tmp_path / "kai.db", data_dir=tmp_path)
    settings = db.get_settings()
    settings.voice.stt_engine = "local"
    db.save_settings(settings)

    calls: list[dict] = []

    class FakeLocal:
        loaded = True
        last_error = ""

        def transcribe(self, _audio, _rate, *, language=None, initial_prompt=""):
            calls.append({"language": language, "prompt": initial_prompt})
            return "open chrome"

    ve = VoiceEngine(
        db=db,
        broadcaster=lambda _e: __import__("asyncio").sleep(0),
        on_command=lambda *_a: __import__("asyncio").sleep(0),
    )
    monkeypatch.setattr(ve, "_get_local_asr", lambda: FakeLocal())
    text = await ve.transcribe_audio(np.ones(16000, dtype=np.int16) * 800)
    assert text == "open chrome"
    assert calls and calls[0]["language"] == "auto"


def test_wer_and_cer_math() -> None:
    assert word_error_rate("hello world", "hello word") == 0.5
    assert word_error_rate("open chrome", "open chrome") == 0.0
    assert word_error_rate("", "") == 0.0
    assert character_error_rate("abc", "abd") == pytest.approx(1 / 3)
    assert normalize_text("ક્રોમ, ખોલો!") == "ક્રોમ ખોલો"


def _write_wav(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(samples.astype(np.int16).tobytes())


def test_evaluate_manifest_aggregates_by_language_and_records_failures(tmp_path: Path) -> None:
    _write_wav(tmp_path / "en.wav", np.zeros(1600, dtype=np.int16))
    _write_wav(tmp_path / "gu.wav", np.zeros(1600, dtype=np.int16))
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(
        "\n".join(
            [
                json.dumps({"audio": "en.wav", "text": "open chrome", "language": "en"}),
                json.dumps({"audio": "gu.wav", "text": "ક્રોમ ખોલો", "language": "gu"}),
                json.dumps({"audio": "missing.wav", "text": "hello", "language": "en"}),
            ]
        ),
        encoding="utf-8",
    )
    entries = load_manifest(manifest)
    assert len(entries) == 3 and entries[0]["audio_path"].exists()

    def fake_transcribe(_samples: np.ndarray, language: str) -> str:
        return "open chrome" if language == "en" else "ક્રોમ ખોલો"

    results = evaluate_manifest(entries, fake_transcribe)
    assert results["overall"]["failures"] == 1
    assert results["by_language"]["en"]["wer"] == 0.0
    assert results["by_language"]["gu"]["wer"] == 0.0
    assert results["overall"]["utterances"] == 3
