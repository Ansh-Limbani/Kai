use serde::{Deserialize, Serialize};
use std::net::TcpListener;
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, RunEvent, WindowEvent};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS, HANDLE, POINT};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows_sys::Win32::System::Threading::CreateMutexW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    FindWindowW, GetCursorPos, SetForegroundWindow, ShowWindow, SystemParametersInfoW, SPI_GETWORKAREA, SW_RESTORE,
    SW_SHOW,
};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HitRect {
    pub x: f64,
    pub y: f64,
    pub width: f64,
    pub height: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct BackendConnectionInfo {
    pub base_url: String,
    pub ws_url: String,
    pub token: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct MonitorInfo {
    pub name: String,
    pub x: i32,
    pub y: i32,
    pub width: u32,
    pub height: u32,
    pub scale_factor: f64,
    pub is_primary: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct CompanionPos {
    pub x: i32,
    pub y: i32,
    pub monitor: String,
}

struct HitState {
    rects: Vec<HitRect>,
    force_interactive: bool,
    companion_visible: bool,
}

struct AppState {
    port: u16,
    token: String,
    child: Mutex<Option<Child>>,
    _job_handle: Mutex<isize>,
    hit_state: Arc<Mutex<HitState>>,
    exiting: AtomicBool,
    ptt_pressed: AtomicBool,
}

fn find_free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(18420)
}

fn generate_token() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let pid = std::process::id();
    format!("kai-{:x}-{:x}", pid, nanos)
}

fn locate_backend_paths() -> Option<(PathBuf, PathBuf)> {
    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        let mut cur = exe.parent().map(Path::to_path_buf);
        for _ in 0..5 {
            if let Some(dir) = cur {
                roots.push(dir.clone());
                cur = dir.parent().map(Path::to_path_buf);
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        roots.push(cwd.clone());
        if let Some(parent) = cwd.parent() {
            roots.push(parent.to_path_buf());
        }
    }
    if let Some(manifest_dir) = option_env!("CARGO_MANIFEST_DIR") {
        let p = PathBuf::from(manifest_dir);
        if let Some(parent) = p.parent() {
            roots.push(parent.to_path_buf());
        }
    }

    for root in roots {
        let backend_dir = root.join("backend");
        let venv_python = backend_dir.join(".venv").join("Scripts").join("python.exe");
        if backend_dir.join("kai_backend").exists() && venv_python.exists() {
            return Some((venv_python, backend_dir));
        }
    }
    None
}

fn assign_kill_on_close_job(child: &Child) -> isize {
    unsafe {
        let job: HANDLE = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return 0;
        }
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let ok = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const _,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if ok != 0 {
            AssignProcessToJobObject(job, child.as_raw_handle() as HANDLE);
            return job as isize;
        }
        CloseHandle(job);
        0
    }
}

fn spawn_python_backend(port: u16, token: &str) -> (Option<Child>, isize) {
    let Some((python_exe, backend_dir)) = locate_backend_paths() else {
        return (None, 0);
    };
    let current_exe = std::env::current_exe()
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_default();

    let mut cmd = Command::new(python_exe);
    cmd.current_dir(&backend_dir)
        .args(["-m", "kai_backend.main", "--host", "127.0.0.1", "--port", &port.to_string()])
        .env("KAI_API_TOKEN", token)
        .env("KAI_PORT", port.to_string())
        .env("KAI_EXECUTABLE_PATH", current_exe)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW);

    match cmd.spawn() {
        Ok(child) => {
            let job = assign_kill_on_close_job(&child);
            // Wait briefly for socket readiness
            for _ in 0..40 {
                if std::net::TcpStream::connect(("127.0.0.1", port)).is_ok() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            (Some(child), job)
        }
        Err(_) => (None, 0),
    }
}

fn get_primary_work_area() -> (i32, i32, i32, i32) {
    #[repr(C)]
    struct Rect {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }
    let mut r = Rect {
        left: 0,
        top: 0,
        right: 1920,
        bottom: 1040,
    };
    unsafe {
        SystemParametersInfoW(SPI_GETWORKAREA, 0, &mut r as *mut _ as *mut _, 0);
    }
    (r.left, r.top, r.right, r.bottom)
}

fn clamp_to_monitors(app: &AppHandle, target_x: i32, target_y: i32, win_w: i32, win_h: i32) -> CompanionPos {
    if let Ok(monitors) = app.available_monitors() {
        let cx = target_x + win_w / 2;
        let cy = target_y + win_h / 2;
        let mut best = None;
        let mut best_dist = i64::MAX;

        for (idx, m) in monitors.iter().enumerate() {
            let mp = m.position();
            let ms = m.size();
            let mx1 = mp.x;
            let my1 = mp.y;
            let mx2 = mp.x + ms.width as i32;
            let my2 = mp.y + ms.height as i32;
            if cx >= mx1 && cx <= mx2 && cy >= my1 && cy <= my2 {
                let clamped_x = target_x.clamp(mx1, (mx2 - win_w).max(mx1));
                let clamped_y = target_y.clamp(my1, (my2 - win_h).max(my1));
                let name = m.name().cloned().unwrap_or_else(|| format!("Display {}", idx + 1));
                return CompanionPos {
                    x: clamped_x,
                    y: clamped_y,
                    monitor: name,
                };
            }
            let mcx = (mx1 + mx2) / 2;
            let mcy = (my1 + my2) / 2;
            let dist = ((cx - mcx) as i64).pow(2) + ((cy - mcy) as i64).pow(2);
            if dist < best_dist {
                best_dist = dist;
                best = Some((idx, mx1, my1, mx2, my2, m.name().cloned()));
            }
        }
        if let Some((idx, mx1, my1, mx2, my2, name)) = best {
            let clamped_x = target_x.clamp(mx1, (mx2 - win_w).max(mx1));
            let clamped_y = target_y.clamp(my1, (my2 - win_h).max(my1));
            return CompanionPos {
                x: clamped_x,
                y: clamped_y,
                monitor: name.unwrap_or_else(|| format!("Display {}", idx + 1)),
            };
        }
    }
    let (wl, wt, wr, wb) = get_primary_work_area();
    CompanionPos {
        x: target_x.clamp(wl, (wr - win_w).max(wl)),
        y: target_y.clamp(wt, (wb - win_h).max(wt)),
        monitor: "Primary".to_string(),
    }
}

#[tauri::command]
fn get_backend_connection(state: tauri::State<'_, AppState>) -> BackendConnectionInfo {
    BackendConnectionInfo {
        base_url: format!("http://127.0.0.1:{}", state.port),
        ws_url: format!("ws://127.0.0.1:{}/ws/events", state.port),
        token: state.token.clone(),
    }
}

#[tauri::command]
fn open_main_window(app: AppHandle, tab: Option<String>) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
        if let Some(t) = tab {
            let _ = win.emit("kai-navigate-tab", t);
        }
    }
}

