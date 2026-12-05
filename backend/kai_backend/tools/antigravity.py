from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..memory import MemoryManager
from ..security import SecurityGate
from ..tasks import TaskManager
from .apps import find_antigravity_executable, launch_application
from .computer_control import (
    _activate_uia_item,
    _bring_to_front,
    _collect_uia_fast,
    _collect_window_uia_items,
    _find_best_uia_item,
    _paste_text_sync,
    _perform_click,
    list_windows,
)
from .filesystem import inspect_project_dir, resolve_project_or_path
from .ocr import capture_window_image, find_ocr_text_center, ocr_image

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None


def _build_fallback_prompt(goal: str, proj_info: dict[str, Any]) -> str:
    parts = [goal.strip()]
    if proj_info.get("exists"):
        parts.append(
            f"\nTarget Project: {proj_info['name']} ({proj_info['path']})\n"
            f"Relevant Files: {', '.join(proj_info.get('sample_files', [])[:30])}"
        )
    parts.append(
        "\nRequirements:\n"
        "- Inspect the existing codebase conventions, configuration, and types before editing.\n"
        "- Implement clean, production-grade code with input validation, error handling, and no regressions.\n"
        "- Verify the implementation with build/typecheck/tests and summarize the exact files changed."
    )
    return "\n".join(parts).strip()


def _scan_ag_uia(
    root: Any,
    hwnd: int,
    *,
    max_scan: int = 1800,
    timeout_sec: float = 2.4,
) -> list[dict[str, Any]]:
    items = _collect_uia_fast(root, max_scan=max_scan, timeout_sec=timeout_sec)
    if len(items) < 6 and isinstance(hwnd, int) and hwnd > 0:
        extra = _collect_window_uia_items(root, hwnd, cls_name="Chrome_WidgetWin_1", max_scan=max_scan, timeout_sec=timeout_sec)
        if len(extra) > len(items):
            return extra
    return items


def _list_antigravity_windows() -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for w in list_windows(include_kai=False):
        title_low = str(w.get("title") or "").lower()
        proc_low = str(w.get("process") or "").lower()
        real_low = str(w.get("real_process") or "").lower()
        if "antigravity" in proc_low or "antigravity" in real_low or "antigravity" in title_low:
            matches.append(w)
    return matches


def _find_antigravity_window(project_name: str | None = None, project_path: Path | None = None) -> dict[str, Any] | None:
    wins = _list_antigravity_windows()
    if not wins:
        return None
    needles: list[str] = []
    if project_name:
        needles.append(project_name.strip().lower())
    if project_path:
        needles.append(project_path.name.strip().lower())
    needles = [n for n in dict.fromkeys(needles) if n]

    if needles:
        for w in wins:
            tlow = str(w.get("title") or "").lower()
            if any(n in tlow for n in needles):
                return w
        return None
    return wins[0]


def _select_project_in_antigravity_ui(
    hwnd: int,
    project_name: str | None,
    project_path: Path | None,
    win_bounds: dict[str, int] | None,
) -> bool:
    if auto is None:
        return False
    target_label = (project_path.name if project_path else project_name or "").strip()
    if not target_label:
        return False
    target_low = target_label.lower()

    _bring_to_front(hwnd)
    time.sleep(0.28)
    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(hwnd)
        items = _scan_ag_uia(root, hwnd, max_scan=1800, timeout_sec=2.4)

        # 1. If a workspace project entry matching target_label is clickable in UIA (Launchpad / Sidebar), click it
        clickable_types = ("ListItemControl", "ButtonControl", "TreeItemControl", "TabItemControl", "MenuItemControl", "HyperlinkControl")
        best_proj: dict[str, Any] | None = None
        for it in items:
            if it.get("offscreen"):
                continue
            ctype = str(it.get("type") or "")
            name = str(it.get("name") or "").strip()
            nlow = name.lower()
            if not nlow or target_low not in nlow:
                continue
            if ctype in clickable_types:
                if nlow == target_low or nlow.startswith(target_low) or f"\\{target_low}" in nlow or f"/{target_low}" in nlow:
                    best_proj = it
                    break
                if best_proj is None:
                    best_proj = it

        if best_proj is not None:
            _activate_uia_item(best_proj)
            time.sleep(1.8)
            if _find_antigravity_window(project_name, project_path):
                return True
        else:
            # 2. Try OCR click for Recent Project / Workspace link on screen
            img = capture_window_image(hwnd, win_bounds)
            if img is not None:
                ox = int(win_bounds["left"]) if win_bounds else 0
                oy = int(win_bounds["top"]) if win_bounds else 0
                ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                hit = find_ocr_text_center(ocr_res, target_label)
                if hit:
                    _perform_click(hit[0], hit[1])
                    time.sleep(1.8)
                    if _find_antigravity_window(project_name, project_path):
                        return True

        # 3. Quick Open Recent workspace via Ctrl+R (VS Code / Antigravity standard chord)
        query_val = str(project_path) if (project_path and project_path.exists()) else target_label
        _bring_to_front(hwnd)
        time.sleep(0.15)
        auto.SendKeys("{Ctrl}r", waitTime=0.05)
        time.sleep(0.55)
        _paste_text_sync(query_val, clear_first=True, press_enter=True)
        time.sleep(2.2)

    if _find_antigravity_window(project_name, project_path):
        return True
    # Also check if single-window Agent Manager now shows the project loaded inside the window
    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(hwnd)
            post_items = _collect_window_uia_items(root, hwnd, cls_name="Chrome_WidgetWin_1", max_scan=1200, timeout_sec=1.8)
            blob = " ".join(str(it.get("name") or "").lower() for it in post_items[:120])
            if target_low in blob and _pick_antigravity_chat_input(post_items, win_bounds) is not None:
                return True
    except Exception:
        pass
    return False


