from __future__ import annotations

import asyncio
import collections
import ctypes
import io
import json
import os
import queue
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

    def __init__(
        self,
        *,
        db: Database,
        broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
        on_command: Callable[[str, bool], Awaitable[None]],
        on_barge_in: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.db = db
        self.broadcast = broadcaster
        self.on_command = on_command
        self.on_barge_in = on_barge_in
        self._loop: asyncio.AbstractEventLoop | None = None

        self._stream_thread: threading.Thread | None = None
        self._running = False
        self._live_voice = False
        self._ptt_active = False
        self._ptt_frames: list[np.ndarray] = []
        self._mic_active = False
        self._follow_up_until = 0.0

        # Pipelined TTS state
        self._is_speaking = False
        self._speech_epoch = 0
        self._speech_lock = threading.Lock()
        self._tts_text_q: queue.Queue[tuple[int, str]] = queue.Queue()
        self._tts_audio_q: queue.Queue[tuple[int, Path, bool]] = queue.Queue()
        self._mci_alias: str | None = None
        self._tts_workers_started = False

        settings = self.db.get_settings()
        self.gate = WakeWordGate(
            wake_phrase=settings.voice.wake_word_phrase,
            sensitivity=settings.voice.wake_word_sensitivity,
        )
        self._vosk_model: Any = None
        self._load_optional_vosk()
        self._start_tts_workers()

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

    def get_status(self) -> dict[str, Any]:
        s = self.db.get_settings().voice
        return {
            "background_listening": s.background_listening,
            "live_voice": self._live_voice,
            "mic_active": self._mic_active,
            "is_awake": self.gate.is_awake or self._live_voice,
            "is_speaking": self._is_speaking,
            "ptt_active": self._ptt_active,
            "tts_muted": s.tts_muted,
            "speak_text_replies": s.speak_text_replies,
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
            {"id": "en-US-JennyNeural", "label": "Jenny (Warm Conversational, US)", "engine": "edge"},
            {"id": "en-GB-SoniaNeural", "label": "Sonia (Natural Female, UK)", "engine": "edge"},
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Natural Female, India)", "engine": "edge"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Natural Male, India)", "engine": "edge"},
        ]
        try:
            import pyttsx3  # type: ignore

            eng = pyttsx3.init()
            for v in eng.getProperty("voices") or []:
                voices.append({"id": str(v.id), "label": f"{v.name} (Instant Offline Windows)", "engine": "sapi"})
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
        elif not voice_cfg.background_listening and not self._live_voice and self._running and not self._ptt_active:
            await self.stop_background_listening()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})

    def _ensure_capture_thread(self) -> None:
        if self._running and self._stream_thread and self._stream_thread.is_alive():
            return
        self._running = True
        self._stream_thread = threading.Thread(target=self._audio_capture_loop, daemon=True, name="kai-voice-capture")
        self._stream_thread.start()

    async def start_live_voice(self) -> dict[str, Any]:
        """Start instant continuous real-time duplex voice chat (user-initiated)."""
        self.stop_speaking()
        self._live_voice = True
        self._ensure_capture_thread()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "listening", "message": "Live voice active — speak anytime!"})
        return self.get_status()

    async def stop_live_voice(self) -> dict[str, Any]:
        self._live_voice = False
        self.stop_speaking()
        if not self.db.get_settings().voice.background_listening:
            self._running = False
            self._mic_active = False
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Live voice ended."})
        return self.get_status()

    async def start_background_listening(self) -> dict[str, Any]:
        """Only starts when user explicitly turns on background listening."""
        voice_cfg = self.db.get_settings().voice
        if not voice_cfg.background_listening:
            settings = self.db.get_settings()
            settings.voice.background_listening = True
            self.db.save_settings(settings)
        self._ensure_capture_thread()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return self.get_status()

    async def stop_background_listening(self) -> dict[str, Any]:
        self.gate.is_awake = False
        self._follow_up_until = 0.0
        if not self._live_voice:
            self._running = False
            self._mic_active = False
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        await self.broadcast({"type": "companion_status", "state": "idle", "message": "Listening paused."})
        return self.get_status()

    async def start_push_to_talk(self) -> dict[str, Any]:
        self._ptt_frames = []
        self._ptt_active = True
        self.stop_speaking()
        await self.broadcast({"type": "companion_status", "state": "listening", "message": "I'm listening..."})
        if not self._running:
            threading.Thread(target=self._ptt_capture_loop, daemon=True, name="kai-ptt-listener").start()
        await self.broadcast({"type": "voice_status", "status": self.get_status()})
        return self.get_status()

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
                    self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 8.0)})
        except Exception as exc:
            self._emit_sync({"type": "voice_error", "error": f"Microphone unavailable: {exc}"})
        finally:
            self._mic_active = False

    def _audio_capture_loop(self) -> None:
        device = self.db.get_settings().voice.input_device
        pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=6)  # ~180ms pre-roll
        speech_buffer: list[np.ndarray] = []
        in_speech = False
        speech_hits = 0
        silence_blocks = 0
        barge_hits = 0
        noise_floor = 0.008
        last_level_emit = 0.0

        try:
            with sd.InputStream(samplerate=self.SAMPLE_RATE, channels=1, dtype="int16", blocksize=self.BLOCK_SIZE, device=device) as stream:
                self._mic_active = True
                self._emit_sync({"type": "voice_status", "status": self.get_status()})
                while self._running:
                    data, _ = stream.read(self.BLOCK_SIZE)
                    chunk = data.reshape(-1).copy()

                    if self._ptt_active:
                        self._ptt_frames.append(chunk)
                        continue

                    rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) / 32768.0
                    now = time.monotonic()
                    if now - last_level_emit > 0.07:
                        self._emit_sync({"type": "mic_level", "level": min(1.0, rms * 8.0)})
                        last_level_emit = now

                    sensitivity = self.db.get_settings().voice.wake_word_sensitivity
                    sens_threshold = max(0.008, 0.036 - (sensitivity * 0.024))
                    threshold = max(sens_threshold, noise_floor * 2.3)

                    # Instant Barge-In while KAI is speaking
                    if self._is_speaking:
                        barge_threshold = max(0.065, threshold * 2.8)
                        if rms >= barge_threshold:
                            barge_hits += 1
                            pre_roll.append(chunk)
                            if barge_hits >= 5 and self._live_voice:  # ~150ms sustained voice barge-in
                                self.stop_speaking()
                                if self._loop and self.on_barge_in:
                                    asyncio.run_coroutine_threadsafe(self.on_barge_in(), self._loop)
                                in_speech = True
                                silence_blocks = 0
                                speech_buffer = list(pre_roll)
                                barge_hits = 0
                        else:
                            barge_hits = 0
                            pre_roll.append(chunk)
                        continue

                    if not in_speech:
                        # Update adaptive ambient floor smoothly when quiet
                        noise_floor = 0.95 * noise_floor + 0.05 * min(rms, 0.04)
                        pre_roll.append(chunk)
                        if rms >= threshold:
                            speech_hits += 1
                            if speech_hits >= 2:  # ~60ms fast speech onset
                                in_speech = True
                                silence_blocks = 0
                                speech_buffer = list(pre_roll)
                                speech_hits = 0
                        else:
                            speech_hits = 0
                    else:
                        speech_buffer.append(chunk)
                        if rms >= threshold * 0.8:
                            silence_blocks = 0
                        else:
                            silence_blocks += 1

                        # ~420ms silence (14 * 30ms) cuts instantly in live voice; ~540ms in wake-word
                        max_silence = 14 if self._live_voice else 18
                        if silence_blocks >= max_silence or len(speech_buffer) >= 350:
                            in_speech = False
                            captured = np.concatenate(speech_buffer)
                            speech_buffer.clear()
                            silence_blocks = 0
                            if len(captured) >= int(self.SAMPLE_RATE * 0.28):
                                self._process_utterance_sync(captured)
        except Exception as exc:
            self._running = False
            self._live_voice = False
            self._emit_sync({"type": "voice_error", "error": f"Microphone listener stopped: {exc}"})
        finally:
            self._mic_active = False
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
        text = transcript.strip()
        if not text:
            return
        # Ignore common Whisper silence hallucinations on short bursts
        if text.lower().strip(".!,") in {"you", "thank you", "thanks", "bye", "mbc", "subtitles by"} and len(audio) < self.SAMPLE_RATE * 0.7:
            return

        voice_cfg = self.db.get_settings().voice
        self.gate.wake_phrase = voice_cfg.wake_word_phrase
        self.gate.sensitivity = voice_cfg.wake_word_sensitivity

        # Live Voice Chat or active 8-second follow-up window -> instant turn!
        if self._live_voice or not voice_cfg.wake_word_enabled or time.monotonic() < self._follow_up_until:
            low = text.lower().strip(".!? ")
            if low in ("stop", "stop kai", "stop talking", "cancel", "end voice chat"):
                self.stop_speaking()
                if low == "end voice chat":
                    await self.stop_live_voice()
                return
            await self.broadcast({"type": "voice_transcript", "text": text})
            await self.broadcast({"type": "companion_status", "state": "thinking", "message": text[:60]})
            await self.on_command(text, True)
            self._follow_up_until = time.monotonic() + 8.0
            return

        res = self.gate.accept(text)
        if res.kind == "wake_word":
            await self.broadcast({"type": "wake_word_detected", "text": res.raw_text})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": "I'm listening..."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "sleep":
            self.stop_speaking()
            self._follow_up_until = 0.0
            await self.broadcast({"type": "companion_status", "state": "idle", "message": "Okay, standing by."})
            await self.broadcast({"type": "voice_status", "status": self.get_status()})
        elif res.kind == "command":
            await self.broadcast({"type": "voice_transcript", "text": res.command})
            await self.broadcast({"type": "companion_status", "state": "listening", "message": f"Heard: {res.command[:48]}"})
            await self.on_command(res.command, True)
            self._follow_up_until = time.monotonic() + 8.0

    async def transcribe_audio(self, audio: np.ndarray) -> str:
        voice_cfg = self.db.get_settings().voice
        mode = voice_cfg.stt_engine

        # 1. Local Vosk if model is installed
        if mode == "vosk" and self._vosk_model is not None:
            txt = await asyncio.to_thread(self._transcribe_vosk, audio)
            if txt:
                return txt

        # 2. Groq Whisper (fastest & most accurate ~150-250ms, works even when LLM is NVIDIA/OpenRouter!)
        groq_key = self.db.get_api_key("groq")
        if mode in ("groq", "auto") and groq_key:
            try:
                wav_bytes = _pcm_to_wav_bytes(audio, self.SAMPLE_RATE)
                async with httpx.AsyncClient(timeout=12.0) as client:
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

        # 3. Local Vosk auto fallback
        if self._vosk_model is not None:
            txt = await asyncio.to_thread(self._transcribe_vosk, audio)
            if txt:
                return txt

        # 4. Windows System.Speech offline fallback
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

    # --- Pipelined Sentence-Streaming TTS ---
    def begin_speech_turn(self) -> int:
        with self._speech_lock:
            self._speech_epoch += 1
            return self._speech_epoch

    def enqueue_speech(self, text: str, epoch: int | None = None) -> None:
        cfg = self.db.get_settings().voice
        if not cfg.tts_enabled or cfg.tts_muted or not text.strip():
            return
        with self._speech_lock:
            target_epoch = self._speech_epoch if epoch is None else epoch
            if target_epoch != self._speech_epoch:
                return
        self._tts_text_q.put((target_epoch, text.strip()))

    async def speak(self, text: str) -> None:
        cfg = self.db.get_settings().voice
        if not cfg.tts_enabled or cfg.tts_muted or not text.strip():
            return
        epoch = self.begin_speech_turn()
        self.enqueue_speech(text, epoch=epoch)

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

    def _tts_synth_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        while True:
            epoch, text = self._tts_text_q.get()
            if epoch != self._speech_epoch:
                continue
            cfg = self.db.get_settings().voice
            if not cfg.tts_enabled or cfg.tts_muted:
                continue
            out_path: Path | None = None
            is_wav = False
            try:
                if cfg.tts_engine in ("auto", "edge") and cfg.tts_voice.endswith("Neural"):
                    out_path = loop.run_until_complete(self._synth_edge_file(text, cfg.tts_voice, cfg.tts_speed))
                    is_wav = False
                if out_path is None and epoch == self._speech_epoch:
                    out_path = self._synth_sapi_wav(text, cfg.tts_voice, cfg.tts_speed)
                    is_wav = True
                if out_path and epoch == self._speech_epoch:
                    self._tts_audio_q.put((epoch, out_path, is_wav))
                elif out_path:
                    out_path.unlink(missing_ok=True)
            except Exception:
                if out_path:
                    out_path.unlink(missing_ok=True)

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
        if os.name != "nt":
            return
        alias = f"kai_tts_{uuid.uuid4().hex[:6]}"
        self._mci_alias = alias
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f'open "{mp3_path}" type mpegvideo alias {alias}', None, 0, None)
        winmm.mciSendStringW(f"play {alias}", None, 0, None)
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
