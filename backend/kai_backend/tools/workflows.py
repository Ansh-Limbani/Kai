from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any

try:
    import win32con
    import win32gui
except ImportError:
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]

from ..multilingual import expand_recipient_aliases
from ..security import SecurityGate
from ..tasks import TaskManager
from .apps import _find_matching_app_window, launch_application
from .app_catalog import lookup_app_spec
from .computer_control import (
    _activate_uia_item,
    _bring_to_front,
    _click_ui_sync,
    _collect_uia_fast,
    _collect_window_uia_items,
    _find_best_uia_item,
    _find_window,
    _normalize_sendkeys_chord,
    _paste_text_sync,
    _perform_click,
    _read_screen_sync,
    scroll_screen,
)
from .ocr import capture_window_image, find_ocr_text_center, ocr_image


def _scan_window_uia(
    root: Any,
    hwnd: int,
    *,
    cls_name: str = "Chrome_WidgetWin_1",
    max_scan: int = 1800,
    timeout_sec: float = 2.4,
) -> list[dict[str, Any]]:
    items = _collect_uia_fast(root, max_scan=max_scan, timeout_sec=timeout_sec)
    if len(items) < 6 and isinstance(hwnd, int) and hwnd > 0:
        extra = _collect_window_uia_items(root, hwnd, cls_name=cls_name, max_scan=max_scan, timeout_sec=timeout_sec)
        if len(extra) > len(items):
            return extra
    return items

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None


def _get_clipboard_text() -> str:
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
                return str(win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or "")
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass
    return ""


def _set_clipboard_text(text: str) -> None:
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass


def _ensure_desktop_window(app_name: str, timeout_sec: float = 7.0) -> dict[str, Any] | None:
    spec = lookup_app_spec(app_name)
    win = _find_matching_app_window(app_name.lower(), spec)
    if not win:
        launched = launch_application(app_name, new_window=False, wait_for_window=timeout_sec)
        if not launched.get("ok"):
            return None
        win = _find_matching_app_window(app_name.lower(), spec)
        deadline = time.monotonic() + max(1.0, timeout_sec)
        while not win and time.monotonic() < deadline:
            time.sleep(0.25)
            win = _find_matching_app_window(app_name.lower(), spec)
    if win:
        hwnd = int(win["hwnd"])
        if win.get("minimized"):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.2)
        _bring_to_front(hwnd)
        time.sleep(0.25)
    return win


def _find_discord_message_input(items: list[dict[str, Any]], recipient: str) -> dict[str, Any] | None:
    rlow = recipient.strip().lower()
    candidates: list[tuple[float, dict[str, Any]]] = []
    for it in items:
        ctype = str(it.get("type") or "")
        if ctype not in ("EditControl", "DocumentControl"):
            continue
        if it.get("offscreen"):
            continue
        name = str(it.get("name") or "").strip().lower()
        help_t = str(it.get("help_text") or "").strip().lower()
        combined = f"{name} {help_t}"
        if any(bad in combined for bad in ("where would you like to go", "find or start", "search")):
            continue
        score = 0.0
        if "message" in combined:
            score += 3.0
        if rlow and rlow in combined:
            score += 4.0
        if bounds := it.get("bounds"):
            if bounds[3] - bounds[1] >= 18 and bounds[2] - bounds[0] >= 120:
                score += 1.0
        if score > 0:
            candidates.append((score, it))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: -pair[0])
    return candidates[0][1]


def _send_discord_dm_sync(recipient: str, message: str) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "Windows UI Automation is unavailable."}

    win = _ensure_desktop_window("Discord", timeout_sec=8.0)
    if not win:
        return {"ok": False, "error": "Could not open or detect the Discord desktop window."}

    hwnd = int(win["hwnd"])
    rlow = recipient.strip().lower()

    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(hwnd)
        items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
        if len(items) < 6:
            time.sleep(0.3)
            items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)

        cur_title = (win32gui.GetWindowText(hwnd) or "").lower()
        msg_input = _find_discord_message_input(items, recipient)
        already_in_dm = bool(msg_input and (rlow in cur_title or rlow in str(msg_input.get("name") or "").lower()))
        matched_tokens = [rlow]

        if not already_in_dm:
            # 1. Open Discord Quick Switcher (Ctrl+K)
            _bring_to_front(hwnd)
            time.sleep(0.1)
            auto.SendKeys("{Ctrl}k", waitTime=0.04)
            time.sleep(0.35)

            items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
            search_box = _find_best_uia_item(items, "Where would you like to go", prefer_editable=True)
            if search_box is None:
                # Fallback: click "Find or start a conversation" button in Discord Friends/DM sidebar
                btn = _find_best_uia_item(items, "Find or start a conversation")
                if btn is not None:
                    _activate_uia_item(btn)
                    time.sleep(0.3)
                    items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
                    search_box = _find_best_uia_item(items, "Where would you like to go", prefer_editable=True)
                else:
                    # Visual OCR fallback for "Find or start a conversation"
                    bounds = win.get("bounds")
                    img = capture_window_image(hwnd, bounds)
                    if img is not None:
                        ox = int(bounds["left"]) if bounds else 0
                        oy = int(bounds["top"]) if bounds else 0
                        hit = find_ocr_text_center(ocr_image(img, offset_x=ox, offset_y=oy), "Find or start a conversation")
                        if hit:
                            _perform_click(hit[0], hit[1])
                            time.sleep(0.3)
                            items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
                            search_box = _find_best_uia_item(items, "Where would you like to go", prefer_editable=True)

            if search_box is None:
                # Check if any visible EditControl is currently focused (Quick Switcher modal)
                for it in items:
                    if it.get("type") == "EditControl" and it.get("focused") and not it.get("offscreen"):
                        search_box = it
                        break

            if search_box is not None:
                _activate_uia_item(search_box, focus_only=True)
                time.sleep(0.08)

            _paste_text_sync(recipient, clear_first=True, press_enter=False)
            time.sleep(0.6)

            # 2. Verify a matching contact/DM result appears before pressing Enter / clicking
            items_res = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
            matched_result: dict[str, Any] | None = None
            best_score = 0.0
            for it in items_res:
                if it.get("offscreen"):
                    continue
                ctype = str(it.get("type") or "")
                if ctype in ("EditControl", "DocumentControl"):
                    continue
                name = str(it.get("name") or "").strip()
                nlow = name.lower()
                if not nlow or "no results" in nlow or "cannot find" in nlow:
                    continue
                if rlow in nlow:
                    sc = 1.0 if nlow == rlow or f"@{rlow}" in nlow else 0.85
                    if ctype in ("ListItemControl", "ButtonControl", "MenuItemControl", "TreeItemControl"):
                        sc += 0.2
                    if sc > best_score:
                        best_score = sc
                        matched_result = it

            if matched_result is not None:
                for tok in str(matched_result.get("name") or "").lower().replace("@", " ").split():
                    if len(tok) >= 3 and tok not in matched_tokens:
                        matched_tokens.append(tok)
                _activate_uia_item(matched_result)
                time.sleep(0.45)
            else:
                # Verify via visual OCR in the Quick Switcher popup before refusing
                bounds = win.get("bounds")
                img = capture_window_image(hwnd, bounds)
                ocr_hit = None
                visible_lines: list[str] = []
                if img is not None:
                    ox = int(bounds["left"]) if bounds else 0
                    oy = int(bounds["top"]) if bounds else 0
                    ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                    visible_lines = (ocr_res.get("lines") or [])[:20]
                    ocr_hit = find_ocr_text_center(ocr_res, recipient)
                if ocr_hit:
                    _perform_click(ocr_hit[0], ocr_hit[1])
                    time.sleep(0.45)
                else:
                    auto.SendKeys("{Escape}", waitTime=0.02)
                    return {
                        "ok": False,
                        "error": f"Could not find Discord user or DM '{recipient}' in Quick Switcher.",
                        "visible_text_sample": visible_lines[:12],
                    }

            items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
            msg_input = _find_discord_message_input(items, recipient)
            cur_title = (win32gui.GetWindowText(hwnd) or "").lower()

            # Check if we are in a DM or user chat matching recipient
            if msg_input is None:
                # Sometimes Quick Switcher requires pressing Enter after focusing the highlighted row
                auto.SendKeys("{Enter}", waitTime=0.03)
                time.sleep(0.4)
                items = _collect_uia_fast(root, max_scan=1000, timeout_sec=1.4)
                msg_input = _find_discord_message_input(items, recipient)
                cur_title = (win32gui.GetWindowText(hwnd) or "").lower()

            if msg_input is None:
                return {
                    "ok": False,
                    "window_title": win32gui.GetWindowText(hwnd),
                    "error": f"Switched in Discord, but no message input box for '{recipient}' appeared (still on '{win32gui.GetWindowText(hwnd)}').",
                }

        # Verify target DM matches recipient or the matched display name from Quick Switcher
        input_label = str(msg_input.get("name") or "").lower()
        ui_blob = " ".join(str(it.get("name") or "").lower() for it in items[:80])
        if not any(tok in cur_title or tok in input_label or tok in ui_blob for tok in matched_tokens):
            return {
                "ok": False,
                "window_title": win32gui.GetWindowText(hwnd),
                "error": f"Safety check stopped: open Discord chat ('{win32gui.GetWindowText(hwnd)}' / '{msg_input.get('name')}') does not match '{recipient}'.",
            }

        # 3. Focus DM input box and send message
        _activate_uia_item(msg_input, focus_only=True)
        time.sleep(0.1)
        _paste_text_sync(message, clear_first=False, press_enter=True)
        time.sleep(0.35)

        # Verify sent (input cleared or message text visible in chat history)
        items_after = _collect_uia_fast(root, max_scan=1200, timeout_sec=1.5)
        msg_after = _find_discord_message_input(items_after, recipient)
        leftover = str(msg_after.get("value") or "").strip() if msg_after else ""
        if leftover == message.strip():
            auto.SendKeys("{Enter}", waitTime=0.03)
            time.sleep(0.25)

        return {
            "ok": True,
            "recipient": recipient,
            "message_sent": message,
            "window_title": win32gui.GetWindowText(hwnd),
            "message": f"Sent Discord DM \"{message}\" to {recipient}.",
        }


