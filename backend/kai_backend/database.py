from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import (
    KaiFullSettings,
    RETIRED_GROQ_MODELS,
    dpapi_protect,
    dpapi_unprotect,
    get_app_data_dir,
    load_legacy_wpf_settings,
)
from .redaction import redact_secrets


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Task states that represent unfinished work. Kept here (not in tasks.py) so the
# database layer can reap/retain rows without a circular import.
ACTIVE_TASK_STATUSES = ("in_progress", "verifying", "needs_approval", "paused", "blocked")


class Database:
    """Thread-safe SQLite repository for KAI conversations, projects, memories, tasks, and encrypted secrets."""

    def __init__(self, db_path: Path | None = None, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or get_app_data_dir()
        self.db_path = db_path or (self.data_dir / "kai.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()
        self._bootstrap_legacy_settings()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    root_path TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    tool_calls_json TEXT NOT NULL DEFAULT '[]',
                    task_id TEXT,
                    source TEXT NOT NULL DEFAULT 'main',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);

                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL DEFAULT 'global',
                    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    current_step TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS task_steps (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    step_index INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS timers (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    conversation_id TEXT,
                    task_id TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS secrets (
                    provider TEXT PRIMARY KEY,
                    encrypted_blob BLOB NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id TEXT PRIMARY KEY,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    risk TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS training_examples (
                    id TEXT PRIMARY KEY,
                    language TEXT NOT NULL,
                    utterance TEXT NOT NULL,
                    normalized_intent TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL DEFAULT '{}',
                    assistant_reply TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'seed',
                    verified INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_training_utterance ON training_examples(lower(utterance));
                """
            )

    def _bootstrap_legacy_settings(self) -> None:
        with self.connect() as conn:
            existing = conn.execute("SELECT value_json FROM settings WHERE key = 'kai_settings'").fetchone()
            if existing is not None:
                return
            settings = KaiFullSettings()
            legacy = load_legacy_wpf_settings(self.data_dir)
            if legacy:
                prov = legacy.get("Provider") or {}
                perm = legacy.get("Permissions") or {}
                if prov.get("Provider"):
                    settings.ai.provider = str(prov["Provider"])
                if prov.get("Model"):
                    settings.ai.model = str(prov["Model"])
                if prov.get("ApiKey"):
                    self.set_api_key(settings.ai.provider, str(prov["ApiKey"]))
                settings.permissions.allow_application_launch = bool(perm.get("AllowApplicationLaunch", True))
                settings.permissions.allow_file_operations = bool(perm.get("AllowFileOperations", True))
                settings.permissions.allow_browser_open = bool(perm.get("AllowBrowserOpen", True))
                settings.permissions.allow_shell_commands = bool(perm.get("AllowShellCommands", False))
                settings.permissions.allow_elevated_operations = bool(perm.get("AllowElevatedOperations", False))
            conn.execute(
                "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                ("kai_settings", settings.model_dump_json(), utc_now()),
            )

    # --- Settings & Encrypted API Keys ---
    def get_settings(self) -> KaiFullSettings:
        with self.connect() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = 'kai_settings'").fetchone()
            if row is None:
                return KaiFullSettings()
            settings = KaiFullSettings.model_validate_json(row["value_json"])
            if settings.ai.provider.lower() == "groq" and settings.ai.model in RETIRED_GROQ_MODELS:
                settings.ai.model = "openai/gpt-oss-20b"
                self.save_settings(settings)
            return settings

    def save_settings(self, settings: KaiFullSettings) -> KaiFullSettings:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                ("kai_settings", settings.model_dump_json(), utc_now()),
            )
        return settings

    def set_api_key(self, provider: str, api_key: str) -> None:
        normalized = provider.strip().lower()
        with self.connect() as conn:
            if not api_key.strip():
                conn.execute("DELETE FROM secrets WHERE provider = ?", (normalized,))
                return
            blob = dpapi_protect(api_key.strip().encode("utf-8"))
            conn.execute(
                """
                INSERT INTO secrets (provider, encrypted_blob, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET encrypted_blob = excluded.encrypted_blob, updated_at = excluded.updated_at
                """,
                (normalized, blob, utc_now()),
            )

    def get_api_key(self, provider: str) -> str:
        normalized = provider.strip().lower()
        with self.connect() as conn:
            row = conn.execute("SELECT encrypted_blob FROM secrets WHERE provider = ?", (normalized,)).fetchone()
            if row is None:
                return ""
            try:
                return dpapi_unprotect(bytes(row["encrypted_blob"])).decode("utf-8")
            except Exception:
                return ""

    def list_configured_providers(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT provider FROM secrets").fetchall()
            return [str(r["provider"]) for r in rows]

    # --- Projects ---
    def create_project(self, name: str, root_path: str, description: str = "") -> dict[str, Any]:
        now = utc_now()
        pid = uuid.uuid4().hex[:12]
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id, name, root_path, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, name.strip(), root_path.strip(), description.strip(), now, now),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return dict(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            return [dict(r) for r in rows]

    def delete_project(self, project_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    def prune_auto_detected_projects(self) -> int:
        """Remove legacy auto-seeded workspace projects so everyone manages their own folders cleanly."""
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE description = ?", ("Detected local workspace project",))
            return int(cur.rowcount or 0)

    # --- Conversations & Messages ---
    def create_conversation(self, title: str = "New Chat", project_id: str | None = None) -> dict[str, Any]:
        now = utc_now()
        cid = uuid.uuid4().hex[:12]
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, project_id, pinned, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
                (cid, title.strip() or "New Chat", project_id, now, now),
            )
        return self.get_conversation(cid)  # type: ignore[return-value]

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            return dict(row) if row else None

    def update_conversation(
        self,
        conversation_id: str,
        *,
        title: str | None = None,
        project_id: str | None = None,
        clear_project: bool = False,
        pinned: bool | None = None,
    ) -> dict[str, Any] | None:
        conv = self.get_conversation(conversation_id)
        if not conv:
            return None
        new_title = title.strip() if title is not None else conv["title"]
        new_project = None if clear_project else (project_id if project_id is not None else conv["project_id"])
        new_pinned = int(pinned) if pinned is not None else conv["pinned"]
        with self.connect() as conn:
            conn.execute(
                "UPDATE conversations SET title = ?, project_id = ?, pinned = ?, updated_at = ? WHERE id = ?",
                (new_title, new_project, new_pinned, utc_now(), conversation_id),
            )
        return self.get_conversation(conversation_id)

    def delete_conversation(self, conversation_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0

    def list_conversations(self, query: str = "", project_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            sql = """
                SELECT c.*,
                       (SELECT content FROM messages m WHERE m.conversation_id = c.id ORDER BY m.created_at DESC LIMIT 1) AS last_message,
                       (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                FROM conversations c
                WHERE 1=1
            """
            params: list[Any] = []
            if project_id:
                sql += " AND c.project_id = ?"
                params.append(project_id)
            if query.strip():
                like = f"%{query.strip()}%"
                sql += " AND (c.title LIKE ? OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.content LIKE ?))"
                params.extend([like, like])
            sql += " ORDER BY c.pinned DESC, c.updated_at DESC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        attachments: list[dict[str, Any]] | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        task_id: str | None = None,
        source: str = "main",
    ) -> dict[str, Any]:
        now = utc_now()
        mid = uuid.uuid4().hex[:14]
        content = redact_secrets(content)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (id, conversation_id, role, content, attachments_json, tool_calls_json, task_id, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    conversation_id,
                    role,
                    content,
                    json.dumps(attachments or []),
                    json.dumps(tool_calls or []),
                    task_id,
                    source,
                    now,
                ),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
            return self._row_to_message(row)

    def update_message(
        self,
        message_id: str,
        *,
        content: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                return None
            new_content = content if content is not None else row["content"]
            new_tools = json.dumps(tool_calls) if tool_calls is not None else row["tool_calls_json"]
            new_task = task_id if task_id is not None else row["task_id"]
            conn.execute(
                "UPDATE messages SET content = ?, tool_calls_json = ?, task_id = ? WHERE id = ?",
                (new_content, new_tools, new_task, message_id),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (utc_now(), row["conversation_id"]))
            updated = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            return self._row_to_message(updated)

    def list_messages(self, conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
            return [self._row_to_message(r) for r in reversed(rows)]

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "role": row["role"],
            "content": row["content"],
            "attachments": json.loads(row["attachments_json"] or "[]"),
            "tool_calls": json.loads(row["tool_calls_json"] or "[]"),
            "task_id": row["task_id"],
            "source": row["source"],
            "created_at": row["created_at"],
        }

    # --- Memories ---
    def upsert_memory(
        self,
        key: str,
        content: str,
        *,
        scope: str = "global",
        project_id: str | None = None,
        source: str = "user",
    ) -> dict[str, Any]:
        now = utc_now()
        clean_key = key.strip()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM memories WHERE scope = ? AND COALESCE(project_id, '') = COALESCE(?, '') AND lower(key) = lower(?)",
                (scope, project_id, clean_key),
            ).fetchone()
            if row:
                mid = row["id"]
                conn.execute(
                    "UPDATE memories SET content = ?, source = ?, updated_at = ? WHERE id = ?",
                    (content.strip(), source, now, mid),
                )
            else:
                mid = uuid.uuid4().hex[:12]
                conn.execute(
                    "INSERT INTO memories (id, scope, project_id, key, content, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (mid, scope, project_id, clean_key, content.strip(), source, now, now),
                )
            saved = conn.execute("SELECT * FROM memories WHERE id = ?", (mid,)).fetchone()
            return dict(saved)

    def list_memories(self, project_id: str | None = None, query: str = "") -> list[dict[str, Any]]:
        with self.connect() as conn:
            sql = "SELECT * FROM memories WHERE 1=1"
            params: list[Any] = []
            if project_id:
                sql += " AND (scope = 'global' OR project_id = ?)"
                params.append(project_id)
            if query.strip():
                like = f"%{query.strip()}%"
                sql += " AND (key LIKE ? OR content LIKE ?)"
                params.extend([like, like])
            sql += " ORDER BY updated_at DESC"
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, memory_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    # --- Tasks ---
    def save_task(self, task: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, conversation_id, title, status, progress, current_step, summary, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    progress = excluded.progress,
                    current_step = excluded.current_step,
                    summary = excluded.summary,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (
                    task["id"],
                    task.get("conversation_id"),
                    task["title"],
                    task["status"],
                    int(task.get("progress", 0)),
                    task.get("current_step", ""),
                    task.get("summary", ""),
                    task.get("error", ""),
                    task["created_at"],
                    task["updated_at"],
                ),
            )
            conn.execute("DELETE FROM task_steps WHERE task_id = ?", (task["id"],))
            for idx, step in enumerate(task.get("steps", [])):
                conn.execute(
                    "INSERT INTO task_steps (id, task_id, step_index, label, status, detail) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        step.get("id") or f"{task['id']}-{idx}",
                        task["id"],
                        idx,
                        step["label"],
                        step["status"],
                        step.get("detail", ""),
                    ),
                )

    def list_tasks(self, conversation_id: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if conversation_id:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?",
                    (conversation_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            result: list[dict[str, Any]] = []
            for r in rows:
                t = dict(r)
                steps = conn.execute(
                    "SELECT id, step_index, label, status, detail FROM task_steps WHERE task_id = ? ORDER BY step_index ASC",
                    (t["id"],),
                ).fetchall()
                t["steps"] = [dict(s) for s in steps]
                result.append(t)
            return result

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None
            t = dict(row)
            steps = conn.execute(
                "SELECT id, step_index, label, status, detail FROM task_steps WHERE task_id = ? ORDER BY step_index ASC",
                (task_id,),
            ).fetchall()
            t["steps"] = [dict(s) for s in steps]
            return t

    def delete_task(self, task_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return int(cur.rowcount or 0) > 0

    def save_timer(
        self,
        timer_id: str,
        label: str,
        due_at: str,
        *,
        conversation_id: str | None,
        task_id: str | None,
        status: str = "scheduled",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO timers (id, label, due_at, conversation_id, task_id, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    label = excluded.label,
                    due_at = excluded.due_at,
                    conversation_id = excluded.conversation_id,
                    task_id = excluded.task_id,
                    status = excluded.status
                """,
                (timer_id, label, due_at, conversation_id, task_id, status, utc_now()),
            )

    def update_timer_status(self, timer_id: str, status: str, *, task_id: str | None = None) -> None:
        with self.connect() as conn:
            if task_id is None:
                conn.execute("UPDATE timers SET status = ? WHERE id = ?", (status, timer_id))
            else:
                conn.execute("UPDATE timers SET status = ?, task_id = ? WHERE id = ?", (status, task_id, timer_id))

    def list_pending_timers(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM timers WHERE status = 'scheduled' ORDER BY due_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_timer(self, timer_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (timer_id,)).fetchone()
            return dict(row) if row else None

    def get_timer_by_task(self, task_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM timers WHERE task_id = ? AND status = 'scheduled' ORDER BY created_at DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            return dict(row) if row else None

    def reap_orphaned_tasks(self) -> int:
        now = utc_now()
        active = ACTIVE_TASK_STATUSES
        placeholders = ", ".join("?" for _ in active)
        with self.connect() as conn:
            stuck = conn.execute(
                f"SELECT id FROM tasks WHERE status IN ({placeholders})", active
            ).fetchall()
            if not stuck:
                return 0
            conn.execute(
                f"""
                UPDATE tasks
                SET status = 'cancelled',
                    current_step = 'Interrupted (previous session)',
                    error = COALESCE(NULLIF(error, ''), 'Interrupted when previous KAI session closed.'),
                    updated_at = ?
                WHERE status IN ({placeholders})
                """,
                (now, *active),
            )
            conn.execute(
                "UPDATE task_steps SET status = 'cancelled' WHERE status IN ('in_progress', 'verifying')"
            )
            return len(stuck)

    def clear_completed_tasks(self) -> int:
        keep = ACTIVE_TASK_STATUSES
        placeholders = ", ".join("?" for _ in keep)
        with self.connect() as conn:
            cur = conn.execute(f"DELETE FROM tasks WHERE status NOT IN ({placeholders})", keep)
            return int(cur.rowcount or 0)

    def search_tasks(
        self,
        query: str = "",
        *,
        status: str = "all",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        st = (status or "all").strip().lower()
        rows = self.list_tasks(limit=max(30, min(limit * 3, 120)))
        matched: list[dict[str, Any]] = []
        for task in rows:
            if st != "all" and str(task.get("status") or "").lower() != st:
                continue
            if q:
                blob = " ".join(
                    [
                        str(task.get("id") or ""),
                        str(task.get("title") or ""),
                        str(task.get("current_step") or ""),
                        str(task.get("summary") or ""),
                        str(task.get("error") or ""),
                        " ".join(f"{s.get('label', '')} {s.get('detail', '')}" for s in (task.get("steps") or [])),
                    ]
                ).lower()
                if not all(tok in blob for tok in q.split() if tok):
                    continue
            matched.append(task)
            if len(matched) >= limit:
                break
        return matched

    def list_audit_log(self, query: str = "", limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip()
        with self.connect() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    "SELECT * FROM audit_log WHERE action LIKE ? OR detail LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (like, like, max(1, min(limit, 80))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?",
                    (max(1, min(limit, 80)),),
                ).fetchall()
            return [dict(r) for r in rows]

    def log_audit(self, action: str, detail: str, risk: str, decision: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_log (id, action, detail, risk, decision, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex[:14], action, detail[:1000], risk, decision, utc_now()),
            )

    # --- Multilingual Training Examples & Self-Learning ---
    def upsert_training_example(
        self,
        *,
        language: str,
        utterance: str,
        normalized_intent: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        assistant_reply: str = "",
        source: str = "manual",
        verified: bool = True,
    ) -> dict[str, Any]:
        now = utc_now()
        clean_utt = " ".join((utterance or "").strip().split())
        args_json = json.dumps(arguments or {}, ensure_ascii=False)
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM training_examples WHERE lower(utterance) = lower(?)",
                (clean_utt,),
            ).fetchone()
            if existing:
                tid = str(existing["id"])
                conn.execute(
                    """
                    UPDATE training_examples
                    SET language = ?, normalized_intent = ?, tool_name = ?, arguments_json = ?,
                        assistant_reply = ?, source = ?, verified = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        language.strip() or "auto",
                        normalized_intent.strip(),
                        tool_name.strip(),
                        args_json,
                        assistant_reply.strip(),
                        source.strip() or "manual",
                        int(bool(verified)),
                        now,
                        tid,
                    ),
                )
            else:
                tid = uuid.uuid4().hex[:12]
                conn.execute(
                    """
                    INSERT INTO training_examples
                    (id, language, utterance, normalized_intent, tool_name, arguments_json, assistant_reply, source, verified, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        language.strip() or "auto",
                        clean_utt,
                        normalized_intent.strip(),
                        tool_name.strip(),
                        args_json,
                        assistant_reply.strip(),
                        source.strip() or "manual",
                        int(bool(verified)),
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM training_examples WHERE id = ?", (tid,)).fetchone()
            return self._row_to_training_example(row)  # type: ignore[arg-type]

    @staticmethod
    def _row_to_training_example(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["arguments"] = json.loads(item.pop("arguments_json", "{}") or "{}")
        except json.JSONDecodeError:
            item["arguments"] = {}
        item["verified"] = bool(item.get("verified", 1))
        return item

    def list_training_examples(self, language: str = "", query: str = "", limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            sql = "SELECT * FROM training_examples WHERE 1=1"
            params: list[Any] = []
            if language.strip() and language.strip().lower() != "all":
                sql += " AND lower(language) = lower(?)"
                params.append(language.strip())
            if query.strip():
                like = f"%{query.strip()}%"
                sql += " AND (utterance LIKE ? OR normalized_intent LIKE ? OR tool_name LIKE ?)"
                params.extend([like, like, like])
            sql += " ORDER BY updated_at DESC LIMIT ?"
            params.append(max(1, min(int(limit), 1000)))
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_training_example(r) for r in rows]

    def get_training_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM training_examples").fetchone()[0])
            by_lang = {
                str(r["language"]): int(r["cnt"])
                for r in conn.execute("SELECT language, COUNT(*) AS cnt FROM training_examples GROUP BY language").fetchall()
            }
            by_src = {
                str(r["source"]): int(r["cnt"])
                for r in conn.execute("SELECT source, COUNT(*) AS cnt FROM training_examples GROUP BY source").fetchall()
            }
            return {"total": total, "by_language": by_lang, "by_source": by_src}

    def delete_training_example(self, example_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM training_examples WHERE id = ?", (example_id,))
            return cur.rowcount > 0
