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

// Short status lines only. No emoji, no hype.
export const WITTY_IDLE_QUIPS: readonly string[] = [
  "Ready.",
  "Idle. Waiting for a command.",
  "English, ગુજરાતી and हिन्दी are supported.",
  "Multiple tasks can run in parallel.",
];

export const CORNER_IDLE_WHISPERS: Record<IdleBehavior, readonly string[]> = {
  none: WITTY_IDLE_QUIPS,
  chai: ["On a short break.", "ચા બ્રેક."],
  juggle: ["Idle animation.", "Warming up the pixels."],
  stretch: ["Stretching.", "Keeping the frame rate steady."],
  peek: ["Watching the workspace.", "Standing by."],
};

export const WITTY_WORKING_QUIPS: Record<string, readonly string[]> = {
  thinking: [
    "Thinking.",
    "Processing the request.",
    "સમજી રહી છું...",
  ],
  working: [
    "Working on the task.",
    "Running the requested steps.",
    "કામ ચાલુ છે.",
  ],
  listening: [
    "Listening.",
    "સાંભળું છું - ગુજરાતી, હિન્દી કે English બોલો.",
    "Microphone active.",
  ],
  speaking: ["Speaking.", "Reading the reply aloud."],
  success: ["Done.", "કામ પૂરું થયું.", "Task completed."],
  error: [
    "Something went wrong. Check the details.",
    "The task failed. You can retry.",
  ],
  sleeping: ["Idle.", "Waiting."],
  offline: ["Waiting for the backend."],
};

export const REACTION_RESPONSES: Record<Exclude<MascotReaction, "none">, readonly string[]> = {
  boop: ["Hello.", "Ready for the next command.", "અરે વાહ."],
  dance: ["Motion is just for fun.", "Still working underneath.", "નવરાત્રી vibes."],
  spark: ["Spark.", "Small burst of energy."],
  giggle: ["Heh.", "મજા આવી ગઈ."],
  treat: ["Thanks.", "જલેબી-ફાફડા મળ્યા."],
  chai: ["Chai break.", "ગરમ ચા મળી."],
  catch: ["Caught.", "જોરદાર કેચ."],
  overdrive: ["Overdrive.", "ગુજરાતી + AI turbo."],
};

export const FUNNY_JOKES_MULTILINGUAL: readonly string[] = [
  "The laptop stays cool: the heavy work runs in the cloud.",
  "તમે ગુજરાતીમાં બોલો કે English માં - કમાન્ડ સ્વીકારે છે.",
  "Mini sub-workers handle parallel tasks.",
  "Finding that missing window faster than you can say 'where is that tab'.",
  "गुजराती, हिंदी या English - तीनों सपोर्टेड हैं.",
];

export function pickRandomQuip(list: readonly string[], seedIndex?: number): string {
  if (!list.length) return "";
  const idx = seedIndex !== undefined ? Math.abs(seedIndex) % list.length : Math.floor(Math.random() * list.length);
  return list[idx] ?? list[0];
}