async def send_discord_dm(
    recipient: str,
    message: str,
    *,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    clean_recipient = (recipient or "").strip().lstrip("@")
    clean_msg = (message or "").strip()
    if not clean_recipient or not clean_msg:
        return {"ok": False, "error": "Both Discord recipient username and message text are required."}

    decision = await security.request_confirmation(
        tool_name="send_discord_dm",
        title=f"Send Discord DM to {clean_recipient}",
        description=f"Open Discord, switch to direct message with '{clean_recipient}', and send: \"{clean_msg}\"",
        details={"recipient": clean_recipient, "message": clean_msg},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Discord DM cancelled by user."}

    task = await task_manager.create_task(
        f"Discord DM to {clean_recipient}",
        ["Open Discord", f"Find DM '{clean_recipient}'", "Send and verify message"],
        conversation_id=conversation_id,
        bubble_message=f"Opening Discord to message {clean_recipient}...",
    )
    tid = task["id"]
    try:
        res = await asyncio.to_thread(_send_discord_dm_sync, clean_recipient, clean_msg)
        if not res.get("ok"):
            err = str(res.get("error") or "Discord DM failed.")
            await task_manager.fail_task(tid, err)
            return res
        await task_manager.update_step(tid, 0, "done")
        await task_manager.update_step(tid, 1, "done")
        await task_manager.complete_task(tid, res["message"], bubble_message=f"Messaged {clean_recipient} on Discord.")
        res["task_id"] = tid
        return res
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err)
        return {"ok": False, "task_id": tid, "error": err}



def _find_chatgpt_composer(items: list[dict[str, Any]], win_bounds: dict[str, int] | None) -> dict[str, Any] | None:
    bad = ("search chats", "search", "find")
    good = ("ask anything", "message chatgpt", "message", "prompt", "ask", "chat")
    best: tuple[float, dict[str, Any]] | None = None
    for it in items:
        ctype = str(it.get("type") or "")
        if ctype not in ("EditControl", "DocumentControl"):
            continue
        if it.get("offscreen"):
            continue
        name = str(it.get("name") or "").lower()
        help_t = str(it.get("help_text") or "").lower()
        combined = f"{name} {help_t}"
        if any(b in combined for b in bad):
            continue
        sc = 1.0
        if any(g in combined for g in good):
            sc += 3.0
        if bounds := it.get("bounds"):
            if bounds[2] - bounds[0] < 100:
                continue
            if win_bounds:
                rel_y = (bounds[1] - win_bounds["top"]) / max(1, win_bounds["bottom"] - win_bounds["top"])
                if rel_y >= 0.45:
                    sc += 1.5
        if best is None or sc > best[0]:
            best = (sc, it)
    return best[1] if best else None


_CHATGPT_CHROME_EXACT = {
    "chatgpt",
    "new chat",
    "ask anything",
    "message chatgpt",
    "latest response",
    "full access",
    "copy",
    "copy code",
    "good response",
    "bad response",
    "read aloud",
    "share",
    "regenerate",
    "switch model",
    "temporary chat",
    "attach",
    "voice",
    "dictate",
    "send",
    "stop",
    "search",
    "search the web",
    "reason",
    "deep research",
    "create image",
    "canvas",
    "upgrade",
    "memory updated",
    "skip to content",
    "open sidebar",
    "close sidebar",
}

_CHATGPT_TIME_RE = re.compile(r"^\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?$", re.IGNORECASE)


def _is_chatgpt_chrome_text(txt: str) -> bool:
    tlow = " ".join((txt or "").strip().lower().split())
    if not tlow or len(tlow) < 2:
        return True
    if tlow in _CHATGPT_CHROME_EXACT or _CHATGPT_TIME_RE.match(tlow):
        return True
    if tlow.startswith("chatgpt can make mistakes"):
        return True
    return False


def _extract_chatgpt_uia_response(items: list[dict[str, Any]], prompt_prefix: str) -> str:
    p_snip = prompt_prefix.strip().lower()[:48]
    collected: list[str] = []
    seen: set[str] = set()
    after_prompt = False

    for it in items:
        if it.get("offscreen"):
            continue
        ctype = str(it.get("type") or "")
        if ctype in ("ButtonControl", "MenuItemControl", "TabItemControl", "EditControl"):
            continue
        txt = str(it.get("name") or it.get("value") or "").strip()
        if _is_chatgpt_chrome_text(txt):
            continue
        tlow = txt.lower()
        if p_snip and p_snip in tlow:
            after_prompt = True
            collected.clear()
            seen.clear()
            continue
        if txt not in seen:
            seen.add(txt)
            collected.append(txt)

    if after_prompt and collected:
        return "\n".join(collected).strip()
    long_items = [c for c in collected if len(c) >= 32]
    if long_items:
        return "\n".join(long_items).strip()
    return ""


def _ask_chatgpt_sync(prompt: str, new_chat: bool, wait_timeout: float, stop_event: Any = None) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "Windows UI Automation is unavailable."}

    win = _ensure_desktop_window("ChatGPT", timeout_sec=8.0)
    if not win:
        return {"ok": False, "error": "Could not open or detect the ChatGPT desktop window."}

    hwnd = int(win["hwnd"])
    cls_name = str(win.get("class_name") or "Chrome_WidgetWin_1")
    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(hwnd)
        items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1800, timeout_sec=2.5)
        if len(items) < 5:
            time.sleep(0.45)
            items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1800, timeout_sec=2.5)

        if new_chat:
            new_btn = _find_best_uia_item(items, "New chat")
            if new_btn is not None and new_btn.get("type") in ("ButtonControl", "MenuItemControl"):
                _activate_uia_item(new_btn)
            else:
                auto.SendKeys("{Ctrl}{Shift}o", waitTime=0.04)
            time.sleep(0.45)
            items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1800, timeout_sec=2.4)

        composer = _find_chatgpt_composer(items, win.get("bounds"))
        if composer is not None:
            _activate_uia_item(composer, focus_only=True)
        else:
            bounds = win.get("bounds")
            clicked = False
            if bounds:
                img = capture_window_image(hwnd, bounds)
                if img is not None:
                    ocr_res = ocr_image(img, offset_x=int(bounds["left"]), offset_y=int(bounds["top"]))
                    hit = find_ocr_text_center(ocr_res, "Ask anything") or find_ocr_text_center(ocr_res, "Message ChatGPT")
                    if hit:
                        _perform_click(hit[0], hit[1])
                        clicked = True
                if not clicked:
                    cx = (int(bounds["left"]) + int(bounds["right"])) // 2
                    cy = int(bounds["bottom"]) - 95
                    _perform_click(cx, cy)
        time.sleep(0.15)

        # Count Copy buttons and capture baseline UI snapshot before sending
        def _count_copy_buttons(scan_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            btns: list[dict[str, Any]] = []
            for it in scan_items:
                if it.get("type") == "ButtonControl" and not it.get("offscreen"):
                    bn = str(it.get("name") or "").strip().lower()
                    bh = str(it.get("help_text") or "").strip().lower()
                    if any(x in ("copy", "copy message", "copy response") for x in (bn, bh)):
                        btns.append(it)
            return btns

        before_copy_count = len(_count_copy_buttons(items))
        initial_snapshot = _extract_chatgpt_uia_response(items, prompt)
        _paste_text_sync(prompt, clear_first=True, press_enter=True)
        time.sleep(0.65)

        # Check if a Send button still needs clicking
        post_items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1200, timeout_sec=1.6)
        for it in post_items:
            if it.get("type") == "ButtonControl" and not it.get("offscreen"):
                bn = str(it.get("name") or "").strip().lower()
                if bn in ("send", "send prompt", "send message"):
                    comp_now = _find_chatgpt_composer(post_items, win.get("bounds"))
                    if comp_now and str(comp_now.get("value") or "").strip():
                        _activate_uia_item(it)
                    break

        # Poll for response completion — never break early on static window chrome!
        started_at = time.monotonic()
        deadline = started_at + max(15.0, float(wait_timeout))
        prev_snapshot = ""
        stable_hits = 0
        latest_items = post_items
        saw_streaming = False
        poll_idx = 0

        while time.monotonic() < deadline and poll_idx < 140:
            if stop_event is not None and stop_event.is_set():
                return {"ok": False, "error": "ChatGPT wait cancelled by emergency stop."}
            time.sleep(1.0)
            poll_idx += 1
            latest_items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1800, timeout_sec=2.2)

            is_streaming = False
            for it in latest_items:
                if not it.get("offscreen") and it.get("type") in ("ButtonControl", "CustomControl", "TextControl"):
                    bn = str(it.get("name") or "").strip().lower()
                    if it.get("type") == "ButtonControl" and (any(k in bn for k in ("stop streaming", "stop generating", "stop response")) or bn == "stop"):
                        is_streaming = True
                        saw_streaming = True
                        break
                    if any(k in bn for k in ("thinking", "searching the web", "generating")):
                        is_streaming = True
                        saw_streaming = True
                        break

            copy_btns = _count_copy_buttons(latest_items)
            snapshot = _extract_chatgpt_uia_response(latest_items, prompt)

            if not is_streaming:
                has_new_copy = len(copy_btns) > before_copy_count
                if has_new_copy and (bool(snapshot) or saw_streaming or poll_idx >= 3):
                    time.sleep(0.45)
                    break
                if snapshot and snapshot != initial_snapshot and len(snapshot) >= 24 and snapshot == prev_snapshot:
                    stable_hits += 1
                    if stable_hits >= 3:
                        break
                else:
                    stable_hits = 0
            else:
                stable_hits = 0
            prev_snapshot = snapshot

        # Strategy A: Click the latest NEW Copy button to get pristine Markdown response
        copy_btns = _count_copy_buttons(latest_items)
        if not copy_btns:
            bounds = win.get("bounds")
            if bounds:
                scroll_screen("down", 6, window_title=win32gui.GetWindowText(hwnd) or "ChatGPT")
                time.sleep(0.3)
                latest_items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=1800, timeout_sec=2.0)
                copy_btns = _count_copy_buttons(latest_items)

        if copy_btns and (len(copy_btns) > before_copy_count or bool(_extract_chatgpt_uia_response(latest_items, prompt))):
            sentinel = f"__KAI_CLIP_SENTINEL_{int(time.time())}__"
            _set_clipboard_text(sentinel)
            _activate_uia_item(copy_btns[-1])
            time.sleep(0.32)
            copied = _get_clipboard_text().strip()
            if copied and copied != sentinel and copied != prompt.strip() and not _is_chatgpt_chrome_text(copied):
                return {
                    "ok": True,
                    "response": copied,
                    "method": "ChatGPT.CopyButton",
                    "window_title": win32gui.GetWindowText(hwnd),
                    "message": "Generated prompt in ChatGPT and copied the full response.",
                }

        # Strategy B: UIA response extraction
        uia_text = _extract_chatgpt_uia_response(latest_items, prompt)
        if uia_text and uia_text != initial_snapshot and len(uia_text) >= 24:
            return {
                "ok": True,
                "response": uia_text,
                "method": "ChatGPT.UIA",
                "window_title": win32gui.GetWindowText(hwnd),
                "message": "Generated prompt in ChatGPT and read the response via UIA.",
            }

        # Strategy C: OCR fallback (filter chrome/timestamps so we never return 'Latest response / Full access')
        bounds = win.get("bounds")
        img = capture_window_image(hwnd, bounds)
        if img is not None:
            ocr_res = ocr_image(img)
            cleaned_lines = [
                ln.strip()
                for ln in (ocr_res.get("lines") or [])
                if ln.strip() and not _is_chatgpt_chrome_text(ln) and prompt.strip().lower()[:32] not in ln.strip().lower()
            ]
            ocr_text = "\n".join(cleaned_lines).strip()
            if ocr_text and len(ocr_text) >= 32:
                return {
                    "ok": True,
                    "response": ocr_text,
                    "method": "ChatGPT.OCR",
                    "window_title": win32gui.GetWindowText(hwnd),
                    "message": "Generated prompt in ChatGPT and captured the response via visual OCR.",
                }

        return {
            "ok": False,
            "window_title": win32gui.GetWindowText(hwnd),
            "error": "Submitted prompt to ChatGPT, but no completed generated response appeared before timeout.",
        }


