from __future__ import annotations

import asyncio
import ctypes
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import mss
try:
    import win32api
    import win32con
    import win32gui
    import win32process
except ImportError:
    win32api = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    win32process = None  # type: ignore[assignment]
from PIL import Image

from ..config import get_app_data_dir
from ..security import SecurityGate, is_shell_command_blocked
from .app_catalog import clean_app_query, lookup_app_spec, score_name_match
from .ocr import capture_desktop_image, capture_window_image, find_ocr_text_center, ocr_image

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None

_DWMWA_CLOAKED = 14
_NOISE_WINDOW_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "IME",
    "MSCTFIME UI",
    "Windows.UI.Core.CoreWindow",
}
_EXPLORER_WINDOW_CLASSES = {"CabinetWClass", "ExploreWClass"}
_KAI_TITLES = {"kai companion", "kai — desktop ai assistant", "kai - desktop ai assistant"}


if sys.platform == "win32":
    import ctypes.wintypes

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.wintypes.DWORD),
            ("cntUsage", ctypes.wintypes.DWORD),
            ("th32ProcessID", ctypes.wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", ctypes.wintypes.DWORD),
            ("cntThreads", ctypes.wintypes.DWORD),
            ("th32ParentProcessID", ctypes.wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]


def _get_process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(260)
            size = ctypes.wintypes.DWORD(260)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return Path(buf.value).name
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


def list_running_processes() -> list[dict[str, Any]]:
    """Fast zero-subprocess enumeration of all active Windows processes via Toolhelp32."""
    if os.name != "nt":
        return []
    TH32CS_SNAPPROCESS = 0x00000002
    procs: list[dict[str, Any]] = []
    try:
        snap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.wintypes.HANDLE(-1).value:
            return []
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            if ctypes.windll.kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    procs.append(
                        {
                            "pid": int(entry.th32ProcessID),
                            "parent_pid": int(entry.th32ParentProcessID),
                            "name": str(entry.szExeFile),
                        }
                    )
                    if not ctypes.windll.kernel32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            ctypes.windll.kernel32.CloseHandle(snap)
    except Exception:
        pass
    return procs


def _is_window_cloaked(hwnd: int) -> bool:
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.wintypes.HWND(hwnd),
            _DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _get_window_class(hwnd: int) -> str:
    try:
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""


def _resolve_uwp_child_process(hwnd: int, parent_pid: int) -> tuple[int, str]:
    """For ApplicationFrameHost.exe windows, locate the hosted UWP CoreWindow process."""
    found: list[tuple[int, str]] = []
    EnumChildProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def child_cb(ch_hwnd: int, _: int) -> bool:
        try:
            cpid = ctypes.wintypes.DWORD(0)
            ctypes.windll.user32.GetWindowThreadProcessId(ch_hwnd, ctypes.byref(cpid))
            if cpid.value and int(cpid.value) != parent_pid:
                pname = _get_process_name(int(cpid.value))
                if pname and pname.lower() != "applicationframehost.exe":
                    found.append((int(cpid.value), pname))
                    return False
        except Exception:
            pass
        return True

    try:
        ctypes.windll.user32.EnumChildWindows(hwnd, EnumChildProc(child_cb), 0)
    except Exception:
        pass
    return found[0] if found else (parent_pid, "")


def is_kai_window(title: str, process: str) -> bool:
    low_title = (title or "").strip().lower()
    low_proc = (process or "").strip().lower()
    return low_proc == "kai-desktop.exe" or low_title in _KAI_TITLES


def list_windows(*, include_kai: bool = False, include_cloaked: bool = False) -> list[dict[str, Any]]:
    if os.name != "nt" or win32gui is None:
        return []
    windows: list[dict[str, Any]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    fg_hwnd = 0
    try:
        fg_hwnd = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        pass

    def enum_cb(hwnd: int, _: int) -> bool:
        try:
            if not ctypes.windll.user32.IsWindowVisible(hwnd):
                return True
            if not include_cloaked and _is_window_cloaked(hwnd):
                return True
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            class_name = _get_window_class(hwnd)
            if class_name in _NOISE_WINDOW_CLASSES:
                return True
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            if (rect.right - rect.left) <= 1 or (rect.bottom - rect.top) <= 1:
                return True

            pid = ctypes.wintypes.DWORD(0)
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid_int = int(pid.value)
            proc_name = _get_process_name(pid_int)
            if not include_kai and is_kai_window(title, proc_name):
                return True

            real_pid = pid_int
            real_process = proc_name
            if proc_name.lower() == "applicationframehost.exe":
                uwp_pid, uwp_proc = _resolve_uwp_child_process(hwnd, pid_int)
                if uwp_proc:
                    real_pid = uwp_pid
                    real_process = uwp_proc

            minimized = bool(ctypes.windll.user32.IsIconic(hwnd))
            maximized = bool(ctypes.windll.user32.IsZoomed(hwnd))
            state = "minimized" if minimized else ("maximized" if maximized else "normal")

            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "pid": pid_int,
                    "real_pid": real_pid,
                    "process": proc_name,
                    "real_process": real_process,
                    "class_name": class_name,
                    "bounds": {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
                    "minimized": minimized,
                    "maximized": maximized,
                    "state": state,
                    "is_active": int(hwnd) == fg_hwnd,
                    "z_order": len(windows),
                }
            )
        except Exception:
            pass
        return True

    cb = EnumWindowsProc(enum_cb)
    ctypes.windll.user32.EnumWindows(cb, 0)
    return windows


def _score_window(win: dict[str, Any], raw_target: str) -> float:
    cleaned, _ = clean_app_query(raw_target)
    if not cleaned:
        return 0.0
    spec = lookup_app_spec(raw_target)
    title = str(win.get("title", ""))
    proc = str(win.get("process", ""))
    real_proc = str(win.get("real_process", ""))
    class_name = str(win.get("class_name", ""))

    # Guard: never treat Windows desktop/shell explorer process as a File Explorer folder window
    if spec and spec.id == "explorer":
        if class_name in _EXPLORER_WINDOW_CLASSES:
            return 0.98
        if title.strip().lower() == "file explorer":
            return 0.95
        return 0.0

    best = 0.0
    low_title = title.lower()
    low_proc = proc.lower()
    low_real_proc = real_proc.lower()

    if low_title == cleaned or low_proc.removesuffix(".exe") == cleaned or low_real_proc.removesuffix(".exe") == cleaned:
        best = 1.0

    if spec:
        for pname in spec.process_names:
            pn = pname.lower()
            if low_proc == pn or low_real_proc == pn:
                best = max(best, 0.96)
        for tname in spec.window_titles:
            best = max(best, score_name_match(tname, title))

    best = max(
        best,
        score_name_match(cleaned, title),
        score_name_match(cleaned, proc.removesuffix(".exe")),
        score_name_match(cleaned, real_proc.removesuffix(".exe")),
    )
    return best


def _find_windows(target: str) -> list[dict[str, Any]]:
    needle = (target or "").strip()
    if not needle:
        return []
    include_kai = "kai" in needle.lower()
    wins = list_windows(include_kai=include_kai)
    scored: list[tuple[float, dict[str, Any]]] = []
    for w in wins:
        sc = _score_window(w, needle)
        if sc >= 0.65:
            scored.append((sc, w))
    scored.sort(key=lambda item: (-item[0], bool(item[1].get("minimized")), int(item[1].get("z_order", 999))))
    return [w for _, w in scored]


def _find_window(target: str) -> dict[str, Any] | None:
    matches = _find_windows(target)
    return matches[0] if matches else None


def _bring_to_front(hwnd: int) -> bool:
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            fg = win32gui.GetForegroundWindow()
            fg_tid, _ = win32process.GetWindowThreadProcessId(fg) if fg else (0, 0)
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            if fg_tid and fg_tid != cur_tid:
                ctypes.windll.user32.AttachThreadInput(fg_tid, cur_tid, True)
                try:
                    win32gui.SetForegroundWindow(hwnd)
                finally:
                    ctypes.windll.user32.AttachThreadInput(fg_tid, cur_tid, False)
        return True
    except Exception:
        return False


def _is_iconic(hwnd: int) -> bool:
    return bool(ctypes.windll.user32.IsIconic(hwnd))


def _is_zoomed(hwnd: int) -> bool:
    return bool(ctypes.windll.user32.IsZoomed(hwnd))


def _get_monitor_work_area(hwnd: int) -> tuple[int, int, int, int]:
    try:
        hmon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        info = win32api.GetMonitorInfo(hmon)
        return info["Work"]
    except Exception:
        return (0, 0, 1920, 1040)


def _snap_window(hwnd: int, mode: str) -> tuple[bool, str]:
    left, top, right, bottom = _get_monitor_work_area(hwnd)
    w = max(200, right - left)
    h = max(200, bottom - top)

    if _is_iconic(hwnd) or _is_zoomed(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

    if mode in ("snap_left", "left"):
        nx, ny, nw, nh = left, top, w // 2, h
        label = "Snapped left"
    elif mode in ("snap_right", "right"):
        nx, ny, nw, nh = left + (w // 2), top, w - (w // 2), h
        label = "Snapped right"
    elif mode in ("snap_top", "top"):
        nx, ny, nw, nh = left, top, w, h // 2
        label = "Snapped top"
    elif mode in ("snap_bottom", "bottom"):
        nx, ny, nw, nh = left, top + (h // 2), w, h - (h // 2)
        label = "Snapped bottom"
    else:
        nw = int(w * 0.72)
        nh = int(h * 0.78)
        nx = left + (w - nw) // 2
        ny = top + (h - nh) // 2
        label = "Centered"

    win32gui.MoveWindow(hwnd, nx, ny, nw, nh, True)
    _bring_to_front(hwnd)
    return True, label


def _move_window_to_monitor(hwnd: int, monitor_index: int | None) -> tuple[bool, str]:
    monitors = win32api.EnumDisplayMonitors()
    if len(monitors) <= 1:
        return False, "Only one display is currently connected."
    cur_hmon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    cur_idx = 0
    for idx, (hmon, _, _) in enumerate(monitors):
        if int(hmon) == int(cur_hmon):
            cur_idx = idx
            break
    target_idx = ((monitor_index - 1) % len(monitors)) if monitor_index is not None else ((cur_idx + 1) % len(monitors))
    target_hmon = monitors[target_idx][0]
    info = win32api.GetMonitorInfo(target_hmon)
    wl, wt, wr, wb = info["Work"]
    mw = max(300, wr - wl)
    mh = max(300, wb - wt)

    was_max = _is_zoomed(hwnd)
    if _is_iconic(hwnd) or was_max:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    rl, rt, rr, rb = win32gui.GetWindowRect(hwnd)
    cur_w = min(max(320, rr - rl), mw)
    cur_h = min(max(240, rb - rt), mh)
    nx = wl + max(0, (mw - cur_w) // 2)
    ny = wt + max(0, (mh - cur_h) // 2)
    win32gui.MoveWindow(hwnd, nx, ny, cur_w, cur_h, True)
    if was_max:
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    _bring_to_front(hwnd)
    return True, f"Moved to display {target_idx + 1}"


async def control_window(
    target: str,
    operation: str,
    *,
    all_windows: bool = False,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
    monitor_index: int | None = None,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    op = (operation or "").strip().lower().replace(" ", "_").replace("-", "_")
    if op == "minimize_all":
        wins = list_windows(include_kai=False)
        count = 0
        for w in wins:
            if not w["minimized"]:
                win32gui.ShowWindow(int(w["hwnd"]), win32con.SW_MINIMIZE)
                count += 1
        return {"ok": True, "minimized_count": count, "message": f"Minimized {count} open window(s)."}

    if op == "minimize_others" and not (target or "").strip():
        keep_hwnd, keep_title = _resolve_active_non_kai_hwnd()
        if not keep_hwnd:
            return {"ok": False, "error": "No active window found to keep open."}
        minimized_count = 0
        for w in list_windows(include_kai=False):
            wh = int(w["hwnd"])
            if wh != keep_hwnd and not w["minimized"]:
                win32gui.ShowWindow(wh, win32con.SW_MINIMIZE)
                minimized_count += 1
        _bring_to_front(keep_hwnd)
        return {
            "ok": True,
            "window": keep_title,
            "minimized_others": minimized_count,
            "message": f"Focused {keep_title} and minimized {minimized_count} other window(s).",
        }

    matches = _find_windows(target)
    if not matches:
        return {"ok": False, "error": f"No visible window matched '{target}'."}

    targets = matches if all_windows else [matches[0]]
    win = targets[0]
    hwnd = int(win["hwnd"])

    if op == "close":
        title_summary = f"{len(targets)} '{target}' windows" if len(targets) > 1 else win["title"]
        decision = await security.request_confirmation(
            tool_name="control_window",
            title=f"Confirm Close Window: {title_summary}",
            description=(
                f"Send close request to {title_summary} ({win['real_process'] or win['process']}). "
                "Unsaved work prompts will still be shown by the app."
            ),
            details={"windows": [{"hwnd": int(w["hwnd"]), "title": w["title"], "process": w["process"]} for w in targets]},
            conversation_id=conversation_id,
        )
        if not decision.get("approved"):
            return {"ok": False, "error": "Window close cancelled by user."}

        for w in targets:
            try:
                win32gui.PostMessage(int(w["hwnd"]), win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass

        # Verify closure briefly (up to 0.9s) so we report honestly
        closed = 0
        still_open: list[str] = []
        deadline = time.monotonic() + 0.9
        while time.monotonic() < deadline:
            still = [
                w["title"]
                for w in targets
                if win32gui.IsWindow(int(w["hwnd"])) and win32gui.IsWindowVisible(int(w["hwnd"]))
            ]
            if not still:
                still_open = []
                break
            still_open = still
            await asyncio.sleep(0.1)
        closed = len(targets) - len(still_open)

        if still_open and closed == 0:
            _bring_to_front(int(targets[0]["hwnd"]))
            return {
                "ok": False,
                "window": win["title"],
                "still_open": still_open,
                "error": (
                    f"Sent close request to {win['title']}, but it stayed open "
                    "(it may be asking to save changes or hiding to the system tray). "
                    "Use force close if you want to terminate it."
                ),
            }
        if still_open:
            return {
                "ok": True,
                "closed_count": closed,
                "still_open": still_open,
                "message": f"Closed {closed} window(s); {len(still_open)} remained open ({still_open[0]}).",
            }
        return {
            "ok": True,
            "closed_count": closed,
            "window": win["title"],
            "message": f"Closed {title_summary}.",
        }

    if op in ("focus", "switch", "activate"):
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Switched to {win['title']}."}

    if op == "minimize":
        for w in targets:
            win32gui.ShowWindow(int(w["hwnd"]), win32con.SW_MINIMIZE)
        return {"ok": True, "window": win["title"], "count": len(targets), "message": f"Minimized {win['title']}."}

    if op == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Maximized {win['title']}."}

    if op in ("restore", "show"):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Restored {win['title']}."}

    if op in ("snap_left", "left", "snap_right", "right", "snap_top", "top", "snap_bottom", "bottom", "center"):
        ok, label = _snap_window(hwnd, op)
        return {"ok": ok, "window": win["title"], "message": f"{label}: {win['title']}."}

    if op in ("next_monitor", "move_to_monitor"):
        ok, msg = _move_window_to_monitor(hwnd, monitor_index)
        if not ok:
            return {"ok": False, "error": msg}
        return {"ok": True, "window": win["title"], "message": f"{msg}: {win['title']}."}

    if op in ("pin", "always_on_top"):
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE,
        )
        return {"ok": True, "window": win["title"], "message": f"Pinned {win['title']} always on top."}

    if op == "unpin":
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_NOTOPMOST,
            0,
            0,
            0,
            0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE,
        )
        return {"ok": True, "window": win["title"], "message": f"Unpinned {win['title']} from top."}

    if op == "minimize_others":
        keep_hwnds = {int(w["hwnd"]) for w in matches}
        minimized_count = 0
        for w in list_windows(include_kai=False):
            wh = int(w["hwnd"])
            if wh not in keep_hwnds and not w["minimized"]:
                win32gui.ShowWindow(wh, win32con.SW_MINIMIZE)
                minimized_count += 1
        _bring_to_front(hwnd)
        return {
            "ok": True,
            "window": win["title"],
            "minimized_others": minimized_count,
            "message": f"Focused {win['title']} and minimized {minimized_count} other window(s).",
        }

    if op in ("move", "resize"):
        if _is_iconic(hwnd) or _is_zoomed(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        rl, rt, rr, rb = win32gui.GetWindowRect(hwnd)
        nx = rl if x is None else int(x)
        ny = rt if y is None else int(y)
        nw = max(120, rr - rl) if width is None else max(120, int(width))
        nh = max(100, rb - rt) if height is None else max(100, int(height))
        win32gui.MoveWindow(hwnd, nx, ny, nw, nh, True)
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Updated position/size for {win['title']}."}

    return {"ok": False, "error": f"Unsupported window operation: {operation}"}


def capture_screenshot(target: str = "desktop", window_title: str | None = None) -> dict[str, Any]:
    out_dir = get_app_data_dir() / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"kai-shot-{int(time.time())}-{uuid.uuid4().hex[:6]}.png"

    if target == "window" and window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Window not found: {window_title}"}
        hwnd = int(win["hwnd"])
        if win.get("minimized"):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.15)
        img = capture_window_image(hwnd, win["bounds"])
        if img is not None:
            img.save(out_path, format="PNG")
            return {
                "ok": True,
                "path": str(out_path),
                "width": img.width,
                "height": img.height,
                "window_title": win["title"],
                "message": f"Captured screenshot of {win['title']} ({img.width}x{img.height}).",
            }
        return {"ok": False, "error": f"Could not capture window '{win['title']}'."}

    try:
        with mss.MSS() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            img.save(out_path, format="PNG")
            return {
                "ok": True,
                "path": str(out_path),
                "width": raw.width,
                "height": raw.height,
                "message": f"Captured screenshot ({raw.width}x{raw.height}).",
            }
    except Exception as mss_exc:
        try:
            from PIL import ImageGrab

            img = ImageGrab.grab(all_screens=False)
            img.save(out_path, format="PNG")
            return {
                "ok": True,
                "path": str(out_path),
                "width": img.width,
                "height": img.height,
                "message": f"Captured screenshot ({img.width}x{img.height}).",
            }
        except Exception as grab_exc:
            return {
                "ok": False,
                "error": f"Desktop capture unavailable in current session ({mss_exc}; {grab_exc}).",
            }


def _resolve_active_non_kai_hwnd() -> tuple[int, str]:
    hwnd = int(win32gui.GetForegroundWindow() or 0)
    if hwnd:
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        pid = ctypes.wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc = _get_process_name(int(pid.value))
        if not is_kai_window(title, proc):
            return hwnd, title
    # Foreground is KAI itself (user clicked Read screen in KAI) -> pick top non-minimized user window
    for w in list_windows(include_kai=False):
        if not w.get("minimized"):
            return int(w["hwnd"]), str(w["title"])
    return hwnd, (win32gui.GetWindowText(hwnd) if hwnd else "Desktop")


_INTERACTIVE_CONTROL_TYPES = {
    "ButtonControl",
    "EditControl",
    "DocumentControl",
    "ListItemControl",
    "TreeItemControl",
    "TabItemControl",
    "MenuItemControl",
    "HyperlinkControl",
    "ComboBoxControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "SplitButtonControl",
}


def _collect_uia_fast(root: Any, *, max_scan: int = 1200, timeout_sec: float = 2.0) -> list[dict[str, Any]]:
    """Collect deep UIA controls quickly via COM FindAllBuildCache, falling back to deep BFS."""
    if auto is None or root is None:
        return []

    records: list[dict[str, Any]] = []
    try:
        from uiautomation import uiautomation as u

        if hasattr(root, "Element") and root.Element is not None:
            client = u._AutomationClient.instance().IUIAutomation
            conds = [
                client.CreatePropertyCondition(u.PropertyId.ControlTypeProperty, ct)
                for ct in (
                    u.ControlType.ButtonControl,
                    u.ControlType.EditControl,
                    u.ControlType.DocumentControl,
                    u.ControlType.TextControl,
                    u.ControlType.ListItemControl,
                    u.ControlType.TreeItemControl,
                    u.ControlType.TabItemControl,
                    u.ControlType.MenuItemControl,
                    u.ControlType.HyperlinkControl,
                    u.ControlType.ComboBoxControl,
                    u.ControlType.CheckBoxControl,
                    u.ControlType.RadioButtonControl,
                )
            ]
            conds.append(client.CreatePropertyCondition(u.PropertyId.IsKeyboardFocusableProperty, True))
            conds.append(client.CreateNotCondition(client.CreatePropertyCondition(u.PropertyId.NameProperty, "")))
            combined = conds[0]
            for c in conds[1:]:
                combined = client.CreateOrCondition(combined, c)

            cache = client.CreateCacheRequest()
            cache.TreeScope = 1  # TreeScope_Element
            for prop in (
                u.PropertyId.NameProperty,
                u.PropertyId.ControlTypeProperty,
                u.PropertyId.BoundingRectangleProperty,
                u.PropertyId.IsOffscreenProperty,
                u.PropertyId.IsEnabledProperty,
                u.PropertyId.IsKeyboardFocusableProperty,
                u.PropertyId.HasKeyboardFocusProperty,
                u.PropertyId.HelpTextProperty,
                u.PropertyId.AriaRoleProperty,
                u.PropertyId.AutomationIdProperty,
                u.PropertyId.ValueValueProperty,
                u.PropertyId.LegacyIAccessibleNameProperty,
                u.PropertyId.LegacyIAccessibleValueProperty,
            ):
                cache.AddProperty(prop)

            arr = root.Element.FindAllBuildCache(4, combined, cache)  # TreeScope_Descendants = 4
            count = min(int(arr.Length), max_scan)
            deadline = time.monotonic() + timeout_sec
            for i in range(count):
                if i % 50 == 0 and time.monotonic() > deadline:
                    break
                try:
                    item = arr.GetElement(i)
                    ct_id = item.CachedControlType
                    ctype = u.ControlTypeNames.get(ct_id, str(ct_id))
                    name = str(item.CachedName or "").strip()
                    help_text = str(item.CachedHelpText or "").strip()
                    legacy_name = ""
                    val = ""
                    try:
                        v = item.GetCachedPropertyValue(u.PropertyId.ValueValueProperty)
                        if isinstance(v, str):
                            val = v.strip()
                    except Exception:
                        pass
                    try:
                        ln = item.GetCachedPropertyValue(u.PropertyId.LegacyIAccessibleNameProperty)
                        if isinstance(ln, str):
                            legacy_name = ln.strip()
                    except Exception:
                        pass
                    if not val:
                        try:
                            lv = item.GetCachedPropertyValue(u.PropertyId.LegacyIAccessibleValueProperty)
                            if isinstance(lv, str):
                                val = lv.strip()
                        except Exception:
                            pass
                    display_name = name or legacy_name or help_text
                    rect = item.CachedBoundingRectangle
                    w = int(rect.right - rect.left) if rect else 0
                    h = int(rect.bottom - rect.top) if rect else 0
                    is_offscreen = bool(item.CachedIsOffscreen)
                    interactive = ctype in _INTERACTIVE_CONTROL_TYPES or bool(item.CachedIsKeyboardFocusable)
                    if not display_name and not val and ctype not in ("EditControl", "DocumentControl"):
                        continue
                    entry: dict[str, Any] = {
                        "type": ctype,
                        "name": display_name[:220],
                        "interactive": interactive,
                        "offscreen": is_offscreen,
                        "focused": bool(item.CachedHasKeyboardFocus),
                        "enabled": bool(item.CachedIsEnabled),
                        "_element": item,
                    }
                    if val and val != display_name:
                        entry["value"] = val[:400]
                    if help_text and help_text != display_name:
                        entry["help_text"] = help_text[:160]
                    if w > 0 and h > 0:
                        entry["bounds"] = [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]
                        entry["center"] = [int(rect.left + w // 2), int(rect.top + h // 2)]
                    records.append(entry)
                except Exception:
                    continue
            return records
    except Exception:
        records = []

    # Deep BFS fallback (handles non-COM or mocked trees cleanly)
    queue: list[tuple[Any, int]] = [(root, 0)]
    visited = 0
    deadline = time.monotonic() + timeout_sec
    while queue and visited < max_scan and time.monotonic() < deadline:
        ctrl, depth = queue.pop(0)
        visited += 1
        try:
            name = (ctrl.Name or "").strip()
            ctype = ctrl.ControlTypeName or ""
            rect = ctrl.BoundingRectangle
            val = ""
            try:
                vp = ctrl.GetValuePattern()
                if vp:
                    val = (vp.Value or "").strip()[:400]
            except Exception:
                pass
            if not name:
                try:
                    lp = ctrl.GetLegacyIAccessiblePattern()
                    if lp and lp.Name:
                        name = str(lp.Name).strip()
                    if not val and lp and lp.Value:
                        val = str(lp.Value).strip()[:400]
                except Exception:
                    pass
            interactive = ctype in _INTERACTIVE_CONTROL_TYPES
            if name or val or ctype in ("EditControl", "DocumentControl"):
                entry = {
                    "type": ctype,
                    "name": name[:220],
                    "interactive": interactive,
                    "offscreen": False,
                    "focused": False,
                    "enabled": True,
                    "_ctrl": ctrl,
                }
                if val and val != name:
                    entry["value"] = val
                if rect and rect.width() > 0 and rect.height() > 0:
                    entry["bounds"] = [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]
                    entry["center"] = [int((rect.left + rect.right) // 2), int((rect.top + rect.bottom) // 2)]
                records.append(entry)
            if depth < 20:
                for child in ctrl.GetChildren()[:60]:
                    queue.append((child, depth + 1))
        except Exception:
            continue
    return records


def _serialize_uia_item(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def _resolve_target_window(window_title: str | None) -> tuple[dict[str, Any] | None, int, str]:
    if window_title:
        win = _find_window(window_title)
        if not win:
            return None, 0, ""
        hwnd = int(win["hwnd"])
        if win.get("minimized"):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.18)
        return win, hwnd, str(win["title"])
    hwnd, active_title = _resolve_active_non_kai_hwnd()
    return None, hwnd, (active_title or "Desktop")


def _enumerate_child_hwnds(hwnd: int, limit: int = 8) -> list[int]:
    if win32gui is None or not isinstance(hwnd, int) or hwnd <= 0:
        return []
    children: list[int] = []
    seen: set[int] = {hwnd}

    def _cb(child_hwnd: int, _: Any) -> bool:
        if len(children) >= limit:
            return False
        ch = int(child_hwnd)
        if ch > 0 and ch not in seen:
            seen.add(ch)
            try:
                cls_name = str(win32gui.GetClassName(ch) or "")
            except Exception:
                cls_name = ""
            # Prioritize Chromium/WebView2/CoreWindow/DirectUI hosts over static containers
            if any(k in cls_name for k in ("Chrome_WidgetWin", "Windows.UI.Core", "DirectUI", "Mozilla", "WebView", "RenderWidget")):
                children.insert(0, ch)
            else:
                children.append(ch)
        return True

    try:
        win32gui.EnumChildWindows(hwnd, _cb, None)
    except Exception:
        return []
    return children[:limit]


def _collect_window_uia_items(
    root: Any,
    hwnd: int,
    *,
    cls_name: str = "",
    max_scan: int = 1400,
    timeout_sec: float = 2.0,
) -> list[dict[str, Any]]:
    raw_items = _collect_uia_fast(root, max_scan=max_scan, timeout_sec=timeout_sec)

    # Electron/Chromium/UWP apps sometimes lazily populate UIA on first touch; retry briefly if sparse
    if hwnd and len(raw_items) < 6 and any(k in cls_name for k in ("Chrome_WidgetWin", "Mozilla", "ApplicationFrame")):
        time.sleep(0.18)
        raw_items = _collect_uia_fast(root, max_scan=max_scan, timeout_sec=timeout_sec)

    # UWP ApplicationFrameHost / embedded WebView2 often isolates accessibility trees in child HWNDs
    if auto is not None and hwnd and len(raw_items) < 6:
        seen_keys: set[tuple[str, str, tuple[int, ...]]] = {
            (str(it.get("type") or ""), str(it.get("name") or ""), tuple(it.get("bounds") or ()))
            for it in raw_items
        }
        for child_hwnd in _enumerate_child_hwnds(hwnd, limit=6):
            try:
                c_root = auto.ControlFromHandle(child_hwnd)
                if not c_root:
                    continue
                c_items = _collect_uia_fast(c_root, max_scan=800, timeout_sec=1.2)
                for it in c_items:
                    key = (str(it.get("type") or ""), str(it.get("name") or ""), tuple(it.get("bounds") or ()))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        raw_items.append(it)
            except Exception:
                continue
            if len(raw_items) >= 40:
                break
    return raw_items


def _read_screen_sync(
    window_title: str | None = None,
    max_nodes: int = 120,
    include_ocr: bool = False,
) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "UI Automation library is unavailable."}
    with auto.UIAutomationInitializerInThread():
        win, hwnd, active_title = _resolve_target_window(window_title)
        if window_title and not win:
            return {"ok": False, "error": f"Window not found: {window_title}"}

        root = auto.ControlFromHandle(hwnd) if hwnd else auto.GetRootControl()
        cls_name = str(win.get("class_name") if win else (_get_window_class(hwnd) if isinstance(hwnd, int) and hwnd > 0 else "") or "")
        raw_items = _collect_window_uia_items(root, hwnd, cls_name=cls_name, max_scan=1400, timeout_sec=2.0)

        # Prefer visible on-screen elements first, keeping offscreen only if visible is empty
        visible_items = [it for it in raw_items if not it.get("offscreen")]
        pool = visible_items if visible_items else raw_items

        interactive_list: list[dict[str, Any]] = []
        elements_out: list[dict[str, Any]] = []
        texts: list[str] = []
        seen_text: set[str] = set()
        focused_element: dict[str, Any] | None = None

        for it in pool:
            clean = _serialize_uia_item(it)
            if focused_element is None and clean.get("focused"):
                focused_element = clean
            name = clean.get("name", "")
            val = clean.get("value", "")
            if clean.get("interactive") and len(interactive_list) < 60:
                interactive_list.append(clean)
            if len(elements_out) < max_nodes:
                elements_out.append(clean)
            for txt in (name, val):
                t = str(txt or "").strip()
                if t and t not in seen_text:
                    seen_text.add(t)
                    texts.append(t[:300])

        # Ensure all interactive controls (including deep inputs) appear in elements_out
        if interactive_list:
            existing_ids = {id(x) for x in elements_out}
            for inter in interactive_list:
                if len(elements_out) >= max_nodes + 30:
                    break
                if inter not in elements_out and id(inter) not in existing_ids:
                    elements_out.append(inter)

        joined_text = "\n".join(texts[:120])
        ocr_text = ""
        ocr_words: list[dict[str, Any]] = []

        need_ocr = include_ocr or (hwnd != 0 and (len(texts) < 8 or len(joined_text) < 120))
        if need_ocr:
            bounds = win.get("bounds") if win else None
            if hwnd and not bounds:
                try:
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    bounds = {"left": l, "top": t, "right": r, "bottom": b}
                except Exception:
                    bounds = None
            img = capture_window_image(hwnd, bounds) if hwnd else capture_desktop_image()
            if img is not None:
                ox = int(bounds["left"]) if bounds else 0
                oy = int(bounds["top"]) if bounds else 0
                ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                if ocr_res.get("ok"):
                    ocr_text = str(ocr_res.get("text") or "").strip()
                    ocr_words = list(ocr_res.get("words") or [])[:120]
                    if ocr_text and (len(texts) < 8 or len(joined_text) < 120):
                        for ln in ocr_res.get("lines") or []:
                            ln_s = str(ln).strip()
                            if ln_s and ln_s not in seen_text:
                                seen_text.add(ln_s)
                                texts.append(ln_s[:300])
                        joined_text = "\n".join(texts[:140])

        result: dict[str, Any] = {
            "ok": True,
            "window_title": active_title,
            "visible_text": joined_text,
            "elements": elements_out[:max_nodes],
            "interactive_elements": interactive_list[:50],
            "element_count": len(raw_items),
        }
        if focused_element is not None:
            result["focused_element"] = focused_element
        if ocr_text:
            result["ocr_text"] = ocr_text[:4000]
            result["ocr_word_count"] = len(ocr_words)
        return result


async def read_screen(window_title: str | None = None, include_ocr: bool = False) -> dict[str, Any]:
    return await asyncio.to_thread(_read_screen_sync, window_title, 120, include_ocr)


def _perform_click(cx: int, cy: int, *, button: str = "left") -> None:
    btn = (button or "left").strip().lower()
    ctypes.windll.user32.SetCursorPos(int(cx), int(cy))
    time.sleep(0.03)
    if btn == "right":
        ctypes.windll.user32.mouse_event(0x0008, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0010, 0, 0, 0, 0)
    elif btn in ("double", "double_left"):
        for _ in range(2):
            ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
            ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.04)
    else:
        ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)


def _find_best_uia_item(items: list[dict[str, Any]], needle: str, *, prefer_editable: bool = False) -> dict[str, Any] | None:
    q = " ".join((needle or "").strip().lower().split())
    if not q:
        return None
    best_score = 0.0
    best_item: dict[str, Any] | None = None
    for it in items:
        name = str(it.get("name") or "").strip().lower()
        help_t = str(it.get("help_text") or "").strip().lower()
        val = str(it.get("value") or "").strip().lower()
        ctype = str(it.get("type") or "")
        score = 0.0
        for candidate in (name, help_t, val):
            if not candidate:
                continue
            if candidate == q:
                score = max(score, 1.0)
            elif candidate.startswith(q):
                score = max(score, 0.90)
            elif q in candidate:
                score = max(score, 0.76)
        if score == 0.0:
            continue
        if it.get("interactive"):
            score += 0.12
        if prefer_editable and ctype in ("EditControl", "DocumentControl"):
            score += 0.18
        if not it.get("offscreen") and it.get("bounds"):
            score += 0.08
        if not it.get("enabled", True):
            score -= 0.25
        if score > best_score:
            best_score = score
            best_item = it
    return best_item


def _activate_uia_item(
    item: dict[str, Any],
    *,
    focus_only: bool = False,
    button: str = "left",
) -> tuple[bool, str, tuple[int, int] | None]:
    ctrl = item.get("_ctrl")
    if ctrl is None and item.get("_element") is not None and auto is not None:
        try:
            ctrl = auto.Control.CreateControlFromElement(item["_element"])
        except Exception:
            ctrl = None

    if ctrl is not None:
        try:
            sp = ctrl.GetScrollItemPattern()
            if sp:
                sp.ScrollIntoView()
                time.sleep(0.05)
        except Exception:
            pass

    bounds = item.get("bounds")
    ctype = str(item.get("type") or "")
    btn = (button or "left").strip().lower()

    # For text inputs (Edit/Document), or any visible interactive widget, clicking center + SetFocus works reliably in Electron
    if bounds and len(bounds) == 4 and (bounds[2] - bounds[0]) > 0 and (bounds[3] - bounds[1]) > 0:
        cx = (bounds[0] + bounds[2]) // 2
        cy = (bounds[1] + bounds[3]) // 2
        _perform_click(cx, cy, button=btn)
        if ctrl is not None and btn == "left":
            try:
                ctrl.SetFocus()
            except Exception:
                pass
        return True, f"UIA.BoundsClick({btn})" if btn != "left" else "UIA.BoundsClick", (cx, cy)

    if ctrl is not None and btn == "left":
        if focus_only or ctype in ("EditControl", "DocumentControl"):
            try:
                ctrl.SetFocus()
                return True, "UIA.SetFocus", None
            except Exception:
                pass
        try:
            ip = ctrl.GetInvokePattern()
            if ip:
                ip.Invoke()
                return True, "UIA.Invoke", None
        except Exception:
            pass
        try:
            sp = ctrl.GetSelectionItemPattern()
            if sp:
                sp.Select()
                return True, "UIA.Select", None
        except Exception:
            pass

    return False, "NoActivatableBoundsOrPattern", None


def _click_ui_sync(
    element_name: str | None,
    window_title: str | None,
    x: int | None,
    y: int | None,
    *,
    prefer_editable: bool = False,
    button: str = "left",
    scroll_to_find: bool = False,
) -> dict[str, Any]:
    btn = (button or "left").strip().lower()
    if element_name and auto is not None:
        with auto.UIAutomationInitializerInThread():
            win, hwnd, _ = _resolve_target_window(window_title)
            if hwnd:
                _bring_to_front(hwnd)
                time.sleep(0.12)
            root = auto.ControlFromHandle(hwnd) if hwnd else auto.GetRootControl()
            cls_name = str(win.get("class_name") if win else (_get_window_class(hwnd) if isinstance(hwnd, int) and hwnd > 0 else "") or "")

            def _try_find_and_click() -> dict[str, Any] | None:
                items = _collect_window_uia_items(root, hwnd, cls_name=cls_name, max_scan=1600, timeout_sec=2.2)
                best = _find_best_uia_item(items, element_name, prefer_editable=prefer_editable)
                if best is not None:
                    ok, method, coords = _activate_uia_item(best, focus_only=prefer_editable, button=btn)
                    if ok:
                        res: dict[str, Any] = {
                            "ok": True,
                            "method": method,
                            "button": btn,
                            "element": best.get("name") or element_name,
                            "message": f"Clicked '{best.get('name') or element_name}' ({btn})." if btn != "left" else f"Clicked '{best.get('name') or element_name}'.",
                        }
                        if coords:
                            res["x"], res["y"] = coords
                        return res

                # Fallback: Windows OCR word-level click inside target window
                if hwnd:
                    bounds = win.get("bounds") if win else None
                    if not bounds:
                        try:
                            l, t, r, b = win32gui.GetWindowRect(hwnd)
                            bounds = {"left": l, "top": t, "right": r, "bottom": b}
                        except Exception:
                            bounds = None
                    img = capture_window_image(hwnd, bounds)
                    if img is not None:
                        ox = int(bounds["left"]) if bounds else 0
                        oy = int(bounds["top"]) if bounds else 0
                        ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                        hit = find_ocr_text_center(ocr_res, element_name)
                        if hit:
                            cx, cy, matched_text = hit
                            _perform_click(cx, cy, button=btn)
                            return {
                                "ok": True,
                                "method": f"OCR.BoundsClick({btn})" if btn != "left" else "OCR.BoundsClick",
                                "button": btn,
                                "element": matched_text,
                                "x": cx,
                                "y": cy,
                                "message": f"Clicked '{matched_text}' via visual OCR.",
                            }
                return None

            hit_res = _try_find_and_click()
            if hit_res is not None:
                return hit_res

            if scroll_to_find and hwnd:
                bounds = win.get("bounds") if win else None
                if bounds:
                    cx = (int(bounds["left"]) + int(bounds["right"])) // 2
                    cy = (int(bounds["top"]) + int(bounds["bottom"])) // 2
                else:
                    cx, cy = None, None
                for _ in range(3):
                    if cx is not None and cy is not None:
                        ctypes.windll.user32.SetCursorPos(cx, cy)
                    ctypes.windll.user32.mouse_event(0x0800, 0, 0, -480, 0)
                    time.sleep(0.22)
                    hit_res = _try_find_and_click()
                    if hit_res is not None:
                        return hit_res

    if x is not None and y is not None:
        _perform_click(int(x), int(y), button=btn)
        return {
            "ok": True,
            "method": f"CoordinateClick({btn})" if btn != "left" else "CoordinateClick",
            "button": btn,
            "x": int(x),
            "y": int(y),
            "message": f"Clicked at ({x}, {y}) ({btn})." if btn != "left" else f"Clicked at ({x}, {y}).",
        }

    return {"ok": False, "error": f"Could not find UI element '{element_name}'."}


async def click_ui_element(
    *,
    element_name: str | None = None,
    window_title: str | None = None,
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    scroll_to_find: bool = False,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    btn = (button or "left").strip().lower()
    if btn not in ("left", "right", "double", "double_left"):
        btn = "left"
    verb = "Right-click" if btn == "right" else ("Double-click" if btn in ("double", "double_left") else "Click")
    desc = f"{verb} UI element '{element_name}'" if element_name else f"{verb} screen coordinates ({x}, {y})"
    if window_title:
        desc += f" in '{window_title}'"
    decision = await security.request_confirmation(
        tool_name="click_ui_element",
        title=f"Confirm {verb}",
        description=desc,
        details={"element_name": element_name, "window_title": window_title, "x": x, "y": y, "button": btn, "scroll_to_find": scroll_to_find},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "UI click cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        if win.get("minimized"):
            win32gui.ShowWindow(int(win["hwnd"]), win32con.SW_RESTORE)
        _bring_to_front(int(win["hwnd"]))
        await asyncio.sleep(0.18)
    if btn == "left" and not scroll_to_find:
        return await asyncio.to_thread(_click_ui_sync, element_name, window_title, x, y)
    return await asyncio.to_thread(_click_ui_sync, element_name, window_title, x, y, button=btn, scroll_to_find=scroll_to_find)


def _send_unicode_text(text: str) -> None:
    if auto is not None:
        auto.SendKeys(text, waitTime=0.01)
    else:
        for ch in text:
            vk = ctypes.windll.user32.VkKeyScanW(ord(ch))
            if vk != -1:
                ctypes.windll.user32.keybd_event(vk & 0xFF, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk & 0xFF, 0, 2, 0)


def _paste_text_sync(text: str, *, clear_first: bool = False, press_enter: bool = False) -> None:
    if auto is not None:
        with auto.UIAutomationInitializerInThread():
            import win32clipboard

            copied = False
            for _ in range(5):
                try:
                    win32clipboard.OpenClipboard()
                    try:
                        win32clipboard.EmptyClipboard()
                        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
                    finally:
                        win32clipboard.CloseClipboard()
                    copied = True
                    break
                except Exception:
                    time.sleep(0.025)
            if clear_first:
                auto.SendKeys("{Ctrl}a", waitTime=0.02)
                time.sleep(0.04)
            if copied:
                auto.SendKeys("{Ctrl}v", waitTime=0.02)
            else:
                _send_unicode_text(text)
            if press_enter:
                time.sleep(0.08)
                auto.SendKeys("{Enter}", waitTime=0.02)
    else:
        _send_unicode_text(text)
        if press_enter and os.name == "nt":
            time.sleep(0.06)
            ctypes.windll.user32.keybd_event(0x0D, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x0D, 0, 2, 0)


async def type_text_controlled(
    text: str,
    *,
    window_title: str | None = None,
    target_element: str | None = None,
    clear_first: bool = False,
    press_enter: bool = False,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    target_desc = f"'{target_element}' in {window_title or 'active window'}" if target_element else (window_title or "the active window")
    decision = await security.request_confirmation(
        tool_name="type_text",
        title="Confirm Keyboard Input",
        description=f"Type text into {target_desc} (press_enter={press_enter})",
        details={"text": text, "window_title": window_title, "target_element": target_element, "press_enter": press_enter},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Keyboard typing cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        if win.get("minimized"):
            win32gui.ShowWindow(int(win["hwnd"]), win32con.SW_RESTORE)
        _bring_to_front(int(win["hwnd"]))
        await asyncio.sleep(0.2)
    else:
        hwnd, _ = _resolve_active_non_kai_hwnd()
        if hwnd:
            _bring_to_front(hwnd)
            await asyncio.sleep(0.12)

    if target_element:
        click_res = await asyncio.to_thread(_click_ui_sync, target_element, window_title, None, None, prefer_editable=True)
        if not click_res.get("ok"):
            return {"ok": False, "error": f"Could not focus input field '{target_element}' in '{window_title or 'active window'}'."}
        await asyncio.sleep(0.08)

    await asyncio.to_thread(_paste_text_sync, text, clear_first=clear_first, press_enter=press_enter)
    return {"ok": True, "message": f"Typed text into {target_desc}."}


_SENDKEYS_SPECIAL_ALIASES = {
    "ctrl": "{Ctrl}",
    "control": "{Ctrl}",
    "shift": "{Shift}",
    "alt": "{Alt}",
    "win": "{Win}",
    "windows": "{Win}",
    "enter": "{ENTER}",
    "return": "{ENTER}",
    "esc": "{ESC}",
    "escape": "{ESC}",
    "tab": "{TAB}",
    "space": "{SPACE}",
    "spacebar": "{SPACE}",
    "backspace": "{BACK}",
    "bksp": "{BACK}",
    "back": "{BACK}",
    "del": "{DELETE}",
    "delete": "{DELETE}",
    "ins": "{INSERT}",
    "insert": "{INSERT}",
    "home": "{HOME}",
    "end": "{END}",
    "pageup": "{PAGEUP}",
    "page_up": "{PAGEUP}",
    "pgup": "{PAGEUP}",
    "pagedown": "{PAGEDOWN}",
    "page_down": "{PAGEDOWN}",
    "pgdn": "{PAGEDOWN}",
    "up": "{UP}",
    "down": "{DOWN}",
    "left": "{LEFT}",
    "right": "{RIGHT}",
    "printscreen": "{PRINTSCREEN}",
    "prtsc": "{PRINTSCREEN}",
    "capslock": "{CAPSLOCK}",
}


def _normalize_sendkeys_chord(keys: str) -> str:
    parts = [p.strip() for p in keys.split("+") if p.strip()]
    seq = ""
    for part in parts:
        low = part.lower()
        if low in _SENDKEYS_SPECIAL_ALIASES:
            seq += _SENDKEYS_SPECIAL_ALIASES[low]
        elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
            seq += f"{{F{int(low[1:])}}}"
        elif len(part) == 1:
            seq += part.lower()
        else:
            seq += f"{{{part.upper()}}}"
    return seq


async def press_hotkey_controlled(
    keys: str,
    *,
    window_title: str | None = None,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    decision = await security.request_confirmation(
        tool_name="press_hotkey",
        title="Confirm Hotkey",
        description=f"Send keyboard shortcut '{keys}' to {window_title or 'active window'}",
        details={"keys": keys, "window_title": window_title},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Hotkey cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        if win.get("minimized"):
            win32gui.ShowWindow(int(win["hwnd"]), win32con.SW_RESTORE)
        _bring_to_front(int(win["hwnd"]))
        await asyncio.sleep(0.18)
    else:
        hwnd, _ = _resolve_active_non_kai_hwnd()
        if hwnd:
            _bring_to_front(hwnd)
            await asyncio.sleep(0.1)

    def _send() -> None:
        if auto is None:
            return
        with auto.UIAutomationInitializerInThread():
            seq = _normalize_sendkeys_chord(keys)
            auto.SendKeys(seq, waitTime=0.02)

    await asyncio.to_thread(_send)
    return {"ok": True, "message": f"Pressed shortcut {keys}."}


def scroll_screen(
    direction: str = "down",
    amount: int = 4,
    *,
    window_title: str | None = None,
    x: int | None = None,
    y: int | None = None,
) -> dict[str, Any]:
    d = (direction or "down").strip().lower()
    steps = max(1, min(20, int(amount)))
    if x is not None and y is not None:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
        time.sleep(0.03)
    elif window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        hwnd = int(win["hwnd"])
        if win.get("minimized") and win32gui is not None:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.12)
        _bring_to_front(hwnd)
        time.sleep(0.08)
        bounds = win.get("bounds")
        if bounds:
            cx = (int(bounds["left"]) + int(bounds["right"])) // 2
            cy = (int(bounds["top"]) + int(bounds["bottom"])) // 2
            ctypes.windll.user32.SetCursorPos(cx, cy)
            time.sleep(0.03)

    if d in ("left", "right"):
        hdelta = 120 * steps * (-1 if d == "left" else 1)
        ctypes.windll.user32.mouse_event(0x1000, 0, 0, hdelta, 0)
        return {"ok": True, "message": f"Scrolled {d} by {steps} steps."}

    delta = 120 * steps * (-1 if d == "down" else 1)
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, delta, 0)
    return {"ok": True, "message": f"Scrolled {d} by {steps} steps."}


async def mouse_drag_controlled(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    *,
    button: str = "left",
    window_title: str | None = None,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    btn = (button or "left").strip().lower()
    if btn not in ("left", "right"):
        btn = "left"
    decision = await security.request_confirmation(
        tool_name="mouse_drag",
        title="Confirm Mouse Drag",
        description=f"Drag {btn} mouse button from ({start_x}, {start_y}) to ({end_x}, {end_y})" + (f" in '{window_title}'" if window_title else ""),
        details={"start_x": start_x, "start_y": start_y, "end_x": end_x, "end_y": end_y, "button": btn, "window_title": window_title},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Mouse drag cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        if win.get("minimized"):
            win32gui.ShowWindow(int(win["hwnd"]), win32con.SW_RESTORE)
        _bring_to_front(int(win["hwnd"]))
        await asyncio.sleep(0.15)

    def _drag() -> None:
        sx, sy, ex, ey = int(start_x), int(start_y), int(end_x), int(end_y)
        down_flag = 0x0008 if btn == "right" else 0x0002
        up_flag = 0x0010 if btn == "right" else 0x0004
        ctypes.windll.user32.SetCursorPos(sx, sy)
        time.sleep(0.04)
        ctypes.windll.user32.mouse_event(down_flag, 0, 0, 0, 0)
        time.sleep(0.04)
        steps = 12
        for i in range(1, steps + 1):
            nx = sx + ((ex - sx) * i) // steps
            ny = sy + ((ey - sy) * i) // steps
            ctypes.windll.user32.SetCursorPos(nx, ny)
            time.sleep(0.015)
        ctypes.windll.user32.mouse_event(up_flag, 0, 0, 0, 0)

    await asyncio.to_thread(_drag)
    return {"ok": True, "from": [int(start_x), int(start_y)], "to": [int(end_x), int(end_y)], "button": btn, "message": f"Dragged from ({start_x}, {start_y}) to ({end_x}, {end_y})."}


async def tile_windows(
    left_window: str,
    right_window: str,
    *,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    l_win = _find_window(left_window)
    r_win = _find_window(right_window)
    if not l_win:
        return {"ok": False, "error": f"Left window not found: {left_window}"}
    if not r_win:
        return {"ok": False, "error": f"Right window not found: {right_window}"}

    decision = await security.request_confirmation(
        tool_name="tile_windows",
        title="Confirm Split-Screen Layout",
        description=f"Tile '{l_win['title']}' (left) and '{r_win['title']}' (right) side-by-side.",
        details={"left_window": l_win["title"], "right_window": r_win["title"]},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Split-screen tiling cancelled by user."}

    def _apply() -> dict[str, Any]:
        lh = int(l_win["hwnd"])
        rh = int(r_win["hwnd"])
        ok_l, msg_l = _snap_window(lh, "left")
        ok_r, msg_r = _snap_window(rh, "right")
        _bring_to_front(rh)
        _bring_to_front(lh)
        return {
            "ok": bool(ok_l and ok_r),
            "left_window": l_win["title"],
            "right_window": r_win["title"],
            "message": f"Tiled '{l_win['title']}' ({msg_l}) and '{r_win['title']}' ({msg_r}) side-by-side.",
        }

    return await asyncio.to_thread(_apply)


async def run_shell_command_controlled(
    command: str,
    working_dir: str | None = None,
    *,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    if is_shell_command_blocked(command):
        return {"ok": False, "error": "Command is blocked by KAI safety rules."}
    cwd = str(Path(working_dir).resolve()) if working_dir and Path(working_dir).exists() else str(Path.home())
    decision = await security.request_confirmation(
        tool_name="run_shell_command",
        title="Confirm Shell Command",
        description=f"Run PowerShell/CMD in {cwd}: {command}",
        details={"command": command, "working_dir": cwd},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Shell command cancelled by user."}

    def _exec() -> dict[str, Any]:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        combined = out if out else err
        if len(combined) > 3000:
            combined = combined[:3000] + "\n... [truncated]"
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": combined,
            "message": "Command completed." if proc.returncode == 0 else f"Command failed (exit {proc.returncode}).",
        }

    return await asyncio.to_thread(_exec)


async def wait_seconds(seconds: float = 2.0, *, security: SecurityGate | None = None) -> dict[str, Any]:
    clamped = max(0.2, min(15.0, float(seconds)))
    end = time.monotonic() + clamped
    while time.monotonic() < end:
        if security is not None and security.emergency_stop_event.is_set():
            return {"ok": False, "error": "Wait cancelled by emergency stop."}
        await asyncio.sleep(min(0.2, max(0.05, end - time.monotonic())))
    return {"ok": True, "waited_seconds": round(clamped, 2), "message": f"Waited {clamped:.1f}s."}
