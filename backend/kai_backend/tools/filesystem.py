from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..memory import MemoryManager
from ..security import SecurityGate
from ..tasks import TaskManager

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".next",
    "dist",
    "build",
    "target",
    "bin",
    "obj",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
}


def resolve_project_or_path(name_or_path: str, memory: MemoryManager) -> Path | None:
    raw = (name_or_path or "").strip().strip('"')
    if not raw:
        return None
    direct = Path(raw)
    if direct.exists():
        return direct.resolve()

    # Check registered projects first
    lower = raw.lower()
    for proj in memory.db.list_projects():
        if proj["name"].lower() == lower or lower in proj["name"].lower():
            p = Path(proj["root_path"])
            if p.exists():
                return p.resolve()

    # Search common roots on D: and C: user folders
    roots = [
        Path("D:/projects"),
        Path("D:/"),
        Path("C:/projects"),
        Path.home() / "Projects",
        Path.home() / "Desktop",
        Path.home() / "Documents",
    ]
    for root in roots:
        if not root.exists():
            continue
        candidate = root / raw
        if candidate.exists():
            return candidate.resolve()
        try:
            for entry in root.iterdir():
                if entry.name.lower() == lower:
                    return entry.resolve()
        except OSError:
            continue
    return None


def search_files(
    query: str,
    *,
    root: str | None = None,
    memory: MemoryManager | None = None,
    max_results: int = 40,
) -> list[dict[str, Any]]:
    needle = (query or "").strip().lower()
    if not needle:
        return []

    roots: list[Path] = []
    if root and Path(root).exists():
        roots.append(Path(root).resolve())
    else:
        if memory:
            for proj in memory.db.list_projects():
                p = Path(proj["root_path"])
                if p.exists():
                    roots.append(p)
        for fallback in [Path("D:/projects"), Path.home() / "Desktop", Path.home() / "Documents", Path.home() / "Downloads"]:
            if fallback.exists() and fallback not in roots:
                roots.append(fallback)

    matches: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in roots:
        if len(matches) >= max_results:
            break
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            current = Path(dirpath)
            if needle in current.name.lower():
                key = str(current).lower()
                if key not in seen:
                    seen.add(key)
                    matches.append({"type": "directory", "name": current.name, "path": str(current)})
                    if len(matches) >= max_results:
                        break
            for fname in filenames:
                if needle in fname.lower():
                    fpath = current / fname
                    key = str(fpath).lower()
                    if key not in seen:
                        seen.add(key)
                        try:
                            size = fpath.stat().st_size
                        except OSError:
                            size = 0
                        matches.append({"type": "file", "name": fname, "path": str(fpath), "size_bytes": size})
                        if len(matches) >= max_results:
                            break
    return matches


def inspect_project_dir(target: Path) -> dict[str, Any]:
    if not target.exists():
        return {"exists": False, "path": str(target)}
    top_items: list[dict[str, str]] = []
    try:
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.name in SKIP_DIRS or entry.name.startswith("publish-next"):
                continue
            top_items.append({"name": entry.name, "kind": "dir" if entry.is_dir() else "file"})
            if len(top_items) >= 40:
                break
    except OSError:
        pass

    snippets: dict[str, str] = {}
    for cfg in ("package.json", "README.md", "pyproject.toml", "Cargo.toml", "KAI_SPEC.md"):
        p = target / cfg
        if p.exists() and p.is_file():
            try:
                snippets[cfg] = p.read_text(encoding="utf-8", errors="replace")[:3000]
            except OSError:
                pass

    src_files: list[str] = []
    for sub in ("src", "app", "components", "backend", "frontend"):
        sub_path = target / sub
        if sub_path.exists() and sub_path.is_dir():
            for dp, dns, fns in os.walk(sub_path):
                dns[:] = [d for d in dns if d not in SKIP_DIRS]
                for fn in fns:
                    rel = str((Path(dp) / fn).relative_to(target))
                    src_files.append(rel)
                    if len(src_files) >= 60:
                        break
                if len(src_files) >= 60:
                    break

    return {
        "exists": True,
        "name": target.name,
        "path": str(target),
        "top_items": top_items,
        "key_configs": snippets,
        "sample_files": src_files,
    }


def read_text_file(path_str: str, start_line: int = 1, max_lines: int = 200) -> dict[str, Any]:
    path = Path(path_str.strip().strip('"'))
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": f"File not found: {path}"}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    start = max(1, start_line)
    end = min(len(lines), start + max(1, min(max_lines, 400)) - 1)
    excerpt = "\n".join(f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1))
    return {"ok": True, "path": str(path), "total_lines": len(lines), "start_line": start, "end_line": end, "content": excerpt}


