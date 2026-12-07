from __future__ import annotations

from pathlib import Path
from typing import Any, Awaitable, Callable
import asyncio

from ..database import Database
from ..lexicon import TrilingualLexicon
from ..memory import MemoryManager
from ..security import SecurityGate, check_permission
from ..tasks import TaskManager
from ..training import IndicTrainingEngine
from .antigravity import prepare_antigravity_prompt, send_to_antigravity_controlled
from .apps import (
    close_application,
    launch_application,
    launch_terminal,
    list_installed_apps,
    list_running_apps,
    open_url,
)
from .computer_control import (
    capture_screenshot,
    click_ui_element,
    control_window,
    list_windows,
    mouse_drag_controlled,
    press_hotkey_controlled,
    read_screen,
    run_shell_command_controlled,
    scroll_screen,
    tile_windows,
    type_text_controlled,
    wait_seconds,
)
from .filesystem import (
    compress_archive,
    copy_path_verified,
    create_directory,
    edit_text_file_controlled,
    extract_archive,
    file_info,
    find_duplicate_files,
    grep_files,
    inspect_project_dir,
    list_directory,
    move_path_verified,
    open_folder_in_explorer,
    read_document,
    read_text_file,
    rename_path_verified,
    resolve_project_or_path,
    search_files,
    write_text_file_controlled,
)
from .system_tools import (
    control_media_volume,
    fetch_webpage_text,
    get_clipboard_text,
    get_system_info,
    research_web,
    search_web_browser,
    set_clipboard_text,
)
from .workflows import ask_chatgpt, list_workflows, run_named_workflow, run_ui_sequence, send_app_message, send_discord_dm

