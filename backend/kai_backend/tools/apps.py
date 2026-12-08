from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]

try:
    import win32gui
except ImportError:
    win32gui = None  # type: ignore[assignment]

from ..security import SecurityGate, is_shell_command_blocked
from .app_catalog import AppSpec, clean_app_query, lookup_app_spec, score_name_match
from .computer_control import (
    _bring_to_front,
    _find_windows,
    list_running_processes,
    list_windows,
)

# Backwards-compatible dictionaries kept for inspection/imports
KNOWN_APP_IDS: dict[str, str] = {
    "antigravity": "Google.AntigravityIDE",
    "google antigravity": "Google.AntigravityIDE",
    "whatsapp": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
    "calculator": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
    "notepad": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
}

KNOWN_ALIASES: dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "notepad": "notepad.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "powershell.exe",
    "cmd": "cmd.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
}

_PROTECTED_PROCESSES = {
    "",
    "[system process]",
    "system",
    "system idle process",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "dwm.exe",
    "winlogon.exe",
    "fontdrvhost.exe",
    "explorer.exe",
    "applicationframehost.exe",
    "kai-desktop.exe",
    "sihost.exe",
    "ctfmon.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "audiodg.exe",
    "searchindexer.exe",
    "securityhealthservice.exe",
    "wmiprvse.exe",
    "dllhost.exe",
    "conhost.exe",
    "backgroundtaskhost.exe",
    "dashost.exe",
    "spoolsv.exe",
    "aggregatorhost.exe",
}

_BACKGROUND_SERVICE_SUFFIXES = (
    "service.exe",
    "svc.exe",
    "helper.exe",
    "broker.exe",
    "crashhandler.exe",
    "updater.exe",
    "agent.exe",
    "daemon.exe",
)

_INSTALLED_APPS_CACHE: tuple[float, list[tuple[str, str]]] = (0.0, [])
_SHORTCUTS_CACHE: tuple[float, list[tuple[str, str]]] = (0.0, [])
_APP_PATHS_CACHE: tuple[float, dict[str, str]] = (0.0, {})
_UNINSTALL_APPS_CACHE: tuple[float, list[tuple[str, str]]] = (0.0, [])


def _normalize_name(name: str) -> str:
    cleaned, _ = clean_app_query(name)
    return cleaned


