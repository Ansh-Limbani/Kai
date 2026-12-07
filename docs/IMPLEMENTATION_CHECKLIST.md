# KAI Implementation Checklist

Living status of the full-companion transformation. Updated **2026-12-07**.

Legend: **[x]** implemented and covered by automated tests · **[~]** implemented but
partially verified or with known limits · **[ ]** not implemented yet.

This file exists so work can resume after a context reset without repeating the audit.

---

## Phase 1 — Repository audit (complete)

| Area | Location | State |
| --- | --- | --- |
| Audio capture / VAD / endpointing | `backend/kai_backend/voice/engine.py` | [x] |
| STT (local faster-whisper, Groq Whisper large-v3/turbo, OpenAI Whisper, Vosk, Windows SR) | `voice/engine.py`, `voice/local_asr.py` | [x] |
| Multilingual repair / Gujlish / Hinglish normalization | `voice/transcript_repair.py`, `multilingual.py`, `lexicon.py` | [x] |
| Gujarati intent classifier (bundled, 83.3% validation) | `backend/kai_backend/data/kai_gujarati_intent_model.json`, `training.py` | [x] |
| TTS (Edge neural + SAPI fallback, Gujarati voices) | `voice/engine.py` | [x] |
| Windows automation (apps, files, UIA, system, workflows) | `backend/kai_backend/tools/` | [x] |
| Task orchestration + verification | `backend/kai_backend/tasks.py`, `subworkers.py`, `verification.py` | [x] |
| Permissions / confirmation / audit / emergency stop | `backend/kai_backend/security.py` | [x] |
| Memory (conversations, tasks, preferences) | `database.py`, `memory.py` | [x] |
| UI (main app, settings, corner companion) | `frontend/src/` | [x] |
| Mascot (identity preserved) | `frontend/src/mascot/KaiMascotCanvas.tsx` | [x] |

---

## Phase 2 — Speech pipeline rebuild (this increment)

- [x] Adaptive noise floor and pre-roll (existing, audited).
- [x] Configurable endpoint silence: `voice.silence_tolerance_ms` (default 880 ms).
- [x] Brief-start patience (18% extra silence for utterances under 1.35 s).
- [x] **Mid-clause continuation**: if a finalized transcript ends like an unfinished
      clause (`...and`, `...અને`, `...और`, trailing comma/ellipsis, dangling
      preposition/determiner across English/Gujarati/Hindi), the audio is held for
      `voice.continuation_pause_ms` (default 2.6 s) instead of executing.
- [x] **Resume merge**: if the user keeps speaking inside that window, the held audio
      is prepended to the new capture and the combined utterance is transcribed once.
- [x] Held utterances are never silently dropped: when the window expires they are
      executed (with the original text) rather than lost.
- [x] **Duplicate suppression** for identical final transcripts repeated within 2.5 s
      (guards overlapping STT and self-echo), with a visible status message.
- [x] **Live partial transcription** (`voice.partial_transcripts`, default on),
      broadcast as `voice_partial_transcript`; partials are display-only and are
      never dispatched as commands.
- [x] Hard utterance cap: `voice.max_utterance_seconds` (default 20 s).
- [x] Wake-word follow-up window stays open while a mid-clause utterance is held.
- [x] **Microphone recovery**: a capture supervisor restarts the audio stream after
      device interruptions with bounded backoff, instead of disabling voice until a
      manual restart. VAD state is reset on reconnect so a half-heard sentence is
      not executed from stale buffers.
- [x] Pure helpers isolated in `voice/utterance.py` (completeness, overlap merge,
      dedupe key) with unit coverage.

Evidence: `backend/tests/test_utterance.py` (27 tests) + full backend suite **122 passed**.

### Local-first ASR provider (new)

- [x] `backend/kai_backend/voice/local_asr.py`: lazy, thread-safe
      `faster-whisper` wrapper. Nothing is imported or downloaded until the first
      transcription. Auto-selects CUDA float16 when ctranslate2 reports a GPU,
      otherwise CPU int8; explicit `device`/`compute_type` overrides supported.
- [x] `voice.stt_engine = "local"` runs fully offline; `"auto"` prefers local when
      the optional extra is installed and falls back to the existing chain
      (Groq → OpenAI → Vosk → Windows SR) on any failure. Failures are reported as
      `voice_error` instead of being swallowed.
- [x] `voice.local_stt_model` (tiny/base/small/medium/large-v3) selectable in
      Settings; default `small`.
- [x] Optional dependency: `pip install -e "backend[local-asr]"`. Core install and
      cloud/keyless paths are unaffected when the extra is absent.
