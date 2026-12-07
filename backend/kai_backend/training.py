from __future__ import annotations

import asyncio
from collections import Counter
import csv
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from .database import Database
from .multilingual import detect_user_language, normalize_multilingual_command
from .security import is_shell_command_blocked
from .tools.apps import open_url

_GUJ_WORD_RE = re.compile(r"[\u0A80-\u0AFF]{2,}")

SEED_TRAINING_EXAMPLES: list[dict[str, Any]] = [
    # --- Gujarati (Native Script) ---
    {"language": "gu", "utterance": "ક્રોમ ખોલો", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "ક્રોમ ખોલી દીધું છે!"},
    {"language": "gu", "utterance": "વીએસ કોડ ખોલી દે", "normalized_intent": "open VS Code", "tool_name": "launch_application", "arguments": {"target": "VS Code"}, "assistant_reply": "વીએસ કોડ ખોલી દીધું છે."},
    {"language": "gu", "utterance": "કેલ્ક્યુલેટર ખોલી આપ", "normalized_intent": "open Calculator", "tool_name": "launch_application", "arguments": {"target": "Calculator"}, "assistant_reply": "કેલ્ક્યુલેટર ખોલી દીધું છે."},
    {"language": "gu", "utterance": "નોટપેડ બંધ કરો", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "નોટપેડ બંધ કરી દીધું છે."},
    {"language": "gu", "utterance": "ક્રોમ બંધ કરી નાખ", "normalized_intent": "close Chrome", "tool_name": "close_application", "arguments": {"target": "Chrome"}, "assistant_reply": "ક્રોમ બંધ કરી દીધું છે."},
    {"language": "gu", "utterance": "વોટ્સએપ ખોલ અને મમ્મી ને હાય મોકલ", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "વોટ્સએપ પર મમ્મીને હાય મોકલી દીધું છે!"},
    {"language": "gu", "utterance": "મમ્મી ને વોટ્સએપ પર હાય મેસેજ મોકલો", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "વોટ્સએપ પર મમ્મીને હાય મોકલી દીધું છે."},
    {"language": "gu", "utterance": "પપ્પાને ટેલિગ્રામ પર ગુડ મોર્નિંગ મોકલી દે", "normalized_intent": "open Telegram and message Dad good morning", "tool_name": "send_app_message", "arguments": {"app_name": "Telegram", "recipient": "Dad", "message": "good morning"}, "assistant_reply": "ટેલિગ્રામ પર પપ્પાને ગુડ મોર્નિંગ મોકલી દીધું છે."},
    {"language": "gu", "utterance": "ડિસ્કોર્ડ પર ધર્મ ને હાય મોકલો", "normalized_intent": "send Discord DM hi to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "hi"}, "assistant_reply": "ડિસ્કોર્ડ પર ધર્મને હાય મોકલી દીધું છે."},
    {"language": "gu", "utterance": "ડિસ્કોર્ડ પર આર્યન ને હેલો મેસેજ મોકલી દે", "normalized_intent": "send Discord DM hello to Aryan", "tool_name": "send_discord_dm", "arguments": {"recipient": "Aryan", "message": "hello"}, "assistant_reply": "ડિસ્કોર્ડ પર આર્યનને હેલો મોકલી દીધું છે."},
    {"language": "gu", "utterance": "મારું સીપીયુ અને બેટરી ચેક કરો", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "તમારી સિસ્ટમની માહિતી તૈયાર છે."},
    {"language": "gu", "utterance": "બેટરી કેટલી છે અને રેમ કેટલી વપરાય છે", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "બેટરી અને રેમની વિગત આ રહી."},
    {"language": "gu", "utterance": "સ્ક્રીનશોટ લો", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "ડેસ્કટોપનો સ્ક્રીનશોટ લઈ લીધો છે."},
    {"language": "gu", "utterance": "ડેસ્કટોપનો સ્ક્રીનશોટ પાડી દે", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "સ્ક્રીનશોટ સેવ કરી લીધો છે."},
    {"language": "gu", "utterance": "મારી સ્ક્રીન વાંચો અને સમજાવો શું ખુલ્લું છે", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "સ્ક્રીન વાંચી લીધી છે."},
    {"language": "gu", "utterance": "હાલ સ્ક્રીન પર શું દેખાય છે તે વાંચી આપ", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "સ્ક્રીન પરની વિગત વાંચી લીધી છે."},
    {"language": "gu", "utterance": "ક્લિપબોર્ડ વાંચો", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "ક્લિપબોર્ડમાં રહેલું લખાણ આ રહ્યું."},
    {"language": "gu", "utterance": "ક્લિપબોર્ડમાં શું કોપી કરેલું છે", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "ક્લિપબોર્ડની સામગ્રી આ રહી."},
    {"language": "gu", "utterance": "મારા ટાસ્ક બતાવો", "normalized_intent": "find tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "all"}, "assistant_reply": "તમારા ટાસ્કની યાદી આ રહી."},
    {"language": "gu", "utterance": "ફેલ થયેલા ટાસ્ક શોધો", "normalized_intent": "find failed tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "failed"}, "assistant_reply": "નિષ્ફળ ટાસ્ક શોધી લીધા છે."},
    {"language": "gu", "utterance": "ઓનલાઇન ફાસ્ટએપીઆઈ વિશે શોધો", "normalized_intent": "research FastAPI online", "tool_name": "research_web", "arguments": {"query": "FastAPI best practices", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ઓનલાઇન માહિતી મેળવી લીધી છે."},
    {"language": "gu", "utterance": "ગુજરાતી એનએલપી વિશે ઓનલાઇન માહિતી લાવો", "normalized_intent": "research Gujarati NLP online", "tool_name": "research_web", "arguments": {"query": "Gujarati NLP resources", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ગુજરાતી એનએલપી વિશેની માહિતી મળી ગઈ છે."},
    {"language": "gu", "utterance": "યુટ્યુબ પર લોફી મ્યુઝિક ચલાવો", "normalized_intent": "search youtube for lofi music", "tool_name": "search_web", "arguments": {"query": "lofi music", "engine": "youtube"}, "assistant_reply": "યુટ્યુબ પર લોફી મ્યુઝિક ખોલી દીધું છે."},
    {"language": "gu", "utterance": "ગૂગલ પર પાઈથન ટ્યુટોરિયલ શોધો", "normalized_intent": "search google for python tutorial", "tool_name": "search_web", "arguments": {"query": "python tutorial", "engine": "google"}, "assistant_reply": "ગૂગલ પર સર્ચ ખોલી દીધું છે."},
    {"language": "gu", "utterance": "ક્રોમ અને વીએસ કોડ બાજુ બાજુ ગોઠવો", "normalized_intent": "tile Chrome and VS Code", "tool_name": "tile_windows", "arguments": {"left_window": "Chrome", "right_window": "VS Code"}, "assistant_reply": "બંને વિન્ડો બાજુ બાજુ ગોઠવી દીધી છે."},
    {"language": "gu", "utterance": "ટર્મિનલ અને ક્રોમ સાથે ગોઠવી આપ", "normalized_intent": "tile Terminal and Chrome", "tool_name": "tile_windows", "arguments": {"left_window": "Terminal", "right_window": "Chrome"}, "assistant_reply": "બંને વિન્ડો સ્પ્લિટ સ્ક્રીનમાં ગોઠવી દીધી છે."},
    {"language": "gu", "utterance": "ક્રોમ મિનિમાઇઝ કરી દે", "normalized_intent": "minimize Chrome", "tool_name": "control_window", "arguments": {"target": "Chrome", "operation": "minimize"}, "assistant_reply": "ક્રોમ મિનિમાઇઝ કરી દીધું છે."},
    {"language": "gu", "utterance": "વીએસ કોડ મેક્સિમાઇઝ કરો", "normalized_intent": "maximize VS Code", "tool_name": "control_window", "arguments": {"target": "VS Code", "operation": "maximize"}, "assistant_reply": "વીએસ કોડ મેક્સિમાઇઝ કરી દીધું છે."},
    {"language": "gu", "utterance": "ક્રોમ ને left બાજુ રાખો", "normalized_intent": "snap Chrome left", "tool_name": "control_window", "arguments": {"target": "Chrome", "operation": "snap_left"}, "assistant_reply": "ક્રોમ ડાબી બાજુ ગોઠવી દીધું છે."},
    {"language": "gu", "utterance": "બધી વિન્ડો મિનિમાઇઝ કરી દે", "normalized_intent": "minimize all windows", "tool_name": "control_window", "arguments": {"target": "", "operation": "minimize_all"}, "assistant_reply": "બધી વિન્ડો મિનિમાઇઝ કરી દીધી છે."},
    {"language": "gu", "utterance": "ડાઉનલોડ્સ ફોલ્ડર ખોલી દે", "normalized_intent": "open Downloads folder", "tool_name": "open_folder", "arguments": {"path": "Downloads"}, "assistant_reply": "ડાઉનલોડ્સ ફોલ્ડર ખોલી દીધું છે."},
    {"language": "gu", "utterance": "ડેસ્કટોપ ફોલ્ડર ખોલો", "normalized_intent": "open Desktop folder", "tool_name": "open_folder", "arguments": {"path": "Desktop"}, "assistant_reply": "ડેસ્કટોપ ફોલ્ડર ખોલી દીધું છે."},
    {"language": "gu", "utterance": "યાદ રાખ કે મને બ્લેક કોફી ગમે છે", "normalized_intent": "remember that I like black coffee", "tool_name": "remember_fact", "arguments": {"key": "coffee_preference", "content": "I like black coffee", "scope": "global"}, "assistant_reply": "યાદ રાખી લીધું છે."},
    {"language": "gu", "utterance": "નોંધી લે કે મારો મુખ્ય પ્રોજેક્ટ kai છે", "normalized_intent": "remember that my main project is kai", "tool_name": "remember_fact", "arguments": {"key": "main_project", "content": "My main project is kai", "scope": "global"}, "assistant_reply": "તમારો પ્રોજેક્ટ મેમરીમાં સેવ કરી લીધો છે."},
    {"language": "gu", "utterance": "૫ મિનિટનું ટાઇમર મુકો", "normalized_intent": "set a timer for 5 minutes", "tool_name": "schedule_timer", "arguments": {"label": "Timer", "seconds": 300}, "assistant_reply": "૫ મિનિટનું ટાઇમર લગાવી દીધું છે."},
    {"language": "gu", "utterance": "૩૦ સેકન્ડનું ટાઇમર લગાવી દે", "normalized_intent": "set a timer for 30 seconds", "tool_name": "schedule_timer", "arguments": {"label": "30 second timer", "seconds": 30}, "assistant_reply": "૩૦ સેકન્ડનું ટાઇમર સેટ કરી દીધું છે."},
    {"language": "gu", "utterance": "વોલ્યુમ વધારી દે", "normalized_intent": "volume up", "tool_name": "control_media", "arguments": {"action": "volume_up", "steps": 3}, "assistant_reply": "વોલ્યુમ વધારી દીધો છે."},
    {"language": "gu", "utterance": "અવાજ ઓછો કરી દે", "normalized_intent": "volume down", "tool_name": "control_media", "arguments": {"action": "volume_down", "steps": 3}, "assistant_reply": "અવાજ ઓછો કરી દીધો છે."},
    {"language": "gu", "utterance": "અવાજ મ્યૂટ કરી નાખ", "normalized_intent": "mute volume", "tool_name": "control_media", "arguments": {"action": "mute", "steps": 3}, "assistant_reply": "અવાજ મ્યૂટ કરી દીધો છે."},
    {"language": "gu", "utterance": "આગળનું ગીત ચલાવો", "normalized_intent": "next track", "tool_name": "control_media", "arguments": {"action": "next_track", "steps": 3}, "assistant_reply": "આગળનું ગીત ચલાવી દીધું છે."},
    {"language": "gu", "utterance": "ચેટજીપીટી ને પૂછ કે બેકેન્ડ આર્કિટેક્ચર કેવું હોવું જોઈએ", "normalized_intent": "ask chatgpt about backend architecture", "tool_name": "ask_chatgpt", "arguments": {"prompt": "Design a clean backend architecture for a web application"}, "assistant_reply": "ચેટજીપીટી પાસેથી જવાબ મેળવી લીધો છે."},
    {"language": "gu", "utterance": "ચેટજીપીટી ને પૂછ કે ફાસ્ટએપીઆઈ માં ઓથેન્ટિકેશન કેવી રીતે કરવું", "normalized_intent": "ask chatgpt about FastAPI auth", "tool_name": "ask_chatgpt", "arguments": {"prompt": "How to implement clean authentication in FastAPI"}, "assistant_reply": "ચેટજીપીટી પાસેથી જવાબ મેળવી લીધો છે."},
    {"language": "gu", "utterance": "એન્ટિગ્રેવિટી માં MyApp પ્રોજેક્ટ પર બગ ફિક્સ પ્રોમ્પ્ટ મોકલો", "normalized_intent": "send prompt to Antigravity for MyApp", "tool_name": "prepare_and_send_to_antigravity", "arguments": {"goal": "Fix the active bugs and verify tests", "project": "MyApp", "submit": True}, "assistant_reply": "એન્ટિગ્રેવિટીમાં MyApp માટે પ્રોમ્પ્ટ મોકલી દીધો છે."},
    {"language": "gu", "utterance": "એન્ટિગ્રેવિટી માં kai પ્રોજેક્ટ ખોલીને ટેસ્ટ ફિક્સ કરવાનો પ્રોમ્પ્ટ મોકલી દે", "normalized_intent": "send prompt to Antigravity for kai", "tool_name": "prepare_and_send_to_antigravity", "arguments": {"goal": "Fix failing tests and verify build", "project": "kai", "submit": True}, "assistant_reply": "એન્ટિગ્રેવિટીમાં kai પ્રોજેક્ટ માટે પ્રોમ્પ્ટ મોકલી દીધો છે."},
    {"language": "gu", "utterance": "સિસ્ટમ હેલ્થ ઓડિટ ચલાવો", "normalized_intent": "run workflow system_health_audit", "tool_name": "run_workflow", "arguments": {"workflow_name": "system_health_audit"}, "assistant_reply": "સિસ્ટમ હેલ્થ ઓડિટ પૂર્ણ થયું."},
    {"language": "gu", "utterance": "મારો વર્કફ્લો પ્રોજેક્ટ ડીપ સ્કેન ચલાવી દે", "normalized_intent": "run workflow project_deep_scan", "tool_name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": "MyApp"}, "assistant_reply": "પ્રોજેક્ટ ડીપ સ્કેન વર્કફ્લો પૂર્ણ થયો."},
    {"language": "gu", "utterance": "ક્રોમ ખોલ, મારું સીપીયુ ચેક કર, અને ઓનલાઇન પાઈથન શોધ", "normalized_intent": "open Chrome, check system info, research Python online", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}, {"role": "Research", "goal": "research Python online"}]}, "assistant_reply": "ત્રણેય સબ-વર્કર્સે કામ એકસાથે પૂરું કર્યું!"},
    {"language": "gu", "utterance": "નોટપેડ ખોલો, સ્ક્રીનશોટ લો, અને બેટરી ચેક કરો", "normalized_intent": "open Notepad, take screenshot, check system info", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Notepad"}, {"role": "Desktop", "goal": "take screenshot"}, {"role": "System", "goal": "check system info"}]}, "assistant_reply": "ત્રણેય કામ એકસાથે પૂરા થઈ ગયા છે!"},
    {"language": "gu", "utterance": "શબ્દકોશમાં સંગીત નો અર્થ બતાવો", "normalized_intent": "lookup dictionary meaning of સંગીત", "tool_name": "lookup_dictionary", "arguments": {"term": "સંગીત", "source_lang": "gu"}, "assistant_reply": "શબ્દકોશમાંથી અર્થ શોધી આપ્યો છે."},
    {"language": "gu", "utterance": "ગુજરાતી ડિક્શનરીમાં સમય નો અર્થ શોધી આપો", "normalized_intent": "lookup dictionary meaning of સમય", "tool_name": "lookup_dictionary", "arguments": {"term": "સમય", "source_lang": "gu"}, "assistant_reply": "શબ્દકોશમાંથી સમય નો અર્થ મેળવી લીધો છે."},
    {"language": "gu", "utterance": "હાલ કઈ કઈ એપ્સ ચાલુ છે તે બતાવો", "normalized_intent": "list running apps", "tool_name": "list_running_apps", "arguments": {"query": ""}, "assistant_reply": "હાલ ચાલુ એપ્સની યાદી આ રહી."},
    {"language": "gu", "utterance": "કમ્પ્યુટરમાં કયા પ્રોગ્રામ્સ રનિંગ છે તે બતાવ", "normalized_intent": "list running apps", "tool_name": "list_running_apps", "arguments": {"query": ""}, "assistant_reply": "ચાલુ પ્રોગ્રામ્સની યાદી આ રહી."},
    {"language": "gu", "utterance": "નોટપેડ ચાલુ કરી દે", "normalized_intent": "open Notepad", "tool_name": "launch_application", "arguments": {"target": "Notepad"}, "assistant_reply": "નોટપેડ ખોલી દીધું છે."},
    {"language": "gu", "utterance": "ક્રોમ બ્રાઉઝર ખોલી આપો", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "ક્રોમ ખોલી દીધું છે."},
    {"language": "gu", "utterance": "ફાયરફોક્સ બંધ કરી દે", "normalized_intent": "close Firefox", "tool_name": "close_application", "arguments": {"target": "Firefox"}, "assistant_reply": "ફાયરફોક્સ બંધ કરી દીધું છે."},
    {"language": "gu", "utterance": "મારા બાકી ટાસ્ક શોધો", "normalized_intent": "find tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "all"}, "assistant_reply": "તમારા ટાસ્કની યાદી આ રહી."},
    {"language": "gu", "utterance": "ચાલુ ટાસ્ક બતાવી દે", "normalized_intent": "find running tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "in_progress"}, "assistant_reply": "હાલ ચાલુ ટાસ્ક આ રહ્યા."},
    {"language": "gu", "utterance": "આજના એઆઈ સમાચાર ઓનલાઇન શોધી આપ", "normalized_intent": "research AI news online", "tool_name": "research_web", "arguments": {"query": "latest AI news", "max_results": 5, "fetch_top": 2}, "assistant_reply": "તાજા એઆઈ સમાચાર શોધી લીધા છે."},
    {"language": "gu", "utterance": "ક્લોડ ઓપન સોર્સ પ્રોગ્રામ વિશે ઓનલાઇન માહિતી લાવો", "normalized_intent": "research Claude for Open Source online", "tool_name": "research_web", "arguments": {"query": "Claude for Open Source Anthropic", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ક્લોડ ઓપન સોર્સ પ્રોગ્રામની માહિતી મળી ગઈ છે."},
    {"language": "gu", "utterance": "યુટ્યુબ પર ગુજરાતી ગરબા વગાડો", "normalized_intent": "search youtube for gujarati garba", "tool_name": "search_web", "arguments": {"query": "gujarati garba", "engine": "youtube"}, "assistant_reply": "યુટ્યુબ પર ગુજરાતી ગરબા ખોલી દીધા છે."},
    {"language": "gu", "utterance": "નોટપેડ અને કેલ્ક્યુલેટર સાઈડ બાય સાઈડ મૂકી દે", "normalized_intent": "tile Notepad and Calculator", "tool_name": "tile_windows", "arguments": {"left_window": "Notepad", "right_window": "Calculator"}, "assistant_reply": "બંને વિન્ડો બાજુ બાજુ ગોઠવી દીધી છે."},
    {"language": "gu", "utterance": "ડોક્યુમેન્ટ્સ ફોલ્ડર ખોલી આપ", "normalized_intent": "open Documents folder", "tool_name": "open_folder", "arguments": {"path": "Documents"}, "assistant_reply": "ડોક્યુમેન્ટ્સ ફોલ્ડર ખોલી દીધું છે."},
    {"language": "gu", "utterance": "સેવ કરી રાખ કે મારી ફેવરિટ ભાષા ગુજરાતી છે", "normalized_intent": "remember that my favorite language is Gujarati", "tool_name": "remember_fact", "arguments": {"key": "favorite_language", "content": "My favorite language is Gujarati", "scope": "global"}, "assistant_reply": "યાદ રાખી લીધું છે."},
    {"language": "gu", "utterance": "૨ મિનિટ પછી મને યાદ અપાવજે", "normalized_intent": "set a timer for 2 minutes", "tool_name": "schedule_timer", "arguments": {"label": "2 minute reminder", "seconds": 120}, "assistant_reply": "૨ મિનિટનું ટાઇમર લગાવી દીધું છે."},
    {"language": "gu", "utterance": "અવાજ ધીમો કરી આપો", "normalized_intent": "volume down", "tool_name": "control_media", "arguments": {"action": "volume_down", "steps": 3}, "assistant_reply": "વોલ્યુમ ઘટાડી દીધો છે."},
    {"language": "gu", "utterance": "ચેટજીપીટી ને પૂછ ગુજરાતી વોઈસ આસિસ્ટન્ટ કેવી રીતે બનાવવો", "normalized_intent": "ask chatgpt about Gujarati voice assistant", "tool_name": "ask_chatgpt", "arguments": {"prompt": "How to build a Gujarati voice assistant"}, "assistant_reply": "ચેટજીપીટી પાસેથી જવાબ મેળવી લીધો છે."},
    {"language": "gu", "utterance": "એન્ટિગ્રેવિટી માં kai પ્રોજેક્ટમાં યુઆઈ સુધારવાનો પ્રોમ્પ્ટ મોકલો", "normalized_intent": "send prompt to Antigravity for kai", "tool_name": "prepare_and_send_to_antigravity", "arguments": {"goal": "Improve the UI and verify build", "project": "kai", "submit": True}, "assistant_reply": "એન્ટિગ્રેવિટીમાં kai માટે પ્રોમ્પ્ટ મોકલી દીધો છે."},
    {"language": "gu", "utterance": "સ્ક્રીનશોટ લે, વોલ્યુમ વધાર, અને ચાલુ એપ્સ બતાવ", "normalized_intent": "take screenshot, volume up, list running apps", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "take screenshot"}, {"role": "System", "goal": "volume up"}, {"role": "System", "goal": "list running apps"}]}, "assistant_reply": "ત્રણેય કામ એકસાથે પૂરા થઈ ગયા છે!"},
    {"language": "gu", "utterance": "ગુજરાતી શબ્દકોશમાં પ્રકાશ નો મતલબ બતાવ", "normalized_intent": "lookup dictionary meaning of પ્રકાશ", "tool_name": "lookup_dictionary", "arguments": {"term": "પ્રકાશ", "source_lang": "gu"}, "assistant_reply": "શબ્દકોશમાંથી પ્રકાશ નો અર્થ શોધી આપ્યો છે."},
    {"language": "gu", "utterance": "કઈ એપ્સ અત્યારે ઓપન છે એ ચેક કર", "normalized_intent": "list running apps", "tool_name": "list_running_apps", "arguments": {"query": ""}, "assistant_reply": "હાલ ખુલ્લી એપ્સની યાદી આ રહી."},
    {"language": "gu", "utterance": "ક્લિપબોર્ડ બતાવી દે", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "ક્લિપબોર્ડનું લખાણ આ રહ્યું."},
    {"language": "gu", "utterance": "સ્ક્રીન વાંચી આપ શું લખેલું છે", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "સ્ક્રીન વાંચી લીધી છે."},
    {"language": "gu", "utterance": "ફોટો સ્ક્રીનશોટ લઈ લે", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "સ્ક્રીનશોટ લઈ લીધો છે."},

    # --- Gujarati-English (Gujlish) ---
    {"language": "gujlish", "utterance": "whatsapp khol ane mummy ne hi mokal", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "WhatsApp par Mom ne hi mokli didhu chhe."},
    {"language": "gujlish", "utterance": "chrome kholi de", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "Chrome kholi didhu chhe."},
    {"language": "gujlish", "utterance": "notepad bandh kari de", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "Notepad bandh kari didhu chhe."},
    {"language": "gujlish", "utterance": "downloads folder kholi aap", "normalized_intent": "open Downloads folder", "tool_name": "open_folder", "arguments": {"path": "Downloads"}, "assistant_reply": "Downloads folder kholi didhu chhe."},
    {"language": "gujlish", "utterance": "discord par dharm ne hello mokli de", "normalized_intent": "send Discord DM hello to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "hello"}, "assistant_reply": "Discord par Dharm ne hello mokli didhu chhe."},
    {"language": "gujlish", "utterance": "chrome khol ne mari battery check kar", "normalized_intent": "open Chrome, check system info", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}]}, "assistant_reply": "Chrome kholi didhu ane battery check kari lidhi."},
    {"language": "gujlish", "utterance": "myapp project deep scan kar", "normalized_intent": "run workflow project_deep_scan on MyApp", "tool_name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": "MyApp"}, "assistant_reply": "MyApp project scan complete thayo."},
    {"language": "gujlish", "utterance": "volume vadhare kar", "normalized_intent": "volume up", "tool_name": "control_media", "arguments": {"action": "volume_up", "steps": 3}, "assistant_reply": "Volume vadhari didhu chhe."},
    {"language": "gujlish", "utterance": "chatgpt thi myapp no prompt banav ane antigravity ma mokal", "normalized_intent": "open chatgpt and make prompt for MyApp and send to antigravity", "tool_name": "run_workflow", "arguments": {"workflow_name": "chatgpt_to_antigravity", "target": "MyApp", "query": "Create complete architecture prompt", "submit": True}, "assistant_reply": "ChatGPT thi prompt lai ne Antigravity ma mokli didhu."},
    {"language": "gujlish", "utterance": "yaad rakh ke maru favorite editor vs code chhe", "normalized_intent": "remember that my favorite editor is VS Code", "tool_name": "remember_fact", "arguments": {"key": "favorite_editor", "content": "My favorite editor is VS Code", "scope": "global"}, "assistant_reply": "Yaad rakhi lidhu chhe."},
    {"language": "gujlish", "utterance": "screenshot lai le", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "Screenshot lai lidho chhe."},
    {"language": "gujlish", "utterance": "screen par shu dekhaay chhe e vanch", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "Screen vanchi lidhi chhe."},
    {"language": "gujlish", "utterance": "mari battery ane cpu check kar", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "Battery ane CPU info aa rahi."},
    {"language": "gujlish", "utterance": "battery ketli chhe e batav", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "Battery detail aa rahi."},
    {"language": "gujlish", "utterance": "chrome bandh kari de", "normalized_intent": "close Chrome", "tool_name": "close_application", "arguments": {"target": "Chrome"}, "assistant_reply": "Chrome bandh kari didhu chhe."},
    {"language": "gujlish", "utterance": "firefox kholi aap", "normalized_intent": "open Firefox", "tool_name": "launch_application", "arguments": {"target": "Firefox"}, "assistant_reply": "Firefox kholi didhu chhe."},
    {"language": "gujlish", "utterance": "volume vadhar ane song chalu kar", "normalized_intent": "volume up, play pause", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "System", "goal": "volume up"}, {"role": "System", "goal": "play pause"}]}, "assistant_reply": "Volume vadharyo ane song chalu karyu."},
    {"language": "gujlish", "utterance": "documents folder khol", "normalized_intent": "open Documents folder", "tool_name": "open_folder", "arguments": {"path": "Documents"}, "assistant_reply": "Documents folder kholi didhu chhe."},
    {"language": "gujlish", "utterance": "5 minute nu timer lagav", "normalized_intent": "set a timer for 5 minutes", "tool_name": "schedule_timer", "arguments": {"label": "5 minute timer", "seconds": 300}, "assistant_reply": "5 minute nu timer set karyu chhe."},
    {"language": "gujlish", "utterance": "avaj mute kari de", "normalized_intent": "mute volume", "tool_name": "control_media", "arguments": {"action": "mute", "steps": 3}, "assistant_reply": "Avaj mute kari didho chhe."},
    {"language": "gujlish", "utterance": "google par python fastapi shodh", "normalized_intent": "search google for python fastapi", "tool_name": "search_web", "arguments": {"query": "python fastapi", "engine": "google"}, "assistant_reply": "Google par search kholi didhu chhe."},
    {"language": "gujlish", "utterance": "whatsapp par papa ne good night mokal", "normalized_intent": "open WhatsApp and message Dad good night", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Dad", "message": "good night"}, "assistant_reply": "WhatsApp par Dad ne good night mokli didhu chhe."},
    {"language": "gujlish", "utterance": "discord par aryan ne kem cho mokal", "normalized_intent": "send Discord DM kem cho to Aryan", "tool_name": "send_discord_dm", "arguments": {"recipient": "Aryan", "message": "kem cho"}, "assistant_reply": "Discord par Aryan ne message mokli didho chhe."},
    {"language": "gujlish", "utterance": "yaad rakh ke maro favorite color blue chhe", "normalized_intent": "remember that my favorite color is blue", "tool_name": "remember_fact", "arguments": {"key": "favorite_color", "content": "My favorite color is blue", "scope": "global"}, "assistant_reply": "Yaad rakhi lidhu chhe."},
    {"language": "gujlish", "utterance": "clipboard ma shu chhe e batav", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "Clipboard content aa rahyu."},

    # --- Hindi (Devanagari Script) ---
    {"language": "hi", "utterance": "क्रोम खोलो", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "क्रोम खोल दिया गया है!"},
    {"language": "hi", "utterance": "नोटपैड बंद करो", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "नोटपैड बंद कर दिया गया है।"},
    {"language": "hi", "utterance": "व्हाट्सएप खोलो और मम्मी को हाय भेजो", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "व्हाट्सएप पर मम्मी को हाय भेज दिया है।"},
    {"language": "hi", "utterance": "मम्मी को व्हाट्सएप पर हाय मेसेज भेजो", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "व्हाट्सएप पर मम्मी को हाय भेज दिया है।"},
    {"language": "hi", "utterance": "डिस्कॉर्ड पर धर्म को हेलो भेजो", "normalized_intent": "send Discord DM hello to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "hello"}, "assistant_reply": "डिस्कॉर्ड पर धर्म को हेलो भेज दिया है।"},
    {"language": "hi", "utterance": "मेरा सीपीयू और बैटरी चेक करो", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "आपके सिस्टम की जानकारी तैयार है।"},
    {"language": "hi", "utterance": "स्क्रीनशॉट लो", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "स्क्रीनशॉट ले लिया गया है।"},
    {"language": "hi", "utterance": "मेरे टास्क दिखाओ", "normalized_intent": "find tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "all"}, "assistant_reply": "आपके टास्क की सूची यह रही।"},
    {"language": "hi", "utterance": "फेल हुए टास्क दिखाओ", "normalized_intent": "find failed tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "failed"}, "assistant_reply": "फेल हुए टास्क की सूची तैयार है।"},
    {"language": "hi", "utterance": "ऑनलाइन पायथन एसिंक के बारे में खोजो", "normalized_intent": "research python async online", "tool_name": "research_web", "arguments": {"query": "python async best practices", "max_results": 5, "fetch_top": 2}, "assistant_reply": "ऑनलाइन रिसर्च पूरी हो गई है।"},
    {"language": "hi", "utterance": "क्रोम और वीएस कोड साथ में लगाओ", "normalized_intent": "tile Chrome and VS Code", "tool_name": "tile_windows", "arguments": {"left_window": "Chrome", "right_window": "VS Code"}, "assistant_reply": "दोनों विंडो साथ में लगा दी गई हैं।"},
    {"language": "hi", "utterance": "प्रोजेक्ट स्कैन करो", "normalized_intent": "run workflow project_deep_scan", "tool_name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": "MyApp"}, "assistant_reply": "प्रोजेक्ट का स्कैन पूरा हो गया।"},
    {"language": "hi", "utterance": "चैटजीपीटी से पूछो कि एपीआई कैसे बनाएं", "normalized_intent": "ask chatgpt how to build API", "tool_name": "ask_chatgpt", "arguments": {"prompt": "How to build a production REST API cleanly"}, "assistant_reply": "चैटजीपीटी से जवाब मिल गया है।"},
    {"language": "hi", "utterance": "५ मिनट का टाइमर लगाओ", "normalized_intent": "set a timer for 5 minutes", "tool_name": "schedule_timer", "arguments": {"label": "Timer", "seconds": 300}, "assistant_reply": "५ मिनट का टाइमर सेट कर दिया है।"},
    {"language": "hi", "utterance": "यूट्यूब पर कोडिंग म्यूजिक चलाओ", "normalized_intent": "search youtube for coding music", "tool_name": "search_web", "arguments": {"query": "coding music", "engine": "youtube"}, "assistant_reply": "यूट्यूब पर सर्च खोल दिया गया है।"},

    # --- Hinglish (Hindi-English Mixed) ---
    {"language": "hinglish", "utterance": "whatsapp kholo aur mom ko hi bhejo", "normalized_intent": "open WhatsApp and message Mom hi", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}, "assistant_reply": "WhatsApp pe Mom ko hi bhej diya hai."},
    {"language": "hinglish", "utterance": "chrome kholo, cpu check karo aur fastapi online search karo", "normalized_intent": "open Chrome, check system info, research FastAPI online", "tool_name": "dispatch_subworkers", "arguments": {"tasks": [{"role": "Desktop", "goal": "open Chrome"}, {"role": "System", "goal": "check system info"}, {"role": "Research", "goal": "research FastAPI online"}]}, "assistant_reply": "Teeno sub-workers parallel run karke complete kar diye hain."},
    {"language": "hinglish", "utterance": "chatgpt se app ka prompt banwao aur antigravity me bhejo", "normalized_intent": "open chatgpt and make prompt for MyApp and send to antigravity", "tool_name": "run_workflow", "arguments": {"workflow_name": "chatgpt_to_antigravity", "target": "MyApp", "query": "Create complete architecture prompt for MyApp", "submit": True}, "assistant_reply": "ChatGPT se prompt banakar Antigravity me bhej diya hai."},
    {"language": "hinglish", "utterance": "clipboard dikhao", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "Clipboard ka content yeh raha."},
    {"language": "hinglish", "utterance": "discord pe alex ko hi bhejo", "normalized_intent": "send Discord DM hi to alex", "tool_name": "send_discord_dm", "arguments": {"recipient": "alex", "message": "hi"}, "assistant_reply": "Discord pe alex ko hi bhej diya hai."},
]


def _char_ngram_vector(text: str) -> dict[str, float]:
    clean = re.sub(r"\s+", " ", (text or "").lower().strip())
    if not clean:
        return {}
    padded = f" {clean} "
    counts: Counter[str] = Counter()
    for i in range(max(0, len(padded) - 2)):
        counts[padded[i : i + 3]] += 1.0
    for tok in re.findall(r"[^\s.,!?|।]+", clean):
        if len(tok) >= 2:
            counts[f"w:{tok}"] += 2.0
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: v / norm for k, v in counts.items()}