def _ensure_antigravity_project_window(project_name: str | None, project_path: Path | None) -> tuple[dict[str, Any] | None, str]:
    win = _find_antigravity_window(project_name, project_path)
    if win:
        return win, ""

    existing_wins = _list_antigravity_windows()
    existing_hwnds = {int(w["hwnd"]) for w in existing_wins}

    if project_path and project_path.exists():
        exe = find_antigravity_executable()
        if exe:
            try:
                subprocess.Popen([exe, "--new-window", str(project_path)])
            except OSError as exc:
                return None, f"Failed to launch Antigravity for '{project_path}': {exc}"
        else:
            launched = launch_application("antigravity", wait_for_window=5.0)
            if not launched.get("ok"):
                return None, launched.get("error") or "Could not launch Antigravity."
    else:
        if not existing_wins:
            launched = launch_application("antigravity", wait_for_window=5.0)
            if not launched.get("ok"):
                return None, launched.get("error") or "Could not launch Antigravity."

    deadline = time.time() + 15.0
    tried_ui_select = False
    while time.time() < deadline:
        win = _find_antigravity_window(project_name, project_path)
        if win:
            return win, ""
        all_wins = _list_antigravity_windows()
        if not project_name and not project_path:
            if all_wins:
                return all_wins[0], ""
        elif all_wins:
            target_name = (project_path.name if project_path else project_name or "").lower()
            for w in all_wins:
                tlow = str(w.get("title") or "").lower()
                if int(w["hwnd"]) not in existing_hwnds and target_name and target_name in tlow:
                    return w, ""
            # Once an Antigravity window has settled (e.g., Launchpad/Welcome), actively select the project inside UI
            if not tried_ui_select and (time.time() + 10.5) < deadline:
                tried_ui_select = True
                candidate_win = next((w for w in all_wins if int(w["hwnd"]) not in existing_hwnds), all_wins[0])
                if _select_project_in_antigravity_ui(
                    int(candidate_win["hwnd"]),
                    project_name,
                    project_path,
                    candidate_win.get("bounds"),
                ):
                    return _find_antigravity_window(project_name, project_path) or candidate_win, ""
        time.sleep(0.45)

    # One final check on any open Antigravity window via interactive UI selection before failing
    all_wins = _list_antigravity_windows()
    if all_wins and (project_name or project_path) and not tried_ui_select:
        cand = all_wins[0]
        if _select_project_in_antigravity_ui(int(cand["hwnd"]), project_name, project_path, cand.get("bounds")):
            return _find_antigravity_window(project_name, project_path) or cand, ""

    if project_name or project_path:
        label = project_path.name if project_path else project_name
        return None, f"Opened Antigravity, but could not detect an Antigravity window for project '{label}'."
    return None, "Antigravity launched, but its window could not be detected."


