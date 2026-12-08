# Changelog

All notable changes to KAI Desktop are documented in this file.

## [1.2.0] - 2026-12-08

### Fixed & Added
- **Self-Contained Portable Backend Runtime**: Replaced the non-portable `.venv` copy in release builds with a relocatable standalone CPython 3.11 runtime (`tools/Build-PortableBackend.ps1` and `tools/build_portable_backend.py`) plus bundled `pywin32` DLLs so chat, voice, settings, and all buttons work out of the box on every PC/laptop without Python installed.
- **Cross-Platform Desktop Support**: Guarded Windows-only Win32/registry/UIA modules across Rust (`src-tauri`) and Python (`kai_backend`) and added macOS & Linux support for backend launching, audio playback (`afplay`/`ffplay`/`mpg123`), URL/app opening, and folder dialogs. Multi-OS desktop release builds (Windows, macOS, Linux; not Android/iOS) added to `.github/workflows/release.yml`.
- **Microphone & Speaker Permission Prompts**: Added `/api/voice/health`, `/api/voice/test-mic`, Windows Microphone Privacy ConsentStore detection, interactive Microphone & Speaker Permission dialog in Main Studio, inline permission prompt in the Companion overlay, and one-click OS Privacy/Sound settings launch (`open_os_permission_settings`).
- **Windows TTS COM Thread Safety**: Initialized/uninitialized COM (`pythoncom.CoInitialize`) on TTS background threads and voice enumeration to eliminate SAPI5 `0x80010108` crashes and silent TTS failures, and verified WinMM MCI playback return codes.
- **Windows Installer & Microsoft Store MSIX**: Updated `tauri.conf.json` to bundle `backend/` into NSIS (`KAI-Setup-Windows-x64.exe`), and added `packaging/msix/AppxManifest.xml.template`, `tools/generate_store_assets.py`, `tools/Build-MSIX.ps1`, and `docs/MICROSOFT_STORE_PUBLISH.md` to build Microsoft Store `.msix` packages (`KAI-Desktop-Windows-x64.msix`).

## [Unreleased]