async def ask_chatgpt(
    prompt: str,
    *,
    new_chat: bool = True,
    wait_timeout: float = 120.0,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "error": "A prompt to send to ChatGPT is required."}

    decision = await security.request_confirmation(
        tool_name="ask_chatgpt",
        title="Ask ChatGPT Desktop",
        description="Open ChatGPT desktop app, send the prompt, wait for completion, and capture the generated response.",
        details={"prompt": clean_prompt, "new_chat": new_chat},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "ChatGPT request cancelled by user."}

    task = await task_manager.create_task(
        "Generate prompt in ChatGPT",
        ["Open ChatGPT Desktop", "Submit prompt", "Wait & read response"],
        conversation_id=conversation_id,
        bubble_message="Opening ChatGPT...",
    )
    tid = task["id"]
    try:
        res = await asyncio.to_thread(_ask_chatgpt_sync, clean_prompt, new_chat, wait_timeout, security.emergency_stop_event)
        if not res.get("ok"):
            err = str(res.get("error") or "ChatGPT workflow failed.")
            await task_manager.fail_task(tid, err)
            return res
        await task_manager.update_step(tid, 0, "done")
        await task_manager.update_step(tid, 1, "done")
        await task_manager.complete_task(tid, res["message"], bubble_message="Captured response from ChatGPT.")
        res["task_id"] = tid
        return res
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err)
        return {"ok": False, "task_id": tid, "error": err}


