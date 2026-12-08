use serde::{Deserialize, Serialize};
use std::net::TcpListener;
#[cfg(target_os = "windows")]
use std::os::windows::io::AsRawHandle;
#[cfg(target_os = "windows")]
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
#[cfg(target_os = "windows")]
use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS, HANDLE, POINT};
#[cfg(target_os = "windows")]
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
#[cfg(target_os = "windows")]
use windows_sys::Win32::System::Threading::CreateMutexW;
#[cfg(target_os = "windows")]
use windows_sys::Win32::UI::WindowsAndMessaging::{
    FindWindowW, GetCursorPos, SetForegroundWindow, ShowWindow, SystemParametersInfoW, SPI_GETWORKAREA, SW_RESTORE,
    SW_SHOW,
};

#[cfg(target_os = "windows")]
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
    pub ready: bool,
    pub error: Option<String>,
    pub log_path: String,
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
    backend_ready: AtomicBool,
    backend_error: Mutex<Option<String>>,
    backend_log: PathBuf,
    hit_state: Arc<Mutex<HitState>>,
    exiting: AtomicBool,
    ptt_pressed: AtomicBool,
}

fn kai_data_dir() -> PathBuf {
    if let Ok(custom) = std::env::var("KAI_DATA_DIR") {
        if !custom.trim().is_empty() {
            return PathBuf::from(custom);
        }
    }
    #[cfg(target_os = "windows")]
    {
        if let Ok(appdata) = std::env::var("APPDATA") {
            return PathBuf::from(appdata).join("KAI");
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home)
                .join("Library")
                .join("Application Support")
                .join("KAI");
        }
    }
    #[cfg(all(not(target_os = "windows"), not(target_os = "macos")))]
    {
        if let Ok(xdg) = std::env::var("XDG_CONFIG_HOME") {
            if !xdg.trim().is_empty() {
                return PathBuf::from(xdg).join("KAI");
            }
        }
        if let Ok(home) = std::env::var("HOME") {
            return PathBuf::from(home).join(".config").join("KAI");
        }
    }
    std::env::temp_dir().join("KAI")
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

