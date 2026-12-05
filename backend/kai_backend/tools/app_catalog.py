from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class AppSpec:
    id: str
    aliases: tuple[str, ...]
    executables: tuple[str, ...] = ()
    process_names: tuple[str, ...] = ()
    window_titles: tuple[str, ...] = ()
    start_names: tuple[str, ...] = ()
    uri: str | None = None
    web_fallback: str | None = None
    shell_process: bool = False  # Never terminate the Windows shell process (explorer.exe)


APP_SPECS: tuple[AppSpec, ...] = (
    AppSpec(
        id="antigravity",
        aliases=("antigravity", "google antigravity", "antigravity ide", "anti gravity"),
        executables=("Antigravity.exe",),
        process_names=("antigravity.exe",),
        window_titles=("Antigravity",),
        start_names=("Antigravity", "Antigravity IDE"),
    ),
    AppSpec(
        id="chatgpt",
        aliases=("chatgpt", "chat gpt", "openchatgpt", "openai chatgpt"),
        executables=("ChatGPT.exe",),
        process_names=("chatgpt.exe",),
        window_titles=("ChatGPT",),
        start_names=("ChatGPT",),
        web_fallback="https://chatgpt.com/",
    ),
    AppSpec(
        id="claude",
        aliases=("claude", "claude desktop", "anthropic claude"),
        executables=("Claude.exe",),
        process_names=("claude.exe",),
        window_titles=("Claude",),
        start_names=("Claude",),
        web_fallback="https://claude.ai/",
    ),
    AppSpec(
        id="vscode",
        aliases=("vscode", "vs code", "v s code", "visual studio code", "code"),
        executables=("Code.exe", "code"),
        process_names=("code.exe",),
        window_titles=("Visual Studio Code",),
        start_names=("Visual Studio Code",),
    ),
    AppSpec(
        id="cursor",
        aliases=("cursor", "cursor ide", "cursor editor"),
        executables=("Cursor.exe",),
        process_names=("cursor.exe",),
        window_titles=("Cursor",),
        start_names=("Cursor",),
    ),
    AppSpec(
        id="chrome",
        aliases=("chrome", "google chrome"),
        executables=("chrome.exe",),
        process_names=("chrome.exe",),
        window_titles=("Google Chrome",),
        start_names=("Google Chrome",),
    ),
    AppSpec(
        id="brave",
        aliases=("brave", "brave browser"),
        executables=("brave.exe",),
        process_names=("brave.exe",),
        window_titles=("Brave",),
        start_names=("Brave",),
    ),
    AppSpec(
        id="edge",
        aliases=("edge", "ms edge", "microsoft edge"),
        executables=("msedge.exe",),
        process_names=("msedge.exe",),
        window_titles=("Microsoft Edge",),
        start_names=("Microsoft Edge",),
    ),
    AppSpec(
        id="firefox",
        aliases=("firefox", "mozilla firefox"),
        executables=("firefox.exe",),
        process_names=("firefox.exe",),
        window_titles=("Mozilla Firefox",),
        start_names=("Firefox",),
    ),
    AppSpec(
        id="discord",
        aliases=("discord",),
        executables=("Discord.exe",),
        process_names=("discord.exe",),
        window_titles=("Discord",),
        start_names=("Discord",),
    ),
    AppSpec(
        id="whatsapp",
        aliases=("whatsapp", "whats app"),
        executables=("WhatsApp.exe", "WhatsApp.Root.exe"),
        process_names=("whatsapp.exe", "whatsapp.root.exe"),
        window_titles=("WhatsApp",),
        start_names=("WhatsApp",),
    ),
    AppSpec(
        id="telegram",
        aliases=("telegram", "telegram desktop"),
        executables=("Telegram.exe",),
        process_names=("telegram.exe",),
        window_titles=("Telegram",),
        start_names=("Telegram Desktop", "Telegram"),
    ),
    AppSpec(
        id="spotify",
        aliases=("spotify",),
        executables=("Spotify.exe",),
        process_names=("spotify.exe",),
        window_titles=("Spotify",),
        start_names=("Spotify",),
    ),
    AppSpec(
        id="slack",
        aliases=("slack",),
        executables=("slack.exe",),
        process_names=("slack.exe",),
        window_titles=("Slack",),
        start_names=("Slack",),
    ),
    AppSpec(
        id="teams",
        aliases=("teams", "microsoft teams", "ms teams"),
        executables=("ms-teams.exe", "Teams.exe"),
        process_names=("ms-teams.exe", "teams.exe"),
        window_titles=("Microsoft Teams",),
        start_names=("Microsoft Teams",),
    ),
    AppSpec(
        id="zoom",
        aliases=("zoom", "zoom workplace"),
        executables=("Zoom.exe",),
        process_names=("zoom.exe",),
        window_titles=("Zoom", "Zoom Workplace"),
        start_names=("Zoom Workplace", "Zoom"),
    ),
    AppSpec(
        id="steam",
        aliases=("steam",),
        executables=("steam.exe",),
        process_names=("steam.exe",),
        window_titles=("Steam",),
        start_names=("Steam",),
    ),
    AppSpec(
        id="obs",
        aliases=("obs", "obs studio"),
        executables=("obs64.exe",),
        process_names=("obs64.exe",),
        window_titles=("OBS", "OBS Studio"),
        start_names=("OBS Studio",),
    ),
    AppSpec(
        id="vlc",
        aliases=("vlc", "vlc media player"),
        executables=("vlc.exe",),
        process_names=("vlc.exe",),
        window_titles=("VLC media player", "VLC"),
        start_names=("VLC media player",),
    ),
    AppSpec(
        id="notepad",
        aliases=("notepad", "note pad"),
        executables=("notepad.exe",),
        process_names=("notepad.exe",),
        window_titles=("Notepad",),
        start_names=("Notepad",),
    ),
    AppSpec(
        id="calculator",
        aliases=("calculator", "calc"),
        executables=("calc.exe",),
        process_names=("calculatorapp.exe", "calc.exe"),
        window_titles=("Calculator",),
        start_names=("Calculator",),
    ),
    AppSpec(
        id="explorer",
        aliases=("explorer", "file explorer", "windows explorer"),
        executables=("explorer.exe",),
        process_names=("explorer.exe",),
        window_titles=("File Explorer",),
        start_names=("File Explorer",),
        shell_process=True,
    ),
    AppSpec(
        id="terminal",
        aliases=("terminal", "windows terminal", "wt"),
        executables=("wt.exe",),
        process_names=("windowsterminal.exe", "wt.exe"),
        window_titles=("Windows PowerShell", "Command Prompt", "Terminal"),
        start_names=("Terminal", "Windows Terminal"),
    ),
    AppSpec(
        id="powershell",
        aliases=("powershell", "pwsh", "windows powershell"),
        executables=("pwsh.exe", "powershell.exe"),
        process_names=("powershell.exe", "pwsh.exe"),
        window_titles=("PowerShell", "Windows PowerShell"),
        start_names=("Windows PowerShell", "PowerShell"),
    ),
    AppSpec(
        id="cmd",
        aliases=("cmd", "command prompt"),
        executables=("cmd.exe",),
        process_names=("cmd.exe",),
        window_titles=("Command Prompt",),
        start_names=("Command Prompt",),
    ),
    AppSpec(
        id="taskmgr",
        aliases=("task manager", "taskmgr"),
        executables=("taskmgr.exe",),
        process_names=("taskmgr.exe",),
        window_titles=("Task Manager",),
        start_names=("Task Manager",),
    ),
    AppSpec(
        id="paint",
        aliases=("paint", "ms paint", "mspaint"),
        executables=("mspaint.exe",),
        process_names=("mspaint.exe",),
        window_titles=("Paint",),
        start_names=("Paint",),
    ),
    AppSpec(
        id="snipping_tool",
        aliases=("snipping tool", "screenshot tool"),
        executables=("SnippingTool.exe",),
        process_names=("snippingtool.exe", "screenclippinghost.exe"),
        window_titles=("Snipping Tool",),
        start_names=("Snipping Tool",),
    ),
    AppSpec(
        id="settings",
        aliases=("settings", "windows settings", "pc settings", "system settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        start_names=("Settings",),
        uri="ms-settings:",
    ),
    AppSpec(
        id="wifi_settings",
        aliases=("wifi settings", "wi-fi settings", "network settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:network-wifi",
    ),
    AppSpec(
        id="bluetooth_settings",
        aliases=("bluetooth settings", "bluetooth"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:bluetooth",
    ),
    AppSpec(
        id="display_settings",
        aliases=("display settings", "screen settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:display",
    ),
    AppSpec(
        id="sound_settings",
        aliases=("sound settings", "audio settings", "volume settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:sound",
    ),
    AppSpec(
        id="control_panel",
        aliases=("control panel",),
        executables=("control.exe",),
        process_names=("control.exe",),
        window_titles=("Control Panel",),
        start_names=("Control Panel",),
    ),
    AppSpec(
        id="word",
        aliases=("word", "microsoft word", "ms word"),
        executables=("WINWORD.EXE",),
        process_names=("winword.exe",),
        window_titles=("Word",),
        start_names=("Word",),
    ),
    AppSpec(
        id="excel",
        aliases=("excel", "microsoft excel", "ms excel"),
        executables=("EXCEL.EXE",),
        process_names=("excel.exe",),
        window_titles=("Excel",),
        start_names=("Excel",),
    ),
    AppSpec(
        id="powerpoint",
        aliases=("powerpoint", "power point", "microsoft powerpoint"),
        executables=("POWERPNT.EXE",),
        process_names=("powerpnt.exe",),
        window_titles=("PowerPoint",),
        start_names=("PowerPoint",),
    ),
    AppSpec(
        id="outlook",
        aliases=("outlook", "microsoft outlook"),
        executables=("OUTLOOK.EXE", "olk.exe"),
        process_names=("outlook.exe", "olk.exe"),
        window_titles=("Outlook",),
        start_names=("Outlook", "Outlook (new)"),
    ),
    AppSpec(
        id="blender",
        aliases=("blender",),
        executables=("blender.exe", "blender-launcher.exe"),
        process_names=("blender.exe",),
        window_titles=("Blender",),
        start_names=("Blender",),
    ),
    AppSpec(
        id="notion",
        aliases=("notion",),
        executables=("Notion.exe",),
        process_names=("notion.exe",),
        window_titles=("Notion",),
        start_names=("Notion",),
        web_fallback="https://www.notion.so/",
    ),
    AppSpec(
        id="obsidian",
        aliases=("obsidian",),
        executables=("Obsidian.exe",),
        process_names=("obsidian.exe",),
        window_titles=("Obsidian",),
        start_names=("Obsidian",),
    ),
    AppSpec(
        id="postman",
        aliases=("postman",),
        executables=("Postman.exe",),
        process_names=("postman.exe",),
        window_titles=("Postman",),
        start_names=("Postman",),
    ),
    AppSpec(
        id="docker",
        aliases=("docker", "docker desktop"),
        executables=("Docker Desktop.exe",),
        process_names=("docker desktop.exe",),
        window_titles=("Docker Desktop",),
        start_names=("Docker Desktop",),
    ),
    AppSpec(
        id="youtube",
        aliases=("youtube", "you tube"),
        start_names=("YouTube",),
        web_fallback="https://www.youtube.com/",
    ),
    AppSpec(
        id="gmail",
        aliases=("gmail", "google mail"),
        start_names=("Gmail",),
        web_fallback="https://mail.google.com/",
    ),
    AppSpec(
        id="github",
        aliases=("github", "git hub"),
        start_names=("GitHub Desktop",),
        web_fallback="https://github.com/",
    ),
    AppSpec(
        id="google",
        aliases=("google", "google search"),
        web_fallback="https://www.google.com/",
    ),
    AppSpec(
        id="gemini",
        aliases=("gemini", "google gemini"),
        web_fallback="https://gemini.google.com/",
    ),
    AppSpec(
        id="perplexity",
        aliases=("perplexity", "perplexity ai"),
        executables=("Perplexity.exe",),
        process_names=("perplexity.exe",),
        start_names=("Perplexity",),
        web_fallback="https://www.perplexity.ai/",
    ),
    AppSpec(
        id="youtube_music",
        aliases=("youtube music", "yt music"),
        start_names=("YouTube Music",),
        web_fallback="https://music.youtube.com/",
    ),
    AppSpec(
        id="google_drive",
        aliases=("google drive", "gdrive"),
        web_fallback="https://drive.google.com/",
    ),
    AppSpec(
        id="google_docs",
        aliases=("google docs", "gdocs"),
        web_fallback="https://docs.google.com/",
    ),
    AppSpec(
        id="figma",
        aliases=("figma",),
        executables=("Figma.exe",),
        process_names=("figma.exe",),
        window_titles=("Figma",),
        start_names=("Figma",),
        web_fallback="https://www.figma.com/",
    ),
    AppSpec(
        id="canva",
        aliases=("canva",),
        executables=("Canva.exe",),
        process_names=("canva.exe",),
        window_titles=("Canva",),
        start_names=("Canva",),
        web_fallback="https://www.canva.com/",
    ),
    AppSpec(
        id="microsoft_store",
        aliases=("microsoft store", "ms store", "windows store", "store"),
        process_names=("winstore.app.exe",),
        window_titles=("Microsoft Store",),
        uri="ms-windows-store:",
    ),
    AppSpec(
        id="camera",
        aliases=("camera", "webcam"),
        process_names=("windowscamera.exe",),
        window_titles=("Camera",),
        uri="microsoft.windows.camera:",
    ),
    AppSpec(
        id="clock",
        aliases=("clock", "alarms", "timer app"),
        process_names=("time.exe",),
        window_titles=("Clock",),
        uri="ms-clock:",
    ),
    AppSpec(
        id="photos",
        aliases=("photos", "windows photos"),
        process_names=("photos.exe", "microsoft.photos.exe"),
        window_titles=("Photos",),
        uri="ms-photos:",
    ),
    AppSpec(
        id="windows_security",
        aliases=("windows security", "defender", "windows defender", "antivirus"),
        window_titles=("Windows Security",),
        uri="windowsdefender:",
    ),
    AppSpec(
        id="powertoys",
        aliases=("powertoys", "power toys"),
        executables=("PowerToys.exe", "PowerToys.Settings.exe"),
        process_names=("powertoys.exe",),
        start_names=("PowerToys", "PowerToys (Preview)"),
    ),
    AppSpec(
        id="7zip",
        aliases=("7zip", "7-zip", "7z"),
        executables=("7zFM.exe",),
        process_names=("7zfm.exe",),
        start_names=("7-Zip File Manager",),
    ),
    AppSpec(
        id="android_studio",
        aliases=("android studio", "studio64"),
        executables=("studio64.exe",),
        process_names=("studio64.exe",),
        window_titles=("Android Studio",),
        start_names=("Android Studio",),
    ),
    AppSpec(
        id="intellij",
        aliases=("intellij", "intellij idea", "idea"),
        executables=("idea64.exe",),
        process_names=("idea64.exe",),
        window_titles=("IntelliJ IDEA",),
        start_names=("IntelliJ IDEA", "IntelliJ IDEA Community Edition"),
    ),
    AppSpec(
        id="pycharm",
        aliases=("pycharm", "py charm"),
        executables=("pycharm64.exe",),
        process_names=("pycharm64.exe",),
        window_titles=("PyCharm",),
        start_names=("PyCharm", "PyCharm Community Edition"),
    ),
    AppSpec(
        id="audacity",
        aliases=("audacity",),
        executables=("Audacity.exe",),
        process_names=("audacity.exe",),
        window_titles=("Audacity",),
        start_names=("Audacity",),
    ),
    AppSpec(
        id="gimp",
        aliases=("gimp",),
        executables=("gimp-2.10.exe", "gimp-3.0.exe"),
        process_names=("gimp-2.10.exe", "gimp-3.0.exe"),
        window_titles=("GIMP",),
        start_names=("GIMP",),
    ),
    AppSpec(
        id="anydesk",
        aliases=("anydesk", "any desk"),
        executables=("AnyDesk.exe",),
        process_names=("anydesk.exe",),
        window_titles=("AnyDesk",),
        start_names=("AnyDesk",),
    ),
    AppSpec(
        id="bitwarden",
        aliases=("bitwarden",),
        executables=("Bitwarden.exe",),
        process_names=("bitwarden.exe",),
        window_titles=("Bitwarden",),
        start_names=("Bitwarden",),
        web_fallback="https://vault.bitwarden.com/",
    ),
    AppSpec(
        id="apps_settings",
        aliases=("apps settings", "installed apps settings", "uninstall apps"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:appsfeatures",
    ),
    AppSpec(
        id="storage_settings",
        aliases=("storage settings", "disk settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:storage",
    ),
    AppSpec(
        id="update_settings",
        aliases=("windows update", "update settings"),
        process_names=("systemsettings.exe",),
        window_titles=("Settings",),
        uri="ms-settings:windowsupdate",
    ),
)

_ALIAS_MAP: dict[str, AppSpec] = {}
_COMPACT_ALIAS_MAP: dict[str, AppSpec] = {}

_LEADING_FILLERS = ("the ", "my ", "a ", "an ", "please ")
_TRAILING_FILLERS = (
    " as desktop app",
    " as a desktop app",
    " desktop app",
    " as an app",
    " as app",
    " on my laptop",
    " on my pc",
    " on my computer",
    " on windows",
    " in browser",
    " in the browser",
    " application",
    " program",
    " software",
    " windows",
    " window",
    " browser",
    " app",
    " please",
)
_NOISE_WORDS = (
    "uninstall",
    "installer",
    "setup",
    "updater",
    "helper",
    "crashpad",
    "make-data-folder",
    "ssh-askpass",
    "ssh-proxy",
    "documentation",
    "manual",
    "readme",
)


def compact_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def clean_app_query(raw: str) -> tuple[str, dict[str, bool]]:
    text = (raw or "").strip().strip('"').strip("'").rstrip(".:!?").strip()
    low = re.sub(r"\s+", " ", text).lower()

    hints = {
        "wants_desktop": any(
            k in low for k in ("desktop app", "native app", "installed app", "on my laptop", "on my pc", "on my computer")
        ),
        "wants_web": any(
            k in low for k in ("in browser", "in the browser", "website", "web app", "in chrome", "in edge", "in brave", "online")
        ),
        "wants_new_window": any(k in low for k in ("new window", "another window", "new instance")),
    }

    cleaned = low
    cleaned = re.sub(r"\b(?:new|another)\s+(?:window|instance)\s+(?:of\s+)?", "", cleaned).strip()
    changed = True
    while changed and cleaned:
        changed = False
        for pref in _LEADING_FILLERS:
            if cleaned.startswith(pref):
                cleaned = cleaned[len(pref) :].strip()
                changed = True
        for suf in _TRAILING_FILLERS:
            if cleaned.endswith(suf) and len(cleaned) > len(suf):
                cleaned = cleaned[: -len(suf)].strip()
                changed = True

    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, hints


for _spec in APP_SPECS:
    for _alias in _spec.aliases:
        _ALIAS_MAP[_alias.lower()] = _spec
        _COMPACT_ALIAS_MAP[compact_key(_alias)] = _spec


def lookup_app_spec(query: str) -> AppSpec | None:
    cleaned, _ = clean_app_query(query)
    if not cleaned:
        return None
    if cleaned in _ALIAS_MAP:
        return _ALIAS_MAP[cleaned]
    ck = compact_key(cleaned)
    if ck and ck in _COMPACT_ALIAS_MAP:
        return _COMPACT_ALIAS_MAP[ck]
    return None


def score_name_match(query: str, candidate: str) -> float:
    q_clean, _ = clean_app_query(query)
    c_clean = re.sub(r"\s+", " ", (candidate or "").strip().strip('"').lower())
    if not q_clean or not c_clean:
        return 0.0

    # Strip .exe/.lnk for clean comparison
    q_stem = q_clean[:-4] if q_clean.endswith(".exe") else q_clean
    c_stem = c_clean[:-4] if c_clean.endswith((".exe", ".lnk", ".url")) else c_clean

    q_compact = compact_key(q_stem)
    c_compact = compact_key(c_stem)
    if not q_compact or not c_compact:
        return 0.0

    score = 0.0
    q_words = [w for w in re.split(r"[\s\-_.]+", q_stem) if w]
    c_words = [w for w in re.split(r"[\s\-_.]+", c_stem) if w]
    if q_stem == c_stem:
        score = 1.0
    elif q_compact == c_compact:
        score = 0.97
    elif c_stem.startswith(q_stem + " "):
        score = 0.91
    elif q_stem.startswith(c_stem + " ") and len(q_words) <= len(c_words) + 2 and (len(c_compact) / len(q_compact)) >= 0.45:
        score = 0.82 + 0.08 * (len(c_compact) / max(1, len(q_compact)))
    else:
        if q_words and all(w in c_words for w in q_words):
            score = 0.85 + 0.05 * (len(q_words) / max(1, len(c_words)))
        elif len(q_compact) >= 3 and any(cw.startswith(q_stem) for cw in c_words):
            score = 0.82 + 0.06 * (len(q_compact) / max(1, len(c_compact)))
        elif len(q_compact) >= 3 and q_compact in c_compact:
            score = 0.62 + 0.20 * (len(q_compact) / max(1, len(c_compact)))
        elif len(c_compact) >= 4 and c_compact in q_compact and len(q_words) <= len(c_words) + 2:
            score = 0.60 + 0.18 * (len(c_compact) / max(1, len(q_compact)))
        else:
            ratio = difflib.SequenceMatcher(None, q_compact, c_compact).ratio()
            if ratio >= 0.80:
                score = 0.68 + 0.22 * ratio

    if score > 0:
        for noise in _NOISE_WORDS:
            if noise in c_stem and noise not in q_stem:
                score -= 0.45
                break
    return max(0.0, score)