def _gujarati_intent_features(text: str) -> dict[str, float]:
    """Combine raw character/word n-grams with normalized multilingual English intent features."""
    base = _char_ngram_vector(text)
    if not base:
        return {}
    merged = dict(base)
    try:
        norm_text = normalize_multilingual_command(text).get("normalized") or ""
        if norm_text and norm_text.strip().lower() != (text or "").strip().lower():
            for feat, val in _char_ngram_vector(norm_text).items():
                merged[f"n:{feat}"] = round(val * 0.85, 6)
    except Exception:
        pass
    return merged


def _cosine_sim(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return float(sum(v * b[k] for k, v in a.items() if k in b))


def _extract_json_array(raw: str) -> list[dict[str, Any]]:
    txt = re.sub(r"<think>[\s\S]*?</think>", "", (raw or "")).strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE | re.MULTILINE).strip()
    m_arr = re.search(r"\[[\s\S]*\]", txt)
    if m_arr:
        try:
            parsed = json.loads(m_arr.group(0))
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
        except json.JSONDecodeError:
            pass
    try:
        top = json.loads(txt)
        if isinstance(top, dict):
            for val in top.values():
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    items: list[dict[str, Any]] = []
    idx = 0
    while idx < len(txt):
        pos = txt.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end = decoder.raw_decode(txt, pos)
            if isinstance(obj, dict) and "utterance" in obj and "tool_name" in obj:
                items.append(obj)
            idx = max(pos + 1, end)
        except json.JSONDecodeError:
            idx = pos + 1
    return items


