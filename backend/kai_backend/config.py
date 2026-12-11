from __future__ import annotations

import ctypes
import json
import os
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

if sys.platform == "win32":
    import ctypes.wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]


def get_windows_package_family_name() -> str:
    """Return the MSIX Package Family Name when running packaged (e.g. Microsoft Store), else ''."""
    if sys.platform != "win32":
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        length = ctypes.c_uint32(0)
        rc = kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), None)
        # ERROR_INSUFFICIENT_BUFFER = 122
        if rc != 122 or length.value <= 1:
            return ""
        buf = ctypes.create_unicode_buffer(length.value)
        rc = kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), buf)
        if rc == 0:
            return str(buf.value or "").strip()
    except Exception:
        pass
    return ""


def get_app_data_dir() -> Path:
    override = os.environ.get("KAI_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(appdata) / "KAI"
    else:
        path = Path.home() / ".config" / "KAI"
    path.mkdir(parents=True, exist_ok=True)
    return path


def dpapi_protect(data: bytes) -> bytes:
    """Encrypt bytes with Windows DPAPI (CurrentUser scope), falling back if non-Windows."""
    if sys.platform != "win32" or not data:
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), "KAI", None, None, None, 0, ctypes.byref(out_blob)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(data: bytes) -> bytes:
    """Decrypt bytes encrypted by Windows DPAPI (CurrentUser scope, including .NET ProtectedData)."""
    if sys.platform != "win32" or not data:
        return data
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    in_blob = _DATA_BLOB(len(data), in_buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class PermissionProfile(BaseModel):
    allow_application_launch: bool = True
    allow_file_operations: bool = True
    allow_browser_open: bool = True
    allow_screen_reading: bool = True
    allow_ui_automation: bool = True
    allow_antigravity_integration: bool = True
    allow_shell_commands: bool = False
    allow_elevated_operations: bool = False
    confirm_destructive_actions: bool = True
    confirm_external_actions: bool = True
    autonomous_mode: bool = False


class CompanionSettings(BaseModel):
    enabled: bool = True
    size: int = Field(default=88, ge=56, le=160)
    always_on_top: bool = True
    show_status_bubble: bool = True
    animation_intensity: str = "normal"  # off | subtle | normal | lively
    idle_animation: bool = True
    position_x: int | None = None
    position_y: int | None = None
    monitor_name: str | None = None
    multi_monitor_mode: str = "remember_monitor"  # remember_monitor | primary_only | follow_active
    startup_with_windows: bool = False
    startup_minimized: bool = True
    notifications_enabled: bool = True
    notification_sound: bool = True


class VoiceSettings(BaseModel):
    # Privacy guarantee: microphone listening NEVER silently activates without user enabling it.
    background_listening: bool = False
    auto_start_wake_word: bool = False
    wake_word_enabled: bool = True
    wake_word_phrase: str = "hey kai"
    wake_word_sensitivity: float = Field(default=0.65, ge=0.1, le=1.0)
    stt_engine: str = "auto"  # auto | local | groq | vosk | windows
    stt_language: str = "auto"  # auto | gu_en | gu | hi | en
    # Optional offline faster-whisper model size (requires the [local-asr] extra).
    local_stt_model: str = "small"  # tiny | base | small | medium | large-v3
    # Endpointing: how much trailing silence confirms the user finished speaking.
    silence_tolerance_ms: int = Field(default=880, ge=400, le=4000)
    # When a transcript ends mid-clause ("...and", "...અને", ", ..."), wait this
    # long for the speaker to continue instead of executing a partial command.
    # 0 disables continuation holding.
    continuation_pause_ms: int = Field(default=2600, ge=0, le=8000)
    # Live partial transcription while the user is still speaking (display only;
    # partials are never executed).
    partial_transcripts: bool = True
    # Hard cap on a single utterance so a noisy room cannot hold it open forever.
    max_utterance_seconds: float = Field(default=20.0, ge=4.0, le=60.0)
    tts_enabled: bool = True
    tts_muted: bool = False
    speak_text_replies: bool = True
    summarize_long_speech: bool = True
    tts_engine: str = "auto"  # auto | edge | sapi
    tts_voice: str = "en-US-AriaNeural"
    gujarati_tts_voice: str = "gu-IN-DhwaniNeural"
    tts_speed: float = Field(default=1.0, ge=0.7, le=1.5)
    push_to_talk_shortcut: str = "Ctrl+Shift+Space"
    open_kai_shortcut: str = "Ctrl+Shift+K"
    emergency_stop_shortcut: str = "Ctrl+Shift+X"
    input_device: int | None = None


class AiSettings(BaseModel):
    provider: str = "Groq"  # Groq | Anthropic | NVIDIA | OpenRouter | Gemini | OpenAI | Ollama | Custom
    model: str = "openai/gpt-oss-20b"
    custom_base_url: str = ""
    temperature: float = Field(default=0.3, ge=0.0, le=1.5)
    auto_memory: bool = True
    flash_mode: bool = True  # Parallel flash sub-workers + lowest-latency model routing when keys are configured
    cloud_only_training: bool = True  # Strictly use free cloud AI / ChatGPT (zero local GPU heat)


class KaiFullSettings(BaseModel):
    companion: CompanionSettings = Field(default_factory=CompanionSettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    ai: AiSettings = Field(default_factory=AiSettings)
    permissions: PermissionProfile = Field(default_factory=PermissionProfile)


RETIRED_GROQ_MODELS = {
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
}


PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "Anthropic": {
        "base_url": "https://api.anthropic.com/v1",
        "models": [
            "claude-sonnet-4-6",
            "claude-haiku-4-5",
            "claude-opus-4-6",
            "claude-sonnet-4-5",
        ],
    },
    "Groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "models": [
            "openai/gpt-oss-20b",
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b",
            "allam-2-7b",
        ],
    },
    "NVIDIA": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "models": [
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "mistralai/mistral-large-4-1t-a52b",
            "moonshotai/kimi-k3.1-pro",
            "minimaxai/minimax-m3.1-flash",
            "google/gemma-3-12b-it",
            "z-ai/glm-5.3-flash",
            "stepfun-ai/step-5-preview",
        ],
    },
    "OpenRouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "models": [
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3.5-super-vl:free",
            "google/gemma-4-31b-it:free",
            "google/gemma-4-26b-a4b-it:free",
            "google/gemini-2.5-flash-lite",
            "openai/gpt-4o-mini",
            "anthropic/claude-sonnet-4.6",
            "deepseek/deepseek-chat-v3.1",
            "meta-llama/llama-3.3-70b-instruct",
            "qwen/qwen-2.5-72b-instruct",
            "qwen/qwen-2.5-coder-32b-instruct",
        ],
    },
    "Gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
        ],
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "models": [
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1-mini",
        ],
    },
    "Ollama": {
        "base_url": "http://127.0.0.1:11434/v1",
        "models": [
            "llama3.2",
            "qwen2.5-coder:7b",
        ],
    },
}


def load_legacy_wpf_settings(data_dir: Path | None = None) -> dict[str, Any] | None:
    """Import existing .NET DPAPI settings.bin if present so user API keys & permissions carry over."""
    base = data_dir or get_app_data_dir()
    legacy_path = base / "settings.bin"
    if not legacy_path.exists():
        return None
    try:
        raw = dpapi_unprotect(legacy_path.read_bytes())
        parsed = json.loads(raw.decode("utf-8"))
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        return None
    return None
