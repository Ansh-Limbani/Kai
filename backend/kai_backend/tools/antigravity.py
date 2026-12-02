from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

from ..memory import MemoryManager
from ..security import SecurityGate
from ..tasks import TaskManager
from .apps import launch_application
from .computer_control import _bring_to_front, _find_window
from .filesystem import inspect_project_dir, resolve_project_or_path

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None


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
        f"Prepare Antigravity prompt",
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
        await task_manager.update_step(tid, 0, "done", detail=proj_info.get("path", "General prompt"), bubble_message="Drafting Antigravity prompt...")

        if ai_compose is not None:
            context_text = ""
            if proj_info.get("exists"):
                context_text = (
                    f"\nProject name: {proj_info['name']}\n"
                    f"Project path: {proj_info['path']}\n"
                    f"Sample files: {', '.join(proj_info.get('sample_files', [])[:30])}\n"
                    f"Configs: {str(proj_info.get('key_configs', {}))[:1800]}\n"
                )
            compose_instruction = (
                "You are drafting an actionable, thorough engineering prompt to paste into Google Antigravity IDE.\n"
                "Include clear architecture requirements, files/components to inspect or modify, edge cases, and verification steps.\n"
                "Return ONLY the ready-to-paste prompt text with no conversational wrapper.\n"
                f"User goal: {goal}\n{context_text}"
            )
            prompt_text = (await ai_compose(compose_instruction)).strip()
        else:
            prompt_text = goal.strip()

        if not prompt_text:
            prompt_text = goal.strip()

        await task_manager.update_step(tid, 1, "done", detail=f"{len(prompt_text)} chars")
        await task_manager.complete_task(tid, "Prepared engineering prompt for Antigravity.", bubble_message="Prompt ready for Antigravity.")
        return {
            "ok": True,
            "task_id": tid,
            "project": proj_info if proj_info.get("exists") else None,
            "prompt": prompt_text,
        }
    except Exception as exc:
        await task_manager.fail_task(tid, str(exc))
        return {"ok": False, "task_id": tid, "error": str(exc)}


def _place_prompt_in_antigravity_sync(prompt: str, submit: bool = False) -> dict[str, Any]:
    if auto is None:
        return {"ok": False, "error": "Windows UI Automation is unavailable."}

    deadline = time.time() + 10.0
    win = None
    while time.time() < deadline:
        win = _find_window("Antigravity")
        if win:
            break
        time.sleep(0.35)

    if not win:
        return {"ok": False, "error": "Antigravity launched, but its window could not be detected."}

    _bring_to_front(int(win["hwnd"]))
    time.sleep(0.25)

    with auto.UIAutomationInitializerInThread():
        root = auto.ControlFromHandle(int(win["hwnd"]))
        # Find an accessible Edit or Document input box (prefer chat/prompt/message box)
        candidates: list[Any] = []
        queue = [root]
        visited = 0
        while queue and visited < 250:
            ctrl = queue.pop(0)
            visited += 1
            try:
                ctype = ctrl.ControlTypeName or ""
                if ctype in ("EditControl", "DocumentControl"):
                    candidates.append(ctrl)
                queue.extend(ctrl.GetChildren()[:24])
            except Exception:
                continue

        target_editor = None
        for c in candidates:
            name = (c.Name or "").lower()
            if any(k in name for k in ("ask", "prompt", "message", "chat", "antigravity", "type")):
                target_editor = c
                break
        if target_editor is None and candidates:
            target_editor = candidates[-1]

        if target_editor is None:
            return {"ok": False, "error": "Antigravity opened, but no accessible prompt input box was exposed."}

        try:
            target_editor.SetFocus()
        except Exception:
            pass

        placed_via = "clipboard"
        try:
            vp = target_editor.GetValuePattern()
            if vp and not vp.IsReadOnly:
                vp.SetValue(prompt)
                placed_via = "ValuePattern"
            else:
                raise RuntimeError("ReadOnly or no ValuePattern")
        except Exception:
            import win32clipboard

            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(prompt, win32clipboard.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
            rect = target_editor.BoundingRectangle
            if rect and rect.width() > 0 and rect.height() > 0:
                auto.Click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
                time.sleep(0.1)
            auto.SendKeys("{Ctrl}a{Ctrl}v", waitTime=0.02)

        if submit:
            auto.SendKeys("{Enter}", waitTime=0.02)
            return {
                "ok": True,
                "submitted": True,
                "method": placed_via,
                "message": "Prompt placed and submitted to Antigravity.",
            }

        return {
            "ok": True,
            "submitted": False,
            "method": placed_via,
            "message": "Opened Antigravity and placed the prompt in the input field. Review and submit it when ready.",
        }


async def send_to_antigravity_controlled(
    prompt: str,
    *,
    security: SecurityGate,
    task_manager: TaskManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Show the generated prompt for user review, open Antigravity, and place it into the editor."""
    decision = await security.request_confirmation(
        tool_name="send_to_antigravity",
        title="Review Prompt for Google Antigravity",
        description="Review or edit the generated prompt below. KAI will open Google Antigravity and enter it so you can review and submit.",
        details={"editable_prompt": prompt, "auto_submit": False},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Cancelled placing prompt into Antigravity."}

    edited = decision.get("edited_payload") or {}
    final_prompt = str(edited.get("prompt") or prompt).strip()
    auto_submit = bool(edited.get("auto_submit", False))

    task = await task_manager.create_task(
        "Send prompt to Google Antigravity",
        ["Open Google Antigravity", "Locate prompt input field", "Place prompt for review"],
        conversation_id=conversation_id,
        bubble_message="I'm opening Antigravity.",
    )
    tid = task["id"]
    try:
        if not _find_window("Antigravity"):
            launched = launch_application("antigravity")
            if not launched.get("ok"):
                await task_manager.fail_task(tid, launched.get("error") or "Could not launch Antigravity.")
                return launched
        await task_manager.update_step(tid, 0, "done", bubble_message="Locating Antigravity input field...")
        result = await asyncio.to_thread(_place_prompt_in_antigravity_sync, final_prompt, auto_submit)
        if not result.get("ok"):
            await task_manager.fail_task(tid, result.get("error") or "Could not place prompt in Antigravity.")
            return result
        await task_manager.update_step(tid, 1, "done")
        await task_manager.complete_task(tid, result["message"], bubble_message="Prompt ready in Antigravity.")
        result["task_id"] = tid
        result["prompt"] = final_prompt
        return result
    except Exception as exc:
        await task_manager.fail_task(tid, str(exc))
        return {"ok": False, "task_id": tid, "error": str(exc)}
