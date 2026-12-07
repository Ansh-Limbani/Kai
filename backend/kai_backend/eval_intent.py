"""Evaluate the deterministic intent hint layer on a labelled text set.

This measures text classification only. It is not an ASR or end-to-end voice
benchmark: audio accuracy still requires the real-audio harness.

Usage:
    python -m kai_backend.eval_intent eval/intent_corrections.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .intent import classify_intent


def load_cases(path: Path) -> list[dict[str, str]]:
    cases: list[dict[str, str]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        raw = line.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON ({exc})") from exc
        text = str(row.get("text") or "").strip()
        intent = str(row.get("intent") or "").strip()
        if not text or not intent:
            raise ValueError(f"{path}:{line_no}: both 'text' and 'intent' are required")
        cases.append({"text": text, "intent": intent})
    return cases


def evaluate(cases: list[dict[str, str]]) -> dict[str, Any]:
    labels = sorted({case["intent"] for case in cases})
    totals: Counter[str] = Counter()
    correct: Counter[str] = Counter()
    mistakes: list[dict[str, str]] = []
    for case in cases:
        expected = case["intent"]
        predicted = classify_intent(case["text"])
        totals[expected] += 1
        if predicted == expected:
            correct[expected] += 1
        else:
            mistakes.append({**case, "predicted": predicted})

    per_label = {
        label: {
            "total": totals[label],
            "correct": correct[label],
            "recall": (correct[label] / totals[label]) if totals[label] else 0.0,
        }
        for label in labels
    }
    total = len(cases)
    hits = sum(correct.values())
    return {
        "total": total,
        "correct": hits,
        "accuracy": (hits / total) if total else 0.0,
        "per_label": per_label,
        "mistakes": mistakes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate KAI's text intent hints.")
    parser.add_argument("dataset", nargs="?", default="eval/intent_corrections.jsonl")
    parser.add_argument("--min-accuracy", type=float, default=0.9)
    parser.add_argument("--min-correction-recall", type=float, default=0.85)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    path = Path(args.dataset)
    if not path.exists():
        print(f"Dataset not found: {path}")
        return 2

    report = evaluate(load_cases(path))
    print(f"cases: {report['total']}  accuracy: {report['accuracy']:.1%}")
    for label, stats in report["per_label"].items():
        print(f"  {label:<14} {stats['correct']}/{stats['total']}  recall={stats['recall']:.1%}")
    for mistake in report["mistakes"]:
        print(f"  MISS {mistake['intent']} -> {mistake['predicted']}: {mistake['text']}")
    if args.verbose:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    correction = report["per_label"].get("correction", {})
    ok = report["accuracy"] >= args.min_accuracy and correction.get("recall", 0.0) >= args.min_correction_recall
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
