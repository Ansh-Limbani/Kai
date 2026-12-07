# KAI Product Specification

KAI is a living Windows desktop AI companion and agent combining:
1. **Main KAI Studio (`#main` window)**: Conversational workspace with SQLite persistence, project folders, search, file/image attachments, Markdown/code rendering, streaming LLM output (including Anthropic Claude, Groq, Gemini, OpenAI, NVIDIA, OpenRouter, Ollama, and Custom endpoints), parallel sub-worker Task Activity Cards, Memory Manager, Gujarati Voice & NLU Training Studio, and live Settings.
2. **Floating Desktop Companion (`#companion` window)**: Transparent always-on-top overlay anchored cleanly on screen with the signature warm orange & cream pixel-art flame-spirit mascot (`32×32` remastered high-DPI sprite, reactive pupils, audio-reactive halo, cozy corner idle behaviors, Ember Catch mini-game, Solar Overdrive mode, Web Audio chirps, click-through hit-testing, multi-monitor drag & persistence, dynamic status bubble, compact mini-chat drawer, and right-click menu).

## Voice & Privacy Contract
- The microphone is **never** activated silently or automatically at startup without explicit opt-in:
  - `voice.background_listening` defaults to `false` and resets to `false` on startup unless `voice.auto_start_wake_word` is explicitly set to `true`.
  - Stopping background listening or triggering Emergency Stop (`Ctrl+Shift+X`) immediately stops capture, persists `background_listening = false`, and broadcasts synchronized `voice_status` and `settings_updated` events across all windows.
- Active microphone state is visibly displayed in the Studio top bar, companion badge, and status bubble.
- `"Hey KAI"` wake word supports standalone wake + follow-up command, inline commands (`"Hey KAI, open my project."`), Gujarati/Hindi wake phrases, speech interruption (barge-in), and mute controls.

## Concise Spoken Reply Contract
- Full responses (including tool details, code blocks, and Markdown) remain visible in chat.
- When `voice.summarize_long_speech` is enabled (default `true`) and a task/tool run completes or the reply exceeds concise spoken length, KAI summarizes the outcome via fast AI (with deterministic local fallback) into **one crisp, natural spoken sentence** in the user's active language (English, Gujarati `ગુજરાતી`, or Hindi `हिन्दी`) before speaking aloud.

## Gujarati Voice Understanding & Speaking Contract
- **Understanding**: Native Gujarati (`gu`) and Gujlish (`gujlish`) voice capture uses Whisper (`language="gu"` with pure Gujarati glossary prompts and zero Devanagari bleed), zero-key `gu-IN` fallback, phonetic ASR slip repair, trilingual lexicon lookup, morphological normalization, and a shipped zero-GPU Gujarati intent classifier (`gujarati_local_numpy_linear`) trainable from built-in seeds, web corpora, and custom user voice phrases.
- **Speaking**: Gujarati/Gujlish replies and spoken task summaries automatically select natural Gujarati neural voices (`gu-IN-DhwaniNeural` / `gu-IN-NiranjanNeural`), clean non-verbal punctuation/markdown, and preserve authentic Gujarati pronunciation.

## Safety & Verification Contract
- Destructive shell commands are strictly blocked.
- File copies/moves/renames verify destination existence and byte sizes before reporting completion and never overwrite silently.
- External UI automation passes through permission checks and interactive confirmation/review gates.
- Emergency Stop (`Ctrl+Shift+X` or UI/Tray Stop All) immediately cancels active runs, pending confirmations, tasks, microphone listening, and audio playback.