def _get_shortcut_apps(*, refresh: bool = False) -> list[tuple[str, str]]:
    global _SHORTCUTS_CACHE
    now = time.time()
    if not refresh and _SHORTCUTS_CACHE[1] and (now - _SHORTCUTS_CACHE[0]) < 60:
        return _SHORTCUTS_CACHE[1]

    roots = [
        (Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs", True),
        (Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs", True),
        (Path(os.environ.get("APPDATA", "")) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar", False),
        (Path.home() / "Desktop", False),
        (Path(os.environ.get("PUBLIC", "C:/Users/Public")) / "Desktop", False),
    ]
    found: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    for root, recursive in roots:
        if not root or not root.exists():
            continue
        try:
            if recursive:
                iterator = ((Path(dp) / fn) for dp, _, fns in os.walk(root) for fn in fns)
            else:
                iterator = root.iterdir()
            for item in iterator:
                if not item.is_file():
                    continue
                ext = item.suffix.lower()
                if ext not in (".lnk", ".url", ".appref-ms"):
                    continue
                resolved_str = str(item)
                low_path = resolved_str.lower()
                if low_path in seen_paths:
                    continue
                seen_paths.add(low_path)
                found.append((item.stem, resolved_str))
        except OSError:
            continue

    _SHORTCUTS_CACHE = (now, found)
    return found


def _get_app_paths_exes(*, refresh: bool = False) -> dict[str, str]:
    global _APP_PATHS_CACHE
    if winreg is None:
        return {}
    now = time.time()
    if not refresh and _APP_PATHS_CACHE and _APP_PATHS_CACHE[1] and (now - _APP_PATHS_CACHE[0]) < 60:
        return _APP_PATHS_CACHE[1]

    mapping: dict[str, str] = {}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, idx)
                        idx += 1
                        with winreg.OpenKey(key, sub) as subkey:
                            val, _ = winreg.QueryValueEx(subkey, None)
                            raw_path = os.path.expandvars(str(val or "").strip().strip('"'))
                            if raw_path and Path(raw_path).exists():
                                mapping.setdefault(sub.lower(), raw_path)
                    except OSError:
                        break
        except OSError:
            continue

    # Also include user-installed executables under %LOCALAPPDATA%\Programs (depth <= 2)
    local_programs = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
    if local_programs.exists() and local_programs.is_dir():
        try:
            for app_dir in local_programs.iterdir():
                if not app_dir.is_dir():
                    continue
                for exe in app_dir.glob("*.exe"):
                    low = exe.name.lower()
                    if any(bad in low for bad in ("unins", "update", "crash", "helper", "setup")):
                        continue
                    mapping.setdefault(low, str(exe))
                for sub_dir in app_dir.iterdir():
                    if sub_dir.is_dir() and sub_dir.name.lower() in ("bin", "app", "resources"):
                        for exe in sub_dir.glob("*.exe"):
                            low = exe.name.lower()
                            if any(bad in low for bad in ("unins", "update", "crash", "helper", "setup")):
                                continue
                            mapping.setdefault(low, str(exe))
        except OSError:
            pass

    _APP_PATHS_CACHE = (now, mapping)
    return mapping


def _get_uninstall_registry_apps(*, refresh: bool = False) -> list[tuple[str, str]]:
    """Discover installed Win32 desktop applications via Windows Uninstall registry keys."""
    global _UNINSTALL_APPS_CACHE
    if winreg is None:
        return []
    now = time.time()
    if not refresh and _UNINSTALL_APPS_CACHE and _UNINSTALL_APPS_CACHE[1] and (now - _UNINSTALL_APPS_CACHE[0]) < 90:
        return _UNINSTALL_APPS_CACHE[1]

    found: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    reg_paths = [
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, reg_path in reg_paths:
        try:
            with winreg.OpenKey(hive, reg_path) as key:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, idx)
                        idx += 1
                        with winreg.OpenKey(key, sub) as subkey:
                            try:
                                disp_name = str(winreg.QueryValueEx(subkey, "DisplayName")[0] or "").strip()
                            except OSError:
                                continue
                            if not disp_name or disp_name.lower() in seen_names:
                                continue
                            if any(bad in disp_name.lower() for bad in ("redistributable", "runtime", "sdk ", "kb", "driver", "update for")):
                                continue
                            exe_path: str | None = None
                            try:
                                raw_icon = str(winreg.QueryValueEx(subkey, "DisplayIcon")[0] or "").strip()
                                candidate = raw_icon.split(",", 1)[0].strip().strip('"')
                                candidate = os.path.expandvars(candidate)
                                if candidate.lower().endswith(".exe") and Path(candidate).exists():
                                    low_exe = Path(candidate).name.lower()
                                    if not any(b in low_exe for b in ("unins", "setup", "msiexec")):
                                        exe_path = candidate
                            except OSError:
                                pass
                            if not exe_path:
                                try:
                                    inst_loc = os.path.expandvars(str(winreg.QueryValueEx(subkey, "InstallLocation")[0] or "").strip().strip('"'))
                                    if inst_loc and Path(inst_loc).is_dir():
                                        for exe in Path(inst_loc).glob("*.exe"):
                                            low_exe = exe.name.lower()
                                            if not any(b in low_exe for b in ("unins", "setup", "crash", "helper", "update")):
                                                exe_path = str(exe)
                                                break
                                except OSError:
                                    pass
                            if exe_path:
                                seen_names.add(disp_name.lower())
                                found.append((disp_name, exe_path))
                    except OSError:
                        break
        except OSError:
            continue

    _UNINSTALL_APPS_CACHE = (now, found)
    return found


def _get_installed_uwp_apps(*, refresh: bool = False) -> list[tuple[str, str]]:
    global _INSTALLED_APPS_CACHE
    now = time.time()
    if not refresh and _INSTALLED_APPS_CACHE[1] and (now - _INSTALLED_APPS_CACHE[0]) < 60:
        return _INSTALLED_APPS_CACHE[1]
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            items = data if isinstance(data, list) else [data]
            apps = [(str(i.get("Name", "")), str(i.get("AppID", ""))) for i in items if i.get("Name") and i.get("AppID")]
            _INSTALLED_APPS_CACHE = (now, apps)
            return apps
    except Exception:
        pass
    return _INSTALLED_APPS_CACHE[1] if _INSTALLED_APPS_CACHE[1] else []


def _find_start_menu_shortcut(requested: str) -> str | None:
    best_score = 0.0
    best_path: str | None = None
    for title, path in _get_shortcut_apps():
        sc = score_name_match(requested, title)
        if sc > best_score:
            best_score = sc
            best_path = path
    return best_path if best_score >= 0.72 else None


def _find_uwp_app_id(requested: str) -> str | None:
    norm = _normalize_name(requested)
    apps = _get_installed_uwp_apps()
    if apps:
        best_score = 0.0
        best_id: str | None = None
        spec = lookup_app_spec(norm)
        queries = [norm]
        if spec:
            queries.extend(spec.start_names)
            queries.extend(spec.aliases)
        for name, app_id in apps:
            for q in queries:
                sc = score_name_match(q, name)
                if sc > best_score:
                    best_score = sc
                    best_id = app_id
        if best_id and best_score >= 0.72:
            return best_id
    if norm in KNOWN_APP_IDS:
        return KNOWN_APP_IDS[norm]
    return None


def _find_executable(exe_name: str) -> str | None:
    if not exe_name:
        return None
    which = shutil.which(exe_name)
    if which:
        return which
    app_paths = _get_app_paths_exes()
    low = exe_name.lower()
    if low in app_paths:
        return app_paths[low]
    if not low.endswith(".exe") and f"{low}.exe" in app_paths:
        return app_paths[f"{low}.exe"]
    return None


def _score_candidates(raw: str, spec: AppSpec | None) -> list[tuple[float, str, str, str]]:
    """Return sorted list of (score, kind, display_name, target_value)."""
    cleaned, _ = clean_app_query(raw)
    queries = [cleaned]
    if spec:
        for extra in (*spec.start_names, *spec.aliases):
            if extra.lower() not in queries:
                queries.append(extra.lower())

    candidates: list[tuple[float, str, str, str]] = []

    # 1. Exact / known executables from spec or query
    exe_names: list[str] = []
    if spec:
        exe_names.extend(spec.executables)
    if cleaned:
        exe_names.extend([cleaned, f"{cleaned}.exe"])
    seen_exe: set[str] = set()
    for ename in exe_names:
        if ename.lower() in seen_exe:
            continue
        seen_exe.add(ename.lower())
        found_exe = _find_executable(ename)
        if found_exe:
            sc = 0.99 if spec and ename in spec.executables else score_name_match(cleaned, Path(found_exe).stem)
            if sc >= 0.72 or (spec and ename in spec.executables):
                candidates.append((max(sc, 0.96), "exe", Path(found_exe).name, found_exe))

    # 2. Shortcuts (Start Menu, Desktop, Taskbar)
    for title, path in _get_shortcut_apps():
        best_q_sc = max((score_name_match(q, title) for q in queries), default=0.0)
        if best_q_sc >= 0.72:
            # Slight preference for Start Menu .lnk over duplicate shortcuts
            boost = 0.02 if path.lower().endswith(".lnk") else 0.0
            candidates.append((best_q_sc + boost, "shortcut", title, path))

    # 3. Get-StartApps (UWP / Store / packaged desktop apps like ChatGPT, Claude, Antigravity, WhatsApp)
    for name, app_id in _get_installed_uwp_apps():
        best_q_sc = max((score_name_match(q, name) for q in queries), default=0.0)
        if best_q_sc >= 0.72:
            # Slight preference for WindowsApps / Store / Electron AUMIDs when exact match
            candidates.append((best_q_sc + 0.01, "uwp", name, app_id))

    # 4. App Paths registry fuzzy search
    for exe_key, full_path in _get_app_paths_exes().items():
        stem = exe_key.removesuffix(".exe")
        best_q_sc = max((score_name_match(q, stem) for q in queries), default=0.0)
        if best_q_sc >= 0.75:
            candidates.append((best_q_sc, "exe", exe_key, full_path))

    # 5. Windows Uninstall registry installed desktop apps
    for disp_name, exe_path in _get_uninstall_registry_apps():
        best_q_sc = max((score_name_match(q, disp_name) for q in queries), default=0.0)
        if best_q_sc >= 0.74:
            candidates.append((best_q_sc, "exe", disp_name, exe_path))

    # 5. Legacy fallback AppID / terminal fallback
    if spec and spec.id == "terminal" and not candidates:
        ps = shutil.which("powershell.exe")
        if ps:
            candidates.append((0.80, "exe", "powershell.exe", ps))
    if not candidates and cleaned in KNOWN_APP_IDS:
        candidates.append((0.85, "uwp", cleaned, KNOWN_APP_IDS[cleaned]))

    candidates.sort(key=lambda item: -item[0])
    return candidates


def open_url(url: str) -> dict[str, Any]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "error": f"Invalid HTTP/HTTPS URL: {url}"}
    clean_url = url.strip()
    if os.name == "nt":
        os.startfile(clean_url)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", clean_url])
    else:
        if not webbrowser.open(clean_url):
            opener = shutil.which("xdg-open")
            if opener:
                subprocess.Popen([opener, clean_url])
    return {"ok": True, "url": clean_url, "message": f"Opened {clean_url}"}


def _try_launch_candidate(kind: str, value: str) -> tuple[bool, str]:
    try:
        if kind == "exe":
            proc = subprocess.Popen([value])
            time.sleep(0.12)
            rc = proc.poll()
            if rc is not None and rc != 0:
                return False, f"Process exited immediately with code {rc}."
            return True, ""
        if kind == "shortcut":
            os.startfile(value)  # type: ignore[attr-defined]
            return True, ""
        if kind == "uwp":
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{value}"])
            return True, ""
        if kind == "uri":
            os.startfile(value)  # type: ignore[attr-defined]
            return True, ""
    except OSError as exc:
        return False, str(exc)
    return False, f"Unsupported launch kind: {kind}"


def _find_matching_app_window(cleaned: str, spec: AppSpec | None) -> dict[str, Any] | None:
    wins = _find_windows(cleaned)
    if not wins:
        return None
    if spec and spec.process_names:
        expected = {p.lower() for p in spec.process_names}
        for w in wins:
            p1 = str(w.get("process") or "").lower()
            p2 = str(w.get("real_process") or "").lower()
            if p1 in expected or p2 in expected:
                return w
        return None
    return wins[0]


def find_antigravity_executable() -> str | None:
    """Locate Antigravity.exe via running process, PATH, LocalAppData, or App Paths."""
    import ctypes.wintypes as wt

    for p in list_running_processes():
        if str(p.get("name") or "").lower() == "antigravity.exe":
            try:
                h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(p["pid"]))
                if h:
                    try:
                        buf = ctypes.create_unicode_buffer(520)
                        sz = wt.DWORD(520)
                        if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                            if Path(buf.value).exists():
                                return buf.value
                    finally:
                        ctypes.windll.kernel32.CloseHandle(h)
            except Exception:
                pass
    for candidate_name in ("antigravity", "Antigravity.exe"):
        found = shutil.which(candidate_name)
        if found:
            return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        for rel in (
            Path("Programs/antigravity/Antigravity.exe"),
            Path("Programs/Antigravity/Antigravity.exe"),
            Path("Programs/Antigravity IDE/Antigravity.exe"),
        ):
            cand = Path(local_app) / rel
            if cand.exists():
                return str(cand)
    return _find_executable("Antigravity.exe")


