"""Bridge to Repomix CLI for advanced repository packing."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import tiktoken

from gitingest.file_metadata import parse_repomix_security_alerts
from gitingest.utils.logging_config import get_logger

if TYPE_CHECKING:
    from gitingest.schemas.pack_options import PackOptions

logger = get_logger(__name__)

_REPOMIX_STYLE_EXTENSIONS = {
    "xml": ".xml",
    "markdown": ".md",
    "plain": ".txt",
}


class RepomixBridgeError(RuntimeError):
    """Raised when Repomix CLI execution or output parsing fails."""


def build_repomix_argv(local_path: Path, output_path: Path, pack_options: PackOptions) -> list[str]:
    """Build Repomix CLI arguments from pack options."""
    if not pack_options.needs_repomix_engine():
        msg = "Repomix bridge requires advanced pack options"
        raise ValueError(msg)

    argv = [
        str(local_path),
        "--output",
        str(output_path),
        "--style",
        pack_options.repomix_style(),
    ]

    if pack_options.compress:
        argv.append("--compress")
    if pack_options.remove_comments:
        argv.append("--remove-comments")
    if pack_options.remove_empty_lines:
        argv.append("--remove-empty-lines")
    if pack_options.show_line_numbers:
        argv.append("--output-show-line-numbers")
    if pack_options.output_parsable:
        argv.append("--parsable-style")
    if not pack_options.file_summary:
        argv.append("--no-file-summary")
    if not pack_options.directory_structure:
        argv.append("--no-directory-structure")
    if pack_options.include_patterns.strip():
        argv.extend(["--include", pack_options.include_patterns.strip()])
    if pack_options.ignore_patterns.strip():
        argv.extend(["--ignore", pack_options.ignore_patterns.strip()])

    return argv


def _repomix_command_prefix() -> list[str]:
    command = os.getenv("REPOMIX_COMMAND", "npx repomix")
    return command.split()


def _resolve_command_prefix(prefix: list[str]) -> list[str]:
    """Resolve the executable path for subprocess (needed for ``npx.cmd`` on Windows)."""
    if not prefix:
        return prefix
    executable = shutil.which(prefix[0])
    if executable:
        return [executable, *prefix[1:]]
    return prefix


def _run_repomix_sync(command: list[str]) -> tuple[int, str, str]:
    """Run Repomix CLI synchronously (works under any asyncio event loop)."""
    resolved = _resolve_command_prefix(command)
    timeout = _repomix_timeout_sec()
    try:
        run_env = {
            **os.environ,
            "NO_COLOR": "1",
            "FORCE_COLOR": "0",
            "CI": "1",
            "TERM": "dumb",
        }
        if sys.platform == "win32":
            # ``npx``/``npm`` shims are ``.cmd`` files; shell mode is the reliable path on Windows.
            completed = subprocess.run(
                subprocess.list2cmdline(resolved),
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
                env=run_env,
            )
        else:
            completed = subprocess.run(
                resolved,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
                env=run_env,
            )
    except FileNotFoundError as exc:
        msg = (
            "Repomix command not found. Install Node.js 22+ and run "
            "`npm install -g repomix`, or set REPOMIX_COMMAND."
        )
        raise RepomixBridgeError(msg) from exc
    except subprocess.TimeoutExpired as exc:
        msg = f"Repomix timed out after {timeout:.0f}s"
        raise RepomixBridgeError(msg) from exc

    return completed.returncode, completed.stdout or "", completed.stderr or ""


def _repomix_timeout_sec() -> float:
    return float(os.getenv("REPOMIX_TIMEOUT_SEC", "300"))


def _fallback_to_native() -> bool:
    return os.getenv("REPOMIX_FALLBACK_NATIVE", "false").lower() == "true"


def should_fallback_to_native() -> bool:
    """Whether Repomix failures should fall back to native ingest."""
    return _fallback_to_native()


def _resolve_target_path(local_path: Path, subpath: str) -> Path:
    normalized = subpath.strip("/")
    if not normalized:
        return local_path
    target = local_path / normalized
    if not target.exists():
        msg = f"Subpath {subpath!r} not found under cloned repository"
        raise RepomixBridgeError(msg)
    return target


def _estimate_tokens(text: str) -> str:
    try:
        encoding = tiktoken.get_encoding("cl100k_base")
        count = len(encoding.encode(text))
    except Exception:  # noqa: BLE001
        count = len(text) // 4
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


_PLAIN_DIR_SECTION_RE = re.compile(
    r"={10,}\s*\nDirectory Structure\s*\n={10,}\s*\n",
    re.IGNORECASE,
)
_PLAIN_FILES_SECTION_RE = re.compile(
    r"\n={10,}\s*\nFiles\s*\n={10,}\s*\n",
    re.IGNORECASE,
)
_PLAIN_FILE_ENTRY_RE = re.compile(r"\n={8,}\s*\nFile: ", re.MULTILINE)
_MD_DIR_SECTION_RE = re.compile(r"^# Directory Structure\s*$", re.MULTILINE | re.IGNORECASE)
_MD_FILES_SECTION_RE = re.compile(r"^# Files\s*$", re.MULTILINE | re.IGNORECASE)
_MD_FILE_ENTRY_RE = re.compile(r"^## File: ", re.MULTILINE)


def _find_content_start_plain(text: str, after: int) -> int:
    files_match = _PLAIN_FILES_SECTION_RE.search(text, after)
    if files_match:
        return files_match.start()
    file_match = _PLAIN_FILE_ENTRY_RE.search(text, after)
    if file_match:
        return file_match.start()
    return len(text)


def _find_content_start_markdown(text: str, after: int) -> int:
    files_match = _MD_FILES_SECTION_RE.search(text, after)
    if files_match:
        return files_match.start()
    file_match = _MD_FILE_ENTRY_RE.search(text, after)
    if file_match:
        return file_match.start()
    return len(text)


def _find_content_start_legacy(text: str, after: int) -> int:
    for marker in ("\nFiles:\n", "\nFiles\n", "\n# Files\n"):
        idx = text.find(marker, after)
        if idx != -1:
            return idx
    return len(text)


def _locate_tree_region(text: str) -> tuple[int, int] | None:
    """Return slice indices ``[start:end)`` for the directory tree section."""
    plain_match = _PLAIN_DIR_SECTION_RE.search(text)
    if plain_match:
        return plain_match.start(), _find_content_start_plain(text, plain_match.end())

    xml_open = text.lower().find("<directory_structure>")
    if xml_open != -1:
        xml_close = text.lower().find("</directory_structure>", xml_open)
        if xml_close != -1:
            content_start = xml_close + len("</directory_structure>")
            file_match = re.search(r"<file\s+path=", text[content_start:], re.IGNORECASE)
            if file_match:
                content_start += file_match.start()
            return xml_open, content_start

    md_match = _MD_DIR_SECTION_RE.search(text)
    if md_match:
        return md_match.start(), _find_content_start_markdown(text, md_match.end())

    for marker in ("Directory structure:", "Directory Structure:"):
        idx = text.find(marker)
        if idx != -1:
            return idx, _find_content_start_legacy(text, idx + len(marker))

    return None


def _split_repomix_output(text: str) -> tuple[str, str, str]:
    """Split Repomix output into summary, tree, and content sections."""
    tree_region = _locate_tree_region(text)
    if tree_region is None:
        summary = f"Repomix pack complete.\nEstimated tokens: {_estimate_tokens(text)}"
        return summary, "", text

    tree_start, content_start = tree_region
    summary = text[:tree_start].strip()
    if not summary:
        summary = f"Repomix pack complete.\nEstimated tokens: {_estimate_tokens(text)}"
    else:
        summary += f"\nEstimated tokens: {_estimate_tokens(text)}"

    tree = text[tree_start:content_start].strip()
    content = text[content_start:].strip()
    return summary, tree, content


async def _run_repomix_subprocess(argv: list[str]) -> str:
    command = _repomix_command_prefix() + argv
    logger.info("Running Repomix", extra={"command": " ".join(command)})

    returncode, stdout_text, stderr_text = await asyncio.to_thread(_run_repomix_sync, command)

    if returncode != 0:
        err_text = stderr_text.strip() or stdout_text.strip()
        msg = f"Repomix failed (exit {returncode}): {err_text or 'unknown error'}"
        raise RepomixBridgeError(msg)

    if stdout_text and stderr_text:
        return f"{stdout_text}\n{stderr_text}"
    return stdout_text or stderr_text


async def repomix_pack(
    local_path: Path,
    pack_options: PackOptions,
    *,
    subpath: str = "/",
) -> tuple[str, str, str, list[str]]:
    """Pack a cloned repository directory using Repomix CLI.

    Returns
    -------
    tuple[str, str, str, list[str]]
        Summary, directory tree, file content sections, and security alerts.
    """
    target_path = _resolve_target_path(local_path, subpath)
    extension = _REPOMIX_STYLE_EXTENSIONS[pack_options.repomix_style()]

    with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as tmp:
        output_path = Path(tmp.name)

    try:
        argv = build_repomix_argv(target_path, output_path, pack_options)
        stderr_text = await _run_repomix_subprocess(argv)

        if not output_path.exists():
            msg = f"Repomix did not produce output file: {output_path}"
            raise RepomixBridgeError(msg)

        packed_text = output_path.read_text(encoding="utf-8")
        if not packed_text.strip():
            msg = "Repomix produced empty output"
            raise RepomixBridgeError(msg)

        summary, tree, content = _split_repomix_output(packed_text)
        security_alerts = parse_repomix_security_alerts(stderr_text)
        return summary, tree, content, security_alerts
    finally:
        output_path.unlink(missing_ok=True)
