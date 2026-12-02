import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AudioLines,
  Bot,
  Brain,
  Check,
  Eye,
  EyeOff,
  FileText,
  FolderPlus,
  Image as ImageIcon,
  Layers,
  MessageSquarePlus,
  Mic,
  MicOff,
  OctagonAlert,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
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
} from "lucide-react";
import { KaiMascotCanvas } from "../mascot/KaiMascotCanvas";
import { kaiApi } from "../shared/api";
import {
  applyCompanionPlacement,
  hideCompanionWindow,
  listenTauriEvent,
  showCompanionWindow,
} from "../shared/tauriBridge";
import type {
  AttachmentItem,
  ChatMessage,
  CompanionLiveStatus,
  ConfirmationRequest,
  ConversationItem,
  KaiFullSettings,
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
  const [view, setView] = useState<NavView>("chat");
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
  const [editedPrompts, setEditedPrompts] = useState<Record<string, string>>({});
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [micLevel, setMicLevel] = useState(0);
  const [companion, setCompanion] = useState<CompanionLiveStatus>({
    state: "idle",
    message: "Hi, I'm KAI! I'm here to help you.",
  });

  const [searchQuery, setSearchQuery] = useState("");
  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [addingProject, setAddingProject] = useState(false);
  const [newProjName, setNewProjName] = useState("");
  const [newProjPath, setNewProjPath] = useState("");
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
        setSettings(state.settings);
        setProviderCatalog(state.provider_catalog);
        setConfiguredProviders(state.configured_providers);
        setProjects(state.projects);
        setConversations(state.conversations);
        setTasks(state.tasks);
        setPendingConfirmations(state.pending_confirmations);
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
      } catch {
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
        }
        void kaiApi.listConversations().then(setConversations);
      } else if (t === "chat_stream_delta") {
        const mid = String(ev.message_id || "");
        const content = String(ev.content || "");
        if (ev.conversation_id === activeConvRef.current) {
          setIsStreaming(true);
          setMessages((prev) => prev.map((m) => (m.id === mid ? { ...m, content } : m)));
        }
      } else if (t === "chat_stream_done") {
        const msg = ev.message as ChatMessage;
        setIsStreaming(false);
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
      } else if (t === "confirmation_required") {
        const c = ev.confirmation as ConfirmationRequest;
        setPendingConfirmations((prev) => [...prev.filter((x) => x.id !== c.id), c]);
        if (c.details?.editable_prompt) {
          setEditedPrompts((prev) => ({ ...prev, [c.id]: String(c.details.editable_prompt) }));
        }
      } else if (t === "confirmation_resolved") {
        const id = String(ev.id || "");
        setPendingConfirmations((prev) => prev.filter((x) => x.id !== id));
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
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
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
    setIsStreaming(true);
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
  };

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
    () => tasks.filter((t) => !activeConvId || t.conversation_id === activeConvId || t.status === "in_progress").slice(0, 4),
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
    <div className="w-full h-full flex bg-[#0d0e13] text-slate-100 overflow-hidden">
      {/* Sidebar */}
      {sidebarOpen && (
        <aside className="w-72 shrink-0 h-full bg-[#13151c] border-r border-white/8 flex flex-col">
          {/* Brand + New Chat */}
          <div className="p-3.5 border-b border-white/8 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <KaiMascotCanvas state={companion.state} size={32} intensity="subtle" />
                <div>
                  <div className="text-sm font-bold tracking-wide text-white flex items-center gap-1.5">
                    KAI
                    <span className="px-1.5 py-0.5 text-[9px] rounded bg-amber-500/20 text-amber-300 font-semibold">
                      DESKTOP
                    </span>
                  </div>
                  <div className="text-[10.5px] text-slate-400 truncate max-w-[140px]">{companion.message}</div>
                </div>
              </div>
              <button
                onClick={() => setSidebarOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/8"
                title="Collapse sidebar"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            </div>

            <button
              onClick={() => void handleNewChat(selectedProjectId)}
              className="w-full py-2 px-3 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs flex items-center justify-center gap-2 shadow-sm transition"
            >
              <MessageSquarePlus className="w-4 h-4" /> New Chat
            </button>

            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search chats..."
                className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-black/30 border border-white/10 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60"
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
                onClick={() => setAddingProject((v) => !v)}
                className="p-0.5 rounded hover:bg-white/10 text-slate-300"
                title="Add project"
              >
                <FolderPlus className="w-3.5 h-3.5" />
              </button>
            </div>

            {addingProject && (
              <div className="p-2 mb-2 rounded-lg bg-black/35 border border-white/10 space-y-1.5 text-xs">
                <input
                  value={newProjName}
                  onChange={(e) => setNewProjName(e.target.value)}
                  placeholder="Project name (e.g. Needora)"
                  className="w-full px-2 py-1 rounded bg-white/5 border border-white/10 text-[11px]"
                />
                <input
                  value={newProjPath}
                  onChange={(e) => setNewProjPath(e.target.value)}
                  placeholder="Root path (e.g. D:\projects\Needora)"
                  className="w-full px-2 py-1 rounded bg-white/5 border border-white/10 text-[11px]"
                />
                <div className="flex justify-end gap-1">
                  <button onClick={() => setAddingProject(false)} className="px-2 py-0.5 text-[10px] text-slate-400">
                    Cancel
                  </button>
                  <button
                    onClick={async () => {
                      if (!newProjName.trim() || !newProjPath.trim()) return;
                      const p = await kaiApi.createProject(newProjName.trim(), newProjPath.trim());
                      setProjects((prev) => [p, ...prev]);
                      setNewProjName("");
                      setNewProjPath("");
                      setAddingProject(false);
                    }}
                    className="px-2 py-0.5 rounded bg-amber-500 text-slate-950 font-semibold text-[10px]"
                  >
                    Add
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
              {projects.map((p) => (
                <button
                  key={p.id}
                  onClick={() => setSelectedProjectId(p.id)}
                  title={p.root_path}
                  className={`w-full text-left px-2.5 py-1 rounded-lg text-xs flex items-center justify-between transition ${
                    selectedProjectId === p.id
                      ? "bg-amber-500/18 text-amber-200 border border-amber-400/25"
                      : "text-slate-300 hover:bg-white/5"
                  }`}
                >
                  <span className="truncate">{p.name}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Conversation History */}
          <div className="flex-1 overflow-y-auto px-2.5 py-2 space-y-1">
            <div className="text-[10.5px] font-semibold uppercase tracking-wider text-slate-500 px-1.5 pb-1">
              Conversations
            </div>
            {conversations.map((c) => (
              <div
                key={c.id}
                onClick={() => void selectConversation(c.id)}
                className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs cursor-pointer transition ${
                  c.id === activeConvId && view === "chat"
                    ? "bg-white/10 text-white border border-white/10"
                    : "text-slate-300 hover:bg-white/[0.05]"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{c.title}</div>
                  {c.last_message && <div className="truncate text-[10.5px] text-slate-500 mt-0.5">{c.last_message}</div>}
                </div>
                <button
                  onClick={(e) => void handleDeleteConversation(c.id, e)}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 transition"
                  title="Delete chat"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>

          {/* Bottom Nav */}
          <div className="p-2.5 border-t border-white/8 grid grid-cols-4 gap-1 text-[11px]">
            {[
              { id: "chat" as NavView, label: "Chat", icon: <Sparkles className="w-3.5 h-3.5" /> },
              { id: "memory" as NavView, label: "Memory", icon: <Brain className="w-3.5 h-3.5" /> },
              { id: "tasks" as NavView, label: "Tasks", icon: <Activity className="w-3.5 h-3.5" /> },
              { id: "settings" as NavView, label: "Settings", icon: <Settings className="w-3.5 h-3.5" /> },
            ].map((item) => (
              <button
                key={item.id}
                onClick={() => setView(item.id)}
                className={`py-2 rounded-xl flex flex-col items-center gap-1 transition ${
                  view === item.id
                    ? "bg-amber-500/18 text-amber-300 border border-amber-400/25"
                    : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            ))}
          </div>
        </aside>
      )}

      {/* Main Content Area */}
      <main className="flex-1 h-full flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="h-14 shrink-0 px-4 border-b border-white/8 bg-[#111319]/90 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/8"
                title="Open sidebar"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
            )}

            <div className="min-w-0">
              <div className="text-sm font-semibold text-white truncate">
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
              <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-white/[0.04] border border-white/10 text-xs">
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
                  className="bg-transparent text-amber-300 font-semibold focus:outline-none cursor-pointer"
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
                <span className="text-slate-500">/</span>
                <select
                  value={settings.ai.model}
                  onChange={(e) =>
                    void handleSaveSettings({
                      ...settings,
                      ai: { ...settings.ai, model: e.target.value },
                    })
                  }
                  className="bg-transparent text-slate-200 focus:outline-none max-w-[210px] cursor-pointer"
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
          <div className="flex items-center gap-2">
            {/* Instant Real-Time Duplex Voice Chat Button */}
            <button
              onClick={() =>
                voice?.live_voice ? void kaiApi.stopLiveVoice() : void kaiApi.startLiveVoice()
              }
              title={
                voice?.live_voice
                  ? "End real-time voice conversation"
                  : "Start instant real-time voice conversation (no send button needed)"
              }
              className={`px-3 py-1.5 rounded-xl border text-xs font-medium flex items-center gap-2 transition ${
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
              onClick={() =>
                voice?.background_listening
                  ? void kaiApi.stopBackgroundListening()
                  : void kaiApi.startBackgroundListening()
              }
              title={
                voice?.background_listening
                  ? "Hey KAI wake word is ON — click to pause"
                  : "Enable opt-in Hey KAI wake-word listening"
              }
              className={`px-2.5 py-1.5 rounded-xl border text-xs flex items-center gap-1.5 transition ${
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
                className="px-2.5 py-1.5 rounded-xl bg-amber-500/20 border border-amber-400/35 text-amber-200 text-xs flex items-center gap-1"
                title="Interrupt KAI speech"
              >
                <VolumeX className="w-3.5 h-3.5" /> Stop Voice
              </button>
            )}

            <button
              onClick={() => void kaiApi.toggleMute()}
              className="p-2 rounded-xl bg-white/[0.04] hover:bg-white/10 border border-white/10 text-slate-300"
              title={voice?.tts_muted ? "Unmute KAI TTS" : "Mute KAI TTS"}
            >
              {voice?.tts_muted ? <VolumeX className="w-3.5 h-3.5 text-slate-400" /> : <Volume2 className="w-3.5 h-3.5" />}
            </button>

            <button
              onClick={() => void toggleCompanionVisible()}
              className={`px-2.5 py-1.5 rounded-xl border text-xs flex items-center gap-1.5 ${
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
              className="px-2.5 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-400/30 text-rose-300 text-xs font-medium flex items-center gap-1.5"
              title="Emergency Stop — cancels all tasks, AI generation, and audio"
            >
              <OctagonAlert className="w-3.5 h-3.5" />
              <span className="hidden xl:inline">Stop All</span>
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
          <div className="flex-1 overflow-y-auto p-6 max-w-4xl mx-auto w-full space-y-3">
            <div className="flex items-center justify-between mb-2">
              <div>
                <h2 className="text-lg font-semibold text-white">Task Activity Journal</h2>
                <p className="text-xs text-slate-400">
                  Real-time execution log synchronized with the floating companion bubble.
                </p>
              </div>
            </div>
            {tasks.length === 0 ? (
              <div className="text-center py-12 text-xs text-slate-400 border border-dashed border-white/10 rounded-2xl">
                No multi-step tasks executed yet.
              </div>
            ) : (
              tasks.map((t) => (
                <TaskActivityCard key={t.id} task={t} onCancel={(id) => void kaiApi.cancelTask(id)} />
              ))
            )}
          </div>
        )}

        {view === "chat" && (
          <div className="flex-1 flex flex-col min-h-0">
            {/* Messages Scroll */}
            <div className="flex-1 overflow-y-auto px-4 sm:px-8 py-6">
              <div className="max-w-3xl mx-auto space-y-6">
                {messages.length === 0 ? (
                  <div className="py-10 flex flex-col items-center text-center space-y-5">
                    <KaiMascotCanvas state={companion.state} size={96} intensity="normal" />
                    <div>
                      <h1 className="text-2xl font-bold text-white">Hi, I'm KAI</h1>
                      <p className="text-sm text-slate-400 mt-1 max-w-md">
                        Your connected Windows desktop companion and AI agent. Chat here, click my floating companion anywhere on your desktop, or enable{" "}
                        <span className="text-amber-300 font-medium">Hey KAI</span> voice control.
                      </p>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full max-w-xl text-left">
                      {[
                        "Prepare a complete prompt for Antigravity to build the Needora homepage.",
                        "Inspect my Needora project structure and summarize the stack.",
                        "Take a screenshot and read what is visible on my screen.",
                        "Copy Needora from D drive to C drive.",
                      ].map((suggestion) => (
                        <button
                          key={suggestion}
                          onClick={() => void handleSend(suggestion)}
                          className="p-3.5 rounded-xl bg-white/[0.03] hover:bg-white/[0.07] border border-white/10 hover:border-amber-400/35 text-xs text-slate-200 transition"
                        >
                          {suggestion}
                        </button>
                      ))}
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
                            ? "rounded-2xl rounded-tr-sm px-4 py-3 bg-amber-500/18 border border-amber-400/25 text-slate-50"
                            : "flex-1 min-w-0"
                        }`}
                      >
                        <div className="flex items-center gap-2 text-[10.5px] text-slate-400">
                          <span className="font-semibold text-slate-300">{m.role === "user" ? "You" : "KAI"}</span>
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
                  .filter((t) => t.status === "in_progress")
                  .map((t) => (
                    <TaskActivityCard key={t.id} task={t} onCancel={(id) => void kaiApi.cancelTask(id)} />
                  ))}

                {/* Interactive Confirmation Requests */}
                {pendingConfirmations.map((c) => (
                  <div
                    key={c.id}
                    className="rounded-2xl bg-amber-500/10 border border-amber-400/35 p-4 space-y-3 text-xs shadow-lg"
                  >
                    <div className="flex items-center justify-between">
                      <div className="font-semibold text-sm text-amber-200 flex items-center gap-2">
                        <Bot className="w-4 h-4 text-amber-400" /> {c.title}
                      </div>
                      <span className="text-[10px] uppercase tracking-wider text-amber-300/80">Confirmation Required</span>
                    </div>
                    <p className="text-slate-200 leading-relaxed">{c.description}</p>
                    {Boolean(c.details?.editable_prompt) && (
                      <div className="space-y-1">
                        <div className="text-[11px] text-slate-400">Generated Prompt (editable before KAI places it):</div>
                        <textarea
                          value={editedPrompts[c.id] ?? String(c.details.editable_prompt)}
                          onChange={(e) => setEditedPrompts((prev) => ({ ...prev, [c.id]: e.target.value }))}
                          rows={6}
                          className="w-full rounded-xl bg-black/45 border border-white/15 p-3 font-mono text-xs text-slate-100 focus:outline-none focus:border-amber-400"
                        />
                      </div>
                    )}
                    <div className="flex justify-end gap-2">
                      <button
                        onClick={() => void kaiApi.resolveConfirmation(c.id, false)}
                        className="px-3.5 py-1.5 rounded-xl bg-white/10 hover:bg-white/15 text-slate-200"
                      >
                        Cancel
                      </button>
                      <button
                        onClick={() =>
                          void kaiApi.resolveConfirmation(
                            c.id,
                            true,
                            c.details?.editable_prompt
                              ? { prompt: editedPrompts[c.id] ?? c.details.editable_prompt, auto_submit: false }
                              : {}
                          )
                        }
                        className="px-4 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold flex items-center gap-1.5"
                      >
                        <Check className="w-3.5 h-3.5" /> Approve & Execute
                      </button>
                    </div>
                  </div>
                ))}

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
                className="max-w-3xl mx-auto rounded-2xl bg-[#161821] border border-white/12 focus-within:border-amber-400/55 shadow-xl p-2.5 space-y-2"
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
                  className="w-full resize-none bg-transparent px-2 py-1 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none"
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
                      className="p-2 rounded-xl hover:bg-white/8 text-slate-300 transition"
                      title="Attach files or images"
                    >
                      <Paperclip className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() =>
                        voice?.live_voice ? void kaiApi.stopLiveVoice() : void kaiApi.startLiveVoice()
                      }
                      className={`px-2.5 py-1.5 rounded-xl text-xs flex items-center gap-1.5 transition ${
                        voice?.live_voice
                          ? "bg-emerald-500 text-slate-950 font-semibold animate-pulse"
                          : "hover:bg-white/8 text-slate-300"
                      }`}
                      title="Toggle instant hands-free Real-Time Voice Chat"
                    >
                      <AudioLines className="w-4 h-4" />
                      <span>{voice?.live_voice ? "Live Voice On" : "Live Voice"}</span>
                    </button>
                  </div>

                  <div className="flex items-center gap-2">
                    {isStreaming && activeConvId ? (
                      <button
                        onClick={() => void kaiApi.cancelChat(activeConvId)}
                        className="px-3.5 py-2 rounded-xl bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 text-xs font-medium flex items-center gap-1.5"
                      >
                        <Square className="w-3.5 h-3.5" /> Stop
                      </button>
                    ) : (
                      <button
                        onClick={() => void handleSend()}
                        disabled={!input.trim() && attachments.length === 0}
                        className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-slate-950 font-semibold text-xs flex items-center gap-1.5 transition"
                      >
                        <Send className="w-3.5 h-3.5" /> Send
                      </button>
                    )}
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
