from __future__ import annotations

from datetime import datetime, timezone
import fnmatch
import hashlib
import html
import os
import re
import shutil
import subprocess
import tarfile
import zipfile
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

    low = raw.lower().rstrip(".!?")
    special_folders: dict[str, Path] = {
        "downloads": Path.home() / "Downloads",
        "download": Path.home() / "Downloads",
        "desktop": Path.home() / "Desktop",
        "documents": Path.home() / "Documents",
        "my documents": Path.home() / "Documents",
        "pictures": Path.home() / "Pictures",
        "music": Path.home() / "Music",
        "videos": Path.home() / "Videos",
        "home": Path.home(),
        "user folder": Path.home(),
        "c drive": Path("C:/"),
        "d drive": Path("D:/"),
        "e drive": Path("E:/"),
    }
    if low in special_folders and special_folders[low].exists():
        return special_folders[low].resolve()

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
    for cfg in ("package.json", "README.md", "pyproject.toml", "Cargo.toml", "KAI_SPEC.md", "next.config.ts", "next.config.mjs"):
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


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("Not a Word document (word/document.xml missing).")
        xml = archive.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    return html.unescape(xml)


def _pdf_text(path: Path, max_pages: int) -> tuple[str, int]:
    try:
        import pypdf  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            'PDF reading needs the optional extra: pip install -e "backend[docs]"'
        ) from exc
    reader = pypdf.PdfReader(str(path))
    page_count = len(reader.pages)
    chunks: list[str] = []
    for page in reader.pages[: max(1, max_pages)]:
        chunks.append(str(page.extract_text() or ""))
    return "\n".join(chunks), page_count


def read_document(path_str: str, *, max_chars: int = 20000, max_pages: int = 60) -> dict[str, Any]:
    """Extract readable text from text, Markdown, Word (.docx) or PDF files.

    DOCX uses only the standard library. PDF requires the optional ``docs`` extra
    and returns an explicit error if it is missing or the PDF is image-only.
    """
    path = Path(path_str.strip().strip('"'))
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": f"File not found: {path}"}
    suffix = path.suffix.lower()
    limit = max(500, min(int(max_chars), 200000))
    page_count: int | None = None
    try:
        if suffix == ".docx":
            kind = "docx"
            text = _docx_text(path)
        elif suffix == ".pdf":
            kind = "pdf"
            text, page_count = _pdf_text(path, max_pages)
        elif suffix in (".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yaml", ".yml", ".ini", ".toml", ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".xml"):
            kind = "text"
            text = path.read_text(encoding="utf-8", errors="replace")
        else:
            return {
                "ok": False,
                "error": f"Unsupported document type '{suffix or 'none'}'. Supported: .docx, .pdf, and text formats.",
            }
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Could not read {path.name}: {exc}"}
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}

    text = text.replace("\r\n", "\n").strip()
    if not text:
        return {
            "ok": False,
            "error": "No extractable text found. Scanned/image-only documents need OCR, which is not enabled.",
            "path": str(path),
            "kind": kind,
        }
    truncated = len(text) > limit
    return {
        "ok": True,
        "path": str(path),
        "kind": kind,
        "pages": page_count,
        "characters": len(text),
        "truncated": truncated,
        "content": text[:limit],
        "message": f"Extracted {min(len(text), limit)} characters from {path.name}." + (" Content truncated." if truncated else ""),
    }


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicate_files(path_str: str, *, min_bytes: int = 1, limit: int = 50) -> dict[str, Any]:
    """Find byte-identical files under a folder, grouped by SHA-256."""
    root = Path(path_str.strip().strip('"'))
    if not root.exists() or not root.is_dir():
        return {"ok": False, "error": f"Folder not found: {root}"}
    by_size: dict[int, list[Path]] = {}
    scanned = 0
    skipped_dirs = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        kept: list[str] = []
        for name in dirnames:
            if name in SKIP_DIRS or name.startswith(".git"):
                skipped_dirs += 1
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            candidate = Path(dirpath) / name
            try:
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                size = candidate.stat().st_size
            except OSError:
                continue
            if size < max(1, int(min_bytes)):
                continue
            by_size.setdefault(size, []).append(candidate)
            scanned += 1

    groups: list[dict[str, Any]] = []
    for size, files in by_size.items():
        if len(files) < 2:
            continue
        hashed: dict[str, list[str]] = {}
        for file_path in files:
            try:
                hashed.setdefault(_sha256_file(file_path), []).append(str(file_path))
            except OSError:
                continue
        for digest, members in hashed.items():
            if len(members) < 2:
                continue
            groups.append(
                {
                    "sha256": digest,
                    "size_bytes": size,
                    "wasted_bytes": size * (len(members) - 1),
                    "files": members[:20],
                    "file_count": len(members),
                }
            )
    groups.sort(key=lambda g: g["wasted_bytes"], reverse=True)
    limited = groups[: max(1, int(limit))]
    return {
        "ok": True,
        "root": str(root.resolve()),
        "scanned_files": scanned,
        "duplicate_groups": len(groups),
        "duplicate_files": sum(g["file_count"] for g in groups),
        "wasted_bytes": sum(g["wasted_bytes"] for g in groups),
        "groups": limited,
        "truncated": len(groups) > len(limited),
        "skipped_dirs": skipped_dirs,
        "message": f"Found {len(groups)} duplicate group(s) across {scanned} files.",
    }


