from __future__ import annotations

import asyncio
import collections
import ctypes
import importlib
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
import numpy as np

from ..config import get_app_data_dir, get_windows_package_family_name
from ..database import Database
from ..lexicon import TrilingualLexicon
from .transcript_repair import repair_transcript
from .utterance import dedupe_key, looks_incomplete
from .wake_word import WakeWordGate


class _LazySoundDevice:
    """Load sounddevice on first use.

    Importing sounddevice initializes PortAudio, which raises when no audio
    server is available (for example on headless Linux machines and CI
    runners). Deferring the import keeps the backend importable there.
    """

    _module: Any = None

    def __getattr__(self, name: str) -> Any:
        module = self._module
        if module is None:
            module = importlib.import_module("sounddevice")
            self._module = module
        return getattr(module, name)


sd = _LazySoundDevice()

_ORIG_HTTPX_CLIENT = httpx.AsyncClient

_ECHO_WORD_RE = re.compile(r"[\u0A80-\u0AFF]{2,}|[\u0900-\u097F]{2,}|[a-z0-9]{3,}")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_GUJARATI_RE = re.compile(r"[\u0A80-\u0AFF]")
_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u0370-\u03FF"  # Greek
    r"\u0400-\u04FF"  # Cyrillic
    r"\u0590-\u05FF"  # Hebrew
    r"\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"  # Arabic / Urdu / Persian
    r"\u0980-\u09FF"  # Bengali
    r"\u0A00-\u0A7F"  # Gurmukhi
    r"\u0B00-\u0B7F"  # Oriya
    r"\u0B80-\u0BFF"  # Tamil
    r"\u0C00-\u0C7F"  # Telugu
    r"\u0C80-\u0CFF"  # Kannada
    r"\u0D00-\u0D7F"  # Malayalam
    r"\u0D80-\u0DFF"  # Sinhala
    r"\u0E00-\u0E7F"  # Thai
    r"\u1100-\u11FF\uAC00-\uD7AF"  # Hangul
    r"\u3040-\u30FF\u4E00-\u9FFF]"  # Japanese Kana & CJK
)
_IMPOSSIBLE_BIGRAM_RE = re.compile(
    r"(?:(?<![fl])fh|qx|xq|qz|zq|zx|xz|jx|xj|jq|qj|vq|qv|vw|wv|fv|vf|"
    r"bx|xb|fx|xf|gx|xg|hx|kx|xk|wx|xw|zf|fz|zj|jz|zk|kz|zv|vz|zw|wz|"
    r"wq|qw|jf|fj|jg|gj|fq|qf|pq|qp|bq|qb|dq|qd|gq|qg|mq|qm|nq|qn|tq|qt|yq|qy)"
)
_KNOWN_TECH_AND_GUJLISH_WORDS = frozenset({
    "whatsapp", "discord", "telegram", "slack", "chatgpt", "antigravity",
    "youtube", "chrome", "firefox", "vscode", "github", "gitlab", "android",
    "windows", "powershell", "terminal", "notepad", "calculator", "explorer",
    "haxiontech", "needora", "dharm", "dharmo", "jarvis", "jarvus",
    "mummy", "mummi", "papa", "khol", "kholo", "kholi", "bandh", "mokal",
    "moklo", "mokli", "batav", "batavo", "shodh", "shodho", "kemcho",
    "namaste", "fastapi", "python", "typescript", "javascript", "screenshot",
    "clipboard", "microsoft", "workflow", "benchmark", "strength", "strengths",
})


def _resample_int16(samples: np.ndarray, src_rate: int, dst_rate: int = 16000) -> np.ndarray:
    if src_rate == dst_rate or samples.size == 0 or src_rate <= 0:
        return samples.astype(np.int16, copy=False)
    dst_len = max(1, int(round(len(samples) * (float(dst_rate) / float(src_rate)))))
    x_old = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=dst_len, endpoint=False)
    interp = np.interp(x_new, x_old, samples.astype(np.float32))
    return np.clip(np.round(interp), -32767, 32767).astype(np.int16)


