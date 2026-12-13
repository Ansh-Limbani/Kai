import React, { useEffect, useRef } from "react";
import { IdleBehavior, MascotReaction } from "../shared/kaiHumor";
import type { AnimationIntensity, MascotState } from "../shared/types";

export interface KaiMascotCanvasProps {
  state: MascotState | "offline";
  size: number;
  intensity?: AnimationIntensity;
  idleAnimation?: boolean;
  micLevel?: number;
  reaction?: MascotReaction;
  idleBehavior?: IdleBehavior;
  overdrive?: boolean;
  combo?: number;
  pointerNorm?: { x: number; y: number } | null;
  interactive?: boolean;
  onInteract?: (reaction: MascotReaction) => void;
  className?: string;
}

const PALETTE: Record<string, string> = {
  O: "#24120C", // crisp espresso outline
  F: "#FF761C", // warm tangerine
  H: "#FFAE44", // bright amber highlight
  D: "#D64812", // deep ember shadow
  G: "#FFE05C", // honey gold flame
  Y: "#FFF6B0", // cream-gold flame heart
  C: "#FFF2DA", // warm cream face & belly
  S: "#F2DAB8", // soft cream shadow
  B: "#FF987C", // rosy cheek blush
  E: "#20100C", // deep eye dark
  W: "#FFFCF4", // eye sparkle catchlight
  M: "#913A24", // warm mouth
  P: "#6FD6FF", // optical cyan accent
  T: "#F8FAFC", // ceramic cup highlight
  K: "#B45309", // masala chai accent
};

// Preserved signature 32x32 KAI flame-spirit sprite (rendered at +2,+3 inside 36x36 grid)
const BASE_GRID: string[] = [
  "................................",
  "..............OO................",
  ".............OGYO...............",
  ".......OO...OGGGYO...OO.........",
  "......OHO...OFGYFO...OHO........",
  ".....OHFO..OFFGGFFO..OFHO.......",
  ".....OFFO.OHFFGGFFHO.OFFO.......",
  ".....OFFFOHFFFFFFFFHOFFFO.......",
  ".....OHFFFFFFFFFFFFFFFFHO.......",
  "....OHFFFFCCCCCCCCCCFFFFHO......",
  "....OFFFCCCCCCCCCCCCCCFFFO......",
  "...OHFFCCCCCCCCCCCCCCCCFFHO.....",
  "...OFFCCCCCCCCCCCCCCCCCCFFO.....",
  "...OFFCCCCCCCCCCCCCCCCCCFFO.....",
  "...OFFCCCCCCCCCCCCCCCCCCFFO.....",
  "...ODFCCBBCCCCCCCCCCBBCCDFO.....",
  "...ODFFCCCCCCCCCCCCCCCCFFDO.....",
  "....ODFFCCCCCCCCCCCCCCFFDO......",
  ".....OODFFCCCCCCCCCCFFDOO.......",
  "......OOFFFSSCCCCSSFFFOO........",
  ".....OHFFCCCSSGGSSCCCFFHO.......",
  "....OCOFFCCCCGYYGCCCCFFOCO......",
  "....OCOFOCCCCSGGSCCCCOFOCO......",
  ".....O.ODFFFFSSSSFFFFDO.O.......",
  ".......ODFFFFDDDDFFFFDO.........",
  ".......OFFFFO....OFFFFO.........",
  ".......OFFCO......OCFFO.........",
  ".......OOOO........OOOO.........",
  "................................",
  "................................",
  "................................",
  "................................",
];

interface SparkParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  life: number;
  maxLife: number;
  color: string;
  size: number;
  kind: "dot" | "heart" | "note" | "star";
}

function drawGridCell(
  ctx: CanvasRenderingContext2D,
  gx: number,
  gy: number,
  color: string | CanvasGradient,
  cell: number,
  radius = 0
) {
  if (gx < 0 || gy < 0 || gx >= 36 || gy >= 36) return;
  const x0 = Math.floor(gx * cell);
  const y0 = Math.floor(gy * cell);
  const w = Math.max(1, Math.ceil((gx + 1) * cell) - x0);
  const h = Math.max(1, Math.ceil((gy + 1) * cell) - y0);
  ctx.fillStyle = color;
  if (radius > 0 && typeof ctx.roundRect === "function") {
    ctx.beginPath();
    ctx.roundRect(x0, y0, w, h, Math.min(radius, w / 2, h / 2));
    ctx.fill();
  } else {
    ctx.fillRect(x0, y0, w, h);
  }
}