def _resolve_special_folder(raw: str) -> Path | None:
    low = (raw or "").strip().lower().rstrip(".!?")
    folders: dict[str, Path] = {
        "downloads": Path.home() / "Downloads",
        "download": Path.home() / "Downloads",
        "desktop": Path.home() / "Desktop",
        "documents": Path.home() / "Documents",
        "my documents": Path.home() / "Documents",
        "pictures": Path.home() / "Pictures",
        "music": Path.home() / "Music",
        "videos": Path.home() / "Videos",
        "home": Path.home(),
        "c drive": Path("C:/"),
        "d drive": Path("D:/"),
        "e drive": Path("E:/"),
    }
    p = folders.get(low)
    return p if p and p.exists() else None


def _normalize_domain_or_localhost(raw: str) -> str | None:
    txt = (raw or "").strip()
    if not txt or " " in txt:
        return None
    if re.match(r"^(?:localhost|127\.0\.0\.1)(?::\d+)?(?:/.*)?$", txt, re.IGNORECASE):
        return f"http://{txt}"
    if re.match(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+\.(?:com|org|net|io|dev|ai|app|co|in|edu|gov|me|tv|gg)(?::\d+)?(?:/.*)?$", txt, re.IGNORECASE):
        return f"https://{txt}"
    if re.match(r"^[a-z0-9-]+\.(?:com|org|net|io|dev|ai|app|co|in|edu|gov|me|tv|gg)(?::\d+)?(?:/.*)?$", txt, re.IGNORECASE):
        return f"https://{txt}"
    return None


def launch_application(target: str, new_window: bool = False, wait_for_window: float = 0.0) -> dict[str, Any]:
    raw = (target or "").strip().strip('"')
    if not raw:
        return {"ok": False, "error": "Application name is required."}

    # Direct URL or bare domain / localhost
    if raw.lower().startswith(("http://", "https://")):
        return open_url(raw)
    maybe_url = _normalize_domain_or_localhost(raw)
    if maybe_url:
        return open_url(maybe_url)

    # Direct existing local file/directory or special folder
    special = _resolve_special_folder(raw)
    if special is not None:
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", str(special)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(special)])
        else:
            subprocess.Popen([shutil.which("xdg-open") or "xdg-open", str(special)])
        return {"ok": True, "target": raw, "launched": str(special), "message": f"Opened {special}."}

    if Path(raw).exists():
        try:
            if os.name == "nt":
                os.startfile(raw)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", raw])
            else:
                subprocess.Popen([shutil.which("xdg-open") or "xdg-open", raw])
            return {"ok": True, "target": raw, "launched": raw, "message": f"Opened {raw}."}
        except OSError as exc:
            return {"ok": False, "error": f"Failed to open {raw}: {exc}"}

    if os.name != "nt":
        if sys.platform == "darwin":
            proc = subprocess.run(["open", "-a", raw], capture_output=True, text=True)
            if proc.returncode == 0:
                return {"ok": True, "target": raw, "launched": raw, "message": f"Launched {raw}."}
        exe = shutil.which(raw) or shutil.which(raw.lower())
        if exe:
            subprocess.Popen([exe])
            return {"ok": True, "target": raw, "launched": exe, "message": f"Launched {raw}."}

    cleaned, hints = clean_app_query(raw)
    if not cleaned:
        return {"ok": False, "error": "Application name is required."}

    spec = lookup_app_spec(raw)

    # If user explicitly asked for browser/web version and we have a web URL
    if hints["wants_web"] and spec and spec.web_fallback:
        return open_url(spec.web_fallback)

    # Windows Settings URIs (ms-settings:...)
    if spec and spec.uri:
        ok, err = _try_launch_candidate("uri", spec.uri)
        if ok:
            return {"ok": True, "target": raw, "launched": spec.uri, "message": f"Opened {raw}."}
        return {"ok": False, "error": f"Could not open '{raw}': {err}"}

    # Reuse & bring forward an already-running desktop window unless new_window=True
    if not new_window and not hints["wants_new_window"]:
        existing = _find_matching_app_window(cleaned, spec)
        if existing:
            _bring_to_front(int(existing["hwnd"]))
            return {
                "ok": True,
                "already_running": True,
                "target": raw,
                "launched": existing.get("real_process") or existing.get("process") or existing["title"],
                "matched_name": existing["title"],
                "kind": "existing_window",
                "window_title": existing["title"],
                "message": f"Focused {existing['title']}.",
            }

    # Legacy KNOWN_ALIASES override (for tests/simple executables) while preferring desktop discovery
    candidates = _score_candidates(raw, spec)

    # Refresh caches once if nothing found (newly installed app)
    if not candidates:
        _get_shortcut_apps(refresh=True)
        _get_app_paths_exes(refresh=True)
        _get_installed_uwp_apps(refresh=True)
        _get_uninstall_registry_apps(refresh=True)
        candidates = _score_candidates(raw, spec)

    tried: set[tuple[str, str]] = set()
    last_err = ""
    for score, kind, display_name, val in candidates:
        if (kind, val) in tried:
            continue
        tried.add((kind, val))
        ok, err = _try_launch_candidate(kind, val)
        if ok:
            window_title = None
            if not new_window:
                deadline = time.monotonic() + max(0.05, float(wait_for_window))
                while True:
                    matched_win = _find_matching_app_window(cleaned, spec)
                    if matched_win:
                        window_title = matched_win["title"]
                        _bring_to_front(int(matched_win["hwnd"]))
                        break
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.25)
            return {
                "ok": True,
                "target": raw,
                "launched": val,
                "matched_name": display_name,
                "kind": kind,
                "score": round(score, 3),
                "window_title": window_title,
                "message": f"Launched {display_name}." if display_name.lower() != raw.lower() else f"Launched {raw}.",
            }
        last_err = err

    # Legacy alias fallback if custom alias exists
    alias = KNOWN_ALIASES.get(cleaned)
    if alias:
        if alias.startswith(("http://", "https://")):
            return open_url(alias)
        exe = shutil.which(alias)
        if exe:
            ok, err = _try_launch_candidate("exe", exe)
            if ok:
                return {"ok": True, "target": raw, "launched": exe, "message": f"Launched {raw}."}
            last_err = err

    # Web fallback ONLY when no installed desktop app matched (unless user asked specifically for desktop app)
    if spec and spec.web_fallback and not hints["wants_desktop"]:
        return open_url(spec.web_fallback)

    # Provide close suggestions so the AI/user sees what is actually installed
    suggestions = _suggest_installed_apps(cleaned, limit=4)
    err_msg = f"Could not find installed application '{target}'."
    if last_err:
        err_msg = f"Found '{target}' but failed to launch: {last_err}"
    return {"ok": False, "error": err_msg, "suggestions": suggestions}


