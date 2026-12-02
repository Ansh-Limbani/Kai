from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import mss
import win32con
import win32gui
import win32process
from PIL import Image

from ..config import get_app_data_dir
from ..security import SecurityGate, is_shell_command_blocked

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None


def _get_process_name(pid: int) -> str:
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


def list_windows() -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def enum_cb(hwnd: int, _: int) -> bool:
        try:
            if not ctypes.windll.user32.IsWindowVisible(hwnd):
                return True
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            pid = ctypes.wintypes.DWORD(0)
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            minimized = bool(ctypes.windll.user32.IsIconic(hwnd))
            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "pid": int(pid.value),
                    "process": _get_process_name(int(pid.value)),
                    "bounds": {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
                    "minimized": minimized,
                }
            )
        except Exception:
            pass
        return True

    cb = EnumWindowsProc(enum_cb)
    ctypes.windll.user32.EnumWindows(cb, 0)
    return windows


def _find_window(target: str) -> dict[str, Any] | None:
    needle = (target or "").strip().lower()
    if not needle:
        return None
    wins = list_windows()
    for w in wins:
        if w["title"].lower() == needle or w["process"].lower().removesuffix(".exe") == needle:
            return w
    for w in wins:
        if needle in w["title"].lower() or needle in w["process"].lower():
            return w
    return None


def _bring_to_front(hwnd: int) -> None:
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Attach thread input briefly if Windows blocks SetForegroundWindow from background thread
        fg = win32gui.GetForegroundWindow()
        fg_tid, _ = win32process.GetWindowThreadProcessId(fg) if fg else (0, 0)
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if fg_tid and fg_tid != cur_tid:
            ctypes.windll.user32.AttachThreadInput(fg_tid, cur_tid, True)
            try:
                win32gui.SetForegroundWindow(hwnd)
            finally:
                ctypes.windll.user32.AttachThreadInput(fg_tid, cur_tid, False)


async def control_window(
    target: str,
    operation: str,
    *,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    op = (operation or "").strip().lower()
    win = _find_window(target)
    if not win:
        return {"ok": False, "error": f"No visible window matched '{target}'."}
    hwnd = int(win["hwnd"])

    if op == "close":
        decision = await security.request_confirmation(
            tool_name="control_window",
            title=f"Confirm Close Window: {win['title']}",
            description=f"Send close request to window '{win['title']}' ({win['process']}). Unsaved work prompts will still be shown by the app.",
            details=win,
            conversation_id=conversation_id,
        )
        if not decision.get("approved"):
            return {"ok": False, "error": "Window close cancelled by user."}
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return {"ok": True, "window": win["title"], "message": f"Close requested for {win['title']}."}

    if op in ("focus", "switch", "activate"):
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Switched to {win['title']}."}
    if op == "minimize":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        return {"ok": True, "window": win["title"], "message": f"Minimized {win['title']}."}
    if op == "maximize":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        return {"ok": True, "window": win["title"], "message": f"Maximized {win['title']}."}
    if op in ("restore", "show"):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _bring_to_front(hwnd)
        return {"ok": True, "window": win["title"], "message": f"Restored {win['title']}."}

    return {"ok": False, "error": f"Unsupported window operation: {operation}"}


def capture_screenshot(target: str = "desktop", window_title: str | None = None) -> dict[str, Any]:
    out_dir = get_app_data_dir() / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"kai-shot-{int(time.time())}-{uuid.uuid4().hex[:6]}.png"

    try:
        with mss.MSS() as sct:
            if target == "window" and window_title:
                win = _find_window(window_title)
                if not win:
                    return {"ok": False, "error": f"Window not found: {window_title}"}
                b = win["bounds"]
                region = {
                    "left": b["left"],
                    "top": b["top"],
                    "width": max(1, b["right"] - b["left"]),
                    "height": max(1, b["bottom"] - b["top"]),
                }
                raw = sct.grab(region)
            else:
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


def _read_screen_sync(window_title: str | None = None, max_nodes: int = 80) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "UI Automation library is unavailable."}
    with auto.UIAutomationInitializerInThread():
        if window_title:
            win = _find_window(window_title)
            if not win:
                return {"ok": False, "error": f"Window not found: {window_title}"}
            root = auto.ControlFromHandle(int(win["hwnd"]))
            active_title = win["title"]
        else:
            hwnd = win32gui.GetForegroundWindow()
            root = auto.ControlFromHandle(hwnd) if hwnd else auto.GetRootControl()
            active_title = win32gui.GetWindowText(hwnd) if hwnd else "Desktop"

        elements: list[dict[str, Any]] = []
        texts: list[str] = []
        queue: list[tuple[Any, int]] = [(root, 0)]
        visited = 0
        while queue and visited < max_nodes:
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
                        val = (vp.Value or "")[:300]
                except Exception:
                    pass
                if name or val:
                    item: dict[str, Any] = {"type": ctype, "name": name[:160]}
                    if val and val != name:
                        item["value"] = val
                    if rect and rect.width() > 0 and rect.height() > 0:
                        item["bounds"] = [rect.left, rect.top, rect.right, rect.bottom]
                    elements.append(item)
                    if name and name not in texts:
                        texts.append(name[:200])
                if depth < 5:
                    for child in ctrl.GetChildren()[:24]:
                        queue.append((child, depth + 1))
            except Exception:
                continue

        return {
            "ok": True,
            "window_title": active_title,
            "visible_text": "\n".join(texts[:60]),
            "elements": elements[:60],
        }


async def read_screen(window_title: str | None = None) -> dict[str, Any]:
    return await asyncio.to_thread(_read_screen_sync, window_title)


