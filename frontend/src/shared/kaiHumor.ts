export type MascotReaction = "none" | "boop" | "dance" | "spark" | "giggle" | "treat";

export type MascotMoodState =
  | "idle"
  | "listening"
  | "thinking"
  | "working"
  | "speaking"
  | "success"
  | "error"
  | "sleeping"
  | "offline";

export const WITTY_IDLE_QUIPS: readonly string[] = [
  "Ready when you are! Click me for chaos ✨",
  "Running 100% cloud-cool — zero laptop oven today ❄️",
  "Speak English, ગુજરાતી, or हिन्दी — I speak all three!",
  "Need ChatGPT -> Antigravity magic? Just say the word.",
  "Currently judging how many browser tabs you have open 👀",
  "Mini sub-workers standing by like caffeinated interns ⚡",
];

export const WITTY_WORKING_QUIPS: Record<string, readonly string[]> = {
  thinking: [
    "Booting chaotic brilliance...",
    "Connecting the braincells via fiber optics...",
    "Reading your mind (respectfully)...",
    "Translating brilliance at Mach 5...",
  ],
  working: [
    "Speedrunning that task — laptop fans staying icy ❄️",
    "Deploying tiny digital ninjas...",
    "Pushing pixels with surgical precision...",
    "Herding Windows apps like a pro!",
  ],
  listening: [
    "All ears! Talk fast, I can take it 🎙️",
    "Listening in HD — Gujarati, Hindi, or English...",
    "Mic hot, brain cool! Lay it on me.",
  ],
  speaking: [
    "Dropping wisdom bombs 🔊",
    "Vocal cords set to JARVIS-lite...",
  ],
  success: [
    "Nailed it! High-five? ✨",
    "Mission accomplished — smoother than butter!",
    "Done! What else can we conquer?",
  ],
  error: [
    "Oof, tripped on a digital shoelace — check details!",
    "Tiny glitch gremlin spotted! Wanna retry?",
  ],
  sleeping: [
    "Power-napping... poke my halo to wake me 💤",
    "Dreaming in Gujarati & Python...",
  ],
  offline: [
    "Waking up the backend hamsters...",
  ],
};

export const REACTION_RESPONSES: Record<Exclude<MascotReaction, "none">, readonly string[]> = {
  boop: [
    "Boop! Hey, watch the antenna! 😆",
    "Hehe! Do that again and I'll open 10 calculators ✨",
    "અરે વાહ! Cute boop detected! 🧡",
    "Boop registered — +10% speed boost unlocked!",
  ],
  dance: [
    "Zero-gravity disco mode engaged! 💃🔥",
    "Look at these pixel moves — straight out of Mumbai!",
    "નવરાત્રી vibes activated! 🕺✨",
    "Vibing while keeping your CPU at 40°C!",
  ],
  spark: [
    "Overclocking cuteness — no GPU harmed! ⚡",
    "Bzzzt! That tickles my twin-tails!",
    "Cloud turbo sparkle beam! 🌟",
  ],
  giggle: [
    "Stoppp that tickles! 😂",
    "Haha! મજા આવી ગઈ! Ask me something cool!",
    "Hihihi — best human on Windows right here!",
  ],
  treat: [
    "Yum! Digital jalebi-fafda fuel acquired! 🥨✨",
    "चाय + बिस्किट break = instant 2x intelligence ☕",
    "Best snack ever! Ready for 5 tasks at once now!",
  ],
};

export const FUNNY_JOKES_MULTILINGUAL: readonly string[] = [
  "Why did the laptop stay cool? Because KAI outsourced the heavy lifting to the cloud ❄️😎",
  "તમે ખાલી બોલો — ChatGPT થી Antigravity સુધી બધું હું ફટાફટ પહોંચાડી દઈશ! 🚀",
  "भाई, तीन काम एक साथ बोलो — मेरे mini sub-workers बिना चाय पिए सब निपटा देंगे! ⚡",
  "My superpowers: opening your apps faster than you can say 'where is that tab' 👀",
  "गुजराती, हिंदी या English — मेरी डिक्शनरी में 'impossible' सिर्फ़ 404 होता है 😉",
];

export function pickRandomQuip(list: readonly string[], seedIndex?: number): string {
  if (!list.length) return "";
  const idx = seedIndex !== undefined ? Math.abs(seedIndex) % list.length : Math.floor(Math.random() * list.length);
  return list[idx] ?? list[0];
}
