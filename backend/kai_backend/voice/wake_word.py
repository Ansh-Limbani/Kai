from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class WakeDetectionResult:
    kind: str  # ignored | wake_word | command | sleep
    command: str = ""
    raw_text: str = ""


class WakeWordGate:
    """Stateless/stateful phrase matcher supporting Hey KAI variants, inline commands, and sleep phrases."""

    SLEEP_PHRASES = {
        "cancel",
        "stop listening",
        "stop kai",
        "go to sleep",
        "never mind",
        "nevermind",
    }

    def __init__(self, wake_phrase: str = "hey kai", sensitivity: float = 0.65) -> None:
        self.wake_phrase = wake_phrase.strip().lower() or "hey kai"
        self.sensitivity = max(0.1, min(1.0, sensitivity))
        self.is_awake = False

    def _wake_variants(self) -> tuple[str, ...]:
        base = self.wake_phrase
        variants = [base]
        if base == "hey kai":
            variants.extend(["hey kay", "hey k i", "hey ki", "hi kai", "hey guy", "a kai"])
            if self.sensitivity >= 0.75:
                variants.extend(["hey sky", "okay kai", "ok kai"])
        return tuple(variants)

    def accept(self, transcript: str) -> WakeDetectionResult:
        cleaned = re.sub(r"[,:;!?]+", " ", (transcript or "").strip())
        cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
        if not cleaned:
            return WakeDetectionResult("ignored")

        low = cleaned.lower()
        if low in self.SLEEP_PHRASES:
            self.is_awake = False
            return WakeDetectionResult("sleep", raw_text=cleaned)

        for variant in self._wake_variants():
            if low == variant:
                self.is_awake = True
                return WakeDetectionResult("wake_word", raw_text=cleaned)
            prefix = variant + " "
            if low.startswith(prefix):
                cmd = cleaned[len(prefix) :].strip(" ,:-.")
                self.is_awake = False
                if not cmd:
                    return WakeDetectionResult("wake_word", raw_text=cleaned)
                return WakeDetectionResult("command", command=cmd, raw_text=cleaned)

        if self.is_awake:
            self.is_awake = False
            return WakeDetectionResult("command", command=cleaned, raw_text=cleaned)

        return WakeDetectionResult("ignored", raw_text=cleaned)