def _archive_members(paths: list[Path], base: Path) -> list[tuple[Path, str]]:
    members: list[tuple[Path, str]] = []
    for item in paths:
        if item.is_dir():
            for dirpath, _, filenames in os.walk(item):
                for name in filenames:
                    file_path = Path(dirpath) / name
                    arcname = str(Path(item.name) / file_path.relative_to(item))
                    members.append((file_path, arcname))
        else:
            try:
                arcname = str(item.relative_to(base))
            except ValueError:
                arcname = item.name
            members.append((item, arcname))
    return members


def compress_archive(paths: list[str], destination: str) -> dict[str, Any]:
    """Create a .zip or .tar(.gz) archive from files/folders."""
    clean_paths = [Path(p.strip().strip('"')) for p in (paths or []) if str(p).strip()]
    if not clean_paths:
        return {"ok": False, "error": "No files or folders were provided."}
    missing = [str(p) for p in clean_paths if not p.exists()]
    if missing:
        return {"ok": False, "error": f"Path(s) not found: {', '.join(missing[:3])}"}
    dest = Path(destination.strip().strip('"'))
    suffix = dest.suffix.lower()
    if suffix == ".gz" and not str(dest).lower().endswith(".tar.gz"):
        dest = dest.with_suffix(".tar.gz")
        suffix = ".gz"
    elif suffix not in (".zip", ".tar", ".gz", ".tgz"):
        dest = dest.with_suffix(dest.suffix + ".zip" if dest.suffix else ".zip")
        suffix = ".zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return {"ok": False, "error": f"Archive already exists: {dest}. Choose a new name or remove it first."}
    try:
        base = Path(os.path.commonpath([str(p.resolve()) for p in clean_paths]))
        if base.is_file():
            base = base.parent
    except ValueError:
        base = clean_paths[0].parent
    members = _archive_members(clean_paths, base)
    try:
        if suffix == ".zip":
            with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for file_path, arcname in members:
                    if file_path.resolve() == dest.resolve():
                        continue
                    archive.write(file_path, arcname)
        elif suffix == ".tgz" or str(dest).lower().endswith(".tar.gz"):
            with tarfile.open(dest, "w:gz") as archive:
                for file_path, arcname in members:
                    if file_path.resolve() == dest.resolve():
                        continue
                    archive.add(file_path, arcname=arcname)
        else:
            with tarfile.open(dest, "w") as archive:
                for file_path, arcname in members:
                    if file_path.resolve() == dest.resolve():
                        continue
                    archive.add(file_path, arcname=arcname)
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Could not create archive: {exc}"}
    if not dest.exists() or dest.stat().st_size == 0:
        return {"ok": False, "error": "Archive creation could not be verified."}
    return {
        "ok": True,
        "path": str(dest.resolve()),
        "files": len(members),
        "size_bytes": dest.stat().st_size,
        "message": f"Created {dest.name} with {len(members)} file(s).",
    }


def _safe_extract_target(destination: Path, member_name: str) -> Path | None:
    normalized = member_name.replace("\\", "/").lstrip("/")
    if not normalized or normalized.startswith("../") or "/../" in normalized or re.match(r"^[A-Za-z]:", normalized):
        return None
    target = (destination / normalized).resolve()
    try:
        target.relative_to(destination.resolve())
    except ValueError:
        return None
    return target