OPENAI_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "launch_application",
            "description": "Open or launch an installed Windows desktop app (prefers desktop app over web fallback) or local file/alias (e.g. Chrome, VS Code, ChatGPT, Discord, Antigravity, WhatsApp, Calculator, Terminal, Settings).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "App name, alias, or executable path"},
                    "new_window": {"type": "boolean", "description": "True to launch a new window rather than focusing an existing minimized one"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_application",
            "description": "Close or quit a running Windows application by name or process (graceful WM_CLOSE first; set force=true to terminate tray/background or frozen processes).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "App name, window title, or process name"},
                    "force": {"type": "boolean", "description": "Terminate background/tray or frozen process if graceful close fails"},
                    "all_windows": {"type": "boolean", "description": "Close all matching windows of the app (default true)"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_installed_apps",
            "description": "Search installed Windows apps (Start Menu, Store/UWP, App Paths) before guessing an app name or URL.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Optional app name filter"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_running_apps",
            "description": "List currently running user applications, their processes, PIDs, and visible windows.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Optional app/process filter"}},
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
            "description": "List currently visible non-KAI desktop windows with titles, process names, state (normal/minimized/maximized), and active focus.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_window",
            "description": "Manage an open window: focus/switch, minimize, maximize, restore, close, snap (left/right/top/bottom), center, move monitor, pin/unpin on top, or minimize others/all.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Window title or app name (can be empty for minimize_all)"},
                    "operation": {
                        "type": "string",
                        "enum": [
                            "focus",
                            "minimize",
                            "maximize",
                            "restore",
                            "close",
                            "snap_left",
                            "snap_right",
                            "snap_top",
                            "snap_bottom",
                            "center",
                            "next_monitor",
                            "move_to_monitor",
                            "minimize_others",
                            "minimize_all",
                            "pin",
                            "unpin",
                            "move",
                            "resize",
                        ],
                    },
                    "all_windows": {"type": "boolean"},
                    "monitor_index": {"type": "integer", "description": "1-based display index for move_to_monitor"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "width": {"type": "integer"},
                    "height": {"type": "integer"},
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
            "description": "Read visible UI text, interactive buttons/inputs, and screen coordinates from the active window or a named window using deep Windows UI Automation + automatic Windows OCR fallback.",
            "parameters": {
                "type": "object",
                "properties": {
                    "window_title": {"type": "string"},
                    "include_ocr": {"type": "boolean", "description": "Force visual Windows OCR extraction alongside UI Automation"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_ui_element",
            "description": "Click, right-click, or double-click a UI element by accessible name or visible OCR text (preferred) or screen coordinates (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "element_name": {"type": "string"},
                    "window_title": {"type": "string"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "double"]},
                    "scroll_to_find": {"type": "boolean", "description": "Scroll inside the window up to 3 times if element is not immediately visible"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type or paste text into a target input box or active window (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "window_title": {"type": "string"},
                    "target_element": {"type": "string", "description": "Optional UI element/input label to click & focus before typing"},
                    "clear_first": {"type": "boolean", "description": "Select all (Ctrl+A) before pasting text"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_seconds",
            "description": "Pause briefly (0.2 to 15 seconds) while waiting for an application window or generation to update.",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "description": "Seconds to wait (max 15)"},
                },
                "required": ["seconds"],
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
            "description": "Scroll vertically or horizontally inside a target window, coordinates, or active window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                    "amount": {"type": "integer"},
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
            "description": "Copy a file or project folder (e.g. from C:\\Projects\\MyApp to D:\\Backup) with confirmation and byte-level verification.",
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
            "name": "read_document",
            "description": "Extract readable text from a Word (.docx), PDF, Markdown, or plain-text file so it can be summarized or analyzed. PDF requires the optional docs extra.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "max_chars": {"type": "integer", "description": "Maximum characters to return (default 20000)."},
                    "max_pages": {"type": "integer", "description": "Maximum PDF pages to extract (default 60)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_duplicates",
            "description": "Find byte-identical duplicate files under a folder, grouped by SHA-256, with wasted space totals.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Folder to scan."},
                    "min_bytes": {"type": "integer", "description": "Ignore files smaller than this (default 1)."},
                    "limit": {"type": "integer", "description": "Maximum duplicate groups to return (default 50)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compress_archive",
            "description": "Create a .zip or .tar(.gz) archive from one or more files/folders. Refuses to overwrite an existing archive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "paths": {"type": "array", "items": {"type": "string"}, "description": "Files or folders to include."},
                    "destination": {"type": "string", "description": "Archive path ending in .zip, .tar, .tar.gz, or .tgz."},
                },
                "required": ["paths", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "extract_archive",
            "description": "Extract a .zip or .tar archive into a destination folder, skipping path-traversal entries.",
            "parameters": {
                "type": "object",
                "properties": {
                    "archive_path": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["archive_path", "destination"],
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
            "description": "Open or focus the target project's Google Antigravity window (e.g. MyApp), draft or pass an engineering prompt, show it for review, place it into the Antigravity chat box, and optionally submit it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "Goal to build/fix, or the exact ready prompt when use_exact_prompt=true"},
                    "project": {"type": "string", "description": "Project name or folder path, e.g. MyApp"},
                    "submit": {"type": "boolean", "description": "True to submit/send the prompt in Antigravity when requested by the user; false to place for review"},
                    "use_exact_prompt": {"type": "boolean", "description": "True if goal already contains a complete prompt (e.g. generated by ChatGPT) to send without rewriting"},
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_discord_dm",
            "description": "Open Discord Desktop, switch via Quick Switcher to a direct message with the exact recipient, verify the chat target, and send the message (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Discord username or DM contact name (e.g. Alex)"},
                    "message": {"type": "string", "description": "Exact direct message text to send"},
                },
                "required": ["recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_chatgpt",
            "description": "Open ChatGPT Desktop, submit a prompt, wait for ChatGPT to finish generating, and capture the full generated response.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Instruction or prompt to send to ChatGPT"},
                    "new_chat": {"type": "boolean", "description": "Start a new ChatGPT thread first (default true)"},
                },
                "required": ["prompt"],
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
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List files and subfolders inside a directory or project/special folder (e.g. Downloads, Desktop, C:\\Projects\\MyApp).",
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
            "name": "write_file",
            "description": "Create or save a text file (confirmation-gated; requires overwrite=true to overwrite an existing file).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "overwrite": {"type": "boolean"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_media",
            "description": "Control Windows audio volume or media playback (volume_up, volume_down, mute, unmute, play_pause, next_track, prev_track, stop_media).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["volume_up", "volume_down", "mute", "unmute", "play_pause", "next_track", "prev_track", "stop_media"],
                    },
                    "steps": {"type": "integer", "description": "Volume change steps (1-15, default 3)"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_clipboard",
            "description": "Read the current plain text from the Windows clipboard.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_clipboard",
            "description": "Copy text into the Windows clipboard.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_info",
            "description": "Get live Windows system info: local date/time, CPU cores, RAM usage, disk free space across drives, and battery status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Open a web search in the default browser on Google, YouTube, GitHub, Bing, DuckDuckGo, or Stack Overflow.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "engine": {"type": "string", "enum": ["google", "youtube", "github", "bing", "duckduckgo", "stackoverflow"]},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": "Fetch and read readable plain text from an HTTP/HTTPS URL.",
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
            "name": "list_tasks",
            "description": "List active and recent KAI background tasks, file operations, and reminders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": [
                            "all",
                            "in_progress",
                            "verifying",
                            "needs_approval",
                            "paused",
                            "blocked",
                            "completed",
                            "failed",
                            "cancelled",
                        ],
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_task",
            "description": "Cancel an in-progress task or reminder by task_id, or pass 'all' to cancel all active tasks.",
            "parameters": {
                "type": "object",
                "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pause_task",
            "description": "Pause an in-progress background task at its next safe checkpoint. Pass 'all' to pause every active task. Resumable with resume_task.",
            "parameters": {
                "type": "object",
                "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resume_task",
            "description": "Resume a paused or blocked background task by task_id, or pass 'all' to resume every paused task.",
            "parameters": {
                "type": "object",
                "properties": {"task_id": {"type": "string"}},
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_timer",
            "description": "Schedule a background timer or reminder that runs concurrently and notifies the user with companion badge + speech when done.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "What the reminder is for"},
                    "seconds": {"type": "number", "description": "Delay in seconds (convert minutes*60)"},
                },
                "required": ["label", "seconds"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_app_message",
            "description": "Open a desktop messaging app (Discord, WhatsApp, Telegram, Slack, Microsoft Teams), find a recipient/chat, verify it matches, and send a message (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Messaging app name (Discord, WhatsApp, Telegram, Slack, Microsoft Teams)"},
                    "recipient": {"type": "string", "description": "Contact name, username, channel, or DM recipient"},
                    "message": {"type": "string", "description": "Exact message text to send"},
                },
                "required": ["app_name", "recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_ui_sequence",
            "description": "Execute a multi-step UI automation sequence in a single confirmation gate (focus, click, right_click, double_click, type, hotkey, scroll, wait, read_screen).",
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "description": "Ordered list of UI steps",
                        "items": {
                            "type": "object",
                            "properties": {
                                "action": {"type": "string", "enum": ["focus", "click", "right_click", "double_click", "type", "hotkey", "scroll", "wait", "read_screen"]},
                                "element_name": {"type": "string"},
                                "target_element": {"type": "string"},
                                "text": {"type": "string"},
                                "keys": {"type": "string"},
                                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                                "amount": {"type": "integer"},
                                "seconds": {"type": "number"},
                                "window_title": {"type": "string"},
                                "x": {"type": "integer"},
                                "y": {"type": "integer"},
                                "clear_first": {"type": "boolean"},
                                "press_enter": {"type": "boolean"},
                                "scroll_to_find": {"type": "boolean"},
                                "include_ocr": {"type": "boolean"},
                            },
                            "required": ["action"],
                        },
                    },
                    "window_title": {"type": "string", "description": "Default target window title across steps"},
                    "stop_on_error": {"type": "boolean", "description": "Abort remaining steps if a step fails (default true)"},
                },
                "required": ["steps"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_drag",
            "description": "Drag the mouse pointer from (start_x, start_y) to (end_x, end_y) across a window or screen (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer"},
                    "start_y": {"type": "integer"},
                    "end_x": {"type": "integer"},
                    "end_y": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right"]},
                    "window_title": {"type": "string"},
                },
                "required": ["start_x", "start_y", "end_x", "end_y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "tile_windows",
            "description": "Arrange two open Windows applications side-by-side in split screen on the current monitor (confirmation-gated).",
            "parameters": {
                "type": "object",
                "properties": {
                    "left_window": {"type": "string", "description": "Title/app query for left half window"},
                    "right_window": {"type": "string", "description": "Title/app query for right half window"},
                },
                "required": ["left_window", "right_window"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_screen_with_vision",
            "description": "Capture the desktop or a target window and visually analyze it with a multimodal vision model (with UIA/OCR fallback) to understand icons, layouts, errors, or custom canvases.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "What you want to inspect or locate visually on the screen"},
                    "window_title": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_files",
            "description": "Search inside text/code files for a string or regular expression within a project name or folder path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "path_or_project": {"type": "string", "description": "Registered project name (e.g. 'MyApp') or directory/file path"},
                    "file_pattern": {"type": "string", "description": "Optional filename glob such as '*.py' or '*.tsx'"},
                    "regex": {"type": "boolean"},
                    "case_sensitive": {"type": "boolean"},
                    "max_matches": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Perform an exact search-and-replace edit on a UTF-8 text/code file (confirmation-gated; fails cleanly if old_text is missing or ambiguous).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_info",
            "description": "Get file or folder metadata (size, line count, created/modified timestamps, resolved path).",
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
            "name": "forget_fact",
            "description": "Delete a saved persistent memory entry by memory ID or exact key name.",
            "parameters": {
                "type": "object",
                "properties": {"key_or_id": {"type": "string"}},
                "required": ["key_or_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_projects",
            "description": "List, add (with user-provided folder path), or remove user projects in KAI's workspace sidebar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "add", "remove"]},
                    "name": {"type": "string", "description": "Project display name (optional on add; defaults to folder name)"},
                    "folder_path": {"type": "string", "description": "Local folder path for the project (required for add)"},
                    "description": {"type": "string", "description": "Optional short description of the project"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "research_web",
            "description": "Search the live web and extract key page text (DuckDuckGo + instant summary + top page excerpts) to answer questions directly without opening a browser tab.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer", "description": "Number of search results (1-8, default 5)"},
                    "fetch_top": {"type": "integer", "description": "Number of top pages to extract full snippets from (0-3, default 2)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_tasks",
            "description": "Search and filter KAI background tasks, sub-workers, step logs, and audit history by keyword or status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional search keyword (e.g. 'WhatsApp', 'Discord', 'failed')"},
                    "status": {"type": "string", "enum": ["all", "in_progress", "completed", "failed", "cancelled"]},
                    "include_audit": {"type": "boolean", "description": "Also return recent matching action audit records (default true)"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_workflows",
            "description": "List built-in multi-step KAI automation workflows (system health, deep project scan, live research brief, workspace split-screen, ChatGPT->Antigravity, cleanup).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_workflow",
            "description": "Execute a named built-in multi-step workflow cleanly (system_health_audit, project_deep_scan, research_brief, workspace_setup, chatgpt_to_antigravity, cleanup_tasks).",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_name": {"type": "string"},
                    "target": {"type": "string", "description": "Optional project name or folder path"},
                    "query": {"type": "string", "description": "Optional research topic or ChatGPT prompt goal"},
                    "app_name": {"type": "string", "description": "Optional editor/app name for workspace_setup"},
                    "submit": {"type": "boolean"},
                    "copy_to_clipboard": {"type": "boolean"},
                },
                "required": ["workflow_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "dispatch_subworkers",
            "description": "Divide a compound multi-task user order across 2-6 specialized parallel sub-agent workers running concurrently in Flash mode (desktop_ops, comms_worker, code_researcher, web_researcher, ai_bridge, workflow_runner).",
            "parameters": {
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "description": "Independent sub-tasks to run concurrently",
                        "items": {
                            "type": "object",
                            "properties": {
                                "role": {"type": "string", "description": "Short worker label, e.g. 'Discord Messenger', 'Project Scanner'"},
                                "goal": {"type": "string", "description": "Complete self-contained action or research objective for this sub-worker"},
                                "specialty": {
                                    "type": "string",
                                    "enum": ["desktop_ops", "comms_worker", "code_researcher", "web_researcher", "ai_bridge", "workflow_runner"],
                                },
                            },
                            "required": ["goal"],
                        },
                    }
                },
                "required": ["tasks"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "teach_kai",
            "description": "Teach KAI a new Gujarati, Hindi, Gujlish, Hinglish, or English phrase paired with its exact tool action and arguments, hot-reloading live understanding immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "utterance": {"type": "string"},
                    "tool_name": {"type": "string"},
                    "arguments": {"type": "object"},
                    "normalized_intent": {"type": "string"},
                    "language": {"type": "string", "enum": ["gu", "hi", "gujlish", "hinglish", "en"]},
                    "assistant_reply": {"type": "string"},
                },
                "required": ["utterance", "tool_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "train_kai_from_ai",
            "description": "Generate and validate new Gujarati, Hindi, Gujlish, and Hinglish command-to-tool training pairs using Free Cloud AI (OpenRouter/Groq/Gemini/NVIDIA) or ChatGPT Desktop (zero local laptop heat), saving and hot-reloading KAI's live NLU.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Domain or workflows to generate examples for"},
                    "languages": {"type": "array", "items": {"type": "string"}},
                    "count": {"type": "integer", "description": "Examples to generate (3-30, default 12)"},
                    "source": {"type": "string", "enum": ["auto", "chatgpt_desktop", "cloud_free", "teacher_llm"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "export_finetune_dataset",
            "description": "Export KAI's trained Gujarati/Hindi/mixed dataset into Cloud-Ready ChatML tool-calling JSONL + QLoRA script and a Gujarati iNLTK/ULMFiT intent-classifier Colab bundle (goru001/nlp-for-gujarati, zero local GPU).",
            "parameters": {
                "type": "object",
                "properties": {
                    "format": {
                        "type": "string",
                        "description": "Export target: 'all' (default), 'chatml_colab', or 'gujarati_inltk_colab'.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "training_status",
            "description": "Inspect KAI's multilingual Gujarati/Hindi training dataset statistics and test semantic retrieval on a query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_dictionary",
            "description": "Look up exact Gujarati, Hindi, and English word meanings, stems, and translations from KAI's 279k-entry trilingual offline/online dictionary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "term": {"type": "string", "description": "Word or short term in English, Gujarati, or Hindi"},
                    "source_lang": {"type": "string", "enum": ["auto", "en", "gu", "hi"]},
                },
                "required": ["term"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sync_dictionaries",
            "description": "Refresh KAI's trilingual Gujarati, Hindi, and English dictionaries from open online sources.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

UI_SERIALIZED_TOOLS = {
    "send_discord_dm",
    "send_app_message",
    "run_ui_sequence",
    "ask_chatgpt",
    "prepare_and_send_to_antigravity",
    "click_ui_element",
    "type_text",
    "press_hotkey",
    "control_window",
    "tile_windows",
    "mouse_drag",
    "scroll_screen",
    "analyze_screen_with_vision",
}

_SPECIALIST_TOOL_GROUPS: dict[str, set[str]] = {
    "desktop_ops": {
        "launch_application", "close_application", "list_installed_apps", "list_running_apps",
        "list_windows", "control_window", "tile_windows", "capture_screenshot", "read_screen",
        "analyze_screen_with_vision", "click_ui_element", "type_text", "press_hotkey",
        "scroll_screen", "run_ui_sequence", "mouse_drag", "wait_seconds", "control_media",
    },
    "comms_worker": {
        "send_app_message", "send_discord_dm", "launch_application", "read_screen",
        "analyze_screen_with_vision", "list_windows", "get_clipboard", "set_clipboard",
    },
    "code_researcher": {
        "inspect_project", "manage_projects", "list_directory", "search_files", "grep_files", "read_file", "read_document",
        "find_duplicates", "compress_archive", "extract_archive",
        "file_info", "write_file", "edit_file", "copy_path", "move_path", "rename_path",
        "create_directory", "open_folder", "launch_terminal", "run_shell_command", "run_workflow",
    },
    "web_researcher": {
        "research_web", "fetch_webpage", "search_web", "open_url", "set_clipboard",
        "get_clipboard", "write_file", "run_workflow",
    },
    "ai_bridge": {
        "ask_chatgpt", "prepare_and_send_to_antigravity", "inspect_project", "read_file", "read_document",
        "grep_files", "get_clipboard", "set_clipboard", "run_workflow",
    },
    "workflow_runner": {
        "find_tasks", "list_tasks", "cancel_task", "pause_task", "resume_task", "schedule_timer", "list_workflows",
        "find_duplicates", "compress_archive", "extract_archive",
        "run_workflow", "manage_projects", "get_system_info", "control_media", "remember_fact", "forget_fact",
        "get_clipboard", "set_clipboard", "launch_application",
        "teach_kai", "train_kai_from_ai", "export_finetune_dataset", "training_status",
        "lookup_dictionary", "sync_dictionaries",
    },
}


def select_tools_for_query(
    query: str,
    full_schema: list[dict[str, Any]] | None = None,
    *,
    specialist: str | None = None,
    include_subworkers: bool = True,
) -> list[dict[str, Any]]:
    """Prune the 50+ tool schema down to high-precision domain tools so LLM accuracy and speed stay sharp."""
    schema = full_schema if full_schema is not None else OPENAI_TOOLS_SCHEMA
    if specialist and specialist in _SPECIALIST_TOOL_GROUPS:
        allowed = _SPECIALIST_TOOL_GROUPS[specialist]
        return [t for t in schema if t["function"]["name"] in allowed]

    low = f" {(query or '').lower()} "
    chosen: set[str] = {
        "launch_application", "list_windows", "read_screen", "get_system_info",
        "research_web", "find_tasks", "run_workflow", "get_clipboard",
    }
    if include_subworkers:
        chosen.add("dispatch_subworkers")

    domain_signals: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("comms_worker", (
            "message", "msg", "dm", "text", "send", "hi", "hello", "reply",
            "discord", "whatsapp", "telegram", "slack", "teams", "contact", "mom", "dad",
            "વોટ્સએપ", "વોટ્સઅપ", "ડિસ્કોર્ડ", "ટેલિગ્રામ", "સ્લેક", "મેસેજ", "મોકલ", "મમ્મી", "પપ્પા", "હાય", "હેલો", "mokal", "mokli",
            "व्हाट्सएप", "डिस्कॉर्ड", "मेसेज", "मैसेज", "भेजो", "मम्मी", "पापा", "bhej",
        )),
        ("ai_bridge", (
            "chatgpt", "gpt", "antigravity", "prompt", "clipboard", "copied", "paste", "bridge",
            "ચેટજીપીટી", "એન્ટિગ્રેવિટી", "એન્ટીગ્રેવિટી", "પ્રોમ્પ્ટ", "ક્લિપબોર્ડ", "કોપી",
            "चैटजीपीटी", "एंटीग्रैविटी", "प्रॉम्प्ट", "क्लिपबोर्ड", "कॉपी",
        )),
        ("code_researcher", (
            "project", "code", "file", "folder", "dir", "grep", "search files", "edit", "write",
            "copy", "move", "rename", "create", "terminal", "shell", "powershell", "bug",
            "git", "todo", "repo", "src", "backend", "frontend", "workspace",
            "downloads", "desktop", "documents", "pictures",
            "document", "pdf", "docx", "word file", "resume", "report", "summarize file",
            "zip", "unzip", "archive", "compress", "extract", "duplicate", "duplicates", "same file",
            "ઝિપ", "અનઝિપ", "આર્કાઇવ", "કમ્પ્રેસ", "એક્સટ્રેક્ટ", "ડુપ્લિકેટ", "એકસરખી ફાઇલ",
            "પ્રોજેક્ટ", "ફાઈલ", "ફાઇલ", "ફોલ્ડર", "કોડ", "ટર્મિનલ", "ડાઉનલોડ", "ડાઉનલોડ્સ", "ડેસ્કટોપ", "ડોક્યુમેન્ટ", "પિક્ચર્સ",
            "ज़िप", "संग्रह", "डुप्लिकेट",
            "दस्तावेज़", "पीडीएफ", "रिपोर्ट",
            "प्रोजेक्ट", "फ़ाइल", "फोल्डर", "कोड",
        )),
        ("web_researcher", (
            "search", "research", "online", "web", "google", "youtube", "github", "http", "https",
            "url", "link", "site", "page", "article", "news", "docs", "latest", "find out", "how to",
            "શોધ", "સર્ચ", "ઓનલાઇન", "ગૂગલ", "યુટ્યુબ", "યૂટ્યુબ", "વેબ", "માહિતી", "shodh",
            "खोज", "सर्च", "ऑनलाइन", "गूगल", "यूट्यूब", "जानकारी", "dhundh",
        )),
        ("desktop_ops", (
            "open", "close", "quit", "kill", "window", "focus", "snap", "tile", "split",
            "minimize", "maximize", "restore", "click", "type", "hotkey", "press", "scroll", "drag",
            "screenshot", "screen", "see", "look", "vision", "volume", "mute", "unmute", "music", "song", "play", "pause", "next", "previous",
            "ખોલ", "બંધ", "ચાલુ", "ટાઇલ", "બાજુ", "વિન્ડો", "સ્ક્રીન", "વોલ્યુમ", "અવાજ", "ચલાવ", "વગાડ", "પોઝ",
            "મ્યૂટ", "મ્યુટ", "અનમ્યૂટ", "ગીત", "ગાણું", "સંગીત", "મિનિમાઇઝ", "મેક્સિમાઇઝ", "રિસ્ટોર", "ફોકસ", "નાનું", "મોટું",
            "khol", "kholi", "bandh", "avaj", "vadhar", "ghatad", "ochho", "ganu", "git",
            "खोल", "बंद", "विंडो", "स्क्रीन", "वॉल्यूम", "चलाओ",
        )),
        ("workflow_runner", (
            "task", "workflow", "timer", "remind", "schedule", "cancel", "clear", "memory",
            "remember", "recall", "forget", "health", "audit", "brief", "cpu", "ram", "battery", "disk",
            "train", "finetune", "fine-tune", "teach", "gujarati", "hindi", "indic", "ollama", "dataset",
            "dictionary", "meaning", "mean", "translate", "translation", "define", "lexicon", "vocab",
            "ટાસ્ક", "ટાઇમર", "ટાયમર", "મિનિટ", "સેકન્ડ", "યાદ", "નોંધી", "સેવ", "મેમરી", "કહ્યું હતું",
            "બેટરી", "સીપીયુ", "ડિસ્ક", "રેમ", "વર્કફ્લો", "ટ્રેનિંગ", "શીખવ", "ગુજરાતી",
            "શબ્દકોશ", "અર્થ", "મતલબ", "ભાષાંતર", "ડિક્શનરી",
            "અવાજ", "વોલ્યુમ", "મ્યૂટ", "અનમ્યૂટ", "ગીત", "ગાણું", "yaad", "yad", "shabdkosh", "arth",
            "टास्क", "टाइमर", "मिनट", "याद", "बैटरी", "सीपीयू", "मेमोरी",
            "शब्दकोश", "अर्थ", "मतलब", "अनुवाद", "डिक्शनरी",
        )),
    )

    matched_domains = 0
    for dom, cues in domain_signals:
        if any(cue in low for cue in cues):
            chosen.update(_SPECIALIST_TOOL_GROUPS[dom])
            matched_domains += 1

    # Always keep full schema fallback minimal bloat for ambiguous conversational requests
    if matched_domains == 0:
        for dom in ("desktop_ops", "comms_worker", "web_researcher", "workflow_runner"):
            chosen.update(list(_SPECIALIST_TOOL_GROUPS[dom])[:6])

    pruned = [t for t in schema if t["function"]["name"] in chosen]
    return pruned or schema

_UI_LOCK_WAIT_SEC = 25.0


def _ui_timeout_for(name: str) -> float:
    if name == "ask_chatgpt":
        return 140.0
    if name in ("send_app_message", "send_discord_dm", "run_ui_sequence", "prepare_and_send_to_antigravity"):
        return 55.0
    return 25.0


class ToolExecutor:
    def __init__(
        self,
        *,
        db: Database,
        memory: MemoryManager,
        tasks: TaskManager,
        security: SecurityGate,
        ai_compose: Callable[[str], Awaitable[str]] | None = None,
        cloud_train_fn: Callable[[str], Awaitable[tuple[str, str]]] | None = None,
        vision_analyze: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        subworker_dispatch: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        training_engine: IndicTrainingEngine | None = None,
        lexicon: TrilingualLexicon | None = None,
    ) -> None:
        self.db = db
        self.memory = memory
        self.tasks = tasks
        self.security = security
        self.ai_compose = ai_compose
        self.cloud_train_fn = cloud_train_fn
        self.vision_analyze = vision_analyze
        self.subworker_dispatch = subworker_dispatch
        self.trainer = training_engine or IndicTrainingEngine(db, {str(t["function"]["name"]) for t in OPENAI_TOOLS_SCHEMA})
        self.lexicon = lexicon or TrilingualLexicon(db.data_dir)
        self._ui_lock = asyncio.Lock()

    async def execute(self, name: str, args: dict[str, Any], *, conversation_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        settings = self.db.get_settings()
        perm_name = "send_to_antigravity" if name == "prepare_and_send_to_antigravity" else name
        denial = check_permission(perm_name, settings.permissions)
        if denial:
            return {"ok": False, "error": denial}

        if name in UI_SERIALIZED_TOOLS:
            ui_timeout = _ui_timeout_for(name)
            try:
                await asyncio.wait_for(self._ui_lock.acquire(), timeout=_UI_LOCK_WAIT_SEC)
            except asyncio.TimeoutError:
                return {"ok": False, "error": f"Desktop UI is still busy with a previous action; please retry '{name}' in a moment."}
            try:
                return await asyncio.wait_for(
                    self._dispatch(name, args, conversation_id=conversation_id, project_id=project_id),
                    timeout=ui_timeout,
                )
            except asyncio.TimeoutError:
                return {"ok": False, "error": f"Timed out after {int(ui_timeout)}s while automating '{name}'."}
            finally:
                self._ui_lock.release()
        return await self._dispatch(name, args, conversation_id=conversation_id, project_id=project_id)

    async def _dispatch(self, name: str, args: dict[str, Any], *, conversation_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:

        if name == "launch_application":
            return await asyncio.to_thread(
                launch_application,
                str(args.get("target", "")),
                bool(args.get("new_window", False)),
                3.0,
            )
        if name == "close_application":
            return await close_application(
                str(args.get("target", "")),
                force=bool(args.get("force", False)),
                all_windows=bool(args.get("all_windows", True)),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "list_installed_apps":
            return list_installed_apps(str(args.get("query", "")))
        if name == "list_running_apps":
            return list_running_apps(str(args.get("query", "")))
        if name == "open_url":
            return open_url(str(args.get("url", "")))
        if name == "list_windows":
            return {"ok": True, "windows": list_windows()}
        if name == "control_window":
            return await control_window(
                str(args.get("target", "")),
                str(args.get("operation", "focus")),
                all_windows=bool(args.get("all_windows", False)),
                x=args.get("x"),
                y=args.get("y"),
                width=args.get("width"),
                height=args.get("height"),
                monitor_index=args.get("monitor_index"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "capture_screenshot":
            return capture_screenshot(str(args.get("target", "desktop")), args.get("window_title"))
        if name == "read_screen":
            return await read_screen(args.get("window_title"), include_ocr=bool(args.get("include_ocr", False)))
        if name == "click_ui_element":
            click_kwargs: dict[str, Any] = {}
            if args.get("button") is not None:
                click_kwargs["button"] = str(args.get("button"))
            if args.get("scroll_to_find") is not None:
                click_kwargs["scroll_to_find"] = bool(args.get("scroll_to_find"))
            return await click_ui_element(
                element_name=args.get("element_name"),
                window_title=args.get("window_title"),
                x=args.get("x"),
                y=args.get("y"),
                security=self.security,
                conversation_id=conversation_id,
                **click_kwargs,
            )
        if name == "type_text":
            return await type_text_controlled(
                str(args.get("text", "")),
                window_title=args.get("window_title"),
                target_element=args.get("target_element"),
                clear_first=bool(args.get("clear_first", False)),
                press_enter=bool(args.get("press_enter", False)),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "wait_seconds":
            return await wait_seconds(float(args.get("seconds", 2.0)), security=self.security)
        if name == "press_hotkey":
            return await press_hotkey_controlled(
                str(args.get("keys", "")),
                window_title=args.get("window_title"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "scroll_screen":
            scroll_kwargs: dict[str, Any] = {}
            if args.get("window_title"):
                scroll_kwargs["window_title"] = str(args.get("window_title"))
            if args.get("x") is not None:
                scroll_kwargs["x"] = int(args["x"])
            if args.get("y") is not None:
                scroll_kwargs["y"] = int(args["y"])
            return scroll_screen(str(args.get("direction", "down")), int(args.get("amount", 4)), **scroll_kwargs)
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
        if name == "read_document":
            return read_document(
                str(args.get("path", "")),
                max_chars=int(args.get("max_chars", 20000)),
                max_pages=int(args.get("max_pages", 60)),
            )
        if name == "find_duplicates":
            return find_duplicate_files(
                str(args.get("path", "")),
                min_bytes=int(args.get("min_bytes", 1)),
                limit=int(args.get("limit", 50)),
            )
        if name == "compress_archive":
            raw_paths = args.get("paths") or []
            if isinstance(raw_paths, str):
                raw_paths = [raw_paths]
            return compress_archive([str(p) for p in raw_paths], str(args.get("destination", "")))
        if name == "extract_archive":
            return extract_archive(str(args.get("archive_path", "")), str(args.get("destination", "")))
        if name == "prepare_and_send_to_antigravity":
            goal_text = str(args.get("goal", ""))
            proj_arg = args.get("project")
            submit_flag = bool(args.get("submit", False))
            use_exact = bool(args.get("use_exact_prompt", False))
            if use_exact and goal_text.strip():
                prompt_to_send = goal_text.strip()
            else:
                prep = await prepare_antigravity_prompt(
                    goal_text,
                    project_name_or_path=proj_arg,
                    memory=self.memory,
                    ai_compose=self.ai_compose,
                    task_manager=self.tasks,
                    conversation_id=conversation_id,
                )
                if not prep.get("ok"):
                    return prep
                prompt_to_send = prep["prompt"]
            return await send_to_antigravity_controlled(
                prompt_to_send,
                project_name_or_path=proj_arg,
                submit=submit_flag,
                memory=self.memory,
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
        if name == "send_discord_dm":
            return await send_discord_dm(
                str(args.get("recipient", "")),
                str(args.get("message", "")),
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
        if name == "ask_chatgpt":
            return await ask_chatgpt(
                str(args.get("prompt", "")),
                new_chat=bool(args.get("new_chat", True)),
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
        if name == "list_directory":
            raw = str(args.get("path", ""))
            resolved = resolve_project_or_path(raw, self.memory)
            return list_directory(str(resolved or raw))
        if name == "write_file":
            return await write_text_file_controlled(
                str(args.get("path", "")),
                str(args.get("content", "")),
                overwrite=bool(args.get("overwrite", False)),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "control_media":
            return control_media_volume(str(args.get("action", "")), int(args.get("steps", 3)))
        if name == "get_clipboard":
            return get_clipboard_text()
        if name == "set_clipboard":
            return set_clipboard_text(str(args.get("text", "")))
        if name == "get_system_info":
            return get_system_info()
        if name == "search_web":
            return search_web_browser(str(args.get("query", "")), str(args.get("engine", "google")))
        if name == "fetch_webpage":
            return await fetch_webpage_text(str(args.get("url", "")))
        if name == "list_tasks":
            status_filter = str(args.get("status", "all")).lower()
            rows = self.db.list_tasks(limit=30)
            if status_filter != "all":
                rows = [r for r in rows if r.get("status") == status_filter]
            return {"ok": True, "tasks": rows, "active_count": len(self.tasks.get_active_tasks()), "count": len(rows)}
        if name == "cancel_task":
            tid = str(args.get("task_id", "")).strip()
            if tid.lower() == "all":
                cnt = await self.tasks.cancel_all()
                return {"ok": True, "cancelled": cnt, "message": f"Cancelled {cnt} active task(s)."}
            ok = await self.tasks.cancel_task(tid)
            return {"ok": ok, "task_id": tid, "message": f"Cancelled task {tid}." if ok else f"No active task matched '{tid}'."}
        if name == "pause_task":
            tid = str(args.get("task_id", "")).strip()
            if tid.lower() == "all":
                paused = 0
                for row in self.tasks.get_active_tasks():
                    if row.get("status") in ("in_progress", "verifying") and await self.tasks.pause_task(str(row["id"])):
                        paused += 1
                return {"ok": True, "paused": paused, "message": f"Paused {paused} task(s) at the next safe checkpoint."}
            task = await self.tasks.pause_task(tid)
            return {
                "ok": task is not None,
                "task_id": tid,
                "message": f"Paused task {tid}." if task else f"No active task matched '{tid}'.",
            }
        if name == "resume_task":
            tid = str(args.get("task_id", "")).strip()
            if tid.lower() == "all":
                resumed = 0
                for row in list(self.tasks.get_active_tasks()):
                    if row.get("status") == "paused" and await self.tasks.resume_task(str(row["id"])):
                        resumed += 1
                return {"ok": True, "resumed": resumed, "message": f"Resumed {resumed} task(s)."}
            task = await self.tasks.resume_task(tid)
            resumed = bool(task and task.get("status") not in ("paused", "blocked", "cancelled", "failed", "completed"))
            return {
                "ok": resumed,
                "task_id": tid,
                "message": f"Resumed task {tid}." if resumed else f"No paused task matched '{tid}'.",
            }
        if name == "schedule_timer":
            return await self.tasks.schedule_timer(
                str(args.get("label", "Timer")),
                float(args.get("seconds", 10)),
                conversation_id=conversation_id,
            )
        if name == "send_app_message":
            return await send_app_message(
                str(args.get("app_name", "")),
                str(args.get("recipient", "")),
                str(args.get("message", "")),
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
        if name == "run_ui_sequence":
            raw_steps = args.get("steps")
            return await run_ui_sequence(
                list(raw_steps) if isinstance(raw_steps, list) else [],
                window_title=args.get("window_title"),
                stop_on_error=bool(args.get("stop_on_error", True)),
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
            )
        if name == "mouse_drag":
            return await mouse_drag_controlled(
                int(args.get("start_x", 0)),
                int(args.get("start_y", 0)),
                int(args.get("end_x", 0)),
                int(args.get("end_y", 0)),
                button=str(args.get("button", "left")),
                window_title=args.get("window_title"),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "tile_windows":
            return await tile_windows(
                str(args.get("left_window", "")),
                str(args.get("right_window", "")),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "analyze_screen_with_vision":
            if self.vision_analyze is None:
                return {"ok": False, "error": "Visual screen analyzer is unavailable."}
            return await self.vision_analyze(
                str(args.get("question") or "Describe what is visible on screen, including buttons, inputs, dialogs, and errors."),
                window_title=args.get("window_title"),
            )
        if name == "grep_files":
            return grep_files(
                str(args.get("query", "")),
                str(args.get("path_or_project") or ""),
                file_pattern=str(args.get("file_pattern") or "*"),
                regex=bool(args.get("regex", False)),
                case_sensitive=bool(args.get("case_sensitive", False)),
                max_matches=int(args.get("max_matches", 40)),
                memory=self.memory,
            )
        if name == "edit_file":
            return await edit_text_file_controlled(
                str(args.get("path", "")),
                str(args.get("old_text", "")),
                str(args.get("new_text", "")),
                replace_all=bool(args.get("replace_all", False)),
                security=self.security,
                conversation_id=conversation_id,
            )
        if name == "file_info":
            return file_info(str(args.get("path", "")))
        if name == "forget_fact":
            return self.memory.forget_matching(str(args.get("key_or_id", "")), project_id=project_id)
        if name == "manage_projects":
            action = str(args.get("action", "list")).strip().lower()
            if action == "list":
                projs = self.db.list_projects()
                return {"ok": True, "projects": projs, "count": len(projs)}
            if action == "add":
                raw_folder = str(args.get("folder_path", "")).strip().strip('"')
                if not raw_folder:
                    return {"ok": False, "error": "Please provide a valid folder_path to register a project."}
                folder = Path(raw_folder).expanduser()
                if not folder.exists() or not folder.is_dir():
                    return {"ok": False, "error": f"Folder not found: {raw_folder}"}
                proj_name = str(args.get("name", "")).strip() or folder.name or str(folder)
                desc = str(args.get("description", "")).strip()
                proj = self.db.create_project(proj_name, str(folder.resolve()), desc)
                await self.tasks._broadcast({"type": "projects_updated", "projects": self.db.list_projects()})
                return {"ok": True, "project": proj, "message": f"Added project '{proj['name']}' at {proj['root_path']}."}
            if action == "remove":
                target = str(args.get("name", "")).strip() or str(args.get("folder_path", "")).strip()
                if not target:
                    return {"ok": False, "error": "Provide a project name or ID to remove."}
                removed = self.db.delete_project(target)
                if not removed:
                    low_t = target.lower()
                    for p in self.db.list_projects():
                        if p["name"].lower() == low_t or p["root_path"].lower() == low_t:
                            removed = self.db.delete_project(p["id"])
                            if removed:
                                break
                if removed:
                    await self.tasks._broadcast({"type": "projects_updated", "projects": self.db.list_projects()})
                    return {"ok": True, "message": f"Removed project '{target}' from KAI."}
                return {"ok": False, "error": f"No registered project matched '{target}'."}
            return {"ok": False, "error": f"Unknown manage_projects action '{action}'."}
        if name == "research_web":
            return await research_web(
                str(args.get("query", "")),
                max_results=int(args.get("max_results", 5)),
                fetch_top=int(args.get("fetch_top", 2)),
            )
        if name == "find_tasks":
            q = str(args.get("query", ""))
            st = str(args.get("status", "all"))
            lim = max(1, min(int(args.get("limit", 25)), 60))
            matched = self.db.search_tasks(q, status=st, limit=lim)
            include_audit = bool(args.get("include_audit", True))
            audit = self.db.list_audit_log(q, limit=12) if include_audit else []
            return {
                "ok": True,
                "query": q,
                "status": st,
                "tasks": matched,
                "count": len(matched),
                "recent_audit": audit,
                "message": f"Found {len(matched)} matching task(s)" + (f" and {len(audit)} recent action(s)." if audit else "."),
            }
        if name == "list_workflows":
            return list_workflows()
        if name == "run_workflow":
            return await run_named_workflow(
                str(args.get("workflow_name", "")),
                target=str(args.get("target", "")),
                query=str(args.get("query", "")),
                app_name=str(args.get("app_name", "Antigravity")),
                submit=bool(args.get("submit", False)),
                copy_to_clipboard=bool(args.get("copy_to_clipboard", False)),
                db=self.db,
                memory=self.memory,
                security=self.security,
                task_manager=self.tasks,
                conversation_id=conversation_id,
                ai_compose=self.ai_compose,
            )
        if name == "dispatch_subworkers":
            if self.subworker_dispatch is None:
                return {"ok": False, "error": "Sub-worker dispatcher is unavailable."}
            raw_tasks = args.get("tasks")
            return await self.subworker_dispatch(
                list(raw_tasks) if isinstance(raw_tasks, list) else [],
                conversation_id=conversation_id,
                project_id=project_id,
            )
        if name == "teach_kai":
            return self.trainer.teach_phrase(
                utterance=str(args.get("utterance", "")),
                tool_name=str(args.get("tool_name", "")),
                arguments=args.get("arguments") if isinstance(args.get("arguments"), dict) else {},
                normalized_intent=str(args.get("normalized_intent") or ""),
                language=str(args.get("language") or ""),
                assistant_reply=str(args.get("assistant_reply") or ""),
            )
        if name == "train_kai_from_ai":
            async def _ask_gpt_for_train(prompt_txt: str) -> dict[str, Any]:
                return await ask_chatgpt(
                    prompt_txt,
                    wait_seconds=120,
                    copy_response=True,
                    security=self.security,
                    task_manager=self.tasks,
                    conversation_id=conversation_id,
                )

            langs = args.get("languages") if isinstance(args.get("languages"), list) else None
            return await self.trainer.train_from_teacher(
                topic=str(args.get("topic") or "Windows automation, messaging, web research, and multi-task workflows"),
                languages=[str(x) for x in langs] if langs else None,
                count=int(args.get("count", 12)),
                source=str(args.get("source") or "auto"),
                ask_chatgpt_fn=_ask_gpt_for_train,
                teacher_llm_fn=self.ai_compose,
                cloud_free_fn=self.cloud_train_fn,
            )
        if name == "export_finetune_dataset":
            return self.trainer.export_finetune_bundle(export_format=str(args.get("format") or "all"))
        if name == "training_status":
            q = str(args.get("query") or "")
            stats = self.trainer.db.get_training_stats()
            matches = self.trainer.retrieve_similar(q, top_k=4) if q.strip() else []
            intent_preds = self.trainer.predict_gujarati_intent(q, top_k=3) if q.strip() else []
            return {
                "ok": True,
                **stats,
                "gujarati_intent_model": self.trainer.get_intent_model_status(),
                "matches": matches,
                "intent_predictions": intent_preds,
            }
        if name == "lookup_dictionary":
            res = self.lexicon.lookup(
                str(args.get("term") or ""),
                source_lang=str(args.get("source_lang") or "auto"),
            )
            return {**res, "stats": self.lexicon.get_stats()}
        if name == "sync_dictionaries":
            return await self.lexicon.sync_online_dictionaries()

        return {"ok": False, "error": f"Unknown tool: {name}"}
