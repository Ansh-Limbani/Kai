// Lightweight procedural Web Audio synthesizer for playful KAI mascot chirps & chimes.
// Requires zero external audio files and respects user mute/sound settings.

let sharedAudioCtx: AudioContext | null = null;

function getAudioCtx(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctx) return null;
  if (!sharedAudioCtx) {
    try {
      sharedAudioCtx = new Ctx();
    } catch {
      return null;
    }
  }
  if (sharedAudioCtx.state === "suspended") {
    void sharedAudioCtx.resume().catch(() => {});
  }
  return sharedAudioCtx;
}

function playTone(
  freqStart: number,
  freqEnd: number,
  durationSec: number,
  type: OscillatorType = "triangle",
  gainPeak = 0.055,
  delaySec = 0
): void {
  const ctx = getAudioCtx();
  if (!ctx) return;
  try {
    const now = ctx.currentTime + delaySec;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freqStart, now);
    if (freqEnd !== freqStart) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + durationSec);
    }
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainPeak, now + 0.014);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + durationSec);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + durationSec + 0.02);
  } catch {
    // Ignore autoplay restrictions before user gesture
  }
}

export type KaiSoundEffect = "boop" | "catch" | "dance" | "treat" | "overdrive" | "giggle" | "spark";

export function playKaiSound(effect: KaiSoundEffect, enabled = true, combo = 1): void {
  if (!enabled) return;
  const pitchBoost = Math.min(1.5, 1 + (Math.max(1, combo) - 1) * 0.06);
  switch (effect) {
    case "boop":
      playTone(440 * pitchBoost, 680 * pitchBoost, 0.11, "sine", 0.05);
      break;
    case "catch":
      playTone(540 * pitchBoost, 880 * pitchBoost, 0.12, "triangle", 0.055);
      playTone(880 * pitchBoost, 1180 * pitchBoost, 0.1, "sine", 0.04, 0.05);
      break;
    case "giggle":
      playTone(580, 740, 0.08, "sine", 0.045, 0);
      playTone(660, 860, 0.09, "sine", 0.045, 0.08);
      break;
    case "treat":
      playTone(480, 620, 0.09, "triangle", 0.045, 0);
      playTone(620, 784, 0.12, "triangle", 0.05, 0.08);
      break;
    case "dance":
      playTone(523.25, 523.25, 0.08, "triangle", 0.045, 0);
      playTone(659.25, 659.25, 0.08, "triangle", 0.045, 0.09);
      playTone(783.99, 987.77, 0.13, "sine", 0.05, 0.18);
      break;
    case "spark":
      playTone(720, 1280, 0.14, "sine", 0.045);
      break;
    case "overdrive":
      playTone(523.25, 659.25, 0.1, "triangle", 0.055, 0);
      playTone(659.25, 783.99, 0.1, "triangle", 0.055, 0.08);
      playTone(783.99, 1046.5, 0.18, "sine", 0.065, 0.16);
      playTone(1046.5, 1318.5, 0.22, "sine", 0.05, 0.25);
      break;
  }
}