function drawGridPixels(
  ctx: CanvasRenderingContext2D,
  pts: Array<[number, number, string]>,
  ox: number,
  oy: number,
  cell: number
) {
  for (const [x, y, ch] of pts) {
    drawGridCell(ctx, x + ox, y + oy, PALETTE[ch] ?? ch, cell);
  }
}

export const KaiMascotCanvas: React.FC<KaiMascotCanvasProps> = ({
  state,
  size,
  intensity = "normal",
  idleAnimation = true,
  micLevel = 0,
  reaction = "none",
  idleBehavior = "none",
  overdrive = false,
  combo = 0,
  pointerNorm = null,
  interactive = false,
  onInteract,
  className = "",
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const localPtrRef = useRef<{ x: number; y: number } | null>(null);
  const particlesRef = useRef<SparkParticle[]>([]);
  const lastReactRef = useRef<MascotReaction>("none");
  const springRef = useRef({ squish: 0, squishVel: 0, lastTs: 0, tick: 0 });
  const propsRef = useRef({
    state,
    size,
    intensity,
    idleAnimation,
    micLevel,
    reaction,
    idleBehavior,
    overdrive,
    combo,
    pointerNorm,
  });
  propsRef.current = {
    state,
    size,
    intensity,
    idleAnimation,
    micLevel,
    reaction,
    idleBehavior,
    overdrive,
    combo,
    pointerNorm,
  };

  useEffect(() => {
    if (reaction !== "none" && reaction !== lastReactRef.current) {
      springRef.current.squish = reaction === "overdrive" ? -0.26 : -0.18;
      springRef.current.squishVel = reaction === "dance" ? 2.4 : 1.7;
      const count = reaction === "overdrive" ? 18 : reaction === "catch" ? 10 : 7;
      const colors =
        reaction === "overdrive"
          ? ["#FFE05C", "#22D3EE", "#FF761C", "#FFF6B0"]
          : reaction === "boop" || reaction === "treat" || reaction === "chai"
            ? ["#FF987C", "#FFE05C", "#FFF6B0"]
            : reaction === "dance"
              ? ["#22D3EE", "#FFE05C", "#10B981"]
              : ["#FFE05C", "#6FD6FF", "#FFAE44"];
      const kind: SparkParticle["kind"] =
        reaction === "boop" || reaction === "treat"
          ? "heart"
          : reaction === "dance"
            ? "note"
            : reaction === "overdrive" || reaction === "catch"
              ? "star"
              : "dot";
      for (let i = 0; i < count; i++) {
        const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.5;
        const speed = (reaction === "overdrive" ? 1.55 : 0.95) + Math.random() * 0.7;
        particlesRef.current.push({
          x: 0.5 + (Math.random() - 0.5) * 0.25,
          y: 0.44 + (Math.random() - 0.5) * 0.2,
          vx: Math.cos(angle) * speed * 0.28,
          vy: Math.sin(angle) * speed * 0.28 - 0.22,
          life: 0,
          maxLife: 0.7 + Math.random() * 0.45,
          color: colors[i % colors.length],
          size: reaction === "overdrive" ? 3.2 : 2.5,
          kind,
        });
      }
      if (particlesRef.current.length > 48) {
        particlesRef.current = particlesRef.current.slice(-48);
      }
    }
    lastReactRef.current = reaction;
  }, [reaction]);

  useEffect(() => {
    const minFrameMs =
      intensity === "off"
        ? 999999
        : intensity === "subtle"
          ? 52
          : intensity === "lively"
            ? 16
            : 26;

    let rafId = 0;
    let lastDraw = 0;
    const reduceMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const renderFrame = (nowMs: number) => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const dpr = Math.min(3, Math.max(1, window.devicePixelRatio || 1));
      const {
        state: st,
        size: sz,
        intensity: inten,
        idleAnimation: idleAnim,
        micLevel: mic,
        reaction: react,
        idleBehavior: idleBeh,
        overdrive: isOverdrive,
        pointerNorm: extPtr,
      } = propsRef.current;

      const targetW = Math.round(sz * dpr);
      const targetH = Math.round(sz * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const dt = springRef.current.lastTs ? Math.min(0.05, (nowMs - springRef.current.lastTs) / 1000) : 0.016;
      springRef.current.lastTs = nowMs;

      // Spring-damper squash & stretch
      const sp = springRef.current;
      const force = -165 * sp.squish - 14 * sp.squishVel;
      sp.squishVel += force * dt;
      sp.squish += sp.squishVel * dt;
      if (Math.abs(sp.squish) < 0.001 && Math.abs(sp.squishVel) < 0.01) {
        sp.squish = 0;
        sp.squishVel = 0;
      }

      const animate = inten !== "off" && (st !== "idle" || idleAnim || react !== "none" || isOverdrive);
      const t = nowMs / 1000;
      const animTick = Math.floor(t * (inten === "lively" ? 11 : inten === "subtle" ? 6 : 8));
      sp.tick = animTick;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, sz, sz);
      ctx.imageSmoothingEnabled = false;

      const cell = sz / 36;

      // Ambient Solar / Overdrive / Listening Halo Glow
      const haloAlpha =
        isOverdrive
          ? 0.48
          : st === "listening"
            ? 0.34 + Math.min(0.45, mic * 0.75)
            : st === "speaking"
              ? 0.34
              : st === "working" || st === "thinking"
                ? 0.28
                : st === "sleeping"
                  ? 0.1
                  : 0.2;
      const cx = sz * 0.5;
      const cy = sz * 0.54;
      const haloR = sz * (isOverdrive ? 0.54 : st === "listening" ? 0.49 + Math.min(0.08, mic * 0.1) : 0.45);
      const grad = ctx.createRadialGradient(cx, cy, sz * 0.06, cx, cy, haloR);
      if (isOverdrive) {
        grad.addColorStop(0, "rgba(34, 211, 238, 0.42)");
        grad.addColorStop(0.48, "rgba(245, 158, 11, 0.36)");
        grad.addColorStop(1, "rgba(234, 88, 12, 0)");
      } else if (st === "error") {
        grad.addColorStop(0, "rgba(244, 63, 94, 0.34)");
        grad.addColorStop(1, "rgba(244, 63, 94, 0)");
      } else {
        grad.addColorStop(0, `rgba(255, 214, 92, ${(haloAlpha * 0.78).toFixed(2)})`);
        grad.addColorStop(0.55, `rgba(245, 130, 32, ${(haloAlpha * 0.42).toFixed(2)})`);
        grad.addColorStop(1, "rgba(234, 88, 12, 0)");
      }
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, haloR, 0, Math.PI * 2);
      ctx.fill();

      // Acoustic Listening Pulse Ring
      if (st === "listening" || isOverdrive) {
        const ringR = sz * (isOverdrive ? 0.44 + Math.sin(t * 7) * 0.025 : 0.43 + Math.min(0.05, mic * 0.07));
        ctx.save();
        ctx.strokeStyle = isOverdrive
          ? "rgba(34, 211, 238, 0.65)"
          : `rgba(255, 198, 92, ${(0.38 + Math.min(0.52, mic * 0.7)).toFixed(2)})`;
        ctx.lineWidth = Math.max(1.25, sz * 0.02);
        ctx.setLineDash(isOverdrive ? [4, 4] : []);
        ctx.lineDashOffset = -t * 20;
        ctx.beginPath();
        ctx.arc(cx, sz * 0.5, ringR, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Organic Ambient Floating Embers when alive or working
      if (animate && st !== "sleeping" && st !== "offline" && Math.random() < (isOverdrive ? 0.36 : st === "working" ? 0.16 : 0.05)) {
        particlesRef.current.push({
          x: 0.32 + Math.random() * 0.36,
          y: 0.34 + Math.random() * 0.25,
          vx: (Math.random() - 0.5) * 0.12,
          vy: -0.25 - Math.random() * 0.22,
          life: 0,
          maxLife: 0.65 + Math.random() * 0.4,
          color: isOverdrive && Math.random() > 0.45 ? "#22D3EE" : "#FFE05C",
          size: isOverdrive ? 2.6 : 1.9,
          kind: "dot",
        });
      }

      // Ground shadow
      if (st !== "dragging") {
        const hopCompress = Math.max(0.68, 1 - Math.abs(sp.squish) * 0.8);
        const sw = (st === "success" || react === "dance" ? 0.34 : 0.44) * sz * hopCompress;
        ctx.fillStyle = "rgba(12, 8, 6, 0.36)";
        ctx.beginPath();
        ctx.ellipse(sz * 0.5, sz * 0.915, sw * 0.5, Math.max(1.5, sz * 0.032), 0, 0, Math.PI * 2);
        ctx.fill();
      }

      // Compute smooth transform (squash & stretch + gentle breathing + playful dance sway)
      let hopY = 0;
      let swayX = 0;
      let tilt = 0;
      let breathSx = 1 + sp.squish * 0.65;
      let breathSy = 1 - sp.squish * 0.72;

      if (animate) {
        if (react === "dance" || isOverdrive) {
          swayX = Math.sin(t * 9.5) * cell * 0.85;
          hopY = -Math.abs(Math.sin(t * 9.5)) * cell * 1.6;
          tilt = Math.sin(t * 9.5) * 0.065;
        } else if (react === "boop" || react === "giggle" || react === "catch") {
          hopY = -Math.abs(Math.sin(t * 11)) * cell * 1.1;
          tilt = react === "giggle" ? Math.sin(t * 22) * 0.05 : 0;
        } else if (st === "idle") {
          const br = Math.sin(t * 2.4);
          hopY = br * cell * 0.42;
          breathSx *= 1 - br * 0.018;
          breathSy *= 1 + br * 0.022;
          if (idleBeh === "stretch") {
            breathSy *= 1.045;
            breathSx *= 0.965;
            hopY -= cell * 0.5;
          }
        } else if (st === "listening") {
          hopY = -Math.abs(Math.sin(t * 4.5)) * cell * 0.55 - Math.min(1, mic) * cell * 0.6;
        } else if (st === "speaking") {
          hopY = -Math.abs(Math.sin(t * 8.2)) * cell * 0.65;
        } else if (st === "working") {
          swayX = Math.sin(t * 7.0) * cell * 0.5;
        } else if (st === "success") {
          hopY = -Math.abs(Math.sin(t * 7.5)) * cell * 1.45;
        } else if (st === "notification") {
          hopY = -Math.abs(Math.sin(t * 6.5)) * cell * 1.5;
        } else if (st === "sleeping") {
          const sl = Math.sin(t * 1.3);
          breathSx *= 1 + sl * 0.02;
          breathSy *= 1 - sl * 0.02;
          hopY = cell * 0.7;
        } else if (st === "dragging") {
          hopY = -cell * 1.1;
          tilt = Math.sin(t * 12) * 0.07;
        }
      }

      ctx.save();
      const pivotX = sz * 0.5 + swayX;
      const pivotY = sz * 0.86 + hopY;
      ctx.translate(pivotX, pivotY);
      ctx.rotate(tilt);
      ctx.scale(breathSx, breathSy);
      ctx.translate(-sz * 0.5, -sz * 0.86);

      const ox = 2;
      const oy = 3;
      const cellRadius = Math.min(2.4, cell * 0.2);

      // Warm ember gradient (cyan-gold while in overdrive) gives the flat
      // pixel sprite depth without changing its silhouette or face.
      const flameGradient = ctx.createLinearGradient(0, oy * cell, 0, (oy + 30) * cell);
      if (isOverdrive) {
        flameGradient.addColorStop(0, "#7CF7FF");
        flameGradient.addColorStop(0.45, "#22D3EE");
        flameGradient.addColorStop(0.8, "#F59E0B");
        flameGradient.addColorStop(1, "#EA580C");
      } else {
        flameGradient.addColorStop(0, "#FFE05C");
        flameGradient.addColorStop(0.4, "#FFAE44");
        flameGradient.addColorStop(0.75, "#FF761C");
        flameGradient.addColorStop(1, "#D64812");
      }
      const flameChars = new Set(["F", "H", "D", "G", "Y"]);

      // Draw preserved 32x32 flame-spirit sprite
      for (let y = 0; y < 32; y++) {
        const row = BASE_GRID[y];
        for (let x = 0; x < 32; x++) {
          const ch = row[x];
          if (ch === ".") continue;
          if (st === "sleeping" && y === 24) continue;
          drawGridCell(ctx, x + ox, y + oy, flameChars.has(ch) ? flameGradient : PALETTE[ch], cell, cellRadius);
        }
      }

      // Rosy blush boost when booped / happy / chai / overdrive
      if (react === "boop" || react === "giggle" || react === "treat" || react === "chai" || isOverdrive) {
        drawGridPixels(ctx, [[5, 15, "B"], [8, 15, "B"], [22, 15, "B"], [25, 15, "B"]], ox, oy, cell);
      }

      // Dynamic flame crown tip flicker (rows 0..2)
      if (animate) {
        const flick = animTick % 4;
        if (flick === 1) {
          drawGridPixels(
            ctx,
            [
              [14, 0, "O"],
              [15, 0, isOverdrive ? "P" : "G"],
              [16, 0, "O"],
              [14, 1, "Y"],
              [15, 1, isOverdrive ? "P" : "Y"],
            ],
            ox,
            oy,
            cell
          );
        } else if (flick === 3) {
          drawGridPixels(
            ctx,
            [
              [15, 0, "O"],
              [16, 0, isOverdrive ? "P" : "Y"],
              [17, 0, "O"],
              [14, 2, "Y"],
            ],
            ox,
            oy,
            cell
          );
        }
      }

      // Eyes & Mouth expressions + smooth pointer tracking
      const isBlinking = animate && st === "idle" && react === "none" && animTick % 36 >= 34;
      const happyReaction =
        react === "boop" || react === "giggle" || react === "treat" || react === "catch" || react === "chai";
      const ptr = extPtr ?? localPtrRef.current;

      if (isBlinking || st === "sleeping") {
        drawGridPixels(
          ctx,
          [
            [9, 14, "E"], [10, 14, "E"], [11, 14, "E"],
            [19, 14, "E"], [20, 14, "E"], [21, 14, "E"],
          ],
          ox,
          oy,
          cell
        );
      } else if (isOverdrive) {
        // Starry Overdrive eyes with cyan-gold sparkle
        drawGridPixels(
          ctx,
          [
            [10, 13, "P"], [9, 14, "P"], [10, 14, "W"], [11, 14, "P"], [10, 15, "P"],
            [20, 13, "P"], [19, 14, "P"], [20, 14, "W"], [21, 14, "P"], [20, 15, "P"],
          ],
          ox,
          oy,
          cell
        );
      } else if (st === "success" || happyReaction) {
        drawGridPixels(
          ctx,
          [
            [9, 14, "E"], [10, 13, "E"], [11, 14, "E"],
            [19, 14, "E"], [20, 13, "E"], [21, 14, "E"],
          ],
          ox,
          oy,
          cell
        );
      } else if (st === "error") {
        drawGridPixels(
          ctx,
          [
            [9, 13, "E"], [10, 14, "E"], [11, 14, "E"], [10, 15, "E"],
            [19, 14, "E"], [20, 14, "E"], [21, 13, "E"], [20, 15, "E"],
          ],
          ox,
          oy,
          cell
        );
      } else if (st === "thinking") {
        drawGridPixels(
          ctx,
          [
            [10, 13, "W"], [11, 13, "E"], [10, 14, "E"], [11, 14, "E"],
            [20, 13, "W"], [21, 13, "E"], [20, 14, "E"], [21, 14, "E"],
          ],
          ox,
          oy,
          cell
        );
      } else if (st === "speaking" || st === "working") {
        drawGridPixels(
          ctx,
          [
            [9, 13, "E"], [10, 13, "W"], [11, 13, "E"],
            [9, 14, "E"], [10, 14, "E"], [11, 14, "E"],
            [9, 15, "E"], [10, 15, "E"],
            [19, 13, "E"], [20, 13, "W"], [21, 13, "E"],
            [19, 14, "E"], [20, 14, "E"], [21, 14, "E"],
            [20, 15, "E"], [21, 15, "E"],
          ],
          ox,
          oy,
          cell
        );
      } else {
        // Default lively sparkling pixel eyes (+ horizontal/vertical cursor glance)
        const glanceX = ptr ? (ptr.x > 0.25 ? 1 : ptr.x < -0.25 ? -1 : 0) : idleBeh === "peek" ? (animTick % 12 < 6 ? -1 : 1) : 0;
        const glanceY = ptr && ptr.y < -0.35 ? -1 : 0;
        const wL = glanceX > 0 ? 10 : 9;
        const wR = glanceX > 0 ? 20 : 19;
        const eyePts: Array<[number, number, string]> = [
          [9, 13, wL === 9 && glanceY === 0 ? "W" : "E"],
          [10, 13, wL === 10 || glanceY < 0 ? "W" : "E"],
          [11, 13, "E"],
          [9, 14, "E"],
          [10, 14, "E"],
          [11, 14, "E"],
          [10, 15, "E"],
          [11, 15, "E"],
          [19, 13, wR === 19 && glanceY === 0 ? "W" : "E"],
          [20, 13, wR === 20 || glanceY < 0 ? "W" : "E"],
          [21, 13, "E"],
          [19, 14, "E"],
          [20, 14, "E"],
          [21, 14, "E"],
          [19, 15, "E"],
          [20, 15, "E"],
        ];
        drawGridPixels(ctx, eyePts, ox, oy, cell);
      }

      // Mouth expressions
      if (st === "speaking" || react === "giggle" || react === "treat") {
        const mouthPhase = animate ? animTick % 3 : 1;
        if (mouthPhase === 0) {
          drawGridPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"]], ox, oy, cell);
        } else if (mouthPhase === 1) {
          drawGridPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"], [15, 16, "M"]], ox, oy, cell);
        } else {
          drawGridPixels(
            ctx,
            [[14, 15, "M"], [16, 15, "M"], [14, 16, "M"], [15, 16, "M"], [16, 16, "M"]],
            ox,
            oy,
            cell
          );
        }
      } else if (st === "dragging") {
        drawGridPixels(ctx, [[15, 15, "M"], [15, 16, "M"]], ox, oy, cell);
      } else if (st === "error") {
        drawGridPixels(ctx, [[13, 16, "M"], [14, 15, "M"], [15, 16, "M"], [16, 15, "M"], [17, 16, "M"]], ox, oy, cell);
      } else if (st === "success" || react === "boop" || react === "dance" || react === "catch" || isOverdrive) {
        drawGridPixels(ctx, [[13, 15, "M"], [14, 16, "M"], [15, 16, "M"], [16, 16, "M"], [17, 15, "M"]], ox, oy, cell);
      } else {
        drawGridPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"]], ox, oy, cell);
      }

      // Cozy Corner Idle Micro-Props: Chai cup + steam OR Juggling ember!
      if ((st === "idle" && idleBeh === "chai") || react === "chai") {
        const steamPhase = animTick % 4;
        drawGridPixels(
          ctx,
          [
            [27, 20, "T"], [28, 20, "K"], [29, 20, "T"],
            [27, 21, "T"], [28, 21, "T"], [29, 21, "T"], [30, 21, "T"],
            [27, 22, "O"], [28, 22, "T"], [29, 22, "O"],
            [28, 18 - (steamPhase % 2), "W"],
            [29, 17 - ((steamPhase + 1) % 2), "W"],
          ],
          ox,
          oy,
          cell
        );
      } else if (st === "idle" && idleBeh === "juggle" && react === "none") {
        const orbY = Math.round(1 - Math.abs(Math.sin(t * 4.8)) * 3);
        const orbX = Math.round(15 + Math.cos(t * 4.8) * 3);
        drawGridPixels(
          ctx,
          [
            [orbX, Math.max(0, orbY), "G"],
            [orbX + 1, Math.max(0, orbY), "Y"],
          ],
          ox,
          oy,
          cell
        );
      }

      ctx.restore();

      // State Icon Overlays (Thinking dots, Sleeping Zs, Error Sweat, Notification!)
      if (st === "thinking") {
        const dotIdx = Math.floor(animTick / 2) % 3;
        drawGridPixels(
          ctx,
          [
            [25, 5, dotIdx === 0 ? "Y" : "G"],
            [28, 3, dotIdx === 1 ? "Y" : "G"],
            [31, 1, dotIdx === 2 ? "Y" : "G"],
          ],
          0,
          0,
          cell
        );
      } else if (st === "error") {
        const dropY = 9 + (animTick % 4 < 2 ? 0 : 1);
        drawGridPixels(ctx, [[27, dropY, "P"], [27, dropY + 1, "P"], [28, dropY + 1, "W"]], 0, 0, cell);
      } else if (st === "sleeping") {
        const zY = 5 - (Math.floor(animTick / 3) % 4);
        drawGridPixels(
          ctx,
          [
            [26, zY, "G"], [27, zY, "G"], [28, zY, "G"],
            [27, zY + 1, "G"],
            [26, zY + 2, "G"], [27, zY + 2, "G"], [28, zY + 2, "G"],
          ],
          0,
          0,
          cell
        );
      } else if (st === "notification") {
        drawGridPixels(
          ctx,
          [[28, 3, "O"], [29, 3, "Y"], [30, 3, "O"], [29, 4, "G"], [29, 5, "G"], [29, 7, "Y"]],
          0,
          0,
          cell
        );
      }

      // High-DPI Floating Particle Layer (Hearts, Notes, Stars, Sparks)
      const nextParticles: SparkParticle[] = [];
      for (const p of particlesRef.current) {
        p.life += dt;
        if (p.life >= p.maxLife) continue;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vy += 0.14 * dt;
        const alpha = Math.max(0, 1 - p.life / p.maxLife);
        const px = p.x * sz;
        const py = p.y * sz;
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.fillStyle = p.color;
        if (p.kind === "heart") {
          const r = p.size * 0.55;
          ctx.beginPath();
          ctx.arc(px - r * 0.65, py, r, 0, Math.PI * 2);
          ctx.arc(px + r * 0.65, py, r, 0, Math.PI * 2);
          ctx.lineTo(px, py + r * 2.1);
          ctx.closePath();
          ctx.fill();
        } else if (p.kind === "note") {
          ctx.font = `bold ${Math.round(p.size * 3.4)}px sans-serif`;
          ctx.fillText("♪", px, py);
        } else if (p.kind === "star") {
          ctx.translate(px, py);
          ctx.rotate(p.life * 6);
          ctx.fillRect(-p.size * 0.8, -p.size * 0.25, p.size * 1.6, p.size * 0.5);
          ctx.fillRect(-p.size * 0.25, -p.size * 0.8, p.size * 0.5, p.size * 1.6);
        } else {
          ctx.beginPath();
          ctx.arc(px, py, p.size * 0.65, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
        nextParticles.push(p);
      }
      particlesRef.current = nextParticles;
    };

    const loop = (nowMs: number) => {
      if (nowMs - lastDraw >= minFrameMs) {
        lastDraw = nowMs;
        renderFrame(nowMs);
      }
      if (intensity !== "off" && !reduceMotion) {
        rafId = window.requestAnimationFrame(loop);
      }
    };

    renderFrame(performance.now());
    if (intensity !== "off" && !reduceMotion) {
      rafId = window.requestAnimationFrame(loop);
    }
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [intensity, size]);

  const handleClick = (e: React.MouseEvent) => {
    if (!interactive || !onInteract) return;
    if (e.shiftKey) {
      onInteract("overdrive");
      return;
    }
    const cycles: MascotReaction[] = ["boop", "giggle", "spark", "dance", "treat", "chai"];
    onInteract(cycles[Math.floor(Math.random() * cycles.length)]);
  };

  return (
    <canvas
      ref={canvasRef}
      role="img"
      onMouseMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        localPtrRef.current = {
          x: ((e.clientX - r.left) / Math.max(1, r.width)) * 2 - 1,
          y: ((e.clientY - r.top) / Math.max(1, r.height)) * 2 - 1,
        };
      }}
      onMouseLeave={() => {
        localPtrRef.current = null;
      }}
      onClick={interactive && onInteract ? handleClick : undefined}
      style={{
        width: `${size}px`,
        height: `${size}px`,
      }}
      className={`select-none ${interactive && onInteract ? "cursor-pointer active:scale-95 transition-transform" : ""} ${className}`}
      aria-label={`KAI Mascot (${state})`}
    />
  );
};
