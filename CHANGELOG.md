# Changelog

All notable changes to KAI Desktop are documented in this file.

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
