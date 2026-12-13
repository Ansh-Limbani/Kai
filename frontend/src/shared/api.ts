import { getBackendConnection, type BackendConnectionInfo } from "./tauriBridge";
import type {
  AttachmentItem,
  AudioHealthStatus,
  BootstrapState,
  ChatMessage,
  ConversationItem,
  GujaratiIntentModelStatus,
  KaiFullSettings,
  MemoryItem,
  ProjectItem,
  TaskItem,
  VoiceStatus,
} from "./types";

/** Turn raw backend error bodies into short, actionable messages. */
export function friendlyHttpError(status: number, path: string, body: string): string {
  let detail = (body || "").trim();
  try {
    const parsed = JSON.parse(body);
    if (parsed && typeof parsed === "object" && "detail" in parsed) {
      const d = (parsed as { detail: unknown }).detail;
      detail = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: unknown }).msg) : String(x))).join("; ") : JSON.stringify(d);
    }
  } catch {
    // keep the raw text when the body is not JSON
  }
  if (status === 404) {
    if (path.startsWith("/api/files")) return "That file is no longer available on disk.";
    if (path.includes("/messages")) return "That conversation no longer exists. Pick another chat or start a new one.";
    if (path.startsWith("/api/conversations")) return "That conversation no longer exists.";
    return detail || "The requested item was not found.";
  }
  if (status === 401 || status === 403) {
    return "KAI is not authorized for that action. Check the backend connection and API key.";
  }
  if (status === 422) {
    return detail || "KAI could not understand that request. Check the values and try again.";
  }
  if (status >= 500) {
    return "The KAI backend hit an internal error. Try again, or restart the backend from Settings.";
  }
  return detail || `Request failed (HTTP ${status}).`;
}

export class KaiApiClient {
  private conn: BackendConnectionInfo | null = null;
  private ws: WebSocket | null = null;
  private listeners = new Set<(event: Record<string, unknown>) => void>();
  private reconnectTimer: number | null = null;

