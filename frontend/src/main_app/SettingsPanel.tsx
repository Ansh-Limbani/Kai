import React, { useEffect, useState } from "react";
import { Bot, Cpu, KeyRound, Mic, Monitor, RefreshCw, ShieldCheck, Sparkles, Volume2, Zap } from "lucide-react";
import { KaiMascotCanvas } from "../mascot/KaiMascotCanvas";
import { kaiApi } from "../shared/api";
import { listMonitors, type MonitorInfo } from "../shared/tauriBridge";
import type { AnimationIntensity, KaiFullSettings, MascotState, VoiceStatus } from "../shared/types";

interface SettingsPanelProps {
  settings: KaiFullSettings;
  providerCatalog: Record<string, { base_url: string; models: string[] }>;
  configuredProviders: string[];
  voiceStatus: VoiceStatus | null;
  onSaveSettings: (next: KaiFullSettings) => Promise<void>;
  onSaveApiKey: (provider: string, key: string) => Promise<void>;
}

type SettingsTab = "companion" | "voice" | "ai" | "permissions";

export const SettingsPanel: React.FC<SettingsPanelProps> = ({
  settings,
  providerCatalog,
  configuredProviders,
  voiceStatus,
  onSaveSettings,
  onSaveApiKey,
}) => {
  const initSection = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("section") : null;
  const [tab, setTab] = useState<SettingsTab>(
    initSection === "voice" || initSection === "ai" || initSection === "permissions" ? initSection : "companion"
  );
  const [previewState, setPreviewState] = useState<MascotState>("idle");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [keyStatus, setKeyStatus] = useState("");
  const [voices, setVoices] = useState<{ id: string; label: string; engine: string }[]>([]);
  const [devices, setDevices] = useState<{ index: number; name: string }[]>([]);
  const [monitors, setMonitors] = useState<MonitorInfo[]>([]);
  const [liveModels, setLiveModels] = useState<string[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [testingModel, setTestingModel] = useState(false);
  const [trainingStats, setTrainingStats] = useState<{ total: number; by_language: Record<string, number> } | null>(null);
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [trainingNotice, setTrainingNotice] = useState("");

  useEffect(() => {
    void kaiApi.getVoices().then(setVoices).catch(() => {});
    void kaiApi.getVoiceDevices().then(setDevices).catch(() => {});
    void kaiApi.getTrainingStats().then((s) => setTrainingStats({ total: s.total, by_language: s.by_language })).catch(() => {});
    void listMonitors().then(setMonitors).catch(() => {});
  }, []);

  useEffect(() => {
    let active = true;
    setLoadingModels(true);
    void kaiApi
      .getProviderModels(settings.ai.provider)
      .then((res) => {
        if (active) setLiveModels(res.models);
      })
      .catch(() => {
        if (active) setLiveModels(providerCatalog[settings.ai.provider]?.models ?? []);
      })
      .finally(() => {
        if (active) setLoadingModels(false);
      });
    return () => {
      active = false;
    };
  }, [settings.ai.provider, providerCatalog]);

  const update = (patch: Partial<KaiFullSettings>) => {
    void onSaveSettings({ ...settings, ...patch });
  };

  const snapToMonitorCorner = (mon: MonitorInfo) => {
    const x = Math.round(mon.x + mon.width - 460);
    const y = Math.round(mon.y + mon.height - 260);
    update({
      companion: {
        ...settings.companion,
        position_x: x,
        position_y: y,
        monitor_name: mon.name,
      },
    });
  };

  const modelsForProvider = liveModels.length > 0 ? liveModels : providerCatalog[settings.ai.provider]?.models ?? [];
  const hasSavedKey = configuredProviders.includes(settings.ai.provider.toLowerCase());

  const tabs: Array<{ id: SettingsTab; label: string; icon: React.ReactNode }> = [
    { id: "companion", label: "Companion", icon: <Bot className="w-4 h-4" /> },
    { id: "voice", label: "Voice & Wake Word", icon: <Mic className="w-4 h-4" /> },
    { id: "ai", label: "AI & Models", icon: <Cpu className="w-4 h-4" /> },
    { id: "permissions", label: "Permissions & Safety", icon: <ShieldCheck className="w-4 h-4" /> },
  ];

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">KAI Settings & Personalization</h2>
          <p className="text-xs text-slate-400">Changes apply live to both the main window and floating desktop companion.</p>
        </div>
        <div className="flex items-center gap-1 p-1 rounded-xl bg-white/[0.04] border border-white/10">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                tab === t.id ? "bg-amber-500 text-slate-950 font-semibold" : "text-slate-300 hover:bg-white/5"
              }`}
            >
              {t.icon}
              <span>{t.label}</span>
            </button>
          ))}
        </div>
      </div>

      {tab === "companion" && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {/* Live Mascot Preview Card */}
          <div className="rounded-2xl bg-white/[0.03] border border-white/10 p-4 flex flex-col items-center justify-between space-y-3">
            <div className="text-xs font-medium text-slate-300 self-start">Live Mascot Preview</div>
            <div className="py-4 flex items-center justify-center">
              <KaiMascotCanvas
                state={previewState}
                size={settings.companion.size}
                intensity={settings.companion.animation_intensity}
                idleAnimation={settings.companion.idle_animation}
              />
            </div>
            <div className="flex flex-wrap justify-center gap-1">
              {(["idle", "listening", "thinking", "speaking", "working", "success", "error", "sleeping", "notification", "dragging"] as MascotState[]).map(
                (st) => (
                  <button
                    key={st}
                    onClick={() => setPreviewState(st)}
                    className={`px-2 py-0.5 rounded-md text-[10px] capitalize border ${
                      previewState === st
                        ? "bg-amber-500/20 border-amber-400/50 text-amber-200"
                        : "bg-white/5 border-white/8 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {st}
                  </button>
                )
              )}
            </div>
          </div>

          {/* Companion Toggles */}
          <div className="md:col-span-2 rounded-2xl bg-white/[0.03] border border-white/10 p-5 space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {[
                { key: "enabled", label: "Enable Desktop Companion" },
                { key: "show_status_bubble", label: "Show Floating Status Bubble" },
                { key: "always_on_top", label: "Always-on-Top Overlay" },
                { key: "idle_animation", label: "Idle Breathing Animation" },
                { key: "startup_with_windows", label: "Start KAI with Windows" },
                { key: "startup_minimized", label: "Start Minimized to Companion/Tray" },
                { key: "notifications_enabled", label: "Task & Event Notifications" },
                { key: "notification_sound", label: "Subtle Notification Chime" },
              ].map((item) => {
                const k = item.key as keyof typeof settings.companion;
                const checked = Boolean(settings.companion[k]);
                return (
                  <label
                    key={item.key}
                    className="flex items-center justify-between p-2.5 rounded-xl bg-black/25 border border-white/8 cursor-pointer hover:border-white/20"
                  >
                    <span className="text-slate-200">{item.label}</span>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => update({ companion: { ...settings.companion, [k]: e.target.checked } })}
                      className="accent-amber-500 w-4 h-4"
                    />
                  </label>
                );
              })}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
              <div>
                <div className="flex justify-between text-slate-300 mb-1">
                  <span>Character Size</span>
                  <span className="text-amber-300 font-semibold">{settings.companion.size}px</span>
                </div>
                <input
                  type="range"
                  min={56}
                  max={160}
                  step={4}
                  value={settings.companion.size}
                  onChange={(e) => update({ companion: { ...settings.companion, size: Number(e.target.value) } })}
                  className="w-full accent-amber-500"
                />
              </div>

              <div>
                <label className="block text-slate-300 mb-1">Animation Intensity</label>
                <select
                  value={settings.companion.animation_intensity}
                  onChange={(e) =>
                    update({ companion: { ...settings.companion, animation_intensity: e.target.value as AnimationIntensity } })
                  }
                  className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
                >
                  <option value="off">Off (Minimal CPU)</option>
                  <option value="subtle">Subtle</option>
                  <option value="normal">Normal</option>
                  <option value="lively">Lively</option>
                </select>
              </div>
            </div>

            <div className="pt-2 border-t border-white/10 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-slate-300 flex items-center gap-1.5">
                  <Monitor className="w-3.5 h-3.5 text-amber-400" /> Position & Multi-Monitor Placement
                </span>
                <button
                  onClick={() =>
                    update({ companion: { ...settings.companion, position_x: null, position_y: null, monitor_name: null } })
                  }
                  className="px-2.5 py-1 rounded-lg bg-white/8 hover:bg-white/14 text-slate-200"
                >
                  Reset to Default Corner
                </button>
              </div>
              {monitors.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {monitors.map((m, idx) => (
                    <button
                      key={m.name || idx}
                      onClick={() => snapToMonitorCorner(m)}
                      className="px-3 py-1.5 rounded-lg bg-white/[0.05] hover:bg-amber-500/20 border border-white/10 text-[11px] text-slate-200"
                    >
                      Move to Display {idx + 1} ({m.width}×{m.height}){m.is_primary ? " · Primary" : ""}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === "voice" && (
        <div className="rounded-2xl bg-white/[0.03] border border-white/10 p-5 space-y-5 text-xs">
          <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-400/25 flex items-center justify-between gap-4">
            <div>
              <div className="font-semibold text-amber-200">Opt-In Background Microphone ("Hey KAI")</div>
              <p className="text-slate-300 mt-0.5">
                KAI never silently activates your microphone. Enable this explicitly when you want hands-free wake-word listening.
              </p>
            </div>
            <label className="flex items-center gap-2 shrink-0 cursor-pointer">
              <span className="text-slate-200 font-medium">{voiceStatus?.background_listening ? "Active" : "Off"}</span>
              <input
                type="checkbox"
                checked={settings.voice.background_listening}
                onChange={(e) => update({ voice: { ...settings.voice, background_listening: e.target.checked } })}
                className="accent-amber-500 w-5 h-5"
              />
            </label>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label className="flex items-center justify-between p-3 rounded-xl bg-black/25 border border-white/8 cursor-pointer">
              <span>Require "Hey KAI" Wake Word</span>
              <input
                type="checkbox"
                checked={settings.voice.wake_word_enabled}
                onChange={(e) => update({ voice: { ...settings.voice, wake_word_enabled: e.target.checked } })}
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/25 border border-white/8 cursor-pointer">
              <span>Speak Responses Aloud (TTS)</span>
              <input
                type="checkbox"
                checked={settings.voice.tts_enabled && !settings.voice.tts_muted}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, tts_enabled: e.target.checked, tts_muted: !e.target.checked } })
                }
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/25 border border-white/8 cursor-pointer">
              <span>Auto-Speak Typed Chat Replies</span>
              <input
                type="checkbox"
                checked={settings.voice.speak_text_replies}
                onChange={(e) => update({ voice: { ...settings.voice, speak_text_replies: e.target.checked } })}
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <div>
              <label className="block text-slate-300 mb-1">Voice Engine Speed Profile</label>
              <select
                value={settings.voice.tts_engine}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, tts_engine: e.target.value as "auto" | "edge" | "sapi" } })
                }
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="auto">Auto (Natural Neural Voice)</option>
                <option value="sapi">Instant Offline Windows Voice (Lowest Latency)</option>
                <option value="edge">Microsoft Neural Cloud Voice</option>
              </select>
            </div>

            <div>
              <div className="flex justify-between text-slate-300 mb-1">
                <span>Wake-Word Sensitivity</span>
                <span className="text-amber-300">{Math.round(settings.voice.wake_word_sensitivity * 100)}%</span>
              </div>
              <input
                type="range"
                min={0.1}
                max={1.0}
                step={0.05}
                value={settings.voice.wake_word_sensitivity}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, wake_word_sensitivity: Number(e.target.value) } })
                }
                className="w-full accent-amber-500"
              />
            </div>

            <div>
              <div className="flex justify-between text-slate-300 mb-1">
                <span>Speech Speed</span>
                <span className="text-amber-300">{settings.voice.tts_speed.toFixed(2)}x</span>
              </div>
              <input
                type="range"
                min={0.7}
                max={1.5}
                step={0.05}
                value={settings.voice.tts_speed}
                onChange={(e) => update({ voice: { ...settings.voice, tts_speed: Number(e.target.value) } })}
                className="w-full accent-amber-500"
              />
            </div>

            <div>
              <label className="block text-slate-300 mb-1">TTS Voice</label>
              <select
                value={settings.voice.tts_voice}
                onChange={(e) => update({ voice: { ...settings.voice, tts_voice: e.target.value } })}
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-slate-300 mb-1">Speech Recognition Language</label>
              <select
                value={settings.voice.stt_language ?? "auto"}
                onChange={(e) => update({ voice: { ...settings.voice, stt_language: e.target.value } })}
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="auto">Auto-Detect (English + Gujarati + Hindi — Recommended)</option>
                <option value="gu">Gujarati Focused (gu)</option>
                <option value="hi">Hindi / Hinglish Focused (hi)</option>
                <option value="en">English Only (en)</option>
              </select>
            </div>

            <div>
              <label className="block text-slate-300 mb-1">Microphone Device</label>
              <select
                value={settings.voice.input_device ?? ""}
                onChange={(e) =>
                  update({
                    voice: {
                      ...settings.voice,
                      input_device: e.target.value === "" ? null : Number(e.target.value),
                    },
                  })
                }
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="">System Default Microphone</option>
                {devices.map((d) => (
                  <option key={d.index} value={d.index}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="pt-3 border-t border-white/10 flex flex-wrap items-center justify-between gap-3">
            <div className="text-slate-400 space-y-0.5">
              <div>
                Global Shortcuts: <code className="text-amber-300">Ctrl+Shift+K</code> Open KAI ·{" "}
                <code className="text-amber-300">Ctrl+Shift+Space</code> Push-to-Talk ·{" "}
                <code className="text-rose-300">Ctrl+Shift+X</code> Emergency Stop
              </div>
            </div>
            <button
              onClick={() => void kaiApi.stopSpeaking()}
              className="px-3 py-1.5 rounded-lg bg-white/8 hover:bg-white/14 text-slate-200 flex items-center gap-1.5"
            >
              <Volume2 className="w-3.5 h-3.5 text-amber-400" /> Interrupt Speech
            </button>
          </div>
        </div>
      )}

      {tab === "ai" && (
        <div className="rounded-2xl bg-white/[0.03] border border-white/10 p-5 space-y-4 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-slate-300 mb-1">AI Provider</label>
              <select
                value={settings.ai.provider}
                onChange={(e) => {
                  const p = e.target.value;
                  const firstModel = providerCatalog[p]?.models[0] ?? settings.ai.model;
                  update({ ai: { ...settings.ai, provider: p, model: firstModel } });
                }}
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                {Object.keys(providerCatalog).map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
                <option value="Custom">Custom OpenAI-Compatible</option>
              </select>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-slate-300">Model</label>
                <button
                  onClick={async () => {
                    setLoadingModels(true);
                    try {
                      const res = await kaiApi.getProviderModels(settings.ai.provider);
                      setLiveModels(res.models);
                    } finally {
                      setLoadingModels(false);
                    }
                  }}
                  className="text-[11px] text-amber-300 hover:text-amber-200 flex items-center gap-1"
                >
                  <RefreshCw className={`w-3 h-3 ${loadingModels ? "animate-spin" : ""}`} /> Refresh Models
                </button>
              </div>
              <div className="flex gap-2">
                <select
                  value={modelsForProvider.includes(settings.ai.model) ? settings.ai.model : "__custom__"}
                  onChange={(e) => {
                    if (e.target.value !== "__custom__") {
                      update({ ai: { ...settings.ai, model: e.target.value } });
                    }
                  }}
                  className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
                >
                  {modelsForProvider.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                  {!modelsForProvider.includes(settings.ai.model) && (
                    <option value="__custom__">Custom: {settings.ai.model}</option>
                  )}
                </select>
              </div>
              <input
                value={settings.ai.model}
                onChange={(e) => update({ ai: { ...settings.ai, model: e.target.value } })}
                placeholder="Or enter exact model ID..."
                className="mt-2 w-full px-3 py-1.5 rounded-lg bg-black/30 border border-white/10 text-[11px] text-slate-200"
              />
            </div>
          </div>

          <div className="p-3.5 rounded-xl bg-amber-500/[0.06] border border-amber-400/20 flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.ai.flash_mode ?? true}
                onChange={(e) => update({ ai: { ...settings.ai, flash_mode: e.target.checked } })}
                className="accent-amber-500 w-4 h-4"
              />
              <div>
                <div className="text-slate-100 font-medium flex items-center gap-1.5">
                  <Zap className="w-3.5 h-3.5 text-amber-400" />
                  Flash Parallel Sub-Workers & Auto Tool Pruning
                </div>
                <div className="text-[11px] text-slate-400">
                  Splits multi-task orders across parallel specialist sub-agents on your fastest LPU/Flash tier.
                </div>
              </div>
            </label>
            {configuredProviders.includes("groq") && settings.ai.provider !== "Groq" && (
              <button
                onClick={() =>
                  update({
                    ai: {
                      ...settings.ai,
                      provider: "Groq",
                      model: "openai/gpt-oss-120b",
                      flash_mode: true,
                    },
                  })
                }
                className="px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-amber-200 text-[11px] font-semibold flex items-center gap-1.5"
              >
                <Zap className="w-3 h-3" /> Use Groq Flash (gpt-oss-120b)
              </button>
            )}
          </div>

          <div className="flex items-center justify-between gap-3 pt-1">
            <button
              onClick={async () => {
                setTestingModel(true);
                setTestResult(null);
                try {
                  const res = await kaiApi.testProvider({
                    provider: settings.ai.provider,
                    model: settings.ai.model,
                    api_key: apiKeyInput,
                    custom_base_url: settings.ai.custom_base_url,
                  });
                  setTestResult(
                    res.ok
                      ? { ok: true, text: `Connected (${res.latency_ms}ms): "${res.reply}"` }
                      : { ok: false, text: res.error || "Connection test failed" }
                  );
                } finally {
                  setTestingModel(false);
                }
              }}
              disabled={testingModel}
              className="px-3.5 py-1.5 rounded-xl bg-white/8 hover:bg-white/14 border border-white/12 text-slate-100 flex items-center gap-1.5"
            >
              <Sparkles className="w-3.5 h-3.5 text-amber-400" />
              <span>{testingModel ? "Testing..." : "Test Selected Model"}</span>
            </button>
            {testResult && (
              <span className={`text-[11px] truncate ${testResult.ok ? "text-emerald-400" : "text-rose-400"}`}>
                {testResult.text}
              </span>
            )}
          </div>

          {settings.ai.provider === "Custom" && (
            <div>
              <label className="block text-slate-300 mb-1">Custom OpenAI-Compatible Base URL</label>
              <input
                value={settings.ai.custom_base_url}
                onChange={(e) => update({ ai: { ...settings.ai, custom_base_url: e.target.value } })}
                placeholder="http://127.0.0.1:11434/v1"
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              />
            </div>
          )}

          <div className="p-4 rounded-xl bg-black/30 border border-emerald-400/20 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-medium text-slate-200 flex items-center gap-2">
                  <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                  Cloud-Only Gujarati & Hindi Self-Training Studio
                  <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-[10px]">
                    Zero Local GPU Heat
                  </span>
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  Uses free cloud AI (OpenRouter <code className="text-amber-300">:free</code>, Groq, Gemini, NVIDIA) or ChatGPT Desktop web to teach KAI Gujarati (<span className="text-slate-200">ગુજરાતી</span>) & Hindi (<span className="text-slate-200">हिन्दी</span>) commands, plus exports Google Colab JSONL bundles. Never runs heavy local models on your laptop.
                </div>
              </div>
              {trainingStats && (
                <span className="px-2 py-0.5 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-200 text-[10.5px]">
                  {trainingStats.total} trained examples
                </span>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                disabled={trainingBusy}
                onClick={async () => {
                  setTrainingBusy(true);
                  setTrainingNotice("Asking ChatGPT Desktop (free web) to generate Gujarati/Hindi training data...");
                  try {
                    const res = await kaiApi.generateIndicTraining({ source: "chatgpt_desktop", count: 12 });
                    setTrainingNotice(res.message || res.error || "Done.");
                    const st = await kaiApi.getTrainingStats();
                    setTrainingStats({ total: st.total, by_language: st.by_language });
                  } finally {
                    setTrainingBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-lg bg-emerald-500/18 hover:bg-emerald-500/28 border border-emerald-400/35 text-emerald-200 text-[11px] font-medium transition"
              >
                {trainingBusy ? "Cloud Training..." : "Train via ChatGPT (Free)"}
              </button>
              <button
                disabled={trainingBusy}
                onClick={async () => {
                  setTrainingBusy(true);
                  setTrainingNotice("Generating Gujarati & Hindi pairs via free cloud AI (laptop fans staying frosty)...");
                  try {
                    const res = await kaiApi.generateIndicTraining({ source: "cloud_free", count: 14 });
                    setTrainingNotice(res.message || res.error || "Done.");
                    const st = await kaiApi.getTrainingStats();
                    setTrainingStats({ total: st.total, by_language: st.by_language });
                  } finally {
                    setTrainingBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-400/35 text-cyan-200 text-[11px] font-medium transition"
              >
                Train via Free Cloud AI
              </button>
              <button
                disabled={trainingBusy}
                onClick={async () => {
                  setTrainingBusy(true);
                  setTrainingNotice("Exporting ChatML JSONL + Free Cloud Colab QLoRA notebook script...");
                  try {
                    const res = await kaiApi.exportFinetuneDataset();
                    setTrainingNotice(res.message || res.error || "Exported.");
                  } finally {
                    setTrainingBusy(false);
                  }
                }}
                className="px-3 py-1.5 rounded-lg bg-amber-500/18 hover:bg-amber-500/28 border border-amber-400/35 text-amber-200 text-[11px] transition"
              >
                Export Colab Cloud JSONL
              </button>
            </div>
            {trainingNotice && <div className="text-[11px] text-amber-200/90">{trainingNotice}</div>}
          </div>

          <div className="p-4 rounded-xl bg-black/25 border border-white/8 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="font-medium text-slate-200 flex items-center gap-1.5">
                <KeyRound className="w-3.5 h-3.5 text-amber-400" />
                {settings.ai.provider} API Key (Encrypted with Windows DPAPI)
              </span>
              <span className={`text-[11px] ${hasSavedKey ? "text-emerald-400" : "text-slate-400"}`}>
                {hasSavedKey ? "Saved securely on this device" : "Not configured"}
              </span>
            </div>
            <div className="flex gap-2">
              <input
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder={hasSavedKey ? "Enter new key to replace saved key..." : "Paste API key..."}
                className="flex-1 px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              />
              <button
                onClick={async () => {
                  await onSaveApiKey(settings.ai.provider, apiKeyInput);
                  setApiKeyInput("");
                  setKeyStatus("Encrypted and saved.");
                  window.setTimeout(() => setKeyStatus(""), 2500);
                }}
                className="px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold"
              >
                Save Key
              </button>
            </div>
            {keyStatus && <div className="text-emerald-400 text-[11px]">{keyStatus}</div>}
          </div>
        </div>
      )}

      {tab === "permissions" && (
        <div className="rounded-2xl bg-white/[0.03] border border-white/10 p-5 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-slate-400">
              Control which Windows capabilities KAI can invoke. Catastrophic OS commands remain blocked, and confirmations can be enabled or bypassed.
            </p>
            <button
              onClick={() =>
                update({
                  permissions: {
                    allow_application_launch: true,
                    allow_file_operations: true,
                    allow_browser_open: true,
                    allow_screen_reading: true,
                    allow_ui_automation: true,
                    allow_antigravity_integration: true,
                    allow_shell_commands: true,
                    allow_elevated_operations: true,
                    confirm_destructive_actions: false,
                    confirm_external_actions: false,
                    autonomous_mode: true,
                  },
                })
              }
              className="px-3 py-1.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/40 text-emerald-200 font-semibold"
            >
              Grant Full Autonomous Access
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              { key: "autonomous_mode", label: "Full Autonomous Mode (never ask permission prompts)" },
              { key: "allow_application_launch", label: "Launch & control Windows apps / windows" },
              { key: "allow_file_operations", label: "Search, inspect, copy, move & rename files" },
              { key: "allow_browser_open", label: "Open web URLs in browser" },
              { key: "allow_screen_reading", label: "Capture screenshots & read visible screen UI" },
              { key: "allow_ui_automation", label: "Click UI elements, type, message & scroll" },
              { key: "allow_antigravity_integration", label: "Prepare & send prompts into Antigravity" },
              { key: "allow_shell_commands", label: "Run non-destructive PowerShell commands" },
              { key: "confirm_external_actions", label: "Require confirmation before external UI actions" },
              { key: "confirm_destructive_actions", label: "Require confirmation before file edits / shell runs" },
            ].map((item) => {
              const k = item.key as keyof typeof settings.permissions;
              return (
                <label
                  key={item.key}
                  className="flex items-center justify-between p-3 rounded-xl bg-black/25 border border-white/8 cursor-pointer hover:border-white/20"
                >
                  <span className="text-slate-200">{item.label}</span>
                  <input
                    type="checkbox"
                    checked={Boolean(settings.permissions[k])}
                    onChange={(e) => update({ permissions: { ...settings.permissions, [k]: e.target.checked } })}
                    className="accent-amber-500 w-4 h-4"
                  />
                </label>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