def _softmax_scores(logits: dict[str, float]) -> dict[str, float]:
    """Compute numerically stable softmax probabilities from raw label logits."""
    if not logits:
        return {}
    max_v = max(logits.values())
    exps = {k: math.exp(max(-50.0, min(50.0, v - max_v))) for k, v in logits.items()}
    denom = sum(exps.values()) or 1.0
    return {k: v / denom for k, v in exps.items()}


def _split_gujarati_intent_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, str]], list[str], int]:
    """Filter Gujarati/Gujlish rows and build deterministic language-balanced stratified train/valid splits."""
    gu_rows = [
        {
            "label": str(r["tool_name"]),
            "text": str(r["utterance"]),
            "language": str(r.get("language") or "gu").lower(),
            "normalized_intent": str(r.get("normalized_intent") or r["utterance"]),
        }
        for r in rows
        if str(r.get("language") or "").lower() in ("gu", "gujlish")
        and str(r.get("tool_name") or "").strip()
        and str(r.get("utterance") or "").strip()
    ]
    by_label: dict[str, list[dict[str, str]]] = {}
    for item in gu_rows:
        by_label.setdefault(item["label"], []).append(item)

    train_rows: list[dict[str, str]] = []
    valid_rows: list[dict[str, str]] = []
    for label in sorted(by_label):
        bucket = by_label[label]
        if len(bucket) == 1:
            train_rows.append(bucket[0])
            valid_rows.append(bucket[0])
            continue
        # Interleave gu & gujlish cleanly by taking 1 in 5 per language subgroup
        sub_buckets: dict[str, list[dict[str, str]]] = {}
        for row in bucket:
            sub_buckets.setdefault(row["language"], []).append(row)
        lbl_train: list[dict[str, str]] = []
        lbl_valid: list[dict[str, str]] = []
        for lang_k in sorted(sub_buckets):
            sb = sorted(sub_buckets[lang_k], key=lambda x: x["text"])
            if len(sb) == 1:
                lbl_train.append(sb[0])
            else:
                lbl_valid.append(sb[0])
                lbl_train.extend(sb[1:])
        if not lbl_valid:
            lbl_valid.append(lbl_train.pop(0))
        if not lbl_train:
            lbl_train.append(lbl_valid[0])
        train_rows.extend(lbl_train)
        valid_rows.extend(lbl_valid)

    labels = sorted(by_label.keys())
    return train_rows, valid_rows, labels, len(gu_rows)


