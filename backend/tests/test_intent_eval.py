from __future__ import annotations

from pathlib import Path

from kai_backend.eval_intent import evaluate, load_cases

DATASET = Path(__file__).resolve().parents[2] / "eval" / "intent_corrections.jsonl"


def test_dataset_exists_and_covers_every_intent() -> None:
    assert DATASET.exists(), "the intent evaluation set must be committed"
    cases = load_cases(DATASET)
    assert len(cases) >= 30
    assert {c["intent"] for c in cases} == {"correction", "cancellation", "confirmation", "question", "command"}


def test_text_intent_accuracy_meets_threshold() -> None:
    report = evaluate(load_cases(DATASET))
    assert report["accuracy"] >= 0.9, f"intent accuracy dropped: {report['mistakes']}"
    assert report["per_label"]["correction"]["recall"] >= 0.85


def test_dataset_includes_multilingual_cases() -> None:
    texts = [c["text"] for c in load_cases(DATASET)]
    assert any(any("\u0A80" <= ch <= "\u0AFF" for ch in text) for text in texts), "Gujarati examples missing"
    assert any(any("\u0900" <= ch <= "\u097F" for ch in text) for text in texts), "Hindi examples missing"
    assert any("kholo" in text.lower() or "karo" in text.lower() for text in texts), "romanized examples missing"


def test_eval_reports_mistakes_without_crashing() -> None:
    report = evaluate([{"text": "open chrome", "intent": "correction"}])
    assert report["accuracy"] == 0.0
    assert report["mistakes"][0]["predicted"] == "command"
