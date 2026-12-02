# KAI Product Specification

KAI is a living Windows desktop AI companion and agent combining:
1. **Main KAI Application** (`#main` window): Conversational workspace with SQLite persistence, projects, search, attachments, Markdown/code blocks, streaming LLM output, Task Activity Cards, Memory Manager, and live Settings.
2. **Floating Desktop Companion** (`#companion` window): Transparent always-on-top overlay with an original warm orange & cream pixel-art flame-spirit mascot (`32×32` sprite grid, 10 expressive animation states), click-through hit-testing, multi-monitor drag & persistence, dynamic status bubble reflecting real KAI tasks, compact mini-chat drawer, and right-click menu.

## Voice & Privacy Contract
- The microphone is **never** activated silently without explicit user enablement (`voice.background_listening = false` by default, or user-initiated Push-to-Talk).
- Active microphone state is visibly displayed in the main top bar, companion badge, and status bubble.
- `"Hey KAI"` wake word supports standalone wake + follow-up command or inline commands (`"Hey KAI, open my Needora project."`) plus speech interruption and mute controls.

## Safety & Verification Contract
- Destructive shell commands are strictly blocked.
- File copies/moves/renames verify destination existence and byte sizes before reporting completion and never overwrite silently.
- External UI automation (Antigravity prompt placement, typing, hotkeys, window close, shell commands) passes through permission checks and interactive confirmation/review gates.
- Emergency Stop (`Ctrl+Shift+X` or UI/Tray Stop All) immediately cancels active runs, pending confirmations, tasks, and audio playback.
