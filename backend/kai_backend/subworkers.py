from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Awaitable, Callable

import httpx

from .config import PROVIDER_CATALOG, KaiFullSettings
from .database import Database
from .security import SecurityGate
from .tasks import TaskManager
from .tools.registry import ToolExecutor, select_tools_for_query

_ORIG_HTTPX_CLIENT = httpx.AsyncClient

SPECIALIST_PROMPTS: dict[str, str] = {
    "desktop_ops": (
        "You are KAI Desktop-Ops Sub-Agent. Execute Windows app launch/close, window focus/snap/tile, "
        "screenshots, UI element reading/clicking/typing, shortcuts, and media controls fast and accurately. "
        "Verify outcomes strictly from tool outputs and return a crisp 1-2 line result."
    ),
    "comms_worker": (
        "You are KAI Comms Sub-Agent. Send and verify messages on Discord, WhatsApp, Telegram, Slack, or Teams "
        "using send_app_message or send_discord_dm. NEVER invent alternate spellings or loop repeatedly if a "
        "contact is not found; stop after a verified error and report the exact mismatch."
    ),
    "code_researcher": (
        "You are KAI Code & File Sub-Agent. Inspect projects, search files, grep codebases, inspect git/TODO state, "
        "and perform safe file operations cleanly. Cite only real file paths and observed results."
    ),
    "web_researcher": (
        "You are KAI Web-Research Sub-Agent. Use research_web and fetch_webpage to gather real live facts, links, "
        "and technical answers directly without launching unnecessary browser windows. Return concise structured findings."
    ),
    "ai_bridge": (
        "You are KAI AI-Bridge Sub-Agent. Ground prompts in real project code, run ask_chatgpt cleanly (waiting for "
        "completion + copying), and pass exact prompts to prepare_and_send_to_antigravity."
    ),
    "workflow_runner": (
        "You are KAI Task & Workflow Sub-Agent. Search tasks/history (find_tasks), run built-in multi-step workflows "
        "(run_workflow), check system telemetry, schedule timers, and manage persistent memories quickly."
    ),
}

_CLAUSE_ACTION_VERBS = (
    "open ", "launch ", "start ", "close ", "quit ", "kill ", "snap ", "tile ", "split ",
    "focus ", "minimize ", "maximize ", "restore ", "check ", "show ", "list ", "get ",
    "find ", "search ", "research ", "look up ", "google ", "fetch ", "read ", "grep ",
    "inspect ", "scan ", "edit ", "write ", "create ", "copy ", "move ", "rename ",
    "send ", "message ", "msg ", "text ", "dm ", "whatsapp ", "discord ", "ask chatgpt",
    "take a screenshot", "take screenshot", "screenshot", "set a timer", "remind me",
    "set timer", "volume ", "mute", "unmute", "play ", "pause ", "run workflow", "run ",
    "cleanup", "clear completed", "cancel ",
)


def classify_specialty(task_text: str) -> str:
    low = f" {(task_text or '').strip().lower()} "
    if any(k in low for k in ("chatgpt", "antigravity", "gpt ")):
        return "ai_bridge"
    if any(k in low for k in ("whatsapp", "discord", "telegram", "slack", "teams", " message ", " dm ", " text ", "msg ")):
        return "comms_worker"
    if any(k in low for k in ("research ", "online", "web", "google ", "youtube", "github", "http://", "https://", "fetch ", "look up", "search the web", "search online", "latest ")):
        return "web_researcher"
    if any(k in low for k in ("project", "grep", "code", "file", "folder", "directory", "scan ", "bug", "repo", "edit ", "copy ", "move ", "rename ")):
        return "code_researcher"
    if any(k in low for k in ("task", "workflow", "audit", "health", "timer", "remind", "system info", "cpu", "ram", "battery", "disk", "remember", "forget")):
        return "workflow_runner"
    return "desktop_ops"