fn backend_roots() -> Vec<PathBuf> {
    let mut roots: Vec<PathBuf> = Vec::new();
    // Explicit override for unusual install locations / diagnostics.
    if let Ok(custom) = std::env::var("KAI_BACKEND_DIR") {
        if !custom.trim().is_empty() {
            roots.push(PathBuf::from(custom));
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut cur = exe.parent().map(Path::to_path_buf);
        for depth in 0..5 {
            if let Some(dir) = cur {
                // Tauri bundle resources layouts (NSIS, MSIX, macOS .app, Linux deb/AppImage)
                if depth == 0 {
                    roots.push(dir.join("resources"));
                    roots.push(dir.join("..").join("Resources"));
                    roots.push(dir.join("..").join("lib").join("KAI"));
                }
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
    roots
}

#[derive(Debug, Clone)]
struct BackendLaunch {
    program: PathBuf,
    backend_dir: PathBuf,
    /// True when the program is a Python interpreter that must run `-m kai_backend.main`.
    python_module: bool,
}

fn find_backend_in_roots(roots: &[PathBuf]) -> Option<BackendLaunch> {
    for root in roots {
        let backend_dir = if root.file_name().map(|n| n.eq_ignore_ascii_case("backend")).unwrap_or(false) {
            root.clone()
        } else {
            root.join("backend")
        };
        if !backend_dir.is_dir() {
            continue;
        }

        // Preferred: fully self-contained backend binary shipped with the release.
        for frozen_name in ["kai-backend.exe", "kai-backend"] {
            let frozen = backend_dir.join(frozen_name);
            if frozen.is_file() {
                return Some(BackendLaunch {
                    program: frozen,
                    backend_dir,
                    python_module: false,
                });
            }
        }

        // Portable embedded CPython shipped next to the backend package.
        for runtime_dir in ["runtime", "python"] {
            for rel in [
                PathBuf::from(runtime_dir).join("python.exe"),
                PathBuf::from(runtime_dir).join("bin").join("python3"),
                PathBuf::from(runtime_dir).join("bin").join("python"),
            ] {
                let python = backend_dir.join(rel);
                if python.is_file() {
                    return Some(BackendLaunch {
                        program: python,
                        backend_dir,
                        python_module: true,
                    });
                }
            }
        }

        // Development / source checkout layout.
        if backend_dir.join("kai_backend").is_dir() {
            for rel in [
                PathBuf::from(".venv").join("Scripts").join("python.exe"),
                PathBuf::from(".venv").join("bin").join("python3"),
                PathBuf::from(".venv").join("bin").join("python"),
            ] {
                let venv_python = backend_dir.join(rel);
                if venv_python.is_file() {
                    return Some(BackendLaunch {
                        program: venv_python,
                        backend_dir,
                        python_module: true,
                    });
                }
            }
        }
    }
    None
}

fn locate_backend_launch() -> Option<BackendLaunch> {
    find_backend_in_roots(&backend_roots())
}

#[cfg(target_os = "windows")]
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

#[cfg(not(target_os = "windows"))]
fn assign_kill_on_close_job(_child: &Child) -> isize {
    0
}

#[cfg(target_os = "windows")]
fn close_job_handle(job: isize) {
    if job != 0 {
        unsafe {
            CloseHandle(job as HANDLE);
        }
    }
}

#[cfg(not(target_os = "windows"))]
fn close_job_handle(_job: isize) {}

struct BackendSpawn {
    child: Option<Child>,
    job: isize,
    ready: bool,
    error: Option<String>,
}

fn spawn_python_backend(port: u16, token: &str) -> BackendSpawn {
    let Some(launch) = locate_backend_launch() else {
        let message = "Backend runtime not found. Expected backend\\runtime\\python.exe, \
                       backend\\python\\python.exe, backend\\kai-backend.exe, or backend\\.venv\\Scripts\\python.exe."
            .to_string();
        shell_log(&format!("backend launch failed: {message}"));
        return BackendSpawn {
            child: None,
            job: 0,
            ready: false,
            error: Some(message),
        };
    };

    shell_log(&format!(
        "backend launch: program={} module={} cwd={}",
        launch.program.display(),
        launch.python_module,
        launch.backend_dir.display()
    ));

    let current_exe = std::env::current_exe()
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_default();
    let port_str = port.to_string();
    let log_path = kai_data_dir().join("backend.log");

    let mut cmd = Command::new(&launch.program);
    if launch.python_module {
        cmd.args(["-m", "kai_backend.main"]);
    }
    cmd.args(["--host", "127.0.0.1", "--port", port_str.as_str()])
        .current_dir(&launch.backend_dir)
        .env("KAI_API_TOKEN", token)
        .env("KAI_PORT", &port_str)
        .env("KAI_EXECUTABLE_PATH", current_exe)
        .env("PYTHONPATH", &launch.backend_dir)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONNOUSERSITE", "1")
        .stdin(Stdio::null());
    #[cfg(target_os = "windows")]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    // Keep the backend's own output. Null stdio was hiding startup crashes.
    if let Ok(mut file) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
    {
        use std::io::Write;
        let _ = writeln!(
            file,
            "\n===== KAI backend start {} =====",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0)
        );
        if let Ok(err_file) = file.try_clone() {
            cmd.stdout(Stdio::from(file));
            cmd.stderr(Stdio::from(err_file));
        }
    }

    let mut child = match cmd.spawn() {
        Ok(child) => child,
        Err(err) => {
            let message = format!(
                "Could not start the backend ({}): {err}. See {}",
                launch.program.display(),
                log_path.display()
            );
            shell_log(&format!("backend spawn error: {message}"));
            return BackendSpawn {
                child: None,
                job: 0,
                ready: false,
                error: Some(message),
            };
        }
    };

    let mut job = assign_kill_on_close_job(&child);

    // First launch of a bundled backend imports FastAPI/UIA and can take a
    // while on slower machines; 2s was too aggressive and looked like a crash.
    let mut ready = false;
    let mut exited = None;
    for _ in 0..150 {
        if std::net::TcpStream::connect(("127.0.0.1", port)).is_ok() {
            ready = true;
            break;
        }
        if let Ok(Some(status)) = child.try_wait() {
            exited = Some(status);
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }

    if ready {
        shell_log(&format!("backend ready on port {port}"));
        return BackendSpawn {
            child: Some(child),
            job,
            ready: true,
            error: None,
        };
    }

    let message = match exited {
        Some(status) => format!(
            "Backend exited with {status} before opening port {port}. See {}",
            log_path.display()
        ),
        None => format!(
            "Backend did not open port {port} within 15 seconds. See {}",
            log_path.display()
        ),
    };
    shell_log(&format!("backend not ready: {message}"));
    if exited.is_some() {
        close_job_handle(job);
        job = 0;
    }
    BackendSpawn {
        child: if exited.is_some() { None } else { Some(child) },
        job,
        ready: false,
        error: Some(message),
    }
}

#[cfg(target_os = "windows")]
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

#[cfg(not(target_os = "windows"))]
fn get_primary_work_area() -> (i32, i32, i32, i32) {
    (0, 0, 1440, 900)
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

fn connection_info(state: &AppState) -> BackendConnectionInfo {
    BackendConnectionInfo {
        base_url: format!("http://127.0.0.1:{}", state.port),
        ws_url: format!("ws://127.0.0.1:{}/ws/events", state.port),
        token: state.token.clone(),
        ready: state.backend_ready.load(Ordering::SeqCst),
        error: state.backend_error.lock().ok().and_then(|e| e.clone()),
        log_path: state.backend_log.to_string_lossy().to_string(),
    }
}

#[tauri::command]
fn get_backend_connection(state: tauri::State<'_, AppState>) -> BackendConnectionInfo {
    connection_info(&state)
}

fn tail_of(path: &Path, limit: usize) -> String {
    use std::io::{Read, Seek, SeekFrom};
    let Ok(mut file) = std::fs::File::open(path) else {
        return String::new();
    };
    let len = file.metadata().map(|m| m.len()).unwrap_or(0);
    let start = len.saturating_sub(256 * 1024);
    if start > 0 {
        let _ = file.seek(SeekFrom::Start(start));
    }
    let mut bytes = Vec::new();
    if file.read_to_end(&mut bytes).is_err() {
        return String::new();
    }
    let mut text = String::from_utf8_lossy(&bytes).to_string();
    if start > 0 {
        if let Some(idx) = text.find('\n') {
            text = text[idx + 1..].to_string();
        }
    }
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(limit);
    lines[start..].join("\n")
}

#[tauri::command]
fn get_backend_log_tail(lines: Option<usize>, state: tauri::State<'_, AppState>) -> String {
    let limit = lines.unwrap_or(120).clamp(1, 500);
    let dir = state
        .backend_log
        .parent()
        .map(Path::to_path_buf)
        .unwrap_or_else(kai_data_dir);
    let backend = tail_of(&state.backend_log, limit);
    let shell = tail_of(&dir.join("shell.log"), limit);
    format!(
        "===== backend.log =====\n{}\n\n===== shell.log =====\n{}",
        if backend.is_empty() { "(empty or missing)" } else { backend.as_str() },
        if shell.is_empty() { "(empty or missing)" } else { shell.as_str() }
    )
}

/// User-triggered recovery from the startup error panel.
#[tauri::command]
fn restart_backend(state: tauri::State<'_, AppState>) -> BackendConnectionInfo {
    shell_log("manual backend restart requested");
    if let Ok(mut guard) = state.child.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
    let outcome = spawn_python_backend(state.port, &state.token);
    state.backend_ready.store(outcome.ready, Ordering::SeqCst);
    if let Ok(mut err) = state.backend_error.lock() {
        *err = outcome.error;
    }
    if let Ok(mut guard) = state.child.lock() {
        *guard = outcome.child;
    }
    if let Ok(mut job) = state._job_handle.lock() {
        *job = outcome.job;
    }
    connection_info(&state)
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

#[cfg(target_os = "windows")]
fn cursor_screen_pos(_win: &tauri::WebviewWindow) -> Option<(i32, i32)> {
    let mut pt = POINT { x: 0, y: 0 };
    unsafe {
        GetCursorPos(&mut pt);
    }
    Some((pt.x, pt.y))
}

#[cfg(not(target_os = "windows"))]
fn cursor_screen_pos(win: &tauri::WebviewWindow) -> Option<(i32, i32)> {
    win.cursor_position()
        .ok()
        .map(|p| (p.x.round() as i32, p.y.round() as i32))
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
            } else if let (Ok(pos), Ok(scale), Some((cx, cy))) =
                (win.outer_position(), win.scale_factor(), cursor_screen_pos(&win))
            {
                let lx = ((cx - pos.x) as f64) / scale;
                let ly = ((cy - pos.y) as f64) / scale;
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
    let dir = kai_data_dir();
    let _ = std::fs::create_dir_all(&dir);
    let path = dir.join("shell.log");
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        use std::io::Write;
        let ts = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "[{}] {}", ts, msg);
    }
}

#[cfg(target_os = "windows")]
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

#[cfg(not(target_os = "windows"))]
fn ensure_single_instance() -> Option<isize> {
    Some(1)
}

#[cfg(target_os = "windows")]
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

#[cfg(not(target_os = "windows"))]
fn wake_existing_main_window() {}

#[tauri::command]
fn open_os_permission_settings(kind: String) -> Result<(), String> {
    let k = kind.trim().to_ascii_lowercase();
    #[cfg(target_os = "windows")]
    {
        let uri = match k.as_str() {
            "sound" | "speaker" | "audio" => "ms-settings:sound",
            "privacy" => "ms-settings:privacy",
            _ => "ms-settings:privacy-microphone",
        };
        Command::new("cmd")
            .args(["/C", "start", "", uri])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| e.to_string())?;
        return Ok(());
    }
    #[cfg(target_os = "macos")]
    {
        let url = match k.as_str() {
            "sound" | "speaker" | "audio" => "x-apple.systempreferences:com.apple.Sound-Settings.extension",
            _ => "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
        };
        Command::new("open")
            .arg(url)
            .spawn()
            .map_err(|e| e.to_string())?;
        return Ok(());
    }
    #[cfg(all(not(target_os = "windows"), not(target_os = "macos")))]
    {
        let _ = k;
        for tool in ["pavucontrol", "gnome-control-center", "systemsettings"] {
            if Command::new(tool).spawn().is_ok() {
                return Ok(());
            }
        }
        return Err("Open your desktop Sound/Privacy settings to manage microphone access.".to_string());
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
    let outcome = spawn_python_backend(port, &token);
    shell_log(&format!(
        "backend spawned={} ready={}",
        outcome.child.is_some(),
        outcome.ready
    ));

    let hit_state = Arc::new(Mutex::new(HitState {
        rects: Vec::new(),
        force_interactive: false,
        companion_visible: true,
    }));

    let state = AppState {
        port,
        token,
        child: Mutex::new(outcome.child),
        _job_handle: Mutex::new(outcome.job),
        backend_ready: AtomicBool::new(outcome.ready),
        backend_error: Mutex::new(outcome.error),
        backend_log: kai_data_dir().join("backend.log"),
        hit_state: hit_state.clone(),
        exiting: AtomicBool::new(false),
        ptt_pressed: AtomicBool::new(false),
    };

    let app = tauri::Builder::default()
        .manage(state)
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            get_backend_connection,
            get_backend_log_tail,
            restart_backend,
            open_main_window,
            open_os_permission_settings,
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
                        post_backend_no_body(st.port, &st.token, "/api/voice/live/toggle");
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
                        post_backend_no_body(st.port, &st.token, "/api/voice/live/toggle");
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

#[cfg(test)]
mod backend_layout_tests {
    use super::*;

    fn temp_root(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("kai-layout-{}-{}", name, std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn touch(path: &Path) {
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, b"x").unwrap();
    }

    #[test]
    fn finds_portable_runtime_without_source_tree() {
        let root = temp_root("runtime");
        let backend = root.join("backend");
        let python = backend.join("runtime").join("python.exe");
        touch(&python);

        let found = find_backend_in_roots(&[root]).expect("portable runtime should be found");
        assert_eq!(found.program, python);
        assert!(found.python_module);
        assert_eq!(found.backend_dir, backend);
    }

    #[test]
    fn prefers_frozen_backend_exe() {
        let root = temp_root("frozen");
        let backend = root.join("backend");
        let frozen = backend.join("kai-backend.exe");
        touch(&frozen);
        touch(&backend.join("runtime").join("python.exe"));

        let found = find_backend_in_roots(&[root]).unwrap();
        assert_eq!(found.program, frozen);
        assert!(!found.python_module);
    }

    #[test]
    fn accepts_root_that_is_already_a_backend_dir() {
        let parent = temp_root("backend-dir");
        let backend = parent.join("backend");
        let python = backend.join("runtime").join("python.exe");
        touch(&python);
        touch(&backend.join("kai_backend").join("__init__.py"));

        let found = find_backend_in_roots(&[backend.clone()]).unwrap();
        assert_eq!(found.backend_dir, backend);
    }

    #[test]
    fn dev_venv_requires_source_tree() {
        let root = temp_root("venv");
        let backend = root.join("backend");
        touch(&backend.join(".venv").join("Scripts").join("python.exe"));

        assert!(find_backend_in_roots(&[root.clone()]).is_none());
        touch(&backend.join("kai_backend").join("__init__.py"));
        assert!(find_backend_in_roots(&[root]).is_some());
    }

    #[test]
    fn warns_when_nothing_exists() {
        let root = temp_root("empty");
        assert!(find_backend_in_roots(&[root]).is_none());
    }
}