def _suggest_installed_apps(query: str, limit: int = 4) -> list[str]:
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for name, _ in [*_get_installed_uwp_apps(), *_get_shortcut_apps()]:
        low = name.lower()
        if low in seen:
            continue
        seen.add(low)
        sc = score_name_match(query, name)
        if sc >= 0.45:
            scored.append((sc, name))
    scored.sort(key=lambda item: -item[0])
    return [name for _, name in scored[:limit]]


def list_installed_apps(query: str = "", limit: int = 40) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    for name, app_id in _get_installed_uwp_apps():
        low = name.strip().lower()
        if not low or low in seen:
            continue
        seen.add(low)
        items.append({"name": name.strip(), "source": "start_apps", "target": app_id})

    for title, path in _get_shortcut_apps():
        low = title.strip().lower()
        if not low or low in seen:
            continue
        seen.add(low)
        items.append({"name": title.strip(), "source": "shortcut", "target": path})

    for exe_name, path in _get_app_paths_exes().items():
        stem = exe_name.removesuffix(".exe").strip()
        if not stem or stem.lower() in seen:
            continue
        seen.add(stem.lower())
        items.append({"name": stem, "source": "app_paths", "target": path})

    for disp_name, exe_path in _get_uninstall_registry_apps():
        low = disp_name.strip().lower()
        if not low or low in seen:
            continue
        seen.add(low)
        items.append({"name": disp_name.strip(), "source": "uninstall_registry", "target": exe_path})

    q = (query or "").strip()
    if q:
        spec = lookup_app_spec(q)
        queries = [q]
        if spec:
            queries.extend(spec.start_names)
            queries.extend(spec.aliases)
        ranked: list[tuple[float, dict[str, Any]]] = []
        for it in items:
            sc = max((score_name_match(qq, it["name"]) for qq in queries), default=0.0)
            if sc >= 0.48:
                ranked.append((sc, {**it, "score": round(sc, 3)}))
        ranked.sort(key=lambda x: -x[0])
        matched = [row for _, row in ranked[: max(1, min(limit, 80))]]
        return {"ok": True, "query": q, "apps": matched, "count": len(matched)}

    items.sort(key=lambda x: x["name"].lower())
    sliced = items[: max(1, min(limit, 100))]
    return {"ok": True, "apps": sliced, "count": len(sliced), "total_discovered": len(items)}