def create_directory(path_str: str) -> dict[str, Any]:
    path = Path(path_str.strip().strip('"'))
    path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        return {"ok": False, "error": f"Could not verify created directory: {path}"}
    return {"ok": True, "path": str(path.resolve()), "message": f"Directory ready at {path.resolve()}"}


def open_folder_in_explorer(path_str: str) -> dict[str, Any]:
    path = Path(path_str.strip().strip('"'))
    if not path.exists():
        return {"ok": False, "error": f"Path does not exist: {path}"}
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", str(path.resolve())])
    return {"ok": True, "path": str(path.resolve()), "message": f"Opened {path.resolve()} in File Explorer."}


def _collect_copy_plan(src: Path, dst: Path) -> list[tuple[Path, Path, int]]:
    if src.is_file():
        target = dst / src.name if dst.is_dir() else dst
        return [(src, target, src.stat().st_size)]
    plan: list[tuple[Path, Path, int]] = []
    for dp, dns, fns in os.walk(src):
        # Skip massive regenerable dependency caches only? No: copy full project except locked/invalid symlinks,
        # OR copy everything faithfully so verification matches! We skip broken symlinks safely.
        rel_dir = Path(dp).relative_to(src)
        for fn in fns:
            sfile = Path(dp) / fn
            if not sfile.is_file():
                continue
            dfile = dst / rel_dir / fn
            try:
                size = sfile.stat().st_size
            except OSError:
                size = 0
            plan.append((sfile, dfile, size))
    return plan


