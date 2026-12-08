import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  AudioLines,
  Check,
  CheckCircle2,
  Clock,
  Coffee,
  Eye,
  Flame,
  FolderOpen,
  Gamepad2,
  Heart,
  Laugh,
  Loader2,
  Maximize2,
  Mic,
  MicOff,
  Moon,
  Music,
  Send,
  Settings,
  Sparkles,
  Volume2,
  VolumeX,
  X,
  Zap,
} from "lucide-react";
import { KaiMascotCanvas } from "../mascot/KaiMascotCanvas";
import { kaiApi } from "../shared/api";
import {
  CORNER_IDLE_WHISPERS,
  FUNNY_JOKES_MULTILINGUAL,
  pickRandomQuip,
  REACTION_RESPONSES,
  WITTY_IDLE_QUIPS,
  type IdleBehavior,
  type MascotReaction,
} from "../shared/kaiHumor";
import { playKaiSound } from "../shared/kaiSound";
import {
  applyCompanionPlacement,
  exitApplication,
  hideCompanionWindow,
  listenTauriEvent,
  moveCompanionBy,
  openMainWindow,
  openOsPermissionSettings,
  resizeCompanionWindow,
  setCompanionHitRects,
  type HitRect,
} from "../shared/tauriBridge";
import type {
  ChatMessage,
  CompanionLiveStatus,
  ConfirmationRequest,
  KaiFullSettings,
  MascotState,
  ProjectItem,
  TaskItem,
  VoiceStatus,
} from "../shared/types";

