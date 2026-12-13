import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  AudioLines,
  Bot,
  Brain,
  Code2,
  Check,
  Coffee,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  FolderPlus,
  Heart,
  Image as ImageIcon,
  Laugh,
  Layers,
  MessageSquarePlus,
  MonitorCheck,
  Mic,
  MicOff,
  Music,
  OctagonAlert,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  RefreshCw,
  Search,
  Send,
  Settings,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { KaiMascotCanvas } from "../mascot/KaiMascotCanvas";
import { kaiApi } from "../shared/api";
import {
  FUNNY_JOKES_MULTILINGUAL,
  pickRandomQuip,
  REACTION_RESPONSES,
  WITTY_IDLE_QUIPS,
  type MascotReaction,
} from "../shared/kaiHumor";
import { playKaiSound } from "../shared/kaiSound";
import {
  applyCompanionPlacement,
  getBackendConnection,
  getBackendLogTail,
  hideCompanionWindow,
  isTauriRuntime,
  listenTauriEvent,
  openOsPermissionSettings,
  restartBackend,
  showCompanionWindow,
} from "../shared/tauriBridge";
import type {
  AttachmentItem,
  AudioHealthStatus,
  ChatMessage,
  CompanionLiveStatus,
  ConfirmationRequest,
  ConversationItem,
  KaiFullSettings,
  MascotState,
  MemoryItem,
  ProjectItem,
  TaskItem,
  VoiceStatus,
} from "../shared/types";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { MemoryPanel } from "./MemoryPanel";
import { SettingsPanel } from "./SettingsPanel";
import { TaskActivityCard } from "./TaskActivityCard";

type NavView = "chat" | "memory" | "tasks" | "settings";

const COMPANION_STATE_META: Record<MascotState, { label: string; tone: string; dot: string }> = {
  idle: { label: "Ready", tone: "border-emerald-400/25 bg-emerald-400/10 text-emerald-200", dot: "bg-emerald-300" },
  listening: { label: "Listening", tone: "border-amber-400/30 bg-amber-400/10 text-amber-200", dot: "bg-amber-300 animate-pulse" },
  transcribing: { label: "Transcribing", tone: "border-amber-400/30 bg-amber-400/10 text-amber-200", dot: "bg-amber-300 animate-pulse" },
  thinking: { label: "Thinking", tone: "border-cyan-400/25 bg-cyan-400/10 text-cyan-200", dot: "bg-cyan-300 animate-pulse" },
  understanding: { label: "Understanding", tone: "border-cyan-400/25 bg-cyan-400/10 text-cyan-200", dot: "bg-cyan-300 animate-pulse" },
  planning: { label: "Planning", tone: "border-cyan-400/25 bg-cyan-400/10 text-cyan-200", dot: "bg-cyan-300 animate-pulse" },
  executing: { label: "Executing", tone: "border-amber-400/30 bg-amber-400/10 text-amber-200", dot: "bg-amber-300 animate-pulse" },
  working: { label: "Working", tone: "border-amber-400/30 bg-amber-400/10 text-amber-200", dot: "bg-amber-300 animate-pulse" },
  verifying: { label: "Verifying", tone: "border-cyan-400/25 bg-cyan-400/10 text-cyan-200", dot: "bg-cyan-300 animate-pulse" },
  speaking: { label: "Speaking", tone: "border-violet-400/25 bg-violet-400/10 text-violet-200", dot: "bg-violet-300 animate-pulse" },
  waiting_approval: { label: "Waiting for approval", tone: "border-amber-400/35 bg-amber-400/10 text-amber-200", dot: "bg-amber-300" },
  paused: { label: "Paused", tone: "border-slate-400/25 bg-slate-400/10 text-slate-300", dot: "bg-slate-300" },
  success: { label: "Done", tone: "border-emerald-400/25 bg-emerald-400/10 text-emerald-200", dot: "bg-emerald-300" },
  error: { label: "Needs attention", tone: "border-rose-400/30 bg-rose-400/10 text-rose-200", dot: "bg-rose-300" },
  notification: { label: "Notification", tone: "border-cyan-400/25 bg-cyan-400/10 text-cyan-200", dot: "bg-cyan-300" },
  sleeping: { label: "Sleeping", tone: "border-slate-400/20 bg-slate-400/5 text-slate-400", dot: "bg-slate-500" },
  dragging: { label: "Moving", tone: "border-slate-400/25 bg-slate-400/10 text-slate-300", dot: "bg-slate-300" },
};

const HOME_SUGGESTIONS = [
  {
    title: "Get things done across apps",
    description: "Open Chrome, find the latest AI news, and summarize the top three stories.",
    prompt: "Open Chrome, find the latest AI news, and summarize the top three stories.",
    icon: MonitorCheck,
    tone: "amber",
  },
  {
    title: "Build something with me",
    description: "Write a small Python script, explain it simply, and open it in my editor.",
    prompt: "Write a small Python script that renames files in a folder, explain it simply, and open it in my editor.",
    icon: Code2,
    tone: "cyan",
  },
  {
    title: "Work in my language",
    description: "Ask in Gujarati, Hindi, English, or a mix of all three.",
    prompt: "મને આજે કરવાના ત્રણ કામ ગોઠવીને એક સરળ checklist બનાવો.",
    icon: MessageSquarePlus,
    tone: "emerald",
  },
  {
    title: "Understand my screen",
    description: "Show KAI what is open and get help fixing the next step.",
    prompt: "Inspect what is currently visible on my screen and tell me the next three steps to fix it.",
    icon: Eye,
    tone: "orange",
  },
] as const;

const ImagePreview: React.FC<{ path: string; name: string }> = ({ path, name }) => {
  const [src, setSrc] = useState("");
  useEffect(() => {
    void kaiApi.fileUrl(path).then(setSrc);
  }, [path]);
  if (!src) return null;
  return (
    <a href={src} target="_blank" rel="noreferrer" className="block group">
      <img
        src={src}
        alt={name}
        className="max-h-56 rounded-xl border border-white/15 object-contain bg-black/40 group-hover:border-amber-400/50 transition"
      />
    </a>
  );
};