def list_running_apps(query: str = "") -> dict[str, Any]:
    windows = list_windows(include_kai=False)
    procs = list_running_processes()
    q_clean, _ = clean_app_query(query)
    spec = lookup_app_spec(query) if q_clean else None

    grouped: dict[str, dict[str, Any]] = {}
    for w in windows:
        proc = (w.get("real_process") or w.get("process") or "unknown").strip()
        key = proc.lower()
        entry = grouped.setdefault(
            key,
            {
                "process": proc,
                "pids": set(),
                "has_window": True,
                "windows": [],
            },
        )
        entry["has_window"] = True
        pid_val = int(w.get("real_pid") or w.get("pid") or 0)
        if pid_val:
            entry["pids"].add(pid_val)
        entry["windows"].append(
            {
                "hwnd": w["hwnd"],
                "title": w["title"],
                "state": w.get("state", "normal"),
                "is_active": bool(w.get("is_active")),
            }
        )

    known_proc_names = {
        pn.lower()
        for spec_item in _get_known_process_names()
        for pn in spec_item
    }

    for p in procs:
        pname = str(p["name"] or "").strip()
        low = pname.lower()
        if not low or low in _PROTECTED_PROCESSES:
            continue
        if not q_clean and low not in known_proc_names and low.endswith(_BACKGROUND_SERVICE_SUFFIXES):
            continue
        entry = grouped.get(low)
        if entry is None:
            entry = {
                "process": pname,
                "pids": set(),
                "has_window": False,
                "windows": [],
            }
            grouped[low] = entry
        entry["pids"].add(int(p["pid"]))

    results: list[dict[str, Any]] = []
    for entry in grouped.values():
        proc = entry["process"]
        stem = proc.lower().removesuffix(".exe")
        if q_clean:
            matched = False
            if spec and proc.lower() in [pn.lower() for pn in spec.process_names]:
                matched = True
            elif score_name_match(q_clean, stem) >= 0.65:
                matched = True
            elif any(score_name_match(q_clean, w["title"]) >= 0.65 for w in entry["windows"]):
                matched = True
            if not matched:
                continue
        results.append(
            {
                "process": proc,
                "pids": sorted(entry["pids"]),
                "has_window": entry["has_window"],
                "is_known_app": proc.lower() in known_proc_names,
                "windows": entry["windows"],
            }
        )

    results.sort(key=lambda r: (not r["has_window"], not r["is_known_app"], r["process"].lower()))
    return {"ok": True, "apps": results[:60], "count": len(results)}


