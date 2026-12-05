# KAI System Architecture

KAI combines a **Tauri v2 multi-window desktop shell**, a **React 19 + TypeScript UI**, a **FastAPI + WebSocket Python agent orchestrator**, and a **`.NET 10` core desktop library** into a cohesive Windows automation platform.

## 1. High-Level Topology

```mermaid
flowchart LR
    U["User (Voice / Gujarati / Hindi / English Chat)"] --> UI["React 19 Studio + Companion Overlay"]
    UI <-->|"HTTP Bearer + WebSocket"| API["FastAPI Server (main.py)"]
    UI <-->|"Tauri IPC / Hit-Rects"| TAURI["Rust Shell (src-tauri)"]
    API --> ORCH["AiOrchestrator (ai_orchestrator.py)"]
    ORCH --> NLU["Multilingual NLU & Trilingual Lexicon (279k entries)"]
    ORCH --> SW["Parallel Flash Sub-Workers (subworkers.py)"]
    SW --> TOOLS["ToolExecutor (Windows UIA, OCR, ChatGPT/Antigravity Bridges)"]
    API --> VOICE["Voice Engine (Whisper v3 STT + Phonetic Repair + Edge/SAPI TTS)"]
    ORCH <-->|"Zero-Heat Cloud Distillation"| TRAIN["IndicTrainingEngine (504+ validated pairs)"]
    ORCH <--> DB["SQLite + DPAPI Vault (%APPDATA%/KAI)"]
```

## 2. Core Engineering Innovations

### A. Parallel Sub-Workers With Serialized Shared UI Lock
- Independent goals extracted by `decompose_multi_task_command` execute concurrently via `dispatch_subworkers` (e.g., launching apps + OCR + web research simultaneously).
- Shared UI actions (`UI_SERIALIZED_TOOLS`: mouse/keyboard automation, messaging clicks, ChatGPT/Antigravity UI bridges) acquire a mutex with per-tool timeouts (`_UI_LOCK_WAIT_SEC` / `_ui_timeout_for`) so concurrent workers never fight over desktop focus or deadlock.

### B. Multilingual NLU & 279k-Entry Trilingual Lexicon
- **`multilingual.py`**: Detects Gujarati (`gu`), Gujlish (`gujlish`), Hindi (`hi`), Hinglish (`hinglish`), and English (`en`); normalizes Unicode numerals (`૦-૯`, `०-९`), detaches glued postpositions (`ને`, `માં`, `પર`) while sparing conjunctive participles (`-ીને`, `-ઈને`), and resolves canonical workflows before LLM inference.
- **`lexicon.py`**: Compiles verified open-source English, Gujarati (`GujaratiLexicon`), and Hindi (`English-Hindi Dictionary.csv`) lexical databases (`279,908` bidirectional entries and `149,576` ranked vocabulary words) into `%APPDATA%\KAI\lexicon_en_hi_gu.db`, powering offline word lookup (`lookup_dictionary`), morphological stem resolution (`indic_word_stems`), live NLU gloss injection, and high-frequency ASR transcript protection (`voice/transcript_repair.py`).

### C. Zero-Heat Cloud Self-Training Studio
- Trains language understanding using off-laptop cloud teachers (`OpenRouter :free`, `Groq`, `Gemini`, `NVIDIA`, or free ChatGPT Desktop automation) so local laptop CPU/GPU thermals stay minimal.
- Every synthesized utterance passes strict `TOOL_NAMES` + security validation, hot-reloads into the character n-gram retriever, and exports to Cloud-Ready ChatML (`.jsonl`) + a Google Colab Unsloth QLoRA script.

### D. Fluent Cloud Indic Routing & Anti-Hallucination Guards
- When operating in Gujarati or Hindi while configured on weaker small/edge models (e.g., `nemotron` or small `Ollama` tags), `_prefer_fluent_indic_endpoint` routes turns cleanly to fluent configured cloud models (`Groq / qwen/qwen3.8-27b`, `openai/gpt-oss-120b`, Gemini, or OpenRouter `:free`) with automatic `HTTP 429` fallback.
- `_enforce_truthful_reply` verifies underlying tool results (`ok=True/False`) before emitting final assistant summaries, eliminating phantom `"Sent!"` claims when an automation step fails.