export const CompanionApp: React.FC = () => {
  const [settings, setSettings] = useState<KaiFullSettings | null>(null);
  const [companion, setCompanion] = useState<CompanionLiveStatus>({
    state: "idle",
    message: "Hi, I'm KAI! I'm here to help you.",
  });
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [micLevel, setMicLevel] = useState(0);
  const [panelOpen, setPanelOpen] = useState(
    () => typeof window !== "undefined" && new URLSearchParams(window.location.search).get("open") === "1"
  );
  const [contextMenuOpen, setContextMenuOpen] = useState(false);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [activeTasks, setActiveTasks] = useState<TaskItem[]>([]);
  const [pendingConf, setPendingConf] = useState<ConfirmationRequest | null>(null);
  const [editedPrompt, setEditedPrompt] = useState("");
  const [autoSubmitPrompt, setAutoSubmitPrompt] = useState(false);
  const [input, setInput] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [bubbleVisible, setBubbleVisible] = useState(true);
  const [mascotReaction, setMascotReaction] = useState<MascotReaction>("none");
  const [idleBehavior, setIdleBehavior] = useState<IdleBehavior>("none");
  const [combo, setCombo] = useState(0);
  const [overdrive, setOverdrive] = useState(false);
  const [gameActive, setGameActive] = useState(false);
  const [gameScore, setGameScore] = useState(0);
  const [bestScore, setBestScore] = useState(() => {
    try {
      return Number(window.localStorage.getItem("kai_ember_best") || "0") || 0;
    } catch {
      return 0;
    }
  });
  const [embers, setEmbers] = useState<Array<{ id: number; x: number; y: number; cyan: boolean }>>([]);
  const [hoverMascot, setHoverMascot] = useState(false);
  const [pointerNorm, setPointerNorm] = useState<{ x: number; y: number } | null>(null);
  const [micPermissionMsg, setMicPermissionMsg] = useState<string | null>(null);
  const reactionResetRef = useRef<number | null>(null);
  const comboResetRef = useRef<number | null>(null);
  const overdriveResetRef = useRef<number | null>(null);
  const emberIdRef = useRef(1);
  const emberRefs = useRef<Map<number, HTMLButtonElement>>(new Map());
  const gameHudRef = useRef<HTMLDivElement | null>(null);

  const soundAllowed = Boolean(settings?.companion.notification_sound ?? true) && !voice?.tts_muted;

  const activateOverdrive = useCallback(
    (customText?: string) => {
      setOverdrive(true);
      setMascotReaction("none");
      window.requestAnimationFrame(() => setMascotReaction("overdrive"));
      if (overdriveResetRef.current) window.clearTimeout(overdriveResetRef.current);
      overdriveResetRef.current = window.setTimeout(() => setOverdrive(false), 6500);
      playKaiSound("overdrive", soundAllowed, 6);
      setCompanion((prev) => ({
        ...prev,
        message: customText ?? pickRandomQuip(REACTION_RESPONSES.overdrive),
      }));
      setBubbleVisible(true);
    },
    [soundAllowed]
  );

  const triggerPlayReaction = useCallback(
    (kind: MascotReaction, customText?: string) => {
      if (kind === "overdrive") {
        activateOverdrive(customText);
        return;
      }
      const nextCombo = kind === "boop" || kind === "catch" ? combo + 1 : combo;
      if (kind === "boop" || kind === "catch") {
        setCombo(nextCombo);
        if (comboResetRef.current) window.clearTimeout(comboResetRef.current);
        comboResetRef.current = window.setTimeout(() => setCombo(0), 3200);
        if (nextCombo > 0 && nextCombo % 5 === 0) {
          activateOverdrive();
          return;
        }
      }
      setMascotReaction("none");
      window.requestAnimationFrame(() => setMascotReaction(kind));
      if (reactionResetRef.current) window.clearTimeout(reactionResetRef.current);
      reactionResetRef.current = window.setTimeout(() => setMascotReaction("none"), 1700);
      if (kind !== "none") {
        playKaiSound(kind === "chai" ? "treat" : kind, soundAllowed, nextCombo || 1);
      }
      const quip =
        customText ??
        (kind !== "none" ? pickRandomQuip(REACTION_RESPONSES[kind]) : pickRandomQuip(WITTY_IDLE_QUIPS));
      setCompanion((prev) => ({ ...prev, message: quip }));
      setBubbleVisible(true);
    },
    [activateOverdrive, combo, soundAllowed]
  );

  const mascotRef = useRef<HTMLDivElement | null>(null);
  const bubbleRef = useRef<HTMLDivElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const dragState = useRef<{ active: boolean; moved: boolean; startX: number; startY: number; lastX: number; lastY: number }>({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
    lastX: 0,
    lastY: 0,
  });
  const idleSleepTimer = useRef<number | null>(null);
  const bubbleAutoHideTimer = useRef<number | null>(null);
  const clickDebounceTimer = useRef<number | null>(null);

  useEffect(() => {
    document.body.classList.add("companion-mode");
    return () => document.body.classList.remove("companion-mode");
  }, []);

  // Load bootstrap state & subscribe to shared WebSocket
  useEffect(() => {
    let mounted = true;
    const load = async () => {
      try {
        const state = await kaiApi.getState();
        if (!mounted) return;
        setSettings(state.settings);
        setVoice(state.voice);
        setCompanion(state.companion);
        setProjects(state.projects);
        setActiveTasks(state.tasks.filter((t) => t.status === "in_progress"));
        setPendingConf(state.pending_confirmations[0] ?? null);
        if (state.pending_confirmations[0]?.details?.editable_prompt) {
          setEditedPrompt(String(state.pending_confirmations[0].details.editable_prompt));
          setAutoSubmitPrompt(Boolean(state.pending_confirmations[0].details?.auto_submit));
        }
        const firstConv = state.conversations[0];
        if (firstConv) {
          setActiveConvId(firstConv.id);
          const msgs = await kaiApi.listMessages(firstConv.id);
          if (mounted) setMessages(msgs.slice(-8));
        }
        await applyCompanionPlacement(
          state.settings.companion.position_x,
          state.settings.companion.position_y,
          state.settings.companion.always_on_top,
          state.settings.companion.enabled
        );
      } catch {
        // Retry handled by WS/timer if backend still booting
      }
    };
    void load();

    const unsub = kaiApi.subscribe((ev) => {
      const t = String(ev.type || "");
      if (t === "companion_status") {
        const st = (ev.state as MascotState) || "idle";
        const msg = String(ev.message || "");
        setCompanion({
          state: st,
          message: msg,
          task_id: ev.task_id as string | undefined,
          task_status: ev.task_status as string | undefined,
          progress: ev.progress as number | undefined,
        });
        setBubbleVisible(true);
      } else if (t === "voice_status") {
        setVoice(ev.status as VoiceStatus);
      } else if (t === "mic_level") {
        setMicLevel(Number(ev.level || 0));
      } else if (t === "wake_word_detected") {
        setCompanion({ state: "listening", message: "I'm listening..." });
        setBubbleVisible(true);
      } else if (t === "settings_updated") {
        const s = ev.settings as KaiFullSettings;
        setSettings(s);
        void applyCompanionPlacement(
          s.companion.position_x,
          s.companion.position_y,
          s.companion.always_on_top,
          s.companion.enabled
        );
      } else if (t === "message_created") {
        const m = ev.message as ChatMessage;
        setActiveConvId((prev) => prev || m.conversation_id);
        setMessages((prev) => {
          if (prev.some((x) => x.id === m.id)) return prev;
          return [...prev, m].slice(-10);
        });
      } else if (t === "chat_stream_delta") {
        const mid = String(ev.message_id || "");
        const content = String(ev.content || "");
        setMessages((prev) => prev.map((m) => (m.id === mid ? { ...m, content } : m)));
      } else if (t === "chat_stream_done") {
        const m = ev.message as ChatMessage;
        setMessages((prev) => prev.map((x) => (x.id === m.id ? m : x)));
      } else if (t === "task_updated") {
        const task = ev.task as TaskItem;
        setActiveTasks((prev) => {
          const rest = prev.filter((x) => x.id !== task.id);
          return task.status === "in_progress" ? [task, ...rest] : rest;
        });
      } else if (t === "tasks_cleared") {
        setActiveTasks((prev) => prev.filter((x) => x.status === "in_progress"));
      } else if (t === "confirmation_required") {
        const c = ev.confirmation as ConfirmationRequest;
        setPendingConf(c);
        setEditedPrompt(String(c.details?.editable_prompt || ""));
        setAutoSubmitPrompt(Boolean(c.details?.auto_submit));
        setPanelOpen(true);
      } else if (t === "confirmation_resolved") {
        setPendingConf((prev) => (prev && prev.id === ev.id ? null : prev));
      } else if (t === "permission_required") {
        const msg = String(ev.reason || "Microphone permission is required.");
        setMicPermissionMsg(msg);
        setCompanion({ state: "error", message: msg });
        setBubbleVisible(true);
      } else if (t === "voice_error") {
        const msg = String(ev.error || "").trim();
        if (msg) {
          setCompanion({ state: "error", message: msg });
          setBubbleVisible(true);
        }
      }
    });

    const unlistenOpenChat = listenTauriEvent("kai-open-companion-chat", () => {
      setPanelOpen(true);
      setContextMenuOpen(false);
    });

    return () => {
      mounted = false;
      unsub();
      void unlistenOpenChat.then((fn) => fn());
    };
  }, []);

  // Dynamically resize companion window cleanly when mini-panel, context menu, or corner mini-game opens
  useEffect(() => {
    const mascotSize = settings?.companion.size ?? 88;
    const w = panelOpen ? 460 : Math.max(430, mascotSize + 350);
    const h = panelOpen ? 540 : contextMenuOpen ? 360 : gameActive ? 310 : Math.max(225, mascotSize + 135);
    void resizeCompanionWindow(w, h);
  }, [panelOpen, contextMenuOpen, gameActive, settings?.companion.size]);

  // Cozy living corner behaviors when KAI sits still in the corner
  useEffect(() => {
    if (companion.state !== "idle" || panelOpen || gameActive) {
      setIdleBehavior("none");
      return;
    }
    const behaviors: IdleBehavior[] = ["chai", "none", "juggle", "peek", "stretch", "none"];
    let idx = 0;
    const id = window.setInterval(() => {
      idx = (idx + 1) % behaviors.length;
      const next = behaviors[idx];
      setIdleBehavior(next);
      if (next !== "none" && !hoverMascot) {
        setCompanion((prev) => (prev.state === "idle" ? { ...prev, message: pickRandomQuip(CORNER_IDLE_WHISPERS[next]) } : prev));
      }
    }, 16_000);
    return () => window.clearInterval(id);
  }, [companion.state, panelOpen, gameActive, hoverMascot]);

  // Ember Catch mini-game spawner inside transparent corner overlay
  useEffect(() => {
    if (!gameActive || panelOpen) {
      setEmbers([]);
      return;
    }
    const spawn = () => {
      const id = emberIdRef.current++;
      const x = 18 + Math.round(Math.random() * 240);
      const y = 16 + Math.round(Math.random() * 110);
      setEmbers((prev) => [...prev.slice(-2), { id, x, y, cyan: Math.random() > 0.7 }]);
      window.setTimeout(() => {
        setEmbers((prev) => prev.filter((em) => em.id !== id));
      }, 2800);
    };
    spawn();
    const id = window.setInterval(spawn, 1050);
    return () => window.clearInterval(id);
  }, [gameActive, panelOpen]);

  const catchEmber = (id: number, cyan: boolean) => {
    setEmbers((prev) => prev.filter((e) => e.id !== id));
    const nextScore = gameScore + (cyan ? 3 : 1);
    setGameScore(nextScore);
    if (nextScore > bestScore) {
      setBestScore(nextScore);
      try {
        window.localStorage.setItem("kai_ember_best", String(nextScore));
      } catch {
        // ignore storage errors
      }
    }
    triggerPlayReaction("catch", cyan ? "Cyan Turbo Ember! +3 ⚡" : undefined);
  };

  // Gently enter sleeping state after prolonged inactivity when idle
  useEffect(() => {
    if (idleSleepTimer.current) window.clearTimeout(idleSleepTimer.current);
    if (companion.state === "idle" && !panelOpen && !gameActive) {
      idleSleepTimer.current = window.setTimeout(() => {
        setCompanion((prev) => (prev.state === "idle" ? { ...prev, state: "sleeping", message: "Power-napping in the corner..." } : prev));
      }, 110_000);
    }
    return () => {
      if (idleSleepTimer.current) window.clearTimeout(idleSleepTimer.current);
    };
  }, [companion.state, panelOpen, gameActive]);

  // Keep hit-rects synced to Rust so transparent areas stay 100% click-through!
  const syncHitRects = useCallback(() => {
    const rects: HitRect[] = [];
    for (const ref of [mascotRef, bubbleRef, panelRef, menuRef, gameHudRef]) {
      const el = ref.current;
      if (!el) continue;
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        rects.push({ x: r.left, y: r.top, width: r.width, height: r.height });
      }
    }
    for (const el of emberRefs.current.values()) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        rects.push({ x: r.left - 4, y: r.top - 4, width: r.width + 8, height: r.height + 8 });
      }
    }
    void setCompanionHitRects(rects, isDragging || panelOpen || contextMenuOpen);
  }, [isDragging, panelOpen, contextMenuOpen]);

  useEffect(() => {
    syncHitRects();
    const ro = new ResizeObserver(() => syncHitRects());
    for (const ref of [mascotRef, bubbleRef, panelRef, menuRef, gameHudRef]) {
      if (ref.current) ro.observe(ref.current);
    }
    const id = window.setInterval(syncHitRects, 200);
    return () => {
      ro.disconnect();
      window.clearInterval(id);
    };
  }, [syncHitRects, bubbleVisible, companion.message, panelOpen, contextMenuOpen, pendingConf, gameActive, embers.length, hoverMascot]);

  // Auto-fade transient idle/success status bubble gently after 8 seconds unless listening/working/open
  useEffect(() => {
    if (bubbleAutoHideTimer.current) window.clearTimeout(bubbleAutoHideTimer.current);
    if (["idle", "success", "sleeping"].includes(companion.state) && !panelOpen) {
      bubbleAutoHideTimer.current = window.setTimeout(() => {
        setBubbleVisible(false);
      }, 9000);
    } else {
      setBubbleVisible(true);
    }
    return () => {
      if (bubbleAutoHideTimer.current) window.clearTimeout(bubbleAutoHideTimer.current);
    };
  }, [companion.state, companion.message, panelOpen]);

  const effectiveMascotState: MascotState = isDragging ? "dragging" : companion.state;
  const showBubble = (settings?.companion.show_status_bubble ?? true) && bubbleVisible && Boolean(companion.message);

  // Mascot Pointer Dragging + Click + Double-Click
  const onMascotMouseDown = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    setContextMenuOpen(false);
    dragState.current = {
      active: true,
      moved: false,
      startX: e.screenX,
      startY: e.screenY,
      lastX: e.screenX,
      lastY: e.screenY,
    };
  };

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      const ds = dragState.current;
      if (!ds.active) return;
      const dist = Math.hypot(e.screenX - ds.startX, e.screenY - ds.startY);
      if (!ds.moved && dist > 4) {
        ds.moved = true;
        setIsDragging(true);
      }
      if (ds.moved) {
        const dx = e.screenX - ds.lastX;
        const dy = e.screenY - ds.lastY;
        ds.lastX = e.screenX;
        ds.lastY = e.screenY;
        if (dx !== 0 || dy !== 0) {
          void moveCompanionBy(dx, dy);
        }
      }
    };
    const onUp = async (e: MouseEvent) => {
      const ds = dragState.current;
      if (!ds.active) return;
      ds.active = false;
      if (ds.moved) {
        setIsDragging(false);
        const pos = await moveCompanionBy(0, 0);
        if (pos && settings) {
          const updated: KaiFullSettings = {
            ...settings,
            companion: {
              ...settings.companion,
              position_x: pos.x,
              position_y: pos.y,
              monitor_name: pos.monitor,
            },
          };
          setSettings(updated);
          void kaiApi.updateSettings(updated);
        }
      } else if (e.detail === 1) {
        if (clickDebounceTimer.current) window.clearTimeout(clickDebounceTimer.current);
        clickDebounceTimer.current = window.setTimeout(() => {
          clickDebounceTimer.current = null;
          setBubbleVisible(true);
          setPanelOpen((p) => !p);
        }, 180);
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (clickDebounceTimer.current) window.clearTimeout(clickDebounceTimer.current);
    };
  }, [settings]);

  const handleSend = async (textOverride?: string) => {
    const txt = (textOverride ?? input).trim();
    if (!txt) return;
    if (!textOverride) setInput("");
    try {
      const res = await kaiApi.sendMessage({
        conversation_id: activeConvId,
        text: txt,
        source: "companion",
        speak_reply: Boolean(
          voice?.tts_muted === false &&
            settings?.voice.tts_enabled &&
            (settings?.voice.speak_text_replies || voice?.live_voice || voice?.background_listening)
        ),
      });
      setActiveConvId(res.conversation_id);
    } catch (err) {
      if (!textOverride) setInput(txt);
      const msg = err instanceof Error ? err.message : "Backend not connected yet.";
      setCompanion({ state: "error", message: msg });
      setBubbleVisible(true);
    }
  };

  const toggleBackgroundListening = async () => {
    try {
      const res = voice?.background_listening
        ? await kaiApi.stopBackgroundListening()
        : await kaiApi.startBackgroundListening();
      if (res?.permission_required) {
        const msg = res.error || "Microphone permission is required.";
        setMicPermissionMsg(msg);
        setPanelOpen(true);
      } else {
        setMicPermissionMsg(null);
      }
    } catch (err) {
      setCompanion({ state: "error", message: err instanceof Error ? err.message : "Mic toggle failed." });
      setBubbleVisible(true);
    }
  };

  const handleLiveVoiceToggle = async () => {
    try {
      const res = voice?.live_voice ? await kaiApi.stopLiveVoice() : await kaiApi.startLiveVoice();
      if (res?.permission_required) {
        const msg = res.error || "Microphone permission is required.";
        setMicPermissionMsg(msg);
        setPanelOpen(true);
      } else {
        setMicPermissionMsg(null);
      }
    } catch (err) {
      setCompanion({ state: "error", message: err instanceof Error ? err.message : "Live voice failed." });
      setBubbleVisible(true);
    }
  };

  const handleCompanionPttToggle = async () => {
    try {
      if (voice?.ptt_active) {
        await kaiApi.stopPushToTalk();
      } else {
        const res = await kaiApi.startPushToTalk();
        if (res?.permission_required) {
          const msg = res.error || "Microphone permission is required.";
          setMicPermissionMsg(msg);
          setPanelOpen(true);
        } else {
          setMicPermissionMsg(null);
        }
      }
    } catch (err) {
      setCompanion({ state: "error", message: err instanceof Error ? err.message : "Voice capture failed." });
      setBubbleVisible(true);
    }
  };

  const bubbleIcon = useMemo(() => {
    switch (effectiveMascotState) {
      case "listening":
        return <Mic className="w-3.5 h-3.5 text-amber-400 animate-pulse shrink-0" />;
      case "thinking":
      case "working":
      case "transcribing":
      case "understanding":
      case "planning":
      case "executing":
      case "verifying":
        return <Loader2 className="w-3.5 h-3.5 text-amber-400 animate-spin shrink-0" />;
      case "success":
        return <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />;
      case "error":
        return <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" />;
      case "sleeping":
        return <Moon className="w-3.5 h-3.5 text-slate-400 shrink-0" />;
      case "speaking":
        return <Volume2 className="w-3.5 h-3.5 text-amber-300 shrink-0" />;
      default:
        return <Clock className="w-3.5 h-3.5 text-amber-400/90 shrink-0" />;
    }
  }, [effectiveMascotState]);

  const mascotSize = settings?.companion.size ?? 88;
  const topProject = projects[0];

  return (
    <div className="w-full h-full relative flex flex-col items-end justify-end p-3 pointer-events-none select-none">
      {/* Compact Interaction Panel */}
      {panelOpen && (
        <div
          ref={panelRef}
          className="pointer-events-auto kai-animate-in mb-2.5 w-[390px] max-h-[385px] flex flex-col rounded-2xl bg-[#16171d]/95 backdrop-blur-xl border border-white/12 shadow-[0_18px_50px_rgba(0,0,0,0.65)] text-slate-100 overflow-hidden"
        >
          {/* Header */}
          <div className="flex items-center justify-between px-3.5 py-2.5 border-b border-white/10 bg-white/[0.03]">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-amber-400 shadow-[0_0_8px_#fbbf24]" />
              <span className="font-semibold text-xs tracking-wide text-amber-50">KAI Companion</span>
              {voice?.mic_active && (
                <span className="px-1.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 text-[10px] font-medium flex items-center gap-1">
                  <Mic className="w-2.5 h-2.5" /> Mic Live
                </span>
              )}
            </div>
            <div className="flex items-center gap-1">
              <button
                onClick={() => void kaiApi.toggleMute()}
                title={voice?.tts_muted ? "Unmute speech" : "Mute speech"}
                className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 transition"
              >
                {voice?.tts_muted ? <VolumeX className="w-3.5 h-3.5" /> : <Volume2 className="w-3.5 h-3.5" />}
              </button>
              <button
                onClick={() => void openMainWindow("chat")}
                title="Open full KAI application"
                className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 transition"
              >
                <Maximize2 className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => void openMainWindow("settings")}
                title="Settings"
                className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 transition"
              >
                <Settings className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={() => setPanelOpen(false)}
                title="Minimize"
                className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 transition"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          {/* Inline Confirmation Card */}
          {pendingConf && (
            <div className="m-2.5 p-2.5 rounded-xl bg-amber-500/12 border border-amber-400/35 text-xs space-y-2">
              <div className="font-semibold text-amber-200">{pendingConf.title}</div>
              <div className="text-slate-300 text-[11px] leading-relaxed">{pendingConf.description}</div>
              {Boolean(pendingConf.details?.editable_prompt) && (
                <>
                  <textarea
                    value={editedPrompt}
                    onChange={(e) => setEditedPrompt(e.target.value)}
                    rows={3}
                    className="w-full rounded-lg bg-black/40 border border-white/15 p-2 text-[11px] text-slate-100 focus:outline-none focus:border-amber-400"
                  />
                  <label className="flex items-center gap-1.5 text-[10.5px] text-slate-200 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={autoSubmitPrompt}
                      onChange={(e) => setAutoSubmitPrompt(e.target.checked)}
                      className="accent-amber-500 w-3 h-3"
                    />
                    <span>Auto-submit after paste</span>
                  </label>
                </>
              )}
              <div className="flex flex-wrap justify-end gap-1.5">
                <button
                  onClick={() => void kaiApi.resolveConfirmation(pendingConf.id, false)}
                  className="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-slate-200 text-[11px]"
                >
                  Cancel
                </button>
                {["click_ui_element", "type_text", "press_hotkey", "mouse_drag", "tile_windows", "control_window", "send_discord_dm", "send_app_message", "run_ui_sequence", "ask_chatgpt"].includes(
                  pendingConf.tool_name
                ) && (
                  <button
                    onClick={() => void kaiApi.resolveConfirmation(pendingConf.id, true, {}, "", true)}
                    className="px-2.5 py-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/40 text-emerald-200 text-[11px]"
                  >
                    Allow All
                  </button>
                )}
                <button
                  onClick={() =>
                    void kaiApi.resolveConfirmation(
                      pendingConf.id,
                      true,
                      pendingConf.details?.editable_prompt
                        ? { prompt: editedPrompt, auto_submit: autoSubmitPrompt }
                        : {}
                    )
                  }
                  className="px-2.5 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-[11px] flex items-center gap-1"
                >
                  <Check className="w-3 h-3" /> {pendingConf.details?.editable_prompt && autoSubmitPrompt ? "Send" : "Allow"}
                </button>
              </div>
            </div>
          )}

          {/* Active Multi-Task Queue Mini Cards */}
          {activeTasks.length > 0 && (
            <div className="mx-2.5 mt-2 space-y-1.5 max-h-28 overflow-y-auto">
              <div className="flex items-center justify-between text-[10px] uppercase tracking-wider text-amber-300/90 px-0.5">
                <span>Running Tasks ({activeTasks.length})</span>
                {activeTasks.length > 1 && (
                  <button
                    onClick={() => void kaiApi.cancelAllTasks()}
                    className="text-rose-300 hover:text-rose-200 normal-case"
                  >
                    Cancel All
                  </button>
                )}
              </div>
              {activeTasks.map((task) => (
                <div key={task.id} className="p-2 rounded-xl bg-white/[0.04] border border-white/10 text-[11px]">
                  <div className="flex items-center justify-between font-medium text-amber-200 gap-2">
                    <span className="truncate">{task.title}</span>
                    <button
                      onClick={() => void kaiApi.cancelTask(task.id)}
                      className="text-rose-300 hover:text-rose-200 text-[10px] shrink-0"
                    >
                      Stop
                    </button>
                  </div>
                  <div className="mt-1 h-1.5 rounded-full bg-white/10 overflow-hidden">
                    <div className="h-full bg-amber-400 transition-all duration-300" style={{ width: `${task.progress}%` }} />
                  </div>
                  <div className="mt-1 text-slate-400 truncate">{task.current_step}</div>
                </div>
              ))}
            </div>
          )}

          {/* Mini Conversation Feed */}
          <div className="flex-1 overflow-y-auto px-3 py-2.5 space-y-2 min-h-[120px]">
            {messages.length === 0 ? (
              <div className="text-xs text-slate-400 text-center py-6">
                Ask KAI anything, or trigger a Windows workflow below.
              </div>
            ) : (
              messages.map((m) => (
                <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`max-w-[85%] rounded-xl px-2.5 py-1.5 text-xs leading-relaxed whitespace-pre-wrap break-words ${
                      m.role === "user"
                        ? "bg-amber-500/22 text-amber-50 border border-amber-400/25"
                        : "bg-white/[0.06] text-slate-200 border border-white/8"
                    }`}
                  >
                    {m.content || "..."}
                  </div>
                </div>
              ))
            )}
          </div>

          {/* Quick Actions */}
          <div className="px-2.5 pb-1.5 flex items-center gap-1.5 overflow-x-auto">
            <button
              onClick={() => void handleSend("Take a screenshot")}
              className="shrink-0 px-2 py-1 rounded-full bg-white/[0.06] hover:bg-white/12 border border-white/10 text-[10px] text-slate-200"
            >
              Screenshot
            </button>
            <button
              onClick={() => void handleSend("Read what is currently on my screen")}
              className="shrink-0 px-2 py-1 rounded-full bg-white/[0.06] hover:bg-white/12 border border-white/10 text-[10px] text-slate-200"
            >
              Read screen
            </button>
            {topProject && (
              <button
                onClick={() => void handleSend(`Open folder ${topProject.name}`)}
                className="shrink-0 px-2 py-1 rounded-full bg-white/[0.06] hover:bg-white/12 border border-white/10 text-[10px] text-slate-200 flex items-center gap-1"
              >
                <FolderOpen className="w-2.5 h-2.5 text-amber-400" /> {topProject.name}
              </button>
            )}
            <button
              onClick={() => void handleSend("Open Antigravity")}
              className="shrink-0 px-2 py-1 rounded-full bg-white/[0.06] hover:bg-white/12 border border-white/10 text-[10px] text-slate-200 flex items-center gap-1"
            >
              <Sparkles className="w-2.5 h-2.5 text-amber-400" /> Antigravity
            </button>
          </div>

          {/* Mic Permission Prompt Banner */}
          {micPermissionMsg && (
            <div className="mx-3 mt-2 p-2.5 rounded-xl bg-rose-500/15 border border-rose-400/35 text-[11px] text-rose-100 space-y-1.5">
              <div>{micPermissionMsg}</div>
              <div className="flex gap-1.5">
                <button
                  onClick={() => {
                    void openOsPermissionSettings("microphone");
                    setMicPermissionMsg(null);
                  }}
                  className="px-2.5 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold"
                >
                  Open Mic Privacy Settings
                </button>
                <button
                  onClick={() => setMicPermissionMsg(null)}
                  className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-slate-200"
                >
                  Dismiss
                </button>
              </div>
            </div>
          )}

          {/* Input + Real-Time Voice Controls */}
          <div className="p-2.5 border-t border-white/10 bg-black/25 flex items-center gap-1.5">
            <button
              onClick={() => void handleCompanionPttToggle()}
              title={voice?.ptt_active ? "Stop recording & send" : "Click to speak one command"}
              className={`p-2 rounded-xl border text-[11px] transition ${
                voice?.ptt_active
                  ? "bg-amber-500 text-slate-950 border-amber-300 animate-pulse"
                  : "bg-white/[0.06] hover:bg-white/12 text-slate-200 border-white/10"
              }`}
            >
              <Mic className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={() => void handleLiveVoiceToggle()}
              title={voice?.live_voice ? "End real-time voice chat" : "Start instant real-time voice chat"}
              className={`px-2.5 py-2 rounded-xl border text-[11px] font-medium flex items-center gap-1.5 transition ${
                voice?.live_voice
                  ? "bg-emerald-500 text-slate-950 border-emerald-300 animate-pulse"
                  : "bg-white/[0.06] hover:bg-white/12 text-slate-200 border-white/10"
              }`}
            >
              <AudioLines className="w-3.5 h-3.5" />
              <span>{voice?.live_voice ? "Live" : "Talk"}</span>
            </button>
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder="Ask KAI or type a Windows command..."
              className="flex-1 bg-white/[0.06] border border-white/10 rounded-xl px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-400 focus:outline-none focus:border-amber-400/70"
            />
            <button
              onClick={() => void handleSend()}
              className="p-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 transition"
              title="Send"
            >
              <Send className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Right-Click Context Menu */}
      {contextMenuOpen && (
        <div
          ref={menuRef}
          className="pointer-events-auto kai-animate-in mb-2 w-56 rounded-xl bg-[#181920]/96 backdrop-blur-xl border border-white/14 shadow-2xl py-1.5 text-xs text-slate-200 z-50"
        >
          <button
            onClick={() => {
              setContextMenuOpen(false);
              setPanelOpen(true);
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10 flex items-center justify-between"
          >
            <span>Chat with KAI</span>
            <Sparkles className="w-3.5 h-3.5 text-amber-400" />
          </button>
          <button
            onClick={() => {
              setContextMenuOpen(false);
              void handleLiveVoiceToggle();
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10 flex items-center justify-between"
          >
            <span>{voice?.live_voice ? "End live voice chat" : "Start live voice chat"}</span>
            <AudioLines className="w-3.5 h-3.5 text-emerald-400" />
          </button>
          <button
            onClick={() => {
              setContextMenuOpen(false);
              void toggleBackgroundListening();
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10 flex items-center justify-between"
          >
            <span>{voice?.background_listening ? "Pause listening" : "Enable Hey KAI listening"}</span>
            {voice?.background_listening ? <MicOff className="w-3.5 h-3.5 text-slate-400" /> : <Mic className="w-3.5 h-3.5 text-emerald-400" />}
          </button>
          <div className="my-1 border-t border-white/10" />
          <button
            onClick={() => {
              setContextMenuOpen(false);
              void openMainWindow("chat");
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10"
          >
            Open KAI application
          </button>
          <button
            onClick={() => {
              setContextMenuOpen(false);
              void openMainWindow("settings");
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10"
          >
            Settings
          </button>
          <button
            onClick={() => {
              setContextMenuOpen(false);
              void hideCompanionWindow();
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-white/10"
          >
            Hide mascot
          </button>
          <div className="my-1 border-t border-white/10" />
          <button
            onClick={() => void exitApplication()}
            className="w-full text-left px-3 py-1.5 hover:bg-rose-500/20 text-rose-300"
          >
            Exit KAI
          </button>
        </div>
      )}

      {/* Ember Catch Corner Mini-Game Arena */}
      {gameActive && !panelOpen && (
        <div className="pointer-events-none absolute inset-x-3 top-2 bottom-28">
          <div
            ref={gameHudRef}
            onMouseDown={(e) => e.stopPropagation()}
            className="pointer-events-auto inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#0f121a]/92 backdrop-blur-xl border border-amber-400/30 shadow-lg text-[11px]"
          >
            <Flame className="w-3.5 h-3.5 text-amber-400 animate-pulse" />
            <span className="font-semibold text-amber-200 tabular-nums">Score {gameScore}</span>
            <span className="text-slate-400 tabular-nums">Best {bestScore}</span>
            {combo > 1 && <span className="text-cyan-300 font-bold tabular-nums">x{combo}</span>}
            <button
              onClick={() => {
                setGameActive(false);
                setEmbers([]);
              }}
              title="Close Ember Catch"
              className="p-0.5 rounded-full hover:bg-white/10 text-slate-400 hover:text-white"
            >
              <X className="w-3 h-3" />
            </button>
          </div>
          {embers.map((em) => (
            <button
              key={em.id}
              ref={(el) => {
                if (el) emberRefs.current.set(em.id, el);
                else emberRefs.current.delete(em.id);
              }}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={() => catchEmber(em.id, em.cyan)}
              style={{ left: `${em.x}px`, top: `${em.y}px` }}
              title={em.cyan ? "Catch Cyan Ember (+3)" : "Catch Solar Ember (+1)"}
              className={`pointer-events-auto absolute w-7 h-7 rounded-full flex items-center justify-center transition-transform hover:scale-125 active:scale-90 kai-float ${
                em.cyan
                  ? "bg-cyan-400/25 border border-cyan-300/80 shadow-[0_0_16px_rgba(34,211,238,0.8)] text-cyan-200"
                  : "bg-amber-400/25 border border-amber-300/80 shadow-[0_0_16px_rgba(245,158,11,0.85)] text-amber-200"
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
            </button>
          ))}
        </div>
      )}

      {/* Floating Status Bubble + Mascot Anchor Row */}
      <div className="flex flex-col items-end gap-2">
        {(settings?.companion.show_status_bubble ?? true) && Boolean(companion.message) && (
          <div
            ref={showBubble ? bubbleRef : undefined}
            onClick={() => {
              if (showBubble) setPanelOpen(true);
            }}
            className={`max-w-[360px] px-4 py-2.5 rounded-full bg-[#11141d]/92 backdrop-blur-xl border ${
              overdrive ? "border-cyan-400/50 shadow-[0_10px_30px_rgba(34,211,238,0.28)]" : "border-white/12 shadow-[0_10px_30px_rgba(0,0,0,0.48)]"
            } flex items-center gap-2.5 transition-all duration-200 ${
              showBubble
                ? "pointer-events-auto opacity-100 translate-y-0 scale-100 cursor-pointer hover:border-amber-400/45"
                : "pointer-events-none opacity-0 translate-y-2 scale-95"
            }`}
          >
            {bubbleIcon}
            <div className="text-[12.5px] leading-snug text-slate-100">
              <span className="font-semibold text-white">KAI</span>
              {overdrive && <span className="ml-1.5 px-1.5 py-0.2 rounded bg-cyan-400/20 text-cyan-300 text-[9.5px] font-bold">OVERDRIVE</span>}
              <span className="mx-1.5 text-slate-500">•</span>
              <span className="text-slate-200">{companion.message}</span>
            </div>
            {typeof companion.progress === "number" && companion.task_status === "in_progress" && (
              <span className="text-[10px] font-semibold text-amber-300 shrink-0 tabular-nums">{companion.progress}%</span>
            )}
          </div>
        )}

        {/* Interactive Playable Mascot */}
        <div
          ref={mascotRef}
          onMouseEnter={() => setHoverMascot(true)}
          onMouseLeave={() => {
            setHoverMascot(false);
            setPointerNorm(null);
          }}
          onMouseMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            setPointerNorm({
              x: ((e.clientX - r.left) / Math.max(1, r.width)) * 2 - 1,
              y: ((e.clientY - r.top) / Math.max(1, r.height)) * 2 - 1,
            });
          }}
          className="pointer-events-auto relative flex flex-col items-center gap-1"
        >
          {/* Floating Play Dock shown on hover when not open */}
          {hoverMascot && !panelOpen && (
            <div
              onMouseDown={(e) => e.stopPropagation()}
              className="kai-animate-in flex items-center gap-0.5 px-1.5 py-1 rounded-full bg-[#0f121a]/94 backdrop-blur-xl border border-amber-400/30 shadow-xl"
            >
              <button
                onClick={() => triggerPlayReaction("boop")}
                title="Boop KAI (5x for Overdrive!)"
                className="p-1 rounded-full hover:bg-amber-500/25 text-amber-300 transition flex items-center gap-0.5"
              >
                <Heart className="w-3 h-3" />
                {combo > 1 && <span className="text-[9px] font-bold text-amber-200 tabular-nums">x{combo}</span>}
              </button>
              <button
                onClick={() => triggerPlayReaction("dance")}
                title="Dance!"
                className="p-1 rounded-full hover:bg-cyan-500/25 text-cyan-300 transition"
              >
                <Music className="w-3 h-3" />
              </button>
              <button
                onClick={() => {
                  setGameActive((g) => !g);
                  if (!gameActive) {
                    setGameScore(0);
                    setBubbleVisible(true);
                    setCompanion((prev) => ({ ...prev, message: "Ember Catch started! Tap glowing embers!" }));
                  }
                }}
                title="Play Ember Catch mini-game"
                className={`p-1 rounded-full transition ${
                  gameActive ? "bg-amber-500/30 text-amber-200" : "hover:bg-amber-500/25 text-amber-300"
                }`}
              >
                <Gamepad2 className="w-3 h-3" />
              </button>
              <button
                onClick={() => triggerPlayReaction("chai")}
                title="Serve Masala Chai"
                className="p-1 rounded-full hover:bg-amber-500/25 text-orange-300 transition"
              >
                <Coffee className="w-3 h-3" />
              </button>
              <button
                onClick={() => triggerPlayReaction("giggle", pickRandomQuip(FUNNY_JOKES_MULTILINGUAL))}
                title="Multilingual joke"
                className="p-1 rounded-full hover:bg-emerald-500/25 text-emerald-300 transition"
              >
                <Laugh className="w-3 h-3" />
              </button>
              <button
                onClick={() => {
                  setPanelOpen(true);
                  void handleSend("Inspect what is currently visible on my screen and tell me the next helpful step.");
                }}
                title="Instant Screen Eye"
                className="p-1 rounded-full hover:bg-cyan-500/25 text-cyan-300 transition"
              >
                <Eye className="w-3 h-3" />
              </button>
              <button
                onClick={() => activateOverdrive()}
                title="Trigger Solar Overdrive!"
                className="p-1 rounded-full hover:bg-cyan-500/30 text-yellow-300 transition"
              >
                <Zap className="w-3 h-3" />
              </button>
            </div>
          )}

          <div
            onMouseDown={(e) => {
              if (e.shiftKey && e.button === 0) {
                e.stopPropagation();
                activateOverdrive();
                return;
              }
              onMascotMouseDown(e);
            }}
            onDoubleClick={() => {
              if (clickDebounceTimer.current) {
                window.clearTimeout(clickDebounceTimer.current);
                clickDebounceTimer.current = null;
              }
              setPanelOpen(false);
              void openMainWindow("chat");
            }}
            onContextMenu={(e) => {
              e.preventDefault();
              setContextMenuOpen((o) => !o);
            }}
            title="Click to chat · Hover for Play Dock & Ember Game · Shift+Click for Overdrive · Double-click for Studio · Drag to move"
            className="relative cursor-grab active:cursor-grabbing group"
          >
            {/* Visible microphone indicator badge on mascot when active */}
            {voice?.mic_active && (
              <div
                title="Microphone active"
                className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-amber-500 border-2 border-[#16171d] flex items-center justify-center shadow"
              >
                <span className="w-1.5 h-1.5 rounded-full bg-white animate-ping" />
              </div>
            )}
            <KaiMascotCanvas
              state={effectiveMascotState}
              size={mascotSize}
              intensity={settings?.companion.animation_intensity ?? "normal"}
              idleAnimation={settings?.companion.idle_animation ?? true}
              micLevel={micLevel}
              reaction={mascotReaction}
              idleBehavior={idleBehavior}
              overdrive={overdrive}
              combo={combo}
              pointerNorm={pointerNorm}
              className="drop-shadow-[0_10px_24px_rgba(245,158,11,0.32)] transition-transform duration-150 group-hover:scale-105"
            />
          </div>
        </div>
      </div>
    </div>
  );
};
