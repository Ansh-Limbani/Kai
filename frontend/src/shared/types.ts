export type MascotState =
  | "idle"
  | "listening"
  | "transcribing"
  | "thinking"
  | "understanding"
  | "planning"
  | "speaking"
  | "working"
  | "executing"
  | "verifying"
  | "waiting_approval"
  | "paused"
  | "success"
  | "error"
  | "sleeping"
  | "notification"
  | "dragging";

export type AnimationIntensity = "off" | "subtle" | "normal" | "lively";

export interface PermissionProfile {
  allow_application_launch: boolean;
  allow_file_operations: boolean;
  allow_browser_open: boolean;
  allow_screen_reading: boolean;
  allow_ui_automation: boolean;
  allow_antigravity_integration: boolean;
  allow_shell_commands: boolean;
  allow_elevated_operations: boolean;
  confirm_destructive_actions: boolean;
  confirm_external_actions: boolean;
  autonomous_mode?: boolean;
}

export interface CompanionSettings {
  enabled: boolean;
  size: number;
  always_on_top: boolean;
  show_status_bubble: boolean;
  animation_intensity: AnimationIntensity;
  idle_animation: boolean;
  position_x: number | null;
  position_y: number | null;
  monitor_name: string | null;
  multi_monitor_mode: "remember_monitor" | "primary_only" | "follow_active";
  startup_with_windows: boolean;
  startup_minimized: boolean;
  notifications_enabled: boolean;
  notification_sound: boolean;
}

export interface VoiceSettings {
  background_listening: boolean;
  auto_start_wake_word?: boolean;
  wake_word_enabled: boolean;
  wake_word_phrase: string;
  wake_word_sensitivity: number;
  stt_engine: "auto" | "local" | "groq" | "vosk" | "windows";
  /** Speech recognition mode: 'auto' | 'gu_en' | 'gu' | 'hi' | 'en'. */
  stt_language?: "auto" | "gu_en" | "gu" | "hi" | "en" | string;
  /** Offline faster-whisper model size (requires the optional local-asr extra). */
  local_stt_model?: "tiny" | "base" | "small" | "medium" | "large-v3" | string;
  /** Trailing-silence tolerance before an utterance is finalized (ms). */
  silence_tolerance_ms?: number;
  /** Extra wait for the speaker to finish a mid-clause sentence (ms, 0 disables). */
  continuation_pause_ms?: number;
  /** Show live partial transcription while speaking (display only). */
  partial_transcripts?: boolean;
  /** Hard cap for a single spoken utterance. */
  max_utterance_seconds?: number;
  tts_enabled: boolean;
  tts_muted: boolean;
  speak_text_replies: boolean;
  summarize_long_speech?: boolean;
  tts_engine: "auto" | "edge" | "sapi";
  tts_voice: string;
  gujarati_tts_voice?: string;
  tts_speed: number;
  push_to_talk_shortcut: string;
  open_kai_shortcut: string;
  emergency_stop_shortcut: string;
  input_device: number | null;
}

export interface AiSettings {
  provider: string;
  model: string;
  custom_base_url: string;
  temperature: number;
  auto_memory: boolean;
  flash_mode?: boolean;
  cloud_only_training?: boolean;
}

export interface KaiFullSettings {
  companion: CompanionSettings;
  voice: VoiceSettings;
  ai: AiSettings;
  permissions: PermissionProfile;
}

export interface ProjectItem {
  id: string;
  name: string;
  root_path: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface AttachmentItem {
  id: string;
  name: string;
  path: string;
  mime: string;
  kind: "image" | "file";
  size: number;
}

export interface ToolCallRecord {
  id?: string;
  name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  attachments: AttachmentItem[];
  tool_calls: ToolCallRecord[];
  task_id: string | null;
  source: string;
  created_at: string;
}

export interface ConversationItem {
  id: string;
  title: string;
  project_id: string | null;
  pinned: number;
  created_at: string;
  updated_at: string;
  last_message?: string | null;
  message_count?: number;
}

export interface MemoryItem {
  id: string;
  scope: "global" | "project";
  project_id: string | null;
  key: string;
  content: string;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface TaskStep {
  id: string;
  step_index: number;
  label: string;
  status: "pending" | "in_progress" | "verifying" | "done" | "skipped" | "failed" | "blocked" | "cancelled";
  detail: string;
}

export interface TaskItem {
  id: string;
  conversation_id: string | null;
  title: string;
  status: "in_progress" | "verifying" | "needs_approval" | "paused" | "blocked" | "completed" | "failed" | "cancelled";
  progress: number;
  current_step: string;
  summary: string;
  error: string;
  approval_reason?: string;
  steps: TaskStep[];
  created_at: string;
  updated_at: string;
}

export interface ConfirmationRequest {
  id: string;
  task_id: string | null;
  conversation_id: string | null;
  tool_name: string;
  title: string;
  description: string;
  details: Record<string, unknown>;
  risk?: "low" | "medium" | "high" | "critical";
  created_at: string;
}

export interface VoiceStatus {
  background_listening: boolean;
  auto_start_wake_word?: boolean;
  live_voice: boolean;
  mic_active: boolean;
  is_awake: boolean;
  is_speaking: boolean;
  ptt_active: boolean;
  tts_muted: boolean;
  speak_text_replies: boolean;
  summarize_long_speech?: boolean;
  tts_voice: string;
  gujarati_tts_voice?: string;
  tts_speed: number;
  stt_language?: string;
  stt_engine?: string;
  local_stt_model?: string;
  local_stt_available?: boolean;
  local_stt_loaded?: boolean;
  wake_word_enabled: boolean;
  wake_word_sensitivity: number;
  vosk_available: boolean;
  ok?: boolean;
  permission_required?: boolean;
  kind?: string;
  error?: string;
  health?: AudioHealthStatus;
}

export interface AudioHealthStatus {
  ok: boolean;
  os: string;
  mic_permission: "granted" | "denied" | "unknown" | string;
  mic_available: boolean;
  mic_device_count: number;
  mic_default_device: string | null;
  mic_error: string | null;
  speaker_available: boolean;
  speaker_device_count: number;
  speaker_default_device: string | null;
  speaker_error: string | null;
  tts_available: boolean;
  needs_attention: boolean;
  reason: string | null;
  permission_required?: boolean;
  level?: number;
  sample_rate?: number;
}

export interface CompanionLiveStatus {
  state: MascotState;
  message: string;
  task_id?: string | null;
  task_status?: string;
  progress?: number;
}

export interface BootstrapState {
  settings: KaiFullSettings;
  provider_catalog: Record<string, { base_url: string; models: string[] }>;
  configured_providers: string[];
  projects: ProjectItem[];
  conversations: ConversationItem[];
  tasks: TaskItem[];
  pending_confirmations: ConfirmationRequest[];
  voice: VoiceStatus;
  companion: CompanionLiveStatus;
}

export interface GujaratiIntentModelStatus {
  loaded: boolean;
  model_type?: string;
  source_repo?: string;
  labels_count?: number;
  validation_accuracy?: number;
  path?: string;
}