_CHAT_APP_PROFILES: dict[str, dict[str, Any]] = {
    "whatsapp": {
        "display": "WhatsApp",
        "window": "WhatsApp",
        "search_hotkey": "{Ctrl}n",
        "fallback_hotkey": "{Ctrl}f",
        "search_hints": ("search name or number", "type a name or number", "search input textbox", "search or start a new chat", "search"),
        "new_chat_hints": ("new chat",),
        "composer_hints": ("type a message", "message", "type to"),
        "bad_inputs": ("search", "find", "filter", "name or number"),
        "enter_after_select": False,
    },
    "telegram": {
        "display": "Telegram",
        "window": "Telegram",
        "search_hotkey": "{Ctrl}k",
        "search_hints": ("search",),
        "composer_hints": ("write a message", "message"),
        "bad_inputs": ("search", "find"),
        "enter_after_select": True,
    },
    "slack": {
        "display": "Slack",
        "window": "Slack",
        "search_hotkey": "{Ctrl}k",
        "search_hints": ("jump to", "search", "find"),
        "composer_hints": ("message", "reply"),
        "bad_inputs": ("jump to", "search", "find"),
        "enter_after_select": True,
    },
    "teams": {
        "display": "Microsoft Teams",
        "window": "Microsoft Teams",
        "search_hotkey": "{Ctrl}e",
        "search_hints": ("search", "look for people"),
        "composer_hints": ("type a message", "message"),
        "bad_inputs": ("search", "look for", "filter"),
        "enter_after_select": True,
    },
}


def _normalize_chat_app_key(app_name: str) -> str:
    low = " ".join((app_name or "").strip().lower().split())
    if "discord" in low:
        return "discord"
    if "whatsapp" in low or low == "wa":
        return "whatsapp"
    if "telegram" in low or low == "tg":
        return "telegram"
    if "slack" in low:
        return "slack"
    if "teams" in low:
        return "teams"
    return low


def _find_profile_composer(
    items: list[dict[str, Any]],
    recipient: str,
    profile: dict[str, Any],
    win_bounds: dict[str, int] | None,
) -> dict[str, Any] | None:
    rlow = recipient.strip().lower()
    bad_inputs = tuple(profile.get("bad_inputs") or ("search", "find"))
    hints = tuple(profile.get("composer_hints") or ("message",))
    best: tuple[float, dict[str, Any]] | None = None

    for it in items:
        ctype = str(it.get("type") or "")
        if ctype not in ("EditControl", "DocumentControl"):
            continue
        if it.get("offscreen"):
            continue
        combined = f"{it.get('name') or ''} {it.get('help_text') or ''}".lower()
        if any(b in combined for b in bad_inputs):
            continue
        has_hint = bool((rlow and rlow in combined) or any(h in combined for h in hints))
        score = 1.0
        if rlow and rlow in combined:
            score += 4.0
        if any(h in combined for h in hints):
            score += 3.0
        bounds = it.get("bounds")
        in_bottom_half = True
        if bounds and win_bounds:
            w = max(1, int(win_bounds["right"]) - int(win_bounds["left"]))
            h = max(1, int(win_bounds["bottom"]) - int(win_bounds["top"]))
            cx = (bounds[0] + bounds[2]) // 2
            cy = (bounds[1] + bounds[3]) // 2
            in_bottom_half = cy > int(win_bounds["top"]) + int(h * 0.5)
            if in_bottom_half:
                score += 2.0
            if cx > int(win_bounds["left"]) + int(w * 0.25):
                score += 1.5
        if not has_hint and not in_bottom_half:
            continue
        if best is None or score > best[0]:
            best = (score, it)
    return best[1] if best else None


