"""Post-condition checks for tool actions.

A tool returning ``ok: true`` is not proof that the real-world effect happened.
This module turns tool results into an explicit verification state so the task
manager never marks work complete purely because a command was issued.

Each tool can register a verifier; these inspect the actual artifact (file
contents, hashes, archives, windows) rather than trusting the return value.

States:
  * ``verified``   - a concrete post-condition was observed (file exists, window found).
  * ``unverified`` - the tool succeeded but the effect could not be confirmed.
  * ``failed``     - the tool reported failure.

Verification is intentionally conservative and dependency-free.
"""

from __future__ import annotations

import hashlib
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from .retry import IDEMPOTENT_TOOLS

VerificationState = Literal["verified", "unverified", "failed"]

_WINDOW_TOOLS = frozenset({"control_window", "tile_windows", "click_ui_element", "type_text"})
_PATH_ARG_KEYS = ("destination", "dst", "dest", "target_path", "new_path", "path", "source", "src")


@dataclass
class ToolVerification:
    tool: str
    state: VerificationState
    detail: str = ""


@dataclass
class VerificationReport:
    results: list[ToolVerification] = field(default_factory=list)

    @property
    def verified(self) -> int:
        return sum(1 for r in self.results if r.state == "verified")

    @property
    def unverified(self) -> int:
        return sum(1 for r in self.results if r.state == "unverified")

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.state == "failed")

    @property
    def total(self) -> int:
        return len(self.results)

    def summary(self) -> str:
        return f"{self.verified}/{self.total} actions verified"

    def detail(self) -> str:
        parts = [f"{self.verified}/{self.total} actions verified"]
        if self.unverified:
            parts.append(f"{self.unverified} unconfirmed")
        if self.failed:
            parts.append(f"{self.failed} failed")
        return ", ".join(parts)


VerifierFn = Callable[[dict[str, Any], dict[str, Any]], ToolVerification]
_VERIFIERS: dict[str, VerifierFn] = {}


def register_verifier(*tool_names: str) -> Callable[[VerifierFn], VerifierFn]:
    """Register a verifier for one or more tool names."""

    def decorate(fn: VerifierFn) -> VerifierFn:
        for name in tool_names:
            _VERIFIERS[name] = fn
        return fn

    return decorate


def registered_verifiers() -> frozenset[str]:
    return frozenset(_VERIFIERS)


def _result_path(result: dict[str, Any], args: dict[str, Any] | None) -> str:
    for source in (result, args or {}):
        for key in _PATH_ARG_KEYS:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return None


