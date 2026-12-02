# KAI Windows Desktop Assistant

KAI is a native WPF Windows MVP built in `D:\kai`. It provides a bottom-right assistant window, an opt-in Windows-startup entry, offline Windows speech recognition/TTS hooks, DPAPI-protected provider settings, and a safety-first local action engine.

## Current capabilities

- KAI starts its microphone listener automatically when launched; say `Hey Kai` to wake it. The button can stop and restart listening.
- `open <application>` and `open https://...` use Windows shell launching; installed packaged apps are resolved from the Windows Start Apps catalog when needed.
- `minimize`, `maximize`, `restore`, and confirmation-gated `close` commands can target visible windows by title.
- Local voice controls include `help`, `status`, `show yourself`, and `cancel` without needing a provider key.
- `copy <source> to <destination>` requires explicit confirmation and refuses missing or same-file paths.
- Unknown or destructive commands are blocked instead of guessed.
- Provider settings support Groq, NVIDIA, and OpenRouter model/API-key storage. The provider client is ready for the planner integration, but local verified actions do not require a key.
- With a configured provider key, unknown natural-language commands are sent through a strict JSON planner. Only an allow-listed action schema can come back, and copy/Antigravity actions still require confirmation.
- Antigravity requests use the configured provider to compose an implementation prompt before placing it in the editor; if the provider is unavailable, KAI falls back to the spoken request and says what happened.
- Antigravity opens through a Windows UI Automation adapter. After confirmation, KAI places the requested prompt and activates an accessible Send/Run control when available; otherwise it reports that the prompt was not submitted.
- ChatGPT commands that explicitly request typing can place text into an accessible composer without submitting it. If the browser does not expose a usable composer, KAI reports that nothing was entered.
- KAI has a tray/background mode. The current Windows sign-in entry starts `D:\kai\release\Kai.Desktop.exe --background`; the pet panel can be reopened from the tray icon.

## Build and run

```powershell
dotnet build .\src\Kai.Desktop\Kai.Desktop.csproj
dotnet run --project .\src\Kai.Desktop\Kai.Desktop.csproj
dotnet test .\tests\Kai.Core.Tests\Kai.Core.Tests.csproj
```

The stable release output is written to `D:\kai\release`.

The publisher also creates a `KAI` shortcut in the current user's Start Menu.

To safely rebuild and restart the background release after source changes, run `powershell -ExecutionPolicy Bypass -File .\tools\Publish-KAI.ps1` from `D:\kai`.

This is an MVP, not a claim of unrestricted autonomous control. WhatsApp calling uses a guarded UI adapter and reports only that the call request control was activated; KAI does not claim that the call connected.