def _find_matching_recipient_item(
    items: list[dict[str, Any]],
    recipient: str,
    win_bounds: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    r_aliases = expand_recipient_aliases(recipient) or (recipient,)
    r_lows = [a.strip().lower() for a in r_aliases if a.strip()]
    r_digits = re.sub(r"\D", "", recipient or "")
    best_score = 0.0
    best: dict[str, Any] | None = None
    left_cutoff = None
    if win_bounds:
        left_cutoff = int(win_bounds["left"]) + int(max(1, int(win_bounds["right"]) - int(win_bounds["left"])) * 0.45)

    for it in items:
        if it.get("offscreen"):
            continue
        ctype = str(it.get("type") or "")
        if ctype in ("EditControl", "DocumentControl"):
            continue
        name = str(it.get("name") or "").strip()
        nlow = name.lower()
        if not nlow or any(bad in nlow for bad in ("no results", "cannot find", "no chats", "no contacts", "type a name or number")):
            continue
        matched = False
        sc = 0.0
        for idx_a, candidate_low in enumerate(r_lows):
            if candidate_low in nlow:
                matched = True
                base_sc = 1.0 if nlow == candidate_low or nlow.startswith(candidate_low) else 0.82
                sc = base_sc - (0.04 * idx_a)
                break
        if not matched and len(r_digits) >= 7:
            ndigits = re.sub(r"\D", "", name)
            if ndigits and (r_digits in ndigits or (len(r_digits) >= 10 and r_digits[-10:] in ndigits)):
                matched = True
                sc = 0.92
        if not matched:
            continue
        if ctype in ("ListItemControl", "ButtonControl", "MenuItemControl", "TreeItemControl"):
            sc += 0.25
        bounds = it.get("bounds")
        if bounds and left_cutoff is not None and ((bounds[0] + bounds[2]) // 2) <= left_cutoff:
            sc += 0.15
        if sc > best_score:
            best_score = sc
            best = it
    return best


def _find_sidebar_search_box(
    items: list[dict[str, Any]],
    search_hints: tuple[str, ...],
    win_bounds: dict[str, int] | None,
) -> dict[str, Any] | None:
    # Prefer an explicit hint match located in upper/left navigation or modal rather than in-chat message search
    for hint in search_hints:
        cand = _find_best_uia_item(items, str(hint), prefer_editable=True)
        if cand is not None:
            b = cand.get("bounds")
            if b and win_bounds and str(hint).lower() == "search":
                h = max(1, int(win_bounds["bottom"]) - int(win_bounds["top"]))
                cy = (b[1] + b[3]) // 2
                if cy > int(win_bounds["top"]) + int(h * 0.65):
                    continue
            return cand
    if win_bounds:
        w = max(1, int(win_bounds["right"]) - int(win_bounds["left"]))
        h = max(1, int(win_bounds["bottom"]) - int(win_bounds["top"]))
        for it in items:
            if it.get("offscreen") or str(it.get("type") or "") not in ("EditControl", "DocumentControl"):
                continue
            b = it.get("bounds")
            if not b:
                continue
            cx = (b[0] + b[2]) // 2
            cy = (b[1] + b[3]) // 2
            if cx <= int(win_bounds["left"]) + int(w * 0.45) and cy <= int(win_bounds["top"]) + int(h * 0.30):
                return it
    return None


def _locate_sidebar_target_by_ocr(
    hwnd: int,
    win_bounds: dict[str, int] | None,
    phrases: tuple[str, ...],
) -> tuple[int, int, str] | None:
    img = capture_window_image(hwnd, win_bounds)
    if img is None:
        return None
    ox = int(win_bounds["left"]) if win_bounds else 0
    oy = int(win_bounds["top"]) if win_bounds else 0
    ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
    for phrase in phrases:
        hit = find_ocr_text_center(ocr_res, phrase)
        if hit:
            if win_bounds:
                w = max(1, int(win_bounds["right"]) - int(win_bounds["left"]))
                h = max(1, int(win_bounds["bottom"]) - int(win_bounds["top"]))
                if hit[0] > int(win_bounds["left"]) + int(w * 0.55) or hit[1] > int(win_bounds["top"]) + int(h * 0.45):
                    continue
            return hit
    return None


def _find_focused_top_input(items: list[dict[str, Any]], win_bounds: dict[str, int] | None) -> dict[str, Any] | None:
    for it in items:
        if it.get("offscreen") or not it.get("focused"):
            continue
        if str(it.get("type") or "") not in ("EditControl", "DocumentControl"):
            continue
        b = it.get("bounds")
        if b and win_bounds:
            h = max(1, int(win_bounds["bottom"]) - int(win_bounds["top"]))
            cy = (b[1] + b[3]) // 2
            if cy > int(win_bounds["top"]) + int(h * 0.45):
                continue
        return it
    return None


def _send_chat_app_message_sync(app_key: str, recipient: str, message: str) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "Windows UI Automation is unavailable."}
    profile = _CHAT_APP_PROFILES.get(app_key)
    if not profile:
        return {"ok": False, "error": f"Unsupported messaging app profile: {app_key}"}

    display = str(profile["display"])
    win = _ensure_desktop_window(str(profile["window"]), timeout_sec=7.0)
    if not win:
        return {"ok": False, "error": f"Could not open or detect the {display} window."}

    hwnd = int(win["hwnd"])
    cls_name = str(win.get("class_name") or "")
    rlow = recipient.strip().lower()
    r_digits = re.sub(r"\D", "", recipient or "")
    win_bounds = win.get("bounds")

    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(hwnd)
        items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=900, timeout_sec=1.3)
        cur_title = (win32gui.GetWindowText(hwnd) or "").lower()
        composer = _find_profile_composer(items, recipient, profile, win_bounds)
        ui_blob = " ".join(str(it.get("name") or "").lower() for it in items[:80])
        matched_tokens = [tok for tok in rlow.split() if len(tok) >= 2] or [rlow]
        for alias in expand_recipient_aliases(recipient):
            alow = alias.strip().lower()
            if alow and alow not in matched_tokens:
                matched_tokens.append(alow)
        already_open = bool(composer and (rlow in cur_title or rlow in str(composer.get("name") or "").lower()))
        verified_by_search = False

        if not already_open:
            _bring_to_front(hwnd)
            time.sleep(0.1)
            hints_tuple = tuple(str(h) for h in (profile.get("search_hints") or ("search",)))
            search_box = _find_sidebar_search_box(items, hints_tuple, win_bounds)
            search_clicked_ocr = False

            if search_box is None:
                ocr_search = _locate_sidebar_target_by_ocr(
                    hwnd,
                    win_bounds,
                    ("Search or start a new chat", "Search name or number", "Type a name or number", "New chat", "Search"),
                )
                if ocr_search is not None:
                    _perform_click(ocr_search[0], ocr_search[1])
                    search_clicked_ocr = True
                    time.sleep(0.28)
                    items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=900, timeout_sec=1.3)
                    search_box = _find_sidebar_search_box(items, hints_tuple, win_bounds) or _find_focused_top_input(items, win_bounds)

            # For WhatsApp when a chat is already open or sidebar search wasn't focused, click "New chat" / send Ctrl+N cleanly
            if search_box is None and not search_clicked_ocr and app_key == "whatsapp":
                nc_btn = _find_best_uia_item(items, "New chat")
                if nc_btn is not None:
                    _activate_uia_item(nc_btn)
                    time.sleep(0.32)
                else:
                    auto.SendKeys(str(profile["search_hotkey"]), waitTime=0.04)
                    time.sleep(0.35)
                items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=900, timeout_sec=1.3)
                search_box = _find_sidebar_search_box(items, hints_tuple, win_bounds) or _find_focused_top_input(items, win_bounds)
            elif search_box is None and not search_clicked_ocr:
                auto.SendKeys(str(profile["search_hotkey"]), waitTime=0.04)
                time.sleep(0.32)
                items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=900, timeout_sec=1.3)
                search_box = _find_sidebar_search_box(items, hints_tuple, win_bounds) or _find_focused_top_input(items, win_bounds)

            if search_box is not None:
                _activate_uia_item(search_box, focus_only=True)
                time.sleep(0.08)

            used_uri_shortcut = False
            if search_box is None and not search_clicked_ocr:
                if app_key == "whatsapp" and len(r_digits) >= 10:
                    phone_arg = f"91{r_digits}" if len(r_digits) == 10 and not r_digits.startswith("0") else r_digits.lstrip("0")
                    try:
                        os.startfile(f"whatsapp://send?phone={phone_arg}")  # type: ignore[attr-defined]
                        verified_by_search = True
                        used_uri_shortcut = True
                        time.sleep(1.3)
                    except Exception:
                        pass
                if not used_uri_shortcut:
                    return {
                        "ok": False,
                        "window_title": win32gui.GetWindowText(hwnd),
                        "error": f"Could not focus the search bar in {display} to locate '{recipient}' cleanly.",
                    }

            if not used_uri_shortcut:
                _paste_text_sync(recipient, clear_first=True, press_enter=False)
                time.sleep(0.65)

                items_res = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=950, timeout_sec=1.4)
                matched_item = _find_matching_recipient_item(items_res, recipient, win_bounds)
            else:
                items_res = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=950, timeout_sec=1.4)
                matched_item = _find_matching_recipient_item(items_res, recipient, win_bounds)
            if used_uri_shortcut:
                pass
            elif matched_item is not None:
                for tok in str(matched_item.get("name") or "").lower().split():
                    if len(tok) >= 3 and tok not in matched_tokens:
                        matched_tokens.append(tok)
                verified_by_search = True
                _activate_uia_item(matched_item)
                time.sleep(0.45)
            else:
                img = capture_window_image(hwnd, win_bounds)
                ocr_hit = None
                visible_lines: list[str] = []
                if img is not None:
                    ox = int(win_bounds["left"]) if win_bounds else 0
                    oy = int(win_bounds["top"]) if win_bounds else 0
                    ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                    visible_lines = (ocr_res.get("lines") or [])[:20]
                    ocr_hit = find_ocr_text_center(ocr_res, recipient)
                    if not ocr_hit and len(r_digits) >= 7:
                        for ln_obj in (ocr_res.get("line_objects") or []):
                            ln_digits = re.sub(r"\D", "", str(ln_obj.get("text") or ""))
                            if ln_digits and (r_digits in ln_digits or (len(r_digits) >= 10 and r_digits[-10:] in ln_digits)):
                                words = ln_obj.get("words") or []
                                if words:
                                    w0 = words[0]
                                    ocr_hit = (int(w0["x"] + w0["w"] // 2), int(w0["y"] + w0["h"] // 2), str(ln_obj.get("text")))
                                    break
                if ocr_hit:
                    verified_by_search = True
                    _perform_click(ocr_hit[0], ocr_hit[1])
                    time.sleep(0.45)
                elif app_key == "whatsapp" and len(r_digits) >= 10:
                    # Direct WhatsApp Desktop URI fallback for phone numbers (even unsaved numbers!)
                    import os
                    phone_arg = f"91{r_digits}" if len(r_digits) == 10 and not r_digits.startswith("0") else r_digits.lstrip("0")
                    try:
                        os.startfile(f"whatsapp://send?phone={phone_arg}")  # type: ignore[attr-defined]
                        verified_by_search = True
                        time.sleep(1.3)
                    except Exception:
                        pass
                if not verified_by_search:
                    if profile.get("enter_after_select"):
                        return {
                            "ok": False,
                            "error": f"Could not verify '{recipient}' in {display} search results.",
                            "visible_text_sample": visible_lines[:10],
                        }
                    return {
                        "ok": False,
                        "error": f"Could not find chat/contact '{recipient}' in {display}.",
                        "visible_text_sample": visible_lines[:10],
                    }

            if profile.get("enter_after_select") and _find_profile_composer(
                _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=900, timeout_sec=1.2),
                recipient,
                profile,
                win_bounds,
            ) is None:
                auto.SendKeys("{ENTER}", waitTime=0.03)
                time.sleep(0.4)

            items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=950, timeout_sec=1.4)
            cur_title = (win32gui.GetWindowText(hwnd) or "").lower()
            ui_blob = " ".join(str(it.get("name") or "").lower() for it in items[:90])
            composer = _find_profile_composer(items, recipient, profile, win_bounds)

        if composer is None:
            # Visual OCR fallback for "Type a message" / "Message" composer box
            img = capture_window_image(hwnd, win_bounds)
            if img is not None:
                ox = int(win_bounds["left"]) if win_bounds else 0
                oy = int(win_bounds["top"]) if win_bounds else 0
                ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                comp_hit = (
                    find_ocr_text_center(ocr_res, "Type a message")
                    or find_ocr_text_center(ocr_res, "Write a message")
                )
                if comp_hit:
                    _perform_click(comp_hit[0], comp_hit[1])
                    composer = {"name": comp_hit[2], "bounds": [comp_hit[0] - 40, comp_hit[1] - 12, comp_hit[0] + 40, comp_hit[1] + 12]}

        if composer is None:
            return {
                "ok": False,
                "window_title": win32gui.GetWindowText(hwnd),
                "error": f"Opened {display}, but could not locate the message input box for '{recipient}'.",
            }

        input_label = str(composer.get("name") or "").lower()
        ui_digits = re.sub(r"\D", "", f"{cur_title} {input_label} {ui_blob}")
        recipient_confirmed = verified_by_search or any(
            tok in cur_title or tok in input_label or tok in ui_blob for tok in matched_tokens
        ) or (len(r_digits) >= 7 and r_digits in ui_digits)
        if not recipient_confirmed:
            return {
                "ok": False,
                "window_title": win32gui.GetWindowText(hwnd),
                "error": f"Safety check stopped: open {display} chat does not match '{recipient}'.",
            }

        _activate_uia_item(composer, focus_only=True)
        time.sleep(0.14)
        _paste_text_sync(message, clear_first=False, press_enter=True)
        time.sleep(0.28)

        # Verify WinUI3/Electron composer actually submitted; if a Send button or leftover text remains, click Send / Enter!
        post_items = _scan_window_uia(root, hwnd, cls_name=cls_name, max_scan=600, timeout_sec=1.0)
        post_comp = _find_profile_composer(post_items, recipient, profile, win_bounds)
        leftover = str(post_comp.get("value") or "").strip() if post_comp else ""
        if leftover and message.strip() in leftover:
            send_btn = _find_best_uia_item(post_items, "Send") or _find_best_uia_item(post_items, "Send message")
            if send_btn is not None and str(send_btn.get("type") or "") == "ButtonControl":
                _activate_uia_item(send_btn)
            else:
                img = capture_window_image(hwnd, win_bounds)
                clicked_ocr_send = False
                if img is not None:
                    ox = int(win_bounds["left"]) if win_bounds else 0
                    oy = int(win_bounds["top"]) if win_bounds else 0
                    hit = find_ocr_text_center(ocr_image(img, offset_x=ox, offset_y=oy), "Send")
                    if hit and (not win_bounds or hit[1] > int(win_bounds["top"]) + int(max(1, int(win_bounds["bottom"]) - int(win_bounds["top"])) * 0.55)):
                        _perform_click(hit[0], hit[1])
                        clicked_ocr_send = True
                if not clicked_ocr_send:
                    auto.SendKeys("{ENTER}", waitTime=0.04)
            time.sleep(0.25)

        return {
            "ok": True,
            "app": display,
            "recipient": recipient,
            "message_sent": message,
            "window_title": win32gui.GetWindowText(hwnd),
            "message": f"Sent {display} message \"{message}\" to {recipient}.",
        }