#[tauri::command]
fn show_companion_window(app: AppHandle, state: tauri::State<'_, AppState>) {
    if let Some(win) = app.get_webview_window("companion") {
        let _ = win.show();
        if let Ok(mut hs) = state.hit_state.lock() {
            hs.companion_visible = true;
        }
    }
}

#[tauri::command]
fn hide_companion_window(app: AppHandle, state: tauri::State<'_, AppState>) {
    if let Some(win) = app.get_webview_window("companion") {
        let _ = win.hide();
        if let Ok(mut hs) = state.hit_state.lock() {
            hs.companion_visible = false;
        }
    }
}

#[tauri::command]
fn set_companion_hit_rects(state: tauri::State<'_, AppState>, rects: Vec<HitRect>, force_interactive: bool) {
    if let Ok(mut hs) = state.hit_state.lock() {
        hs.rects = rects;
        hs.force_interactive = force_interactive;
    }
}

#[tauri::command]
fn resize_companion_window(app: AppHandle, width: u32, height: u32) {
    if let Some(win) = app.get_webview_window("companion") {
        let scale = win.scale_factor().unwrap_or(1.0);
        let new_w = ((width as f64) * scale).round() as i32;
        let new_h = ((height as f64) * scale).round() as i32;
        if let (Ok(pos), Ok(old_size)) = (win.outer_position(), win.outer_size()) {
            // Keep bottom-right anchor fixed as window expands upward/leftward
            let anchor_right = pos.x + old_size.width as i32;
            let anchor_bottom = pos.y + old_size.height as i32;
            let target_x = anchor_right - new_w;
            let target_y = anchor_bottom - new_h;
            let clamped = clamp_to_monitors(&app, target_x, target_y, new_w, new_h);
            let _ = win.set_size(PhysicalSize::new(new_w.max(100) as u32, new_h.max(100) as u32));
            let _ = win.set_position(PhysicalPosition::new(clamped.x, clamped.y));
        } else {
            let _ = win.set_size(PhysicalSize::new(new_w.max(100) as u32, new_h.max(100) as u32));
        }
    }
}