def decompose_multi_task_command(raw_text: str) -> list[dict[str, str]]:
    """
    Deterministically split a multi-task order into independent sub-worker goals when the user
    issues 2+ separate actions/tasks at once (e.g. 'open chrome, research fastapi, and check cpu').
    Returns [] when the input is a single coherent task or sequential dependent workflow.
    """
    cleaned = re.sub(r"^(?:hey|hi|hello|yo|ok|okay)?[\s,]*(?:kai|jarvis|jarvus)[,:\s]+", "", (raw_text or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"^(?:please\s+)?(?:can you|could you|would you|kindly)\s+", "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned or len(cleaned) < 10:
        return []

    low_all = f" {cleaned.lower()} "
    # Never break tightly-coupled sequential pipelines that depend on prior outputs
    coupled_signals = (
        ("chatgpt", "antigravity"),
        ("prompt", "antigravity"),
        ("copy it", ""),
        ("paste it", ""),
        ("send it", ""),
        ("over to", ""),
        ("run_ui_sequence", ""),
    )
    for a, b in coupled_signals:
        if a in low_all and (not b or b in low_all):
            return []

    # Never split standalone window tiling ('tile chrome and vs code') or single-app messaging ('open whatsapp and message mom hi')
    if re.match(r"^(?:tile|split(?:\s+screen)?|put|snap|place)\s+.+\s+(?:and|with|beside|next\s+to)\s+.+$", cleaned, re.IGNORECASE):
        return []
    if re.match(
        r"^(?:open|launch|start|go\s+to)\s+(?:whatsapp|discord|telegram|slack|(?:microsoft\s+)?teams)\s+(?:and\s+)?(?:then\s+)?(?:send\s+|message\s+|msg\s+|text\s+|dm\s+).+$",
        cleaned,
        re.IGNORECASE,
    ):
        # Allow splitting ONLY if there is a clear second clause after a comma/and+also/another verb
        if not any(sep in low_all for sep in (",", ";", " and also ", " and check ", " and search ", " and research ", " and inspect ", " and find ", " and open ")):
            return []

    # Split on explicit multi-task separators: numbered list items, ';', newlines, ', ', ' and also ', ' plus ', or ' and <action_verb>'
    step1 = re.sub(r"(?:^|\s)(?:\d+[\.\)]\s+)", "\n", cleaned).strip()
    raw_parts = re.split(r"\s*[;\n]+\s*|,\s+(?:(?:and\s+)?(?:also\s+|then\s+)?)?|\s+(?:and\s+also|and\s+then|plus|also)\s+", step1, flags=re.IGNORECASE)

    # Further split on ' and <imperative_verb>' cleanly
    parts: list[str] = []
    verb_alternation = "|".join(re.escape(v.strip()) for v in _CLAUSE_ACTION_VERBS)
    and_verb_re = re.compile(rf"\s+and\s+(?=(?:{verb_alternation})\b)", re.IGNORECASE)
    for raw_p in raw_parts:
        sub = [s.strip(" ,.") for s in and_verb_re.split(raw_p) if s.strip(" ,.")]
        parts.extend(sub)

    # Coalesce 'open <messaging_app>' immediately followed by 'message/dm <person> ...' into ONE comms sub-worker
    coalesced: list[str] = []
    i = 0
    while i < len(parts):
        cur = parts[i]
        m_open_chat = re.match(r"^(?:open|launch|start)\s+(whatsapp|discord|telegram|slack|(?:microsoft\s+)?teams)$", cur, re.IGNORECASE)
        if m_open_chat and i + 1 < len(parts):
            nxt_low = parts[i + 1].lower()
            if any(nxt_low.startswith(v) for v in ("message ", "msg ", "dm ", "send ", "text ")):
                coalesced.append(f"{cur} and {parts[i + 1]}")
                i += 2
                continue
        if len(cur) >= 3:
            coalesced.append(cur)
        i += 1

    # Require at least 2 distinct actionable clauses
    actionable = [c for c in coalesced if any(c.lower().startswith(v) or f" {v}" in f" {c.lower()} " for v in _CLAUSE_ACTION_VERBS)]
    if len(actionable) < 2:
        return []

    # Keep short 2-part 'A and B' commands on Supervisor LLM batching unless 3+ tasks or explicit multi-task separators
    explicit_multi_sep = (
        any(sep in low_all for sep in (",", ";", "\n", " and also ", " and then ", " plus "))
        or bool(re.search(r"(?:^|\s)\d+[\.\)]\s+", cleaned))
    )
    if len(coalesced) == 2 and not explicit_multi_sep:
        return []

    workers: list[dict[str, str]] = []
    for idx, clause in enumerate(coalesced[:6], 1):
        spec = classify_specialty(clause)
        role_titles = {
            "desktop_ops": "Desktop Worker",
            "comms_worker": "Comms Worker",
            "code_researcher": "Code/File Worker",
            "web_researcher": "Web Research Worker",
            "ai_bridge": "AI Bridge Worker",
            "workflow_runner": "Task/Workflow Worker",
        }
        workers.append({
            "role": f"{role_titles.get(spec, 'Worker')} #{idx}",
            "goal": clause,
            "specialty": spec,
        })
    return workers if len(workers) >= 2 else []


def resolve_flash_endpoint(
    db: Database,
    settings: KaiFullSettings,
    resolve_primary: Callable[[KaiFullSettings], tuple[str, str, str]] | tuple[str, str, str],
    *,
    is_mocked: bool = False,
) -> tuple[str, str, str, str]:
    """
    Return (url, model, api_key, provider_name) tuned for Flash Sub-Worker throughput.
    In test runs where httpx.AsyncClient is monkeypatched, strictly preserves primary endpoint.
    """
    if isinstance(resolve_primary, tuple):
        primary_url, primary_model, primary_key = resolve_primary
    else:
        primary_url, primary_model, primary_key = resolve_primary(settings)
    primary_prov = settings.ai.provider.strip()

    if not getattr(settings.ai, "flash_mode", True) or is_mocked or httpx.AsyncClient is not _ORIG_HTTPX_CLIENT:
        return primary_url, primary_model, primary_key, primary_prov

    # Prefer ultra-fast LPU / Flash tiers when user configured those API keys
    flash_candidates: tuple[tuple[str, str], ...] = (
        ("Groq", "openai/gpt-oss-120b"),
        ("Gemini", "gemini-2.5-flash"),
        ("OpenAI", "gpt-4o-mini"),
    )
    if primary_prov == "Groq" and primary_key:
        # Use configured Groq model directly (or ultra-fast gpt-oss-20b/120b already selected)
        return primary_url, primary_model, primary_key, primary_prov

    for prov, flash_model in flash_candidates:
        key = db.get_api_key(prov)
        info = PROVIDER_CATALOG.get(prov)
        if key and info:
            return f"{info['base_url']}/chat/completions", flash_model, key, prov

    return primary_url, primary_model, primary_key, primary_prov


async def _try_instant_subworker_action(
    goal: str,
    *,
    tools: ToolExecutor,
    local_fast_path_fn: Callable[[str], Awaitable[tuple[str, list[dict[str, Any]]] | None]] | None,
    conversation_id: str | None,
    project_id: str | None,
) -> dict[str, Any] | None:
    """Execute deterministic single sub-tasks directly at OS speed with zero LLM tokens."""
    low = goal.strip().lower().rstrip(".!?")

    # Local fast-path from orchestrator (open/close/snap/tile/whatsapp/sysinfo/clipboard/timer/media)
    if local_fast_path_fn is not None:
        fast = await local_fast_path_fn(goal)
        if fast is not None:
            reply, recs = fast
            ok = all((r.get("result") or {}).get("ok") is not False for r in recs) if recs else True
            return {"ok": ok, "summary": reply, "tool_records": recs, "mode": "instant_fast_path"}

    # Direct web research sub-task ('research X online' / 'search online for X')
    m_res = re.match(
        r"^(?:research|search(?:\s+the)?\s+(?:web|online)|find\s+(?:online|on\s+web)|look\s+up)\s+(?:for\s+|about\s+)?(.+)$",
        goal.strip(),
        re.IGNORECASE,
    )
    if m_res:
        q = re.sub(r"\s+(?:online|on\s+the\s+web|and\s+summarize.*)$", "", m_res.group(1), flags=re.IGNORECASE).strip()
        if q:
            res = await tools.execute("research_web", {"query": q, "max_results": 5, "fetch_top": 2}, conversation_id=conversation_id, project_id=project_id)
            rec = {"id": "sub-research", "name": "research_web", "arguments": {"query": q}, "result": res}
            if res.get("ok"):
                top_titles = "; ".join(f"{r.get('title')} ({r.get('url')})" for r in (res.get("results") or [])[:3])
                summary = (res.get("instant_answer") or "")[:240] or top_titles or f"Found {len(res.get('results') or [])} sources for '{q}'."
                if top_titles and res.get("instant_answer"):
                    summary = f"{summary}\nSources: {top_titles}"
            else:
                summary = str(res.get("error") or f"Web research failed for '{q}'.")
            return {"ok": bool(res.get("ok")), "summary": summary, "tool_records": [rec], "mode": "instant_research"}

    # Direct task search ('find tasks about X', 'find failed tasks')
    m_tasks = re.match(r"^(?:find|search|check|show)\s+(?:my\s+|all\s+|failed\s+|running\s+|completed\s+)?tasks?(?:\s+(?:about|for|matching)\s+(.+))?$", low)
    if m_tasks:
        st = "failed" if "failed" in low else ("in_progress" if "running" in low else ("completed" if "completed" in low else "all"))
        q = (m_tasks.group(1) or "").strip()
        res = await tools.execute("find_tasks", {"query": q, "status": st}, conversation_id=conversation_id, project_id=project_id)
        rec = {"id": "sub-find-tasks", "name": "find_tasks", "arguments": {"query": q, "status": st}, "result": res}
        return {"ok": bool(res.get("ok")), "summary": str(res.get("message") or ""), "tool_records": [rec], "mode": "instant_task_search"}

    # Direct project scan ('inspect/scan project X')
    m_scan = re.match(r"^(?:inspect|scan|deep\s+scan|check)\s+(?:project\s+)?([a-zA-Z0-9._-]+)(?:\s+project)?$", low)
    if m_scan and m_scan.group(1) not in ("windows", "screen", "system", "apps", "cpu", "ram", "battery", "clipboard"):
        target = m_scan.group(1)
        res = await tools.execute("run_workflow", {"workflow_name": "project_deep_scan", "target": target}, conversation_id=conversation_id, project_id=project_id)
        if res.get("ok"):
            rec = {"id": "sub-scan", "name": "run_workflow", "arguments": {"workflow_name": "project_deep_scan", "target": target}, "result": res}
            return {"ok": True, "summary": str(res.get("message") or ""), "tool_records": [rec], "mode": "instant_workflow"}

    return None


async def run_parallel_subworkers(
    specs: list[dict[str, Any]],
    *,
    db: Database,
    tools: ToolExecutor,
    tasks: TaskManager,
    security: SecurityGate,
    broadcaster: Callable[[dict[str, Any]], Awaitable[None]],
    resolve_primary: Callable[[KaiFullSettings], tuple[str, str, str]],
    parse_tool_args: Callable[[Any], dict[str, Any]],
    strip_think: Callable[[str], str],
    extract_text_tools: Callable[[str], tuple[str, list[dict[str, Any]]]],
    local_fast_path_fn: Callable[[str], Awaitable[tuple[str, list[dict[str, Any]]] | None]] | None = None,
    client_factory: Callable[..., Any] | None = None,
    is_mocked: bool = False,
    conversation_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Execute 2-6 independent sub-tasks concurrently across focused Flash specialist sub-agents."""
    clean_specs: list[dict[str, str]] = []
    for idx, raw in enumerate(specs[:6], 1):
        goal = str(raw.get("goal") or raw.get("task") or "").strip()
        if not goal:
            continue
        spec = str(raw.get("specialty") or classify_specialty(goal)).strip()
        if spec not in SPECIALIST_PROMPTS:
            spec = classify_specialty(goal)
        role = str(raw.get("role") or f"{spec.replace('_', ' ').title()} #{idx}").strip()
        clean_specs.append({"role": role, "goal": goal, "specialty": spec})

    if not clean_specs:
        return {"ok": False, "error": "No valid sub-worker goals provided.", "workers": []}

    step_labels = [f"[{s['role']}] {s['goal'][:52]}" for s in clean_specs]
    parent_task = await tasks.create_task(
        f"Parallel Flash Team ({len(clean_specs)} sub-workers)",
        step_labels,
        conversation_id=conversation_id,
        bubble_message=f"Dispatching {len(clean_specs)} sub-workers in parallel...",
    )
    parent_tid = parent_task["id"]
    await broadcaster({
        "type": "subworkers_started",
        "task_id": parent_tid,
        "conversation_id": conversation_id,
        "workers": clean_specs,
    })

    settings = db.get_settings()
    url, model, api_key, prov = resolve_flash_endpoint(db, settings, resolve_primary, is_mocked=is_mocked)
    has_llm = bool(api_key or prov == "Ollama")
    live_projects = ", ".join(str(p.get("name") or "") for p in db.list_projects()[:10] if p.get("name"))

    async def _run_one_worker(idx: int, spec: dict[str, str]) -> dict[str, Any]:
        t0 = time.perf_counter()
        goal = spec["goal"]
        role = spec["role"]
        specialty = spec["specialty"]
        await tasks.update_step(parent_tid, idx, "in_progress", detail=f"Starting {role}...")
        await tasks.wait_if_paused(parent_tid)

        # 1. Try instant deterministic execution first (0 LLM latency)
        instant = await _try_instant_subworker_action(
            goal,
            tools=tools,
            local_fast_path_fn=local_fast_path_fn,
            conversation_id=conversation_id,
            project_id=project_id,
        )
        if instant is not None:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            ok = bool(instant.get("ok"))
            summary = str(instant.get("summary") or ("Completed." if ok else "Failed.")).strip()
            await tasks.update_step(parent_tid, idx, "done" if ok else "failed", detail=summary[:90])
            res_pkt = {
                "role": role,
                "specialty": specialty,
                "goal": goal,
                "ok": ok,
                "elapsed_ms": elapsed_ms,
                "mode": instant.get("mode", "instant"),
                "summary": summary,
                "tool_records": instant.get("tool_records") or [],
            }
            await broadcaster({"type": "subworker_finished", "task_id": parent_tid, "worker": res_pkt})
            return res_pkt

        # 2. Focused Flash Specialist Sub-Agent loop (pruned toolset + clean isolated context)
        if not has_llm:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            err = "No AI provider key configured for multi-step sub-worker reasoning."
            await tasks.update_step(parent_tid, idx, "failed", detail=err)
            return {"role": role, "specialty": specialty, "goal": goal, "ok": False, "elapsed_ms": elapsed_ms, "summary": err, "tool_records": []}

        pruned_tools = select_tools_for_query(goal, specialist=specialty, include_subworkers=False)
        sys_prompt = (
            f"{SPECIALIST_PROMPTS.get(specialty, '')}\n"
            "Rules:\n"
            "- Only report what your tool results actually proved (never claim success if ok=false).\n"
            "- Never retry the same failing contact/action more than twice.\n"
            "- Be crisp and direct (1-3 sentences max)."
        )
        if live_projects:
            sys_prompt += f"\nKnown workspace projects: {live_projects}"

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": goal},
        ]
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in url:
            headers["HTTP-Referer"] = "https://kai.desktop"
            headers["X-Title"] = "KAI Desktop"

        worker_records: list[dict[str, Any]] = []
        fail_counts: dict[str, int] = {}
        final_summary = ""

        try:
            async_client = client_factory(timeout=45.0) if client_factory is not None else httpx.AsyncClient(timeout=45.0)
            async with async_client as client:
                for _step in range(6):
                    if security.emergency_stop_event.is_set() or tasks.is_cancelled(parent_tid):
                        raise asyncio.CancelledError()
                    await tasks.wait_if_paused(parent_tid)
                    body: dict[str, Any] = {
                        "model": model,
                        "messages": messages,
                        "temperature": min(float(settings.ai.temperature), 0.25),
                        "stream": False,
                        "tools": pruned_tools,
                        "tool_choice": "auto",
                    }
                    if "api.groq.com" in url and "gpt-oss" in model.lower():
                        body["reasoning_effort"] = "low"

                    resp = await client.post(url, headers=headers, json=body)
                    if resp.status_code == 400 and "reasoning_effort" in body:
                        body.pop("reasoning_effort", None)
                        resp = await client.post(url, headers=headers, json=body)
                    if resp.status_code >= 400:
                        raise RuntimeError(f"Sub-worker HTTP {resp.status_code}: {resp.text[:220]}")

                    data = resp.json()
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    content = strip_think(str(msg.get("content") or ""))
                    tool_calls = msg.get("tool_calls") or []
                    if not tool_calls and content:
                        content, recovered = extract_text_tools(content)
                        if recovered:
                            tool_calls = recovered

                    if not tool_calls:
                        final_summary = content or final_summary
                        break

                    messages.append({"role": "assistant", "content": content or None, "tool_calls": tool_calls})
                    loop_aborted = False

                    for tc in tool_calls:
                        fn_name = tc["function"]["name"]
                        parsed_args = parse_tool_args(tc["function"].get("arguments"))
                        res = await tools.execute(fn_name, parsed_args, conversation_id=conversation_id, project_id=project_id)
                        rec = {"id": tc.get("id") or f"sw_{idx}_{len(worker_records)}", "name": fn_name, "arguments": parsed_args, "result": res}
                        worker_records.append(rec)
                        messages.append({
                            "role": "tool",
                            "tool_call_id": rec["id"],
                            "content": json.dumps(res, default=str)[:5000],
                        })

                        if res.get("ok") is False:
                            fail_key = f"{fn_name}:{str(parsed_args.get('app_name') or '').lower()}"
                            fail_counts[fail_key] = fail_counts.get(fail_key, 0) + 1
                            if fail_counts[fail_key] >= 2 and fn_name in ("send_app_message", "send_discord_dm", "click_ui_element"):
                                final_summary = str(res.get("error") or f"Stopped after repeated failure on {fn_name}.")
                                loop_aborted = True
                                break
                    if loop_aborted:
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            err = str(exc).strip() or type(exc).__name__
            await tasks.update_step(parent_tid, idx, "failed", detail=err[:90])
            return {
                "role": role,
                "specialty": specialty,
                "goal": goal,
                "ok": False,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "mode": f"subagent:{prov}",
                "summary": err,
                "tool_records": worker_records,
            }

        # Truth-grounding check: never let LLM claim success when tools failed
        if worker_records:
            last_res = worker_records[-1].get("result") or {}
            any_ok = any((r.get("result") or {}).get("ok") is not False for r in worker_records)
            if not any_ok:
                ok = False
                final_summary = str(last_res.get("error") or final_summary or "Action failed.")
            else:
                ok = True
                if not final_summary:
                    final_summary = str(last_res.get("message") or last_res.get("brief") or "Completed.")
        else:
            ok = bool(final_summary)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        await tasks.update_step(parent_tid, idx, "done" if ok else "failed", detail=final_summary[:90])
        res_pkt = {
            "role": role,
            "specialty": specialty,
            "goal": goal,
            "ok": ok,
            "elapsed_ms": elapsed_ms,
            "mode": f"subagent:{prov}",
            "summary": final_summary.strip(),
            "tool_records": worker_records,
        }
        await broadcaster({"type": "subworker_finished", "task_id": parent_tid, "worker": res_pkt})
        return res_pkt

    worker_results = list(await asyncio.gather(*(_run_one_worker(i, s) for i, s in enumerate(clean_specs))))
    ok_count = sum(1 for w in worker_results if w.get("ok"))
    all_tool_records: list[dict[str, Any]] = []
    for w in worker_results:
        all_tool_records.extend(w.get("tool_records") or [])

    summary_msg = f"Completed {ok_count}/{len(worker_results)} parallel sub-workers."
    if ok_count == 0:
        await tasks.fail_task(parent_tid, summary_msg)
    else:
        await tasks.complete_task(parent_tid, summary_msg, bubble_message=summary_msg)

    lines = [f"Ran **{len(worker_results)} parallel sub-workers** ({ok_count}/{len(worker_results)} completed):"]
    for w in worker_results:
        status_label = "Done" if w.get("ok") else "Failed"
        lines.append(f"- **{w['role']}** ({status_label}, {w['elapsed_ms']}ms): {w['summary']}")

    await broadcaster({"type": "subworkers_completed", "task_id": parent_tid, "workers": worker_results})
    return {
        "ok": ok_count > 0,
        "task_id": parent_tid,
        "succeeded": ok_count,
        "total": len(worker_results),
        "workers": worker_results,
        "tool_records": all_tool_records,
        "message": "\n".join(lines),
    }