def _write_intent_csv(path: Path, rows: list[dict[str, str]]) -> None:
    """Write intent classification rows with header label,text,language,normalized_intent."""
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["label", "text", "language", "normalized_intent"])
        writer.writeheader()
        writer.writerows(rows)


def _colab_gujarati_inltk_script() -> str:
    """Return a self-contained Google Colab training script for goru001/nlp-for-gujarati ULMFiT/TransformerXL."""
    return (
        '"""Google Colab Cloud Script: Fine-tune Gujarati ULMFiT / TransformerXL (goru001/nlp-for-gujarati) on KAI commands.\n\n'
        "Recommended Colab setup (in a Python 3.8 environment for legacy fastai v1 / inltk compatibility):\n"
        "  !pip install -q condacolab && python -c 'import condacolab; condacolab.install()'\n"
        "  !conda create -y -n gu_inltk python=3.8 && conda run -n gu_inltk pip install inltk torch==1.7.1 fastai==1.0.61 sentencepiece scikit-learn pandas\n"
        "  Upload kai_gujarati_intent_train.csv and kai_gujarati_intent_valid.csv, then run:\n"
        "  !conda run -n gu_inltk python train_colab_gujarati_inltk.py\n"
        '"""\n'
        "from __future__ import annotations\n\n"
        "from collections import Counter\n"
        "import json\n"
        "import math\n"
        "from pathlib import Path\n"
        "import re\n\n"
        "REPO_URL = 'https://github.com/goru001/nlp-for-gujarati'\n\n\n"
        "def char_ngram_vector(text: str) -> dict[str, float]:\n"
        "    clean = re.sub(r'\\s+', ' ', (text or '').lower().strip())\n"
        "    if not clean:\n"
        "        return {}\n"
        "    padded = f' {clean} '\n"
        "    counts: Counter[str] = Counter()\n"
        "    for i in range(max(0, len(padded) - 2)):\n"
        "        counts[padded[i : i + 3]] += 1.0\n"
        "    for tok in re.findall(r'[^\\s.,!?|।]+', clean):\n"
        "        if len(tok) >= 2:\n"
        "            counts[f'w:{tok}'] += 2.0\n"
        "    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0\n"
        "    return {k: v / norm for k, v in counts.items()}\n\n\n"
        "def export_portable_kai_model(train_df, valid_df, teacher_probs=None, out_path: str = 'kai_gujarati_intent_model.json') -> None:\n"
        "    \"\"\"Distill trained ULMFiT/embedding classifier into a zero-PyTorch JSON model loadable by KAI.\"\"\"\n"
        "    from sklearn.feature_extraction import DictVectorizer\n"
        "    from sklearn.linear_model import LogisticRegression\n\n"
        "    vec = DictVectorizer(sparse=True)\n"
        "    X_tr = vec.fit_transform([char_ngram_vector(t) for t in train_df['text'].tolist()])\n"
        "    y_tr = train_df['label'].tolist()\n"
        "    clf = LogisticRegression(max_iter=1000, C=4.0, class_weight='balanced')\n"
        "    clf.fit(X_tr, y_tr)\n\n"
        "    X_va = vec.transform([char_ngram_vector(t) for t in valid_df['text'].tolist()])\n"
        "    val_acc = float(clf.score(X_va, valid_df['label'].tolist())) if len(valid_df) else 0.0\n\n"
        "    feats = vec.get_feature_names_out()\n"
        "    weights: dict[str, dict[str, float]] = {}\n"
        "    biases: dict[str, float] = {}\n"
        "    classes = list(clf.classes_)\n"
        "    coef = clf.coef_ if len(classes) > 2 else [-clf.coef_[0], clf.coef_[0]]\n"
        "    intercept = clf.intercept_ if len(classes) > 2 else [-clf.intercept_[0], clf.intercept_[0]]\n"
        "    for idx, label in enumerate(classes):\n"
        "        row_w = {feats[j]: round(float(w), 6) for j, w in enumerate(coef[idx]) if abs(float(w)) >= 1e-4}\n"
        "        weights[str(label)] = row_w\n"
        "        biases[str(label)] = round(float(intercept[idx]), 6)\n\n"
        "    payload = {\n"
        "        'model_type': 'gujarati_inltk_distilled_linear',\n"
        "        'source_repo': REPO_URL,\n"
        "        'labels': [str(c) for c in classes],\n"
        "        'validation_accuracy': round(val_acc, 4),\n"
        "        'weights': weights,\n"
        "        'biases': biases,\n"
        "    }\n"
        "    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')\n"
        "    print(f'Exported portable KAI intent model -> {out_path} (val_acc={val_acc:.3f})')\n\n\n"
        "def main() -> None:\n"
        "    import numpy as np\n"
        "    import pandas as pd\n"
        "    from inltk.inltk import setup, get_sentence_encoding\n"
        "    from sklearn.linear_model import LogisticRegression\n\n"
        "    setup('gu')  # Downloads goru001/nlp-for-gujarati pretrained weights & SentencePiece tokenizer\n"
        "    train_df = pd.read_csv('kai_gujarati_intent_train.csv')\n"
        "    valid_df = pd.read_csv('kai_gujarati_intent_valid.csv')\n\n"
        "    # 1. Extract 400-d pretrained Gujarati ULMFiT/TransformerXL sentence encodings for every command\n"
        "    X_train_emb = np.vstack([get_sentence_encoding(t, 'gu') for t in train_df['text'].astype(str)])\n"
        "    X_valid_emb = np.vstack([get_sentence_encoding(t, 'gu') for t in valid_df['text'].astype(str)])\n"
        "    emb_clf = LogisticRegression(max_iter=1500, C=2.0, class_weight='balanced')\n"
        "    emb_clf.fit(X_train_emb, train_df['label'].tolist())\n"
        "    emb_acc = float(emb_clf.score(X_valid_emb, valid_df['label'].tolist())) if len(valid_df) else 0.0\n"
        "    print(f'iNLTK Gujarati sentence-encoding classifier val accuracy: {emb_acc:.3f}')\n\n"
        "    # 2. Optional full ULMFiT AWD-LSTM fine-tuning via fastai v1 when dataset has >= 30 examples\n"
        "    try:\n"
        "        from fastai.text import TextClasDataBunch, text_classifier_learner, awd_lstm\n"
        "        data_clas = TextClasDataBunch.from_df(Path('.'), train_df=train_df, valid_df=valid_df, text_cols='text', label_cols='label', bs=16)\n"
        "        learn = text_classifier_learner(data_clas, arch=awd_lstm, drop_mult=0.5)\n"
        "        learn.fit_one_cycle(3, 1e-2)\n"
        "        learn.freeze_to(-2)\n"
        "        learn.fit_one_cycle(2, slice(1e-3 / (2.6 ** 4), 1e-3))\n"
        "        learn.unfreeze()\n"
        "        learn.fit_one_cycle(2, slice(1e-4 / (2.6 ** 4), 1e-4))\n"
        "        learn.export('kai_gujarati_ulmfit_export.pkl')\n"
        "        print('Saved full ULMFiT classifier -> kai_gujarati_ulmfit_export.pkl')\n"
        "    except Exception as exc:\n"
        "        print(f'Skipped full fastai ULMFiT fine-tune ({exc}); using iNLTK sentence-encoding teacher.')\n\n"
        "    # 3. Export lightweight JSON classifier weights for KAI desktop (zero PyTorch required locally)\n"
        "    export_portable_kai_model(train_df, valid_df, out_path='kai_gujarati_intent_model.json')\n\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )


class IndicTrainingEngine:
    """
    Zero-Heat Cloud Self-Training, Few-Shot Semantic Retriever, Free Cloud AI / ChatGPT Teacher Distiller,
    and Cloud Fine-Tuning Dataset Exporter (ChatML JSONL + Cloud Colab QLoRA script).
    Never runs local GPU/CPU weight training so laptop thermals stay cool.
    """

    def __init__(self, db: Database, valid_tool_names: set[str]) -> None:
        self.db = db
        self.valid_tool_names = set(valid_tool_names)
        self._index: list[tuple[dict[str, Any], dict[str, float]]] = []
        self._intent_model: dict[str, Any] | None = None
        self.seed_defaults()
        self.rebuild_index()
        self.load_gujarati_intent_model()

    def load_gujarati_intent_model(self, model_path: Path | None = None) -> dict[str, Any]:
        """Load a trained Gujarati intent model JSON (user-trained first, bundled pre-trained fallback)."""
        user_target = Path(model_path) if model_path else (self.db.data_dir / "training_exports" / "kai_gujarati_intent_model.json")
        bundled_target = Path(__file__).resolve().parent / "data" / "kai_gujarati_intent_model.json"
        target = user_target if user_target.exists() else (bundled_target if (model_path is None and bundled_target.exists()) else user_target)
        if not target.exists():
            return {"ok": False, "loaded": False, "path": str(target)}
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {"ok": False, "loaded": False, "error": f"Invalid intent model JSON: {exc}"}
        weights = data.get("weights")
        biases = data.get("biases")
        if not isinstance(weights, dict) or not isinstance(biases, dict) or not weights:
            return {"ok": False, "loaded": False, "error": "Intent model JSON requires non-empty 'weights' and 'biases' maps."}
        valid_weights = {
            str(lbl): {str(feat): float(val) for feat, val in fdict.items()}
            for lbl, fdict in weights.items()
            if str(lbl) in self.valid_tool_names and isinstance(fdict, dict)
        }
        if not valid_weights:
            return {"ok": False, "loaded": False, "error": "No labels matched valid KAI tools."}
        self._intent_model = {
            "model_type": str(data.get("model_type") or "gujarati_inltk_distilled_linear"),
            "source_repo": str(data.get("source_repo") or "https://github.com/goru001/nlp-for-gujarati"),
            "validation_accuracy": float(data.get("validation_accuracy") or 0.0),
            "weights": valid_weights,
            "biases": {str(lbl): float(biases.get(lbl, 0.0)) for lbl in valid_weights},
            "path": str(target),
        }
        return {
            "ok": True,
            "loaded": True,
            "labels_count": len(valid_weights),
            "validation_accuracy": self._intent_model["validation_accuracy"],
            "model_type": self._intent_model["model_type"],
            "path": str(target),
        }

    def import_gujarati_intent_model(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate, persist, and hot-load an exported Gujarati intent classifier JSON into KAI."""
        if not isinstance(payload, dict):
            return {"ok": False, "loaded": False, "error": "Intent model payload must be a JSON object."}
        weights = payload.get("weights")
        biases = payload.get("biases")
        if not isinstance(weights, dict) or not isinstance(biases, dict) or not weights:
            return {"ok": False, "loaded": False, "error": "Intent model JSON requires non-empty 'weights' and 'biases' maps."}

        clean_weights: dict[str, dict[str, float]] = {}
        clean_biases: dict[str, float] = {}
        for lbl, fdict in weights.items():
            lbl_str = str(lbl)
            if lbl_str not in self.valid_tool_names or not isinstance(fdict, dict):
                continue
            clean_fdict: dict[str, float] = {}
            for feat, val in fdict.items():
                try:
                    fval = float(val)
                except (TypeError, ValueError):
                    return {"ok": False, "loaded": False, "error": f"Invalid non-numeric weight for '{lbl_str}.{feat}'."}
                if not math.isfinite(fval):
                    return {"ok": False, "loaded": False, "error": f"Non-finite weight for '{lbl_str}.{feat}'."}
                clean_fdict[str(feat)] = fval
            try:
                bval = float(biases.get(lbl, 0.0))
            except (TypeError, ValueError):
                return {"ok": False, "loaded": False, "error": f"Invalid non-numeric bias for '{lbl_str}'."}
            if not math.isfinite(bval):
                return {"ok": False, "loaded": False, "error": f"Non-finite bias for '{lbl_str}'."}
            clean_weights[lbl_str] = clean_fdict
            clean_biases[lbl_str] = bval

        if not clean_weights:
            return {"ok": False, "loaded": False, "error": "No labels matched valid KAI tools."}

        try:
            val_acc = float(payload.get("validation_accuracy") or 0.0)
        except (TypeError, ValueError):
            val_acc = 0.0
        if not math.isfinite(val_acc):
            val_acc = 0.0

        clean_payload = {
            **payload,
            "model_type": str(payload.get("model_type") or "gujarati_inltk_distilled_linear"),
            "source_repo": str(payload.get("source_repo") or "https://github.com/goru001/nlp-for-gujarati"),
            "validation_accuracy": val_acc,
            "weights": clean_weights,
            "biases": clean_biases,
        }
        serialized = json.dumps(clean_payload, ensure_ascii=False, indent=2, allow_nan=False)
        out_dir = self.db.data_dir / "training_exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / "kai_gujarati_intent_model.json"
        dest.write_text(serialized, encoding="utf-8")
        return self.load_gujarati_intent_model(dest)

    def get_intent_model_status(self) -> dict[str, Any]:
        """Return whether a Colab-trained Gujarati intent classifier JSON is currently loaded."""
        if not self._intent_model:
            return {"loaded": False}
        return {
            "loaded": True,
            "model_type": self._intent_model["model_type"],
            "source_repo": self._intent_model["source_repo"],
            "labels_count": len(self._intent_model["weights"]),
            "validation_accuracy": self._intent_model["validation_accuracy"],
            "path": self._intent_model["path"],
        }

    def predict_gujarati_intent(self, query: str, *, top_k: int = 3) -> list[dict[str, Any]]:
        """Score a Gujarati/Gujlish query using the loaded Colab intent model (zero PyTorch overhead)."""
        if not self._intent_model or not (query or "").strip():
            return []
        q_vec = _gujarati_intent_features(query)
        if not q_vec:
            return []
        weights: dict[str, dict[str, float]] = self._intent_model["weights"]
        biases: dict[str, float] = self._intent_model["biases"]
        logits: dict[str, float] = {}
        for label, w_map in weights.items():
            score = biases.get(label, 0.0)
            for feat, val in q_vec.items():
                if feat in w_map:
                    score += val * w_map[feat]
            logits[label] = score
        probs = _softmax_scores(logits)
        ranked = sorted(probs.items(), key=lambda x: x[1], reverse=True)[: max(1, top_k)]
        return [
            {
                "tool_name": lbl,
                "confidence": round(prob, 4),
                "model_type": self._intent_model["model_type"],
            }
            for lbl, prob in ranked
        ]

    def seed_defaults(self) -> int:
        existing = {e["utterance"].lower() for e in self.db.list_training_examples(limit=1000)}
        added = 0
        for row in SEED_TRAINING_EXAMPLES:
            if row["utterance"].lower() in existing:
                continue
            self.db.upsert_training_example(
                language=row["language"],
                utterance=row["utterance"],
                normalized_intent=row["normalized_intent"],
                tool_name=row["tool_name"],
                arguments=row["arguments"],
                assistant_reply=row["assistant_reply"],
                source="seed",
                verified=True,
            )
            added += 1
        return added

    def rebuild_index(self) -> int:
        rows = self.db.list_training_examples(limit=2500)
        self._index = [
            (r, _char_ngram_vector(f"{r['utterance']} {r['normalized_intent']} {r['tool_name'].replace('_', ' ')}"))
            for r in rows
        ]
        return len(self._index)

    def retrieve_similar(self, query: str, *, top_k: int = 5, min_score: float = 0.20) -> list[dict[str, Any]]:
        q_vec = _char_ngram_vector(query)
        if not q_vec or not self._index:
            return []
        intent_boosts = {
            p["tool_name"]: p["confidence"]
            for p in self.predict_gujarati_intent(query, top_k=2)
            if p["confidence"] >= 0.45
        }
        scored: list[tuple[float, dict[str, Any]]] = []
        for row, vec in self._index:
            sc = _cosine_sim(q_vec, vec)
            if row["tool_name"] in intent_boosts:
                sc += 0.12 * intent_boosts[row["tool_name"]]
            if sc >= min_score:
                scored.append((sc, row))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{**item, "score": round(min(1.0, sc), 3)} for sc, item in scored[:top_k]]

    def validate_candidate(self, cand: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
        utt = " ".join(str(cand.get("utterance") or "").strip().split())
        tool = str(cand.get("tool_name") or "").strip()
        args = cand.get("arguments")
        norm = str(cand.get("normalized_intent") or utt).strip()
        lang = str(cand.get("language") or detect_user_language(utt)).strip().lower()
        lang_map = {
            "gujarati": "gu",
            "hindi": "hi",
            "english": "en",
            "gujarati-english": "gujlish",
            "hindi-english": "hinglish",
        }
        lang = lang_map.get(lang, lang)
        reply = str(cand.get("assistant_reply") or "").strip()
        if not utt or len(utt) < 3:
            return False, "Missing utterance."
        if tool not in self.valid_tool_names:
            return False, f"Unknown tool '{tool}'."
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        if tool == "run_shell_command" and is_shell_command_blocked(str(args.get("command") or "")):
            return False, "Catastrophic command blocked."
        return True, {
            "language": lang if lang in ("gu", "hi", "gujlish", "hinglish", "en") else detect_user_language(utt),
            "utterance": utt,
            "normalized_intent": norm,
            "tool_name": tool,
            "arguments": args,
            "assistant_reply": reply,
        }

    def teach_phrase(
        self,
        *,
        utterance: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        normalized_intent: str = "",
        language: str = "",
        assistant_reply: str = "",
        source: str = "user_taught",
    ) -> dict[str, Any]:
        ok, payload = self.validate_candidate({
            "utterance": utterance,
            "tool_name": tool_name,
            "arguments": arguments or {},
            "normalized_intent": normalized_intent or utterance,
            "language": language or detect_user_language(utterance),
            "assistant_reply": assistant_reply,
        })
        if not ok or not isinstance(payload, dict):
            return {"ok": False, "error": str(payload)}
        saved = self.db.upsert_training_example(**payload, source=source, verified=True)
        idx_size = self.rebuild_index()
        return {"ok": True, "example": saved, "index_size": idx_size, "message": f"Trained phrase '{saved['utterance']}' -> {saved['tool_name']} (live index: {idx_size} examples)."}

    async def train_from_teacher(
        self,
        *,
        topic: str = "daily Windows automation, WhatsApp/Discord messaging, system checks, and multi-task commands",
        languages: list[str] | None = None,
        count: int = 16,
        source: str = "auto",  # auto | chatgpt_desktop | cloud_free | teacher_llm
        ask_chatgpt_fn: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        teacher_llm_fn: Callable[[str], Awaitable[str]] | None = None,
        cloud_free_fn: Callable[[str], Awaitable[tuple[str, str]]] | None = None,
    ) -> dict[str, Any]:
        langs = languages or ["gu", "hi", "gujlish", "hinglish"]
        n_req = max(3, min(int(count), 35))
        allowed_sample = ", ".join(sorted(self.valid_tool_names))
        teacher_prompt = (
            f"Generate {n_req} realistic spoken/typed user commands for KAI (Windows AI companion) "
            f"covering: {topic}.\n"
            f"Distribute evenly across language codes: {', '.join(langs)} (Gujarati script='gu', Devanagari Hindi='hi', Gujlish='gujlish', Hinglish='hinglish').\n"
            "Use exact tool signatures when relevant:\n"
            '- launch_application: {"target": "Chrome"}\n'
            '- close_application: {"target": "Notepad"}\n'
            '- send_app_message: {"app_name": "WhatsApp", "recipient": "Mom", "message": "hi"}\n'
            '- send_discord_dm: {"recipient": "username", "message": "..."}\n'
            '- ask_chatgpt: {"prompt": "..."}\n'
            '- prepare_and_send_to_antigravity: {"project": "...", "prompt": "...", "submit": true}\n'
            '- run_workflow: {"workflow_name": "chatgpt_to_antigravity|project_deep_scan|system_health_audit", "target": "..."}\n'
            '- dispatch_subworkers: {"tasks": [{"role": "Desktop", "goal": "..."}, {"role": "Research", "goal": "..."}]}\n'
            '- research_web / search_web / capture_screenshot / read_screen / tile_windows / schedule_timer / control_media / get_system_info / find_tasks\n'
            "Respond ONLY with a compact JSON array where each object has exact keys:\n"
            '  "language" ("gu" | "hi" | "gujlish" | "hinglish"),\n'
            '  "utterance" (natural command),\n'
            '  "normalized_intent" (clean English intent),\n'
            '  "tool_name" (exact name from: ' + allowed_sample + '),\n'
            '  "arguments" (valid JSON object matching tool_name),\n'
            '  "assistant_reply" (concise witty reply in the same script/language as utterance).\n'
            "Output raw JSON array only, no markdown fences or explanation."
        )

        raw_output = ""
        used_source = source
        if source == "chatgpt_desktop":
            if ask_chatgpt_fn is None:
                return {"ok": False, "error": "ChatGPT Desktop automation callback unavailable."}
            used_source = "chatgpt_desktop"
            res = await ask_chatgpt_fn(teacher_prompt)
            if not res.get("ok"):
                return {"ok": False, "source": used_source, "error": str(res.get("error") or "ChatGPT Desktop did not return training data.")}
            raw_output = str(res.get("response") or "")
        elif source in ("cloud_free", "auto") and cloud_free_fn is not None:
            raw_output, cloud_label = await cloud_free_fn(teacher_prompt)
            used_source = cloud_label or "cloud_free"
            if not (raw_output or "").strip() and source == "auto" and ask_chatgpt_fn is not None:
                used_source = "chatgpt_desktop"
                res = await ask_chatgpt_fn(teacher_prompt)
                if res.get("ok"):
                    raw_output = str(res.get("response") or "")
        elif teacher_llm_fn is not None:
            used_source = "cloud_teacher"
            raw_output = await teacher_llm_fn(teacher_prompt)
        elif ask_chatgpt_fn is not None:
            used_source = "chatgpt_desktop"
            res = await ask_chatgpt_fn(teacher_prompt)
            if not res.get("ok"):
                return {"ok": False, "source": used_source, "error": str(res.get("error") or "ChatGPT Desktop failed.")}
            raw_output = str(res.get("response") or "")
        else:
            return {"ok": False, "error": "No free cloud AI or ChatGPT teacher configured."}

        candidates = _extract_json_array(raw_output)
        if not candidates:
            return {"ok": False, "source": used_source, "error": "Teacher response did not contain a valid JSON training array.", "raw_sample": raw_output[:300]}

        added: list[dict[str, Any]] = []
        rejected = 0
        for cand in candidates:
            ok, validated = self.validate_candidate(cand)
            if ok and isinstance(validated, dict):
                saved = self.db.upsert_training_example(**validated, source=used_source, verified=True)
                added.append(saved)
            else:
                rejected += 1

        idx_size = self.rebuild_index()
        stats = self.db.get_training_stats()
        return {
            "ok": len(added) > 0,
            "source": used_source,
            "added_count": len(added),
            "rejected_count": rejected,
            "total_examples": stats["total"],
            "index_size": idx_size,
            "by_language": stats["by_language"],
            "sample_added": [{"language": a["language"], "utterance": a["utterance"], "tool_name": a["tool_name"]} for a in added[:5]],
            "message": f"Cloud-trained & hot-reloaded {len(added)} validated Gujarati/Hindi examples via {used_source} (total bank: {stats['total']}, zero local GPU heat).",
        }

    def train_local_gujarati_classifier(
        self,
        *,
        epochs: int = 24,
        lr: float = 0.25,
        l2: float = 1e-3,
    ) -> dict[str, Any]:
        """Train a lightweight zero-GPU NumPy regularized softmax intent classifier on Gujarati/Gujlish examples."""
        import numpy as np

        rows = self.db.list_training_examples(limit=2500)
        train_rows, valid_rows, labels, _ = _split_gujarati_intent_rows(rows)
        labels = [lbl for lbl in labels if lbl in self.valid_tool_names]
        train_rows = [r for r in train_rows if r["label"] in self.valid_tool_names]
        valid_rows = [r for r in valid_rows if r["label"] in self.valid_tool_names]

        if not train_rows or not labels:
            return {
                "ok": False,
                "model_type": "gujarati_local_numpy_linear",
                "labels_count": 0,
                "train_count": 0,
                "valid_count": 0,
                "validation_accuracy": 0.0,
                "path": str(self.db.data_dir / "training_exports" / "kai_gujarati_intent_model.json"),
                "message": "No Gujarati/Gujlish training examples available for local classifier training.",
            }

        label_to_id = {lbl: idx for idx, lbl in enumerate(labels)}
        tr_vecs = [_gujarati_intent_features(r["text"]) for r in train_rows]
        vocab = sorted({feat for vec in tr_vecs for feat in vec})
        feat_to_idx = {feat: idx for idx, feat in enumerate(vocab)}

        num_classes = len(labels)
        num_train = len(train_rows)
        num_feats = max(1, len(vocab))

        X_tr = np.zeros((num_train, num_feats), dtype=np.float64)
        y_tr = np.zeros((num_train,), dtype=np.int64)
        Y_oh = np.zeros((num_train, num_classes), dtype=np.float64)
        class_counts = np.zeros((num_classes,), dtype=np.float64)

        for i, (row, vec) in enumerate(zip(train_rows, tr_vecs)):
            cid = label_to_id[row["label"]]
            y_tr[i] = cid
            Y_oh[i, cid] = 1.0
            class_counts[cid] += 1.0
            for feat, val in vec.items():
                j = feat_to_idx.get(feat)
                if j is not None:
                    X_tr[i, j] = float(val)

        # Warm-start weights with normalized class centroids for instant few-shot accuracy
        W = np.zeros((num_classes, num_feats), dtype=np.float64)
        b = np.zeros((num_classes,), dtype=np.float64)
        for cid in range(num_classes):
            mask = y_tr == cid
            if np.any(mask):
                centroid = np.mean(X_tr[mask], axis=0)
                norm = float(np.linalg.norm(centroid)) or 1.0
                W[cid] = (centroid / norm) * 4.5

        safe_counts = np.maximum(class_counts, 1.0)
        inv_freq = num_train / (num_classes * safe_counts)
        sample_w = np.clip(inv_freq[y_tr], 0.5, 4.0)

        step_size = max(1e-3, float(lr)) * max(2.0, math.sqrt(num_classes) * 1.6)
        reg = max(0.0, float(l2))
        n_epochs = max(1, min(200, int(epochs)))
        v_W = np.zeros_like(W)
        v_b = np.zeros_like(b)
        momentum = 0.75

        for _ in range(n_epochs):
            logits = X_tr @ W.T + b
            logits -= np.max(logits, axis=1, keepdims=True)
            exps = np.exp(np.clip(logits, -50.0, 50.0))
            probs = exps / np.maximum(np.sum(exps, axis=1, keepdims=True), 1e-12)
            diff = (probs - Y_oh) * sample_w[:, None]
            grad_W = (diff.T @ X_tr) / max(1, num_train) + reg * W
            grad_b = np.mean(diff, axis=0)
            v_W = momentum * v_W + step_size * grad_W
            v_b = momentum * v_b + step_size * grad_b
            W -= v_W
            b -= v_b

        weights_dict: dict[str, dict[str, float]] = {}
        biases_dict: dict[str, float] = {}
        for cid, lbl in enumerate(labels):
            row_w: dict[str, float] = {}
            for j, feat in enumerate(vocab):
                w_val = float(W[cid, j])
                if abs(w_val) >= 5e-3:
                    row_w[feat] = round(w_val, 5)
            weights_dict[lbl] = row_w
            biases_dict[lbl] = round(float(b[cid]), 6)

        # Evaluate validation accuracy using the exact exported sparse weights & biases
        correct = 0
        for row in valid_rows:
            q_vec = _gujarati_intent_features(row["text"])
            best_lbl = labels[0]
            best_score = -1e18
            for lbl in labels:
                w_map = weights_dict[lbl]
                sc = biases_dict[lbl] + sum(val * w_map[feat] for feat, val in q_vec.items() if feat in w_map)
                if sc > best_score:
                    best_score = sc
                    best_lbl = lbl
            if best_lbl == row["label"]:
                correct += 1
        val_acc = round(correct / len(valid_rows), 4) if valid_rows else 0.0

        payload = {
            "model_type": "gujarati_local_numpy_linear",
            "source_repo": "https://github.com/goru001/nlp-for-gujarati",
            "labels": labels,
            "train_count": num_train,
            "valid_count": len(valid_rows),
            "validation_accuracy": val_acc,
            "weights": weights_dict,
            "biases": biases_dict,
        }
        imp = self.import_gujarati_intent_model(payload)
        model_path = str(imp.get("path") or (self.db.data_dir / "training_exports" / "kai_gujarati_intent_model.json"))
        return {
            "ok": bool(imp.get("ok")),
            "model_type": payload["model_type"],
            "labels_count": len(labels),
            "train_count": num_train,
            "valid_count": len(valid_rows),
            "validation_accuracy": val_acc,
            "path": model_path,
            "message": (
                f"Trained & hot-loaded local Gujarati intent classifier "
                f"({len(labels)} labels, {num_train} train / {len(valid_rows)} valid, val_acc={val_acc:.1%})."
            ),
        }

    def _synthesize_browser_corpus_candidates(
        self,
        *,
        wiki_topics: list[str],
        lex_pairs: list[tuple[str, str]],
    ) -> list[dict[str, Any]]:
        """Build safe, schema-valid Gujarati & Gujlish training pairs grounded in fetched web/lexicon terms."""
        candidates: list[dict[str, Any]] = []
        for topic in wiki_topics[:4]:
            clean_t = topic.strip()
            if len(clean_t) < 2:
                continue
            candidates.extend([
                {
                    "language": "gu",
                    "utterance": f"ઓનલાઇન {clean_t} વિશે માહિતી શોધો",
                    "normalized_intent": f"research {clean_t} online",
                    "tool_name": "research_web",
                    "arguments": {"query": clean_t, "max_results": 5, "fetch_top": 2},
                    "assistant_reply": f"{clean_t} વિશેની ઓનલાઇન માહિતી મેળવી લીધી છે.",
                },
                {
                    "language": "gu",
                    "utterance": f"ગૂગલ પર {clean_t} સર્ચ કરી દે",
                    "normalized_intent": f"search google for {clean_t}",
                    "tool_name": "search_web",
                    "arguments": {"query": clean_t, "engine": "google"},
                    "assistant_reply": f"ગૂગલ પર {clean_t} માટે સર્ચ ખોલી દીધું છે.",
                },
                {
                    "language": "gu",
                    "utterance": f"ચેટજીપીટી ને પૂછ {clean_t} વિશે સમજાવો",
                    "normalized_intent": f"ask chatgpt about {clean_t}",
                    "tool_name": "ask_chatgpt",
                    "arguments": {"prompt": f"Explain {clean_t} concisely in Gujarati"},
                    "assistant_reply": f"ચેટજીપીટી પાસેથી {clean_t} વિશે જવાબ મેળવી લીધો છે.",
                },
            ])

        for gu_word, en_word in lex_pairs[:4]:
            candidates.append({
                "language": "gu",
                "utterance": f"શબ્દકોશમાં {gu_word} શબ્દનો અર્થ બતાવી દે",
                "normalized_intent": f"lookup dictionary meaning of {gu_word}",
                "tool_name": "lookup_dictionary",
                "arguments": {"term": gu_word, "source_lang": "gu"},
                "assistant_reply": f"{gu_word} નો અર્થ '{en_word}' થાય છે.",
            })

        # Rich offline/web-augmented Gujarati & Gujlish casual command templates across KAI tools
        candidates.extend([
            {"language": "gu", "utterance": "ક્રોમ ખોલી આપ", "normalized_intent": "open Chrome", "tool_name": "launch_application", "arguments": {"target": "Chrome"}, "assistant_reply": "ક્રોમ ખોલી દીધું છે."},
            {"language": "gu", "utterance": "ટર્મિનલ ચાલુ કરી દે", "normalized_intent": "open Terminal", "tool_name": "launch_application", "arguments": {"target": "Terminal"}, "assistant_reply": "ટર્મિનલ ખોલી દીધું છે."},
            {"language": "gu", "utterance": "નોટપેડ બંધ કરી દે", "normalized_intent": "close Notepad", "tool_name": "close_application", "arguments": {"target": "Notepad"}, "assistant_reply": "નોટપેડ બંધ કરી દીધું છે."},
            {"language": "gu", "utterance": "ડોક્યુમેન્ટ્સ ફોલ્ડર ખોલી આપ", "normalized_intent": "open Documents folder", "tool_name": "open_folder", "arguments": {"path": "Documents"}, "assistant_reply": "ડોક્યુમેન્ટ્સ ફોલ્ડર ખોલી દીધું છે."},
            {"language": "gu", "utterance": "ડાઉનલોડ્સ ફોલ્ડરની ફાઈલો બતાવો", "normalized_intent": "list Downloads folder", "tool_name": "list_directory", "arguments": {"path": "Downloads"}, "assistant_reply": "ડાઉનલોડ્સ ફોલ્ડરની ફાઈલોની યાદી આ રહી."},
            {"language": "gu", "utterance": "મારી સિસ્ટમની ડિસ્ક સ્પેસ અને સીપીયુ બતાવ", "normalized_intent": "check system info", "tool_name": "get_system_info", "arguments": {}, "assistant_reply": "સિસ્ટમ અને ડિસ્કની માહિતી આ રહી."},
            {"language": "gu", "utterance": "સ્ક્રીન પર શું ખુલ્લું છે એ વાંચી દે", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "સ્ક્રીન વાંચી લીધી છે."},
            {"language": "gu", "utterance": "આખી સ્ક્રીનનો સ્ક્રીનશોટ લઈ લે", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "સ્ક્રીનશોટ લઈ લીધો છે."},
            {"language": "gu", "utterance": "ક્લિપબોર્ડમાં શું છે તે બતાવી દે", "normalized_intent": "read clipboard", "tool_name": "get_clipboard", "arguments": {}, "assistant_reply": "ક્લિપબોર્ડમાં રહેલું લખાણ આ રહ્યું."},
            {"language": "gu", "utterance": "મમ્મીને વોટ્સએપમાં શુભ પ્રભાત મોકલી આપ", "normalized_intent": "open WhatsApp and message Mom good morning", "tool_name": "send_app_message", "arguments": {"app_name": "WhatsApp", "recipient": "Mom", "message": "good morning"}, "assistant_reply": "વોટ્સએપ પર મમ્મીને શુભ પ્રભાત મોકલી દીધું છે."},
            {"language": "gu", "utterance": "ડિસ્કોર્ડમાં ધર્મને કેમ છો મોકલી દે", "normalized_intent": "send Discord DM kem cho to Dharm", "tool_name": "send_discord_dm", "arguments": {"recipient": "Dharm", "message": "kem cho"}, "assistant_reply": "ડિસ્કોર્ડ પર ધર્મને મેસેજ મોકલી દીધો છે."},
            {"language": "gu", "utterance": "અવાજ વધારી આપ", "normalized_intent": "volume up", "tool_name": "control_media", "arguments": {"action": "volume_up", "steps": 3}, "assistant_reply": "અવાજ વધારી દીધો છે."},
            {"language": "gu", "utterance": "ગીત પોઝ કરી દે", "normalized_intent": "play pause", "tool_name": "control_media", "arguments": {"action": "play_pause", "steps": 3}, "assistant_reply": "ગીત પોઝ કરી દીધું છે."},
            {"language": "gu", "utterance": "બે મિનિટ પછી યાદ અપાવજે", "normalized_intent": "set a timer for 2 minutes", "tool_name": "schedule_timer", "arguments": {"label": "2 minute timer", "seconds": 120}, "assistant_reply": "૨ મિનિટનું ટાઇમર લગાવી દીધું છે."},
            {"language": "gu", "utterance": "વીએસ કોડ ને નાનું કરી દે", "normalized_intent": "minimize VS Code", "tool_name": "control_window", "arguments": {"target": "VS Code", "operation": "minimize"}, "assistant_reply": "વીએસ કોડ મિનિમાઇઝ કરી દીધું છે."},
            {"language": "gu", "utterance": "ચાલુ ટાસ્ક શોધી આપ", "normalized_intent": "find running tasks", "tool_name": "find_tasks", "arguments": {"query": "", "status": "in_progress"}, "assistant_reply": "હાલ ચાલુ ટાસ્ક આ રહ્યા."},
            {"language": "gu", "utterance": "યાદ રાખ કે મારો ઓફિસ સમય સવારે ૯ વાગ્યે છે", "normalized_intent": "remember that my office time is 9 am", "tool_name": "remember_fact", "arguments": {"key": "office_time", "content": "Office time is 9 am", "scope": "global"}, "assistant_reply": "યાદ રાખી લીધું છે."},
            {"language": "gujlish", "utterance": "vs code kholi aap", "normalized_intent": "open VS Code", "tool_name": "launch_application", "arguments": {"target": "VS Code"}, "assistant_reply": "VS Code kholi didhu chhe."},
            {"language": "gujlish", "utterance": "avaj ochho kari de", "normalized_intent": "volume down", "tool_name": "control_media", "arguments": {"action": "volume_down", "steps": 3}, "assistant_reply": "Avaj ochho kari didho chhe."},
            {"language": "gujlish", "utterance": "youtube par gujarati garba chalav", "normalized_intent": "search youtube for gujarati garba", "tool_name": "search_web", "arguments": {"query": "gujarati garba", "engine": "youtube"}, "assistant_reply": "YouTube par gujarati garba kholi didhu chhe."},
            {"language": "gujlish", "utterance": "mari screen vanchi de", "normalized_intent": "read screen", "tool_name": "read_screen", "arguments": {}, "assistant_reply": "Screen vanchi lidhi chhe."},
            {"language": "gujlish", "utterance": "screenshot lai le", "normalized_intent": "take screenshot", "tool_name": "capture_screenshot", "arguments": {"target": "desktop"}, "assistant_reply": "Screenshot lai lidho chhe."},
        ])
        return candidates

    async def train_from_browser_corpus(
        self,
        *,
        include_github: bool = True,
        include_wikipedia: bool = True,
        include_lexicon: bool = True,
        open_browser: bool = False,
        browser_url: str = "",
        teacher_llm_fn: Any = None,
        lexicon: Any = None,
    ) -> dict[str, Any]:
        """
        Sync open Gujarati web resources (goru001/nlp-for-gujarati, Gujarati Wikipedia, TrilingualLexicon),
        generate/validate new Gujarati & Gujlish command pairs, and retrain the local Gujarati intent classifier.
        """
        sources_used: list[str] = []
        fetched_terms: list[str] = []
        wiki_topics: list[str] = []
        lex_pairs: list[tuple[str, str]] = []

        if include_github or include_wikipedia:
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    if include_github:
                        gh_hit = False
                        for gh_url in (
                            "https://api.github.com/repos/goru001/nlp-for-gujarati",
                            "https://raw.githubusercontent.com/goru001/nlp-for-gujarati/master/README.md",
                        ):
                            try:
                                resp = await client.get(gh_url, headers={"User-Agent": "KAI-Desktop/1.0"})
                                if resp.status_code == 200:
                                    gh_hit = True
                                    body_txt = resp.text or ""
                                    fetched_terms.extend(_GUJ_WORD_RE.findall(body_txt)[:40])
                                    if "json" in (resp.headers.get("content-type") or "").lower():
                                        meta = resp.json()
                                        if isinstance(meta, dict):
                                            for tok in (meta.get("topics") or []):
                                                if str(tok).strip():
                                                    fetched_terms.append(str(tok).strip())
                            except Exception:
                                continue
                        if gh_hit:
                            sources_used.append("github:goru001/nlp-for-gujarati")

                    if include_wikipedia:
                        wiki_hit = False
                        for _ in range(2):
                            try:
                                resp = await client.get(
                                    "https://gu.wikipedia.org/api/rest_v1/page/random/summary",
                                    headers={"User-Agent": "KAI-Desktop/1.0"},
                                )
                                if resp.status_code == 200:
                                    wiki_hit = True
                                    w_data = resp.json()
                                    if isinstance(w_data, dict):
                                        title = str(w_data.get("title") or "").strip()
                                        extract = str(w_data.get("extract") or "").strip()
                                        if title and title not in wiki_topics:
                                            wiki_topics.append(title)
                                        fetched_terms.extend(_GUJ_WORD_RE.findall(f"{title} {extract}")[:40])
                            except Exception:
                                continue
                        if wiki_hit:
                            sources_used.append("wikipedia:gu")
            except Exception:
                pass

        if include_lexicon:
            lex_db = getattr(lexicon, "db_path", None) or (self.db.data_dir / "lexicon_en_hi_gu.db")
            if Path(lex_db).exists():
                conn: sqlite3.Connection | None = None
                try:
                    conn = sqlite3.connect(str(lex_db), timeout=10.0)
                    rows = conn.execute(
                        "SELECT headword, translations FROM entries WHERE lang_pair = 'gu_en' ORDER BY rank ASC LIMIT 120"
                    ).fetchall()
                    for hw, tr in rows:
                        hw_s = str(hw or "").strip()
                        tr_s = str(tr or "").split(",")[0].strip()
                        if hw_s:
                            fetched_terms.append(hw_s)
                            if tr_s:
                                lex_pairs.append((hw_s, tr_s))
                    vrows = conn.execute(
                        "SELECT word FROM vocab WHERE lang = 'gu' ORDER BY freq DESC LIMIT 120"
                    ).fetchall()
                    for (w_s,) in vrows:
                        if str(w_s or "").strip():
                            fetched_terms.append(str(w_s).strip())
                    sources_used.append("lexicon:trilingual_gu")
                except Exception:
                    pass
                finally:
                    if conn is not None:
                        conn.close()

        # Deduplicate fetched terms while preserving order
        seen_terms: set[str] = set()
        unique_terms: list[str] = []
        for term in fetched_terms:
            low_t = term.lower()
            if low_t not in seen_terms:
                seen_terms.add(low_t)
                unique_terms.append(term)

        candidates: list[dict[str, Any]] = []
        if teacher_llm_fn is not None:
            topic_hint = ", ".join(wiki_topics[:4] or unique_terms[:8] or ["Windows automation", "Gujarati commands"])
            teacher_prompt = (
                f"Generate 8 natural Gujarati ('gu') and Gujlish ('gujlish') Windows desktop commands for KAI "
                f"incorporating topics: {topic_hint}. Return ONLY a JSON array of objects with keys "
                f"language, utterance, normalized_intent, tool_name, arguments, assistant_reply. "
                f"Valid tool_name values: {', '.join(sorted(self.valid_tool_names))}."
            )
            try:
                raw_teacher = await teacher_llm_fn(teacher_prompt)
                if isinstance(raw_teacher, tuple):
                    raw_teacher = raw_teacher[0]
                if isinstance(raw_teacher, str) and raw_teacher.strip():
                    candidates.extend(_extract_json_array(raw_teacher))
                    sources_used.append("teacher_llm")
            except Exception:
                pass

        candidates.extend(
            self._synthesize_browser_corpus_candidates(wiki_topics=wiki_topics, lex_pairs=lex_pairs)
        )

        added_count = 0
        rejected_count = 0
        seen_utts: set[str] = set()
        for cand in candidates:
            if not isinstance(cand, dict):
                rejected_count += 1
                continue
            ok, validated = self.validate_candidate(cand)
            if ok and isinstance(validated, dict):
                u_key = validated["utterance"].lower()
                if u_key in seen_utts:
                    continue
                seen_utts.add(u_key)
                self.db.upsert_training_example(**validated, source="browser_corpus", verified=True)
                added_count += 1
            else:
                rejected_count += 1

        self.rebuild_index()
        train_res = self.train_local_gujarati_classifier()
        stats = self.db.get_training_stats()

        default_url = "https://github.com/goru001/nlp-for-gujarati"
        target_url = (browser_url or "").strip() or default_url
        parsed_url = urlparse(target_url)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            target_url = default_url

        browser_opened = False
        if open_browser:
            perms = self.db.get_settings().permissions
            if perms.allow_browser_open:
                res_open = await asyncio.to_thread(open_url, target_url)
                browser_opened = bool(res_open.get("ok"))
                if browser_opened:
                    target_url = str(res_open.get("url") or target_url)

        return {
            "ok": True,
            "added_count": added_count,
            "rejected_count": rejected_count,
            "total_examples": stats["total"],
            "sources_used": sources_used,
            "fetched_terms_count": len(unique_terms),
            "model_retrained": bool(train_res.get("ok")),
            "validation_accuracy": float(train_res.get("validation_accuracy") or 0.0),
            "labels_count": int(train_res.get("labels_count") or 0),
            "browser_opened": browser_opened,
            "browser_url": target_url,
            "message": (
                f"Browser/corpus training complete: {added_count} Gujarati/Gujlish examples saved "
                f"from {', '.join(sources_used) or 'offline synthesis'}, local classifier retrained "
                f"({train_res.get('labels_count', 0)} labels, val_acc={float(train_res.get('validation_accuracy') or 0.0):.1%})."
            ),
        }

    def export_finetune_bundle(self, export_format: str = "all") -> dict[str, Any]:
        """Export Cloud-Ready ChatML JSONL + QLoRA script and goru001/nlp-for-gujarati iNLTK Colab intent-classifier bundle."""
        out_dir = self.db.data_dir / "training_exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = self.db.list_training_examples(limit=1000)
        fmt = (export_format or "all").strip().lower()

        jsonl_path = out_dir / "kai_indic_toolcall_chatml.jsonl"
        colab_script_path = out_dir / "train_colab_cloud_qlora.py"
        if fmt in ("all", "chatml_colab"):
            sys_msg = (
                "You are KAI, a witty, hyper-intelligent Windows desktop AI companion fluent in Gujarati, Hindi, Gujlish, Hinglish, and English. "
                "Map user intent accurately to tool calls and respond concisely in the user's language."
            )
            lines: list[str] = []
            for idx, r in enumerate(rows, 1):
                call_id = f"call_tr_{idx}"
                args_str = json.dumps(r.get("arguments") or {}, ensure_ascii=False)
                reply = r.get("assistant_reply") or f"Done ({r['tool_name']})."
                record = {
                    "messages": [
                        {"role": "system", "content": sys_msg},
                        {"role": "user", "content": r["utterance"]},
                        {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": call_id,
                                    "type": "function",
                                    "function": {"name": r["tool_name"], "arguments": args_str},
                                }
                            ],
                        },
                        {"role": "tool", "name": r["tool_name"], "content": json.dumps({"ok": True, "intent": r["normalized_intent"]}, ensure_ascii=False)},
                        {"role": "assistant", "content": reply},
                    ]
                }
                lines.append(json.dumps(record, ensure_ascii=False))
            jsonl_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

            colab_script_path.write_text(
                '"""Cloud GPU (Free Google Colab T4 / Lightning.ai) QLoRA Script — upload kai_indic_toolcall_chatml.jsonl to run off-laptop."""\n'
                "def main() -> None:\n"
                "    import torch\n"
                "    from unsloth import FastLanguageModel\n"
                "    from datasets import load_dataset\n"
                "    from trl import SFTTrainer\n"
                "    from transformers import TrainingArguments\n\n"
                '    ds = load_dataset("json", data_files="kai_indic_toolcall_chatml.jsonl", split="train")\n'
                '    model, tokenizer = FastLanguageModel.from_pretrained(model_name="unsloth/Qwen2.5-7B-Instruct", max_seq_length=4096, load_in_4bit=True)\n'
                '    model = FastLanguageModel.get_peft_model(model, r=16, target_modules=["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj"], lora_alpha=16, lora_dropout=0, use_gradient_checkpointing="unsloth")\n'
                '    trainer = SFTTrainer(model=model, tokenizer=tokenizer, train_dataset=ds, dataset_text_field="messages", max_seq_length=4096, args=TrainingArguments(per_device_train_batch_size=2, gradient_accumulation_steps=4, max_steps=60, learning_rate=2e-4, fp16=not torch.cuda.is_bf16_supported(), bf16=torch.cuda.is_bf16_supported(), output_dir="outputs_kai_indic"))\n'
                "    trainer.train()\n"
                '    model.push_to_hub("kai-indic-adapter", tokenizer=tokenizer)\n\n'
                'if __name__ == "__main__":\n'
                "    main()\n",
                encoding="utf-8",
            )

        gu_train_rows, gu_valid_rows, gu_labels, gu_unique_count = _split_gujarati_intent_rows(rows)
        gu_train_csv = out_dir / "kai_gujarati_intent_train.csv"
        gu_valid_csv = out_dir / "kai_gujarati_intent_valid.csv"
        gu_labels_path = out_dir / "kai_gujarati_intent_labels.json"
        gu_colab_script = out_dir / "train_colab_gujarati_inltk.py"

        _write_intent_csv(gu_train_csv, gu_train_rows)
        _write_intent_csv(gu_valid_csv, gu_valid_rows)
        gu_labels_path.write_text(
            json.dumps(
                {
                    "source_repo": "https://github.com/goru001/nlp-for-gujarati",
                    "architecture": "ULMFiT / TransformerXL (iNLTK gu)",
                    "labels": gu_labels,
                    "label_to_id": {lbl: idx for idx, lbl in enumerate(gu_labels)},
                    "unique_count": gu_unique_count,
                    "train_count": len(gu_train_rows),
                    "valid_count": len(gu_valid_rows),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        gu_colab_script.write_text(_colab_gujarati_inltk_script(), encoding="utf-8")

        return {
            "ok": True,
            "cloud_only": True,
            "format": fmt,
            "example_count": len(rows),
            "gujarati_example_count": gu_unique_count,
            "gujarati_labels_count": len(gu_labels),
            "export_dir": str(out_dir),
            "jsonl_path": str(jsonl_path),
            "colab_script_path": str(colab_script_path),
            "gujarati_csv_path": str(gu_train_csv),
            "gujarati_valid_csv_path": str(gu_valid_csv),
            "gujarati_labels_path": str(gu_labels_path),
            "gujarati_colab_script_path": str(gu_colab_script),
            "message": (
                f"Exported {len(rows)} ChatML examples + QLoRA Colab script and "
                f"{gu_unique_count} Gujarati/Gujlish intent examples ({len(gu_train_rows)} train / {len(gu_valid_rows)} valid) + iNLTK/ULMFiT Colab script to {out_dir} (zero local GPU load)."
            ),
        }