async def copy_path_verified(
    source_input: str,
    destination_input: str,
    *,
    task_manager: TaskManager,
    security: SecurityGate,
    memory: MemoryManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    task = await task_manager.create_task(
        f"Copy {source_input}",
        [
            "Locate source directory or file.",
            "Check destination.",
            "Copy files.",
            "Verify destination.",
            "Finish.",
        ],
        conversation_id=conversation_id,
        bubble_message="Locating your files...",
    )
    tid = task["id"]

    try:
        src = resolve_project_or_path(source_input, memory)
        if src is None or not src.exists():
            await task_manager.fail_task(tid, f"Source not found: {source_input}")
            return {"ok": False, "task_id": tid, "error": f"Could not find source: {source_input}"}

        raw_dst = Path(destination_input.strip().strip('"'))
        # If destination is a drive root or existing folder when copying a directory, place inside destination/<src.name>
        if src.is_dir():
            if len(str(raw_dst)) <= 3 or (raw_dst.exists() and raw_dst.is_dir() and raw_dst.name.lower() != src.name.lower()):
                dst = raw_dst / src.name
            else:
                dst = raw_dst
        else:
            dst = (raw_dst / src.name) if raw_dst.is_dir() else raw_dst

        await task_manager.update_step(tid, 0, "done", detail=f"Found {src}", bubble_message="Checking destination...")

        if str(src.resolve()).lower() == str(dst.resolve()).lower():
            await task_manager.fail_task(tid, "Source and destination refer to the same path.")
            return {"ok": False, "task_id": tid, "error": "Source and destination are identical."}

        # Avoid copying parent directory into itself
        if src.is_dir():
            try:
                dst.resolve().relative_to(src.resolve())
                await task_manager.fail_task(tid, "Destination cannot be inside the source directory.")
                return {"ok": False, "task_id": tid, "error": "Destination cannot be inside source."}
            except ValueError:
                pass

        exists_already = dst.exists()
        plan = _collect_copy_plan(src, dst)
        total_bytes = sum(item[2] for item in plan)

        decision = await security.request_confirmation(
            tool_name="copy_path",
            title=f"Confirm Copy: {src.name}",
            description=f"Copy {len(plan)} file(s) ({total_bytes / (1024 * 1024):.2f} MB) from {src} to {dst}"
            + (" (destination already exists; existing matching files will not be overwritten silently unless approved)" if exists_already else ""),
            details={
                "source": str(src),
                "destination": str(dst),
                "file_count": len(plan),
                "total_bytes": total_bytes,
                "destination_exists": exists_already,
            },
            task_id=tid,
            conversation_id=conversation_id,
        )
        if not decision.get("approved"):
            await task_manager.fail_task(tid, decision.get("reason") or "Copy cancelled by user.", cancelled=True)
            return {"ok": False, "task_id": tid, "error": "Copy cancelled by user."}

        await task_manager.update_step(tid, 1, "done", detail=f"Target: {dst}", bubble_message="Your files are being copied.")

        copied_count = 0
        total_files = max(1, len(plan))
        for idx, (sfile, dfile, _) in enumerate(plan):
            task_manager.check_cancelled(tid)
            if security.emergency_stop_event.is_set():
                await task_manager.fail_task(tid, "Emergency stop triggered.", cancelled=True)
                return {"ok": False, "task_id": tid, "error": "Emergency stop triggered."}
            dfile.parent.mkdir(parents=True, exist_ok=True)
            if not dfile.exists() or exists_already:
                shutil.copy2(sfile, dfile)
                copied_count += 1
            if idx % 25 == 0 or idx == total_files - 1:
                pct = 25 + int(((idx + 1) / total_files) * 55)
                await task_manager.update_step(
                    tid,
                    2,
                    "in_progress",
                    detail=f"Copied {idx + 1}/{len(plan)} files...",
                    progress=pct,
                    bubble_message=f"Copying files ({idx + 1}/{len(plan)})...",
                )

        await task_manager.update_step(tid, 2, "done", detail=f"Copied {copied_count} files", progress=85, bubble_message="Verifying the copied files...")

        # Real verification step before reporting completion
        verified_count = 0
        verified_bytes = 0
        mismatches: list[str] = []
        for sfile, dfile, expected_size in plan:
            if not dfile.exists():
                mismatches.append(str(dfile))
                continue
            actual_size = dfile.stat().st_size
            if actual_size != expected_size:
                mismatches.append(f"{dfile.name} ({actual_size}!={expected_size})")
            else:
                verified_count += 1
                verified_bytes += actual_size

        if mismatches:
            err = f"Verification failed for {len(mismatches)} file(s), e.g. {mismatches[0]}"
            await task_manager.fail_task(tid, err)
            return {"ok": False, "task_id": tid, "error": err}

        await task_manager.update_step(
            tid,
            3,
            "done",
            detail=f"Verified {verified_count} files ({verified_bytes} bytes)",
            progress=95,
            bubble_message="Finishing up...",
        )
        summary = f"Copied and verified {verified_count} file(s) to {dst}."
        await task_manager.complete_task(tid, summary, bubble_message="Project copied successfully.")
        return {
            "ok": True,
            "task_id": tid,
            "source": str(src),
            "destination": str(dst),
            "verified_files": verified_count,
            "verified_bytes": verified_bytes,
            "message": summary,
        }
    except Exception as exc:
        await task_manager.fail_task(tid, str(exc))
        return {"ok": False, "task_id": tid, "error": str(exc)}


async def move_path_verified(
    source_input: str,
    destination_input: str,
    *,
    task_manager: TaskManager,
    security: SecurityGate,
    memory: MemoryManager,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    src = resolve_project_or_path(source_input, memory)
    if src is None or not src.exists():
        return {"ok": False, "error": f"Source not found: {source_input}"}
    raw_dst = Path(destination_input.strip().strip('"'))
    dst = (raw_dst / src.name) if raw_dst.is_dir() else raw_dst

    decision = await security.request_confirmation(
        tool_name="move_path",
        title=f"Confirm Move: {src.name}",
        description=f"Move {src} to {dst}",
        details={"source": str(src), "destination": str(dst)},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Move cancelled by user."}
    if dst.exists():
        return {"ok": False, "error": f"Destination already exists: {dst}"}

    task = await task_manager.create_task(
        f"Move {src.name}",
        ["Check source and destination", "Move item", "Verify destination"],
        conversation_id=conversation_id,
        bubble_message=f"Moving {src.name}...",
    )
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        await task_manager.update_step(task["id"], 0, "done")
        shutil.move(str(src), str(dst))
        await task_manager.update_step(task["id"], 1, "done")
        if not dst.exists():
            await task_manager.fail_task(task["id"], "Destination could not be verified after move.")
            return {"ok": False, "task_id": task["id"], "error": "Destination verification failed."}
        summary = f"Moved {src} to {dst} and verified."
        await task_manager.complete_task(task["id"], summary, bubble_message="Move completed.")
        return {"ok": True, "task_id": task["id"], "destination": str(dst), "message": summary}
    except Exception as exc:
        await task_manager.fail_task(task["id"], str(exc))
        return {"ok": False, "task_id": task["id"], "error": str(exc)}


async def rename_path_verified(
    path_input: str,
    new_name: str,
    *,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    src = Path(path_input.strip().strip('"'))
    if not src.exists():
        return {"ok": False, "error": f"Path not found: {src}"}
    clean_name = new_name.strip().strip('"')
    if not clean_name or any(sep in clean_name for sep in ("/", "\\")):
        return {"ok": False, "error": "New name must be a valid filename without path separators."}
    dst = src.with_name(clean_name)
    if dst.exists():
        return {"ok": False, "error": f"Target name already exists: {dst}"}
    decision = await security.request_confirmation(
        tool_name="rename_path",
        title=f"Confirm Rename: {src.name}",
        description=f"Rename {src.name} to {clean_name}",
        details={"source": str(src), "destination": str(dst)},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "Rename cancelled by user."}
    src.rename(dst)
    if not dst.exists():
        return {"ok": False, "error": "Renamed path could not be verified."}
    return {"ok": True, "path": str(dst), "message": f"Renamed to {dst.name}."}
