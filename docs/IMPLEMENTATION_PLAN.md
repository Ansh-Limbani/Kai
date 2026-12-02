# KAI Desktop Companion & AI Assistant — Architecture & Implementation Plan

## 1. Baseline Inspection & Git Backup
- Baseline inspected in `D:\kai`: existing .NET 10 WPF MVP (`Kai.Core`, `Kai.Desktop`, `Kai.Core.Tests`, `tools/KaiKeySetup`, `tools/KaiPermissionSetup`, `tools/Publish-KAI.ps1`) with DPAPI settings at `%APPDATA%\KAI\settings.bin` and task log at `%APPDATA%\KAI\tasks.json`.
- Git repository initialized on `main` with baseline commit `217f817` (`backup: baseline WPF MVP before full KAI companion & desktop platform`).
- Existing `.NET` projects and `Kai.Core.Tests` remain intact and building cleanly.

## 2. Desktop Framework Selection
- **Frontend UI**: React + TypeScript + Vite + Tailwind CSS
- **Desktop Shell**: Tauri v2 (Rust + Windows Edge WebView2)
  - Provides two independent native desktop windows:
    1. `companion` — borderless, transparent, always-on-top, skip-taskbar overlay with Rust cursor hit-testing (`set_ignore_cursor_events`) so transparent background regions are click-through while the mascot, floating status bubble, compact interaction panel, and context menu are interactive.
    2. `main` — full ChatGPT-style conversational AI desktop application.
  - Native Windows System Tray, Global Hotkeys (`Ctrl+Shift+K`, `Ctrl+Shift+Space`, `Ctrl+Shift+X`), multi-monitor bounds clamping, and Windows Startup (`--background`) support.
- **Backend & Automation Engine**: Python 3.11 (`uv` `.venv`) running FastAPI + WebSocket locally with per-launch bearer auth token and SQLite (`%APPDATA%\KAI\kai.db`).
- **Legacy Credential Continuity**: Backend reads/writes Windows DPAPI (`CryptProtectData` / `CryptUnprotectData`) and imports existing `%APPDATA%\KAI\settings.bin` provider key and permissions automatically.

## 3. Module Architecture

| Module | Location | Responsibility |
|---|---|---|
| Desktop Companion | `frontend/src/companion/`, `src-tauri/` | Transparent overlay window, multi-monitor drag/persistence, status pill, mini-panel, right-click menu, hit-rect click-through |
| Mascot Animation Engine | `frontend/src/mascot/` | Original KAI pixel-art sprite engine (warm orange & cream palette, crisp edges, 10 states, configurable size & intensity, low CPU) |
| Chat Interface | `frontend/src/main_app/` | ChatGPT-style sidebar, search, projects, attachments, images, Markdown/code blocks, streaming responses, tool activity cards |
| AI Orchestrator | `backend/kai_backend/ai_orchestrator.py` | Multi-provider streaming LLM client (Groq, NVIDIA, OpenRouter, Gemini, OpenAI, Ollama), tool-calling loop, natural language & fast-path routing |
| Voice Engine | `backend/kai_backend/voice/engine.py` | Modular STT (Groq Whisper / local offline / Windows SAPI) & TTS (`edge-tts` / Windows SAPI5), speed, voice list, mute, instant interrupt, mic level |
| Wake Word Engine | `backend/kai_backend/voice/wake_word.py` | Opt-in background mic listener, VAD + `"Hey KAI"` detection, configurable sensitivity, push-to-talk, zero silent mic activation |
| Memory Manager | `backend/kai_backend/memory.py` | SQLite persistent global & project memories, automatic/manual fact storage & context injection |
| Computer Control | `backend/kai_backend/tools/computer_control.py` | Native Win32 window control, screenshots (`mss`), UI Automation screen reading, UIA element click, `SendInput` typing/hotkeys, scrolling |
| Filesystem Tools | `backend/kai_backend/tools/filesystem.py` | File/project search, verified recursive copy/move/rename, directory creation, Explorer folder open, no silent overwrite |
| Application Launcher | `backend/kai_backend/tools/apps.py` | Start Menu `.lnk`, `Get-StartApps` AUMID resolution, Antigravity/VS Code/Chrome/Explorer/Notepad/Terminal launcher |
| Antigravity Integration | `backend/kai_backend/tools/antigravity.py` | Project inspection (e.g., Needora), AI engineering prompt composition, review card, Antigravity UI Automation editor placement |
| Task Manager | `backend/kai_backend/tasks.py` | Shared multi-step task state machine feeding both Main App Tool Activity Cards and Mascot Status Bubble via WebSocket |
| Security & Permissions | `backend/kai_backend/security.py` | Permission profile enforcement, destructive command blocklist, confirmation gates, emergency stop, DPAPI secret vault |

## 4. Verification Strategy
- Python `pytest` suite covering DB persistence, DPAPI compatibility, permissions & safety blocklist, filesystem copy+verification, task manager state sync, memory manager, AI orchestrator tool loop, Antigravity prompt safety, and FastAPI/WebSocket APIs.
- Existing `dotnet test` suite (`Kai.Core.Tests`) verified green.
- Frontend TypeScript typecheck (`tsc --noEmit`) and production Vite build (`vite build`).
- Tauri Rust build (`cargo build --release` / `tauri build`) and end-to-end live launch test verifying two independent windows, tray icon, live backend IPC, and real task/chat execution.
