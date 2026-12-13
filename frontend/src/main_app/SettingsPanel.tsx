import React, { useEffect, useState } from "react";
import { Bot, Cpu, KeyRound, Mic, Monitor, RefreshCw, ShieldCheck, Sparkles, Volume2, Zap } from "lucide-react";
import { KaiMascotCanvas } from "../mascot/KaiMascotCanvas";
import { kaiApi } from "../shared/api";
import { playKaiSound } from "../shared/kaiSound";
import { listMonitors, openOsPermissionSettings, type MonitorInfo } from "../shared/tauriBridge";
import type {
  AnimationIntensity,
  AudioHealthStatus,
  GujaratiIntentModelStatus,
  KaiFullSettings,
  MascotState,
  VoiceSettings,
  VoiceStatus,
} from "../shared/types";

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
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [deviceError, setDeviceError] = useState("");
  const [monitors, setMonitors] = useState<MonitorInfo[]>([]);
  const [liveModels, setLiveModels] = useState<string[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [testingModel, setTestingModel] = useState(false);
  const [trainingStats, setTrainingStats] = useState<{
    total: number;
    by_language: Record<string, number>;
    gujarati_intent_model?: GujaratiIntentModelStatus;
  } | null>(null);
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [trainingNotice, setTrainingNotice] = useState("");
  const [teachUtterance, setTeachUtterance] = useState("");
  const [teachTool, setTeachTool] = useState("launch_application");
  const [teachIntent, setTeachIntent] = useState("");
  const [testingGuVoice, setTestingGuVoice] = useState(false);
  const [audioHealth, setAudioHealth] = useState<AudioHealthStatus | null>(null);
  const [audioCheckBusy, setAudioCheckBusy] = useState(false);
  const [audioStatusMsg, setAudioStatusMsg] = useState("");

  const refreshAudioHealth = async (probe = false) => {
    setAudioCheckBusy(true);
    try {
      const h = await kaiApi.getVoiceHealth(probe);
      setAudioHealth(h);
      setAudioStatusMsg(h.reason || (h.ok ? "Microphone & speaker are ready." : "Check audio settings."));
    } catch (err) {
      setAudioStatusMsg(err instanceof Error ? err.message : "Could not check audio permissions.");
    } finally {
      setAudioCheckBusy(false);
    }
  };

  const refreshTrainingStats = async () => {
    try {
      const s = await kaiApi.getTrainingStats();
      setTrainingStats({
        total: s.total,
        by_language: s.by_language,
        gujarati_intent_model: s.gujarati_intent_model,
      });
    } catch {
      // Ignore stats fetch error when backend is warming up
    }
  };

  const runTrainingAction = async (
    pendingMessage: string,
    action: () => Promise<{ message?: string; error?: string; gujarati_intent_model?: GujaratiIntentModelStatus }>,
    fallbackMessage: string,
    refreshStats = true
  ) => {
    setTrainingBusy(true);
    setTrainingNotice(pendingMessage);
    try {
      const res = await action();
      setTrainingNotice(res.message || res.error || fallbackMessage);
      if (res.gujarati_intent_model) {
        setTrainingStats((prev) =>
          prev ? { ...prev, gujarati_intent_model: res.gujarati_intent_model } : prev
        );
      }
      if (refreshStats) {
        await refreshTrainingStats();
      }
    } catch (err) {
      setTrainingNotice(err instanceof Error ? err.message : "Training request failed.");
    } finally {
      setTrainingBusy(false);
    }
  };

  const loadDevices = async () => {
    setDevicesLoading(true);
    setDeviceError("");
    try {
      setDevices(await kaiApi.getVoiceDevices());
    } catch (err) {
      setDeviceError(err instanceof Error ? err.message : "Could not list input devices.");
    } finally {
      setDevicesLoading(false);
    }
  };

  useEffect(() => {
    void kaiApi.getVoices().then(setVoices).catch(() => {});
    void loadDevices();
    void refreshAudioHealth(false);
    void refreshTrainingStats();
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
              className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition-colors ${
                tab === t.id ? "bg-amber-400 text-slate-950 font-semibold shadow-[0_2px_8px_rgba(245,158,11,0.3)]" : "text-slate-300 hover:bg-white/5"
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
          <div className="rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] p-4 flex flex-col items-center justify-between space-y-3">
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
          <div className="md:col-span-2 rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] p-5 space-y-4 text-xs">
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
                    className="flex items-center justify-between p-2.5 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors hover:border-white/20"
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
        <div className="rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] p-5 space-y-5 text-xs">
          <div className="p-3.5 rounded-xl bg-black/30 border border-white/10 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="font-semibold text-slate-100">Microphone &amp; Speaker Permissions</div>
                <div className="text-[11px] text-slate-400">
                  Mic: <span className={audioHealth?.mic_available ? "text-emerald-300" : "text-rose-300"}>
                    {audioHealth?.mic_permission === "denied"
                      ? "Blocked by OS Privacy"
                      : audioHealth?.mic_available
                        ? `Ready (${audioHealth.mic_device_count} device${audioHealth.mic_device_count === 1 ? "" : "s"})`
                        : "Not Ready"}
                  </span>{" "}
                  · Speaker: <span className={audioHealth?.speaker_available ? "text-emerald-300" : "text-rose-300"}>
                    {audioHealth?.speaker_available ? "Ready" : "Not Ready"}
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={async () => {
                    if (typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia) {
                      try {
                        const s = await navigator.mediaDevices.getUserMedia({ audio: true });
                        s.getTracks().forEach((tr) => tr.stop());
                      } catch {
                        // Fall through to OS settings
                      }
                    }
                    await openOsPermissionSettings("microphone");
                    await refreshAudioHealth(true);
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-amber-200 font-medium"
                >
                  Allow Mic / Privacy Settings
                </button>
                <button
                  type="button"
                  disabled={audioCheckBusy}
                  onClick={async () => {
                    setAudioCheckBusy(true);
                    try {
                      const res = await kaiApi.testMicrophone();
                      setAudioHealth(res);
                      setAudioStatusMsg(
                        res.ok
                          ? `Mic test passed (signal ${Math.round((res.level ?? 0) * 100)}%).`
                          : res.reason || "Microphone test failed."
                      );
                    } finally {
                      setAudioCheckBusy(false);
                    }
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-white/8 hover:bg-white/14 text-slate-200 disabled:opacity-50"
                >
                  Test Mic
                </button>
                <button
                  type="button"
                  onClick={() => {
                    playKaiSound("spark", true);
                    void kaiApi.testSpeak({ text: "KAI speaker test is working." });
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-white/8 hover:bg-white/14 text-slate-200"
                >
                  Test Speaker
                </button>
                <button
                  type="button"
                  disabled={audioCheckBusy}
                  onClick={() => void refreshAudioHealth(true)}
                  className="px-2.5 py-1.5 rounded-lg bg-white/5 hover:bg-white/10 text-slate-300 disabled:opacity-50"
                >
                  Re-check
                </button>
              </div>
            </div>
            {audioStatusMsg && <div className="text-[11px] text-amber-200/90">{audioStatusMsg}</div>}
          </div>

          <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-400/25 flex items-center justify-between gap-4">
            <div>
              <div className="font-semibold text-amber-200">Session Wake-Word Microphone ("Hey KAI")</div>
              <p className="text-slate-300 mt-0.5">
                Always starts <strong className="text-white">OFF</strong> by default on launch. Enable here only when you want hands-free "Hey KAI" wake listening.
              </p>
            </div>
            <label className="flex items-center gap-2 shrink-0 cursor-pointer">
              <span className="text-slate-200 font-medium">{voiceStatus?.background_listening ? "Active" : "Off"}</span>
              <input
                type="checkbox"
                checked={Boolean(voiceStatus?.background_listening)}
                onChange={(e) => {
                  if (e.target.checked) {
                    void kaiApi.startBackgroundListening();
                  } else {
                    void kaiApi.stopBackgroundListening();
                  }
                }}
                className="accent-amber-500 w-5 h-5"
              />
            </label>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors">
              <span>Auto-Start "Hey KAI" on Launch (Opt-In)</span>
              <input
                type="checkbox"
                checked={Boolean(settings.voice.auto_start_wake_word)}
                onChange={(e) =>
                  update({
                    voice: {
                      ...settings.voice,
                      auto_start_wake_word: e.target.checked,
                      background_listening: e.target.checked ? settings.voice.background_listening : false,
                    },
                  })
                }
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors">
              <span>Require "Hey KAI" Wake Word</span>
              <input
                type="checkbox"
                checked={settings.voice.wake_word_enabled}
                onChange={(e) => update({ voice: { ...settings.voice, wake_word_enabled: e.target.checked } })}
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors">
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

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors">
              <span>Auto-Speak Typed Chat Replies</span>
              <input
                type="checkbox"
                checked={settings.voice.speak_text_replies}
                onChange={(e) => update({ voice: { ...settings.voice, speak_text_replies: e.target.checked } })}
                className="accent-amber-500 w-4 h-4"
              />
            </label>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors sm:col-span-2">
              <div>
                <div className="text-slate-100 font-medium">AI-Condensed Short Spoken Summaries</div>
                <div className="text-[11px] text-slate-400">
                  When a task finishes or a reply is long, AI condenses it to one short sentence before speaking aloud.
                </div>
              </div>
              <input
                type="checkbox"
                checked={settings.voice.summarize_long_speech ?? true}
                onChange={(e) => update({ voice: { ...settings.voice, summarize_long_speech: e.target.checked } })}
                className="accent-amber-500 w-4 h-4 shrink-0"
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
                <span>End-of-Speech Silence</span>
                <span className="text-amber-300">{settings.voice.silence_tolerance_ms ?? 880} ms</span>
              </div>
              <input
                type="range"
                min={400}
                max={2000}
                step={20}
                value={settings.voice.silence_tolerance_ms ?? 880}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, silence_tolerance_ms: Number(e.target.value) } })
                }
                className="w-full accent-amber-500"
              />
              <p className="text-[10px] text-slate-500 mt-1">
                How long KAI waits through silence before finalizing what you said. Higher = more patience.
              </p>
            </div>

            <div>
              <div className="flex justify-between text-slate-300 mb-1">
                <span>Mid-Sentence Continuation Wait</span>
                <span className="text-amber-300">{settings.voice.continuation_pause_ms ?? 2600} ms</span>
              </div>
              <input
                type="range"
                min={0}
                max={5000}
                step={100}
                value={settings.voice.continuation_pause_ms ?? 2600}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, continuation_pause_ms: Number(e.target.value) } })
                }
                className="w-full accent-amber-500"
              />
              <p className="text-[10px] text-slate-500 mt-1">
                If a sentence sounds unfinished ("...and", "...અને"), KAI waits this long for you to continue instead
                of acting early. 0 disables it.
              </p>
            </div>

            <label className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors sm:col-span-2">
              <div>
                <div className="text-slate-100 font-medium">Live Partial Transcription</div>
                <div className="text-[11px] text-slate-400">
                  Show words while you are still speaking. Partials are display-only and never executed as commands.
                </div>
              </div>
              <input
                type="checkbox"
                checked={settings.voice.partial_transcripts ?? true}
                onChange={(e) => update({ voice: { ...settings.voice, partial_transcripts: e.target.checked } })}
                className="accent-amber-500 w-4 h-4 shrink-0"
              />
            </label>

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
              <label className="block text-slate-300 mb-1">Speech Recognition Engine</label>
              <select
                value={settings.voice.stt_engine}
                onChange={(e) =>
                  update({ voice: { ...settings.voice, stt_engine: e.target.value as VoiceSettings["stt_engine"] } })
                }
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="auto">Auto (Local Whisper if installed, else cloud/keyless)</option>
                <option value="local">Local Whisper — fully offline (requires optional extra)</option>
                <option value="groq">Groq Whisper — cloud key</option>
                <option value="vosk">Vosk — offline model</option>
                <option value="windows">Windows System.Speech — offline</option>
              </select>
              <p className="text-[10px] text-slate-500 mt-1">
                {voiceStatus?.local_stt_available
                  ? "faster-whisper detected — local recognition can run fully offline."
                  : 'Local Whisper needs: pip install -e ".[local-asr]". KAI falls back automatically.'}
              </p>
            </div>

            <div>
              <label className="block text-slate-300 mb-1">Local Whisper Model</label>
              <select
                value={settings.voice.local_stt_model ?? "small"}
                onChange={(e) => update({ voice: { ...settings.voice, local_stt_model: e.target.value } })}
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="tiny">Tiny — fastest, least accurate (~75 MB)</option>
                <option value="base">Base — quick, modest accuracy (~145 MB)</option>
                <option value="small">Small — balanced default (~480 MB)</option>
                <option value="medium">Medium — higher accuracy, slower (~1.5 GB)</option>
                <option value="large-v3">Large v3 — best accuracy, heavy (~3 GB)</option>
              </select>
              <p className="text-[10px] text-slate-500 mt-1">
                Downloaded on first use. Uses GPU float16 when CUDA is available, otherwise CPU int8. Gujarati/Hindi
                quality is best at medium or large-v3.
              </p>
            </div>

            <div>
              <label className="block text-slate-300 mb-1">Speech Recognition Language</label>
              <select
                value={settings.voice.stt_language ?? "auto"}
                onChange={(e) => update({ voice: { ...settings.voice, stt_language: e.target.value } })}
                className="w-full px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
              >
                <option value="auto">Auto-Detect (English + Gujarati + Hindi — Recommended)</option>
                <option value="gu_en">Gujarati + Gujlish Bilingual (gu_en)</option>
                <option value="gu">Gujarati Focused (gu)</option>
                <option value="hi">Hindi / Hinglish Focused (hi)</option>
                <option value="en">English Only (en)</option>
              </select>
            </div>

            <div>
              <label className="block text-slate-300 mb-1">Gujarati Speaking Voice (ગુજરાતી અવાજ)</label>
              <div className="flex gap-2">
                <select
                  value={settings.voice.gujarati_tts_voice ?? "gu-IN-DhwaniNeural"}
                  onChange={(e) => update({ voice: { ...settings.voice, gujarati_tts_voice: e.target.value } })}
                  className="flex-1 px-3 py-2 rounded-lg bg-[#161820] border border-white/10 text-slate-100"
                >
                  <option value="gu-IN-DhwaniNeural">Dhwani (Gujarati Natural Female)</option>
                  <option value="gu-IN-NiranjanNeural">Niranjan (Gujarati Natural Male)</option>
                </select>
                <button
                  type="button"
                  disabled={testingGuVoice}
                  onClick={async () => {
                    setTestingGuVoice(true);
                    try {
                      await kaiApi.testSpeak({
                        text: "નમસ્તે! હું કાય છું, ગુજરાતીમાં તમારું કામ કરવા તૈયાર છું.",
                        voice: settings.voice.gujarati_tts_voice ?? "gu-IN-DhwaniNeural",
                        lang_hint: "gu",
                      });
                    } finally {
                      setTestingGuVoice(false);
                    }
                  }}
                  className="px-3 py-2 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/40 text-amber-200 font-medium shrink-0 flex items-center gap-1"
                >
                  <Volume2 className="w-3.5 h-3.5" />
                  <span>{testingGuVoice ? "Speaking..." : "Test ગુજરાતી"}</span>
                </button>
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="block text-slate-300">Microphone Device</label>
                <button
                  type="button"
                  onClick={() => void loadDevices()}
                  disabled={devicesLoading}
                  className="text-[11px] px-2 py-1 rounded-md bg-white/8 hover:bg-white/14 text-slate-300 disabled:opacity-50 flex items-center gap-1"
                >
                  <RefreshCw className={`w-3 h-3 ${devicesLoading ? "animate-spin" : ""}`} />
                  {devicesLoading ? "Scanning..." : "Refresh"}
                </button>
              </div>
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
                {settings.voice.input_device != null &&
                  !devices.some((d) => d.index === settings.voice.input_device) && (
                    <option value={settings.voice.input_device}>
                      Device {settings.voice.input_device} (saved, not detected right now)
                    </option>
                  )}
                {devices.map((d) => (
                  <option key={d.index} value={d.index}>
                    {d.name}
                  </option>
                ))}
              </select>
              {deviceError ? (
                <div className="mt-1 text-[11px] text-rose-300">
                  {deviceError} — the saved device is kept; reconnect it and press Refresh.
                </div>
              ) : (
                <div className="mt-1 text-[11px] text-slate-500">
                  {devices.length} input {devices.length === 1 ? "device" : "devices"} detected
                </div>
              )}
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
        <div className="rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] p-5 space-y-4 text-xs">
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

          <div className="p-4 rounded-xl bg-[#11141D]/90 border border-white/10 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="space-y-1">
                <div className="font-medium text-slate-100 flex flex-wrap items-center gap-2">
                  <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                  <span>Indic Self-Training Studio (Gujarati & Hindi)</span>
                  <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-[10px]">
                    Zero Local GPU Heat
                  </span>
                </div>
                <div className="text-[11px] text-slate-400">
                  Syncs Gujarati web corpora (GitHub, Wikipedia & lexicon), trains KAI&apos;s instant zero-GPU Gujarati (<span className="text-slate-200">ગુજરાતી</span>) intent classifier, and supports free cloud AI + Google Colab JSONL export.
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {(() => {
                  const model = trainingStats?.gujarati_intent_model;
                  if (model?.loaded) {
                    const rawAcc = model.validation_accuracy ?? 0;
                    const pct = (rawAcc <= 1 ? rawAcc * 100 : rawAcc).toFixed(1);
                    return (
                      <span
                        title={model.model_type || "Gujarati Intent Classifier"}
                        className="px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/35 text-emerald-300 text-[10.5px] font-medium tabular-nums"
                      >
                        Intent Model: {pct}% acc · {model.labels_count ?? 0} intents
                      </span>
                    );
                  }
                  return (
                    <span className="px-2.5 py-0.5 rounded-full bg-[#161820] border border-white/10 text-slate-400 text-[10.5px]">
                      Intent Model: Not trained
                    </span>
                  );
                })()}
                {trainingStats && (
                  <span className="px-2.5 py-0.5 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-200 text-[10.5px] tabular-nums">
                    {trainingStats.total} trained examples
                  </span>
                )}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                disabled={trainingBusy}
                onClick={() =>
                  void runTrainingAction(
                    "Syncing Gujarati web & lexicon corpus and retraining local intent classifier...",
                    () =>
                      kaiApi.trainBrowserCorpus({
                        include_github: true,
                        include_wikipedia: true,
                        include_lexicon: true,
                      }),
                    "Gujarati web + local training complete."
                  )
                }
                className="px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 disabled:opacity-50 disabled:cursor-not-allowed border border-amber-400/45 text-amber-200 text-[11px] font-semibold transition"
              >
                {trainingBusy ? "Training..." : "Train Gujarati (Web + Local)"}
              </button>
              <button
                disabled={trainingBusy}
                onClick={() =>
                  void runTrainingAction(
                    "Training local zero-GPU Gujarati intent classifier from KAI training bank...",
                    () => kaiApi.trainGujaratiLocal(),
                    "Local Gujarati intent classifier trained."
                  )
                }
                className="px-3 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 disabled:opacity-50 disabled:cursor-not-allowed border border-cyan-400/35 text-cyan-200 text-[11px] font-medium transition"
              >
                Train Local Classifier
              </button>
              <button
                disabled={trainingBusy}
                onClick={() =>
                  void runTrainingAction(
                    "Asking ChatGPT Desktop (free web) to generate Gujarati/Hindi training data...",
                    () => kaiApi.generateIndicTraining({ source: "chatgpt_desktop", count: 12 }),
                    "Done."
                  )
                }
                className="px-3 py-1.5 rounded-lg bg-emerald-500/18 hover:bg-emerald-500/28 disabled:opacity-50 disabled:cursor-not-allowed border border-emerald-400/35 text-emerald-200 text-[11px] font-medium transition"
              >
                Train via ChatGPT (Free)
              </button>
              <button
                disabled={trainingBusy}
                onClick={() =>
                  void runTrainingAction(
                    "Generating Gujarati & Hindi pairs via free cloud AI (laptop fans staying frosty)...",
                    () => kaiApi.generateIndicTraining({ source: "cloud_free", count: 14 }),
                    "Done."
                  )
                }
                className="px-3 py-1.5 rounded-lg bg-[#161820] hover:bg-white/10 disabled:opacity-50 disabled:cursor-not-allowed border border-cyan-400/30 text-cyan-200 text-[11px] font-medium transition"
              >
                Train via Free Cloud AI
              </button>
              <button
                disabled={trainingBusy}
                onClick={() =>
                  void runTrainingAction(
                    "Exporting ChatML JSONL + Free Cloud Colab QLoRA notebook script...",
                    () => kaiApi.exportFinetuneDataset(),
                    "Exported.",
                    false
                  )
                }
                className="px-3 py-1.5 rounded-lg bg-[#161820] hover:bg-white/10 disabled:opacity-50 disabled:cursor-not-allowed border border-white/12 text-amber-200 text-[11px] transition"
              >
                Export Colab Cloud JSONL
              </button>
            </div>
            {trainingNotice && <div className="text-[11px] text-amber-200/90">{trainingNotice}</div>}

            <div className="pt-2.5 border-t border-white/8 space-y-2">
              <div className="text-[11px] font-medium text-slate-300">
                Teach Custom Gujarati / Gujlish Voice Phrase
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <input
                  value={teachUtterance}
                  onChange={(e) => setTeachUtterance(e.target.value)}
                  placeholder="e.g. બ્રાઉઝર ખોલી આપ / vs code chalu kar"
                  className="px-2.5 py-1.5 rounded-lg bg-black/30 border border-white/10 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60"
                />
                <select
                  value={teachTool}
                  onChange={(e) => setTeachTool(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg bg-[#161820] border border-white/10 text-[11px] text-slate-100"
                >
                  <option value="launch_application">launch_application</option>
                  <option value="close_application">close_application</option>
                  <option value="send_app_message">send_app_message</option>
                  <option value="send_discord_dm">send_discord_dm</option>
                  <option value="control_media">control_media</option>
                  <option value="get_system_info">get_system_info</option>
                  <option value="capture_screenshot">capture_screenshot</option>
                  <option value="read_screen">read_screen</option>
                  <option value="research_web">research_web</option>
                  <option value="search_web">search_web</option>
                  <option value="schedule_timer">schedule_timer</option>
                  <option value="remember_fact">remember_fact</option>
                  <option value="open_folder">open_folder</option>
                </select>
                <div className="flex gap-1.5">
                  <input
                    value={teachIntent}
                    onChange={(e) => setTeachIntent(e.target.value)}
                    placeholder="English intent (optional)"
                    className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg bg-black/30 border border-white/10 text-[11px] text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400/60"
                  />
                  <button
                    type="button"
                    disabled={trainingBusy || !teachUtterance.trim()}
                    onClick={() => {
                      const utt = teachUtterance.trim();
                      if (!utt) return;
                      void runTrainingAction(
                        "Teaching phrase & updating Gujarati voice model...",
                        async () => {
                          const r = await kaiApi.teachPhrase({
                            utterance: utt,
                            tool_name: teachTool,
                            normalized_intent: teachIntent.trim() || utt,
                          });
                          await kaiApi.trainGujaratiLocal();
                          setTeachUtterance("");
                          setTeachIntent("");
                          return r;
                        },
                        "Phrase learned & Gujarati classifier updated."
                      );
                    }}
                    className="px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 font-semibold text-[11px] shrink-0"
                  >
                    Teach
                  </button>
                </div>
              </div>
            </div>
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
        <div className="rounded-2xl bg-[#10131b]/80 border border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.03)] p-5 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-slate-400">
              Control which Windows capabilities KAI can invoke. Catastrophic OS commands remain blocked, and confirmations can be enabled or bypassed.
            </p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void openOsPermissionSettings("microphone")}
                className="px-3 py-1.5 rounded-xl bg-white/8 hover:bg-white/14 border border-white/10 text-slate-200"
              >
                OS Mic Privacy
              </button>
              <button
                type="button"
                onClick={() => void openOsPermissionSettings("sound")}
                className="px-3 py-1.5 rounded-xl bg-white/8 hover:bg-white/14 border border-white/10 text-slate-200"
              >
                OS Sound Settings
              </button>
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
                  className="flex items-center justify-between p-3 rounded-xl bg-black/20 border border-white/[0.08] cursor-pointer hover:border-amber-300/25 transition-colors hover:border-white/20"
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