def _pick_antigravity_chat_input(items: list[dict[str, Any]], win_bounds: dict[str, int] | None) -> dict[str, Any] | None:
    """Pick the Antigravity Agent/Chat prompt input box rather than a code editor or search box."""
    bad_keywords = ("find", "search", "filter", "terminal", "command palette", "go to", "extensions", "replace")
    chat_keywords = ("ask anything", "ask", "prompt", "message", "chat", "agent", "antigravity", "follow", "@", "type")

    win_mid_x = None
    if win_bounds:
        win_mid_x = (int(win_bounds["left"]) + int(win_bounds["right"])) // 2

    scored: list[tuple[float, dict[str, Any]]] = []
    for it in items:
        ctype = str(it.get("type") or "")
        if ctype not in ("EditControl", "DocumentControl") and not (
            it.get("focused") and ctype in ("CustomControl", "PaneControl")
        ):
            continue
        if it.get("offscreen"):
            continue
        name = str(it.get("name") or "").lower()
        help_t = str(it.get("help_text") or "").lower()
        val = str(it.get("value") or "").lower()
        combined = f"{name} {help_t} {val}".strip()

        if any(bad in combined for bad in bad_keywords):
            continue

        bounds = it.get("bounds")
        w = (bounds[2] - bounds[0]) if bounds and len(bounds) == 4 else 0
        h = (bounds[3] - bounds[1]) if bounds and len(bounds) == 4 else 0
        if bounds and (w < 60 or h < 14):
            continue

        score = 1.0
        if any(k in combined for k in chat_keywords):
            score += 4.0
        if "ask anything" in combined or "@" in combined:
            score += 3.0
        if ctype in ("EditControl", "DocumentControl"):
            score += 1.0
        # Agent/chat panel usually lives in the right half or bottom of the right sidebar
        if bounds and win_mid_x is not None and bounds[0] >= win_mid_x - 80:
            score += 1.5
        if bounds and win_bounds:
            # Prefer composer near bottom of the window (excluding tiny status inputs)
            rel_y = (bounds[1] - win_bounds["top"]) / max(1, win_bounds["bottom"] - win_bounds["top"])
            if 0.45 <= rel_y <= 0.96:
                score += 1.0
        # Penalize huge full-height DocumentControls (usually the main Monaco code editor)
        if win_bounds and h > (win_bounds["bottom"] - win_bounds["top"]) * 0.45:
            score -= 3.5

        scored.append((score, it))

    if not scored:
        return None
    scored.sort(key=lambda pair: -pair[0])
    return scored[0][1]


