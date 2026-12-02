import React, { useEffect, useRef } from "react";
import type { AnimationIntensity, MascotState } from "../shared/types";

interface KaiMascotCanvasProps {
  state: MascotState;
  size: number;
  intensity?: AnimationIntensity;
  idleAnimation?: boolean;
  micLevel?: number;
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
  P: "#6FD6FF", // sweat/info accent
};

// Base 32x32 centered original KAI flame-spirit sprite (offset +2px inside 36x36 canvas)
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

function drawPixel(ctx: CanvasRenderingContext2D, x: number, y: number, color: string) {
  if (x < 0 || y < 0 || x >= 36 || y >= 36) return;
  ctx.fillStyle = color;
  ctx.fillRect(x, y, 1, 1);
}

function drawPixels(ctx: CanvasRenderingContext2D, pts: Array<[number, number, string]>, ox: number, oy: number) {
  for (const [x, y, ch] of pts) {
    drawPixel(ctx, x + ox, y + oy, PALETTE[ch] ?? ch);
  }
}

export const KaiMascotCanvas: React.FC<KaiMascotCanvasProps> = ({
  state,
  size,
  intensity = "normal",
  idleAnimation = true,
  micLevel = 0,
  className = "",
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const frameRef = useRef(0);
  const propsRef = useRef({ state, intensity, idleAnimation, micLevel });
  propsRef.current = { state, intensity, idleAnimation, micLevel };

  useEffect(() => {
    const intervalMs =
      intensity === "off"
        ? 0
        : intensity === "subtle"
          ? 160
          : intensity === "lively"
            ? 65
            : 95;

    const renderFrame = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const { state: st, intensity: inten, idleAnimation: idleAnim, micLevel: mic } = propsRef.current;
      const tick = frameRef.current;
      const animate = inten !== "off" && (st !== "idle" || idleAnim);

      ctx.clearRect(0, 0, 36, 36);
      ctx.imageSmoothingEnabled = false;

      // Vertical breathing / hop offset
      let ox = 2;
      let oy = 3;
      if (animate) {
        if (st === "idle") oy += Math.sin(tick * 0.25) > 0.35 ? -1 : 0;
        else if (st === "listening") oy += tick % 6 < 3 ? 0 : -1;
        else if (st === "speaking") oy += tick % 4 < 2 ? 0 : -1;
        else if (st === "working") ox += tick % 4 < 2 ? 0 : 1;
        else if (st === "success") oy += [0, -1, -2, -1, 0, 0][tick % 6];
        else if (st === "notification") oy += tick % 6 < 3 ? -2 : 0;
        else if (st === "sleeping") oy += 1;
        else if (st === "dragging") {
          oy += -1;
          ox += tick % 4 < 2 ? 0 : 1;
        }
      }

      // Soft ground shadow (skip while dragging/jumping high)
      if (st !== "dragging") {
        ctx.fillStyle = "rgba(18, 10, 6, 0.32)";
        const sw = st === "success" ? 12 : 16;
        ctx.fillRect(18 - Math.floor(sw / 2), 32, sw, 2);
      }

      // Listening acoustic halo ring around mascot
      if (st === "listening") {
        const pulse = animate ? 0.35 + Math.min(0.6, mic * 0.8 + (tick % 6) * 0.05) : 0.45;
        ctx.strokeStyle = `rgba(255, 198, 92, ${pulse.toFixed(2)})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(18, 18, 15.5, 0, Math.PI * 2);
        ctx.stroke();
      }

      // Draw base sprite
      for (let y = 0; y < 32; y++) {
        const row = BASE_GRID[y];
        for (let x = 0; x < 32; x++) {
          const ch = row[x];
          if (ch === ".") continue;
          // Sleep squish skips row 24 slightly
          if (st === "sleeping" && y === 24) continue;
          drawPixel(ctx, x + ox, y + oy, PALETTE[ch]);
        }
      }

      // Animated flame crown tip flicker (rows 1..3)
      if (animate) {
        const flick = tick % 4;
        if (flick === 1) {
          drawPixels(
            ctx,
            [
              [14, 0, "O"],
              [15, 0, "G"],
              [16, 0, "O"],
              [14, 1, "Y"],
              [15, 1, "Y"],
            ],
            ox,
            oy
          );
        } else if (flick === 3) {
          drawPixels(
            ctx,
            [
              [15, 0, "O"],
              [16, 0, "Y"],
              [17, 0, "O"],
              [14, 2, "Y"],
            ],
            ox,
            oy
          );
        }
      }

      // Eyes & Mouth by state
      const isBlinking = animate && st === "idle" && tick % 34 >= 32;
      if (isBlinking || st === "sleeping") {
        // Peaceful closed eyes
        drawPixels(
          ctx,
          [
            [9, 14, "E"],
            [10, 14, "E"],
            [11, 14, "E"],
            [19, 14, "E"],
            [20, 14, "E"],
            [21, 14, "E"],
          ],
          ox,
          oy
        );
      } else if (st === "success") {
        // Happy ^ ^ eyes
        drawPixels(
          ctx,
          [
            [9, 14, "E"],
            [10, 13, "E"],
            [11, 14, "E"],
            [19, 14, "E"],
            [20, 13, "E"],
            [21, 14, "E"],
          ],
          ox,
          oy
        );
      } else if (st === "error") {
        // Worried angled eyes
        drawPixels(
          ctx,
          [
            [9, 13, "E"],
            [10, 14, "E"],
            [11, 14, "E"],
            [19, 14, "E"],
            [20, 14, "E"],
            [21, 13, "E"],
            [10, 15, "E"],
            [20, 15, "E"],
          ],
          ox,
          oy
        );
      } else if (st === "thinking") {
        // Looking up-right thoughtful eyes
        drawPixels(
          ctx,
          [
            [10, 13, "W"],
            [11, 13, "E"],
            [10, 14, "E"],
            [11, 14, "E"],
            [20, 13, "W"],
            [21, 13, "E"],
            [20, 14, "E"],
            [21, 14, "E"],
          ],
          ox,
          oy
        );
      } else if (st === "dragging") {
        // Wide surprised eyes
        drawPixels(
          ctx,
          [
            [9, 13, "E"],
            [10, 13, "W"],
            [11, 13, "E"],
            [9, 14, "E"],
            [10, 14, "E"],
            [11, 14, "E"],
            [9, 15, "E"],
            [10, 15, "E"],
            [19, 13, "E"],
            [20, 13, "W"],
            [21, 13, "E"],
            [19, 14, "E"],
            [20, 14, "E"],
            [21, 14, "E"],
            [20, 15, "E"],
            [21, 15, "E"],
          ],
          ox,
          oy
        );
      } else {
        // Default lively sparkling eyes (wider when listening)
        const eyePts: Array<[number, number, string]> = [
          [9, 13, "W"],
          [10, 13, "E"],
          [11, 13, "E"],
          [9, 14, "E"],
          [10, 14, "E"],
          [11, 14, "E"],
          [10, 15, "E"],
          [11, 15, "E"],
          [19, 13, "W"],
          [20, 13, "E"],
          [21, 13, "E"],
          [19, 14, "E"],
          [20, 14, "E"],
          [21, 14, "E"],
          [19, 15, "E"],
          [20, 15, "E"],
        ];
        drawPixels(ctx, eyePts, ox, oy);
      }

      // Mouth expressions
      if (st === "speaking") {
        const mouthPhase = animate ? tick % 3 : 1;
        if (mouthPhase === 0) {
          drawPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"]], ox, oy);
        } else if (mouthPhase === 1) {
          drawPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"], [15, 16, "M"]], ox, oy);
        } else {
          drawPixels(
            ctx,
            [
              [14, 15, "M"],
              [16, 15, "M"],
              [14, 16, "M"],
              [15, 16, "M"],
              [16, 16, "M"],
            ],
            ox,
            oy
          );
        }
      } else if (st === "dragging") {
        drawPixels(ctx, [[15, 15, "M"], [15, 16, "M"]], ox, oy);
      } else if (st === "error") {
        drawPixels(ctx, [[13, 16, "M"], [14, 15, "M"], [15, 16, "M"], [16, 15, "M"], [17, 16, "M"]], ox, oy);
      } else if (st === "success") {
        drawPixels(ctx, [[13, 15, "M"], [14, 16, "M"], [15, 16, "M"], [16, 16, "M"], [17, 15, "M"]], ox, oy);
      } else {
        // Warm gentle smile
        drawPixels(ctx, [[14, 15, "M"], [15, 15, "M"], [16, 15, "M"]], ox, oy);
      }

      // State particle overlays
      if (st === "thinking") {
        const dotIdx = Math.floor(tick / 3) % 3;
        const colors = [dotIdx === 0 ? "Y" : "G", dotIdx === 1 ? "Y" : "G", dotIdx === 2 ? "Y" : "G"];
        drawPixels(
          ctx,
          [
            [24, 5, colors[0]],
            [27, 3, colors[1]],
            [30, 1, colors[2]],
          ],
          0,
          0
        );
      } else if (st === "working") {
        // Animated working spark gear particles near paws
        const p = tick % 4;
        const coords: Array<[number, number]> = [
          [3, 19],
          [4, 21],
          [32, 19],
          [31, 21],
        ];
        coords.forEach(([cx, cy], idx) => {
          drawPixel(ctx, cx, cy, (idx + p) % 2 === 0 ? PALETTE.G : PALETTE.H);
        });
      } else if (st === "success") {
        const p = tick % 4;
        drawPixels(
          ctx,
          [
            [4, 5 + (p % 2), "Y"],
            [31, 6 - (p % 2), "G"],
            [6, 11 - (p % 2), "G"],
            [29, 10 + (p % 2), "Y"],
          ],
          0,
          0
        );
      } else if (st === "error") {
        // Cute sweat/concern drop on right brow
        const dropY = 9 + (tick % 4 < 2 ? 0 : 1);
        drawPixels(
          ctx,
          [
            [27, dropY, "P"],
            [27, dropY + 1, "P"],
            [28, dropY + 1, "W"],
          ],
          0,
          0
        );
      } else if (st === "sleeping") {
        // Floating Zzz pixel glyph
        const zY = 5 - (Math.floor(tick / 4) % 4);
        drawPixels(
          ctx,
          [
            [26, zY, "G"],
            [27, zY, "G"],
            [28, zY, "G"],
            [27, zY + 1, "G"],
            [26, zY + 2, "G"],
            [27, zY + 2, "G"],
            [28, zY + 2, "G"],
          ],
          0,
          0
        );
      } else if (st === "notification") {
        // Alert exclamation spark
        drawPixels(
          ctx,
          [
            [28, 3, "O"],
            [29, 3, "Y"],
            [30, 3, "O"],
            [29, 4, "G"],
            [29, 5, "G"],
            [29, 7, "Y"],
          ],
          0,
          0
        );
      }

      if (animate) {
        frameRef.current += 1;
      }
    };

    renderFrame();
    if (intervalMs === 0) return;
    const id = window.setInterval(renderFrame, intervalMs);
    return () => window.clearInterval(id);
  }, [intensity]);

  return (
    <canvas
      ref={canvasRef}
      width={36}
      height={36}
      style={{
        width: `${size}px`,
        height: `${size}px`,
        imageRendering: "pixelated",
      }}
      className={className}
    />
  );
};
