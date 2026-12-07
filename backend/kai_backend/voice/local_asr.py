"""Optional local Whisper ASR via faster-whisper.

Local-first by design: when the optional `faster-whisper` package is installed,
KAI can transcribe fully offline on the CPU (int8) or an NVIDIA GPU (float16).
The provider is lazy: nothing is imported or downloaded until the first
transcription, and failures fall back to the existing STT chain.

Install with:  pip install -e ".[local-asr]"
"""

from __future__ import annotations

import importlib.util
import threading
from typing import Any

import numpy as np

SUPPORTED_MODEL_SIZES = ("tiny", "base", "small", "medium", "large-v3", "distil-large-v3")


def _resample_to_16k(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    if sample_rate == 16000 or samples.size == 0 or sample_rate <= 0:
        return samples.astype(np.float32, copy=False)
    dst_len = max(1, int(round(len(samples) * (16000.0 / float(sample_rate)))))
    x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    return np.interp(x_new, x_old, samples.astype(np.float32))


def normalize_whisper_language(language: str | None) -> str | None:
    """Map KAI's language modes to Whisper language codes ('auto' -> None)."""
    low = (language or "auto").strip().lower()
    if low in ("", "auto"):
        return None
    if low in ("gu_en", "gujlish"):
        return "gu"
    if low in ("hinglish",):
        return "hi"
    if low in ("en", "gu", "hi"):
        return low
    return None


class LocalWhisperASR:
    """Lazy, thread-safe faster-whisper wrapper with explicit failure reporting."""

    def __init__(
        self,
        model_size: str = "small",
        *,
        device: str = "auto",
        compute_type: str = "auto",
        download_root: str | None = None,
    ) -> None:
        self.model_size = model_size if model_size in SUPPORTED_MODEL_SIZES else "small"
        self.device = device
        self.compute_type = compute_type
        self.download_root = download_root
        self.last_error = ""
        self._model: Any = None
        self._model_lock = threading.Lock()
        self._active_device = ""

    @staticmethod
    def is_available() -> bool:
        try:
            return importlib.util.find_spec("faster_whisper") is not None
        except Exception:
            return False

    def _resolve_runtime(self) -> tuple[str, str]:
        device = self.device
        if device == "auto":
            try:
                import ctranslate2  # type: ignore

                device = "cuda" if int(ctranslate2.get_cuda_device_count()) > 0 else "cpu"
            except Exception:
                device = "cpu"
        compute_type = self.compute_type
        if compute_type == "auto":
            compute_type = "float16" if device == "cuda" else "int8"
        return device, compute_type

    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            from faster_whisper import WhisperModel  # type: ignore

            device, compute_type = self._resolve_runtime()
            self._active_device = device
            self._model = WhisperModel(
                self.model_size,
                device=device,
                compute_type=compute_type,
                download_root=self.download_root or None,
            )
            return self._model

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def unload(self) -> None:
        with self._model_lock:
            self._model = None
            self._active_device = ""

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
        *,
        language: str | None = None,
        initial_prompt: str = "",
    ) -> str:
        """Transcribe int16 PCM. Returns "" on any failure; see ``last_error``."""
        self.last_error = ""
        try:
            pcm = _resample_to_16k(np.asarray(audio).reshape(-1), sample_rate) / 32768.0
            model = self._ensure_model()
            segments, _info = model.transcribe(
                pcm,
                language=normalize_whisper_language(language),
                beam_size=1,
                vad_filter=True,
                without_timestamps=True,
                condition_on_previous_text=False,
                initial_prompt=(initial_prompt or None),
            )
            return " ".join(str(segment.text or "").strip() for segment in segments).strip()
        except Exception as exc:  # missing model files, CUDA OOM, corrupt audio...
            self.last_error = str(exc)[:300] or exc.__class__.__name__
            return ""

    def status(self) -> dict[str, Any]:
        return {
            "provider": "faster-whisper",
            "available": self.is_available(),
            "model": self.model_size,
            "loaded": self.loaded,
            "device": self._active_device or None,
            "last_error": self.last_error,
        }
