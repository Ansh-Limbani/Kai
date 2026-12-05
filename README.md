<div align="center">

# KAI — Multilingual Windows AI Companion & Parallel Agent

**Speak or type in English, ગુજરાતી (Gujarati / Gujlish), or हिन्दी (Hindi / Hinglish).**  
Split compound commands across concurrent flash sub-workers, automate ChatGPT &rarr; Antigravity coding loops, operate Windows apps hands-free, and interact with a playable pixel-art desktop spirit &mdash; engineered for **zero local GPU heat** via cloud-first intelligence.

[![CI](https://github.com/Ansh-Limbani/Kai/actions/workflows/ci.yml/badge.svg)](https://github.com/Ansh-Limbani/Kai/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-amber.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](backend/pyproject.toml)
[![React 19 + Tauri v2](https://img.shields.io/badge/UI-React%2019%20%2B%20Tauri%20v2-orange.svg)](frontend/package.json)

[Screenshots](#screenshots) &bull; [Why KAI](#why-kai) &bull; [Architecture](docs/ARCHITECTURE.md) &bull; [Quick Start](#quick-start) &bull; [Security](SECURITY.md)

</div>

---

## Screenshots

<table>
  <tr>
    <td width="50%">
      <strong>Playable Hero Studio (Solar Ember &amp; Obsidian UI)</strong><br/>
      <img src="docs/screenshots/kai-studio-hero.png" alt="KAI Studio Hero with Playable Pixel Mascot" />
    </td>
    <td width="50%">
      <strong>Live Gujarati Multi-Task Sub-Worker Execution</strong><br/>
      <img src="docs/screenshots/kai-gujarati-parallel-chat.png" alt="Gujarati Parallel Sub-Workers Conversation" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>Zero-Heat Cloud Self-Training Studio</strong><br/>
      <img src="docs/screenshots/kai-settings-studio.png" alt="Cloud-Only Gujarati & Hindi Self-Training Settings" />
    </td>
    <td width="50%">
      <strong>Synchronized Task Journal &amp; Step Telemetry</strong><br/>
      <img src="docs/screenshots/kai-tasks-journal.png" alt="KAI Task Activity Journal" />
    </td>
  </tr>
</table>

<p align="center">
  <strong>Always-On-Top Click-Through Desktop Companion (<code>#companion</code>)</strong><br/>
  <img src="docs/screenshots/kai-companion-overlay.png" width="460" alt="KAI Floating Companion Widget" />
</p>

---

## Why KAI

Desktop assistants traditionally fail on real-world multilingual Windows workflows in two places: single-threaded blocking tool loops and noisy English-only speech/NLU pipelines. KAI solves both at systems level:

1. **Parallel Sub-Worker Decomposition (`dispatch_subworkers`)**  
   Compound orders like *"Open Chrome, read my screen via OCR, and research open-source AI news"* split automatically into concurrent workers while preserving a shared mutex lock across GUI focus operations (`UI_SERIALIZED_TOOLS`) so workers never fight over active windows.
2. **279,908-Entry Trilingual Dictionary + Stemmer (`lexicon.py`)**  
   Syncs open Gujarati (`GujaratiLexicon`), Hindi (`English-Hindi Dictionary`), and English (`FrequencyWords`) datasets (`149,576` ranked vocabulary words + bidirectional translations) into a fast indexed local SQLite store. Fuels offline `lookup_dictionary`, morphological stemming (`indic_word_stems`), live NLU gloss injection, and Whisper transcript protection.
3. **Gujarati, Hindi & Code-Switched NLU (`multilingual.py`)**  
   Detaches glued Indic postpositions (`મમ્મીને`, `વોટ્સએપમાં`, `ધર્મને`) safely without mangling verb participles, normalizes Gujarati/Devanagari numerals (`૫` &rarr; `5`), selects domain-relevant tool schemas across 50+ Windows actions (`select_tools_for_query`), and routes Gujarati/Hindi turns cleanly to fluent cloud models (`Groq / qwen/qwen3.8-27b`, `openai/gpt-oss-120b`, Gemini, OpenRouter `:free`) with automatic `HTTP 429` fallback.
4. **Zero-Heat Cloud Self-Training Studio (`training.py`)**  
   Bootstraps `504` validated multilingual examples (`gu`, `gujlish`, `hi`, `hinglish`, `en`) by distilling from cloud API teachers or free **ChatGPT Desktop** sessions, hot-reloads semantic retrieval immediately, and exports ChatML `.jsonl` + Google Colab QLoRA scripts &mdash; keeping laptop CPU/GPU thermals cool.
5. **Real Cross-App Automation & Safety Verification**  
   Includes ChatGPT &rarr; Antigravity code-prompt bridging, WhatsApp & Discord messaging, Windows UIA/OCR vision fallback, native `SendInput` & window tiling, shell safety blocklists, and Windows DPAPI secret storage.

---

## Architecture Overview

Detailed design specs live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [KAI_SPEC.md](KAI_SPEC.md), and [DESIGN.md](DESIGN.md).

```text
D:\kai
├── .github/workflows/ci.yml        # Automated Frontend, Python, and .NET CI checks
├── backend/
│   ├── kai_backend/
│   │   ├── ai_orchestrator.py      # Streaming agent loop, fluent Indic routing, anti-hallucination
│   │   ├── subworkers.py           # Compound task splitting & parallel execution
│   │   ├── multilingual.py         # EN / GU / HI / Gujlish / Hinglish NLU & postposition handling
│   │   ├── lexicon.py              # 279k-entry trilingual dictionary sync & stemmer
│   │   ├── training.py             # Cloud teacher distillation, retrieval index & ChatML exporter
│   │   ├── voice/                  # Conditioned Whisper v3 STT, phonetic repair, script-aware TTS
│   │   └── tools/                  # Windows UIA, OCR, apps, messaging, ChatGPT & Antigravity bridges
│   └── tests/                      # 47 automated backend integration & unit tests
├── frontend/src/
│   ├── mascot/KaiMascotCanvas.tsx  # Playable 36x36 pixel flame-spirit character (10 moods + reactions)
│   ├── companion/CompanionApp.tsx  # Click-through transparent Tauri overlay + hover Play Dock
│   ├── main_app/                   # Studio chat, Task Journal, Memory, Cloud Self-Training settings
│   └── shared/kaiHumor.ts          # Multilingual witty quips, jokes, and reaction lines
├── src-tauri/                      # Tauri v2 Rust desktop shell, hit-testing, hotkeys, tray
├── src/Kai.Core/                   # .NET 10 core automation library
├── tests/Kai.Core.Tests/           # 40 .NET unit tests
└── tools/Publish-KAI.ps1           # Production packager building release/kai-desktop.exe
```

---

## Quick Start

### Prerequisites
- Windows 10 or 11
- Python 3.11+ (`backend/.venv`)
- Node.js 20+ & npm
- Rust toolchain (for `src-tauri`) & .NET 10 SDK (for `src/Kai.Core`)

### 1. Run All Verification Suites

```powershell
# Python backend suite (47 tests)
D:\kai\backend\.venv\Scripts\python.exe -m pytest D:\kai\backend\tests -v

# Frontend TypeScript check & production build
Push-Location D:\kai\frontend; .\node_modules\.bin\tsc.cmd --noEmit; npm run build; Pop-Location

# .NET core suite (40 tests)
dotnet test D:\kai\tests\Kai.Core.Tests\Kai.Core.Tests.csproj --no-restore
```

### 2. Sync Offline Trilingual Dictionaries (Optional Live Update)

```powershell
D:\kai\backend\.venv\Scripts\python.exe -c "import asyncio, sys; sys.path.insert(0, 'backend'); from kai_backend.lexicon import TrilingualLexicon; print(asyncio.run(TrilingualLexicon().sync_online_dictionaries())['entries_total'])"
```

### 3. Build Standalone Desktop Binary

```powershell
powershell -ExecutionPolicy Bypass -File D:\kai\tools\Publish-KAI.ps1
```

---

## Security & Open-Source Governance

- API keys are stored encrypted via Windows DPAPI (`CurrentUser` scope) inside `%APPDATA%\KAI\` &mdash; never in repo files. See [.env.example](.env.example) and [SECURITY.md](SECURITY.md).
- Contributions welcome! Read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Licensed under the [MIT License](LICENSE).
