"""Repeatable ASR evaluation harness (WER / CER / latency).

There are no fabricated scores in the repository: metrics are only produced from a
manifest of real audio you provide. Run:

    python -m kai_backend.voice.benchmark --manifest eval/manifest.jsonl --engine local

Manifest format (JSON Lines, UTF-8):

    {"audio": "clip01.wav", "text": "open chrome and search for news", "language": "en"}
    {"audio": "clip02.wav", "text": "ક્રોમ ખોલો", "language": "gu"}

`audio` paths are resolved relative to the manifest file. WAV must be 16-bit PCM
(any sample rate; it is resampled to 16 kHz).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import wave
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np

_KEEP_RE = re.compile(r"[^\w\u0900-\u097F\u0A80-\u0AFF]+")
_SPACE_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    lowered = unicodedata.normalize("NFKC", text or "").lower()
    lowered = _KEEP_RE.sub(" ", lowered)
    return _SPACE_RE.sub(" ", lowered).strip()


def _levenshtein_distance(reference: list[str], hypothesis: list[str]) -> int:
    if not reference:
        return len(hypothesis)
    if not hypothesis:
        return len(reference)
    previous = list(range(len(hypothesis) + 1))
    for i, ref_item in enumerate(reference, start=1):
        current = [i]
        for j, hyp_item in enumerate(hypothesis, start=1):
            cost = 0 if ref_item == hyp_item else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref_words = normalize_text(reference).split()
    hyp_words = normalize_text(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein_distance(ref_words, hyp_words) / len(ref_words)


def character_error_rate(reference: str, hypothesis: str) -> float:
    ref_chars = list(normalize_text(reference).replace(" ", ""))
    hyp_chars = list(normalize_text(hypothesis).replace(" ", ""))
    if not ref_chars:
        return 0.0 if not hyp_chars else 1.0
    return _levenshtein_distance(ref_chars, hyp_chars) / len(ref_chars)


def read_wav_int16(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError(f"{path.name}: expected 16-bit PCM WAV, got {wf.getsampwidth() * 8}-bit")
        channels = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.int16)
    return samples


def load_manifest(path: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON ({exc})") from exc
            audio = str(entry.get("audio") or "").strip()
            text = str(entry.get("text") or "").strip()
            if not audio or not text:
                raise ValueError(f"{path}:{line_no}: both 'audio' and 'text' are required")
            entry["audio_path"] = (path.parent / audio).resolve()
            entry["language"] = str(entry.get("language") or "auto").strip().lower()
            entries.append(entry)
    return entries


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total_ref_words = sum(r["ref_words"] for r in rows)
    total_edits = sum(r["word_edits"] for r in rows)
    total_ref_chars = sum(r["ref_chars"] for r in rows)
    total_char_edits = sum(r["char_edits"] for r in rows)
    latencies = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    failures = [r for r in rows if r["error"]]
    return {
        "utterances": len(rows),
        "failures": len(failures),
        "wer": round(total_edits / total_ref_words, 4) if total_ref_words else None,
        "cer": round(total_char_edits / total_ref_chars, 4) if total_ref_chars else None,
        "latency_ms_mean": round(float(np.mean(latencies)), 1) if latencies else None,
        "latency_ms_p95": round(float(np.percentile(latencies, 95)), 1) if latencies else None,
    }


def evaluate_manifest(
    entries: Iterable[dict[str, Any]],
    transcribe: Callable[[np.ndarray, str], str],
    *,
    sample_rate: int = 16000,
) -> dict[str, Any]:
    """Transcribe each entry and aggregate corpus-level WER/CER per language.

    ``transcribe`` receives (int16 samples, language) and must return text.
    Exceptions are recorded as failures instead of aborting the run.
    """
    rows: list[dict[str, Any]] = []
    for entry in entries:
        language = str(entry.get("language") or "auto")
        audio_path = Path(entry["audio_path"])
        row: dict[str, Any] = {
            "audio": str(audio_path),
            "language": language,
            "reference": entry["text"],
            "hypothesis": "",
            "error": "",
            "latency_ms": None,
            "ref_words": len(normalize_text(entry["text"]).split()),
            "word_edits": 0,
            "ref_chars": len(normalize_text(entry["text"]).replace(" ", "")),
            "char_edits": 0,
        }
        try:
            samples = read_wav_int16(audio_path)
            started = time.perf_counter()
            hypothesis = transcribe(samples, language) or ""
            row["latency_ms"] = (time.perf_counter() - started) * 1000.0
            row["hypothesis"] = hypothesis
            row["word_edits"] = _levenshtein_distance(
                normalize_text(entry["text"]).split(), normalize_text(hypothesis).split()
            )
            row["char_edits"] = _levenshtein_distance(
                list(normalize_text(entry["text"]).replace(" ", "")),
                list(normalize_text(hypothesis).replace(" ", "")),
            )
        except Exception as exc:
            row["error"] = str(exc)
        rows.append(row)

    by_language: dict[str, dict[str, Any]] = {}
    for language in sorted({r["language"] for r in rows}):
        by_language[language] = _summarize([r for r in rows if r["language"] == language])
    return {
        "overall": _summarize(rows),
        "by_language": by_language,
        "rows": rows,
        "sample_rate": sample_rate,
    }


def _run_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KAI local ASR evaluation (WER/CER)")
    parser.add_argument("--manifest", required=True, type=Path, help="JSONL manifest of audio + reference text")
    parser.add_argument("--engine", default="local", choices=["local"], help="ASR engine to evaluate")
    parser.add_argument("--model", default="small", help="faster-whisper model size")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--compute-type", default="auto")
    parser.add_argument("--language", default="", help="Override language for every entry")
    parser.add_argument("--out", type=Path, help="Write full JSON results here")
    args = parser.parse_args(argv)

    from .local_asr import LocalWhisperASR

    if not LocalWhisperASR.is_available():
        print(
            'faster-whisper is not installed. Install the optional extra: pip install -e ".[local-asr]"',
            file=sys.stderr,
        )
        return 2

    entries = load_manifest(args.manifest)
    if not entries:
        print("Manifest has no usable entries.", file=sys.stderr)
        return 2

    provider = LocalWhisperASR(args.model, device=args.device, compute_type=args.compute_type)

    def transcribe(samples: np.ndarray, language: str) -> str:
        target = args.language or language
        text = provider.transcribe(samples, 16000, language=target)
        if not text and provider.last_error:
            raise RuntimeError(provider.last_error)
        return text

    results = evaluate_manifest(entries, transcribe)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = {"overall": results["overall"], "by_language": results["by_language"]}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_cli())