- [x] `backend/kai_backend/voice/benchmark.py`: repeatable WER/CER/latency harness
      over a JSONL manifest of real WAV clips, with per-language aggregation and
      failure counting. **No scores are committed** — numbers only exist once real
      audio is supplied.

### Known limits

- [ ] Partial transcripts are periodic re-transcriptions (~1.9 s throttle), not
      token-streaming ASR. A true streaming decoder (faster-whisper / Indic
      streaming) is still pending.
- [~] Local ASR is integrated and unit-tested with a fake model, but no accuracy
      numbers are claimed: the benchmark must be run on this machine with real
      Gujarati/Hindi/English audio, and the model download is left to the user.
- [~] The `...and` heuristic is language-tail based; idiomatic mid-sentence pauses
      without a connective still finalize after the configured silence. Tunable via
      settings.

---

## Phase 3 — Understanding and context

- [x] Conversation history passed to the orchestrator; follow-up window after
      wake word.
- [x] Intent/tool routing with Gujarati/Hindi normalization and tool schema.
- [x] **Explicit correction context**: multilingual detection of corrections
      ("no, I meant…", "…બદલે", "…bajay", "change it to…") and a
      `[User Correction]` system-prompt block that anchors the previous
      instruction, so a correction is treated as a revision, not a new request.
- [x] Coarse intent classification (`correction` / `cancellation` / `confirmation` /
      `question` / `command`) in `backend/kai_backend/intent.py`, with tests.
- [ ] Full structured intent taxonomy is still LLM-driven; the hint layer does not
      route or block on its own.
- [x] **Correction evaluation set**: `eval/intent_corrections.jsonl` (38 curated
      English/Gujarati/Hindi + romanized cases) and
      `python -m kai_backend.eval_intent` report per-label recall and mistakes.
      A pytest gate fails if overall text accuracy drops below 90% or correction
      recall below 85%. This is text-level evidence, not audio accuracy.

---

## Phase 4 — Task orchestration

- [x] Task manager with persistent statuses, cancellation, progress events.
- [x] Sub-worker fan-out for multi-step work.
- [x] Explicit state machine: `in_progress` (RUNNING) → `verifying` → `completed`,
      plus `paused`, `needs_approval`, `blocked`, `failed`, `cancelled`.
      `begin_verification()` must succeed before completion in orchestrated flows.
- [x] **Pause/resume**: `pause_task()` holds workers at `wait_if_paused()` checkpoints
      (sub-workers check per reasoning step); cancellation while paused releases the
      gate and raises `TaskCancelledError`.
- [x] **Approval parking**: `mark_needs_approval()` + `resolve_approval()`; denial
      becomes `blocked` with a visible reason instead of a silent failure.
- [x] Completed tasks record untouched pending steps as `skipped`, never as `done`
      (no false completion).
- [x] Reaping/cleanup handles all active states, so a restart or "clear completed"
      cannot delete paused/blocked work.
- [x] **Durable reminders**: timers persist their absolute due time in SQLite and are
      re-armed on startup. A reminder that came due while KAI was closed fires once on
      the next launch; reminders older than 7 days expire instead of surprising the
      user. Cancelling a task marks its timer cancelled, and fired/failed/expired
      states are recorded.
- [x] **Per-tool verifier registry** (`verification.py`): write checks file content
      matches, copy compares SHA-256, move/rename require the source to be gone,
      archives are opened to prove they are readable, extraction requires files on
      disk, and windows/launches need a confirmed window. Shell commands and unknown
      tools are `unverified` unless they provide their own proof, so a batch cannot
      complete just because a command was issued.
- [x] **Retry policy**: idempotent read-only tools are retried on transient errors
      (timeout, busy, rate limit, connection reset) up to 3 attempts with
      exponential backoff. Side-effecting tools (writes, moves, messages, clicks,
      shell) are never retried, so a retry cannot duplicate a real action. Attempt
      counts are stored on the tool record and broadcast as `tool_call_retried`.

---

## Phase 5 — Windows automation and safety

- [x] App launch/close/focus, window control, UIA clicks, keyboard/mouse control,
      clipboard, media volume, system info.
- [x] File search/read/write/move/rename with verified post-conditions; approval for
      destructive actions.
- [x] **Document reading**: `read_document` extracts text from `.docx` (stdlib only),
      `.pdf` (optional `[docs]` extra), and plain-text/Markdown/code files, with
      truncation limits and explicit errors for image-only or unsupported files.
- [x] **Archive and duplicate tools**: SHA-256 duplicate detection with wasted-space
      totals, `.zip`/`.tar(.gz)` creation that refuses to overwrite, and extraction
      with zip-slip protection. Duplicate scans skip build/dependency folders.