def _click_ui_sync(element_name: str | None, window_title: str | None, x: int | None, y: int | None) -> dict[str, Any]:
    if element_name and auto is not None:
        with auto.UIAutomationInitializerInThread():
            if window_title:
                win = _find_window(window_title)
                root = auto.ControlFromHandle(int(win["hwnd"])) if win else auto.GetRootControl()
            else:
                hwnd = win32gui.GetForegroundWindow()
                root = auto.ControlFromHandle(hwnd) if hwnd else auto.GetRootControl()
            needle = element_name.strip().lower()
            queue = [root]
            visited = 0
            while queue and visited < 150:
                ctrl = queue.pop(0)
                visited += 1
                try:
                    name = (ctrl.Name or "").strip()
                    if name and (name.lower() == needle or needle in name.lower()):
                        try:
                            ip = ctrl.GetInvokePattern()
                            if ip:
                                ip.Invoke()
                                return {"ok": True, "method": "UIA.Invoke", "element": name, "message": f"Activated '{name}'."}
                        except Exception:
                            pass
                        rect = ctrl.BoundingRectangle
                        if rect and rect.width() > 0 and rect.height() > 0:
                            cx = (rect.left + rect.right) // 2
                            cy = (rect.top + rect.bottom) // 2
                            ctypes.windll.user32.SetCursorPos(cx, cy)
                            ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
                            ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
                            return {"ok": True, "method": "UIA.BoundsClick", "element": name, "x": cx, "y": cy, "message": f"Clicked '{name}'."}
                    queue.extend(ctrl.GetChildren()[:20])
                except Exception:
                    continue

    if x is not None and y is not None:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
        ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
        return {"ok": True, "method": "CoordinateClick", "x": int(x), "y": int(y), "message": f"Clicked at ({x}, {y})."}

    return {"ok": False, "error": f"Could not find UI element '{element_name}'."}


async def click_ui_element(
    *,
    element_name: str | None = None,
    window_title: str | None = None,
    x: int | None = None,
    y: int | None = None,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    desc = f"Click UI element '{element_name}'" if element_name else f"Click screen coordinates ({x}, {y})"
    if window_title:
        desc += f" in '{window_title}'"
    decision = await security.request_confirmation(
        tool_name="click_ui_element",
        title="Confirm UI Click",
        description=desc,
        details={"element_name": element_name, "window_title": window_title, "x": x, "y": y},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "UI click cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if win:
            _bring_to_front(int(win["hwnd"]))
            await asyncio.sleep(0.15)
    return await asyncio.to_thread(_click_ui_sync, element_name, window_title, x, y)


def _send_unicode_text(text: str) -> None:
    if auto is not None:
        auto.SendKeys(text, waitTime=0.01)
    else:
        for ch in text:
            vk = ctypes.windll.user32.VkKeyScanW(ord(ch))
            if vk != -1:
                ctypes.windll.user32.keybd_event(vk & 0xFF, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk & 0xFF, 0, 2, 0)


async def type_text_controlled(
    text: str,
    *,
    window_title: str | None = None,
    press_enter: bool = False,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    decision = await security.request_confirmation(
        tool_name="type_text",
        title="Confirm Keyboard Input",
        description=f"Type text into {window_title or 'the active window'} (press_enter={press_enter})",
        details={"text": text, "window_title": window_title, "press_enter": press_enter},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Keyboard typing cancelled by user."}
    if window_title:
        win = _find_window(window_title)
        if not win:
            return {"ok": False, "error": f"Target window '{window_title}' not found."}
        _bring_to_front(int(win["hwnd"]))
        await asyncio.sleep(0.2)

    def _run() -> None:
        if auto is not None:
            with auto.UIAutomationInitializerInThread():
                safe = text.replace("{", "{{}").replace("}", "{}}")
                # Use clipboard paste for reliable multiline/unicode input, preserving formatting
                import win32clipboard

                win32clipboard.OpenClipboard()
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
                finally:
                    win32clipboard.CloseClipboard()
                auto.SendKeys("{Ctrl}v", waitTime=0.02)
                if press_enter:
                    auto.SendKeys("{Enter}", waitTime=0.02)
        else:
            _send_unicode_text(text)

    await asyncio.to_thread(_run)
    return {"ok": True, "message": f"Typed text into {window_title or 'active window'}."}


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
        if win:
            _bring_to_front(int(win["hwnd"]))
            await asyncio.sleep(0.15)

    def _send() -> None:
        if auto is None:
            return
        with auto.UIAutomationInitializerInThread():
            # Convert e.g. "Ctrl+Shift+P" -> "{Ctrl}{Shift}p"
            parts = [p.strip() for p in keys.split("+") if p.strip()]
            seq = ""
            for i, part in enumerate(parts):
                low = part.lower()
                if low in ("ctrl", "control"):
                    seq += "{Ctrl}"
                elif low == "shift":
                    seq += "{Shift}"
                elif low == "alt":
                    seq += "{Alt}"
                elif low in ("win", "windows"):
                    seq += "{Win}"
                elif len(part) == 1:
                    seq += part.lower()
                else:
                    seq += f"{{{part}}}"
            auto.SendKeys(seq, waitTime=0.02)

    await asyncio.to_thread(_send)
    return {"ok": True, "message": f"Pressed shortcut {keys}."}


def scroll_screen(direction: str = "down", amount: int = 4) -> dict[str, Any]:
    delta = 120 * max(1, min(20, int(amount)))
    if direction.strip().lower() == "down":
        delta = -delta
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, delta, 0)
    return {"ok": True, "message": f"Scrolled {direction} by {abs(amount)} steps."}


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