export const MainApp: React.FC = () => {
  const initialTab = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("tab") : null;
  const [view, setView] = useState<NavView>(
    initialTab === "settings" || initialTab === "tasks" || initialTab === "memory" ? initialTab : "chat"
  );
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [settings, setSettings] = useState<KaiFullSettings | null>(null);
  const [providerCatalog, setProviderCatalog] = useState<Record<string, { base_url: string; models: string[] }>>({});
  const [configuredProviders, setConfiguredProviders] = useState<string[]>([]);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [pendingConfirmations, setPendingConfirmations] = useState<ConfirmationRequest[]>([]);
  const [safetyNotice, setSafetyNotice] = useState<string | null>(null);
  const [editedPrompts, setEditedPrompts] = useState<Record<string, string>>({});
  const [autoSubmitMap, setAutoSubmitMap] = useState<Record<string, boolean>>({});
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [micLevel, setMicLevel] = useState(0);
  const [companion, setCompanion] = useState<CompanionLiveStatus>({
    state: "idle",
    message: "Hi, I'm KAI! I'm here to help you.",
  });
  const [heroReaction, setHeroReaction] = useState<MascotReaction>("none");
  const [heroQuip, setHeroQuip] = useState<string>(() => pickRandomQuip(WITTY_IDLE_QUIPS, 0));
  const [heroPointer, setHeroPointer] = useState<{ x: number; y: number } | null>(null);
  const [heroCombo, setHeroCombo] = useState(0);
  const [heroOverdrive, setHeroOverdrive] = useState(false);
  const heroReactionTimer = useRef<number | null>(null);
  const heroComboTimer = useRef<number | null>(null);
  const heroOverdriveTimer = useRef<number | null>(null);
  const [backendIssue, setBackendIssue] = useState<{
    error: string;
    logPath: string;
    log: string;
  } | null>(null);
  const [backendRetrying, setBackendRetrying] = useState(false);
  const bootstrapFailures = useRef(0);
  const [audioHealth, setAudioHealth] = useState<AudioHealthStatus | null>(null);
  const [permissionPrompt, setPermissionPrompt] = useState<{
    kind: string;
    reason: string;
    health?: AudioHealthStatus | null;
  } | null>(null);
  const [micTesting, setMicTesting] = useState(false);
  const [micTestLevel, setMicTestLevel] = useState<number | null>(null);
  const [uiNotice, setUiNotice] = useState<string | null>(null);

  const showUiNotice = (msg: string) => {
    setUiNotice(msg);
    window.setTimeout(() => {
      setUiNotice((cur) => (cur === msg ? null : cur));
    }, 6500);
  };

  const playWithHero = (reaction: MascotReaction, explicitQuip?: string) => {
    const soundOn = Boolean(settings?.companion.notification_sound ?? true) && !voice?.tts_muted;
    let nextCombo = heroCombo;
    if (reaction === "boop" || reaction === "spark") {
      nextCombo = heroCombo + 1;
      setHeroCombo(nextCombo);
      if (heroComboTimer.current) window.clearTimeout(heroComboTimer.current);
      heroComboTimer.current = window.setTimeout(() => setHeroCombo(0), 3200);
      if (nextCombo > 0 && nextCombo % 5 === 0) {
        reaction = "overdrive";
      }
    }
    if (reaction === "overdrive") {
      setHeroOverdrive(true);
      if (heroOverdriveTimer.current) window.clearTimeout(heroOverdriveTimer.current);
      heroOverdriveTimer.current = window.setTimeout(() => setHeroOverdrive(false), 6000);
    }
    setHeroReaction("none");
    window.requestAnimationFrame(() => setHeroReaction(reaction));
    if (heroReactionTimer.current) window.clearTimeout(heroReactionTimer.current);
    heroReactionTimer.current = window.setTimeout(() => setHeroReaction("none"), 1750);
    if (reaction !== "none") {
      playKaiSound(reaction === "chai" ? "treat" : reaction, soundOn, nextCombo || 1);
    }
    setHeroQuip(
      explicitQuip ??
        (reaction !== "none" ? pickRandomQuip(REACTION_RESPONSES[reaction]) : pickRandomQuip(WITTY_IDLE_QUIPS))
    );
  };

  const [searchQuery, setSearchQuery] = useState("");
  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);
  const [streamingMsgIds, setStreamingMsgIds] = useState<string[]>([]);
  const [taskFilter, setTaskFilter] = useState<"all" | "in_progress" | "completed" | "failed">("all");
  const [taskSearchQuery, setTaskSearchQuery] = useState("");
  const [lastVoiceTranscript, setLastVoiceTranscript] = useState("");
  const [partialVoiceTranscript, setPartialVoiceTranscript] = useState("");
  const [addingProject, setAddingProject] = useState(false);
  const [newProjName, setNewProjName] = useState("");
  const [newProjPath, setNewProjPath] = useState("");
  const [projError, setProjError] = useState("");
  const [pickingFolder, setPickingFolder] = useState(false);
  const [expandedToolIds, setExpandedToolIds] = useState<Record<string, boolean>>({});
  const [liveProviderModels, setLiveProviderModels] = useState<string[]>([]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const activeConvRef = useRef<string | null>(null);
  activeConvRef.current = activeConvId;

  useEffect(() => {
    document.body.classList.add("main-mode");
    return () => document.body.classList.remove("main-mode");
  }, []);

  const loadConversations = async (q = searchQuery, projId = selectedProjectId) => {
    const list = await kaiApi.listConversations(q, projId);
    setConversations(list);
  };

  // Bootstrap & real-time WebSocket sync
  useEffect(() => {
    let mounted = true;
    const bootstrap = async () => {
      try {
        const state = await kaiApi.getState();
        if (!mounted) return;
        bootstrapFailures.current = 0;
        setBackendIssue(null);
        setSettings(state.settings);
        setProviderCatalog(state.provider_catalog);
        setConfiguredProviders(state.configured_providers);
        setProjects(state.projects);
        setConversations(state.conversations);
        setTasks(state.tasks);
        setPendingConfirmations(state.pending_confirmations);
        const initPrompts: Record<string, string> = {};
        const initAuto: Record<string, boolean> = {};
        for (const c of state.pending_confirmations) {
          if (c.details?.editable_prompt) {
            initPrompts[c.id] = String(c.details.editable_prompt);
            initAuto[c.id] = Boolean(c.details?.auto_submit);
          }
        }
        setEditedPrompts(initPrompts);
        setAutoSubmitMap(initAuto);
        setVoice(state.voice);
        setCompanion(state.companion);

        const initConv = state.conversations[0];
        if (initConv) {
          setActiveConvId(initConv.id);
          const msgs = await kaiApi.listMessages(initConv.id);
          if (mounted) setMessages(msgs);
        }
        const mems = await kaiApi.listMemories();
        if (mounted) setMemories(mems);
        void kaiApi
          .getVoiceHealth(false)
          .then((h) => {
            if (mounted) setAudioHealth(h);
          })
          .catch(() => {});
      } catch (err) {
        bootstrapFailures.current += 1;
        if (bootstrapFailures.current === 5 && isTauriRuntime()) {
          void (async () => {
            const conn = await getBackendConnection().catch(() => null);
            const details = await getBackendLogTail(80);
            if (!mounted) return;
            setBackendIssue({
              error:
                conn?.error ||
                (err instanceof Error ? err.message : "The Python backend is not responding."),
              logPath: conn?.log_path || "%APPDATA%\\KAI\\backend.log",
              log: details,
            });
          })();
        }
        window.setTimeout(() => {
          if (mounted) void bootstrap();
        }, 800);
      }
    };
    void bootstrap();

    const unsub = kaiApi.subscribe((ev) => {
      const t = String(ev.type || "");
      if (t === "companion_status") {
        setCompanion({
          state: (ev.state as CompanionLiveStatus["state"]) || "idle",
          message: String(ev.message || ""),
          task_id: ev.task_id as string | undefined,
          task_status: ev.task_status as string | undefined,
          progress: ev.progress as number | undefined,
        });
      } else if (t === "voice_status") {
        setVoice(ev.status as VoiceStatus);
      } else if (t === "voice_transcript") {
        const spokenText = String(ev.text || "").trim();
        setPartialVoiceTranscript("");
        if (spokenText) {
          setLastVoiceTranscript(spokenText);
          window.setTimeout(() => {
            setLastVoiceTranscript((cur) => (cur === spokenText ? "" : cur));
          }, 5000);
        }
      } else if (t === "voice_partial_transcript") {
        // Live in-progress recognition; display only, never executed by the backend.
        setPartialVoiceTranscript(String(ev.text || "").trim());
        window.setTimeout(() => {
          setPartialVoiceTranscript((cur) => (cur === String(ev.text || "").trim() ? "" : cur));
        }, 6000);
      } else if (t === "mic_level") {
        setMicLevel(Number(ev.level || 0));
      } else if (t === "settings_updated") {
        setSettings(ev.settings as KaiFullSettings);
        setConfiguredProviders((ev.configured_providers as string[]) || []);
      } else if (t === "providers_updated") {
        setConfiguredProviders((ev.configured_providers as string[]) || []);
      } else if (t === "projects_updated") {
        setProjects((ev.projects as ProjectItem[]) || []);
      } else if (t === "memories_updated") {
        void kaiApi.listMemories().then(setMemories);
      } else if (t === "conversation_created" || t === "conversation_updated" || t === "conversation_deleted") {
        void kaiApi.listConversations().then(setConversations);
      } else if (t === "message_created") {
        const msg = ev.message as ChatMessage;
        if (msg.conversation_id === activeConvRef.current) {
          setMessages((prev) => (prev.some((x) => x.id === msg.id) ? prev : [...prev, msg]));
          if (msg.role === "assistant" && !msg.content) {
            setStreamingMsgIds((prev) => (prev.includes(msg.id) ? prev : [...prev, msg.id]));
          }
        }
        void kaiApi.listConversations().then(setConversations);
      } else if (t === "chat_stream_delta") {
        const mid = String(ev.message_id || "");
        const content = String(ev.content || "");
        if (ev.conversation_id === activeConvRef.current) {
          setStreamingMsgIds((prev) => (prev.includes(mid) ? prev : [...prev, mid]));
          setMessages((prev) => prev.map((m) => (m.id === mid ? { ...m, content } : m)));
        }
      } else if (t === "chat_stream_done") {
        const msg = ev.message as ChatMessage;
        setStreamingMsgIds((prev) => prev.filter((id) => id !== msg.id));
        if (msg.conversation_id === activeConvRef.current) {
          setMessages((prev) => prev.map((m) => (m.id === msg.id ? msg : m)));
        }
      } else if (t === "task_updated") {
        const task = ev.task as TaskItem;
        setTasks((prev) => {
          const idx = prev.findIndex((x) => x.id === task.id);
          if (idx >= 0) {
            const copy = [...prev];
            copy[idx] = task;
            return copy;
          }
          return [task, ...prev];
        });
      } else if (t === "tasks_cleared") {
        setTasks((prev) => prev.filter((x) => x.status === "in_progress"));
      } else if (t === "task_deleted") {
        const delId = String(ev.task_id || "");
        setTasks((prev) => prev.filter((x) => x.id !== delId));
      } else if (t === "confirmation_required") {
        const c = ev.confirmation as ConfirmationRequest;
        setPendingConfirmations((prev) => [...prev.filter((x) => x.id !== c.id), c]);
        if (c.details?.editable_prompt) {
          setEditedPrompts((prev) => ({ ...prev, [c.id]: String(c.details.editable_prompt) }));
          setAutoSubmitMap((prev) => ({ ...prev, [c.id]: Boolean(c.details?.auto_submit) }));
        }
      } else if (t === "confirmation_resolved") {
        const id = String(ev.id || "");
        setPendingConfirmations((prev) => prev.filter((x) => x.id !== id));
      } else if (t === "confirmation_blocked") {
        setSafetyNotice(String(ev.reason || "KAI blocked a critical operation for safety."));
        window.setTimeout(() => setSafetyNotice(null), 9000);
      } else if (t === "permission_required") {
        const health = (ev.health as AudioHealthStatus | undefined) ?? null;
        if (health) setAudioHealth(health);
        setPermissionPrompt({
          kind: String(ev.kind || "microphone"),
          reason: String(ev.reason || "Microphone permission is required to use voice features."),
          health,
        });
      } else if (t === "voice_error") {
        const msg = String(ev.error || "").trim();
        if (msg) showUiNotice(msg);
      }
    });

    const unlistenNav = listenTauriEvent<string>("kai-navigate-tab", (tab) => {
      if (tab === "settings" || tab === "memory" || tab === "tasks" || tab === "chat") {
        setView(tab);
      }
    });

    return () => {
      mounted = false;
      unsub();
      void unlistenNav.then((fn) => fn());
    };
  }, []);

  useEffect(() => {
    void loadConversations(searchQuery, selectedProjectId);
  }, [searchQuery, selectedProjectId]);

  useEffect(() => {
    if (!settings?.ai.provider) return;
    let active = true;
    void kaiApi
      .getProviderModels(settings.ai.provider)
      .then((res) => {
        if (active) setLiveProviderModels(res.models);
      })
      .catch(() => {
        if (active) setLiveProviderModels(providerCatalog[settings.ai.provider]?.models ?? []);
      });
    return () => {
      active = false;
    };
  }, [settings?.ai.provider, providerCatalog]);

  useEffect(() => {
    if (messages.length > 0 || pendingConfirmations.length > 0) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages.length, pendingConfirmations.length]);

  const selectConversation = async (cid: string) => {
    setActiveConvId(cid);
    setView("chat");
    const msgs = await kaiApi.listMessages(cid);
    setMessages(msgs);
  };

  const handleNewChat = async (projectId: string | null = selectedProjectId) => {
    const conv = await kaiApi.createConversation("New Chat", projectId);
    setConversations((prev) => [conv, ...prev]);
    setActiveConvId(conv.id);
    setMessages([]);
    setView("chat");
  };

  const handleDeleteConversation = async (cid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await kaiApi.deleteConversation(cid);
    const remaining = conversations.filter((c) => c.id !== cid);
    setConversations(remaining);
    if (activeConvId === cid) {
      if (remaining[0]) {
        await selectConversation(remaining[0].id);
      } else {
        await handleNewChat(null);
      }
    }
  };

  const handleUploadFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const uploaded: AttachmentItem[] = [];
    for (const file of Array.from(files)) {
      uploaded.push(await kaiApi.uploadAttachment(file));
    }
    setAttachments((prev) => [...prev, ...uploaded]);
  };

  const handleSend = async (textOverride?: string) => {
    const txt = (textOverride ?? input).trim();
    if (!txt && attachments.length === 0) return;
    try {
      let cid = activeConvId;
      if (!cid) {
        const conv = await kaiApi.createConversation(txt.slice(0, 40) || "New Chat", selectedProjectId);
        cid = conv.id;
        setActiveConvId(cid);
      }
      const atts = [...attachments];
      if (!textOverride) {
        setInput("");
        setAttachments([]);
      }
      const shouldSpeak = Boolean(
        settings?.voice.tts_enabled && !voice?.tts_muted && (settings?.voice.speak_text_replies || voice?.live_voice)
      );
      await kaiApi.sendMessage({
        conversation_id: cid,
        text: txt || "Please inspect the attached files.",
        attachments: atts,
        source: "main",
        speak_reply: shouldSpeak,
      });
    } catch (err) {
      if (!textOverride) setInput(txt);
      showUiNotice(err instanceof Error ? err.message : "Could not send message. Check backend connection.");
    }
  };

  const handleToggleLiveVoice = async () => {
    try {
      const res = voice?.live_voice ? await kaiApi.stopLiveVoice() : await kaiApi.startLiveVoice();
      if (res?.permission_required) {
        if (res.health) setAudioHealth(res.health);
        setPermissionPrompt({
          kind: res.kind || "microphone",
          reason: res.error || "Microphone permission is required for Live Voice.",
          health: res.health ?? audioHealth,
        });
      }
    } catch (err) {
      showUiNotice(err instanceof Error ? err.message : "Could not toggle Live Voice.");
    }
  };

  const handleToggleWakeListening = async () => {
    try {
      const res = voice?.background_listening
        ? await kaiApi.stopBackgroundListening()
        : await kaiApi.startBackgroundListening();
      if (res?.permission_required) {
        if (res.health) setAudioHealth(res.health);
        setPermissionPrompt({
          kind: res.kind || "microphone",
          reason: res.error || "Microphone permission is required for Hey KAI wake listening.",
          health: res.health ?? audioHealth,
        });
      }
    } catch (err) {
      showUiNotice(err instanceof Error ? err.message : "Could not toggle Hey KAI listening.");
    }
  };

  const handleTogglePtt = async () => {
    try {
      if (voice?.ptt_active) {
        await kaiApi.stopPushToTalk();
      } else {
        const res = await kaiApi.startPushToTalk();
        if (res?.permission_required) {
          if (res.health) setAudioHealth(res.health);
          setPermissionPrompt({
            kind: res.kind || "microphone",
            reason: res.error || "Microphone permission is required to record speech.",
            health: res.health ?? audioHealth,
          });
        }
      }
    } catch (err) {
      showUiNotice(err instanceof Error ? err.message : "Could not record voice command.");
    }
  };

  const handleRequestMicAccess = async () => {
    if (typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach((t) => t.stop());
      } catch {
        // WebView2 or OS blocked getUserMedia; open OS privacy settings below
      }
    }
    const fresh = await kaiApi.getVoiceHealth(true).catch(() => null);
    if (fresh) setAudioHealth(fresh);
    if (!fresh || fresh.mic_permission === "denied" || !fresh.mic_available) {
      await openOsPermissionSettings("microphone").catch(() => {});
    }
    setPermissionPrompt((cur) =>
      cur
        ? {
            ...cur,
            reason: fresh?.reason || (fresh?.mic_available ? "Microphone is ready!" : cur.reason),
            health: fresh ?? cur.health,
          }
        : null
    );
  };

  const handleTestMicrophone = async () => {
    setMicTesting(true);
    setMicTestLevel(null);
    try {
      const res = await kaiApi.testMicrophone();
      setAudioHealth(res);
      if (res.ok) {
        setMicTestLevel(res.level ?? 0);
        showUiNotice("Microphone verified and capturing audio.");
      } else if (res.permission_required || !res.mic_available) {
        setPermissionPrompt({
          kind: "microphone",
          reason: res.reason || res.mic_error || "Microphone check failed.",
          health: res,
        });
      }
    } catch (err) {
      showUiNotice(err instanceof Error ? err.message : "Microphone test failed.");
    } finally {
      setMicTesting(false);
    }
  };

  const handleTestSpeaker = async () => {
    playKaiSound("spark", true);
    try {
      await kaiApi.testSpeak({ text: "Hello! KAI speaker output is working cleanly." });
    } catch (err) {
      showUiNotice(err instanceof Error ? err.message : "Speaker test failed.");
    }
  };

  const handleBackendRetry = async () => {
    setBackendRetrying(true);
    try {
      const conn = await restartBackend();
      if (conn.ready === false) {
        const details = await getBackendLogTail(80);
        setBackendIssue({
          error: conn.error || "The backend still did not start.",
          logPath: conn.log_path || "%APPDATA%\\KAI\\backend.log",
          log: details,
        });
        return;
      }
      window.location.reload();
    } catch (err) {
      setBackendIssue((cur) =>
        cur
          ? { ...cur, error: err instanceof Error ? err.message : String(err) }
          : cur
      );
    } finally {
      setBackendRetrying(false);
    }
  };

  const isStreaming = streamingMsgIds.length > 0;
  const activeTaskCount = useMemo(() => tasks.filter((t) => t.status === "in_progress").length, [tasks]);
  const filteredTasks = useMemo(() => {
    const base = taskFilter === "all" ? tasks : tasks.filter((t) => t.status === taskFilter);
    const q = taskSearchQuery.trim().toLowerCase();
    if (!q) return base;
    return base.filter((t) => {
      const hay = [
        t.id,
        t.title,
        t.current_step,
        t.summary,
        t.error,
        ...(t.steps || []).map((s) => `${s.label} ${s.detail}`),
      ]
        .join(" ")
        .toLowerCase();
      return q.split(/\s+/).every((tok) => hay.includes(tok));
    });
  }, [tasks, taskFilter, taskSearchQuery]);

  const handleSaveSettings = async (next: KaiFullSettings) => {
    const res = await kaiApi.updateSettings(next);
    setSettings(res.settings);
    setConfiguredProviders(res.configured_providers);
    await applyCompanionPlacement(
      res.settings.companion.position_x,
      res.settings.companion.position_y,
      res.settings.companion.always_on_top,
      res.settings.companion.enabled
    );
  };

  const activeConversation = conversations.find((c) => c.id === activeConvId) ?? null;
  const conversationTasks = useMemo(
    () => tasks.filter((t) => activeConvId && t.conversation_id === activeConvId),
    [tasks, activeConvId]
  );

  const toggleCompanionVisible = async () => {
    if (!settings) return;
    const nextEnabled = !settings.companion.enabled;
    await handleSaveSettings({
      ...settings,
      companion: { ...settings.companion, enabled: nextEnabled },
    });
    if (nextEnabled) {
      await showCompanionWindow();
    } else {
      await hideCompanionWindow();
    }
  };

  const currentModels = settings
    ? liveProviderModels.length > 0
      ? liveProviderModels
      : providerCatalog[settings.ai.provider]?.models ?? []
    : [];

  return (
    <div className="w-full h-full flex bg-[#090B10] text-slate-100 overflow-hidden">
      {uiNotice && (
        <div className="fixed bottom-5 right-5 z-[85] max-w-sm rounded-xl border border-amber-400/35 bg-[#151823]/95 backdrop-blur-md px-4 py-3 shadow-2xl flex items-start gap-2.5 text-xs text-amber-100">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div className="flex-1 leading-relaxed">{uiNotice}</div>
          <button
            onClick={() => setUiNotice(null)}
            className="text-slate-400 hover:text-white shrink-0"
            title="Dismiss"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {permissionPrompt && (
        <div className="fixed inset-0 z-[82] bg-black/70 backdrop-blur-sm flex items-center justify-center p-6">
          <div className="w-full max-w-lg rounded-2xl border border-amber-400/35 bg-[#141620] shadow-2xl p-5 space-y-4">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-500/15 text-amber-300 flex items-center justify-center shrink-0">
                <Mic className="w-5 h-5" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-semibold text-white">Microphone &amp; Speaker Permission Check</h2>
                <p className="mt-1 text-xs text-slate-300 leading-relaxed">{permissionPrompt.reason}</p>
              </div>
              <button
                onClick={() => setPermissionPrompt(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10"
                title="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
              <div className="p-3 rounded-xl bg-black/35 border border-white/10 space-y-1">
                <div className="font-semibold text-slate-200 flex items-center justify-between">
                  <span>Microphone</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      permissionPrompt.health?.mic_available
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {permissionPrompt.health?.mic_permission === "denied"
                      ? "Blocked in OS"
                      : permissionPrompt.health?.mic_available
                        ? "Ready"
                        : "Not Ready"}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400 truncate">
                  {permissionPrompt.health?.mic_default_device ||
                    permissionPrompt.health?.mic_error ||
                    "System default input"}
                </div>
                {micTestLevel !== null && (
                  <div className="pt-1">
                    <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                      <div
                        className="h-full bg-emerald-400 transition-all"
                        style={{ width: `${Math.min(100, Math.max(8, Math.round(micTestLevel * 100)))}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="p-3 rounded-xl bg-black/35 border border-white/10 space-y-1">
                <div className="font-semibold text-slate-200 flex items-center justify-between">
                  <span>Speaker / Output</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      permissionPrompt.health?.speaker_available
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {permissionPrompt.health?.speaker_available ? "Ready" : "Check Audio"}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400 truncate">
                  {permissionPrompt.health?.speaker_default_device ||
                    permissionPrompt.health?.speaker_error ||
                    "System default output"}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                onClick={() => void handleRequestMicAccess()}
                className="px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5"
              >
                <Mic className="w-3.5 h-3.5" />
                Allow Mic / Open Privacy Settings
              </button>
              <button
                onClick={() => void handleTestMicrophone()}
                disabled={micTesting}
                className="px-3 py-2 rounded-xl bg-white/8 hover:bg-white/14 text-slate-100 text-xs font-medium disabled:opacity-50"
              >
                {micTesting ? "Testing Mic..." : "Test Mic"}
              </button>
              <button
                onClick={() => void handleTestSpeaker()}
                className="px-3 py-2 rounded-xl bg-white/8 hover:bg-white/14 text-slate-100 text-xs font-medium flex items-center gap-1.5"
              >
                <Volume2 className="w-3.5 h-3.5 text-amber-300" />
                Test Speaker
              </button>
              <button
                onClick={() => void openOsPermissionSettings("sound")}
                className="px-3 py-2 rounded-xl bg-white/5 hover:bg-white/10 text-slate-300 text-xs"
              >
                Sound Settings
              </button>
            </div>
          </div>
        </div>
      )}

      {backendIssue && (
        <div className="fixed inset-0 z-[80] bg-black/70 backdrop-blur-sm flex items-center justify-center p-6">
          <div className="w-full max-w-xl rounded-2xl border border-rose-400/30 bg-[#141018] shadow-2xl p-5">
            <div className="flex items-start gap-3">
              <div className="w-9 h-9 rounded-xl bg-rose-500/15 text-rose-300 flex items-center justify-center shrink-0">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-semibold text-white">KAI couldn't start its backend</h2>
                <p className="mt-1 text-xs text-slate-300">{backendIssue.error}</p>
                <p className="mt-2 text-[11px] text-slate-500 break-all">
                  Logs: <span className="text-slate-300">{backendIssue.logPath}</span>
                </p>
              </div>
              <button
                onClick={() => setBackendIssue(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10"
                title="Hide this panel; KAI keeps retrying in the background"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <pre className="mt-3 max-h-52 overflow-auto rounded-xl bg-black/50 border border-white/10 p-3 text-[10.5px] leading-relaxed text-slate-300 whitespace-pre-wrap">
              {backendIssue.log || "No log lines yet."}
            </pre>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                onClick={() => void handleBackendRetry()}
                disabled={backendRetrying}
                className="px-3 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold disabled:opacity-60 flex items-center gap-1.5"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${backendRetrying ? "animate-spin" : ""}`} />
                {backendRetrying ? "Starting..." : "Restart backend"}
              </button>
              <button
                onClick={() =>
                  void navigator.clipboard.writeText(
                    `${backendIssue.error}\n\n${backendIssue.logPath}\n\n${backendIssue.log}`
                  )
                }
                className="px-3 py-2 rounded-lg bg-white/8 hover:bg-white/14 text-slate-200 text-xs font-medium"
              >
                Copy diagnostics
              </button>
              <span className="text-[11px] text-slate-500">
                A self-contained install needs no Python; see README troubleshooting.
              </span>
            </div>
          </div>
        </div>
      )}
      {/* Sidebar */}
      {sidebarOpen && (
        <aside className="w-60 lg:w-72 shrink-0 h-full bg-[#11141d] border-r border-white/8 flex flex-col">
          {/* Brand + New Chat */}
          <div className="p-3.5 border-b border-white/8 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="shrink-0 rounded-xl bg-gradient-to-br from-amber-400/20 to-orange-500/10 p-1 ring-1 ring-amber-300/20">
                  <KaiMascotCanvas state={companion.state} size={32} intensity="subtle" />
                </div>
                <div className="min-w-0">
                  <div className="text-[13px] font-bold tracking-[0.08em] text-white flex items-center gap-1.5">
                    KAI
                    <span className="px-1.5 py-[1px] text-[8.5px] rounded-md bg-amber-400/15 text-amber-300/90 font-semibold tracking-[0.12em] ring-1 ring-amber-400/20">
                      DESKTOP
                    </span>
                  </div>
                  <div className="text-[10.5px] text-slate-500 truncate max-w-[140px] flex items-center gap-1">
                    <span className="h-1 w-1 rounded-full bg-emerald-400/80 shrink-0" />
                    <span className="truncate">{companion.message}</span>
                  </div>
                </div>
              </div>
              <button
                onClick={() => setSidebarOpen(false)}
                className="p-1.5 rounded-lg text-slate-500 hover:text-white hover:bg-white/[0.06] transition-colors"
                title="Collapse sidebar"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            </div>

            <button
              onClick={() => void handleNewChat(selectedProjectId)}
              className="w-full h-9 rounded-xl bg-gradient-to-b from-amber-400 to-amber-500 hover:from-amber-300 hover:to-amber-400 text-slate-950 font-semibold text-xs flex items-center justify-center gap-2 shadow-[0_6px_18px_rgba(245,158,11,0.22)] transition-all"
            >
              <MessageSquarePlus className="w-4 h-4" /> New Chat
            </button>

            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search chats..."
                className="w-full pl-8 pr-3 py-1.5 rounded-xl bg-white/[0.04] border border-white/10 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/50 focus:bg-white/[0.06] transition-colors"
              />
            </div>
          </div>

          {/* Projects Section */}
          <div className="px-3 py-2.5 border-b border-white/8">
            <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5 px-1">
              <span className="flex items-center gap-1">
                <Layers className="w-3 h-3 text-amber-400" /> Projects
              </span>
              <button
                onClick={() => {
                  setProjError("");
                  setAddingProject((v) => !v);
                }}
                className="px-1.5 py-0.5 rounded hover:bg-white/10 text-amber-300 flex items-center gap-1 text-[10px] font-medium normal-case tracking-normal"
                title="Add project folder"
              >
                <FolderPlus className="w-3 h-3" /> Add
              </button>
            </div>

            {addingProject && (
              <div className="p-2 mb-2 rounded-lg bg-black/40 border border-white/12 space-y-1.5 text-xs">
                <div className="flex items-center gap-1">
                  <input
                    value={newProjPath}
                    onChange={(e) => {
                      const val = e.target.value;
                      setNewProjPath(val);
                      setProjError("");
                      if (!newProjName.trim() && val.trim()) {
                        const base = val.trim().replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "";
                        if (base) setNewProjName(base);
                      }
                    }}
                    placeholder="Folder path (e.g. C:\Projects\MyApp)"
                    className="flex-1 min-w-0 px-2 py-1 rounded bg-white/5 border border-white/10 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60"
                  />
                  <button
                    type="button"
                    disabled={pickingFolder}
                    onClick={async () => {
                      setPickingFolder(true);
                      setProjError("");
                      try {
                        const res = await kaiApi.pickFolder();
                        if (res.ok && res.path) {
                          setNewProjPath(res.path);
                          if (!newProjName.trim() && res.name) {
                            setNewProjName(res.name);
                          }
                        } else if (res.error) {
                          setProjError(res.error);
                        }
                      } catch (err) {
                        setProjError(String(err));
                      } finally {
                        setPickingFolder(false);
                      }
                    }}
                    title="Browse for folder"
                    className="px-2 py-1 rounded bg-white/10 hover:bg-white/15 border border-white/10 text-slate-200 text-[10.5px] shrink-0 flex items-center gap-1 disabled:opacity-50"
                  >
                    <FolderOpen className="w-3 h-3 text-amber-300" />
                    {pickingFolder ? "..." : "Browse"}
                  </button>
                </div>
                <input
                  value={newProjName}
                  onChange={(e) => {
                    setNewProjName(e.target.value);
                    setProjError("");
                  }}
                  placeholder="Project name (e.g. MyApp)"
                  className="w-full px-2 py-1 rounded bg-white/5 border border-white/10 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60"
                />
                {projError && <div className="text-[10px] text-rose-300 leading-snug">{projError}</div>}
                <div className="flex justify-end gap-1 pt-0.5">
                  <button
                    onClick={() => {
                      setAddingProject(false);
                      setProjError("");
                    }}
                    className="px-2 py-0.5 text-[10.5px] text-slate-400 hover:text-slate-200"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={async () => {
                      const folder = newProjPath.trim();
                      const derivedName =
                        newProjName.trim() ||
                        folder.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ||
                        "";
                      if (!folder || !derivedName) {
                        setProjError("Choose or enter a folder path.");
                        return;
                      }
                      try {
                        const p = await kaiApi.createProject(derivedName, folder);
                        setProjects((prev) => [p, ...prev.filter((x) => x.id !== p.id)]);
                        setSelectedProjectId(p.id);
                        setNewProjName("");
                        setNewProjPath("");
                        setProjError("");
                        setAddingProject(false);
                      } catch (err) {
                        setProjError(String(err));
                      }
                    }}
                    className="px-2.5 py-0.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-[10.5px]"
                  >
                    Save
                  </button>
                </div>
              </div>
            )}

            <div className="space-y-0.5 max-h-32 overflow-y-auto">
              <button
                onClick={() => setSelectedProjectId(null)}
                className={`w-full text-left px-2.5 py-1 rounded-lg text-xs transition ${
                  selectedProjectId === null ? "bg-white/10 text-white font-medium" : "text-slate-400 hover:bg-white/5"
                }`}
              >
                All Conversations
              </button>
              {projects.length === 0 && !addingProject && (
                <div className="px-2.5 py-1 text-[10.5px] text-slate-500 leading-snug">
                  No projects yet &mdash; click <span className="text-amber-300/90 font-medium">+ Add</span> to attach a folder.
                </div>
              )}
              {projects.map((p) => (
                <div
                  key={p.id}
                  onClick={() => setSelectedProjectId(p.id)}
                  title={p.root_path}
                  className={`group w-full text-left px-2.5 py-1 rounded-lg text-xs flex items-center justify-between gap-1 cursor-pointer transition ${
                    selectedProjectId === p.id
                      ? "bg-amber-500/18 text-amber-200 border border-amber-400/25"
                      : "text-slate-300 hover:bg-white/5"
                  }`}
                >
                  <span className="truncate">{p.name}</span>
                  <button
                    type="button"
                    onClick={async (e) => {
                      e.stopPropagation();
                      await kaiApi.deleteProject(p.id);
                      setProjects((prev) => prev.filter((x) => x.id !== p.id));
                      if (selectedProjectId === p.id) setSelectedProjectId(null);
                    }}
                    title="Remove project from KAI"
                    className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 shrink-0 transition"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Conversation History */}
          <div className="flex-1 overflow-y-auto px-2.5 py-2 space-y-1">
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500 px-1.5 pb-1">
              Conversations
            </div>
            {conversations.length === 0 && (
              <div className="px-2 py-8 text-center text-[11px] text-slate-500 leading-relaxed">
                <MessageSquarePlus className="w-5 h-5 mx-auto mb-2 text-slate-600" />
                No chats yet.
                <br />
                Start a new conversation.
              </div>
            )}
            {conversations.map((c) => (
              <div
                key={c.id}
                onClick={() => void selectConversation(c.id)}
                className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs cursor-pointer border transition-colors ${
                  c.id === activeConvId && view === "chat"
                    ? "bg-amber-400/[0.09] text-white border-amber-300/15"
                    : "text-slate-300 border-transparent hover:bg-white/[0.05]"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{c.title}</div>
                  {c.last_message && <div className="truncate text-[10.5px] text-slate-500 mt-0.5">{c.last_message}</div>}
                </div>
                <button
                  onClick={(e) => void handleDeleteConversation(c.id, e)}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 transition"
                  title="Delete chat"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>

          {/* Bottom Nav */}
          <div className="p-2 border-t border-white/8 grid grid-cols-4 gap-1 text-[10px]">
            {[
              { id: "chat" as NavView, label: "Chat", icon: <Sparkles className="w-3.5 h-3.5" /> },
              { id: "memory" as NavView, label: "Memory", icon: <Brain className="w-3.5 h-3.5" /> },
              { id: "tasks" as NavView, label: "Tasks", icon: <Activity className="w-3.5 h-3.5" /> },
              { id: "settings" as NavView, label: "Settings", icon: <Settings className="w-3.5 h-3.5" /> },
            ].map((item) => (
              <button
                key={item.id}
                onClick={() => setView(item.id)}
                className={`relative h-12 rounded-xl flex flex-col items-center justify-center gap-1 transition-colors ${
                  view === item.id
                    ? "bg-amber-400/12 text-amber-300 ring-1 ring-inset ring-amber-300/20"
                    : "text-slate-400 hover:bg-white/[0.05] hover:text-slate-200"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
                {item.id === "tasks" && activeTaskCount > 0 && (
                  <span className="absolute top-1.5 right-2.5 px-1.5 py-0.2 rounded-full bg-amber-500 text-slate-950 font-bold text-[9px]">
                    {activeTaskCount}
                  </span>
                )}
              </button>
            ))}
          </div>
        </aside>
      )}

      {/* Main Content Area */}
      <main className="flex-1 h-full flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="h-14 shrink-0 px-3 sm:px-4 border-b border-white/8 bg-[#090B10]/80 backdrop-blur-xl flex items-center justify-between gap-2 min-w-0">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/[0.06] shrink-0 transition-colors"
                title="Open sidebar"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
            )}

            <div className="min-w-0 hidden md:block">
              <div className="text-[13px] font-semibold text-white truncate max-w-[160px] lg:max-w-[220px] tracking-tight">
                {view === "chat"
                  ? activeConversation?.title || "New Chat"
                  : view === "memory"
                    ? "Memory Manager"
                    : view === "tasks"
                      ? "Task Activity Journal"
                      : "Settings & Personalization"}
              </div>
            </div>

            {/* Provider + Model Switcher */}
            {settings && (
              <div className="hidden sm:flex items-center gap-1 px-2 py-1 rounded-lg bg-white/[0.04] border border-white/10 hover:border-white/20 text-xs min-w-0 transition-colors">
                <select
                  value={settings.ai.provider}
                  onChange={(e) => {
                    const nextProv = e.target.value;
                    const firstModel = providerCatalog[nextProv]?.models[0] ?? settings.ai.model;
                    void handleSaveSettings({
                      ...settings,
                      ai: { ...settings.ai, provider: nextProv, model: firstModel },
                    });
                  }}
                  className="bg-transparent text-amber-300 font-semibold focus:outline-none cursor-pointer shrink-0"
                  title="Switch AI Provider"
                >
                  {Object.keys(providerCatalog).map((p) => (
                    <option key={p} value={p} className="bg-[#161820] text-slate-100">
                      {p}
                    </option>
                  ))}
                  <option value="Custom" className="bg-[#161820] text-slate-100">
                    Custom
                  </option>
                </select>
                <span className="text-slate-500 shrink-0">/</span>
                <select
                  value={settings.ai.model}
                  onChange={(e) =>
                    void handleSaveSettings({
                      ...settings,
                      ai: { ...settings.ai, model: e.target.value },
                    })
                  }
                  className="bg-transparent text-slate-200 focus:outline-none max-w-[130px] lg:max-w-[185px] truncate cursor-pointer"
                  title="Switch AI Model"
                >
                  {!currentModels.includes(settings.ai.model) && (
                    <option value={settings.ai.model} className="bg-[#161820]">
                      {settings.ai.model}
                    </option>
                  )}
                  {currentModels.map((m) => (
                    <option key={m} value={m} className="bg-[#161820]">
                      {m}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {/* Live Voice, Companion & Safety Controls */}
          <div className="flex items-center gap-1.5 shrink-0">
            {/* Instant Real-Time Duplex Voice Chat Button */}
            <button
              onClick={() => void handleToggleLiveVoice()}
              title={
                voice?.live_voice
                  ? "End real-time voice conversation"
                  : "Start instant real-time voice conversation (no send button needed)"
              }
              className={`h-8 px-2.5 rounded-lg border text-[11.5px] font-medium flex items-center gap-1.5 transition-colors ${
                voice?.live_voice
                  ? "bg-emerald-500/22 border-emerald-400/50 text-emerald-200 shadow-[0_0_16px_rgba(16,185,129,0.2)]"
                  : "bg-amber-500/12 border-amber-400/30 text-amber-200 hover:bg-amber-500/20"
              }`}
            >
              <AudioLines className={`w-3.5 h-3.5 ${voice?.live_voice ? "animate-pulse text-emerald-300" : "text-amber-300"}`} />
              <span>{voice?.live_voice ? "Live Voice On" : "Live Voice"}</span>
              {voice?.live_voice && (
                <span className="w-6 h-1.5 rounded-full bg-black/40 overflow-hidden">
                  <span
                    className="block h-full bg-emerald-400 transition-all duration-75"
                    style={{ width: `${Math.min(100, Math.round(micLevel * 100))}%` }}
                  />
                </span>
              )}
            </button>

            {/* Visible Wake-Word Background Mic State */}
            <button
              onClick={() => void handleToggleWakeListening()}
              title={
                voice?.background_listening
                  ? "Hey KAI wake word is ON — click to pause"
                  : "Enable opt-in Hey KAI wake-word listening"
              }
              className={`h-8 px-2 rounded-lg border text-[11.5px] flex items-center gap-1.5 transition-colors ${
                voice?.background_listening
                  ? "bg-amber-500/20 border-amber-400/40 text-amber-200"
                  : "bg-white/[0.04] border-white/10 text-slate-300 hover:bg-white/8"
              }`}
            >
              {voice?.background_listening ? (
                <>
                  <Mic className="w-3.5 h-3.5 text-amber-400 animate-pulse" />
                  <span className="hidden lg:inline">Hey KAI</span>
                </>
              ) : (
                <>
                  <MicOff className="w-3.5 h-3.5 text-slate-400" />
                  <span className="hidden xl:inline">Wake Off</span>
                </>
              )}
            </button>

            {voice?.is_speaking && (
              <button
                onClick={() => void kaiApi.stopSpeaking()}
                className="h-8 px-2.5 rounded-lg bg-amber-500/20 border border-amber-400/35 text-amber-200 text-[11.5px] flex items-center gap-1 transition-colors hover:bg-amber-500/30"
                title="Interrupt KAI speech"
              >
                <VolumeX className="w-3.5 h-3.5" /> Stop Voice
              </button>
            )}

            <button
              onClick={() => void kaiApi.toggleMute()}
              className="h-8 w-8 rounded-lg bg-white/[0.04] hover:bg-white/10 border border-white/10 text-slate-300 flex items-center justify-center transition-colors"
              title={voice?.tts_muted ? "Unmute KAI TTS" : "Mute KAI TTS"}
            >
              {voice?.tts_muted ? <VolumeX className="w-3.5 h-3.5 text-slate-400" /> : <Volume2 className="w-3.5 h-3.5" />}
            </button>

            <button
              onClick={() => void toggleCompanionVisible()}
              className={`h-8 px-2.5 rounded-lg border text-[11.5px] flex items-center gap-1.5 transition-colors ${
                settings?.companion.enabled
                  ? "bg-white/[0.06] border-white/15 text-slate-100"
                  : "bg-white/[0.02] border-white/8 text-slate-400"
              }`}
              title="Toggle floating desktop companion"
            >
              {settings?.companion.enabled ? <Eye className="w-3.5 h-3.5 text-amber-400" /> : <EyeOff className="w-3.5 h-3.5" />}
              <span className="hidden lg:inline">Companion</span>
            </button>

            <button
              onClick={() => void kaiApi.emergencyStop()}
              className="h-8 px-2.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-400/30 text-rose-300 text-[11.5px] font-medium flex items-center gap-1.5 shrink-0 transition-colors"
              title="Emergency Stop — cancels all tasks, AI generation, and audio"
            >
              <OctagonAlert className="w-3.5 h-3.5" />
              <span className="hidden md:inline">Stop</span>
            </button>
          </div>
        </header>

        {/* Body */}
        {view === "settings" && settings && (
          <div className="flex-1 overflow-y-auto">
            <SettingsPanel
              settings={settings}
              providerCatalog={providerCatalog}
              configuredProviders={configuredProviders}
              voiceStatus={voice}
              onSaveSettings={handleSaveSettings}
              onSaveApiKey={async (provider, key) => {
                const res = await kaiApi.setApiKey(provider, key);
                setConfiguredProviders(res.configured_providers);
              }}
            />
          </div>
        )}

        {view === "memory" && (
          <div className="flex-1 overflow-y-auto">
            <MemoryPanel
              memories={memories}
              projects={projects}
              onCreate={async (key, content, scope, projId) => {
                await kaiApi.createMemory(key, content, scope, projId);
                setMemories(await kaiApi.listMemories());
              }}
              onDelete={async (id) => {
                await kaiApi.deleteMemory(id);
                setMemories(await kaiApi.listMemories());
              }}
            />
          </div>
        )}

        {view === "tasks" && (
          <div className="flex-1 overflow-y-auto p-6 max-w-4xl mx-auto w-full space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
              <div>
                <h2 className="text-lg font-semibold text-white">Task Activity Journal</h2>
                <p className="text-xs text-slate-400">
                  Manage concurrent background tasks, file operations, and reminders synchronized with the floating companion.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {activeTaskCount > 0 && (
                  <button
                    onClick={() => void kaiApi.cancelAllTasks()}
                    className="px-3 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-400/30 text-rose-200 text-xs font-medium"
                  >
                    Cancel All Active ({activeTaskCount})
                  </button>
                )}
                <button
                  onClick={() => void kaiApi.clearCompletedTasks()}
                  className="px-3 py-1.5 rounded-xl bg-white/8 hover:bg-white/14 border border-white/10 text-slate-200 text-xs"
                >
                  Clear Finished
                </button>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs">
                {(
                  [
                    { id: "all", label: `All (${tasks.length})` },
                    { id: "in_progress", label: `Running (${activeTaskCount})` },
                    { id: "completed", label: `Completed (${tasks.filter((t) => t.status === "completed").length})` },
                    { id: "failed", label: `Failed (${tasks.filter((t) => t.status === "failed").length})` },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.id}
                    onClick={() => setTaskFilter(f.id)}
                    className={`px-3 py-1 rounded-lg border transition ${
                      taskFilter === f.id
                        ? "bg-amber-500/20 border-amber-400/40 text-amber-200 font-medium"
                        : "bg-white/[0.03] border-white/10 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
              <div className="relative w-full sm:w-64">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={taskSearchQuery}
                  onChange={(e) => setTaskSearchQuery(e.target.value)}
                  placeholder="Find tasks, workflows, sub-workers..."
                  className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-[#161820] border border-white/10 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/40"
                />
              </div>
            </div>
            {filteredTasks.length === 0 ? (
              <div className="text-center py-12 text-xs text-slate-400 border border-dashed border-white/10 rounded-2xl">
                No tasks match the selected filter.
              </div>
            ) : (
              filteredTasks.map((t) => (
                <TaskActivityCard
                  key={t.id}
                  task={t}
                  onCancel={(id) => void kaiApi.cancelTask(id)}
                  onPause={(id) => {
                    void kaiApi.pauseTask(id).then((res) => {
                      if (res.task) setTasks((prev) => prev.map((x) => (x.id === id ? (res.task as TaskItem) : x)));
                    });
                  }}
                  onResume={(id) => {
                    void kaiApi.resumeTask(id).then((res) => {
                      if (res.task) setTasks((prev) => prev.map((x) => (x.id === id ? (res.task as TaskItem) : x)));
                    });
                  }}
                  onDelete={(id) => {
                    setTasks((prev) => prev.filter((x) => x.id !== id));
                    void kaiApi.deleteTask(id);
                  }}
                />
              ))
            )}
          </div>
        )}

        {view === "chat" && (
          <div className="flex-1 flex flex-col min-h-0">
            {/* Messages Scroll */}
            <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4">
              <div className="max-w-3xl mx-auto space-y-4">
                {messages.length === 0 ? (
                  <div
                    onMouseMove={(e) => {
                      const r = e.currentTarget.getBoundingClientRect();
                      setHeroPointer({
                        x: ((e.clientX - r.left) / Math.max(1, r.width)) * 2 - 1,
                        y: ((e.clientY - r.top) / Math.max(1, r.height)) * 2 - 1,
                      });
                    }}
                    onMouseLeave={() => setHeroPointer(null)}
                    className="py-2 flex flex-col items-center text-center space-y-3 kai-animate-in"
                  >
                    <div className="w-full max-w-2xl rounded-[26px] border border-white/10 bg-[linear-gradient(135deg,rgba(245,158,11,0.10),rgba(17,20,29,0.92)_42%,rgba(34,211,238,0.06))] px-5 py-4 sm:px-7 sm:py-5 shadow-[0_24px_70px_rgba(0,0,0,0.28)]">
                      <div className="flex flex-wrap items-center justify-center gap-2 text-[10px] uppercase tracking-[0.16em] text-slate-400">
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 ${COMPANION_STATE_META[companion.state]?.tone ?? COMPANION_STATE_META.idle.tone}`}
                          title={companion.message || undefined}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${COMPANION_STATE_META[companion.state]?.dot ?? COMPANION_STATE_META.idle.dot}`}
                          />
                          {COMPANION_STATE_META[companion.state]?.label ?? "Ready"}
                        </span>
                        <span className="rounded-full border border-white/10 bg-black/15 px-2.5 py-1">
                          {settings?.ai.provider || "Cloud AI"} {configuredProviders.length > 0 ? "· connected" : "· add a key in Settings"}
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            void kaiApi.getVoiceHealth(true).then((h) => {
                              setAudioHealth(h);
                              setPermissionPrompt({
                                kind: "microphone",
                                reason: h.reason || "Check microphone & speaker permissions below.",
                                health: h,
                              });
                            });
                          }}
                          className={`rounded-full border px-2.5 py-1 transition cursor-pointer ${
                            audioHealth?.needs_attention
                              ? "border-rose-400/40 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25"
                              : "border-white/10 bg-black/15 text-slate-300 hover:border-amber-400/40"
                          }`}
                          title="Check microphone and speaker permissions"
                        >
                          {audioHealth?.needs_attention ? "Audio / Mic Permission Needed" : "Mic & Speaker Check"}
                        </button>
                        {projects.length > 0 && (
                          <span className="rounded-full border border-amber-400/25 bg-amber-400/10 px-2.5 py-1 text-amber-200">
                            {projects.length} project{projects.length === 1 ? "" : "s"} attached
                          </span>
                        )}
                      </div>

                      {/* Interactive Playable Hero Stage */}
                      <div className="relative mt-4 flex flex-col items-center">
                        <div className={`relative rounded-3xl border ${heroOverdrive ? "border-cyan-400/50 shadow-[0_18px_52px_rgba(34,211,238,0.24)]" : "border-white/10 shadow-[0_18px_48px_rgba(0,0,0,0.55)]"} bg-[#11141d]/92 px-7 py-3 backdrop-blur-md transition-all`}>
                        <div className={`pointer-events-none absolute inset-0 rounded-3xl ${heroOverdrive ? "bg-[radial-gradient(circle_at_50%_40%,rgba(34,211,238,0.2),rgba(245,158,11,0.12)_55%,transparent_72%)]" : "bg-[radial-gradient(circle_at_50%_40%,rgba(245,158,11,0.16),transparent_65%)]"}`} />
                        {heroCombo > 1 && (
                          <span className="absolute top-2.5 right-3 px-2 py-0.5 rounded-full bg-amber-500/20 border border-amber-400/35 text-[10px] font-bold text-amber-200 tabular-nums">
                            x{heroCombo}
                          </span>
                        )}
                        <KaiMascotCanvas
                          state={companion.state}
                          size={112}
                          intensity="lively"
                          micLevel={micLevel}
                          reaction={heroReaction}
                          overdrive={heroOverdrive}
                          combo={heroCombo}
                          pointerNorm={heroPointer}
                          interactive
                          onInteract={(kind) => playWithHero(kind)}
                          className="relative z-10 kai-float"
                        />
                        </div>

                      {/* Speech / Quip Pill */}
                      <div className="mt-2 px-3.5 py-1 rounded-full bg-[#151926] border border-amber-400/25 text-[11.5px] text-amber-100 shadow-lg max-w-md transition-all">
                        {heroQuip}
                      </div>

                      {/* Playable Interaction Dock */}
                        <div className="mt-2 flex flex-wrap items-center justify-center gap-1.5">
                        <button
                          onClick={() => playWithHero("boop")}
                          className="px-2.5 py-1 rounded-full bg-white/[0.05] hover:bg-amber-500/20 border border-white/10 hover:border-amber-400/40 text-[11px] text-slate-200 flex items-center gap-1 transition"
                        >
                          <Heart className="w-3 h-3 text-rose-400" /> Boop
                        </button>
                        <button
                          onClick={() => playWithHero("dance")}
                          className="px-2.5 py-1 rounded-full bg-white/[0.05] hover:bg-cyan-500/20 border border-white/10 hover:border-cyan-400/40 text-[11px] text-slate-200 flex items-center gap-1 transition"
                        >
                          <Music className="w-3 h-3 text-cyan-300" /> Dance
                        </button>
                        <button
                          onClick={() => playWithHero("chai")}
                          className="px-2.5 py-1 rounded-full bg-white/[0.05] hover:bg-amber-500/20 border border-white/10 hover:border-amber-400/40 text-[11px] text-slate-200 flex items-center gap-1 transition"
                        >
                          <Coffee className="w-3 h-3 text-amber-300" /> Chai
                        </button>
                        <button
                          onClick={() => playWithHero("giggle", pickRandomQuip(FUNNY_JOKES_MULTILINGUAL))}
                          className="px-2.5 py-1 rounded-full bg-white/[0.05] hover:bg-emerald-500/20 border border-white/10 hover:border-emerald-400/40 text-[11px] text-slate-200 flex items-center gap-1 transition"
                        >
                          <Laugh className="w-3 h-3 text-emerald-300" /> Joke
                        </button>
                        <button
                          onClick={() => playWithHero("overdrive")}
                          className="px-2.5 py-1 rounded-full bg-cyan-500/10 hover:bg-cyan-500/20 border border-cyan-400/30 text-[11px] text-cyan-200 flex items-center gap-1 transition"
                        >
                          <Zap className="w-3 h-3 text-cyan-300" /> Overdrive
                        </button>
                        </div>
                      </div>

                      <div className="mt-4 text-center">
                        <h1 className="text-2xl font-semibold tracking-[-0.03em] text-white sm:text-[28px]">What should we get done?</h1>
                        <p className="mx-auto mt-1.5 max-w-xl text-xs leading-relaxed text-slate-400 sm:text-sm">
                          Ask naturally. KAI can plan multi-step work, operate Windows, and explain what it is doing in{" "}
                          <span className="font-medium text-amber-200">English, ગુજરાતી, or हिन्दी</span>.
                        </p>
                        {settings && configuredProviders.length === 0 && settings.ai.provider !== "Ollama" && (
                          <div className="mt-3 mx-auto max-w-xl rounded-2xl border border-amber-400/30 bg-amber-500/10 px-4 py-2.5 text-left flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="text-amber-100">
                              Local desktop commands work now. Add an AI key (Groq / Gemini / OpenAI / Anthropic) or select Ollama for full AI chat.
                            </span>
                            <button
                              type="button"
                              onClick={() => setView("settings")}
                              className="px-3 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold shrink-0"
                            >
                              Add API Key
                            </button>
                          </div>
                        )}
                      </div>

                      <div className="mt-5 flex items-center gap-3 text-[10px] uppercase tracking-[0.18em] text-slate-500">
                        <span className="h-px flex-1 bg-white/10" />
                        <span>Try a starting point</span>
                        <span className="h-px flex-1 bg-white/10" />
                      </div>

                      <div className="mt-3 grid w-full grid-cols-1 gap-2 text-left sm:grid-cols-2">
                        {HOME_SUGGESTIONS.map((suggestion) => {
                          const Icon = suggestion.icon;
                          const tone =
                            suggestion.tone === "amber"
                              ? "text-amber-300 bg-amber-400/10 border-amber-300/20 group-hover:border-amber-300/50"
                              : suggestion.tone === "cyan"
                                ? "text-cyan-300 bg-cyan-400/10 border-cyan-300/20 group-hover:border-cyan-300/50"
                                : suggestion.tone === "emerald"
                                  ? "text-emerald-300 bg-emerald-400/10 border-emerald-300/20 group-hover:border-emerald-300/50"
                                  : "text-orange-300 bg-orange-500/10 border-orange-400/20 group-hover:border-orange-400/50";
                          return (
                            <button
                              key={suggestion.title}
                              onClick={() => void handleSend(suggestion.prompt)}
                              className={"group flex min-h-[86px] items-start gap-3 rounded-2xl border border-white/10 bg-[#0e1119]/75 p-3 text-left transition hover:-translate-y-0.5 hover:bg-white/[0.07] hover:shadow-[0_10px_28px_rgba(0,0,0,0.22)]"}
                            >
                              <span className={"mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border " + tone}>
                                <Icon className="h-4 w-4" />
                              </span>
                              <span className="min-w-0">
                                <span className="flex items-center gap-1 text-xs font-semibold text-slate-100">
                                  {suggestion.title}
                                  <span className="text-slate-600 transition group-hover:translate-x-0.5 group-hover:text-slate-300">↗</span>
                                </span>
                                <span className="mt-1 block text-[11px] leading-relaxed text-slate-400">{suggestion.description}</span>
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                ) : (
                  messages.map((m) => (
                    <div key={m.id} className={`flex gap-3.5 ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                      {m.role !== "user" && (
                        <div className="shrink-0 mt-1">
                          <KaiMascotCanvas state="idle" size={32} intensity="off" />
                        </div>
                      )}
                      <div
                        className={`max-w-[85%] space-y-2.5 ${
                          m.role === "user"
                            ? "rounded-2xl rounded-br-md px-4 py-3 bg-amber-400/[0.14] border border-amber-300/20 text-slate-50 shadow-sm"
                            : "flex-1 min-w-0"
                        }`}
                      >
                        <div className="flex items-center gap-2 text-[10px] uppercase tracking-[0.12em] text-slate-500">
                          <span className="font-semibold text-slate-400">{m.role === "user" ? "You" : "KAI"}</span>
                          {m.source && m.source !== "main" && (
                            <span className="px-1.5 py-0.5 rounded bg-white/8 text-[9.5px] uppercase">{m.source}</span>
                          )}
                        </div>

                        {/* Attachments */}
                        {m.attachments && m.attachments.length > 0 && (
                          <div className="flex flex-wrap gap-2">
                            {m.attachments.map((att) =>
                              att.kind === "image" ? (
                                <ImagePreview key={att.id} path={att.path} name={att.name} />
                              ) : (
                                <div
                                  key={att.id}
                                  className="px-2.5 py-1.5 rounded-lg bg-white/8 border border-white/10 text-xs flex items-center gap-1.5"
                                >
                                  <FileText className="w-3.5 h-3.5 text-amber-400" />
                                  <span>{att.name}</span>
                                </div>
                              )
                            )}
                          </div>
                        )}

                        {/* Tool Activity Cards */}
                        {m.tool_calls && m.tool_calls.length > 0 && (
                          <div className="space-y-2">
                            {m.tool_calls.map((tc, idx) => {
                              const key = `${m.id}-${idx}`;
                              const open = Boolean(expandedToolIds[key]);
                              const ok = tc.result?.ok !== false;
                              const shotPath =
                                tc.name === "capture_screenshot" && typeof tc.result?.path === "string" ? tc.result.path : null;
                              return (
                                <div
                                  key={key}
                                  className="rounded-xl bg-[#15171f] border border-white/10 overflow-hidden text-xs"
                                >
                                  <button
                                    onClick={() => setExpandedToolIds((p) => ({ ...p, [key]: !p[key] }))}
                                    className="w-full px-3 py-2 flex items-center justify-between hover:bg-white/[0.03]"
                                  >
                                    <div className="flex items-center gap-2">
                                      <Wrench className={`w-3.5 h-3.5 ${ok ? "text-amber-400" : "text-rose-400"}`} />
                                      <span className="font-mono text-[11.5px] text-slate-200">{tc.name}</span>
                                      <span
                                        className={`px-1.5 py-0.5 rounded text-[10px] ${
                                          ok ? "bg-emerald-500/15 text-emerald-300" : "bg-rose-500/15 text-rose-300"
                                        }`}
                                      >
                                        {ok ? "Verified" : "Failed"}
                                      </span>
                                    </div>
                                    <span className="text-[10.5px] text-slate-400">{open ? "Hide details" : "Inspect"}</span>
                                  </button>
                                  {shotPath && (
                                    <div className="px-3 pb-2.5">
                                      <ImagePreview path={shotPath} name="Captured Screenshot" />
                                    </div>
                                  )}
                                  {open && (
                                    <pre className="p-3 border-t border-white/8 bg-black/30 text-[11px] font-mono text-slate-300 overflow-x-auto max-h-56">
                                      {JSON.stringify({ arguments: tc.arguments, result: tc.result }, null, 2)}
                                    </pre>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {m.role === "user" ? (
                          <div className="text-sm whitespace-pre-wrap leading-relaxed">{m.content}</div>
                        ) : (
                          <MarkdownRenderer content={m.content || "_Thinking..._"} />
                        )}
                      </div>
                    </div>
                  ))
                )}

                {/* Active Tasks Linked to Conversation */}
                {conversationTasks
                  .filter((t) => ["in_progress", "verifying", "needs_approval", "paused", "blocked"].includes(t.status))
                  .map((t) => (
                    <TaskActivityCard
                      key={t.id}
                      task={t}
                      onCancel={(id) => void kaiApi.cancelTask(id)}
                      onPause={(id) => {
                        void kaiApi.pauseTask(id).then((res) => {
                          if (res.task) setTasks((prev) => prev.map((x) => (x.id === id ? (res.task as TaskItem) : x)));
                        });
                      }}
                      onResume={(id) => {
                        void kaiApi.resumeTask(id).then((res) => {
                          if (res.task) setTasks((prev) => prev.map((x) => (x.id === id ? (res.task as TaskItem) : x)));
                        });
                      }}
                      onDelete={(id) => {
                        setTasks((prev) => prev.filter((x) => x.id !== id));
                        void kaiApi.deleteTask(id);
                      }}
                    />
                  ))}

                {safetyNotice && (
                  <div className="rounded-2xl border border-rose-400/35 bg-rose-500/10 p-4 text-xs text-rose-100 flex items-start gap-2.5">
                    <span className="mt-0.5 text-rose-300 font-bold">!</span>
                    <div>
                      <div className="font-semibold text-rose-200">Blocked for safety</div>
                      <p className="text-rose-100/90 leading-relaxed mt-0.5">{safetyNotice}</p>
                    </div>
                  </div>
                )}

                {/* Interactive Confirmation Requests */}
                {pendingConfirmations.map((c) => {
                  const isPromptCard = Boolean(c.details?.editable_prompt);
                  const autoSubmit = autoSubmitMap[c.id] ?? Boolean(c.details?.auto_submit);
                  const allowBatchTask = [
                    "click_ui_element",
                    "type_text",
                    "press_hotkey",
                    "mouse_drag",
                    "tile_windows",
                    "control_window",
                    "send_discord_dm",
                    "send_app_message",
                    "run_ui_sequence",
                    "ask_chatgpt",
                  ].includes(c.tool_name);
                  return (
                    <div
                      key={c.id}
                      className="rounded-2xl bg-amber-500/10 border border-amber-400/35 p-4 space-y-3 text-xs shadow-lg"
                    >
                      <div className="flex items-center justify-between">
                        <div className="font-semibold text-sm text-amber-200 flex items-center gap-2">
                          <Bot className="w-4 h-4 text-amber-400" /> {c.title}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] uppercase tracking-wider text-amber-300/80">Confirmation Required</span>
                          {c.risk && (
                            <span
                              className={`px-1.5 py-0.5 rounded-full border text-[9px] font-semibold uppercase tracking-wider ${
                                c.risk === "high"
                                  ? "border-rose-400/40 bg-rose-500/15 text-rose-200"
                                  : c.risk === "medium"
                                    ? "border-amber-400/40 bg-amber-500/15 text-amber-200"
                                    : "border-slate-400/30 bg-slate-500/10 text-slate-300"
                              }`}
                            >
                              {c.risk} risk
                            </span>
                          )}
                        </div>
                      </div>
                      <p className="text-slate-200 leading-relaxed">{c.description}</p>
                      {isPromptCard && (
                        <div className="space-y-2">
                          <div className="text-[11px] text-slate-400">Generated Prompt (editable before KAI places it):</div>
                          <textarea
                            value={editedPrompts[c.id] ?? String(c.details.editable_prompt)}
                            onChange={(e) => setEditedPrompts((prev) => ({ ...prev, [c.id]: e.target.value }))}
                            rows={6}
                            className="w-full rounded-xl bg-black/45 border border-white/15 p-3 font-mono text-xs text-slate-100 focus:outline-none focus:border-amber-400"
                          />
                          <label className="flex items-center gap-2 text-[11px] text-slate-200 cursor-pointer select-none">
                            <input
                              type="checkbox"
                              checked={autoSubmit}
                              onChange={(e) => setAutoSubmitMap((prev) => ({ ...prev, [c.id]: e.target.checked }))}
                              className="accent-amber-500 w-3.5 h-3.5"
                            />
                            <span>Auto-submit in Antigravity (press Enter after pasting)</span>
                          </label>
                        </div>
                      )}
                      <div className="flex flex-wrap justify-end gap-2">
                        <button
                          onClick={() => void kaiApi.resolveConfirmation(c.id, false)}
                          className="px-3.5 py-1.5 rounded-xl bg-white/10 hover:bg-white/15 text-slate-200"
                        >
                          Cancel
                        </button>
                        {allowBatchTask && (
                          <button
                            onClick={() => void kaiApi.resolveConfirmation(c.id, true, {}, "", true)}
                            className="px-3.5 py-1.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/40 text-emerald-200 font-medium"
                            title="Allow this and subsequent UI actions in this task without extra popups"
                          >
                            Allow All in Task
                          </button>
                        )}
                        <button
                          onClick={() =>
                            void kaiApi.resolveConfirmation(
                              c.id,
                              true,
                              isPromptCard
                                ? { prompt: editedPrompts[c.id] ?? c.details.editable_prompt, auto_submit: autoSubmit }
                                : {}
                            )
                          }
                          className="px-4 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold flex items-center gap-1.5"
                        >
                          <Check className="w-3.5 h-3.5" /> {isPromptCard && autoSubmit ? "Approve & Send" : "Approve & Execute"}
                        </button>
                      </div>
                    </div>
                  );
                })}

                <div ref={messagesEndRef} />
              </div>
            </div>

            {/* Live Voice Banner & Composer */}
            <div className="px-4 sm:px-8 pb-5 pt-2 space-y-2">
              {voice?.live_voice && (
                <div className="max-w-3xl mx-auto px-4 py-2.5 rounded-2xl bg-emerald-500/12 border border-emerald-400/30 flex items-center justify-between gap-3 text-xs">
                  <div className="flex items-center gap-3">
                    <AudioLines className="w-4 h-4 text-emerald-300 animate-pulse" />
                    <div>
                      <div className="font-semibold text-emerald-200">
                        {voice.is_speaking
                          ? "KAI is speaking — just talk anytime to interrupt"
                          : "Real-Time Voice Active — speak naturally, no buttons needed"}
                      </div>
                      <div className="text-[11px] text-emerald-300/80">{companion.message}</div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <div className="w-16 h-2 rounded-full bg-black/40 overflow-hidden">
                      <div
                        className="h-full bg-emerald-400 transition-all duration-75"
                        style={{ width: `${Math.min(100, Math.round(micLevel * 100))}%` }}
                      />
                    </div>
                    <button
                      onClick={() => void kaiApi.stopLiveVoice()}
                      className="px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 font-medium"
                    >
                      End Voice
                    </button>
                  </div>
                </div>
              )}
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  void handleUploadFiles(e.dataTransfer.files);
                }}
                className="max-w-3xl mx-auto rounded-2xl bg-[#12141c]/95 border border-white/10 focus-within:border-amber-400/40 focus-within:ring-2 focus-within:ring-amber-400/10 shadow-[0_18px_50px_rgba(0,0,0,0.45)] p-2.5 space-y-2 transition-all"
              >
                {attachments.length > 0 && (
                  <div className="flex flex-wrap gap-2 px-1">
                    {attachments.map((att) => (
                      <div
                        key={att.id}
                        className="px-2.5 py-1 rounded-lg bg-white/8 border border-white/12 text-xs flex items-center gap-1.5"
                      >
                        {att.kind === "image" ? (
                          <ImageIcon className="w-3.5 h-3.5 text-amber-400" />
                        ) : (
                          <FileText className="w-3.5 h-3.5 text-amber-400" />
                        )}
                        <span className="max-w-[160px] truncate">{att.name}</span>
                        <button
                          onClick={() => setAttachments((p) => p.filter((x) => x.id !== att.id))}
                          className="text-slate-400 hover:text-white"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <textarea
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void handleSend();
                    }
                  }}
                  rows={2}
                  placeholder="Message KAI, attach files or screenshots, or ask KAI to operate Windows..."
                  className="w-full resize-none bg-transparent px-2.5 py-1.5 text-[13.5px] leading-relaxed text-slate-100 placeholder:text-slate-500 focus:outline-none"
                />

                <div className="flex items-center justify-between pt-1">
                  <div className="flex items-center gap-1.5">
                    <input
                      ref={fileInputRef}
                      type="file"
                      multiple
                      className="hidden"
                      onChange={(e) => {
                        void handleUploadFiles(e.target.files);
                        e.target.value = "";
                      }}
                    />
                    <button
                      onClick={() => fileInputRef.current?.click()}
                      className="h-9 w-9 rounded-xl hover:bg-white/[0.07] text-slate-400 hover:text-slate-200 flex items-center justify-center transition-colors"
                      title="Attach files or images"
                    >
                      <Paperclip className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => void handleTogglePtt()}
                      className={`h-9 px-2.5 rounded-xl text-[11.5px] flex items-center gap-1.5 transition-colors ${
                        voice?.ptt_active
                          ? "bg-amber-500 text-slate-950 font-semibold animate-pulse"
                          : "hover:bg-white/8 text-slate-300"
                      }`}
                      title="Click to record one voice command, click again to send"
                    >
                      <Mic className="w-4 h-4" />
                      <span>{voice?.ptt_active ? "Stop Rec" : "Speak"}</span>
                    </button>
                    <button
                      onClick={() => void handleToggleLiveVoice()}
                      className={`h-9 px-2.5 rounded-xl text-[11.5px] flex items-center gap-1.5 transition-colors ${
                        voice?.live_voice
                          ? "bg-emerald-500 text-slate-950 font-semibold animate-pulse"
                          : "hover:bg-white/8 text-slate-300"
                      }`}
                      title="Toggle instant hands-free Real-Time Voice Chat"
                    >
                      <AudioLines className="w-4 h-4" />
                      <span>{voice?.live_voice ? "Live Voice On" : "Live Voice"}</span>
                    </button>
                    {partialVoiceTranscript ? (
                      <span className="hidden md:inline-flex items-center gap-1.5 max-w-[220px] truncate text-[11px] text-amber-200 bg-amber-500/10 border border-dashed border-amber-400/40 px-2 py-0.5 rounded-full">
                        <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0" />
                        <span className="truncate">{partialVoiceTranscript}</span>
                      </span>
                    ) : lastVoiceTranscript ? (
                      <span className="hidden md:inline-block max-w-[200px] truncate text-[11px] text-amber-300/90 bg-amber-500/10 border border-amber-400/25 px-2 py-0.5 rounded-full">
                        Heard: "{lastVoiceTranscript}"
                      </span>
                    ) : null}
                  </div>

                  <div className="flex items-center gap-2">
                    {isStreaming && activeConvId && (
                      <button
                        onClick={() => void kaiApi.cancelChat(activeConvId)}
                        className="h-9 px-3 rounded-xl bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 text-[11.5px] font-medium flex items-center gap-1.5 transition-colors"
                        title="Cancel running AI turns in this chat"
                      >
                        <Square className="w-3.5 h-3.5" /> Stop
                      </button>
                    )}
                    <button
                      onClick={() => void handleSend()}
                      disabled={!input.trim() && attachments.length === 0}
                      className="h-9 px-4 rounded-xl bg-gradient-to-b from-amber-400 to-amber-500 hover:from-amber-300 hover:to-amber-400 disabled:from-white/10 disabled:to-white/10 disabled:text-slate-500 disabled:cursor-not-allowed text-slate-950 font-semibold text-[11.5px] flex items-center gap-1.5 shadow-[0_4px_14px_rgba(245,158,11,0.18)] transition-all"
                      title="Send message or launch another concurrent task"
                    >
                      <Send className="w-3.5 h-3.5" /> Send
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
};