async def send_app_message(
    app_name: str,
    recipient: str,
    message: str,
    *,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    app_key = _normalize_chat_app_key(app_name)
    if app_key == "discord":
        return await send_discord_dm(
            recipient,
            message,
            security=security,
            task_manager=task_manager,
            conversation_id=conversation_id,
        )

    profile = _CHAT_APP_PROFILES.get(app_key)
    if not profile:
        supported = ", ".join(["Discord"] + [p["display"] for p in _CHAT_APP_PROFILES.values()])
        return {
            "ok": False,
            "error": f"No built-in messaging workflow for '{app_name}' (supported: {supported}). You can use launch_app + click_ui_element + type_text or run_ui_sequence.",
        }

    clean_recipient = (recipient or "").strip().lstrip("@")
    clean_msg = (message or "").strip()
    if not clean_recipient or not clean_msg:
        return {"ok": False, "error": "Both recipient and message text are required."}

    display = str(profile["display"])
    decision = await security.request_confirmation(
        tool_name="send_app_message",
        title=f"Send {display} Message to {clean_recipient}",
        description=f"Open {display}, switch to '{clean_recipient}', and send: \"{clean_msg}\"",
        details={"app": display, "recipient": clean_recipient, "message": clean_msg},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": f"{display} message cancelled by user."}

    task = await task_manager.create_task(
        f"{display} message to {clean_recipient}",
        [f"Open {display}", f"Switch to '{clean_recipient}'", "Send message"],
        conversation_id=conversation_id,
        bubble_message=f"Opening {display} to message {clean_recipient}...",
    )
    tid = task["id"]
    try:
        res = await asyncio.to_thread(_send_chat_app_message_sync, app_key, clean_recipient, clean_msg)
        if not res.get("ok"):
            err = str(res.get("error") or f"{display} messaging failed.")
            await task_manager.fail_task(tid, err)
            return res
        await task_manager.update_step(tid, 0, "done")
        await task_manager.update_step(tid, 1, "done")
        await task_manager.complete_task(tid, res["message"], bubble_message=f"Messaged {clean_recipient} on {display}.")
        res["task_id"] = tid
        return res
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err)
        return {"ok": False, "task_id": tid, "error": err}


async def run_ui_sequence(
    steps: list[dict[str, Any]],
    *,
    window_title: str | None = None,
    stop_on_error: bool = True,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "Provide a non-empty list of UI sequence steps."}
    bounded_steps = [s for s in steps[:25] if isinstance(s, dict)]
    if not bounded_steps:
        return {"ok": False, "error": "Each step in run_ui_sequence must be an object with an 'action'."}

    step_labels = [
        f"{str(s.get('action') or 'step').lower()}: {str(s.get('element_name') or s.get('element') or s.get('keys') or s.get('text') or s.get('window_title') or '')[:36]}".strip(": ")
        for s in bounded_steps
    ]
    decision = await security.request_confirmation(
        tool_name="run_ui_sequence",
        title=f"Confirm UI Sequence ({len(bounded_steps)} steps)",
        description=f"Run {len(bounded_steps)} UI step(s)" + (f" in '{window_title}'" if window_title else "") + ": " + " -> ".join(step_labels[:5]),
        details={"window_title": window_title, "steps": bounded_steps},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "UI sequence cancelled by user."}

    task = await task_manager.create_task(
        f"UI sequence ({window_title or 'desktop'})",
        step_labels[:12],
        conversation_id=conversation_id,
        bubble_message=f"Running {len(bounded_steps)} desktop UI steps...",
    )
    tid = task["id"]
    results: list[dict[str, Any]] = []

    try:
        if window_title:
            win = _find_window(window_title)
            if win:
                hwnd = int(win["hwnd"])
                if win.get("minimized") and win32gui is not None:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                _bring_to_front(hwnd)
                await asyncio.sleep(0.15)

        for idx, step in enumerate(bounded_steps):
            if security.emergency_stop_event.is_set():
                await task_manager.fail_task(tid, "Cancelled by emergency stop.")
                return {"ok": False, "task_id": tid, "results": results, "error": "UI sequence cancelled by emergency stop."}

            action = str(step.get("action") or "").strip().lower()
            target_win = step.get("window_title") or window_title
            step_res: dict[str, Any]

            if action in ("focus", "switch", "activate"):
                win = _find_window(str(target_win or "")) if target_win else None
                if not win:
                    step_res = {"ok": False, "error": f"Window not found: {target_win}"}
                else:
                    hwnd = int(win["hwnd"])
                    if win.get("minimized") and win32gui is not None:
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    _bring_to_front(hwnd)
                    await asyncio.sleep(0.15)
                    step_res = {"ok": True, "window": win["title"]}
            elif action in ("click", "right_click", "double_click"):
                btn = "right" if action == "right_click" else ("double" if action == "double_click" else str(step.get("button") or "left"))
                step_res = await asyncio.to_thread(
                    _click_ui_sync,
                    step.get("element_name") or step.get("element"),
                    target_win,
                    step.get("x"),
                    step.get("y"),
                    button=btn,
                    scroll_to_find=bool(step.get("scroll_to_find", False)),
                )
            elif action in ("type", "paste"):
                text = str(step.get("text") or "")
                target_el = step.get("target_element") or step.get("element_name") or step.get("element")
                if target_el:
                    focus_res = await asyncio.to_thread(_click_ui_sync, str(target_el), target_win, None, None, prefer_editable=True)
                    if not focus_res.get("ok"):
                        step_res = focus_res
                    else:
                        await asyncio.sleep(0.08)
                        await asyncio.to_thread(
                            _paste_text_sync,
                            text,
                            clear_first=bool(step.get("clear_first", False)),
                            press_enter=bool(step.get("press_enter", False)),
                        )
                        step_res = {"ok": True, "typed": len(text)}
                else:
                    if target_win:
                        w = _find_window(str(target_win))
                        if w:
                            _bring_to_front(int(w["hwnd"]))
                            await asyncio.sleep(0.1)
                    await asyncio.to_thread(
                        _paste_text_sync,
                        text,
                        clear_first=bool(step.get("clear_first", False)),
                        press_enter=bool(step.get("press_enter", False)),
                    )
                    step_res = {"ok": True, "typed": len(text)}
            elif action in ("hotkey", "press_hotkey", "keys"):
                keys = str(step.get("keys") or "")
                if not keys:
                    step_res = {"ok": False, "error": "Hotkey step requires 'keys'."}
                else:
                    def _send_step_hotkey(k: str = keys, wt: str | None = target_win) -> None:
                        if wt:
                            w = _find_window(str(wt))
                            if w:
                                _bring_to_front(int(w["hwnd"]))
                                time.sleep(0.1)
                        if auto is not None:
                            with auto.UIAutomationInitializerInThread():
                                auto.SendKeys(_normalize_sendkeys_chord(k), waitTime=0.02)

                    await asyncio.to_thread(_send_step_hotkey)
                    step_res = {"ok": True, "keys": keys}
            elif action == "scroll":
                step_res = await asyncio.to_thread(
                    scroll_screen,
                    str(step.get("direction") or "down"),
                    int(step.get("amount", 4)),
                    window_title=target_win,
                    x=step.get("x"),
                    y=step.get("y"),
                )
            elif action in ("wait", "sleep"):
                sec = max(0.1, min(10.0, float(step.get("seconds", 1.0))))
                await asyncio.sleep(sec)
                step_res = {"ok": True, "waited_seconds": sec}
            elif action == "read_screen":
                scr = await asyncio.to_thread(_read_screen_sync, target_win, 80, bool(step.get("include_ocr", False)))
                step_res = {
                    "ok": bool(scr.get("ok")),
                    "window_title": scr.get("window_title"),
                    "visible_text": str(scr.get("visible_text") or "")[:1200],
                    "error": scr.get("error"),
                }
            else:
                step_res = {"ok": False, "error": f"Unknown sequence action: {action}"}

            results.append({"step": idx + 1, "action": action, **step_res})
            if idx < 12:
                await task_manager.update_step(tid, idx, "done" if step_res.get("ok") else "failed")
            if not step_res.get("ok") and stop_on_error:
                err = str(step_res.get("error") or f"Step {idx + 1} ({action}) failed.")
                await task_manager.fail_task(tid, err)
                return {
                    "ok": False,
                    "task_id": tid,
                    "completed_steps": sum(1 for r in results if r.get("ok")),
                    "total_steps": len(bounded_steps),
                    "results": results,
                    "error": err,
                }
            pause_sec = float(step.get("pause_after", 0.12))
            if pause_sec > 0:
                await asyncio.sleep(min(2.0, pause_sec))

        summary = f"Completed {sum(1 for r in results if r.get('ok'))}/{len(bounded_steps)} UI sequence step(s)."
        await task_manager.complete_task(tid, summary, bubble_message=summary)
        return {
            "ok": True,
            "task_id": tid,
            "completed_steps": sum(1 for r in results if r.get("ok")),
            "total_steps": len(bounded_steps),
            "results": results,
            "message": summary,
        }
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err)
        return {"ok": False, "task_id": tid, "results": results, "error": err}


