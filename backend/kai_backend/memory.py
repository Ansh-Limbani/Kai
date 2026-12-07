from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .database import Database
from .redaction import redact_secrets


class MemoryManager:
    """Manages persistent global and project-scoped memory in SQLite."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def remember(
        self,
        key: str,
        content: str,
        *,
        scope: str = "global",
        project_id: str | None = None,
        source: str = "assistant",
    ) -> dict[str, Any]:
        return self.db.upsert_memory(key, redact_secrets(content), scope=scope, project_id=project_id, source=source)

    def search(self, query: str = "", project_id: str | None = None) -> list[dict[str, Any]]:
        return self.db.list_memories(project_id=project_id, query=query)

    def forget(self, memory_id: str) -> bool:
        return self.db.delete_memory(memory_id)

    def forget_matching(self, key_or_id: str, project_id: str | None = None) -> dict[str, Any]:
        needle = (key_or_id or "").strip()
        if not needle:
            return {"ok": False, "error": "Provide a memory ID or key to forget."}
        if self.db.delete_memory(needle):
            return {"ok": True, "deleted": 1, "id": needle, "message": f"Forgot memory '{needle}'."}
        low = needle.lower()
        candidates = self.db.list_memories(project_id=project_id)
        if not candidates and project_id:
            candidates = self.db.list_memories()
        exact = [m for m in candidates if str(m.get("key") or "").strip().lower() == low]
        deleted = 0
        for m in exact:
            if self.db.delete_memory(str(m["id"])):
                deleted += 1
        if deleted == 0:
            return {"ok": False, "error": f"No memory matching '{needle}' was found."}
        return {"ok": True, "deleted": deleted, "key": needle, "message": f"Forgot {deleted} memory item(s) matching '{needle}'."}

    def build_context_block(self, project_id: str | None = None, limit: int = 20) -> str:
        memories = self.db.list_memories(project_id=project_id)[:limit]
        projects = self.db.list_projects()
        lines: list[str] = []
        if projects:
            lines.append("Registered user projects:")
            for p in projects[:12]:
                lines.append(f"- {p['name']}: {p['root_path']}" + (f" ({p['description']})" if p.get("description") else ""))
        if memories:
            lines.append("Remembered user & project facts:")
            for m in memories:
                tag = f"[{m['scope']}]"
                lines.append(f"- {tag} {m['key']}: {m['content']}")
        return "\n".join(lines)

    def discover_common_projects(self) -> list[dict[str, Any]]:
        """Auto-register real project folders (e.g. D:\\projects\\*) once if no projects are registered yet."""
        if self.db.list_projects():
            return self.db.list_projects()
        candidates = [Path("D:/projects"), Path("D:/"), Path.home() / "Projects", Path.home() / "Documents"]
        markers = {"package.json", "pyproject.toml", "Cargo.toml", "Kai.sln", ".git"}
        created: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        for root in candidates:
            if not root.exists() or not root.is_dir():
                continue
            try:
                for entry in root.iterdir():
                    if not entry.is_dir() or entry.name.startswith("."):
                        continue
                    resolved = str(entry.resolve())
                    if resolved.lower() in seen_paths:
                        continue
                    if any((entry / m).exists() for m in markers):
                        seen_paths.add(resolved.lower())
                        created.append(self.db.create_project(entry.name, resolved, "Detected local workspace project"))
                        if len(created) >= 12:
                            return created
            except OSError:
                continue
        return created