def _get_known_process_names() -> list[tuple[str, ...]]:
    from .app_catalog import APP_SPECS

    return [s.process_names for s in APP_SPECS if s.process_names]


def _matching_process_pids(target: str) -> list[dict[str, Any]]:
    cleaned, _ = clean_app_query(target)
    if not cleaned:
        return []
    spec = lookup_app_spec(target)
    procs = list_running_processes()
    own_pid = os.getpid()
    matches: list[dict[str, Any]] = []

    for p in procs:
        pid = int(p["pid"])
        pname = str(p["name"] or "")
        low = pname.lower()
        if pid <= 4 or pid == own_pid or low in _PROTECTED_PROCESSES:
            continue
        stem = low.removesuffix(".exe")
        matched = False
        if spec and low in [pn.lower() for pn in spec.process_names] and not spec.shell_process:
            matched = True
        elif score_name_match(cleaned, stem) >= 0.78:
            matched = True
        if matched:
            matches.append({"pid": pid, "name": pname})
    return matches


def _pid_exists(pid: int) -> bool:
    for p in list_running_processes():
        if int(p["pid"]) == pid:
            return True
    return False


def _kill_pid(pid: int, *, force: bool) -> bool:
    args = ["taskkill", "/PID", str(pid)]
    if force:
        args.extend(["/T", "/F"])
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True
    except Exception:
        pass
    if force:
        try:
            PROCESS_TERMINATE = 0x0001
            h = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
            if h:
                try:
                    return bool(ctypes.windll.kernel32.TerminateProcess(h, 1))
                finally:
                    ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            pass
    return False