def extract_archive(archive_path: str, destination: str) -> dict[str, Any]:
    """Extract a .zip/.tar archive with zip-slip protection."""
    source = Path(archive_path.strip().strip('"'))
    if not source.exists() or not source.is_file():
        return {"ok": False, "error": f"Archive not found: {source}"}
    dest = Path(destination.strip().strip('"'))
    dest.mkdir(parents=True, exist_ok=True)
    extracted = 0
    skipped: list[str] = []
    try:
        if source.suffix.lower() == ".zip":
            with zipfile.ZipFile(source) as archive:
                for info in archive.infolist():
                    target = _safe_extract_target(dest, info.filename)
                    if target is None:
                        skipped.append(info.filename)
                        continue
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as src, target.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    extracted += 1
        else:
            with tarfile.open(source) as archive:
                for member in archive.getmembers():
                    target = _safe_extract_target(dest, member.name)
                    if target is None or not (member.isfile() or member.isdir()):
                        if target is None:
                            skipped.append(member.name)
                        continue
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source_file = archive.extractfile(member)
                    if source_file is None:
                        continue
                    with source_file, target.open("wb") as out:
                        shutil.copyfileobj(source_file, out)
                    extracted += 1
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Could not extract archive: {exc}"}
    return {
        "ok": True,
        "path": str(dest.resolve()),
        "extracted_files": extracted,
        "skipped_unsafe": skipped[:10],
        "message": f"Extracted {extracted} file(s) to {dest.resolve()}."
        + (f" Skipped {len(skipped)} unsafe path(s)." if skipped else ""),
    }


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
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(tid, "Copy cancelled or timed out.", cancelled=True))
        raise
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
    except asyncio.CancelledError:
        await asyncio.shield(task_manager.fail_task(task["id"], "Move cancelled or timed out.", cancelled=True))
        raise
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


def list_directory(path_str: str, limit: int = 80) -> dict[str, Any]:
    raw = (path_str or "").strip().strip('"')
    path = Path(raw)
    if not path.exists() or not path.is_dir():
        return {"ok": False, "error": f"Directory not found: {path_str}"}
    entries: list[dict[str, Any]] = []
    try:
        items = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        for entry in items[: max(1, min(limit, 200))]:
            info: dict[str, Any] = {
                "name": entry.name,
                "kind": "dir" if entry.is_dir() else "file",
                "path": str(entry),
            }
            if entry.is_file():
                try:
                    info["size_bytes"] = entry.stat().st_size
                except OSError:
                    pass
            entries.append(info)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "path": str(path.resolve()), "entries": entries, "count": len(entries)}


async def write_text_file_controlled(
    path_str: str,
    content: str,
    *,
    overwrite: bool = False,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    target = Path(path_str.strip().strip('"'))
    if target.exists() and target.is_dir():
        return {"ok": False, "error": f"Target is a directory, not a file: {target}"}
    existed = target.exists()
    if existed and not overwrite:
        return {
            "ok": False,
            "error": f"File already exists at '{target}'. Pass overwrite=true after user confirmation to overwrite.",
        }
    decision = await security.request_confirmation(
        tool_name="write_file",
        title=f"Confirm {'Overwrite' if existed else 'Create'} File: {target.name}",
        description=f"Write {len(content)} characters to {target}",
        details={"path": str(target), "overwrite": overwrite, "bytes": len(content.encode('utf-8'))},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "File write cancelled by user."}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target.resolve()),
        "bytes": target.stat().st_size,
        "message": f"Saved {target.name} ({target.stat().st_size} bytes).",
    }


_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
    ".exe", ".dll", ".pyd", ".pyc", ".pyo", ".so", ".dylib",
    ".zip", ".7z", ".tar", ".gz", ".rar", ".pdf",
    ".mp3", ".wav", ".ogg", ".mp4", ".avi", ".mkv", ".mov",
    ".db", ".sqlite", ".sqlite3", ".woff", ".woff2", ".ttf", ".otf",
}


