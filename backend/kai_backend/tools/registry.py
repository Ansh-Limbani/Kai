from __future__ import annotations

from typing import Any, Awaitable, Callable

from ..database import Database
from ..memory import MemoryManager
from ..security import SecurityGate, check_permission
from ..tasks import TaskManager
from .antigravity import prepare_antigravity_prompt, send_to_antigravity_controlled
from .apps import launch_application, launch_terminal, open_url
from .computer_control import (
    capture_screenshot,
    click_ui_element,
    control_window,
    list_windows,
    press_hotkey_controlled,
    read_screen,
    run_shell_command_controlled,
    scroll_screen,
    type_text_controlled,
)
from .filesystem import (
    copy_path_verified,
    create_directory,
    inspect_project_dir,
    move_path_verified,
    open_folder_in_explorer,
    read_text_file,
    rename_path_verified,
    resolve_project_or_path,
    search_files,
)

OPENAI_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "launch_application",
            "description": "Open or launch a Windows application (e.g. Chrome, VS Code, Notepad, File Explorer, Antigravity, WhatsApp, Calculator, Terminal).",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string", "description": "Application name or executable path"}},
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_url",
            "description": "Open an HTTP or HTTPS URL in the default Windows browser.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "List currently open visible Windows desktop windows with titles and process names.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_window",
            "description": "Focus/switch, minimize, maximize, restore, or close an open window by title or app name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Window title or app name"},
                    "operation": {"type": "string", "enum": ["focus", "minimize", "maximize", "restore", "close"]},
                },
                "required": ["target", "operation"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "capture_screenshot",
            "description": "Take a real screenshot of the desktop or a specific window and return the saved PNG file path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "enum": ["desktop", "window"]},
                    "window_title": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_screen",
            "description": "Read visible UI text and interactive controls from the active window or a named window using Windows UI Automation.",
            "parameters": {
                "type": "object",
                "properties": {"window_title": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_ui_element",
            "description": "Click a UI element by accessible name (preferred) or screen coordinates (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "element_name": {"type": "string"},
                    "window_title": {"type": "string"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into a target or active window (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "window_title": {"type": "string"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": "Send a keyboard shortcut like Ctrl+S or Ctrl+Shift+P (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {"type": "string"},
                    "window_title": {"type": "string"},
                },
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_screen",
            "description": "Scroll the active window up or down.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down"]},
                    "amount": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for files or project folders by name across projects or a root directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "root": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_path",
            "description": "Copy a file or project folder (e.g. Needora from D: to C:) with confirmation and byte-level verification.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["source", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_path",
            "description": "Move a file or directory to a new destination with confirmation and verification.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["source", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_path",
            "description": "Rename a file or directory with confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "new_name": {"type": "string"},
                },
                "required": ["path", "new_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_directory",
            "description": "Create a directory path.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_folder",
            "description": "Open a folder or project directory in Windows File Explorer.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Folder path or project name"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_terminal",
            "description": "Launch a Windows Terminal or PowerShell session in a project directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "working_dir": {"type": "string"},
                    "command": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_project",
            "description": "Inspect a project directory's structure, package/build config, and source files.",
            "parameters": {
                "type": "object",
                "properties": {"name_or_path": {"type": "string"}},
                "required": ["name_or_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read lines from a source or text file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "max_lines": {"type": "integer"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_and_send_to_antigravity",
            "description": "Inspect the target project, draft a complete engineering prompt, show it for user review, open Google Antigravity, and place it into the prompt box without forcing unreviewed submission.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "What the prompt should instruct Antigravity to build or fix"},
                    "project": {"type": "string", "description": "Project name or folder path, e.g. Needora"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell_command",
            "description": "Execute a non-destructive Windows PowerShell command when permitted and confirmed by the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "working_dir": {"type": "string"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Save an important user preference or project fact into persistent SQLite memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "content": {"type": "string"},
                    "scope": {"type": "string", "enum": ["global", "project"]},
                },
                "required": ["key", "content"],
            },
        },
    },
]


class ToolExecutor:
    def __init__(
        self,
        *,
        db: Database,
        memory: MemoryManager,
        tasks: TaskManager,
        security: SecurityGate,
        ai_compose: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self.db = db
        self.memory = memory
        self.tasks = tasks
        self.security = security
        self.ai_compose = ai_compose

    async def execute(self, name: str, args: dict[str, Any], *, conversation_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        settings = self.db.get_settings()
        perm_name = "send_to_antigravity" if name == "prepare_and_send_to_antigravity" else name
        denial = check_permission(perm_name, settings.permissions)
        if denial:
            return {"ok": False, "error": denial}

        if name == "launch_application":
            return launch_application(str(args.get("target", "")))
        if name == "open_url":
            return open_url(str(args.get("url", "")))
        if name == "list_windows":
            return {"ok": True, "windows": list_windows()}
        if name == "control_window":
            return await control_window(
                str(args.get("target", "")),
                str(args.get("operation", "focus")),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "capture_screenshot":
            return capture_screenshot(str(args.get("target", "desktop")), args.get("window_title"))
        if name == "read_screen":
            return await read_screen(args.get("window_title"))
        if name == "click_ui_element":
            return await click_ui_element(
                element_name=args.get("element_name"),
                window_title=args.get("window_title"),
                x=args.get("x"),
                y=args.get("y"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "type_text":
            return await type_text_controlled(
                str(args.get("text", "")),
                window_title=args.get("window_title"),
                press_enter=bool(args.get("press_enter", False)),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "press_hotkey":
            return await press_hotkey_controlled(
                str(args.get("keys", "")),
                window_title=args.get("window_title"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "scroll_screen":
            return scroll_screen(str(args.get("direction", "down")), int(args.get("amount", 4)))
        if name == "search_files":
            return {"ok": True, "results": search_files(str(args.get("query", "")), root=args.get("root"), memory=self.memory)}
        if name == "copy_path":
            return await copy_path_verified(
                str(args.get("source", "")),
                str(args.get("destination", "")),
                task_manager=self.tasks,
                security=self.security,
                memory=self.memory,
                conversation_id=conversation_id,
            )
        if name == "move_path":
            return await move_path_verified(
                str(args.get("source", "")),
                str(args.get("destination", "")),
                task_manager=self.tasks,
                security=self.security,
                memory=self.memory,
                conversation_id=conversation_id,
            )
        if name == "rename_path":
            return await rename_path_verified(
                str(args.get("path", "")),
                str(args.get("new_name", "")),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "create_directory":
            return create_directory(str(args.get("path", "")))
        if name == "open_folder":
            raw = str(args.get("path", ""))
            resolved = resolve_project_or_path(raw, self.memory)
            return open_folder_in_explorer(str(resolved or raw))
        if name == "launch_terminal":
            raw_dir = args.get("working_dir")
            if raw_dir:
                resolved = resolve_project_or_path(str(raw_dir), self.memory)
                raw_dir = str(resolved or raw_dir)
            return await launch_terminal(
                working_dir=raw_dir,
                command=args.get("command"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "inspect_project":
            raw = str(args.get("name_or_path", ""))
            resolved = resolve_project_or_path(raw, self.memory)
            if not resolved:
                return {"ok": False, "error": f"Could not find project or path: {raw}"}
            return inspect_project_dir(resolved)
        if name == "read_file":
            return read_text_file(str(args.get("path", "")), int(args.get("start_line", 1)), int(args.get("max_lines", 200)))
        if name == "prepare_and_send_to_antigravity":
            prep = await prepare_antigravity_prompt(
                str(args.get("goal", "")),
                project_name_or_path=args.get("project"),
                memory=self.memory,
                ai_compose=self.ai_compose,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
            if not prep.get("ok"):
                return prep
            return await send_to_antigravity_controlled(
                prep["prompt"],
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
        if name == "run_shell_command":
            return await run_shell_command_controlled(
                str(args.get("command", "")),
                args.get("working_dir"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "remember_fact":
            mem = self.memory.remember(
                str(args.get("key", "")),
                str(args.get("content", "")),
                scope=str(args.get("scope", "global")),
                project_id=project_id,
                source="assistant",
            )
            return {"ok": True, "memory": mem}

        return {"ok": False, "error": f"Unknown tool: {name}"}