def _condition_audio_for_stt(samples: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """Remove DC offset, strip sub-85Hz rumble, and normalize quiet speech without boosting dead silence."""
    if samples.size == 0:
        return samples.astype(np.int16, copy=False)
    x = samples.astype(np.float32).reshape(-1)
    x = x - float(np.mean(x))
    win = max(16, int(sample_rate * 0.012))
    if len(x) > win * 2:
        kernel = np.ones(win, dtype=np.float32) / float(win)
        x = x - np.convolve(x, kernel, mode="same")
    peak = float(np.max(np.abs(x)))
    if 180.0 <= peak < 21000.0:
        gain = min(14.0, 21000.0 / peak)
        x = x * gain
    return np.clip(np.round(x), -32767, 32767).astype(np.int16)


def _resolve_input_stream_params(device: int | None, target_rate: int = 16000) -> tuple[int, int]:
    try:
        sd.check_input_settings(device=device, samplerate=target_rate, channels=1)
        return target_rate, max(320, int(round(target_rate * 0.03)))
    except Exception:
        pass
    try:
        info = sd.query_devices(device, "input") if device is not None else sd.query_devices(kind="input")
        native_rate = int(round(float(info.get("default_samplerate") or 44100.0)))
        sd.check_input_settings(device=device, samplerate=native_rate, channels=1)
        return native_rate, max(480, int(round(native_rate * 0.03)))
    except Exception:
        return target_rate, max(320, int(round(target_rate * 0.03)))


def _pcm_to_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    clean = _condition_audio_for_stt(samples, sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(clean.tobytes())
    return buf.getvalue()


def _read_wav_float32(wav_path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    if ch > 1:
        arr = arr.reshape(-1, ch)
    return arr, sr


class VoiceEngine:
    """Real-time Voice Engine: instant duplex Live Voice, opt-in Hey KAI wake-word, and pipelined streaming TTS."""

    SAMPLE_RATE = 16000
    BLOCK_SIZE = 480  # 30ms low-latency frame
    MIC_RETRY_BASE_SECONDS = 0.6
    MIC_RETRY_MAX_SECONDS = 5.0

    def __init__(
        self,
        *,
        db: Database,
        broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
        on_command: Callable[[str, bool], Awaitable[None]],
        on_barge_in: Callable[[], Awaitable[None]] | None = None,
        has_pending_confirmation: Callable[[], bool] | None = None,
    ) -> None:
        self.db = db
        self.lexicon = TrilingualLexicon(db.data_dir)
        self.broadcast = broadcaster
        self.on_command = on_command
        self.on_barge_in = on_barge_in
        self.has_pending_confirmation = has_pending_confirmation
        self._loop: asyncio.AbstractEventLoop | None = None

        self._stream_thread: threading.Thread | None = None
        self._running = False
        self._live_voice = False
        self._ptt_active = False
        self._ptt_frames: list[np.ndarray] = []
        self._mic_active = False
        self._follow_up_until = 0.0

        # Utterance continuation: when an endpoint lands mid-clause, the audio is
        # held briefly so resumed speech is merged into one complete utterance
        # instead of executing a partial command.
        self._continuation: dict[str, Any] | None = None
        self._continuation_seq = 0
        self._continuation_lock = threading.Lock()
        self._recent_finals: collections.deque[tuple[str, float]] = collections.deque(maxlen=16)
        self._partial_inflight = False
        self._last_partial_at = 0.0

        # Pipelined TTS state
        self._is_speaking = False
        self._tts_ended_at = 0.0
        self._speech_epoch = 0
        self._speech_lock = threading.Lock()
        self._tts_text_q: queue.Queue[tuple[int, str, str]] = queue.Queue()
        self._tts_audio_q: queue.Queue[tuple[int, Path, bool]] = queue.Queue()
        self._mci_alias: str | None = None
        self._tts_workers_started = False
        self._recent_tts: collections.deque[tuple[float, str]] = collections.deque(maxlen=12)

        settings = self.db.get_settings()
        self.gate = WakeWordGate(
            wake_phrase=settings.voice.wake_word_phrase,
            sensitivity=settings.voice.wake_word_sensitivity,
        )
        self._vosk_model: Any = None
        self._local_asr: Any = None
        self._last_local_asr_error = ""
        self._stt_client: httpx.AsyncClient | None = None
        self._stt_loop_id: int | None = None
        self._stt_lock: asyncio.Lock | None = None
        self._stt_lock_loop_id: int | None = None
        self._load_optional_vosk()
        self._start_tts_workers()

    async def _post_stt(self, url: str, *, headers: dict[str, str], files: dict[str, Any], data: dict[str, Any]) -> httpx.Response:
        if httpx.AsyncClient is not _ORIG_HTTPX_CLIENT:
            async with httpx.AsyncClient(timeout=12.0) as client:
                return await client.post(url, headers=headers, files=files, data=data)
        cur_loop_id = id(asyncio.get_running_loop())
        if self._stt_client is None or self._stt_client.is_closed or self._stt_loop_id != cur_loop_id:
            self._stt_client = httpx.AsyncClient(timeout=12.0)
            self._stt_loop_id = cur_loop_id
        return await self._stt_client.post(url, headers=headers, files=files, data=data)

    def _load_optional_vosk(self) -> None:
        model_dir = get_app_data_dir() / "models" / "vosk-model-small-en-us-0.15"
        if not model_dir.exists():
            return
        try:
            import vosk  # type: ignore

            vosk.SetLogLevel(-1)
            self._vosk_model = vosk.Model(str(model_dir))
        except Exception:
            self._vosk_model = None

    def _start_tts_workers(self) -> None:
        if self._tts_workers_started:
            return
        self._tts_workers_started = True
        threading.Thread(target=self._tts_synth_loop, daemon=True, name="kai-tts-synth").start()
        threading.Thread(target=self._tts_play_loop, daemon=True, name="kai-tts-play").start()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @staticmethod
    def _local_asr_available() -> bool:
        try:
            from .local_asr import LocalWhisperASR

            return LocalWhisperASR.is_available()
        except Exception:
            return False

    def _get_local_asr(self) -> Any:
        """Lazily create the offline provider only when the package is installed."""
        if self._local_asr is not None:
            return self._local_asr
        from .local_asr import LocalWhisperASR

        if not LocalWhisperASR.is_available():
            return None
        settings = self.db.get_settings().voice
        self._local_asr = LocalWhisperASR(getattr(settings, "local_stt_model", "small"))
        return self._local_asr

    def get_status(self) -> dict[str, Any]:
        s = self.db.get_settings().voice
        return {
            "background_listening": s.background_listening,
            "auto_start_wake_word": s.auto_start_wake_word,
            "live_voice": self._live_voice,
            "mic_active": self._mic_active,
            "is_awake": self.gate.is_awake or self._live_voice,
            "is_speaking": self._is_speaking,
            "ptt_active": self._ptt_active,
            "tts_muted": s.tts_muted,
            "speak_text_replies": s.speak_text_replies,
            "summarize_long_speech": s.summarize_long_speech,
            "tts_voice": s.tts_voice,
            "gujarati_tts_voice": s.gujarati_tts_voice,
            "tts_speed": s.tts_speed,
            "stt_language": s.stt_language,
            "stt_engine": s.stt_engine,
            "local_stt_model": s.local_stt_model,
            "local_stt_available": self._local_asr_available(),
            "local_stt_loaded": bool(self._local_asr is not None and getattr(self._local_asr, "loaded", False)),
            "wake_word_enabled": s.wake_word_enabled,
            "wake_word_sensitivity": s.wake_word_sensitivity,
            "vosk_available": self._vosk_model is not None,
        }

    def list_input_devices(self) -> list[dict[str, Any]]:
        try:
            # Refresh PortAudio device table when idle so hot-plugged microphones appear
            if not self._running and not self._ptt_active:
                try:
                    term = getattr(sd, "_terminate", None)
                    init = getattr(sd, "_initialize", None)
                    if callable(term) and callable(init):
                        term()
                        init()
                except Exception:
                    pass
            devices = sd.query_devices()
            result = []
            for idx, dev in enumerate(devices):
                if int(dev.get("max_input_channels", 0)) <= 0:
                    continue
                raw_name = str(dev.get("name") or f"Input {idx}").strip()
                try:
                    api_name = str(sd.query_hostapis(int(dev.get("hostapi", 0))).get("name") or "").strip()
                except Exception:
                    api_name = ""
                if "WDM-KS" in api_name:
                    continue
                label = f"{raw_name} ({api_name})" if api_name else raw_name
                result.append({"index": idx, "name": label})
            return result
        except Exception:
            return []

    def list_voices(self) -> list[dict[str, str]]:
        voices: list[dict[str, str]] = [
            {"id": "en-US-AriaNeural", "label": "Aria (Natural Female, US)", "engine": "edge"},
            {"id": "en-GB-RyanNeural", "label": "Ryan / JARVIS Style (Natural Male, UK)", "engine": "edge"},
            {"id": "en-US-GuyNeural", "label": "Guy (Natural Male, US)", "engine": "edge"},
            {"id": "en-US-JennyNeural", "label": "Jenny (Warm Conversational, US)", "engine": "edge"},
            {"id": "en-GB-SoniaNeural", "label": "Sonia (Natural Female, UK)", "engine": "edge"},
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Natural Female, India)", "engine": "edge"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Natural Male, India)", "engine": "edge"},
            {"id": "gu-IN-DhwaniNeural", "label": "Dhwani (Gujarati Natural Female)", "engine": "edge"},
            {"id": "gu-IN-NiranjanNeural", "label": "Niranjan (Gujarati Natural Male)", "engine": "edge"},
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Hindi Natural Female)", "engine": "edge"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Hindi Natural Male)", "engine": "edge"},
        ]
        com_ok = self._com_init()
        try:
            import pyttsx3  # type: ignore

            eng = pyttsx3.init()
            for v in eng.getProperty("voices") or []:
                voices.append({"id": str(v.id), "label": f"{v.name} (Instant Offline Voice)", "engine": "sapi"})
            eng.stop()
        except Exception:
            pass
        finally:
            self._com_uninit(com_ok)
        return voices

    @staticmethod
    def _com_init() -> bool:
        if sys.platform != "win32":
            return False
        try:
            import pythoncom  # type: ignore

            pythoncom.CoInitialize()
            return True
        except Exception:
            return False

    @staticmethod
    def _com_uninit(initialized: bool) -> None:
        if not initialized or sys.platform != "win32":
            return
        try:
            import pythoncom  # type: ignore

            pythoncom.CoUninitialize()
        except Exception:
            pass

    @staticmethod
    def _windows_mic_consent() -> tuple[str, str | None]:
        """Inspect Windows CapabilityAccessManager microphone permission (packaged MSIX or desktop)."""
        if sys.platform != "win32":
            return "unknown", None
        try:
            import winreg

            pfn = get_windows_package_family_name()
            app_scope_subkey = (
                rf"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\{pfn}"
                if pfn
                else r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged"
            )
            app_scope_msg = (
                "Microphone access is turned off for KAI Desktop in Windows Privacy settings."
                if pfn
                else "Windows desktop apps are blocked from accessing your microphone."
            )
            checks = [
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
                    "Windows system microphone access is turned off in Settings.",
                ),
                (
                    winreg.HKEY_CURRENT_USER,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
                    "Windows Microphone access is disabled for your account.",
                ),
                (
                    winreg.HKEY_CURRENT_USER,
                    app_scope_subkey,
                    app_scope_msg,
                ),
            ]
            saw_allow = False
            for hive, subkey, msg in checks:
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, "Value")
                        low = str(val or "").strip().lower()
                        if low == "deny":
                            return "denied", msg
                        if low == "allow":
                            saw_allow = True
                except OSError:
                    continue
            return ("granted" if saw_allow else "unknown"), None
        except Exception:
            return "unknown", None

    def check_audio_permissions(self, *, probe_stream: bool = False) -> dict[str, Any]:
        """Return real microphone & speaker device/permission status for UI prompts."""
        mic_perm, perm_reason = self._windows_mic_consent()
        input_devs: list[dict[str, Any]] = []
        output_devs: list[dict[str, Any]] = []
        default_in_name: str | None = None
        default_out_name: str | None = None
        mic_err: str | None = perm_reason
        speaker_err: str | None = None

        try:
            all_devs = sd.query_devices()
            for idx, dev in enumerate(all_devs):
                raw_name = str(dev.get("name") or f"Device {idx}").strip()
                if int(dev.get("max_input_channels", 0)) > 0:
                    input_devs.append({"index": idx, "name": raw_name})
                if int(dev.get("max_output_channels", 0)) > 0:
                    output_devs.append({"index": idx, "name": raw_name})
            try:
                din = sd.query_devices(kind="input")
                default_in_name = str(din.get("name") or "").strip() or None
            except Exception:
                pass
            try:
                dout = sd.query_devices(kind="output")
                default_out_name = str(dout.get("name") or "").strip() or None
            except Exception:
                pass
        except Exception as exc:
            mic_err = mic_err or f"Audio device query failed: {exc}"
            speaker_err = f"Speaker device query failed: {exc}"

        mic_available = len(input_devs) > 0 and mic_perm != "denied"
        speaker_available = len(output_devs) > 0

        if not input_devs and not mic_err:
            mic_err = "No microphone input device was detected on this PC."
        if not output_devs and not speaker_err:
            speaker_err = "No speaker or audio output device was detected on this PC."

        if probe_stream and mic_available:
            configured_dev = self.db.get_settings().voice.input_device
            if configured_dev is not None and not any(d["index"] == configured_dev for d in input_devs):
                configured_dev = None
            try:
                sr, bs = _resolve_input_stream_params(configured_dev, self.SAMPLE_RATE)
                with sd.InputStream(samplerate=sr, channels=1, dtype="int16", blocksize=bs, device=configured_dev):
                    pass
                mic_perm = "granted"
            except Exception as exc:
                err_s = str(exc)
                low_e = err_s.lower()
                if any(tok in low_e for tok in ("permission", "denied", "access", "-9999", "unanticipated host error")):
                    mic_perm = "denied"
                    mic_err = f"Microphone access was blocked by the OS or another app ({err_s})."
                else:
                    mic_err = f"Could not open microphone ({err_s})."
                mic_available = False

        if probe_stream and speaker_available:
            try:
                sd.check_output_settings(channels=1)
            except Exception as exc:
                speaker_err = f"Speaker output unavailable ({exc})."
                speaker_available = False

        tts_available = False
        try:
            import edge_tts  # type: ignore  # noqa: F401
            tts_available = True
        except Exception:
            pass
        if not tts_available:
            try:
                import pyttsx3  # type: ignore  # noqa: F401
                tts_available = True
            except Exception:
                pass

        reason = mic_err or speaker_err
        needs_attention = (mic_perm == "denied") or (not mic_available) or (not speaker_available)
        return {
            "ok": not needs_attention,
            "os": sys.platform,
            "mic_permission": mic_perm,
            "mic_available": mic_available,
            "mic_device_count": len(input_devs),
            "mic_default_device": default_in_name,
            "mic_error": mic_err,
            "speaker_available": speaker_available,
            "speaker_device_count": len(output_devs),
            "speaker_default_device": default_out_name,
            "speaker_error": speaker_err,
            "tts_available": tts_available,
            "needs_attention": needs_attention,
            "reason": reason,
        }

    def test_microphone(self, seconds: float = 0.65) -> dict[str, Any]:
        """Record a brief audio sample to verify microphone permission and live input signal."""
        health = self.check_audio_permissions(probe_stream=True)
        if not health["mic_available"]:
            return {"ok": False, "permission_required": health["mic_permission"] == "denied", **health}
        dev = self.db.get_settings().voice.input_device
        if dev is not None and not any(d["index"] == dev for d in self.list_input_devices()):
            dev = None
        try:
            sr, bs = _resolve_input_stream_params(dev, self.SAMPLE_RATE)
            chunks: list[np.ndarray] = []
            frames = max(4, int(round((seconds * sr) / max(1, bs))))
            with sd.InputStream(samplerate=sr, channels=1, dtype="int16", blocksize=bs, device=dev) as stream:
                for _ in range(frames):
                    data, _ = stream.read(bs)
                    chunks.append(data.reshape(-1).copy())
            samples = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.int16)
            centered = samples.astype(np.float32) - float(np.mean(samples))
            rms = float(np.sqrt(np.mean(centered ** 2))) / 32768.0
            return {
                "ok": True,
                "permission_required": False,
                "level": round(min(1.0, rms * 8.0), 4),
                "sample_rate": sr,
                **health,
            }
        except Exception as exc:
            err_s = str(exc)
            perm = "denied" if any(t in err_s.lower() for t in ("permission", "denied", "access", "-9999")) else health["mic_permission"]
            return {
                "ok": False,
                "permission_required": perm == "denied",
                "mic_permission": perm,
                "mic_available": False,
                "mic_error": f"Microphone test failed: {err_s}",
                "reason": f"Microphone test failed: {err_s}",
            }

    async def apply_settings(self) -> None:
        voice_cfg = self.db.get_settings().voice
        self.gate.wake_phrase = voice_cfg.wake_word_phrase
        self.gate.sensitivity = voice_cfg.wake_word_sensitivity
        if voice_cfg.background_listening and not self._running:
            await self.start_background_listening()
        elif not voice_cfg.background_listening and not self._live_voice and self._running and not self._ptt_active:
            await self.stop_background_listening()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})

    def _ensure_capture_thread(self) -> None:
        if self._running and self._stream_thread and self._stream_thread.is_alive():
            return
        self._running = True
        self._stream_thread = threading.Thread(target=self._audio_capture_loop, daemon=True, name="kai-voice-capture")
        self._stream_thread.start()

    async def _guard_microphone_ready(self) -> dict[str, Any] | None:
        """Check microphone permission/device before opening capture; broadcast prompt if blocked."""
        health = self.check_audio_permissions(probe_stream=False)
        if health["mic_permission"] == "denied":
            msg = health.get("mic_error") or "Microphone permission is required."
            await self.broadcast({"type": "permission_required", "kind": "microphone", "reason": msg, "health": health})
            await self.broadcast({"type": "companion_status", "state": "error", "message": "Mic permission needed"})
            return {"ok": False, "permission_required": True, "kind": "microphone", "error": msg, "health": health, **self.get_status()}
        if health["mic_device_count"] == 0:
            msg = health.get("mic_error") or "No microphone was detected on this device."
            await self.broadcast({"type": "permission_required", "kind": "microphone", "reason": msg, "health": health})
            await self.broadcast({"type": "companion_status", "state": "error", "message": "No mic detected"})
            return {"ok": False, "permission_required": True, "kind": "microphone", "error": msg, "health": health, **self.get_status()}
        return None

    async def start_live_voice(self) -> dict[str, Any]:
        """Start instant continuous real-time duplex voice chat (user-initiated)."""
        blocked = await self._guard_microphone_ready()
        if blocked is not None:
            return blocked
        self.stop_speaking()
        self._live_voice = True
        self._ensure_capture_thread()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "listening", "message": "Live voice active — speak anytime!"})
        return {"ok": True, **self.get_status()}

    async def stop_live_voice(self) -> dict[str, Any]:
        self._live_voice = False
        self.stop_speaking()
        if not self.db.get_settings().voice.background_listening:
            self._running = False
            self._mic_active = False
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Live voice ended."})
        return self.get_status()

    async def toggle_live_voice(self) -> dict[str, Any]:
        if self._live_voice:
            return await self.stop_live_voice()
        return await self.start_live_voice()

    async def start_background_listening(self) -> dict[str, Any]:
        """Only starts when user explicitly turns on background listening."""
        blocked = await self._guard_microphone_ready()
        if blocked is not None:
            return blocked
        settings = self.db.get_settings()
        if not settings.voice.background_listening:
            settings.voice.background_listening = True
            self.db.save_settings(settings)
            await self.broadcast(
                {
                    "type": "settings_updated",
                    "settings": settings.model_dump(),
                    "configured_providers": self.db.list_configured_providers(),
                }
            )
        self._ensure_capture_thread()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return {"ok": True, **self.get_status()}

    async def stop_background_listening(self, *, persist: bool = True) -> dict[str, Any]:
        self.gate.is_awake = False
        self._follow_up_until = 0.0
        if not self._live_voice:
            self._running = False
            self._mic_active = False
        if persist:
            settings = self.db.get_settings()
            if settings.voice.background_listening:
                settings.voice.background_listening = False
                self.db.save_settings(settings)
                await self.broadcast(
                    {
                        "type": "settings_updated",
                        "settings": settings.model_dump(),
                        "configured_providers": self.db.list_configured_providers(),
                    }
                )
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Listening paused."})
        return self.get_status()

    async def start_push_to_talk(self) -> dict[str, Any]:
        blocked = await self._guard_microphone_ready()
        if blocked is not None:
            return blocked
        self._ptt_frames = []
        self._ptt_active = True
        self.stop_speaking()
        await self.broadcast({"type": "companion_status", "state": "listening", "message": "I'm listening..."})
        if not self._running:
            threading.Thread(target=self._ptt_capture_loop, daemon=True, name="kai-ptt-listener").start()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return {"ok": True, **self.get_status()}

    async def stop_push_to_talk(self) -> dict[str, Any]:
        self._ptt_active = False
        await asyncio.sleep(0.09)
        frames = list(self._ptt_frames)
        self._ptt_frames.clear()
        if not frames:
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Didn't catch any audio."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
            return {"ok": False, "transcript": ""}

        audio = np.concatenate(frames)
        await self.broadcast({"type": "companion_status", "state": "thinking", "message": "Listening -> thinking..."})
        transcript = await self.transcribe_audio(audio)
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        if transcript.strip():
            await self.broadcast({"type": "voice_transcript", "text": transcript.strip()})
            await self.on_command(transcript.strip(), True)
            return {"ok": True, "transcript": transcript.strip()}
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Didn't hear speech clearly."})
        return {"ok": False, "transcript": ""}

    def _emit_sync(self, payload: dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)

    def _resolve_valid_input_device(self) -> int | None:
        device = self.db.get_settings().voice.input_device
        if device is None:
            return None
        try:
            devs = sd.query_devices()
            if 0 <= int(device) < len(devs) and int(devs[int(device)].get("max_input_channels", 0)) > 0:
                return int(device)
        except Exception:
            pass
        return None

    def _ptt_capture_loop(self) -> None:
        device = self._resolve_valid_input_device()
        stream_rate, block_size = _resolve_input_stream_params(device, self.SAMPLE_RATE)
        try:
            with sd.InputStream(samplerate=stream_rate, channels=1, dtype="int16", blocksize=block_size, device=device) as stream:
                self._mic_active = True
                while self._ptt_active:
                    data, _ = stream.read(block_size)
                    raw_chunk = data.reshape(-1)
                    chunk = _resample_int16(raw_chunk, stream_rate, self.SAMPLE_RATE).copy()
                    self._ptt_frames.append(chunk)
                    centered = chunk.astype(np.float32) - float(np.mean(chunk))
                    rms = float(np.sqrt(np.mean(centered ** 2))) / 32768.0
                    self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 8.0)})
        except Exception as exc:
            err_s = str(exc)
            self._emit_sync({"type": "voice_error", "error": f"Microphone unavailable: {err_s}"})
            if any(tok in err_s.lower() for tok in ("permission", "denied", "access", "-9999", "no default input", "invalid device")):
                self._emit_sync({
                    "type": "permission_required",
                    "kind": "microphone",
                    "reason": f"Microphone unavailable or blocked: {err_s}",
                    "health": self.check_audio_permissions(probe_stream=False),
                })
        finally:
            self._mic_active = False

    def _audio_capture_loop(self) -> None:
        """Supervisor: keeps the microphone alive across device interruptions."""
        attempt = 0
        while self._running:
            started = time.monotonic()
            try:
                self._audio_capture_session()
                return
            except Exception as exc:
                self._mic_active = False
                attempt = 0 if (time.monotonic() - started) > 10.0 else attempt + 1
                delay = min(self.MIC_RETRY_MAX_SECONDS, self.MIC_RETRY_BASE_SECONDS * attempt)
                self._emit_sync(
                    {
                        "type": "voice_error",
                        "error": f"Microphone interrupted ({exc}). Reconnecting in {delay:.1f}s...",
                    }
                )
                deadline = time.monotonic() + delay
                while self._running and time.monotonic() < deadline:
                    time.sleep(0.05)
                if self._running:
                    self._emit_sync(
                        {"type": "companion_status", "state": "listening", "message": "Microphone reconnected."}
                    )

    def _audio_capture_session(self) -> None:
        device = self._resolve_valid_input_device()
        stream_rate, block_size = _resolve_input_stream_params(device, self.SAMPLE_RATE)
        pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=12)  # ~360ms pre-roll protects soft starts
        speech_buffer: list[np.ndarray] = []
        in_speech = False
        speech_hits = 0
        silence_blocks = 0
        barge_hits = 0
        noise_floor = 0.008
        peak_rms = 0.0
        speech_samples = 0
        last_level_emit = 0.0

        try:
            with sd.InputStream(samplerate=stream_rate, channels=1, dtype="int16", blocksize=block_size, device=device) as stream:
                self._mic_active = True
                self._emit_sync({"type": "voice_status", "status": self.get_status()})
                while self._running:
                    data, _ = stream.read(block_size)
                    raw_chunk = data.reshape(-1)
                    chunk = _resample_int16(raw_chunk, stream_rate, self.SAMPLE_RATE).copy()

                    if self._ptt_active:
                        self._ptt_frames.append(chunk)
                        centered_ptt = chunk.astype(np.float32) - float(np.mean(chunk))
                        rms_ptt = float(np.sqrt(np.mean(centered_ptt ** 2))) / 32768.0
                        now_ptt = time.monotonic()
                        if now_ptt - last_level_emit > 0.07:
                            self._emit_sync({"type": "mic_level", "level": min(1.0, rms_ptt * 8.0)})
                            last_level_emit = now_ptt
                        continue

                    centered = chunk.astype(np.float32) - float(np.mean(chunk))
                    rms = float(np.sqrt(np.mean(centered ** 2))) / 32768.0
                    now = time.monotonic()
                    if now - last_level_emit > 0.07:
                        self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 8.0)})
                        last_level_emit = now

                    voice_cfg = self.db.get_settings().voice
                    sensitivity = voice_cfg.wake_word_sensitivity
                    sens_threshold = max(0.005, 0.026 - (sensitivity * 0.018))
                    threshold = max(sens_threshold, noise_floor * 2.4)

                    # Instant Barge-In while KAI is speaking + 500ms post-TTS speaker echo guard
                    if self._is_speaking or (now - self._tts_ended_at) < 0.50:
                        barge_threshold = max(0.065, threshold * 2.8)
                        allow_barge = self._live_voice or not voice_cfg.wake_word_enabled
                        if self._is_speaking and rms >= barge_threshold:
                            barge_hits += 1
                            pre_roll.append(chunk)
                            if barge_hits >= 5 and allow_barge:  # ~150ms sustained voice barge-in
                                self.stop_speaking()
                                if self._loop and self.on_barge_in:
                                    asyncio.run_coroutine_threadsafe(self.on_barge_in(), self._loop)
                                in_speech = True
                                silence_blocks = 0
                                peak_rms = rms
                                speech_buffer = list(pre_roll)
                                speech_samples = sum(len(c) for c in speech_buffer)
                                barge_hits = 0
                        else:
                            barge_hits = 0
                            pre_roll.clear()
                        continue

                    if not in_speech:
                        # Update adaptive ambient floor smoothly when quiet
                        noise_floor = 0.95 * noise_floor + 0.05 * min(rms, 0.025)
                        pre_roll.append(chunk)
                        if rms >= threshold:
                            speech_hits += 1
                            if speech_hits >= 3:  # ~90ms sustained speech onset rejects clicks/taps
                                in_speech = True
                                silence_blocks = 0
                                peak_rms = rms
                                speech_buffer = list(pre_roll)
                                # If the previous endpoint was mid-clause, merge the held
                                # audio so the resumed speech completes that utterance.
                                held = self._take_continuation_for_resume()
                                if held is not None:
                                    speech_buffer.insert(0, held)
                                speech_samples = sum(len(c) for c in speech_buffer)
                                speech_hits = 0
                        else:
                            speech_hits = 0
                    else:
                        speech_buffer.append(chunk)
                        speech_samples += len(chunk)
                        if rms > peak_rms:
                            peak_rms = rms
                        if rms >= threshold * 0.68:
                            silence_blocks = 0
                        else:
                            silence_blocks += 1

                        # Configurable, adaptive end-of-speech: brief starts get extra
                        # patience so multi-word phrases are not split; longer clauses
                        # use the configured tolerance directly.
                        block_ms = max(1.0, 1000.0 * len(chunk) / self.SAMPLE_RATE)
                        silence_ms = float(voice_cfg.silence_tolerance_ms)
                        if speech_samples <= int(self.SAMPLE_RATE * 1.35):
                            silence_ms *= 1.18
                        max_silence = max(6, int(round(silence_ms / block_ms)))

                        # Live partial transcription (display only) while speaking.
                        if (
                            voice_cfg.partial_transcripts
                            and speech_samples >= int(self.SAMPLE_RATE * 0.9)
                            and now - self._last_partial_at >= 1.9
                            and not self._partial_inflight
                        ):
                            self._last_partial_at = now
                            self._spawn_partial_transcribe(np.concatenate(speech_buffer))

                        max_samples = int(voice_cfg.max_utterance_seconds * self.SAMPLE_RATE)
                        if silence_blocks >= max_silence or speech_samples >= max_samples:
                            in_speech = False
                            captured = np.concatenate(speech_buffer)
                            speech_buffer.clear()
                            silence_blocks = 0
                            speech_samples = 0
                            too_weak_blip = len(captured) < int(self.SAMPLE_RATE * 0.48) and peak_rms < (threshold * 1.35)
                            peak_rms = 0.0
                            if len(captured) >= int(self.SAMPLE_RATE * 0.38) and not too_weak_blip:
                                self._process_utterance_sync(captured)
        finally:
            self._mic_active = False
            self._emit_sync({"type": "voice_status", "status": self.get_status()})

    async def _enqueue_utterance(self, audio: np.ndarray) -> None:
        cur_loop_id = id(asyncio.get_running_loop())
        if self._stt_lock is None or self._stt_lock_loop_id != cur_loop_id:
            self._stt_lock = asyncio.Lock()
            self._stt_lock_loop_id = cur_loop_id
        # Serialize only STT + wake-word decision so rapid spoken commands stay ordered
        # while the PortAudio read loop never stalls and commands execute concurrently.
        async with self._stt_lock:
            await self._handle_utterance(audio, non_blocking_command=True)

    def _process_utterance_sync(self, audio: np.ndarray) -> None:
        if not self._loop:
            return
        asyncio.run_coroutine_threadsafe(self._enqueue_utterance(audio), self._loop)

    def _dispatch_command(self, text: str, *, non_blocking: bool) -> Any:
        if non_blocking:
            return asyncio.create_task(self.on_command(text, True))
        return self.on_command(text, True)

    def _spawn_partial_transcribe(self, audio: np.ndarray) -> None:
        if not self._loop or self._partial_inflight:
            return
        asyncio.run_coroutine_threadsafe(self._emit_partial_transcript(audio), self._loop)

    async def _emit_partial_transcript(self, audio: np.ndarray) -> None:
        """Transcribe an in-progress utterance for display only; never executes it."""
        if self._partial_inflight:
            return
        self._partial_inflight = True
        try:
            text = (await self.transcribe_audio(audio)).strip()
            if text:
                await self.broadcast({"type": "voice_partial_transcript", "text": text, "final": False})
        except Exception:
            pass
        finally:
            self._partial_inflight = False

    def _set_continuation(self, text: str, audio: np.ndarray, hold_ms: int) -> int:
        with self._continuation_lock:
            self._continuation_seq += 1
            seq = self._continuation_seq
            self._continuation = {
                "text": text,
                "audio": audio,
                "deadline": time.monotonic() + max(0, hold_ms) / 1000.0,
                "seq": seq,
            }
            return seq

    def _take_continuation_for_resume(self) -> np.ndarray | None:
        """Hand the held audio back to the capture loop when speech resumes in time."""
        with self._continuation_lock:
            cont = self._continuation
            if cont is None or time.monotonic() >= cont["deadline"]:
                return None
            self._continuation = None
            self._continuation_seq += 1  # invalidate the pending timeout task
            return cont["audio"]

    async def _continuation_timeout(self, seq: int, non_blocking: bool) -> None:
        """Execute a held partial utterance once the continuation window expires."""
        with self._continuation_lock:
            cont = self._continuation
            if cont is None or cont["seq"] != seq:
                return
            wait = max(0.0, cont["deadline"] - time.monotonic())
        await asyncio.sleep(wait + 0.02)
        with self._continuation_lock:
            cont = self._continuation
            if cont is None or cont["seq"] != seq:
                return
            self._continuation = None
            self._continuation_seq += 1
            text = str(cont["text"])
        await self._execute_command(text, non_blocking=non_blocking)

    def _should_suppress_duplicate(self, command: str) -> bool:
        key = dedupe_key(command)
        if not key:
            return False
        now = time.monotonic()
        while self._recent_finals and now - self._recent_finals[0][1] > 2.5:
            self._recent_finals.popleft()
        if any(k == key for k, _ in self._recent_finals):
            return True
        self._recent_finals.append((key, now))
        return False

    async def _execute_command(self, command: str, *, non_blocking: bool) -> None:
        if self._should_suppress_duplicate(command):
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Duplicate utterance ignored."})
            return
        await self.broadcast({"type": "voice_transcript", "text": command, "final": True})
        await self.broadcast({"type": "companion_status", "state": "thinking", "message": command[:60]})
        if non_blocking:
            self._dispatch_command(command, non_blocking=True)
        else:
            await self.on_command(command, True)

    async def _execute_or_hold(self, command: str, audio: np.ndarray, *, non_blocking: bool) -> bool:
        """Execute now, or briefly hold a mid-clause transcript for continuation."""
        voice_cfg = self.db.get_settings().voice
        hold_ms = int(getattr(voice_cfg, "continuation_pause_ms", 0) or 0)
        budget = int(self.SAMPLE_RATE * float(getattr(voice_cfg, "max_utterance_seconds", 20.0) or 20.0))
        if hold_ms > 0 and len(audio) < budget and looks_incomplete(command):
            seq = self._set_continuation(command, audio, hold_ms)
            await self.broadcast({"type": "voice_partial_transcript", "text": command, "final": False, "incomplete": True})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": "Still listening..."})
            asyncio.create_task(self._continuation_timeout(seq, non_blocking))
            return True
        await self._execute_command(command, non_blocking=non_blocking)
        return False

    async def _handle_utterance(self, audio: np.ndarray, *, non_blocking_command: bool = False) -> None:
        if len(audio) >= int(self.SAMPLE_RATE * 0.5):
            await self.broadcast({"type": "companion_status", "state": "transcribing", "message": "Transcribing..."})
        transcript = await self.transcribe_audio(audio)
        text = transcript.strip()
        if not text:
            return
        # Ignore common Whisper silence/filler hallucinations on short bursts
        low_clean = re.sub(r"\s+", " ", text.lower()).strip(".!,? ")
        if low_clean in {
            "you", "thank you", "thanks", "bye", "mbc", "subtitles by",
            "in", "the", "a", "an", "um", "uh", "hmm", "hm", "oh", "ah", "so",
        } and len(audio) < self.SAMPLE_RATE * 1.1:
            return
        if low_clean in {
            "thank you for watching",
            "thanks for watching",
            "thank you very much",
            "thanks for listening",
            "please subscribe",
            "like and subscribe",
            "subtitles by the amara org community",
            "amara org",
        } and len(audio) < self.SAMPLE_RATE * 2.6:
            return
        if self._is_tts_self_echo(text):
            return

        voice_cfg = self.db.get_settings().voice
        self.gate.wake_phrase = voice_cfg.wake_word_phrase
        self.gate.sensitivity = voice_cfg.wake_word_sensitivity

        pending_conf = bool(self.has_pending_confirmation and self.has_pending_confirmation())
        confirm_only_words = {
            "yes", "yes sir", "yeah", "yep", "ok", "okay", "approve", "approved",
            "allow", "allow all", "approve all", "yes allow all", "do it all",
            "allow all sir", "confirm", "affirmative", "go ahead", "do it",
            "send it", "proceed", "no", "nope", "cancel", "deny", "abort", "reject",
        }
        in_wake_window = (
            self._live_voice
            or not voice_cfg.wake_word_enabled
            or time.monotonic() < self._follow_up_until
            or (pending_conf and low_clean in confirm_only_words)
        )
        if in_wake_window:
            low = text.lower().strip(".!? ")
            if low in ("stop", "stop kai", "stop talking", "cancel", "end voice chat") and not pending_conf:
                self.stop_speaking()
                if self.on_barge_in:
                    await self.on_barge_in()
                if low == "end voice chat":
                    await self.stop_live_voice()
                return
            held = await self._execute_or_hold(text, audio, non_blocking=non_blocking_command)
            if self._live_voice or not voice_cfg.wake_word_enabled:
                self._follow_up_until = time.monotonic() + 8.0
            elif held:
                # Keep the wake word window alive while a mid-clause utterance may resume.
                self._follow_up_until = time.monotonic() + (voice_cfg.continuation_pause_ms / 1000.0) + 1.0
            else:
                self._follow_up_until = 0.0
            return

        res = self.gate.accept(text)
        if res.kind == "wake_word":
            self._follow_up_until = time.monotonic() + 7.0
            await self.broadcast({"type": "wake_word_detected", "text": res.raw_text})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": "At your service..."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "sleep":
            self.stop_speaking()
            self._follow_up_until = 0.0
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Standing by."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "command":
            self._follow_up_until = 0.0
            await self.broadcast({"type": "companion_status", "state": "listening", "message": f"Heard: {res.command[:48]}"})
            held = await self._execute_or_hold(res.command, audio, non_blocking=non_blocking_command)
            if held:
                self._follow_up_until = time.monotonic() + (voice_cfg.continuation_pause_ms / 1000.0) + 1.0

    def _get_glossary_lists(self) -> tuple[list[str], list[str]]:
        projects: list[str] = []
        contacts: list[str] = []
        try:
            for p in self.db.list_projects()[:12]:
                pname = str(p.get("name") or "").strip()
                if pname and pname not in projects:
                    projects.append(pname)
            for m in self.db.list_memories()[:12]:
                mkey = str(m.get("key") or "").strip()
                mval = str(m.get("content") or "").strip()
                for cand in (mkey, mval):
                    low = cand.lower()
                    if not cand or len(cand) > 28 or any(s in low for s in ("key", "token", "secret", "password")):
                        continue
                    if cand not in contacts and cand not in projects:
                        contacts.append(cand)
        except Exception:
            pass
        return projects, contacts

    def _build_whisper_prompt(self, lang: str = "auto") -> str:
        projects, contacts = self._get_glossary_lists()
        lang_low = (lang or "auto").strip().lower()
        if lang_low == "gu":
            # Keep Whisper prompt pure Gujarati + English app names (avoid Devanagari script bleed during gu decoding)
            core = [
                "હે કાય", "કેમ છો", "વોટ્સએપ", "ક્રોમ", "ડિસ્કોર્ડ", "ચેટજીપીટી",
                "એન્ટિગ્રેવિટી", "વીએસ કોડ", "યુટ્યુબ", "મમ્મી", "પપ્પા", "ખોલો",
                "બંધ કરો", "મેસેજ મોકલો", "હાય", "હેલો", "સ્ક્રીનશોટ", "બેટરી ચેક કરો",
            ]
            prefix = "ગુજરાતી આદેશો: "
        elif lang_low == "gu_en":
            # Bilingual Gujarati + English/Gujlish prompt with ZERO Devanagari characters
            core = [
                "Hey KAI", "હે કાય", "કેમ છો", "WhatsApp", "વોટ્સએપ", "Chrome", "ક્રોમ",
                "Discord", "ChatGPT", "Antigravity", "VS Code", "YouTube", "Mom", "મમ્મી",
                "પપ્પા", "open", "ખોલો", "ખોલી દે", "બંધ કરો", "મોકલો", "ચેક કરો",
                "volume", "screenshot", "timer",
            ]
            prefix = "Gujarati & English commands: "
        elif lang_low == "hi":
            core = [
                "हे काई", "नमस्ते", "व्हाट्सएप", "क्रोम", "डिस्कॉर्ड", "चैटजीपीटी",
                "एंटीग्रैविटी", "वीएस कोड", "यूट्यूब", "मम्मी", "पापा", "खोलो",
                "बंद करो", "मेसेज भेजो", "हाय", "हेलो", "स्क्रीनशॉट", "बैटरी चेक करो",
            ]
            prefix = "हिंदी कमांड: "
        else:
            core = [
                "Hey KAI", "હે કાય", "हे काई", "Jarvis", "Discord", "WhatsApp",
                "ChatGPT", "Antigravity", "VS Code", "ખોલો", "મોકલો", "ચેક કરો", "खोलो", "भेजो",
            ]
            prefix = "Commands (EN/HI/GU): "
        vocab: list[str] = []
        strip_devanagari = lang_low in ("gu", "gu_en")
        for item in [*core, *projects[:8], *contacts[:8]]:
            if not item or item in vocab:
                continue
            if strip_devanagari and _DEVANAGARI_RE.search(item):
                continue
            vocab.append(item)
        return (prefix + ", ".join(vocab))[:320]

    @staticmethod
    def _extract_verified_whisper_text(payload: dict[str, Any], *, audio_samples: int, sample_rate: int = 16000) -> str:
        text = str(payload.get("text") or "").strip()
        if not text:
            return ""
        segments = payload.get("segments")
        if isinstance(segments, list) and segments:
            no_speech_vals = [float(seg.get("no_speech_prob", 0.0)) for seg in segments if isinstance(seg, dict)]
            logprob_vals = [float(seg.get("avg_logprob", -0.5)) for seg in segments if isinstance(seg, dict)]
            if no_speech_vals:
                min_no_speech = min(no_speech_vals)
                mean_no_speech = sum(no_speech_vals) / len(no_speech_vals)
                mean_logprob = (sum(logprob_vals) / len(logprob_vals)) if logprob_vals else -0.5
                if min_no_speech >= 0.72:
                    return ""
                if mean_no_speech >= 0.55 and mean_logprob <= -1.15:
                    return ""
                if mean_logprob <= -1.45 and audio_samples < int(sample_rate * 1.5):
                    return ""
        return text

    def _is_gibberish_ascii_word(self, token: str, known_words: set[str]) -> bool:
        low = token.lower()
        if len(low) < 4 or low in known_words:
            return False
        if self.lexicon.is_known_vocab(low, "en") > 0:
            return False
        if not re.search(r"[aeiouy]", low) and not (token.isupper() and len(token) <= 6):
            return True
        base = low[:-1] if (len(low) > 5 and low.endswith("s")) else low
        if re.search(r"[^aeiouy]{5,}", base):
            return True
        if re.search(r"(.)\1\1", low):
            return True
        if _IMPOSSIBLE_BIGRAM_RE.search(low):
            return True
        score = 0
        if "wu" in low:
            score += 1
        if "uw" in low:
            score += 1
        if re.search(r"(?<!l)fw|wf", low):
            score += 1
        if re.search(r"[aeiou]{4,}", low) and "queue" not in low:
            score += 1
        if re.search(r"q(?![u])", low[:-1]):
            score += 1
        if len(low) >= 8 and len(set(low)) <= 3:
            score += 2
        if len(low) >= 6:
            cons_ratio = sum(1 for ch in low if ch not in "aeiouy") / float(len(low))
            if cons_ratio >= 0.80:
                score += 1
            if cons_ratio >= 0.84:
                score += 1
        return score >= 2

    def _is_suspicious_stt_output(
        self,
        text: str,
        *,
        target_lang: str = "auto",
        payload: dict[str, Any] | None = None,
    ) -> bool:
        """Detect foreign-script drift, Devanagari bleed in Gujarati mode, low logprob, or consonant-soup gibberish."""
        clean = (text or "").strip()
        if not clean:
            return True
        lang = (target_lang or "auto").strip().lower()
        if _FOREIGN_SCRIPT_RE.search(clean):
            return True
        if lang in ("gu", "gu_en") and _DEVANAGARI_RE.search(clean):
            return True
        if lang == "hi" and _GUJARATI_RE.search(clean):
            return True

        words = clean.split()
        if len(words) >= 6:
            counts = collections.Counter(w.lower() for w in words)
            top_word, top_count = counts.most_common(1)[0]
            if len(top_word) <= 3 and (top_count / len(words)) >= 0.55:
                return True

        if isinstance(payload, dict):
            segments = payload.get("segments")
            if isinstance(segments, list) and segments:
                logprobs = [
                    float(seg["avg_logprob"])
                    for seg in segments
                    if isinstance(seg, dict) and seg.get("avg_logprob") is not None
                ]
                if logprobs and (sum(logprobs) / len(logprobs)) <= -1.10:
                    return True

        ascii_tokens = re.findall(r"[A-Za-z]+", clean)
        if ascii_tokens:
            projects, contacts = self._get_glossary_lists()
            known_words = set(_KNOWN_TECH_AND_GUJLISH_WORDS)
            for item in (*projects, *contacts):
                for part in re.findall(r"[A-Za-z]+", item):
                    known_words.add(part.lower())
            if any(self._is_gibberish_ascii_word(tok, known_words) for tok in ascii_tokens):
                return True
        return False

    async def _transcribe_google_sr(self, audio: np.ndarray, *, language: str = "gu-IN", timeout: float = 8.0) -> str:
        """Zero-key Google SpeechRecognition fallback/verification for Gujarati, Hindi, and Indian English."""
        if audio is None or getattr(audio, "size", 0) == 0:
            return ""
        conditioned = _condition_audio_for_stt(audio, self.SAMPLE_RATE)
        if conditioned.size == 0:
            return ""

        def _run_sr() -> str:
            try:
                import speech_recognition as sr  # type: ignore
            except ImportError:
                return ""
            try:
                recognizer = sr.Recognizer()
                try:
                    if getattr(recognizer, "operation_timeout", None) is None:
                        recognizer.operation_timeout = 6.0
                except Exception:
                    pass
                audio_data = sr.AudioData(conditioned.tobytes(), self.SAMPLE_RATE, 2)
                recognized = recognizer.recognize_google(audio_data, language=language)
                return str(recognized or "").strip()
            except (sr.UnknownValueError, sr.RequestError):
                return ""
            except Exception:
                return ""

        try:
            return await asyncio.wait_for(asyncio.to_thread(_run_sr), timeout=timeout)
        except (asyncio.TimeoutError, TimeoutError):
            return ""

    def _repair_output_text(self, text: str, *, target_lang: str = "auto") -> str:
        projects, contacts = self._get_glossary_lists()
        apps = ["Discord", "WhatsApp", "Telegram", "Slack", "Microsoft Teams", "ChatGPT", "Antigravity", "VS Code", "Android Studio", "File Explorer"]
        return repair_transcript(
            text,
            projects=projects,
            contacts_and_facts=[*contacts, *apps],
            known_word_freq=self.lexicon.is_known_vocab,
            target_lang=target_lang,
        )

    async def _call_whisper_models(
        self,
        url: str,
        *,
        api_key: str,
        wav_bytes: bytes,
        prompt: str,
        whisper_lang: str,
        models: tuple[str, ...],
        audio_samples: int,
    ) -> tuple[str, dict[str, Any] | None, str]:
        for model_name in models:
            try:
                data: dict[str, Any] = {
                    "model": model_name,
                    "prompt": prompt,
                    "temperature": "0",
                    "response_format": "verbose_json",
                }
                if whisper_lang:
                    data["language"] = whisper_lang
                resp = await self._post_stt(
                    url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                    data=data,
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    text = self._extract_verified_whisper_text(
                        payload,
                        audio_samples=audio_samples,
                        sample_rate=self.SAMPLE_RATE,
                    )
                    return text, payload, model_name
            except Exception:
                continue
        return "", None, ""

    async def transcribe_audio(self, audio: np.ndarray) -> str:
        voice_cfg = self.db.get_settings().voice
        mode = voice_cfg.stt_engine
        lang = str(getattr(voice_cfg, "stt_language", "auto") or "auto").strip().lower()

        # 1. Local Vosk if explicitly selected and installed
        if mode == "vosk" and self._vosk_model is not None:
            txt = await asyncio.to_thread(self._transcribe_vosk, audio)
            if txt and not self._is_suspicious_stt_output(txt, target_lang=lang):
                return self._repair_output_text(txt, target_lang=lang)

        groq_key = self.db.get_api_key("groq")
        openai_key = self.db.get_api_key("openai")
        wav_bytes: bytes | None = None
        devanagari_bleed_fallback = ""

        # Map 'gu_en' to ISO-639-1 'gu' for Whisper; omit 'language' for 'auto'
        whisper_lang = "gu" if lang == "gu_en" else ("" if lang == "auto" else lang)

        # 1b. Local-first offline Whisper when the optional faster-whisper extra is installed.
        # Failures fall through to the cloud/keyless/offline chain below.
        if mode in ("local", "auto"):
            local_asr = self._get_local_asr()
            if local_asr is not None:
                local_text = await asyncio.to_thread(
                    local_asr.transcribe,
                    audio,
                    self.SAMPLE_RATE,
                    language=lang,
                    initial_prompt=self._build_whisper_prompt(lang),
                )
                if local_text and not self._is_suspicious_stt_output(local_text, target_lang=lang):
                    return self._repair_output_text(local_text, target_lang=lang)
                err = str(getattr(local_asr, "last_error", "") or "")
                if err and err != self._last_local_asr_error:
                    self._last_local_asr_error = err
                    await self.broadcast({"type": "voice_error", "error": f"Local ASR unavailable, using fallback: {err[:160]}"})

        # 2. Groq Whisper (whisper-large-v3 first, turbo fallback on HTTP/network error)
        whisper_attempted = False
        initial_used_model = ""
        if mode in ("groq", "auto") and groq_key:
            whisper_attempted = True
            wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
            text, payload, used_model = await self._call_whisper_models(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                api_key=groq_key,
                wav_bytes=wav_bytes,
                prompt=self._build_whisper_prompt(lang),
                whisper_lang=whisper_lang,
                models=("whisper-large-v3", "whisper-large-v3-turbo"),
                audio_samples=len(audio),
            )
            initial_used_model = used_model
            if text and not self._is_suspicious_stt_output(text, target_lang=lang, payload=payload):
                return self._repair_output_text(text, target_lang=lang)
            if text and lang in ("gu", "gu_en") and _DEVANAGARI_RE.search(text) and not _FOREIGN_SCRIPT_RE.search(text):
                devanagari_bleed_fallback = text

        # 2b. OpenAI Whisper fallback when OpenAI key is configured and Groq wasn't used or failed
        if mode == "auto" and openai_key and not initial_used_model:
            whisper_attempted = True
            if wav_bytes is None:
                wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
            text, payload, used_model = await self._call_whisper_models(
                "https://api.openai.com/v1/audio/transcriptions",
                api_key=openai_key,
                wav_bytes=wav_bytes,
                prompt=self._build_whisper_prompt(lang),
                whisper_lang=whisper_lang,
                models=("whisper-1",),
                audio_samples=len(audio),
            )
            if text and not self._is_suspicious_stt_output(text, target_lang=lang, payload=payload):
                return self._repair_output_text(text, target_lang=lang)
            if text and lang in ("gu", "gu_en") and _DEVANAGARI_RE.search(text) and not _FOREIGN_SCRIPT_RE.search(text):
                devanagari_bleed_fallback = text

        # 2c. Automatic Gujarati Whisper retry when Whisper output was empty/suspicious for gu/gu_en/auto
        if whisper_attempted and lang in ("auto", "gu_en", "gu"):
            if wav_bytes is None:
                wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
            gu_prompt = self._build_whisper_prompt("gu")
            retry_target = "gu" if lang in ("gu", "gu_en") else lang
            if mode in ("groq", "auto") and groq_key:
                retry_models = (
                    ("whisper-large-v3-turbo",)
                    if (lang == "gu" and initial_used_model == "whisper-large-v3")
                    else ("whisper-large-v3", "whisper-large-v3-turbo")
                )
                r_text, r_payload, _ = await self._call_whisper_models(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    api_key=groq_key,
                    wav_bytes=wav_bytes,
                    prompt=gu_prompt,
                    whisper_lang="gu",
                    models=retry_models,
                    audio_samples=len(audio),
                )
                if r_text and not self._is_suspicious_stt_output(r_text, target_lang=retry_target, payload=r_payload):
                    return self._repair_output_text(r_text, target_lang=retry_target)
                if r_text and lang in ("gu", "gu_en") and _DEVANAGARI_RE.search(r_text) and not _FOREIGN_SCRIPT_RE.search(r_text):
                    devanagari_bleed_fallback = devanagari_bleed_fallback or r_text
            if mode == "auto" and openai_key:
                r_text, r_payload, _ = await self._call_whisper_models(
                    "https://api.openai.com/v1/audio/transcriptions",
                    api_key=openai_key,
                    wav_bytes=wav_bytes,
                    prompt=gu_prompt,
                    whisper_lang="gu",
                    models=("whisper-1",),
                    audio_samples=len(audio),
                )
                if r_text and not self._is_suspicious_stt_output(r_text, target_lang=retry_target, payload=r_payload):
                    return self._repair_output_text(r_text, target_lang=retry_target)
                if r_text and lang in ("gu", "gu_en") and _DEVANAGARI_RE.search(r_text) and not _FOREIGN_SCRIPT_RE.search(r_text):
                    devanagari_bleed_fallback = devanagari_bleed_fallback or r_text

        # 3. Google SpeechRecognition zero-key / fallback STT (gu-IN / hi-IN / en-IN)
        if mode in ("auto", "groq", "vosk"):
            if lang == "gu":
                sr_locales: tuple[str, ...] = ("gu-IN",)
            elif lang == "gu_en":
                sr_locales = ("gu-IN", "en-IN")
            elif lang == "hi":
                sr_locales = ("hi-IN",)
            elif lang == "en":
                sr_locales = ("en-IN",)
            else:
                sr_locales = ("gu-IN", "hi-IN", "en-IN")

            for locale in sr_locales:
                sr_txt = await self._transcribe_google_sr(audio, language=locale)
                if sr_txt and not self._is_suspicious_stt_output(sr_txt, target_lang=lang):
                    return self._repair_output_text(sr_txt, target_lang=lang)

        # 4. Local Vosk auto fallback
        if self._vosk_model is not None and mode != "vosk":
            txt = await asyncio.to_thread(self._transcribe_vosk, audio)
            if txt and not self._is_suspicious_stt_output(txt, target_lang=lang):
                return self._repair_output_text(txt, target_lang=lang)

        # 5. Windows System.Speech offline fallback
        sapi_txt = await asyncio.to_thread(self._transcribe_windows_sapi, audio)
        if sapi_txt and not self._is_suspicious_stt_output(sapi_txt, target_lang=lang):
            return self._repair_output_text(sapi_txt, target_lang=lang)

        # 6. Last-resort Devanagari-to-Gujarati bleed recovery when offline in Gujarati mode
        if devanagari_bleed_fallback:
            return self._repair_output_text(devanagari_bleed_fallback, target_lang=lang)
        return ""

    def _transcribe_vosk(self, audio: np.ndarray) -> str:
        if self._vosk_model is None:
            return ""
        try:
            import vosk  # type: ignore

            rec = vosk.KaldiRecognizer(self._vosk_model, self.SAMPLE_RATE)
            rec.AcceptWaveform(audio.astype(np.int16).tobytes())
            res = json.loads(rec.FinalResult())
            return str(res.get("text") or "").strip()
        except Exception:
            return ""

    def _transcribe_windows_sapi(self, audio: np.ndarray) -> str:
        wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tf.write(wav_bytes)
            wav_path = tf.name
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Speech; "
                "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
                "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
                f"$r.SetInputToWaveFile('{wav_path}'); "
                "$res = $r.Recognize(); "
                "if ($res) { Write-Output $res.Text }; "
                "$r.Dispose()"
            )
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return (proc.stdout or "").strip()
        except Exception:
            return ""
        finally:
            try:
                os.unlink(wav_path)
            except OSError:
                pass

    # --- Pipelined Sentence-Streaming TTS ---
    def begin_speech_turn(self) -> int:
        with self._speech_lock:
            self._speech_epoch += 1
            return self._speech_epoch

    def _is_tts_self_echo(self, transcript: str) -> bool:
        """Drop accidental mic captures of KAI's own recent TTS speaker playback."""
        words = set(_ECHO_WORD_RE.findall((transcript or "").lower()))
        if not words:
            return False
        now = time.monotonic()
        t_clean = re.sub(r"\s+", " ", (transcript or "").lower().strip())
        for ts, spoken in list(self._recent_tts):
            if (now - ts) > 5.0:
                continue
            if len(t_clean) >= 12 and t_clean in spoken:
                return True
            s_words = set(_ECHO_WORD_RE.findall(spoken))
            if not s_words:
                continue
            overlap = len(words & s_words) / max(1, len(words))
            if len(words) >= 3 and overlap >= 0.72:
                return True
        return False

    def enqueue_speech(self, text: str, epoch: int | None = None, *, lang_hint: str = "") -> None:
        cfg = self.db.get_settings().voice
        if not cfg.tts_enabled or cfg.tts_muted or not text.strip():
            return
        with self._speech_lock:
            target_epoch = self._speech_epoch if epoch is None else epoch
            if target_epoch != self._speech_epoch:
                return
        self._recent_tts.append((time.monotonic(), re.sub(r"\s+", " ", text.lower().strip())))
        self._tts_text_q.put((target_epoch, text.strip(), lang_hint))

    async def speak(self, text: str, *, lang_hint: str = "") -> None:
        cfg = self.db.get_settings().voice
        if not cfg.tts_enabled or cfg.tts_muted or not text.strip():
            return
        epoch = self.begin_speech_turn()
        self.enqueue_speech(text, epoch=epoch, lang_hint=lang_hint)

    def stop_speaking(self) -> None:
        with self._speech_lock:
            self._speech_epoch += 1
        # Drain queues immediately
        while not self._tts_text_q.empty():
            try:
                self._tts_text_q.get_nowait()
            except queue.Empty:
                break
        while not self._tts_audio_q.empty():
            try:
                _, path, _ = self._tts_audio_q.get_nowait()
                path.unlink(missing_ok=True)
            except queue.Empty:
                break
        self._is_speaking = False
        if os.name == "nt" and self._mci_alias:
            try:
                ctypes.windll.winmm.mciSendStringW(f"stop {self._mci_alias}", None, 0, None)
                ctypes.windll.winmm.mciSendStringW(f"close {self._mci_alias}", None, 0, None)
            except Exception:
                pass
            self._mci_alias = None
        try:
            sd.stop()
        except Exception:
            pass

    @staticmethod
    def _pick_voice_for_text(
        text: str,
        configured_voice: str,
        lang_hint: str = "",
        gujarati_voice: str = "gu-IN-DhwaniNeural",
    ) -> str:
        gu_voice = gujarati_voice if (gujarati_voice or "").startswith("gu-IN-") else "gu-IN-DhwaniNeural"
        if re.search(r"[\u0A80-\u0AFF]", text or ""):
            return configured_voice if configured_voice.startswith("gu-IN-") else gu_voice
        if re.search(r"[\u0900-\u097F]", text or ""):
            return configured_voice if configured_voice.startswith("hi-IN-") else "hi-IN-SwaraNeural"
        if (lang_hint or "").lower() in ("gu", "gujlish"):
            return configured_voice if configured_voice.startswith("gu-IN-") else gu_voice
        if (lang_hint or "").lower() in ("hi", "hinglish"):
            return configured_voice if configured_voice.startswith("hi-IN-") else "hi-IN-SwaraNeural"
        return configured_voice

    @staticmethod
    def _can_play_mp3() -> bool:
        if os.name == "nt":
            return True
        if sys.platform == "darwin":
            return shutil.which("afplay") is not None
        return any(shutil.which(p) for p in ("ffplay", "mpg123", "cvlc"))

    def _tts_synth_loop(self) -> None:
        com_ok = self._com_init()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            while True:
                epoch, text, lang_hint = self._tts_text_q.get()
                if epoch != self._speech_epoch:
                    continue
                cfg = self.db.get_settings().voice
                if not cfg.tts_enabled or cfg.tts_muted:
                    continue
                eff_hint = lang_hint or (cfg.stt_language if cfg.stt_language in ("gu", "gu_en") else "")
                if eff_hint == "gu_en":
                    eff_hint = "gu"
                selected_voice = self._pick_voice_for_text(
                    text,
                    cfg.tts_voice,
                    lang_hint=eff_hint,
                    gujarati_voice=getattr(cfg, "gujarati_tts_voice", "gu-IN-DhwaniNeural"),
                )
                out_path: Path | None = None
                is_wav = False
                try:
                    if cfg.tts_engine in ("auto", "edge") and selected_voice.endswith("Neural") and self._can_play_mp3():
                        out_path = loop.run_until_complete(
                            asyncio.wait_for(self._synth_edge_file(text, selected_voice, cfg.tts_speed), timeout=8.0)
                        )
                        is_wav = False
                    if out_path is None and epoch == self._speech_epoch:
                        out_path = self._synth_sapi_wav(text, selected_voice, cfg.tts_speed)
                        is_wav = True
                    if out_path and epoch == self._speech_epoch:
                        self._tts_audio_q.put((epoch, out_path, is_wav))
                    elif out_path:
                        out_path.unlink(missing_ok=True)
                except Exception:
                    if out_path:
                        out_path.unlink(missing_ok=True)
        finally:
            self._com_uninit(com_ok)

    def _tts_play_loop(self) -> None:
        while True:
            epoch, path, is_wav = self._tts_audio_q.get()
            try:
                if epoch != self._speech_epoch or not path.exists():
                    continue
                self._is_speaking = True
                self._emit_sync({"type": "voice_status", "status": self.get_status()})
                self._emit_sync({"type": "companion_status", "state": "speaking", "message": "Speaking..."})

                if is_wav:
                    self._play_wav_interruptible(path, epoch)
                else:
                    self._play_mp3_winmm(path, epoch)
            finally:
                path.unlink(missing_ok=True)
                if self._tts_audio_q.empty() and self._tts_text_q.empty():
                    self._is_speaking = False
                    self._tts_ended_at = time.monotonic()
                    if self._live_voice:
                        self._follow_up_until = time.monotonic() + 8.0
                    self._emit_sync({"type": "voice_status", "status": self.get_status()})
                    self._emit_sync(
                        {
                            "type": "companion_status",
                            "state": "listening" if self._live_voice else "idle",
                            "message": "Listening..." if self._live_voice else "Need help with anything else?",
                        }
                    )

    async def _synth_edge_file(self, text: str, voice: str, speed: float) -> Path | None:
        try:
            import edge_tts  # type: ignore

            rate_pct = int(round((speed - 1.0) * 100))
            rate_str = f"{rate_pct:+d}%"
            out_path = Path(tempfile.gettempdir()) / f"kai_tts_{uuid.uuid4().hex[:8]}.mp3"
            comm = edge_tts.Communicate(text, voice=voice, rate=rate_str)
            await comm.save(str(out_path))
            return out_path if out_path.exists() and out_path.stat().st_size > 0 else None
        except Exception:
            return None

    def _synth_sapi_wav(self, text: str, voice_id: str, speed: float) -> Path | None:
        try:
            import pyttsx3  # type: ignore

            out_path = Path(tempfile.gettempdir()) / f"kai_sapi_{uuid.uuid4().hex[:8]}.wav"
            eng = pyttsx3.init()
            eng.setProperty("rate", int(185 * speed))
            if voice_id and not voice_id.endswith("Neural"):
                try:
                    eng.setProperty("voice", voice_id)
                except Exception:
                    pass
            eng.save_to_file(text, str(out_path))
            eng.runAndWait()
            eng.stop()
            return out_path if out_path.exists() and out_path.stat().st_size > 0 else None
        except Exception:
            return None

    def _play_wav_interruptible(self, wav_path: Path, epoch: int) -> None:
        try:
            arr, sr = _read_wav_float32(wav_path)
            sd.play(arr, sr)
            while sd.get_stream().active:
                if epoch != self._speech_epoch:
                    sd.stop()
                    break
                time.sleep(0.04)
        except Exception:
            pass

    def _play_mp3_winmm(self, mp3_path: Path, epoch: int) -> None:
        if sys.platform == "darwin":
            afplay = shutil.which("afplay")
            if afplay:
                proc = subprocess.Popen([afplay, str(mp3_path)])
                while proc.poll() is None:
                    if epoch != self._speech_epoch:
                        proc.terminate()
                        break
                    time.sleep(0.04)
            return
        if os.name != "nt":
            for player in (
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(mp3_path)],
                ["mpg123", "-q", str(mp3_path)],
                ["cvlc", "--play-and-exit", "--intf", "dummy", str(mp3_path)],
            ):
                if shutil.which(player[0]):
                    proc = subprocess.Popen(player, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    while proc.poll() is None:
                        if epoch != self._speech_epoch:
                            proc.terminate()
                            break
                        time.sleep(0.04)
                    return
            return
        alias = f"kai_tts_{uuid.uuid4().hex[:6]}"
        self._mci_alias = alias
        winmm = ctypes.windll.winmm
        open_rc = winmm.mciSendStringW(f'open "{mp3_path}" type mpegvideo alias {alias}', None, 0, None)
        if open_rc != 0:
            self._mci_alias = None
            return
        play_rc = winmm.mciSendStringW(f"play {alias}", None, 0, None)
        if play_rc != 0:
            winmm.mciSendStringW(f"close {alias}", None, 0, None)
            self._mci_alias = None
            return
        buf = ctypes.create_unicode_buffer(64)
        while epoch == self._speech_epoch:
            winmm.mciSendStringW(f"status {alias} mode", buf, 64, None)
            if buf.value.strip().lower() != "playing":
                break
            time.sleep(0.04)
        winmm.mciSendStringW(f"stop {alias}", None, 0, None)
        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        if self._mci_alias == alias:
            self._mci_alias = None