- [x] Shell blocklist and controlled shell execution; no raw speech → shell.
      Blocks obfuscated payloads (`-EncodedCommand`, `IEX`, `FromBase64String`, hidden
      PowerShell) and system changes (registry add/import, services, scheduled tasks,
      local user/group changes, WMI process creation) with precise patterns that do
      not flag normal commands like `git status` or `--encoding`.
- [x] **Risk tiers**: every tool call is classified low/medium/high/critical
      (`classify_tool_risk`), with escalation from arguments (force/overwrite,
      system paths, blocked shell fragments). Critical operations are refused with a
      `confirmation_blocked` event and an audit entry even in autonomous mode.
      Confirmation dialogs show the risk level.
- [x] **Secret redaction at persistence**: passwords, OTPs, PINs, API keys, bearer
      tokens and card numbers are replaced with `[REDACTED]` before a chat message or
      memory row is stored (English/Gujarati/Hindi phrasing + common token formats).
- [x] Audit trail + emergency stop.
- [x] **GPU metrics**: `get_system_info` reports NVIDIA utilization, VRAM, and
      temperature via `nvidia-smi`; reports unavailability honestly when the driver or
      command is missing. CPU/RAM/disk/battery are also included.
- [x] Registry/service changes intentionally unsupported and enforced as critical-risk
      shell policy (registry add/import, service create/config/delete, scheduled
      tasks, local account changes).

---

## Phase 6 — Voice and personality

- [x] Edge neural TTS with Gujarati voices; SAPI offline fallback; speed control.
- [x] Interruption / stop-speaking / barge-in; no overlapping playback.
- [x] AI-condensed spoken summaries for long replies.
- [x] Companion quips in English/Gujarati/Hindi.
- [ ] Full local multilingual neural TTS (Piper/Indic) not bundled; Edge TTS needs
      network for the neural path (SAPI remains local).
- [ ] Automated latency benchmark for TTS start/stop.

---

## Phase 7 — UI

- [x] Operational companion states (idle/listening/thinking/speaking/working/
      success/error/notification/sleeping) plus new transcribing/understanding/
      planning/executing/verifying/waiting_approval/paused states.
- [x] Live status chip in the hero header driven by `companion_status`, with
      distinct wording/tone per state and the current message as tooltip.
- [x] Live partial vs. final transcript distinction in the chat header.
- [x] Settings for endpoint silence, continuation wait, partial transcription.
- [x] Task activity cards, memory panel, permissions, mute/stop controls.
- [x] Task cards expose pause/resume, new status badges (verifying / needs approval /
      paused / blocked) and honest step icons (verifying spinner, skipped dash).
- [x] **Subtask progress**: each sub-worker role owns a task step and reports
      starting/done/failed with a short detail; the task's percent is recomputed from
      completed steps, and the card shows the active step. No fake intermediate
      percentages are emitted while a worker is still reasoning.
- [x] **Audio device picker**: lists backend input devices, supports manual refresh
      with a scanning state, keeps a saved device selectable when it is temporarily
      missing, and shows an explicit error instead of silently emptying the list.
      A real microphone check remains a manual step for the user.
- [x] Mascot unchanged.

---

## Phase 8 — Performance / quality

- [x] Low-latency 30 ms capture blocks, resampling, audio conditioning.
- [x] STT client reused per event loop; STT serialized so commands stay ordered.
- [x] Model selection is explicit and hardware-aware (CUDA float16 else CPU int8),
      with a size selector and lazy load/unload support.
- [ ] Memory/VRAM profiling on the RTX 4050 target machine.
- [ ] CPU fallback benchmark numbers — harness exists (`voice/benchmark.py`), needs a
      real audio manifest and a run on the target laptop.

---

## Phase 9 — Verification status

| Suite | Result |
| --- | --- |
| Backend pytest | 210 passed (voice/ASR suites excluded at user's request; last full run 200 passed before the archive/verification/timer work) |
| Frontend `tsc -b` + `vite build` | pass (chunk-size warning only) |
| .NET `Kai.Core.Tests` | 40 passed |
| Tauri `cargo check` | pass (CI builds frontend first) |
| Real multilingual audio evaluation | **harness ready, numbers pending** — `voice/benchmark.py` needs a real licensed corpus. Audio/voice tests are intentionally not run during this work at the user's request. |

---

## Next priorities (ordered)

1. Run `python -m kai_backend.voice.benchmark` on the target laptop with a small
   licensed Gujarati/Hindi/English corpus; record WER/CER and latency, then pick the
   default model size from measured data.
2. True partial decoding instead of periodic re-transcription.
3. Task-level verifiers and pause/resume.
4. Subtask progress beyond task step lists; end-to-end audio-device UX pass.
