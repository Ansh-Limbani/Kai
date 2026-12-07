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
        "stop jarvis",
        "go to sleep",
        "stand down",
        "never mind",
        "nevermind",
        "રહેવા દે",
        "રેવા દે",
        "બંધ કર",
        "બસ કાઈ",
        "ચૂપ થા",
        "रुक जाओ",
        "बंद करो",
        "रहने दो",
        "rehne do",
        "bandh kar",
    }

    def __init__(self, wake_phrase: str = "hey kai", sensitivity: float = 0.65) -> None:
        self.wake_phrase = wake_phrase.strip().lower() or "hey kai"
        self.sensitivity = max(0.1, min(1.0, sensitivity))
        self.is_awake = False

    def _wake_variants(self) -> tuple[str, ...]:
        base = self.wake_phrase
        variants = [
            base,
            "hey jarvis",
            "ok jarvis",
            "okay jarvis",
            "hi jarvis",
            "jarvis",
            "jarvus",
        ]
        if base == "hey kai":
            variants.extend(
                [
                    "hey kay",
                    "hey ky",
                    "hey kye",
                    "hey k i",
                    "hey ki",
                    "hi kai",
                    "hello kai",
                    "yo kai",
                    "okay kai",
                    "ok kai",
                    "હે કાય",
                    "હે કાઈ",
                    "હાય કાય",
                    "હાય કાઈ",
                    "અરે કાઈ",
                    "અરે કાય",
                    "ઓકે કાઈ",
                    "ઓકે કાય",
                    "હેલો કાઈ",
                    "હેલો કાય",
                    "સાંભળ કાય",
                    "સાંભળ કાઈ",
                    "બોલ કાય",
                    "બોલ કાઈ",
                    "કાય સાંભળ",
                    "કાઈ સાંભળ",
                    "હે જાર્વિસ",
                    "અરે જાર્વિસ",
                    "हे काई",
                    "हे काय",
                    "हाय काई",
                    "अरे काई",
                    "ओके काई",
                    "हेलो काई",
                    "हे जार्विस",
                    "अरे जार्विस",
                    "are kai",
                    "sun kai",
                    "halo kai",
                    "sambhal kai",
                    "bol kai",
                ]
            )
            if self.sensitivity >= 0.85:
                variants.extend(["hey guy", "hey guys", "a kai", "hey sky", "hey kyle"])
        seen: list[str] = []
        for v in variants:
            if v and v not in seen:
                seen.append(v)
        return tuple(seen)

    def accept(self, transcript: str) -> WakeDetectionResult:
        raw_text = (transcript or "").strip()
        has_comma_after_kai = bool(
            re.match(r"^(?:um|uh|so|please|well|hey|yo|hello|hi)?[\s,]*(?:kai|jarvis|jarvus)[,:\s]+\S+", raw_text, re.IGNORECASE)
        )
        cleaned = re.sub(r"[,:;!?]+", " ", raw_text)
        cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
        if not cleaned:
            return WakeDetectionResult("ignored")

        cleaned = re.sub(r"^(?:um|uh|well|so|please)\s+", "", cleaned, flags=re.IGNORECASE).strip()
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

        if has_comma_after_kai and low.startswith("kai "):
            cmd = cleaned[4:].strip(" ,:-.")
            if cmd:
                self.is_awake = False
                return WakeDetectionResult("command", command=cmd, raw_text=cleaned)

        m_indic_comma = re.match(r"^(?:કાય|કાઈ|काई|काय)[,:\s]+(.+)$", raw_text.strip(), re.IGNORECASE)
        if m_indic_comma:
            self.is_awake = False
            return WakeDetectionResult("command", command=m_indic_comma.group(1).strip(), raw_text=cleaned)

        if self.is_awake:
            self.is_awake = False
            return WakeDetectionResult("command", command=cleaned, raw_text=cleaned)

        return WakeDetectionResult("ignored", raw_text=cleaned)