#[tauri::command]
fn move_companion_by(app: AppHandle, dx: i32, dy: i32) -> Option<CompanionPos> {
    let win = app.get_webview_window("companion")?;
    let scale = win.scale_factor().unwrap_or(1.0);
    let pos = win.outer_position().ok()?;
    let size = win.outer_size().ok()?;
    let px_dx = ((dx as f64) * scale).round() as i32;
    let px_dy = ((dy as f64) * scale).round() as i32;
    let clamped = clamp_to_monitors(&app, pos.x + px_dx, pos.y + px_dy, size.width as i32, size.height as i32);
    if px_dx != 0 || px_dy != 0 {
        let _ = win.set_position(PhysicalPosition::new(clamped.x, clamped.y));
    }
    Some(clamped)
}

#[tauri::command]
fn apply_companion_placement(
    app: AppHandle,
    state: tauri::State<'_, AppState>,
    x: Option<i32>,
    y: Option<i32>,
    always_on_top: bool,
    enabled: bool,
) {
    if let Some(win) = app.get_webview_window("companion") {
        let _ = win.set_always_on_top(always_on_top);
        let size = win.outer_size().unwrap_or(PhysicalSize::new(420, 210));
        if let (Some(px), Some(py)) = (x, y) {
            let clamped = clamp_to_monitors(&app, px, py, size.width as i32, size.height as i32);
            let _ = win.set_position(PhysicalPosition::new(clamped.x, clamped.y));
        } else {
            let (_, _, wr, wb) = get_primary_work_area();
            let clamped = clamp_to_monitors(
                &app,
                wr - (size.width as i32) - 16,
                wb - (size.height as i32) - 12,
                size.width as i32,
                size.height as i32,
            );
            let _ = win.set_position(PhysicalPosition::new(clamped.x, clamped.y));
        }
        if enabled {
            let _ = win.show();
        } else {
            let _ = win.hide();
        }
        if let Ok(mut hs) = state.hit_state.lock() {
            hs.companion_visible = enabled;
        }
    }
}

#[tauri::command]
fn list_monitors(app: AppHandle) -> Vec<MonitorInfo> {
    let primary_name = app.primary_monitor().ok().flatten().and_then(|m| m.name().cloned());
    app.available_monitors()
        .unwrap_or_default()
        .into_iter()
        .enumerate()
        .map(|(idx, m)| {
            let name = m.name().cloned().unwrap_or_else(|| format!("Display {}", idx + 1));
            let is_primary = primary_name.as_ref() == Some(&name) || idx == 0;
            MonitorInfo {
                name,
                x: m.position().x,
                y: m.position().y,
                width: m.size().width,
                height: m.size().height,
                scale_factor: m.scale_factor(),
                is_primary,
            }
        })
        .collect()
}

fn shutdown_cleanly(app: &AppHandle) {
    let state = app.state::<AppState>();
    state.exiting.store(true, Ordering::SeqCst);
    if let Ok(mut guard) = state.child.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
    app.exit(0);
}

#[tauri::command]
fn exit_application(app: AppHandle) {
    shutdown_cleanly(&app);
}

fn post_backend_no_body(port: u16, token: &str, path: &str) {
    let Ok(mut stream) = std::net::TcpStream::connect(("127.0.0.1", port)) else {
        return;
    };
    use std::io::Write;
    let req = format!(
        "POST {} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nAuthorization: Bearer {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        path, port, token
    );
    let _ = stream.write_all(req.as_bytes());
}

fn start_click_through_loop(app: AppHandle, hit_state: Arc<Mutex<HitState>>) {
    std::thread::spawn(move || {
        let mut last_ignore: Option<bool> = None;
        loop {
            std::thread::sleep(Duration::from_millis(28));
            let (visible, force, rects) = match hit_state.lock() {
                Ok(hs) => (hs.companion_visible, hs.force_interactive, hs.rects.clone()),
                Err(_) => continue,
            };
            if !visible {
                last_ignore = None;
                continue;
            }
            let Some(win) = app.get_webview_window("companion") else {
                continue;
            };
            let should_capture = if force {
                true
            } else if let (Ok(pos), Ok(scale)) = (win.outer_position(), win.scale_factor()) {
                let mut pt = POINT { x: 0, y: 0 };
                unsafe {
                    GetCursorPos(&mut pt);
                }
                let lx = ((pt.x - pos.x) as f64) / scale;
                let ly = ((pt.y - pos.y) as f64) / scale;
                rects.iter().any(|r| {
                    lx >= r.x - 4.0 && lx <= r.x + r.width + 4.0 && ly >= r.y - 4.0 && ly <= r.y + r.height + 4.0
                })
            } else {
                false
            };

            let ignore = !should_capture;
            if last_ignore != Some(ignore) {
                if win.set_ignore_cursor_events(ignore).is_ok() {
                    last_ignore = Some(ignore);
                }
            }
        }
    });
}