BUILTIN_WORKFLOWS: list[dict[str, Any]] = [
    {
        "name": "system_health_audit",
        "title": "System Health & Task Audit",
        "description": "Checks CPU, RAM, battery, free disk space, visible open windows, and active/failed tasks in parallel.",
        "args": [],
    },
    {
        "name": "project_deep_scan",
        "title": "Project Deep Code Scan",
        "description": "Inspects a project directory structure, Git status/branch, and open TODO/FIXME items in parallel.",
        "args": ["target"],
    },
    {
        "name": "research_brief",
        "title": "Live Web Research Brief",
        "description": "Searches online via research_web, extracts top pages, and compiles sources into a concise brief.",
        "args": ["query", "copy_to_clipboard"],
    },
    {
        "name": "workspace_setup",
        "title": "Project Workspace Split-Screen",
        "description": "Opens a project in Antigravity or VS Code + File Explorer and tiles windows side by side.",
        "args": ["target", "app_name"],
    },
    {
        "name": "chatgpt_to_antigravity",
        "title": "ChatGPT Prompt -> Antigravity Pipeline",
        "description": "Inspects target project, asks ChatGPT Desktop to craft a prompt, waits for completion, copies it, and opens/submits in Antigravity.",
        "args": ["target", "query", "submit"],
    },
    {
        "name": "cleanup_tasks",
        "title": "Task Cleanup & Reset",
        "description": "Clears completed/failed task history and reports remaining active tasks.",
        "args": [],
    },
]


def list_workflows() -> dict[str, Any]:
    return {"ok": True, "workflows": BUILTIN_WORKFLOWS, "count": len(BUILTIN_WORKFLOWS)}


