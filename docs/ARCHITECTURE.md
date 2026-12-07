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
    ORCH --> VOICE["Voice Engine (Whisper v3 + Phonetic Repair + AI Short Speech + Edge/SAPI TTS)"]
    ORCH <-->|"Zero-Heat Cloud & Gujarati NLU"| TRAIN["IndicTrainingEngine (Bundled 24-tool Gujarati Model + Cloud Export)"]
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
- **Zero-Heat Self-Training & Bundled Gujarati Intent Model**: Trains language understanding using local zero-GPU NumPy softmax classification (bundled `83.3%` validation accuracy across 24 tool classes), off-laptop cloud teachers (`OpenRouter :free`, `Groq`, `Gemini`, `Anthropic`, `NVIDIA`, or free ChatGPT Desktop automation), and exports to Cloud-Ready ChatML (`.jsonl`) + Google Colab Unsloth / iNLTK QLoRA scripts.

### D. Concise Spoken Summaries & Fluent Cloud Indic Routing
- **AI-Condensed Spoken Summaries**: Condenses verbose task completions and multi-paragraph replies via fast AI into one crisp spoken sentence in English, Gujarati (`gu-IN-DhwaniNeural` / `gu-IN-NiranjanNeural`), or Hindi while keeping full markdown and tool telemetry in chat.
- When operating in Gujarati or Hindi while configured on weaker small/edge models (e.g., `nemotron` or small `Ollama` tags), `_prefer_fluent_indic_endpoint` routes turns cleanly to fluent configured cloud models (`Gemini`, `Anthropic`, `Groq`, or `OpenRouter :free`) with automatic `HTTP 429` fallback.
- `_enforce_truthful_reply` verifies underlying tool results (`ok=True/False`) before emitting final assistant summaries, eliminating phantom `"Sent!"` claims when an automation step fails.
