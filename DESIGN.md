# KAI Design System — Solar Ember & Obsidian

> Deliberate visual architecture for the KAI Windows AI Companion ("flame-spirit") and Studio Console.

## 1. Color Hierarchy & Surface Tokens
- **Void Obsidian** (`#090B10`): Primary stage canvas, ultra-low glare matte depth.
- **Graphite Slate** (`#11141D`): Elevated surfaces, sidebar rails, prompt composers.
- **Carbon Card** (`#151823`): Secondary interactive cards, tool inspectors, training panels.
- **Smoked Glass** (`rgba(15, 18, 26, 0.84)` + `blur(18px)`): Companion popovers, floating play docks, task overlays.
- **Hairline Border** (`rgba(255, 255, 255, 0.08)` / Active Hover `rgba(245, 158, 11, 0.36)`): Crisp 1px geometric separation without noisy heavy shadows.
- **Solar Ember** (`#F59E0B` -> `#EA580C`): Primary energy signature (mascot core flame, send triggers, voice wake aura, primary CTAs).
- **Optical Cyan** (`#22D3EE`): Parallel sub-worker orchestration, live vision/OCR indicators, optical status telemetry.
- **Mint Emerald** (`#10B981`): Verified tool delivery, zero-heat cloud readiness badges, Gujarati/Hindi NLU hit indicators.
- **Crimson Rose** (`#F43F5E`): Stop / emergency halt, error states.
- **Banned Patterns**: Never use generic purple-violet SaaS gradients, rainbow neon borders, unstyled white cards, or flat box clutter.

## 2. Typography
- **UI Sans**: `"Inter", "Noto Sans Gujarati", "Noto Sans Devanagari", "Segoe UI", system-ui, sans-serif` — explicit Indic script fallback so Gujarati (`ગુજરાતી`) and Hindi (`हिन्दी`) render razor-sharp alongside Latin text.
- **Display Tightness**: Hero titles `letter-spacing: -0.025em`, crisp contrast `#F8FAFC` on `#090B10`.
- **Telemetry / Code Mono**: `"JetBrains Mono", "Cascadia Code", monospace` — tabular numbers (`tabular-nums`) for latencies, accuracy metrics, combos, and sub-worker step IDs.

## 3. Motion, Physics & Mascot Quality
- **Spring Overshoot** (`cubic-bezier(0.22, 1, 0.36, 1)`): Card reveals, hero mascot entrances, panel open/close.
- **Elastic Boop** (`cubic-bezier(0.34, 1.56, 0.64, 1)`): Mascot head-pat / boop / dance squash-and-stretch recoil.
- **Preserved Mascot Identity, Remastered Fidelity**:
  - Preserves the exact `32×32` warm tangerine (`#FF761C`), honey-gold (`#FFE05C`), cream (`#FFF2DA`), and espresso (`#24120C`) flame-spirit silhouette and proportions.
  - Renders via high-DPI supersampled pixel blocks (`window.devicePixelRatio`) with layered ambient solar halo, smooth breathing squash-and-stretch, cursor-tracking eye pupils & catchlights, lip-sync mouth states, audio-reactive flame bloom, and multi-layered particle bursts (sparks, hearts, musical notes, confetti, steam puffs).

## 4. Playable Corner Companion Architecture
- **Cozy Corner Idle Life**: When resting in the corner, KAI transitions smoothly through organic micro-behaviors (sipping chai ☕, gentle flame stretch, spark juggle, cursor peeking, cozy nap with ember glow) instead of looking frozen.
- **Corner Play & Mini-Arcade**: Hovering reveals the Smoked Glass Play Dock (`Boop`, `Dance`, `Ember Game`, `Snack`, `Overdrive` / `Joke`) plus a live Ember Catch mini-game inside the overlay where bouncing glowing embers builds combos and triggers celebratory pixel fireworks + procedural Web Audio chimes.
- **Transparent Overlay Hit-Testing**: `CompanionApp.tsx` maintains exact `syncHitRects` registration across the character sprite, floating status bubble, Play Dock, and interactive game embers so KAI feels tangible while the surrounding desktop remains 100% click-through.
