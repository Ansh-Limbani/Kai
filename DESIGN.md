# KAI Design System — Solar Ember & Obsidian

> Deliberate visual architecture for the KAI Windows AI Companion ("her") and Studio Console.

## 1. Color Hierarchy & Surface Tokens
- **Void Obsidian** (`#090B10`): Primary stage canvas, ultra-low glare matte depth.
- **Graphite Slate** (`#11141D`): Elevated surfaces, sidebar rails, prompt composers.
- **Smoked Glass** (`rgba(17, 20, 29, 0.78)` + `blur(16px)`): Companion popovers, floating docks, task overlays.
- **Hairline Border** (`rgba(255, 255, 255, 0.08)` / Hover `rgba(245, 158, 11, 0.34)`): Crisp 1px geometric separation without noisy heavy shadows.
- **Solar Ember** (`#F59E0B` -> `#EA580C`): Primary energy signature (mascot core flame, send triggers, voice wake aura, primary CTAs).
- **Optical Cyan** (`#22D3EE`): Parallel sub-worker orchestration, live vision/OCR indicators, optical status telemetry.
- **Mint Emerald** (`#10B981`): Verified tool delivery, zero-heat cloud readiness badges, Gujarati/Hindi NLU hit indicators.
- **Crimson Rose** (`#F43F5E`): Stop / emergency halt, error states.
- **Banned Patterns**: Never use generic purple-violet SaaS gradients, rainbow neon borders, unstyled white cards, or flat box clutter.

## 2. Typography
- **UI Sans**: `"Inter", "Noto Sans Gujarati", "Noto Sans Devanagari", "Segoe UI", system-ui, sans-serif` — explicit Indic script fallback so Gujarati (`ગુજરાતી`) and Hindi (`हिन्दी`) render razor-sharp alongside Latin text.
- **Display Tightness**: Hero titles `letter-spacing: -0.025em`, crisp contrast `#F8FAFC` on `#090B10`.
- **Telemetry / Code Mono**: `"JetBrains Mono", "Cascadia Code", monospace` — tabular numbers for latencies, token counts, and sub-worker step IDs.

## 3. Motion & Physics Easing
- **Spring Overshoot** (`cubic-bezier(0.22, 1, 0.36, 1)`): Card reveals, hero mascot entrances, panel open/close.
- **Elastic Boop** (`cubic-bezier(0.34, 1.56, 0.64, 1)`): Mascot head-pat / boop / dance squash-and-stretch recoil.
- **60fps Canvas Loop**: `KaiMascotCanvas` renders at native `window.devicePixelRatio` with cursor-tracking pupils, multi-layered solar flame ribbon hair, spring-physics bounce, and interactive particle bursts (sparks, hearts, musical notes, confetti) with zero blocking layout thrash.

## 4. Playable Companion Architecture
- **Always Interactive**: Even when idle/still, hovering or poking KAI triggers organic physics reactions (`boop`, `dance`, `giggle`, `spark`, `treat`), rotating witty status quips in English, Gujarati, or Hindi.
- **Transparent Overlay Hit-Testing**: `CompanionApp.tsx` maintains exact `syncHitRects` registration across the character sprite, floating status bubble, and hover Play Dock (`Boop`, `Dance`, `Joke`, `Nap`) so the character feels tangible while the surrounding desktop remains 100% click-through.