def _place_prompt_in_antigravity_sync(
    prompt: str,
    submit: bool = False,
    project_name: str | None = None,
    project_path: Path | None = None,
) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "Windows UI Automation is unavailable."}

    win, err = _ensure_antigravity_project_window(project_name, project_path)
    if not win:
        return {"ok": False, "error": err or "Could not locate Antigravity window."}

    hwnd = int(win["hwnd"])
    _bring_to_front(hwnd)
    time.sleep(0.28)

    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(hwnd)
        win_bounds = win.get("bounds")
        items = _scan_ag_uia(root, hwnd, max_scan=1800, timeout_sec=2.5)
        target_editor = _pick_antigravity_chat_input(items, win_bounds)

        # If chat panel was collapsed/unfocused, try Ctrl+L to open/focus Agent Chat and rescan
        if target_editor is None:
            auto.SendKeys("{Ctrl}l", waitTime=0.05)
            time.sleep(0.55)
            items = _scan_ag_uia(root, hwnd, max_scan=1800, timeout_sec=2.5)
            target_editor = _pick_antigravity_chat_input(items, win_bounds)

        # Try clicking known Agent/Chat sidebar tabs or focused element if composer is still hidden
        if target_editor is None:
            for label_hint in ("Ask anything", "Agent", "New Chat", "Chat", "Cascade", "Toggle Secondary Side Bar"):
                panel_btn = _find_best_uia_item(items, label_hint)
                if panel_btn is not None:
                    _activate_uia_item(panel_btn)
                    time.sleep(0.5)
                    items = _scan_ag_uia(root, hwnd, max_scan=1800, timeout_sec=2.2)
                    target_editor = _pick_antigravity_chat_input(items, win_bounds)
                    if target_editor is not None:
                        break

        placed_via = ""
        if target_editor is not None:
            ok_focus, placed_via, _ = _activate_uia_item(target_editor, focus_only=True)
            if not ok_focus:
                return {
                    "ok": False,
                    "window_title": win["title"],
                    "error": f"Found Antigravity chat input in '{win['title']}', but could not focus it.",
                }
        else:
            # Visual OCR fallback inside Antigravity WebView2/Electron pane
            focused_any = next(
                (it for it in items if it.get("focused") and not it.get("offscreen") and it.get("bounds")),
                None,
            )
            if focused_any is not None and any(
                k in f"{focused_any.get('name', '')} {focused_any.get('help_text', '')}".lower()
                for k in ("ask", "chat", "agent", "prompt", "message", "@")
            ):
                ok_focus, placed_via, _ = _activate_uia_item(focused_any, focus_only=True)
            else:
                img = capture_window_image(hwnd, win_bounds)
                ocr_hit = None
                ocr_text_blob = ""
                if img is not None:
                    ox = int(win_bounds["left"]) if win_bounds else 0
                    oy = int(win_bounds["top"]) if win_bounds else 0
                    ocr_res = ocr_image(img, offset_x=ox, offset_y=oy)
                    ocr_text_blob = str(ocr_res.get("text") or "").lower()
                    for phrase in ("Ask anything", "Write a prompt", "Follow up", "Message Agent", "Type @", "Ask"):
                        ocr_hit = find_ocr_text_center(ocr_res, phrase)
                        if ocr_hit:
                            break
                if ocr_hit:
                    _perform_click(ocr_hit[0], ocr_hit[1])
                    placed_via = "OCR.ChatComposer"
                elif win_bounds and any(w in ocr_text_blob for w in ("agent", "cascade", "ask anything", "new conversation")):
                    # Agent sidebar is open visually while Chromium webview omitted accessibility nodes; focus lower-right composer
                    w = int(win_bounds["right"]) - int(win_bounds["left"])
                    cx = int(win_bounds["left"]) + int(w * 0.84)
                    cy = int(win_bounds["bottom"]) - 88
                    _perform_click(cx, cy)
                    placed_via = "AgentPanel.ComposerFallback"
                else:
                    return {
                        "ok": False,
                        "window_title": win["title"],
                        "error": f"Opened '{win['title']}', but no accessible Antigravity chat prompt box was detected.",
                    }
        time.sleep(0.14)

        _paste_text_sync(prompt, clear_first=True, press_enter=False)
        time.sleep(0.18)

        if submit:
            auto.SendKeys("{Enter}", waitTime=0.03)
            time.sleep(0.38)
            # Check if a Send button still needs clicking (if multiline input retained text)
            items_after = _collect_window_uia_items(root, hwnd, cls_name="Chrome_WidgetWin_1", max_scan=1200, timeout_sec=1.5)
            editor_after = _pick_antigravity_chat_input(items_after, win_bounds)
            still_has_prompt = False
            if editor_after:
                val_after = str(editor_after.get("value") or "").strip()
                if val_after and prompt[:24].strip() in val_after:
                    still_has_prompt = True
            if still_has_prompt:
                clicked_send = False
                for it in items_after:
                    if it.get("type") == "ButtonControl" and not it.get("offscreen"):
                        bname = str(it.get("name") or "").strip().lower()
                        if bname in ("send", "submit", "send message", "run"):
                            _activate_uia_item(it)
                            clicked_send = True
                            time.sleep(0.25)
                            break
                if not clicked_send:
                    auto.SendKeys("{Ctrl}{Enter}", waitTime=0.03)
                    time.sleep(0.25)
            return {
                "ok": True,
                "submitted": True,
                "window_title": win["title"],
                "method": placed_via,
                "message": f"Placed and submitted prompt to Antigravity ({win['title']}).",
            }

        return {
            "ok": True,
            "submitted": False,
            "window_title": win["title"],
            "method": placed_via,
            "message": f"Opened '{win['title']}' and placed the prompt in the Antigravity chat box for review.",
        }


