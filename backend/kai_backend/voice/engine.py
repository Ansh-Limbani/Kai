from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
import numpy as np
import sounddevice as sd

from ..config import get_app_data_dir
from ..database import Database
from .wake_word import WakeWordGate


def _pcm_to_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.astype(np.int16).tobytes())
    return buf.getvalue()


class VoiceEngine:
    """Modular Voice Engine (opt-in microphone VAD/Wake-Word + STT + TTS with interrupt & mouth-sync)."""

    SAMPLE_RATE = 16000
    BLOCK_SIZE = 1600  # 100ms per block

    def __init__(
        self,
        *,
        db: Database,
        broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
        on_command: Callable[[str], Awaitable[None]],
    ) -> None:
        self.db = db
        self.broadcast = broadcaster
        self.on_command = on_command
        self._loop: asyncio.AbstractEventLoop | None = None

        self._stream: sd.InputStream | None = None
        self._capture_thread: threading.Thread | None = None
        self._running = False
        self._ptt_active = False
        self._ptt_frames: list[np.ndarray] = []
        self._mic_active = False
        self._is_speaking = False
        self._speak_cancel = threading.Event()
        self._speak_lock = threading.Lock()
        self._mci_alias: str | None = None

        settings = self.db.get_settings()
        self.gate = WakeWordGate(
            wake_phrase=settings.voice.wake_word_phrase,
            sensitivity=settings.voice.wake_word_sensitivity,
        )
        self._vosk_model: Any = None
        self._load_optional_vosk()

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

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def get_status(self) -> dict[str, Any]:
        s = self.db.get_settings().voice
        return {
            "background_listening": s.background_listening,
            "mic_active": self._mic_active,
            "is_awake": self.gate.is_awake,
            "is_speaking": self._is_speaking,
            "ptt_active": self._ptt_active,
            "tts_muted": s.tts_muted,
            "tts_voice": s.tts_voice,
            "tts_speed": s.tts_speed,
            "wake_word_enabled": s.wake_word_enabled,
            "wake_word_sensitivity": s.wake_word_sensitivity,
            "vosk_available": self._vosk_model is not None,
        }

    def list_input_devices(self) -> list[dict[str, Any]]:
        try:
            devices = sd.query_devices()
            result = []
            for idx, dev in enumerate(devices):
                if int(dev.get("max_input_channels", 0)) > 0:
                    result.append({"index": idx, "name": dev.get("name", f"Input {idx}")})
            return result
        except Exception:
            return []

    def list_voices(self) -> list[dict[str, str]]:
        voices: list[dict[str, str]] = [
            {"id": "en-US-AriaNeural", "label": "Aria (Natural Female, US)", "engine": "edge"},
            {"id": "en-US-GuyNeural", "label": "Guy (Natural Male, US)", "engine": "edge"},
            {"id": "en-GB-SoniaNeural", "label": "Sonia (Natural Female, UK)", "engine": "edge"},
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Natural Female, India)", "engine": "edge"},
        ]
        try:
            import pyttsx3  # type: ignore

            eng = pyttsx3.init()
            for v in eng.getProperty("voices") or []:
                voices.append({"id": str(v.id), "label": f"{v.name} (Offline Windows)", "engine": "sapi"})
            eng.stop()
        except Exception:
            pass
        return voices

    async def apply_settings(self) -> None:
        voice_cfg = self.db.get_settings().voice
        self.gate.wake_phrase = voice_cfg.wake_word_phrase
        self.gate.sensitivity = voice_cfg.wake_word_sensitivity
        if voice_cfg.background_listening and not self._running:
            await self.start_background_listening()
        elif not voice_cfg.background_listening and self._running and not self._ptt_active:
            await self.stop_background_listening()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})

    async def start_background_listening(self) -> dict[str, Any]:
        """Only starts when user explicitly turns on background listening."""
        if self._running:
            return self.get_status()
        voice_cfg = self.db.get_settings().voice
        if not voice_cfg.background_listening:
            settings = self.db.get_settings()
            settings.voice.background_listening = True
            self.db.save_settings(settings)

        self._running = True
        self._capture_thread = threading.Thread(target=self._background_listen_loop, daemon=True, name="kai-voice-listener")
        self._capture_thread.start()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return self.get_status()

    async def stop_background_listening(self) -> dict[str, Any]:
        self._running = False
        self._mic_active = False
        self.gate.is_awake = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Listening paused."})
        return self.get_status()

    async def start_push_to_talk(self) -> dict[str, Any]:
        self._ptt_frames = []
        self._ptt_active = True
        self.stop_speaking()
        await self.broadcast({"type": "companion_status", "state": "listening", "message": "I'm listening..."})
        if not self._running:
            self._capture_thread = threading.Thread(target=self._ptt_capture_loop, daemon=True, name="kai-ptt-listener")
            self._capture_thread.start()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return self.get_status()

    async def stop_push_to_talk(self) -> dict[str, Any]:
        self._ptt_active = False
        await asyncio.sleep(0.15)
        frames = list(self._ptt_frames)
        self._ptt_frames.clear()
        if not frames:
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Didn't catch any audio."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
            return {"ok": False, "transcript": ""}

        audio = np.concatenate(frames)
        await self.broadcast({"type": "companion_status", "state": "thinking", "message": "Transcribing..."})
        transcript = await self.transcribe_audio(audio)
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        if transcript.strip():
            await self.broadcast({"type": "voice_transcript", "text": transcript.strip()})
            await self.on_command(transcript.strip())
            return {"ok": True, "transcript": transcript.strip()}
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Didn't hear speech clearly."})
        return {"ok": False, "transcript": ""}

    def _emit_sync(self, payload: dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)

    def _ptt_capture_loop(self) -> None:
        device = self.db.get_settings().voice.input_device
        try:
            with sd.InputStream(samplerate=self.SAMPLE_RATE, channels=1, dtype="int16", blocksize=self.BLOCK_SIZE, device=device) as stream:
                self._mic_active = True
                while self._ptt_active:
                    data, _ = stream.read(self.BLOCK_SIZE)
                    chunk = data.reshape(-1).copy()
                    self._ptt_frames.append(chunk)
                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 32768.0
                    self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 6.0)})
        except Exception as exc:
            self._emit_sync({"type": "voice_error", "error": f"Microphone unavailable: {exc}"})
        finally:
            self._mic_active = False

    def _background_listen_loop(self) -> None:
        voice_cfg = self.db.get_settings().voice
        device = voice_cfg.input_device
        speech_buffer: list[np.ndarray] = []
        in_speech = False
        silence_blocks = 0
        last_level_emit = 0.0

        try:
            with sd.InputStream(samplerate=self.SAMPLE_RATE, channels=1, dtype="int16", blocksize=self.BLOCK_SIZE, device=device) as stream:
                self._stream = stream
                self._mic_active = True
                self._emit_sync({"type": "voice_status", "status": self.get_status()})
                while self._running:
                    data, _ = stream.read(self.BLOCK_SIZE)
                    chunk = data.reshape(-1).copy()

                    if self._ptt_active:
                        self._ptt_frames.append(chunk)
                        continue

                    if self._is_speaking:
                        # Avoid self-triggering while KAI speaks aloud
                        continue

                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 32768.0
                    now = time.monotonic()
                    if now - last_level_emit > 0.12:
                        self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 6.0)})
                        last_level_emit = now

                    sensitivity = self.db.get_settings().voice.wake_word_sensitivity
                    # Higher sensitivity -> lower RMS threshold
                    threshold = 0.042 - (sensitivity * 0.028)

                    if rms >= threshold:
                        in_speech = True
                        silence_blocks = 0
                        speech_buffer.append(chunk)
                        if len(speech_buffer) > 120:  # cap ~12 seconds
                            in_speech = False
                    elif in_speech:
                        speech_buffer.append(chunk)
                        silence_blocks += 1
                        if silence_blocks >= 7:  # ~0.7s silence
                            in_speech = False

                    if not in_speech and speech_buffer:
                        captured = np.concatenate(speech_buffer)
                        speech_buffer.clear()
                        silence_blocks = 0
                        if len(captured) >= int(self.SAMPLE_RATE * 0.35):
                            self._process_utterance_sync(captured)
        except Exception as exc:
            self._running = False
            self._emit_sync({"type": "voice_error", "error": f"Microphone listener stopped: {exc}"})
        finally:
            self._mic_active = False
            self._stream = None
            self._emit_sync({"type": "voice_status", "status": self.get_status()})

    def _process_utterance_sync(self, audio: np.ndarray) -> None:
        if not self._loop:
            return
        fut = asyncio.run_coroutine_threadsafe(self._handle_utterance(audio), self._loop)
        try:
            fut.result(timeout=20.0)
        except Exception:
            pass

    async def _handle_utterance(self, audio: np.ndarray) -> None:
        transcript = await self.transcribe_audio(audio)
        if not transcript.strip():
            return
        voice_cfg = self.db.get_settings().voice
        self.gate.wake_phrase = voice_cfg.wake_word_phrase
        self.gate.sensitivity = voice_cfg.wake_word_sensitivity

        if not voice_cfg.wake_word_enabled:
            await self.broadcast({"type": "voice_transcript", "text": transcript.strip()})
            await self.on_command(transcript.strip())
            return

        res = self.gate.accept(transcript)
        if res.kind == "wake_word":
            await self.broadcast({"type": "wake_word_detected", "text": res.raw_text})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": "I'm listening..."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "sleep":
            self.stop_speaking()
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Okay, standing by."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "command":
            await self.broadcast({"type": "voice_transcript", "text": res.command})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": f"Heard: {res.command[:48]}"})
            await self.on_command(res.command)

    async def transcribe_audio(self, audio: np.ndarray) -> str:
        voice_cfg = self.db.get_settings().voice
        mode = voice_cfg.stt_engine

        # 1. Local Vosk if model is installed and preferred or auto offline
        if mode in ("vosk", "auto") and self._vosk_model is not None:
            txt = await asyncio.to_thread(self._transcribe_vosk, audio)
            if txt:
                return txt

        # 2. Groq Whisper (fast cloud STT using existing Groq key)
        groq_key = self.db.get_api_key("groq")
        if mode in ("groq", "auto") and groq_key:
            try:
                wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
                async with httpx.AsyncClient(timeout=15.0) as client:
                    files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
                    data = {"model": "whisper-large-v3-turbo", "language": "en"}
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/audio/transcriptions",
                        headers={"Authorization": f"Bearer {groq_key}"},
                        files=files,
                        data=data,
                    )
                    if resp.status_code == 200:
                        text = (resp.json().get("text") or "").strip()
                        if text:
                            return text
            except Exception:
                pass

        # 3. Windows System.Speech offline fallback
        return await asyncio.to_thread(self._transcribe_windows_sapi, audio)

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

    async def speak(self, text: str) -> None:
        cfg = self.db.get_settings().voice
        if not cfg.tts_enabled or cfg.tts_muted or not text.strip():
            return
        self.stop_speaking()
        self._speak_cancel.clear()
        self._is_speaking = True
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "speaking", "message": text[:90]})

        try:
            engine = cfg.tts_engine
            spoke = False
            if engine in ("auto", "edge") and cfg.tts_voice.endswith("Neural"):
                spoke = await self._speak_edge_tts(text, cfg.tts_voice, cfg.tts_speed)
            if not spoke and not self._speak_cancel.is_set():
                await asyncio.to_thread(self._speak_sapi_sync, text, cfg.tts_voice, cfg.tts_speed)
        finally:
            self._is_speaking = False
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Need help with anything else?"})

    def stop_speaking(self) -> None:
        self._speak_cancel.set()
        self._is_speaking = False
        if os.name == "nt" and self._mci_alias:
            try:
                ctypes.windll.winmm.mciSendStringW(f"stop {self._mci_alias}", None, 0, None)
                ctypes.windll.winmm.mciSendStringW(f"close {self._mci_alias}", None, 0, None)
            except Exception:
                pass
            self._mci_alias = None

    async def _speak_edge_tts(self, text: str, voice: str, speed: float) -> bool:
        try:
            import edge_tts  # type: ignore

            rate_pct = int(round((speed - 1.0) * 100))
            rate_str = f"{rate_pct:+d}%"
            out_path = Path(tempfile.gettempdir()) / f"kai_tts_{uuid.uuid4().hex[:8]}.mp3"
            comm = edge_tts.Communicate(text, voice=voice, rate=rate_str)
            await comm.save(str(out_path))
            if self._speak_cancel.is_set() or not out_path.exists():
                out_path.unlink(missing_ok=True)
                return False
            await asyncio.to_thread(self._play_mp3_winmm, out_path)
            out_path.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    def _play_mp3_winmm(self, mp3_path: Path) -> None:
        if os.name != "nt":
            return
        alias = f"kai_tts_{uuid.uuid4().hex[:6]}"
        self._mci_alias = alias
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f'open "{mp3_path}" type mpegvideo alias {alias}', None, 0, None)
        winmm.mciSendStringW(f"play {alias}", None, 0, None)
        buf = ctypes.create_unicode_buffer(64)
        while not self._speak_cancel.is_set():
            winmm.mciSendStringW(f"status {alias} mode", buf, 64, None)
            if buf.value.strip().lower() != "playing":
                break
            time.sleep(0.08)
        winmm.mciSendStringW(f"stop {alias}", None, 0, None)
        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        if self._mci_alias == alias:
            self._mci_alias = None

    def _speak_sapi_sync(self, text: str, voice_id: str, speed: float) -> None:
        with self._speak_lock:
            try:
                import pyttsx3  # type: ignore

                eng = pyttsx3.init()
                eng.setProperty("rate", int(185 * speed))
                if voice_id and not voice_id.endswith("Neural"):
                    try:
                        eng.setProperty("voice", voice_id)
                    except Exception:
                        pass
                eng.say(text)
                eng.runAndWait()
                eng.stop()
            except Exception:
                pass
