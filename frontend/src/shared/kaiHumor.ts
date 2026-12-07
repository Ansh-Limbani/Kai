export type MascotReaction =
  | "none"
  | "boop"
  | "dance"
  | "spark"
  | "giggle"
  | "treat"
  | "chai"
  | "overdrive"
  | "catch";

export type IdleBehavior = "none" | "chai" | "juggle" | "stretch" | "peek";

export type MascotMoodState =
  | "idle"
  | "listening"
  | "transcribing"
  | "thinking"
  | "understanding"
  | "planning"
  | "working"
  | "executing"
  | "verifying"
  | "waiting_approval"
  | "paused"
  | "speaking"
  | "success"
  | "error"
  | "sleeping"
  | "offline";

export const WITTY_IDLE_QUIPS: readonly string[] = [
  "Ready when you are! Hover me to play ✨",
  "Running 100% cloud-cool — zero laptop oven today ❄️",
  "Speak English, ગુજરાતી, or हिन्दी — I speak all three!",
  "બસ બોલો — એકસાથે ૨-૩ કામ પણ ફટાફટ થઈ જશે! ⚡",
  "Currently guarding the corner like a cozy solar spirit 🔥",
  "Mini sub-workers standing by like caffeinated interns ⚡",
];

export const CORNER_IDLE_WHISPERS: Record<IdleBehavior, readonly string[]> = {
  none: WITTY_IDLE_QUIPS,
  chai: [
    "Sipping masala chai in the corner ☕✨",
    "ગરમાગરમ ચા બ્રેક! Ready when you need me ☕",
  ],
  juggle: [
    "Juggling tiny solar sparks... wanna play Ember Catch? 🔥",
    "Warming up the pixels — click me to play!",
  ],
  stretch: [
    "Quick flame stretch! 🙆✨",
    "Keeping those 60fps reflexes sharp...",
  ],
  peek: [
    "Peeking at your workspace — need a hand? 👀",
    "All quiet in the corner... ready for action!",
  ],
};

export const WITTY_WORKING_QUIPS: Record<string, readonly string[]> = {
  thinking: [
    "Booting chaotic brilliance...",
    "Connecting braincells via fiber optics...",
    "સમજી રહી છું — એક જ સેકન્ડ... ✨",
    "Translating brilliance at Mach 5...",
  ],
  working: [
    "Speedrunning that task — laptop fans staying icy ❄️",
    "Deploying tiny digital ninjas...",
    "કામ ચાલુ છે — બસ હમણાં પૂરું! ⚡",
    "Herding Windows apps like a pro!",
  ],
  listening: [
    "All ears! Talk fast, I can take it 🎙️",
    "સાંભળું છું — ગુજરાતી, હિન્દી કે English બોલો! 🎙️",
    "Mic hot, brain cool! Lay it on me.",
  ],
  speaking: [
    "Dropping concise wisdom 🔊",
    "Speaking short & sweet...",
  ],
  success: [
    "Nailed it! High-five? ✨",
    "કામ ફટાફટ પૂરું થઈ ગયું! ✨",
    "Mission accomplished — smoother than butter!",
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
    "Boop! Hey, watch the flame crown! 😆",
    "Hehe! Keep booping for Solar Overdrive ✨",
    "અરે વાહ! Cute boop detected! 🧡",
    "Boop registered — +10% sparkle boost!",
  ],
  dance: [
    "Zero-gravity disco mode engaged! 💃🔥",
    "Look at these pixel moves — 60fps garba!",
    "નવરાત્રી vibes activated! 🕺✨",
    "Vibing while keeping your CPU cool!",
  ],
  spark: [
    "Overclocking cuteness — no GPU harmed! ⚡",
    "Bzzzt! That tickles my flame twin-tails!",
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
    "વાહ! જલેબી-ફાફડાથી ફુલ એનર્જી આવી ગઈ! 🔥",
  ],
  chai: [
    "Masala chai acquired — feeling unstoppable! ☕🧡",
    "ગરમ ચા + Python = pure happiness ☕✨",
  ],
  catch: [
    "Nice catch! ⚡🔥",
    "જોરદાર કેચ! Keep the combo going! ✨",
    "Solar ember snagged — +100 style points!",
  ],
  overdrive: [
    "SOLAR OVERDRIVE! 🔥⚡ ગુજરાતી + AI turbo engaged!!",
    "MAX FLAME COMBO UNLOCKED! Pure Solar Ember power! 🌟🚀",
  ],
};

export const FUNNY_JOKES_MULTILINGUAL: readonly string[] = [
  "Why did the laptop stay cool? Because KAI outsourced the heavy lifting to the cloud ❄️😎",
  "તમે ખાલી બોલો — ગુજરાતીમાં બોલો કે English માં, બધું ફટાફટ થઈ જશે! 🚀",
  "ભાઈ, એકસાથે ત્રણ કામ આપો — મારા mini sub-workers ચા પીધા વગર પૂરા કરી દેશે! ⚡",
  "My superpowers: finding your missing window faster than you can say 'where is that tab' 👀",
  "गुजराती, हिंदी या English — मेरी डिक्शनरी में 'impossible' सिर्फ़ 404 होता है 😉",
];

export function pickRandomQuip(list: readonly string[], seedIndex?: number): string {
  if (!list.length) return "";
  const idx = seedIndex !== undefined ? Math.abs(seedIndex) % list.length : Math.floor(Math.random() * list.length);
  return list[idx] ?? list[0];
}