fn shell_log(msg: &str) {
    if let Ok(appdata) = std::env::var("APPDATA") {
        let dir = PathBuf::from(appdata).join("KAI");
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("shell.log");
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            use std::io::Write;
            let ts = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
            let _ = writeln!(f, "[{}] {}", ts, msg);
        }
    }
}

fn ensure_single_instance() -> Option<isize> {
    let name: Vec<u16> = "KAI.WindowsDesktopAssistant.SingleInstance.v1\0".encode_utf16().collect();
    unsafe {
        let handle = CreateMutexW(std::ptr::null(), 1, name.as_ptr());
        if handle.is_null() {
            shell_log(&format!("CreateMutexW failed err={}", GetLastError()));
            return None;
        }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            CloseHandle(handle);
            return None;
        }
        Some(handle as isize)
    }
}

fn wake_existing_main_window() {
    let title: Vec<u16> = "KAI — Desktop AI Assistant\0".encode_utf16().collect();
    unsafe {
        let hwnd = FindWindowW(std::ptr::null(), title.as_ptr());
        if !hwnd.is_null() {
            ShowWindow(hwnd, SW_SHOW);
            ShowWindow(hwnd, SW_RESTORE);
            SetForegroundWindow(hwnd);
        }
    }
}

pub fn run() {
    std::panic::set_hook(Box::new(|info| {
        shell_log(&format!("PANIC: {}", info));
    }));
    let background_mode = std::env::args().any(|a| a.eq_ignore_ascii_case("--background"));
    let Some(_instance_mutex) = ensure_single_instance() else {
        shell_log("secondary instance -> waking existing window");
        if !background_mode {
            wake_existing_main_window();
        }
        return;
    };
    let port = find_free_port();
    let token = generate_token();
    shell_log(&format!("starting primary instance background={} port={}", background_mode, port));
    let (child, job_handle) = spawn_python_backend(port, &token);
    shell_log(&format!("backend spawned={}", child.is_some()));

    let hit_state = Arc::new(Mutex::new(HitState {
        rects: Vec::new(),
        force_interactive: false,
        companion_visible: true,
    }));

    let state = AppState {
        port,
        token,
        child: Mutex::new(child),
        _job_handle: Mutex::new(job_handle),
        hit_state: hit_state.clone(),
        exiting: AtomicBool::new(false),
        ptt_pressed: AtomicBool::new(false),
    };

    let app = tauri::Builder::default()
        .manage(state)
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            get_backend_connection,
            open_main_window,
            show_companion_window,
            hide_companion_window,
            set_companion_hit_rects,
            resize_companion_window,
            move_companion_by,
            apply_companion_placement,
            list_monitors,
            exit_application
        ])
        .setup(move |app| {
            let handle = app.handle().clone();

            // Position companion on bottom-right primary work area initially
            if let Some(comp) = handle.get_webview_window("companion") {
                let (_, _, wr, wb) = get_primary_work_area();
                let size = comp.outer_size().unwrap_or(PhysicalSize::new(420, 220));
                let _ = comp.set_position(PhysicalPosition::new(
                    wr - (size.width as i32) - 16,
                    wb - (size.height as i32) - 12,
                ));
                let _ = comp.show();
            }

            if !background_mode {
                if let Some(main_win) = handle.get_webview_window("main") {
                    let _ = main_win.show();
                    let _ = main_win.set_focus();
                }
            }

            // System Tray setup
            let open_item = MenuItem::with_id(&handle, "open_main", "Open KAI Application", true, None::<&str>)?;
            let chat_comp_item = MenuItem::with_id(&handle, "chat_companion", "Chat with Companion", true, None::<&str>)?;
            let live_voice_item = MenuItem::with_id(&handle, "toggle_live_voice", "Toggle Live Voice Chat", true, None::<&str>)?;
            let toggle_comp_item = MenuItem::with_id(&handle, "toggle_companion", "Show / Hide Companion", true, None::<&str>)?;
            let settings_item = MenuItem::with_id(&handle, "open_settings", "Settings", true, None::<&str>)?;
            let stop_item = MenuItem::with_id(&handle, "emergency_stop", "Emergency Stop", true, None::<&str>)?;
            let sep = PredefinedMenuItem::separator(&handle)?;
            let exit_item = MenuItem::with_id(&handle, "exit_kai", "Exit KAI", true, None::<&str>)?;
            let tray_menu = Menu::with_items(
                &handle,
                &[
                    &open_item,
                    &chat_comp_item,
                    &live_voice_item,
                    &toggle_comp_item,
                    &settings_item,
                    &stop_item,
                    &sep,
                    &exit_item,
                ],
            )?;

            let mut tray_builder = TrayIconBuilder::with_id("kai-tray")
                .tooltip("KAI — Desktop Companion & AI Assistant")
                .menu(&tray_menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open_main" => open_main_window(app.clone(), Some("chat".to_string())),
                    "chat_companion" => {
                        if let Some(c) = app.get_webview_window("companion") {
                            let _ = c.show();
                            let _ = c.emit("kai-open-companion-chat", true);
                        }
                    }
                    "toggle_live_voice" => {
                        let st = app.state::<AppState>();
                        let was_on = st.ptt_pressed.fetch_xor(true, Ordering::SeqCst);
                        let path = if was_on { "/api/voice/live/stop" } else { "/api/voice/live/start" };
                        post_backend_no_body(st.port, &st.token, path);
                    }
                    "toggle_companion" => {
                        let st = app.state::<AppState>();
                        if let Some(c) = app.get_webview_window("companion") {
                            let vis = c.is_visible().unwrap_or(false);
                            if vis {
                                let _ = c.hide();
                            } else {
                                let _ = c.show();
                            }
                            if let Ok(mut hs) = st.hit_state.lock() {
                                hs.companion_visible = !vis;
                            }
                        }
                    }
                    "open_settings" => open_main_window(app.clone(), Some("settings".to_string())),
                    "emergency_stop" => {
                        let st = app.state::<AppState>();
                        post_backend_no_body(st.port, &st.token, "/api/emergency-stop");
                    }
                    "exit_kai" => shutdown_cleanly(app),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        open_main_window(tray.app_handle().clone(), Some("chat".to_string()));
                    }
                });

            if let Some(icon) = handle.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            tray_builder.build(&handle)?;

            // Global Hotkeys: Ctrl+Shift+K (Open/Toggle KAI), Ctrl+Shift+Space (Push-to-Talk), Ctrl+Shift+X (Emergency Stop)
            let shortcut_open = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::KeyK);
            let shortcut_ptt = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::Space);
            let shortcut_stop = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::KeyX);

            let _ = handle.global_shortcut().on_shortcuts(
                [shortcut_open, shortcut_ptt, shortcut_stop],
                move |app, shortcut, event| {
                    let st = app.state::<AppState>();
                    if *shortcut == shortcut_open && event.state == ShortcutState::Pressed {
                        open_main_window(app.clone(), None);
                    } else if *shortcut == shortcut_ptt && event.state == ShortcutState::Pressed {
                        let was_on = st.ptt_pressed.fetch_xor(true, Ordering::SeqCst);
                        let path = if was_on { "/api/voice/live/stop" } else { "/api/voice/live/start" };
                        post_backend_no_body(st.port, &st.token, path);
                    } else if *shortcut == shortcut_stop && event.state == ShortcutState::Pressed {
                        st.ptt_pressed.store(false, Ordering::SeqCst);
                        post_backend_no_body(st.port, &st.token, "/api/emergency-stop");
                    }
                },
            );

            // Close on main window hides to companion/tray instead of killing background assistant
            if let Some(main_win) = handle.get_webview_window("main") {
                let win_clone = main_win.clone();
                let app_clone = handle.clone();
                main_win.on_window_event(move |ev| {
                    if let WindowEvent::CloseRequested { api, .. } = ev {
                        let st = app_clone.state::<AppState>();
                        if !st.exiting.load(Ordering::SeqCst) {
                            api.prevent_close();
                            let _ = win_clone.hide();
                        }
                    }
                });
            }

            start_click_through_loop(handle.clone(), hit_state);
            shell_log("tauri setup complete");
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error building KAI desktop application");

    app.run(|app_handle, event| {
        if let RunEvent::ExitRequested { .. } | RunEvent::Exit = event {
            let state = app_handle.state::<AppState>();
            if let Ok(mut guard) = state.child.lock() {
                if let Some(mut child) = guard.take() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            };
        }
    });
}