def grep_files(
    query: str,
    path_or_project: str = "",
    *,
    file_pattern: str = "*",
    regex: bool = False,
    case_sensitive: bool = False,
    max_matches: int = 40,
    memory: MemoryManager | None = None,
) -> dict[str, Any]:
    needle = (query or "").strip()
    if not needle:
        return {"ok": False, "error": "Provide a non-empty search query for grep_files."}

    root = resolve_project_or_path(path_or_project, memory) if (path_or_project and memory is not None) else (
        Path(path_or_project.strip().strip('"')).resolve() if path_or_project else Path.home()
    )
    if root is None or not root.exists():
        return {"ok": False, "error": f"Path or project not found: {path_or_project}"}

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(needle if regex else re.escape(needle), flags)
    except re.error as exc:
        return {"ok": False, "error": f"Invalid regular expression: {exc}"}

    limit = max(1, min(int(max_matches), 100))
    matches: list[dict[str, Any]] = []
    files_scanned = 0
    glob_pat = (file_pattern or "*").strip() or "*"

    def _scan_file(fpath: Path) -> None:
        nonlocal files_scanned
        if fpath.suffix.lower() in _BINARY_EXTS:
            return
        try:
            st = fpath.stat()
            if st.st_size > 1_500_000:
                return
            files_scanned += 1
            text = fpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        for idx, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                matches.append({
                    "file": str(fpath),
                    "line": idx,
                    "text": line.strip()[:240],
                })
                if len(matches) >= limit:
                    return

    if root.is_file():
        _scan_file(root)
    else:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for fn in fns:
                if glob_pat != "*" and not fnmatch.fnmatch(fn.lower(), glob_pat.lower()):
                    continue
                _scan_file(Path(dp) / fn)
                if len(matches) >= limit or files_scanned >= 4000:
                    break
            if len(matches) >= limit or files_scanned >= 4000:
                break

    return {
        "ok": True,
        "root": str(root),
        "query": needle,
        "files_scanned": files_scanned,
        "match_count": len(matches),
        "matches": matches,
        "truncated": len(matches) >= limit or files_scanned >= 4000,
    }


async def edit_text_file_controlled(
    path_str: str,
    old_text: str,
    new_text: str,
    *,
    replace_all: bool = False,
    security: SecurityGate,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    target = Path(path_str.strip().strip('"'))
    if not target.exists() or not target.is_file():
        return {"ok": False, "error": f"File not found: {target}"}
    if not old_text:
        return {"ok": False, "error": "old_text must be non-empty."}

    try:
        original = target.read_text(encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"Could not read UTF-8 file '{target}': {exc}"}
    except UnicodeDecodeError:
        return {"ok": False, "error": f"File '{target}' is not valid UTF-8 text."}

    count = original.count(old_text)
    if count == 0:
        return {"ok": False, "error": f"Target text was not found in {target.name}."}
    if count > 1 and not replace_all:
        return {
            "ok": False,
            "error": f"Target text matched {count} locations in {target.name}. Pass a more specific old_text snippet or set replace_all=true.",
        }

    replacements = count if replace_all else 1
    decision = await security.request_confirmation(
        tool_name="edit_file",
        title=f"Confirm File Edit: {target.name}",
        description=f"Replace {replacements} occurrence(s) in {target}",
        details={"path": str(target), "replacements": replacements, "old_preview": old_text[:200], "new_preview": new_text[:200]},
        conversation_id=conversation_id,
    )
    if not decision.get("approved"):
        return {"ok": False, "error": "File edit cancelled by user."}

    updated = original.replace(old_text, new_text) if replace_all else original.replace(old_text, new_text, 1)
    target.write_text(updated, encoding="utf-8")
    return {
        "ok": True,
        "path": str(target.resolve()),
        "replacements": replacements,
        "bytes": target.stat().st_size,
        "message": f"Updated {target.name} ({replacements} replacement(s)).",
    }


def file_info(path_str: str) -> dict[str, Any]:
    target = Path((path_str or "").strip().strip('"'))
    if not target.exists():
        return {"ok": False, "error": f"Path not found: {path_str}"}
    st = target.stat()
    info: dict[str, Any] = {
        "ok": True,
        "name": target.name,
        "path": str(target.resolve()),
        "kind": "dir" if target.is_dir() else "file",
        "size_bytes": int(st.st_size),
        "modified_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        "created_utc": datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat(),
    }
    if target.is_file() and target.suffix.lower() not in _BINARY_EXTS and st.st_size <= 2_000_000:
        try:
            info["line_count"] = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            pass
    return info
