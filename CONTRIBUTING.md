# Contributing to KAI

We welcome pull requests, Gujarati & Hindi phrase improvements, Windows workflow automations, and mascot animations!

## Development Setup

### Prerequisites
- Windows 10/11
- Python 3.11+ (`D:\kai\backend\.venv`)
- Node.js 20+ & npm
- Rust toolchain (for Tauri v2 desktop wrapper in `src-tauri/`)
- .NET 10 SDK (for `src/Kai.Core` helpers & tests)

### Running Checks Locally

```powershell
# 1. Backend tests (Python)
Push-Location D:\kai\backend; .\.venv\Scripts\python.exe -m pytest -v; Pop-Location

# 2. Frontend type-check & build (React + TypeScript)
Push-Location D:\kai\frontend; npx tsc --noEmit; npm run build; Pop-Location

# 3. .NET core tests
dotnet test D:\kai\tests\Kai.Core.Tests\Kai.Core.Tests.csproj --no-restore

# 4. Tauri Rust shell check
cargo check --manifest-path D:\kai\src-tauri\Cargo.toml
```

## Guidelines
- **Cloud-First / Zero Laptop Heat**: Never schedule heavy local LLM fine-tuning or multi-GB model builds onto the user's laptop GPU/CPU by default; prefer free cloud endpoints (`OpenRouter :free`, `Groq`, `Gemini`, `NVIDIA`, or ChatGPT Desktop) and Google Colab JSONL exports.
- **Safety & Transparency**: Respect permission profiles in `settings` (`confirm_destructive_actions`, `autonomous_mode`) and keep UI overlays click-through (`syncHitRects` in `CompanionApp.tsx`).
- **UI Consistency**: Follow the Obsidian & Solar Ember design tokens defined in `DESIGN.md`.
- **Never commit secrets**: API keys live encrypted via Windows DPAPI in `%APPDATA%\KAI\`, never in repo files.
