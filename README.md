# KAI Desktop

<p align="center">
  <a href="https://github.com/Ansh-Limbani/Kai/releases/latest"><img src="https://img.shields.io/github/v/release/Ansh-Limbani/Kai?style=flat-square&color=f59e0b" alt="Latest Release" /></a>
  <a href="https://github.com/Ansh-Limbani/Kai/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Ansh-Limbani/Kai/ci.yml?style=flat-square" alt="CI Status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-10b981?style=flat-square" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-22d3ee?style=flat-square" alt="Windows, macOS, and Linux Desktop" />
  <img src="https://img.shields.io/badge/Voice%20%26%20NLU-EN%20%7C%20%E0%AA%97%E0%AB%81%E0%AA%9C%E0%AA%B0%E0%AA%BE%E0%AA%A4%E0%AB%80%20%7C%20%E0%A4%B9%E0%A4%BF%E0%A4%A8%E0%A5%8D%E0%A4%A6%E0%A5%80-f59e0b?style=flat-square" alt="English, Gujarati, and Hindi" />
</p>

KAI is an open-source desktop AI companion and agent studio built with **Tauri v2**, **React 19**, and **FastAPI** for **Windows, macOS, and Linux** (desktop only — not Android/iOS) — combining a full workspace studio, a playable floating flame-spirit companion, native Gujarati/Hindi/English voice understanding & speaking, parallel sub-workers, and safe desktop automation.

## Download

