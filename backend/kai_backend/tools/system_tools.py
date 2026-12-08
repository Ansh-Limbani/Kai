from __future__ import annotations

import ctypes
import html
import os
import re
import shutil
import string
import subprocess
import sys
import time
from datetime import datetime
from typing import Any
import asyncio
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx

from .apps import open_url

_VK_MAP: dict[str, int] = {
    "mute": 0xAD,
    "unmute": 0xAD,
    "volume_mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
    "next_track": 0xB0,
    "prev_track": 0xB1,
    "previous_track": 0xB1,
    "stop_media": 0xB2,
    "play_pause": 0xB3,
    "pause": 0xB3,
    "play": 0xB3,
}


def control_media_volume(action: str, steps: int = 3) -> dict[str, Any]:
    """Adjust Windows volume or media playback cleanly via hardware virtual keys."""
    act = (action or "").strip().lower().replace(" ", "_").replace("-", "_")
    vk = _VK_MAP.get(act)
    if vk is None:
        return {"ok": False, "error": f"Unsupported media/volume action: {action}"}
    if os.name != "nt":
        return {"ok": False, "error": "Windows media controls are only available on Windows."}

    repeat = max(1, min(15, int(steps))) if act in ("volume_up", "volume_down") else 1
    for _ in range(repeat):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.02)

    return {"ok": True, "action": act, "steps": repeat, "message": f"Executed {act.replace('_', ' ')}."}


def get_clipboard_text() -> dict[str, Any]:
    if os.name != "nt":
        return {"ok": False, "error": "Clipboard access is only supported on Windows."}
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
                text = str(win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or "")
                return {"ok": True, "text": text[:6000], "length": len(text)}
            return {"ok": True, "text": "", "length": 0, "message": "Clipboard does not contain plain text."}
        finally:
            win32clipboard.CloseClipboard()
    except Exception as exc:
        return {"ok": False, "error": str(exc) or type(exc).__name__}


def set_clipboard_text(text: str) -> dict[str, Any]:
    if os.name != "nt":
        return {"ok": False, "error": "Clipboard access is only supported on Windows."}
    try:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return {"ok": True, "length": len(text), "message": f"Copied {len(text)} characters to clipboard."}
    except Exception as exc:
        return {"ok": False, "error": str(exc) or type(exc).__name__}


if sys.platform == "win32":
    import ctypes.wintypes

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.wintypes.DWORD),
            ("dwMemoryLoad", ctypes.wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    class _SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.wintypes.DWORD),
            ("BatteryFullLifeTime", ctypes.wintypes.DWORD),
        ]


def _collect_gpu_info() -> dict[str, Any]:
    """Query NVIDIA GPUs through nvidia-smi. Never fabricates values."""
    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except FileNotFoundError:
        return {"available": False, "reason": "nvidia-smi not installed"}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "reason": str(exc)[:200]}
    if completed.returncode != 0:
        return {"available": False, "reason": (completed.stderr or "nvidia-smi failed").strip()[:200]}

    gpus: list[dict[str, Any]] = []
    for line in (completed.stdout or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5 or not parts[0]:
            continue
        try:
            gpus.append(
                {
                    "name": parts[0],
                    "utilization_percent": int(float(parts[1])),
                    "memory_used_mb": int(float(parts[2])),
                    "memory_total_mb": int(float(parts[3])),
                    "temperature_c": int(float(parts[4])),
                }
            )
        except ValueError:
            continue
    if not gpus:
        return {"available": False, "reason": "nvidia-smi returned no readable GPU rows"}
    return {"available": True, "gpus": gpus}


def get_system_info() -> dict[str, Any]:
    """Return local Windows time, CPU count, RAM usage, disk free space, and battery status."""
    info: dict[str, Any] = {
        "ok": True,
        "local_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cpu_logical_cores": os.cpu_count() or 1,
    }
    if os.name == "nt":
        try:
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                gb = 1024**3
                info["memory"] = {
                    "load_percent": int(mem.dwMemoryLoad),
                    "total_gb": round(mem.ullTotalPhys / gb, 2),
                    "available_gb": round(mem.ullAvailPhys / gb, 2),
                }
        except Exception:
            pass
        try:
            pwr = _SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
                pct = int(pwr.BatteryLifePercent)
                info["battery"] = {
                    "percent": None if pct == 255 else pct,
                    "ac_plugged_in": bool(pwr.ACLineStatus == 1),
                    "has_battery": bool((pwr.BatteryFlag & 128) == 0),
                }
        except Exception:
            pass

    disks: list[dict[str, Any]] = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.exists(root):
            try:
                usage = shutil.disk_usage(root)
                gb = 1024**3
                disks.append(
                    {
                        "drive": root,
                        "total_gb": round(usage.total / gb, 1),
                        "free_gb": round(usage.free / gb, 1),
                        "used_percent": round((usage.used / max(1, usage.total)) * 100, 1),
                    }
                )
            except OSError:
                continue
    info["disks"] = disks
    info["gpu"] = _collect_gpu_info()
    return info


def search_web_browser(query: str, engine: str = "google") -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "Search query is required."}
    eng = (engine or "google").strip().lower()
    encoded = quote_plus(q)
    urls = {
        "google": f"https://www.google.com/search?q={encoded}",
        "youtube": f"https://www.youtube.com/results?search_query={encoded}",
        "github": f"https://github.com/search?q={encoded}",
        "bing": f"https://www.bing.com/search?q={encoded}",
        "duckduckgo": f"https://duckduckgo.com/?q={encoded}",
        "stackoverflow": f"https://stackoverflow.com/search?q={encoded}",
    }
    target_url = urls.get(eng, urls["google"])
    res = open_url(target_url)
    if res.get("ok"):
        res["engine"] = eng
        res["query"] = q
        res["message"] = f"Opened {eng.title()} search for '{q}'."
    return res


