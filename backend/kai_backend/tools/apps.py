from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..security import SecurityGate, is_shell_command_blocked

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
    "chatgpt": "https://chatgpt.com/",
}

_INSTALLED_APPS_CACHE: tuple[float, list[tuple[str, str]]] = (0.0, [])


def _normalize_name(name: str) -> str:
    n = name.strip().strip('"').rstrip(":").lower()
    if n.startswith("the "):
        n = n[4:].strip()
    if n.endswith(" app"):
        n = n[:-4].strip()
    return n


def _find_start_menu_shortcut(requested: str) -> str | None:
    norm = _normalize_name(requested)
    if not norm:
        return None
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    for root in roots:
        if not root.exists():
            continue
        for dp, _, fns in os.walk(root):
            for fn in fns:
                ext = Path(fn).suffix.lower()
                if ext not in (".lnk", ".url"):
                    continue
                title = _normalize_name(Path(fn).stem)
                if title == norm or norm in title or title in norm:
                    return str(Path(dp) / fn)
    return None


def _get_installed_uwp_apps() -> list[tuple[str, str]]:
    global _INSTALLED_APPS_CACHE
    now = time.time()
    if _INSTALLED_APPS_CACHE[1] and (now - _INSTALLED_APPS_CACHE[0]) < 30:
        return _INSTALLED_APPS_CACHE[1]
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=5,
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
    return []


def _find_uwp_app_id(requested: str) -> str | None:
    norm = _normalize_name(requested)
    if norm in KNOWN_APP_IDS:
        return KNOWN_APP_IDS[norm]
    apps = _get_installed_uwp_apps()
    for name, app_id in apps:
        if _normalize_name(name) == norm:
            return app_id
    for name, app_id in apps:
        an = _normalize_name(name)
        if norm in an or an in norm:
            return app_id
    return None


def open_url(url: str) -> dict[str, Any]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "error": f"Invalid HTTP/HTTPS URL: {url}"}
    if os.name == "nt":
        os.startfile(url.strip())  # type: ignore[attr-defined]
    return {"ok": True, "url": url.strip(), "message": f"Opened {url.strip()}"}


def launch_application(target: str) -> dict[str, Any]:
    raw = target.strip().strip('"')
    norm = _normalize_name(raw)
    if not norm:
        return {"ok": False, "error": "Application name is required."}

    alias = KNOWN_ALIASES.get(norm)
    if alias:
        if alias.startswith(("http://", "https://")):
            return open_url(alias)
        exe = shutil.which(alias)
        if exe:
            subprocess.Popen([exe])
            return {"ok": True, "target": raw, "launched": exe, "message": f"Launched {raw}."}
        if alias == "wt.exe":
            subprocess.Popen(["powershell.exe"])
            return {"ok": True, "target": raw, "launched": "powershell.exe", "message": "Launched PowerShell."}

    if Path(raw).exists():
        os.startfile(raw)  # type: ignore[attr-defined]
        return {"ok": True, "target": raw, "launched": raw, "message": f"Opened {raw}."}

    shortcut = _find_start_menu_shortcut(norm)
    if shortcut:
        os.startfile(shortcut)  # type: ignore[attr-defined]
        return {"ok": True, "target": raw, "launched": shortcut, "message": f"Launched {raw}."}

    app_id = _find_uwp_app_id(norm)
    if app_id:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
        return {"ok": True, "target": raw, "launched": app_id, "message": f"Launched {raw}."}

    which = shutil.which(raw) or shutil.which(f"{norm}.exe")
    if which:
        subprocess.Popen([which])
        return {"ok": True, "target": raw, "launched": which, "message": f"Launched {raw}."}

    return {"ok": False, "error": f"Could not find installed application '{target}'."}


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
