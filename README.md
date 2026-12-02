# KAI — Desktop Companion, AI Assistant & Windows Agent

KAI is a native Windows desktop assistant consisting of two tightly connected desktop experiences backed by one shared AI orchestrator, SQLite history/memory store, modular voice engine, and Windows automation suite:

1. **Floating Desktop Companion (`companion` window)** — An independent, transparent, borderless, always-on-top desktop overlay featuring the original animated pixel-art KAI mascot, click-through transparent background hit-testing, multi-monitor drag & persistence, dynamic floating status pill, single-click compact interaction panel, double-click to launch the main app, and right-click context menu.
2. **Main KAI Desktop Application (`main` window)** — A ChatGPT-style desktop workspace with project-grouped conversations, search, file & image attachments, Markdown + code blocks, streaming AI responses, model selector, Task Activity Cards, Memory Manager, Settings & Personalization, and Permission Center.

## Architecture

- **`frontend/`**: React 19 + TypeScript + Vite + Tailwind CSS
  - `src/mascot/KaiMascotCanvas.tsx` — Lightweight crisp `36×36` pixel-art sprite engine (10 states: `idle`, `listening`, `thinking`, `speaking`, `working`, `success`, `error`, `sleeping`, `notification`, `dragging`).
  - `src/companion/CompanionApp.tsx` — Floating desktop pet, status bubble, mini conversation drawer, and context menu.
  - `src/main_app/` — Full ChatGPT-style workspace, Markdown/code renderer, Task Activity Cards, Memory Manager, and Settings Panel.
- **`src-tauri/`**: Rust / Tauri v2 Windows Shell
  - Manages both `main` and `companion` windows, Windows System Tray, global shortcuts (`Ctrl+Shift+K` open KAI, `Ctrl+Shift+Space` push-to-talk, `Ctrl+Shift+X` emergency stop), multi-monitor clamping, dynamic click-through cursor hit-testing, and spawns/supervises the Python backend via a Windows Job Object.
- **`backend/`**: Python 3.11 (`uv` `.venv`) FastAPI + WebSocket + SQLite (`%APPDATA%\KAI\kai.db`)
  - `ai_orchestrator.py` — Streaming LLM client (Groq, NVIDIA, OpenRouter, Gemini, OpenAI, Ollama, Custom) + tool-calling loop + local fast-path.
  - `voice/` — Opt-in `"Hey KAI"` wake-word gate + modular STT (Vosk / Groq Whisper / Windows SAPI) + TTS (`edge-tts` / Windows SAPI5) with speed, mute, and instant interrupt.
  - `tools/` — Windows app launcher, native Win32 window control, `mss` screenshot capture, Windows UI Automation screen reading & clicks, verified recursive copy/move/rename/search, and Google Antigravity project inspection & prompt placement.
  - `security.py` — Granular permissions, destructive command blocklist, interactive confirmation gates, emergency stop, and Windows DPAPI secret vault (seamlessly importing legacy `%APPDATA%\KAI\settings.bin`).

## Development & Build

```powershell
# Backend tests
d:\kai\backend\.venv\Scripts\python.exe -m pytest d:\kai\backend\tests -v

# Frontend build
cd d:\kai\frontend; npm run build

# Legacy .NET Core tests (baseline preserved)
dotnet test d:\kai\tests\Kai.Core.Tests\Kai.Core.Tests.csproj

# Publish full desktop release to D:\kai\release
powershell -ExecutionPolicy Bypass -File d:\kai\tools\Publish-KAI.ps1
```