### Added
- **Intent Evaluation Harness**: `eval/intent_corrections.jsonl` with 38 curated English/Gujarati/Hindi and romanized cases, plus `python -m kai_backend.eval_intent` for per-label recall and mistake reporting. A pytest gate enforces ≥90% text accuracy and ≥85% correction recall. This measures text hints only, not audio accuracy.
- **Per-Tool Verification Registry**: post-conditions are now checked by registered verifiers instead of trusting `ok: true`. Writes compare file content, copies compare SHA-256 hashes, moves/renames require the source to be gone, archives are opened to prove readability, extraction requires files on disk, and shell/unknown tools stay unverified without independent proof.
- **Durable Reminders**: timers now store their absolute due time and re-arm when KAI restarts. Overdue reminders fire once on the next launch; reminders older than seven days expire. Cancelling a task marks its timer cancelled, and fired/failed/expired states are recorded.
- **Transient-Failure Retry**: idempotent read-only tools retry timeouts, busy devices, rate limits, and connection resets up to three times with exponential backoff (0.5s, 1s). Side-effecting tools are never retried. Records carry the attempt count and a `tool_call_retried` event is broadcast for observability.
- **Archive & Duplicate Tools**: `find_duplicates` groups byte-identical files by SHA-256 (skipping build/dependency folders, reporting wasted space), `compress_archive` creates `.zip`/`.tar`/`.tar.gz` without overwriting, and `extract_archive` refuses path-traversal entries. All wired into tool schemas, permissions, risk tiers, and multilingual routing keywords.
- **GPU Monitoring**: `get_system_info` now reports NVIDIA utilization, VRAM usage, and temperature via `nvidia-smi`. If the driver or command is unavailable, it says so explicitly rather than returning placeholder numbers.
- **Risk-Tiered Safety**: every tool is classified low/medium/high/critical with argument-based escalation (force/overwrite, Windows system paths, blocked shell fragments). Critical operations are refused with a `confirmation_blocked` event and an audit record even when autonomous mode is on. Confirmation dialogs display the risk level, and the UI shows a "Blocked for safety" notice.
- **Secret Redaction**: passwords, OTPs, PINs, API keys, bearer tokens, and card numbers are replaced with `[REDACTED]` before chat messages or memory rows are persisted. Handles English, Gujarati, and Hindi phrasing plus common token formats (`sk-…`, `ghp_…`, `AIza…`, JWTs, AWS keys). Normal commands are left untouched.
- **Microphone Recovery**: the capture loop is now supervised — if the input device is unplugged, busy, or PortAudio raises, KAI reconnects with bounded backoff (0.6s → 5s) instead of turning voice off until a manual restart. VAD state resets on reconnect, so stale partial audio can't be executed.
- **Document Reading**: `read_document` tool extracts text from Word `.docx` (standard library only), PDF (optional `[docs]` extra), and text/Markdown/code files. Returns page/character counts, truncates safely, and reports image-only or unsupported files explicitly instead of pretending to read them.
- **Post-Condition Verification for Multi-Action Tasks**: `backend/kai_backend/verification.py` checks real effects instead of trusting `ok: true` — file writes/copies/moves are confirmed on disk, app launches require a confirmed window, and explicit tool verification flags are honoured. Multi-action batches now pass through VERIFYING; zero verified actions marks the task FAILED, partial verification marks it BLOCKED with the counts, and only a fully verified batch completes.
- **Task Pause / Resume**: `pause_task`, `resume_task` tools and `/api/tasks/{id}/pause|resume` endpoints. Long-running sub-workers block at explicit `wait_if_paused()` checkpoints between reasoning steps, so a pause is cooperative rather than an abrupt kill; resuming continues from the same step. Cancelling a paused task releases the gate and surfaces `TaskCancelledError`.
- **Explicit Task State Machine**: `verifying`, `needs_approval`, `paused`, and `blocked` states alongside the existing `in_progress`/`completed`/`failed`/`cancelled`. `begin_verification()` transitions into VERIFYING before completion; `mark_needs_approval()` parks risky work until `resolve_approval()`; denial becomes `blocked` with a visible reason. Completed tasks record untouched steps as `skipped` instead of falsely marking them done.
- **Task Card Controls**: pause/resume buttons and status-specific badges/icons for verifying, waiting-for-approval, paused, blocked, and skipped steps.
- **Local-First Speech Recognition**: new optional `faster-whisper` provider (`backend/kai_backend/voice/local_asr.py`). Fully offline transcription with lazy model loading, CUDA float16 when a GPU is present and CPU int8 otherwise, explicit failure reporting, and automatic fallback to the existing cloud/keyless/Vosk/Windows chain. Enable via `voice.stt_engine = "local"`; install with `pip install -e "backend[local-asr]"`. The core install is unchanged when the extra is absent.
- **Model Size Selection**: `voice.local_stt_model` (tiny → large-v3) in Settings → Voice, with guidance that Gujarati/Hindi quality is best at medium/large-v3.
- **ASR Evaluation Harness**: `python -m kai_backend.voice.benchmark --manifest eval/manifest.jsonl` measures corpus WER/CER/latency per language from real WAV clips, records failures instead of aborting, and writes JSON results. No scores are committed because no licensed corpus is bundled.
- **Correction-Aware Conversation Context**: Multilingual detection of user corrections ("no, I meant…", "…બદલે", "…bajay", "change it to…", "that's not what I asked") and a `[User Correction]` system-prompt block that anchors the previous instruction plus recent targets, so revisions are not treated as unrelated requests.
- **Intent Hint Layer**: `backend/kai_backend/intent.py` classifies corrections, cancellations, confirmations, questions, and commands across English/Gujarati/Hindi (native and romanized) with 30 unit tests.
- **Operational Status States**: `transcribing`, `understanding`, `planning`, `executing`, `verifying`, `waiting_approval`, `paused` added to the UI state model; tool execution now broadcasts `executing`, and speech recognition broadcasts `transcribing`.
- **Live Hero Status Chip**: the home header now reflects the real companion state (Listening, Transcribing, Thinking, Executing, Waiting for approval, …) with state-specific tone and the current message as tooltip.
- **Mid-Clause Utterance Continuation**: When a finalized transcript still sounds unfinished ("...and", "...અને", "...और", trailing comma/ellipsis, dangling preposition/determiner), KAI now holds the audio for a configurable window (default 2.6 s) instead of executing a partial command. If the user resumes, the held audio is merged and transcribed as one complete utterance; if the window expires, the held text executes so nothing is silently lost.
- **Live Partial Transcription**: In-progress speech is transcribed and shown in the chat header (`voice_partial_transcript`) on a throttle. Partials are display-only and are never dispatched as commands. Toggle: `voice.partial_transcripts`.
- **Configurable Endpointing**: `voice.silence_tolerance_ms` (default 880 ms) and `voice.max_utterance_seconds` (default 20 s), exposed in Settings → Voice with explanatory sliders.
- **Duplicate Utterance Suppression**: Identical final transcripts repeated within 2.5 s are ignored with a visible status, preventing double execution from overlapping STT windows.
- `backend/kai_backend/voice/utterance.py`: pure, tested helpers for clause-completeness detection (English/Gujarati/Hindi + romanized), word-level overlap merging, and dedupe keys.
- `docs/IMPLEMENTATION_CHECKLIST.md`: audited phase tracker with verified status and known limits.