async def fetch_webpage_text(url: str, max_chars: int = 6000) -> dict[str, Any]:
    clean_url = (url or "").strip()
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "error": f"Invalid HTTP/HTTPS URL: {url}"}
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.get(clean_url, headers={"User-Agent": "KAI-Desktop/1.0"})
            if resp.status_code >= 400:
                return {"ok": False, "error": f"HTTP {resp.status_code} while fetching {clean_url}"}
            body = resp.text
            # Strip script/style blocks and HTML tags cleanly
            body = re.sub(r"<(script|style|noscript)[^>]*>[\s\S]*?</\1>", " ", body, flags=re.IGNORECASE)
            title_m = re.search(r"<title[^>]*>([\s\S]*?)</title>", body, flags=re.IGNORECASE)
            title = html.unescape(re.sub(r"\s+", " ", title_m.group(1))).strip() if title_m else ""
            text = re.sub(r"<[^>]+>", " ", body)
            text = html.unescape(re.sub(r"\s+", " ", text)).strip()
            cap = max(500, min(max_chars, 12000))
            return {
                "ok": True,
                "url": str(resp.url),
                "title": title,
                "text": text[:cap],
                "truncated": len(text) > cap,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc).strip() or type(exc).__name__}


def _clean_ddg_href(raw_href: str) -> str:
    href = html.unescape((raw_href or "").strip())
    if "uddg=" in href:
        parsed = urlparse(href)
        qs = parse_qs(parsed.query)
        if qs.get("uddg"):
            return unquote(qs["uddg"][0])
    if href.startswith("//"):
        return "https:" + href
    return href


async def research_web(
    query: str,
    *,
    max_results: int = 5,
    fetch_top: int = 2,
) -> dict[str, Any]:
    """Perform live web search + extract top page contents without opening a browser window."""
    clean_q = (query or "").strip()
    if not clean_q:
        return {"ok": False, "error": "Research query is required."}
    limit = max(1, min(int(max_results), 8))
    fetch_count = max(0, min(int(fetch_top), 3))
    encoded = quote_plus(clean_q)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KAI-Desktop/1.0",
        "Accept-Language": "en-US,en;q=0.9",
    }
    results: list[dict[str, str]] = []
    instant_answer = ""

    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            ddg_html_task = client.get(f"https://html.duckduckgo.com/html/?q={encoded}", headers=headers)
            ddg_ia_task = client.get(f"https://api.duckduckgo.com/?q={encoded}&format=json&no_html=1&skip_disambig=1", headers=headers)
            html_resp, ia_resp = await asyncio.gather(ddg_html_task, ddg_ia_task, return_exceptions=True)

            if not isinstance(ia_resp, Exception) and ia_resp.status_code < 400:
                try:
                    ia_json = ia_resp.json()
                    abs_txt = str(ia_json.get("AbstractText") or ia_json.get("Answer") or "").strip()
                    abs_url = str(ia_json.get("AbstractURL") or "").strip()
                    if abs_txt:
                        instant_answer = abs_txt
                        if abs_url:
                            results.append({
                                "title": str(ia_json.get("Heading") or clean_q),
                                "url": abs_url,
                                "snippet": abs_txt[:400],
                            })
                except Exception:
                    pass

            if not isinstance(html_resp, Exception) and html_resp.status_code < 400:
                body = html_resp.text
                # Parse DuckDuckGo HTML links & snippets cleanly
                blocks = re.findall(
                    r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>([\s\S]{0,1200}?)(?=<div[^>]*class="[^"]*result\b|$)',
                    body,
                    flags=re.IGNORECASE,
                )
                for raw_href, raw_title, tail in blocks:
                    url = _clean_ddg_href(raw_href)
                    if not url.startswith(("http://", "https://")):
                        continue
                    title = html.unescape(re.sub(r"<[^>]+>", " ", raw_title))
                    title = re.sub(r"\s+", " ", title).strip()
                    snip_m = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)</(?:a|div|span)>', tail, flags=re.IGNORECASE)
                    snippet = ""
                    if snip_m:
                        snippet = html.unescape(re.sub(r"<[^>]+>", " ", snip_m.group(1)))
                        snippet = re.sub(r"\s+", " ", snippet).strip()
                    if any(r.get("url") == url for r in results):
                        continue
                    results.append({"title": title or url, "url": url, "snippet": snippet[:450]})
                    if len(results) >= limit:
                        break
    except Exception as exc:
        return {"ok": False, "query": clean_q, "error": str(exc).strip() or type(exc).__name__}

    page_extracts: list[dict[str, Any]] = []
    if fetch_count > 0 and results:
        targets = [r["url"] for r in results[:fetch_count] if r.get("url")]
        fetched = await asyncio.gather(*(fetch_webpage_text(u, max_chars=2200) for u in targets), return_exceptions=True)
        for url, item in zip(targets, fetched):
            if isinstance(item, dict) and item.get("ok"):
                page_extracts.append({
                    "url": item.get("url") or url,
                    "title": item.get("title") or "",
                    "excerpt": str(item.get("text") or "")[:1600],
                })

    return {
        "ok": bool(results or instant_answer),
        "query": clean_q,
        "instant_answer": instant_answer,
        "results": results[:limit],
        "page_extracts": page_extracts,
        "error": "" if (results or instant_answer) else f"No live web results returned for '{clean_q}'.",
    }
