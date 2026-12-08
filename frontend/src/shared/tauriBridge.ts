import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export interface HitRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface BackendConnectionInfo {
  base_url: string;
  ws_url: string;
  token: string;
  /** False when the desktop shell could not start or reach the Python backend. */
  ready?: boolean;
  error?: string | null;
  log_path?: string;
}

export interface MonitorInfo {
  name: string;
  x: number;
  y: number;
  width: number;
  height: number;
  scale_factor: number;
  is_primary: boolean;
}

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export async function getBackendConnection(): Promise<BackendConnectionInfo> {
  if (!isTauriRuntime()) {
    const port = "18420";
    return {
      base_url: `http://127.0.0.1:${port}`,
      ws_url: `ws://127.0.0.1:${port}/ws/events`,
      token: "",
    };
  }
  return invoke<BackendConnectionInfo>("get_backend_connection");
}

export async function getBackendLogTail(lines = 120): Promise<string> {
  if (!isTauriRuntime()) return "Backend logs are only available in the desktop app.";
  try {
    return await invoke<string>("get_backend_log_tail", { lines });
  } catch (err) {
    return `Could not read the backend log: ${err instanceof Error ? err.message : String(err)}`;
  }
}

export async function restartBackend(): Promise<BackendConnectionInfo> {
  if (!isTauriRuntime()) {
    return getBackendConnection();
  }
  return invoke<BackendConnectionInfo>("restart_backend");
}

export async function openMainWindow(tab?: string): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("open_main_window", { tab: tab ?? null });
}

export async function openOsPermissionSettings(kind: "microphone" | "sound" | "privacy" = "microphone"): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("open_os_permission_settings", { kind });
}

export async function showCompanionWindow(): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("show_companion_window");
}

export async function hideCompanionWindow(): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("hide_companion_window");
}

export async function setCompanionHitRects(rects: HitRect[], forceInteractive = false): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("set_companion_hit_rects", { rects, forceInteractive });
}

export async function resizeCompanionWindow(width: number, height: number): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("resize_companion_window", { width: Math.round(width), height: Math.round(height) });
}

export async function moveCompanionBy(dx: number, dy: number): Promise<{ x: number; y: number; monitor: string } | null> {
  if (!isTauriRuntime()) return null;
  return invoke("move_companion_by", { dx: Math.round(dx), dy: Math.round(dy) });
}

export async function applyCompanionPlacement(
  x: number | null,
  y: number | null,
  alwaysOnTop: boolean,
  enabled: boolean
): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("apply_companion_placement", { x, y, alwaysOnTop, enabled });
}

export async function listMonitors(): Promise<MonitorInfo[]> {
  if (!isTauriRuntime()) return [];
  return invoke<MonitorInfo[]>("list_monitors");
}

export async function exitApplication(): Promise<void> {
  if (!isTauriRuntime()) return;
  await invoke("exit_application");
}

export async function listenTauriEvent<T>(eventName: string, handler: (payload: T) => void): Promise<UnlistenFn> {
  if (!isTauriRuntime()) return () => {};
  return listen<T>(eventName, (ev) => handler(ev.payload));
}