### Security
- **Shell Policy Hardening**: blocks encoded/obfuscated PowerShell (`-EncodedCommand`, `IEX`, `FromBase64String`, hidden-window launches), registry modifications, service creation/deletion, scheduled-task creation, local account/group changes, and WMI process creation. Multi-word patterns are boundary-anchored so ordinary commands (`git status`, `--encoding utf-8`, paths containing `disc create`) are not false positives. Blocked commands are critical-risk and refused even in autonomous mode.
### Changed
- **Microphone Picker UX**: the settings list can be refreshed, shows a scanning state, preserves a saved device that is temporarily undetected, and surfaces enumeration errors instead of silently showing an empty dropdown. No microphone is opened by the picker.
- Voice command execution now funnels through one path (`_execute_or_hold` → `_execute_command`) so wake-window and wake-word-gated commands share dedupe, holding, and transcript broadcasting behavior.
- Wake-word follow-up window stays open while a mid-clause utterance is held, so resumed speech is not rejected by the wake gate.

### Tests
- Added `backend/tests/test_utterance.py` (27 tests). Backend suite: **84 passed**.

## [v1.1.0] - 2026-12-07

### Added
- **Anthropic Claude Provider**: Added first-class `Anthropic` (`claude-sonnet-4-6`, `claude-haiku-4-5`, `claude-opus-4-6`, `claude-sonnet-4-5`) support across model selection, connection testing, fallback routing, and streaming tool calls.
- **AI-Condensed Spoken Summaries**: Long responses and completed multi-step task results are automatically summarized by AI into one concise spoken sentence (`voice.summarize_long_speech`, enabled by default) while preserving full markdown and tool cards in chat.
- **Gujarati Voice Understanding & Speaking (`ગુજરાતી`)**:
  - Bundled pre-trained zero-GPU Gujarati intent classifier (`83.3%` validation accuracy across 24 tool classes) out of the box.
  - Added Gujarati voice phrase trainer (`Teach Custom Gujarati / Gujlish Voice Phrase`) and one-click Gujarati neural TTS test (`gu-IN-DhwaniNeural` / `gu-IN-NiranjanNeural`).
  - Expanded Gujarati/Gujlish ASR phonetic repairs, Devanagari-bleed recovery, and wake-word variants.
- **Remastered Playable Corner Companion**:
  - High-DPI supersampled `32×32` flame-spirit rendering with spring-damped squash-and-stretch physics, cursor-tracking pupils, solar halo glow, and particle bursts.
  - Cozy corner idle micro-behaviors (sipping chai, juggling sparks, peeking, flame stretch).
  - **Ember Catch** corner mini-game, combo counter, **Solar Overdrive** mode, instant Screen Eye button, and procedural Web Audio mascot chirps.
- **Open-Source Readiness**: Added GitHub issue/PR templates, `CHANGELOG.md`, aligned portable release ZIP naming (`KAI-Desktop-Windows.zip`), and Tauri Rust CI check.

### Fixed
- **Wake-Word Auto-Enable Bug**: Stopped `"Hey KAI"` background microphone listening from auto-starting on boot unless the explicit opt-in `voice.auto_start_wake_word` setting is enabled; fixed `stop_background_listening()` and `emergency_stop` so `background_listening = false` persists cleanly in SQLite and syncs across windows.
- **Voice & State Sync Fixes**: Fixed duplicate STT Devanagari bleed check, added live `mic_level` telemetry during Push-to-Talk capture, guarded legacy `Kai.Desktop` constructor against silent mic activation, and removed duplicate WebSocket event branch in `MainApp.tsx`.