  async ensureConnection(): Promise<BackendConnectionInfo> {
    if (!this.conn || this.conn.ready === false) {
      this.conn = await getBackendConnection();
    }
    return this.conn;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const conn = await this.ensureConnection();
    const headers = new Headers(init?.headers || {});
    if (conn.token) {
      headers.set("Authorization", `Bearer ${conn.token}`);
    }
    if (!(init?.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const resp = await fetch(`${conn.base_url}${path}`, { ...init, headers });
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(friendlyHttpError(resp.status, path, txt));
    }
    return resp.json() as Promise<T>;
  }

  async fileUrl(localPath: string): Promise<string> {
    const conn = await this.ensureConnection();
    const q = new URLSearchParams({ path: localPath });
    if (conn.token) q.set("token", conn.token);
    return `${conn.base_url}/api/files?${q.toString()}`;
  }

  subscribe(handler: (event: Record<string, unknown>) => void): () => void {
    this.listeners.add(handler);
    void this.connectWs();
    return () => {
      this.listeners.delete(handler);
    };
  }

  private async connectWs(): Promise<void> {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const conn = await this.ensureConnection();
    const url = conn.token ? `${conn.ws_url}?token=${encodeURIComponent(conn.token)}` : conn.ws_url;
    const ws = new WebSocket(url);
    this.ws = ws;

    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(String(ev.data)) as Record<string, unknown>;
        for (const listener of this.listeners) {
          listener(data);
        }
      } catch {
        // ignore ping/pong text
      }
    };

    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
      if (this.listeners.size > 0 && this.reconnectTimer === null) {
        this.reconnectTimer = window.setTimeout(() => {
          this.reconnectTimer = null;
          void this.connectWs();
        }, 1200);
      }
    };
  }

  getState(): Promise<BootstrapState> {
    return this.request("/api/state");
  }

  updateSettings(settings: KaiFullSettings): Promise<{ settings: KaiFullSettings; configured_providers: string[] }> {
    return this.request("/api/settings", { method: "PUT", body: JSON.stringify(settings) });
  }

  setApiKey(provider: string, api_key: string): Promise<{ ok: boolean; configured_providers: string[] }> {
    return this.request("/api/settings/api-key", { method: "POST", body: JSON.stringify({ provider, api_key }) });
  }

  getProviderModels(provider: string): Promise<{ models: string[]; live: boolean }> {
    return this.request(`/api/providers/${encodeURIComponent(provider)}/models`);
  }

  testProvider(payload: {
    provider: string;
    model: string;
    api_key?: string;
    custom_base_url?: string;
  }): Promise<{ ok: boolean; latency_ms?: number; reply?: string; error?: string }> {
    return this.request("/api/providers/test", { method: "POST", body: JSON.stringify(payload) });
  }

  createProject(name: string, root_path: string, description = ""): Promise<ProjectItem> {
    return this.request("/api/projects", { method: "POST", body: JSON.stringify({ name, root_path, description }) });
  }

  deleteProject(id: string): Promise<{ ok: boolean }> {
    return this.request(`/api/projects/${id}`, { method: "DELETE" });
  }

  pickFolder(): Promise<{ ok: boolean; cancelled?: boolean; path?: string; name?: string; error?: string }> {
    return this.request("/api/system/pick-folder", { method: "POST" });
  }

  listConversations(q = "", projectId?: string | null): Promise<ConversationItem[]> {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (projectId) params.set("project_id", projectId);
    const qs = params.toString();
    return this.request(`/api/conversations${qs ? `?${qs}` : ""}`);
  }

  createConversation(title = "New Chat", project_id: string | null = null): Promise<ConversationItem> {
    return this.request("/api/conversations", { method: "POST", body: JSON.stringify({ title, project_id }) });
  }

  patchConversation(id: string, patch: { title?: string; project_id?: string | null; clear_project?: boolean; pinned?: boolean }): Promise<ConversationItem> {
    return this.request(`/api/conversations/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
  }

  deleteConversation(id: string): Promise<{ ok: boolean }> {
    return this.request(`/api/conversations/${id}`, { method: "DELETE" });
  }

  listMessages(conversationId: string): Promise<ChatMessage[]> {
    return this.request(`/api/conversations/${conversationId}/messages`);
  }

  sendMessage(payload: {
    conversation_id: string | null;
    text: string;
    attachments?: AttachmentItem[];
    source?: string;
    speak_reply?: boolean;
  }): Promise<{ ok: boolean; conversation_id: string }> {
    return this.request("/api/chat", { method: "POST", body: JSON.stringify(payload) });
  }

  cancelChat(conversationId: string): Promise<{ ok: boolean }> {
    return this.request(`/api/chat/${conversationId}/cancel`, { method: "POST" });
  }

  async uploadAttachment(file: File): Promise<AttachmentItem> {
    const fd = new FormData();
    fd.append("file", file);
    return this.request("/api/attachments/upload", { method: "POST", body: fd });
  }

  listMemories(q = "", projectId?: string | null): Promise<MemoryItem[]> {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (projectId) params.set("project_id", projectId);
    const qs = params.toString();
    return this.request(`/api/memories${qs ? `?${qs}` : ""}`);
  }

  createMemory(key: string, content: string, scope: "global" | "project" = "global", project_id: string | null = null): Promise<MemoryItem> {
    return this.request("/api/memories", { method: "POST", body: JSON.stringify({ key, content, scope, project_id }) });
  }

  deleteMemory(id: string): Promise<{ ok: boolean }> {
    return this.request(`/api/memories/${id}`, { method: "DELETE" });
  }

  listTasks(conversationId?: string, q?: string): Promise<TaskItem[]> {
    const params = new URLSearchParams();
    if (conversationId) params.set("conversation_id", conversationId);
    if (q) params.set("q", q);
    const qs = params.toString();
    return this.request(`/api/tasks${qs ? `?${qs}` : ""}`);
  }

  cancelTask(taskId: string): Promise<{ ok: boolean }> {
    return this.request(`/api/tasks/${taskId}/cancel`, { method: "POST" });
  }

  pauseTask(taskId: string): Promise<{ ok: boolean; task: TaskItem | null }> {
    return this.request(`/api/tasks/${taskId}/pause`, { method: "POST" });
  }

  resumeTask(taskId: string): Promise<{ ok: boolean; task: TaskItem | null }> {
    return this.request(`/api/tasks/${taskId}/resume`, { method: "POST" });
  }

  cancelAllTasks(): Promise<{ ok: boolean; cancelled: number }> {
    return this.request("/api/tasks/cancel-all", { method: "POST" });
  }

  clearCompletedTasks(): Promise<{ ok: boolean; removed: number }> {
    return this.request("/api/tasks/completed", { method: "DELETE" });
  }

  deleteTask(taskId: string): Promise<{ ok: boolean }> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}`, { method: "DELETE" });
  }

  resolveConfirmation(
    id: string,
    approved: boolean,
    edited_payload: Record<string, unknown> = {},
    reason = "",
    approve_all_for_task = false
  ): Promise<{ ok: boolean }> {
    return this.request(`/api/confirmations/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ approved, edited_payload, reason, approve_all_for_task }),
    });
  }

  emergencyStop(): Promise<{ ok: boolean }> {
    return this.request("/api/emergency-stop", { method: "POST" });
  }

  getVoiceDevices(): Promise<{ index: number; name: string }[]> {
    return this.request("/api/voice/devices");
  }

  getVoiceHealth(probe = false): Promise<AudioHealthStatus> {
    return this.request(`/api/voice/health?probe=${probe ? "true" : "false"}`);
  }

  testMicrophone(): Promise<AudioHealthStatus> {
    return this.request("/api/voice/test-mic", { method: "POST" });
  }

  getVoices(): Promise<{ id: string; label: string; engine: string }[]> {
    return this.request("/api/voice/voices");
  }

  startLiveVoice(): Promise<VoiceStatus> {
    return this.request("/api/voice/live/start", { method: "POST" });
  }

  stopLiveVoice(): Promise<VoiceStatus> {
    return this.request("/api/voice/live/stop", { method: "POST" });
  }

  startBackgroundListening(): Promise<VoiceStatus> {
    return this.request("/api/voice/background/start", { method: "POST" });
  }

  stopBackgroundListening(): Promise<VoiceStatus> {
    return this.request("/api/voice/background/stop", { method: "POST" });
  }

  startPushToTalk(): Promise<VoiceStatus> {
    return this.request("/api/voice/ptt/start", { method: "POST" });
  }

  stopPushToTalk(): Promise<{ ok: boolean; transcript: string }> {
    return this.request("/api/voice/ptt/stop", { method: "POST" });
  }

  stopSpeaking(): Promise<{ ok: boolean }> {
    return this.request("/api/voice/speak/stop", { method: "POST" });
  }

  toggleMute(muted?: boolean): Promise<VoiceStatus> {
    const qs = muted === undefined ? "" : `?muted=${muted}`;
    return this.request(`/api/voice/mute${qs}`, { method: "POST" });
  }

  testSpeak(payload?: { text?: string; voice?: string; lang_hint?: string }): Promise<{ ok: boolean; text: string; status: VoiceStatus }> {
    return this.request("/api/voice/test-speak", { method: "POST", body: JSON.stringify(payload || {}) });
  }

  teachPhrase(payload: {
    utterance: string;
    tool_name: string;
    arguments?: Record<string, unknown>;
    normalized_intent?: string;
    language?: string;
    assistant_reply?: string;
  }): Promise<{ ok: boolean; example?: Record<string, unknown>; index_size?: number; message?: string }> {
    return this.request("/api/training/teach", { method: "POST", body: JSON.stringify(payload) });
  }

  setCompanionState(state: string, message = ""): Promise<unknown> {
    return this.request("/api/companion/state", { method: "POST", body: JSON.stringify({ state, message }) });
  }

  getTrainingStats(): Promise<{
    ok: boolean;
    total: number;
    by_language: Record<string, number>;
    by_source: Record<string, number>;
    gujarati_intent_model?: GujaratiIntentModelStatus;
  }> {
    return this.request("/api/training/stats");
  }

  trainGujaratiLocal(payload?: {
    epochs?: number;
    lr?: number;
    l2?: number;
  }): Promise<{
    ok: boolean;
    model_type?: string;
    labels_count?: number;
    train_count?: number;
    valid_count?: number;
    validation_accuracy?: number;
    path?: string;
    gujarati_intent_model?: GujaratiIntentModelStatus;
    message?: string;
    error?: string;
  }> {
    return this.request("/api/training/train-gujarati-local", {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    });
  }

  trainBrowserCorpus(payload: {
    include_github?: boolean;
    include_wikipedia?: boolean;
    include_lexicon?: boolean;
    open_browser?: boolean;
    browser_url?: string;
  } = {}): Promise<{
    ok: boolean;
    added_count?: number;
    rejected_count?: number;
    total_examples?: number;
    sources_used?: string[];
    fetched_terms_count?: number;
    model_retrained?: boolean;
    validation_accuracy?: number;
    labels_count?: number;
    browser_opened?: boolean;
    browser_url?: string;
    gujarati_intent_model?: GujaratiIntentModelStatus;
    message?: string;
    error?: string;
  }> {
    return this.request("/api/training/train-browser", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  generateIndicTraining(payload: {
    topic?: string;
    languages?: string[];
    count?: number;
    source?: "auto" | "chatgpt_desktop" | "cloud_free" | "teacher_llm";
  }): Promise<{ ok: boolean; added_count?: number; total_examples?: number; source?: string; message?: string; error?: string }> {
    return this.request("/api/training/generate", { method: "POST", body: JSON.stringify(payload) });
  }

  exportFinetuneDataset(): Promise<{
    ok: boolean;
    cloud_only?: boolean;
    export_dir?: string;
    jsonl_path?: string;
    colab_script_path?: string;
    message?: string;
    error?: string;
  }> {
    return this.request("/api/training/export", { method: "POST", body: JSON.stringify({ format: "chatml_colab" }) });
  }
}

export const kaiApi = new KaiApiClient();