async def run_named_workflow(
    workflow_name: str,
    *,
    target: str = "",
    query: str = "",
    app_name: str = "Antigravity",
    submit: bool = False,
    copy_to_clipboard: bool = False,
    db: Any = None,
    memory: Any = None,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
    ai_compose: Any = None,
) -> dict[str, Any]:
    from .antigravity import prepare_antigravity_prompt, send_to_antigravity_controlled
    from .apps import launch_application
    from .computer_control import list_windows, tile_windows
    from .filesystem import grep_files, inspect_project_dir, open_folder_in_explorer, resolve_project_or_path
    from .system_tools import get_system_info, research_web, set_clipboard_text

    wf_raw = re.sub(r"[^a-z0-9]+", "_", (workflow_name or "").strip().lower()).strip("_")
    aliases = {
        "health": "system_health_audit",
        "system_audit": "system_health_audit",
        "morning_briefing": "system_health_audit",
        "project_scan": "project_deep_scan",
        "scan_project": "project_deep_scan",
        "inspect": "project_deep_scan",
        "research": "research_brief",
        "web_brief": "research_brief",
        "focus": "workspace_setup",
        "workspace": "workspace_setup",
        "chatgpt_antigravity": "chatgpt_to_antigravity",
        "cleanup": "cleanup_tasks",
        "clear_tasks": "cleanup_tasks",
    }
    wf = aliases.get(wf_raw, wf_raw)

    if wf == "system_health_audit":
        tid_task = await task_manager.create_task(
            "Workflow: System Health & Task Audit",
            ["Gather telemetry & open windows", "Inspect task queue"],
            conversation_id=conversation_id,
            bubble_message="Running system health audit...",
        )
        tid = tid_task["id"]
        try:
            sys_info, windows = await asyncio.gather(
                asyncio.to_thread(get_system_info),
                asyncio.to_thread(list_windows, False),
            )
            await task_manager.update_step(tid, 0, "done")
            task_rows = db.list_tasks(limit=25) if db else []
            active = [t for t in task_rows if t.get("status") == "in_progress" and t.get("id") != tid]
            failed = [t for t in task_rows if t.get("status") == "failed"][:5]
            await task_manager.complete_task(tid, "System health audit completed.", bubble_message="Health audit done.")
            return {
                "ok": True,
                "workflow": wf,
                "task_id": tid,
                "system": sys_info,
                "open_windows": [str(w.get("title") or "") for w in windows[:12]],
                "active_tasks": len(active),
                "recent_failed_tasks": [{"id": t["id"], "title": t["title"], "error": t.get("error", "")} for t in failed],
                "message": f"CPU {sys_info.get('cpu_logical_cores', '?')} cores, RAM {sys_info.get('memory', {}).get('load_percent', '?')}%, {len(windows)} open windows, {len(active)} active task(s).",
            }
        except asyncio.CancelledError:
            await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
            raise
        except Exception as exc:
            await task_manager.fail_task(tid, str(exc))
            return {"ok": False, "workflow": wf, "task_id": tid, "error": str(exc)}

    if wf == "project_deep_scan":
        proj_target = (target or query).strip()
        if not proj_target:
            return {"ok": False, "error": "project_deep_scan requires 'target' (project name or folder path)."}
        resolved = resolve_project_or_path(proj_target, memory)
        if resolved is None:
            return {"ok": False, "error": f"Could not resolve project or path '{proj_target}'."}

        def _git_info(root_p: str) -> dict[str, Any]:
            import subprocess
            try:
                br = subprocess.run(["git", "-C", root_p, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=4)
                st = subprocess.run(["git", "-C", root_p, "status", "--short"], capture_output=True, text=True, timeout=4)
                return {
                    "branch": (br.stdout or "").strip() if br.returncode == 0 else "",
                    "dirty_files": [ln for ln in (st.stdout or "").splitlines()[:20] if ln.strip()] if st.returncode == 0 else [],
                }
            except Exception:
                return {"branch": "", "dirty_files": []}

        inspect_res, todos_res, git_res = await asyncio.gather(
            asyncio.to_thread(inspect_project_dir, resolved),
            asyncio.to_thread(grep_files, r"TODO|FIXME|XXX", str(resolved), regex=True, max_matches=15, memory=memory),
            asyncio.to_thread(_git_info, str(resolved)),
        )
        return {
            "ok": bool(inspect_res.get("exists")),
            "workflow": wf,
            "path": str(resolved),
            "inspection": inspect_res,
            "git": git_res,
            "todo_count": len(todos_res.get("matches") or []),
            "todos": (todos_res.get("matches") or [])[:10],
            "message": f"Scanned {resolved.name}: {len(inspect_res.get('top_items') or [])} entries, branch '{git_res.get('branch') or 'n/a'}', {len(git_res.get('dirty_files') or [])} modified file(s), {len(todos_res.get('matches') or [])} TODOs.",
        }

    if wf == "research_brief":
        q = (query or target).strip()
        if not q:
            return {"ok": False, "error": "research_brief requires 'query'."}
        tid_task = await task_manager.create_task(
            f"Research: {q[:45]}",
            ["Search web sources", "Extract & compile brief"],
            conversation_id=conversation_id,
            bubble_message=f"Researching '{q[:32]}'...",
        )
        tid = tid_task["id"]
        try:
            res = await research_web(q, max_results=5, fetch_top=2)
            if not res.get("ok"):
                await task_manager.fail_task(tid, str(res.get("error") or "Research failed."))
                return {**res, "workflow": wf, "task_id": tid}
            await task_manager.update_step(tid, 0, "done")
            lines = [f"### Research Brief: {q}"]
            if res.get("instant_answer"):
                lines.append(f"**Summary**: {res['instant_answer']}")
            for idx_r, r in enumerate(res.get("results") or [], 1):
                lines.append(f"{idx_r}. **{r.get('title')}** — {r.get('snippet')} ({r.get('url')})")
            brief = "\n".join(lines)
            if copy_to_clipboard:
                await asyncio.to_thread(set_clipboard_text, brief)
            await task_manager.complete_task(tid, f"Compiled brief ({len(res.get('results') or [])} sources).", bubble_message="Research brief ready.")
            return {**res, "workflow": wf, "task_id": tid, "brief": brief, "message": f"Compiled live research brief with {len(res.get('results') or [])} sources."}
        except asyncio.CancelledError:
            await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
            raise
        except Exception as exc:
            await task_manager.fail_task(tid, str(exc))
            return {"ok": False, "workflow": wf, "task_id": tid, "error": str(exc)}

    if wf == "workspace_setup":
        proj_target = (target or query).strip()
        if not proj_target:
            return {"ok": False, "error": "workspace_setup requires 'target' project or path."}
        resolved = resolve_project_or_path(proj_target, memory)
        folder_arg = str(resolved) if resolved else proj_target
        launch_target = app_name or "Antigravity"
        l1, l2 = await asyncio.gather(
            asyncio.to_thread(launch_application, launch_target, True, 4.0),
            asyncio.to_thread(open_folder_in_explorer, folder_arg, memory),
        )
        await asyncio.sleep(0.4)
        tile_res = await tile_windows(launch_target, resolved.name if resolved else folder_arg, security=security, conversation_id=conversation_id)
        return {
            "ok": bool(l1.get("ok") or l2.get("ok")),
            "workflow": wf,
            "app": l1,
            "folder": l2,
            "tiled": tile_res,
            "message": f"Opened workspace for '{proj_target}' ({launch_target} + Explorer).",
        }

    if wf == "chatgpt_to_antigravity":
        proj = target.strip()
        goal = (query or "").strip()
        if not goal:
            return {"ok": False, "error": "chatgpt_to_antigravity requires 'query' (prompt request)."}
        inspect_note = ""
        if proj:
            resolved = resolve_project_or_path(proj, memory)
            if resolved:
                insp = await asyncio.to_thread(inspect_project_dir, resolved)
                if insp.get("exists"):
                    inspect_note = f"\n\nProject context ({resolved.name}): items={insp.get('top_items')}, configs={list((insp.get('key_configs') or {}).keys())}"
        gpt_res = await ask_chatgpt(
            f"{goal}{inspect_note}".strip(),
            wait_seconds=120,
            copy_response=True,
            security=security,
            task_manager=task_manager,
            conversation_id=conversation_id,
        )
        if not gpt_res.get("ok"):
            return {**gpt_res, "workflow": wf}
        final_prompt = str(gpt_res.get("response") or "").strip()
        if not final_prompt:
            return {"ok": False, "workflow": wf, "error": "ChatGPT returned empty text."}
        prep = await prepare_antigravity_prompt(
            goal=final_prompt,
            project=proj or None,
            memory=memory,
            ai_compose=ai_compose,
            use_exact_prompt=True,
        )
        send_res = await send_to_antigravity_controlled(
            prompt=str(prep.get("prompt") or final_prompt),
            project=prep.get("project"),
            project_path=prep.get("project_path"),
            submit=submit,
            security=security,
            task_manager=task_manager,
            conversation_id=conversation_id,
        )
        return {**send_res, "workflow": wf, "chatgpt_captured": True}

    if wf == "cleanup_tasks":
        removed = db.clear_completed_tasks() if db else 0
        remaining = len(task_manager.get_active_tasks())
        return {"ok": True, "workflow": wf, "removed": removed, "active_remaining": remaining, "message": f"Cleared {removed} finished task(s); {remaining} active remaining."}

    return {
        "ok": False,
        "error": f"Unknown workflow '{workflow_name}'. Available: {', '.join(w['name'] for w in BUILTIN_WORKFLOWS)}",
        "workflows": BUILTIN_WORKFLOWS,
    }
