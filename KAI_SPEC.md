# KAI remembered product brief

KAI is a native Windows desktop companion, not a website. It lives as a small animated vector pet near the bottom-right of the desktop and can expand into a full workspace. The pet is rendered from live WPF controls, not a pasted image.

## Voice behavior

- Windows starts KAI in listening mode when the app is running.
- The wake phrase is `Hey Kai`.
- After the wake phrase, KAI accepts one spoken command, speaks a short acknowledgement, executes or confirms the action, then returns to idle.
- A visible listening state and a stop/cancel phrase are always available.
- Text entry remains available as a fallback for noisy microphones or testing.

## Requested command families

- Open applications and URLs, including ChatGPT, WhatsApp, and Antigravity; minimize, maximize, restore, or request close for visible windows by title.
- Copy a chosen project file between drives such as D: and C:, with confirmation and no overwrite.
- Plan multi-step tasks, verify results, and keep a persistent task history.
- Use Groq, NVIDIA, or OpenRouter through a user-selected model and DPAPI-protected API key.
- Work with browser and IDE workflows when an explicit adapter exists.
- Run continuously in the background through a Windows startup entry, with a tray icon and `Hey Kai` listener active even when the pet panel is hidden.
- Let the user choose app-launch, file, and browser capabilities from a permission center; external communication remains confirmation-gated and Windows/UAC boundaries are never silently bypassed.

## Safety contract

KAI must not claim to have typed, sent, called, uploaded, deleted, or changed something when the adapter is not present. File copies and other externally consequential actions require confirmation. Unsupported or destructive commands are blocked. After explicit confirmation, the Antigravity adapter may place text and activate an accessible Send/Run control; if that control is unavailable, it reports that the prompt was not submitted. ChatGPT typing never submits automatically. WhatsApp reports only when its call control was activated and does not claim that the call connected.

## Current implementation

The compact animated vector pet UI, wake gate, speech recognition/TTS hooks, automatic recognizer recovery, tray/background mode, task journal, safe local executor, provider adapters, validated AI planner, DPAPI settings, permission center, startup option, ChatGPT/WhatsApp launch actions, and test suite are implemented. Antigravity has a conservative Windows UI Automation adapter that can place a prompt in an accessible editor without submitting it. ChatGPT has the same non-submitting composer adapter for commands that explicitly request typing. WhatsApp has a guarded search/select/call-control adapter; it reports that the call request was activated but does not claim that the call connected.