async def close_application(
    target: str,
    *,
    force: bool = False,
    all_windows: bool = True,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    cleaned, _ = clean_app_query(target)
    if not cleaned:
        return {"ok": False, "error": "Application name is required."}

    spec = lookup_app_spec(target)
    win_matches = _find_windows(target)
    proc_matches = [] if (spec and spec.shell_process) else _matching_process_pids(target)

    if not win_matches and not proc_matches:
        return {"ok": False, "error": f"No open window or running application matched '{target}'."}

    target_windows = win_matches if all_windows else [win_matches[0]]
    pid_set: set[int] = {int(p["pid"]) for p in proc_matches}
    if not (spec and spec.shell_process):
        for w in target_windows:
            rpid = int(w.get("real_pid") or w.get("pid") or 0)
            rproc = str(w.get("real_process") or w.get("process") or "").lower()
            if rpid > 4 and rproc not in _PROTECTED_PROCESSES:
                pid_set.add(rpid)

    mode_label = "Force Close" if force else "Close"
    desc_parts: list[str] = []
    if target_windows:
        desc_parts.append(f"{len(target_windows)} window(s) (e.g. '{target_windows[0]['title']}')")
    if pid_set and (force or not target_windows):
        desc_parts.append(f"{len(pid_set)} process(es)")
    desc = f"{mode_label} '{target}' ({', '.join(desc_parts) or 'matching app'})."
    if force:
        desc += " Unsaved work in terminated processes will not be saved."

    decision = await security.request_confirmation(
        tool_name="close_application",
        title=f"Confirm {mode_label}: {target}",
        description=desc,
        details={
            "target": target,
            "force": force,
            "all_windows": all_windows,
            "windows": [w["title"] for w in target_windows],
            "pids": sorted(pid_set),
        },
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": f"Closing '{target}' cancelled by user."}

    # 1. Request graceful close on all matching windows
    closed_windows = 0
    remaining_windows: list[dict[str, Any]] = []
    if target_windows:
        for w in target_windows:
            try:
                win32gui.PostMessage(int(w["hwnd"]), 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            remaining_windows = [
                w
                for w in target_windows
                if win32gui.IsWindow(int(w["hwnd"])) and win32gui.IsWindowVisible(int(w["hwnd"]))
            ]
            if not remaining_windows:
                break
            await asyncio.sleep(0.1)
        closed_windows = len(target_windows) - len(remaining_windows)

    # 2. Terminate processes if force=True or if no visible windows existed (tray/background app)
    terminated_pids: list[int] = []
    remaining_pids = [pid for pid in sorted(pid_set) if _pid_exists(pid)]
    if remaining_pids and (force or not target_windows):
        for pid in remaining_pids:
            if not _pid_exists(pid):
                continue
            _kill_pid(pid, force=force)
        await asyncio.sleep(0.45)
        still_alive = [pid for pid in remaining_pids if _pid_exists(pid)]
        terminated_pids = [pid for pid in remaining_pids if pid not in still_alive]
        remaining_pids = still_alive
        if target_windows:
            remaining_windows = [
                w
                for w in target_windows
                if win32gui.IsWindow(int(w["hwnd"])) and win32gui.IsWindowVisible(int(w["hwnd"]))
            ]
            closed_windows = len(target_windows) - len(remaining_windows)

    # 3. Verify and report accurately
    if remaining_windows and not terminated_pids:
        _bring_to_front(int(remaining_windows[0]["hwnd"]))
        return {
            "ok": False,
            "closed_windows": closed_windows,
            "still_open": [w["title"] for w in remaining_windows],
            "error": (
                f"Sent close request to '{remaining_windows[0]['title']}', but it remained open "
                "(it may be asking to save changes or hiding to tray). Retry with force=true to terminate."
            ),
        }

    if not target_windows and remaining_pids and not terminated_pids:
        return {
            "ok": False,
            "remaining_pids": remaining_pids,
            "error": (
                f"'{target}' is running in the background/tray ({len(remaining_pids)} process(es)) and did not exit gracefully. "
                "Retry with force=true to terminate it."
            ),
        }

    parts: list[str] = []
    if closed_windows:
        parts.append(f"closed {closed_windows} window(s)")
    if terminated_pids:
        parts.append(f"stopped {len(terminated_pids)} process(es)")
    summary = f"Closed {target} ({', '.join(parts) if parts else 'done'})."
    return {
        "ok": True,
        "target": target,
        "closed_windows": closed_windows,
        "terminated_pids": terminated_pids,
        "remaining_pids": remaining_pids,
        "message": summary,
    }


async def launch_terminal(
    working_dir: str | None = None,
    command: str | None = None,
    *,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    cwd = str(Path(working_dir).resolve()) if working_dir and Path(working_dir).exists() else str(Path.home())
    if command:
        if is_shell_command_blocked(command):
            return {"ok": False, "error": "That command is blocked for safety."}
        decision = await security.request_confirmation(
            tool_name="launch_terminal",
            title="Confirm Terminal Launch with Command",
            description=f"Open terminal in {cwd} and run: {command}",
            details={"working_dir": cwd, "command": command},
            conversation_id=conversation_id,
        )
        if not decision.get("approved"):
            return {"ok": False, "error": "Terminal command cancelled by user."}

    if os.name != "nt":
        if sys.platform == "darwin":
            if command:
                subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script "cd {cwd} && {command}"'])
            else:
                subprocess.Popen(["open", "-a", "Terminal", cwd])
            return {"ok": True, "working_dir": cwd, "message": f"Opened Terminal in {cwd}."}
        for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "xterm"):
            t_bin = shutil.which(term)
            if t_bin:
                subprocess.Popen([t_bin], cwd=cwd)
                return {"ok": True, "working_dir": cwd, "message": f"Opened {term} in {cwd}."}
        return {"ok": False, "error": "No supported terminal emulator found."}

    wt = shutil.which("wt.exe")
    if wt:
        args = [wt, "-d", cwd]
        if command:
            args.extend(["powershell.exe", "-NoExit", "-Command", command])
        subprocess.Popen(args)
        return {"ok": True, "working_dir": cwd, "message": f"Opened Windows Terminal in {cwd}."}

    ps = shutil.which("powershell.exe") or "powershell.exe"
    ps_args = [ps, "-NoExit"]
    if command:
        ps_args.extend(["-Command", command])
    subprocess.Popen(ps_args, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    return {"ok": True, "working_dir": cwd, "message": f"Opened PowerShell in {cwd}."}
