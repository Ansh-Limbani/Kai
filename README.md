# KAI Desktop

KAI is a Windows desktop AI companion with a multilingual chat studio, a floating companion, project-aware conversations, parallel task workers, and safe Windows automation.

## Download

For the easiest install, open the [latest GitHub release](https://github.com/Ansh-Limbani/Kai/releases/latest) and download **KAI-Desktop-Windows.zip**. Extract it to a folder and run `kai-desktop.exe`.

The ZIP is portable. It includes the desktop shell and its Python backend, so you do not need to clone the repository or install Python. Windows WebView2 is required; it is already included with current Windows 10/11 systems.

## What is included

- Studio chat with English, Gujarati, Hindi, Gujlish, and Hinglish support
- Floating always-on-top companion with tray controls and global shortcuts
- Project sidebar with a native folder picker
- Add or remove only the folders you choose; KAI does not auto-register workspace folders
- Parallel sub-workers for compound tasks
- Windows UI automation, OCR, speech, messaging, and cloud-provider integrations
- Local encrypted settings and API-key storage

## First run

1. Download and extract the latest Windows ZIP.
2. Start `kai-desktop.exe`.
3. Open Settings and add an API key for the provider you want to use.
4. Use **Projects → Add → Browse** to attach a folder. Removing a project only removes it from KAI; it does not delete the folder.

## Build from source

Requirements: Windows 10/11, Python 3.11, Node.js 20+, Rust, and the .NET 10 SDK.

```powershell
cd D:\kai
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e backend
Push-Location frontend; npm ci; Pop-Location
powershell -ExecutionPolicy Bypass -File tools\Publish-KAI.ps1
```

The local build writes `release\kai-desktop.exe` and `release\KAI-Desktop-Windows.zip`.

## Development checks

```powershell
cd D:\kai\frontend; npm ci; npm run build
cd D:\kai\backend; ..\.venv\Scripts\python.exe -m pytest -v
cd D:\kai; dotnet test tests\Kai.Core.Tests\Kai.Core.Tests.csproj --no-restore
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [LICENSE](LICENSE).

## License

KAI is released under the MIT License.