Open the [latest GitHub release](https://github.com/Ansh-Limbani/Kai/releases/latest) and choose your desktop download:

- **Windows Installer**: **KAI-Setup-Windows-x64.exe** (recommended one-click installer)
- **Windows Portable**: **KAI-Desktop-Windows.zip** (extract and run `kai-desktop.exe`)
- **Microsoft Store / MSIX**: **KAI-Desktop-Windows-x64.msix** (see [docs/MICROSOFT_STORE_PUBLISH.md](docs/MICROSOFT_STORE_PUBLISH.md))
- **macOS Desktop**: **KAI-Desktop-macOS.dmg**
- **Linux Desktop**: **KAI-Desktop-Linux-x64.AppImage** or **KAI-Desktop-Linux-x64.deb**

Every package ships with a **fully self-contained Python runtime and backend**, so users do **not** need Python, Node.js, or .NET installed. On first voice use, KAI checks microphone and speaker permissions and prompts to grant or open OS privacy settings if needed.

<table>
  <tr>
    <td width="62%" align="center">
      <img src="docs/screenshots/kai-home-studio.png" alt="KAI Desktop home screen with multilingual suggestions and project workspace" />
    </td>
    <td width="38%" align="center">
      <img src="docs/screenshots/kai-companion-overlay.png" alt="KAI floating companion hovering on the primary monitor" />
    </td>
  </tr>
  <tr>
    <td align="center"><sub>KAI Desktop Studio workspace</sub></td>
    <td align="center"><sub>Playable floating flame-spirit companion</sub></td>
  </tr>
</table>

<p align="center">
  <strong>One calm workspace for chat, voice, Windows actions, projects, and an interactive corner companion.</strong><br />
  <a href="https://github.com/Ansh-Limbani/Kai/releases/latest">Download the desktop app</a> ·
  <a href="https://github.com/Ansh-Limbani/Kai/issues/new/choose">Report a bug or request a feature</a> ·
  <a href="https://github.com/Ansh-Limbani/Kai">Star KAI on GitHub</a>
</p>

<table>
  <tr>
    <td width="25%" align="center"><strong>⚡ Parallel work</strong><br /><sub>Split compound orders across concurrent sub-workers.</sub></td>
    <td width="25%" align="center"><strong>🗣️ Gujarati &amp; Indic Voice</strong><br /><sub>Whisper + ASR repair, bundled classifier &amp; neural TTS.</sub></td>
    <td width="25%" align="center"><strong>🔥 Playable Companion</strong><br /><sub>High-DPI flame-spirit with Ember Catch, chai &amp; Overdrive.</sub></td>
    <td width="25%" align="center"><strong>🔒 Private by default</strong><br /><sub>DPAPI encrypted keys; mic &amp; Hey KAI always opt-in.</sub></td>
  </tr>
</table>

## Highlights

- **Multi-Provider AI Support**: Works natively with **Anthropic Claude** (`claude-sonnet-4-6`, `claude-haiku-4-5`, `claude-opus-4-6`), Groq, Gemini, OpenAI, NVIDIA NIM, OpenRouter, local Ollama, and custom OpenAI-compatible endpoints.
- **Gujarati Voice Understanding & Speaking (`ગુજરાતી` / Gujlish)**:
  - Pre-trained zero-GPU Gujarati intent classifier (`83.3%` validation accuracy across 24 tool classes) bundled out of the box, plus web corpus + custom phrase training in **Settings → AI & Models**.
  - Pure Gujarati Whisper prompts, automatic Devanagari-bleed recovery, phonetic ASR slip repair, and zero-key `gu-IN` fallback.
  - Natural Gujarati neural TTS (`gu-IN-DhwaniNeural` / `gu-IN-NiranjanNeural`) with one-click voice preview.
- **Concise AI Spoken Summaries**: Keeps rich markdown and tool outputs in chat while condensing completed task responses into **one crisp spoken sentence** via AI before reading aloud.
- **Privacy-First Wake Word**: `"Hey KAI"` background microphone listening always starts **OFF** on launch unless you explicitly enable opt-in auto-start (`auto_start_wake_word`), and immediately clears on Stop / Emergency Stop (`Ctrl+Shift+X`).
- **Remastered Playable Corner Companion**: Keeps the signature warm orange & cream pixel-art flame-spirit (`32×32` high-DPI supersampled canvas) with cursor-tracking eyes, cozy corner idle animations (sipping chai, juggling embers, stretching), **Ember Catch** corner mini-game, **Solar Overdrive**, and procedural Web Audio chimes.
- **Windows-Native Automation**: Launch/tile/snap apps, inspect Win32/Electron UI + Windows OCR, send verified messages across WhatsApp/Discord/Telegram/Slack/Teams, and bridge prompts to ChatGPT & Antigravity behind confirmation gates.
- **Refined Workspace UI**: Warm-graphite surfaces, consistent typography and a single ember accent across the main window, settings, memory, tasks and companion - with rounded pixel-art mascot rendering, an SVG app icon, reduced-motion support and plain-language error messages.

## First run

1. Download and extract **KAI-Desktop-Windows.zip** from the [latest GitHub release](https://github.com/Ansh-Limbani/Kai/releases/latest).
2. Start `kai-desktop.exe`.
3. Open **Settings → AI & Models** and add an API key (e.g., Anthropic, Groq, Gemini, OpenAI, or OpenRouter).
4. Use **Projects → Add → Browse** to attach a folder. Removing a project only removes it from KAI; it does not delete the folder.

## Build from source

Requirements: Windows 10/11, Python 3.11+, Node.js 20+, Rust, and the .NET 10 SDK.

```powershell
cd D:\kai
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
Push-Location frontend; npm ci; Pop-Location
powershell -ExecutionPolicy Bypass -File tools\Publish-KAI.ps1
```

The local build writes `release\kai-desktop.exe` and `release\KAI-Desktop-Windows.zip`.

## Development checks

```powershell
Push-Location D:\kai\frontend; npx tsc --noEmit; npm run build; Pop-Location
Push-Location D:\kai\backend; .\.venv\Scripts\python.exe -m pytest -v; Pop-Location
dotnet test D:\kai\tests\Kai.Core.Tests\Kai.Core.Tests.csproj --no-restore
cargo check --manifest-path D:\kai\src-tauri\Cargo.toml
```

See [KAI_SPEC.md](KAI_SPEC.md), [DESIGN.md](DESIGN.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [LICENSE](LICENSE).

## License

KAI is released under the [MIT License](LICENSE).