async def prepare_antigravity_prompt(
    goal: str,
    *,
    project_name_or_path: str | None = None,
    memory: MemoryManager,
    ai_compose: Callable[[str], Awaitable[str]] | None = None,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Inspect project files if authorized and generate a complete, grounded Antigravity prompt."""
    task = await task_manager.create_task(
        "Prepare Antigravity prompt",
        [
            "Inspect project context.",
            "Draft engineering prompt.",
            "Ready for review.",
        ],
        conversation_id=conversation_id,
        bubble_message="Inspecting project for Antigravity...",
    )
    tid = task["id"]
    try:
        proj_info: dict[str, Any] = {}
        if project_name_or_path:
            resolved = resolve_project_or_path(project_name_or_path, memory)
            if resolved and resolved.exists():
                proj_info = inspect_project_dir(resolved)
        await task_manager.update_step(
            tid,
            0,
            "done",
            detail=proj_info.get("path", "General prompt"),
            bubble_message="Drafting Antigravity prompt...",
        )

        prompt_text = ""
        if ai_compose is not None:
            context_text = ""
            if proj_info.get("exists"):
                context_text = (
                    f"\nProject name: {proj_info['name']}\n"
                    f"Project path: {proj_info['path']}\n"
                    f"Sample files: {', '.join(proj_info.get('sample_files', [])[:40])}\n"
                    f"Configs: {str(proj_info.get('key_configs', {}))[:1800]}\n"
                )
            compose_instruction = (
                "You are drafting an actionable, thorough engineering prompt to paste into Google Antigravity IDE.\n"
                "Include clear architecture requirements, files/components to inspect or modify, edge cases, and verification steps.\n"
                "Return ONLY the ready-to-paste prompt text with no conversational wrapper.\n"
                f"User goal: {goal}\n{context_text}"
            )
            try:
                prompt_text = (await ai_compose(compose_instruction)).strip()
            except Exception:
                prompt_text = ""

        if not prompt_text:
            prompt_text = _build_fallback_prompt(goal, proj_info)

        await task_manager.update_step(tid, 1, "done", detail=f"{len(prompt_text)} chars")
        await task_manager.complete_task(
            tid,
            "Prepared engineering prompt for Antigravity.",
            bubble_message="Prompt ready for Antigravity.",
        )
        return {
            "ok": True,
            "task_id": tid,
            "project": proj_info if proj_info.get("exists") else None,
            "prompt": prompt_text,
        }
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err_msg = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err_msg)
        return {"ok": False, "task_id": tid, "error": err_msg}


async def send_to_antigravity_controlled(
    prompt: str,
    *,
    project_name_or_path: str | None = None,
    submit: bool = False,
    memory: MemoryManager | None = None,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Show the prompt for user review, focus/open the target Antigravity project window, and enter/submit it."""
    resolved_path: Path | None = None
    if project_name_or_path and memory is not None:
        resolved_path = resolve_project_or_path(project_name_or_path, memory)
    elif project_name_or_path and Path(project_name_or_path).exists():
        resolved_path = Path(project_name_or_path).resolve()

    proj_label = (resolved_path.name if resolved_path else project_name_or_path) or "Active Antigravity"
    action_label = "enter and send it" if submit else "enter it for your review"

    decision = await security.request_confirmation(
        tool_name="send_to_antigravity",
        title=f"Send Prompt to Antigravity ({proj_label})",
        description=f"Review or edit the prompt below. KAI will focus '{proj_label}' in Google Antigravity and {action_label}.",
        details={
            "editable_prompt": prompt,
            "project": proj_label,
            "auto_submit": bool(submit),
        },
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Cancelled placing prompt into Antigravity."}

    edited = decision.get("edited_payload") or {}
    final_prompt = str(edited.get("prompt") or prompt).strip()
    auto_submit = bool(edited.get("auto_submit", submit))

    task = await task_manager.create_task(
        f"Send prompt to Antigravity ({proj_label})",
        ["Focus Antigravity project window", "Locate chat input field", "Place prompt" + (" & submit" if auto_submit else "")],
        conversation_id=conversation_id,
        bubble_message=f"Opening {proj_label} in Antigravity...",
    )
    tid = task["id"]
    try:
        await task_manager.update_step(tid, 0, "in_progress", bubble_message=f"Locating {proj_label} chat box...")
        result = await asyncio.to_thread(
            _place_prompt_in_antigravity_sync,
            final_prompt,
            auto_submit,
            project_name_or_path,
            resolved_path,
        )
        if not result.get("ok"):
            err_msg = str(result.get("error") or "Could not place prompt in Antigravity.")
            await task_manager.fail_task(tid, err_msg)
            return result
        await task_manager.update_step(tid, 0, "done", detail=result.get("window_title", proj_label))
        await task_manager.update_step(tid, 1, "done")
        await task_manager.complete_task(
            tid,
            result["message"],
            bubble_message="Prompt sent to Antigravity." if auto_submit else "Prompt ready in Antigravity.",
        )
        result["task_id"] = tid
        result["prompt"] = final_prompt
        return result
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Cancelled or timed out.", cancelled=True))
        raise
    except Exception as exc:
        err_msg = str(exc).strip() or type(exc).__name__
        await task_manager.fail_task(tid, err_msg)
        return {"ok": False, "task_id": tid, "error": err_msg}