def _hash(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


@register_verifier("write_file")
def _verify_write(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = _result_path(result, args)
    if not raw:
        return ToolVerification("write_file", "unverified", "No path available to confirm the write.")
    path = Path(raw)
    if not path.exists():
        return ToolVerification("write_file", "unverified", f"Path does not exist: {raw}")
    content = args.get("content")
    if isinstance(content, str):
        actual = _read_text(path) if path.is_file() else None
        if actual is None:
            return ToolVerification("write_file", "unverified", f"File exists but could not be read: {raw}")
        if actual != content.replace("\r\n", "\n"):
            return ToolVerification("write_file", "unverified", f"File content does not match the requested text: {raw}")
        return ToolVerification("write_file", "verified", f"Confirmed on disk with matching content: {raw}")
    return ToolVerification("write_file", "verified", f"Confirmed on disk: {raw}")


@register_verifier("edit_file")
def _verify_edit(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = _result_path(result, args)
    if not raw or not Path(raw).is_file():
        return ToolVerification("edit_file", "unverified", f"Edited file not found: {raw or '(no path)'}")
    path = Path(raw)
    text = _read_text(path)
    if text is None:
        return ToolVerification("edit_file", "unverified", f"File exists but could not be read: {raw}")
    old = args.get("old_text")
    new = args.get("new_text")
    if isinstance(new, str) and new and new not in text:
        return ToolVerification("edit_file", "unverified", f"New text is not present in {raw}")
    if isinstance(old, str) and old and old != new and old in text:
        return ToolVerification("edit_file", "unverified", f"Old text is still present in {raw}")
    return ToolVerification("edit_file", "verified", f"Edit confirmed in file: {raw}")


@register_verifier("copy_path")
def _verify_copy(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    src_raw = str(result.get("source") or args.get("source") or args.get("src") or "").strip()
    dst_raw = str(result.get("destination") or args.get("destination") or args.get("dst") or "").strip()
    if not dst_raw:
        return ToolVerification("copy_path", "unverified", "No destination available to confirm the copy.")
    dst = Path(dst_raw)
    if not dst.exists():
        return ToolVerification("copy_path", "unverified", f"Destination does not exist: {dst_raw}")
    if int(result.get("verified_files") or 0) > 0:
        return ToolVerification("copy_path", "verified", f"Tool hash-verified copied files at {dst_raw}")
    if src_raw:
        src = Path(src_raw)
        if src.is_file() and dst.is_file():
            src_hash, dst_hash = _hash(src), _hash(dst)
            if src_hash and dst_hash and src_hash != dst_hash:
                return ToolVerification("copy_path", "unverified", f"Source and destination differ: {dst_raw}")
            if src_hash and dst_hash:
                return ToolVerification("copy_path", "verified", f"Copied file matches source hash: {dst_raw}")
    return ToolVerification("copy_path", "verified", f"Destination exists: {dst_raw}")


@register_verifier("move_path")
def _verify_move(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    return _verify_source_gone("move_path", args, result)


@register_verifier("rename_path")
def _verify_rename(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    return _verify_source_gone("rename_path", args, result)


def _verify_source_gone(tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = _result_path(result, args)
    if not raw:
        return ToolVerification(tool_name, "unverified", "No destination available to confirm the move.")
    dst = Path(raw)
    if not dst.exists():
        return ToolVerification(tool_name, "unverified", f"Destination does not exist: {raw}")
    src_raw = str(result.get("source") or args.get("source") or args.get("src") or "").strip()
    if not src_raw and tool_name == "rename_path":
        src_raw = str(args.get("path") or args.get("old_path") or "").strip()
    if src_raw:
        src = Path(src_raw)
        if src.resolve() != dst.resolve() and src.exists():
            return ToolVerification(tool_name, "unverified", f"Source still exists after move: {src_raw}")
    return ToolVerification(tool_name, "verified", f"Destination exists and source is gone: {raw}")


@register_verifier("create_directory")
def _verify_mkdir(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = _result_path(result, args)
    if raw and Path(raw).is_dir():
        return ToolVerification("create_directory", "verified", f"Directory exists: {raw}")
    return ToolVerification("create_directory", "unverified", f"Directory not found: {raw or '(no path)'}")


@register_verifier("compress_archive")
def _verify_archive(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = str(result.get("path") or args.get("destination") or "").strip()
    if not raw:
        return ToolVerification("compress_archive", "unverified", "No archive path reported.")
    path = Path(raw)
    if not path.is_file() or path.stat().st_size == 0:
        return ToolVerification("compress_archive", "unverified", f"Archive missing or empty: {raw}")
    low = raw.lower()
    try:
        if low.endswith(".zip") and not zipfile.is_zipfile(path):
            return ToolVerification("compress_archive", "unverified", f"Not a readable zip archive: {raw}")
        if low.endswith((".tar", ".tar.gz", ".tgz")) and not tarfile.is_tarfile(path):
            return ToolVerification("compress_archive", "unverified", f"Not a readable tar archive: {raw}")
    except OSError as exc:
        return ToolVerification("compress_archive", "unverified", f"Archive check failed: {exc}")
    return ToolVerification("compress_archive", "verified", f"Archive exists and is readable: {raw}")


@register_verifier("extract_archive")
def _verify_extract(args: dict[str, Any], result: dict[str, Any]) -> ToolVerification:
    raw = str(result.get("path") or args.get("destination") or "").strip()
    if not raw or not Path(raw).is_dir():
        return ToolVerification("extract_archive", "unverified", f"Extraction folder not found: {raw or '(no path)'}")
    if int(result.get("extracted_files") or 0) <= 0:
        return ToolVerification("extract_archive", "unverified", "No files were extracted.")
    root = Path(raw)
    try:
        found = next((p for p in root.rglob("*") if p.is_file()), None)
    except OSError:
        found = None
    if found is None:
        return ToolVerification("extract_archive", "unverified", f"No extracted files found under {raw}")
    return ToolVerification("extract_archive", "verified", f"Extracted files confirmed under {raw}")


def _explicit(result: dict[str, Any], tool_name: str) -> ToolVerification | None:
    explicit = result.get("verified")
    if isinstance(explicit, bool):
        return ToolVerification(
            tool_name,
            "verified" if explicit else "unverified",
            "Reported by tool." if explicit else str(result.get("verify_error") or "Tool could not confirm the effect."),
        )
    return None


def verify_tool_result(
    tool_name: str,
    args: dict[str, Any] | None,
    result: Any,
) -> ToolVerification:
    if not isinstance(result, dict):
        return ToolVerification(tool_name, "unverified", "Tool returned no structured result.")
    if result.get("ok") is False:
        return ToolVerification(tool_name, "failed", str(result.get("error") or "Tool reported failure."))

    explicit = _explicit(result, tool_name)
    if explicit is not None:
        return explicit

    verifier = _VERIFIERS.get(tool_name)
    if verifier is not None:
        return verifier(args or {}, result)

    if tool_name == "launch_application":
        if result.get("window_title") or result.get("already_running"):
            return ToolVerification(tool_name, "verified", "Target window is present.")
        if result.get("launched") or result.get("url"):
            return ToolVerification(tool_name, "unverified", "Launched, but no window was confirmed.")
        return ToolVerification(tool_name, "unverified", "No launch target reported.")

    if tool_name == "open_url":
        if result.get("window_title"):
            return ToolVerification(tool_name, "verified", "Target window is present.")
        return ToolVerification(tool_name, "unverified", "URL opened, but no window was confirmed.")

    if tool_name in _WINDOW_TOOLS:
        if result.get("window") or result.get("window_title") or result.get("hwnd"):
            return ToolVerification(tool_name, "verified", "Window state confirmed.")
        return ToolVerification(tool_name, "unverified", "No window state reported.")

    if tool_name == "run_shell_command":
        code = result.get("returncode")
        suffix = f" (exit code {code})" if code is not None else ""
        return ToolVerification(
            tool_name,
            "unverified",
            f"Command finished{suffix}, but its effect was not independently verified.",
        )

    if tool_name in IDEMPOTENT_TOOLS:
        return ToolVerification(tool_name, "verified", "Read-only tool reported success.")

    return ToolVerification(tool_name, "unverified", "No verifier for this tool; effect not confirmed.")


def verify_tool_results(records: list[dict[str, Any]]) -> VerificationReport:
    """Build a report from ``{name, arguments, result}`` records."""
    report = VerificationReport()
    for record in records:
        report.results.append(
            verify_tool_result(
                str(record.get("name") or ""),
                record.get("arguments") or {},
                record.get("result"),
            )
        )
    return report
