"""Collect per-file metadata for ingest and repack responses."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import tiktoken

from gitingest.schemas import FileSystemNode, FileSystemNodeType

if TYPE_CHECKING:
    from server.models import FileEntry

_TOP_FILES_LIMIT = 10

_XML_FILE_RE = re.compile(r'<file path="([^"]+)">(.*?)</file>', re.DOTALL)
_MD_FILE_RE = re.compile(r"^## File: (.+?)$", re.MULTILINE)
_PLAIN_FILE_RE = re.compile(r"^={10,}\nFile: (.+?)\n={10,}", re.MULTILINE)


def _estimate_tokens(text: str) -> int:
    try:
        encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(text))
    except Exception:  # noqa: BLE001
        return max(1, len(text) // 4)


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/")


def collect_files_from_tree(node: FileSystemNode) -> list[FileEntry]:
    """Walk a filesystem tree and build file entries with size estimates."""
    from server.models import FileEntry

    entries: list[FileEntry] = []

    def walk(current: FileSystemNode) -> None:
        if current.type == FileSystemNodeType.FILE:
            try:
                content = current.content
            except ValueError:
                content = ""
            if content.startswith("[") and content.endswith("]"):
                chars = current.size
                tokens = _estimate_tokens(" " * min(chars, 4000))
            else:
                chars = len(content)
                tokens = _estimate_tokens(content)
            entries.append(
                FileEntry(
                    path=_normalize_path(current.path_str),
                    chars=chars,
                    tokens=tokens,
                    selected=False,
                ),
            )
            return
        for child in current.children:
            walk(child)

    walk(node)
    entries.sort(key=lambda item: item.path)
    return entries


def parse_repomix_file_metrics(packed_text: str, style: str) -> list[FileEntry]:
    """Extract per-file character counts from Repomix packed output."""
    from server.models import FileEntry

    entries: list[FileEntry] = []
    style_key = style.lower()

    if style_key == "xml":
        for match in _XML_FILE_RE.finditer(packed_text):
            body = match.group(2)
            entries.append(
                FileEntry(
                    path=_normalize_path(match.group(1)),
                    chars=len(body),
                    tokens=_estimate_tokens(body),
                    selected=False,
                ),
            )
    elif style_key == "markdown":
        paths = _MD_FILE_RE.findall(packed_text)
        for path in paths:
            entries.append(FileEntry(path=_normalize_path(path), chars=None, tokens=None, selected=False))
    else:
        for match in _PLAIN_FILE_RE.finditer(packed_text):
            start = match.end()
            next_match = _PLAIN_FILE_RE.search(packed_text, start)
            end = next_match.start() if next_match else len(packed_text)
            body = packed_text[start:end].strip()
            entries.append(
                FileEntry(
                    path=_normalize_path(match.group(1)),
                    chars=len(body),
                    tokens=_estimate_tokens(body),
                    selected=False,
                ),
            )

    if not entries and packed_text.strip():
        entries.append(FileEntry(path="(packed output)", chars=len(packed_text), tokens=_estimate_tokens(packed_text)))

    return entries


def compute_top_files(files: list[FileEntry], limit: int = _TOP_FILES_LIMIT) -> list[FileEntry]:
    """Return the largest files by character count."""
    ranked = sorted(
        files,
        key=lambda item: (item.chars or 0, item.tokens or 0),
        reverse=True,
    )
    return ranked[:limit]


# Full ANSI/VT100 escape sequences (colors, cursor, erase, etc.).
_ANSI_ESCAPE_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_SECURITY_HEADER_RE = re.compile(r"^🔎?\s*security check:\s*$", re.IGNORECASE)
_PROGRESS_LINE_RE = re.compile(r"running security check|\(\d+/\d+\)", re.IGNORECASE)
_COUNT_DETECTION_RE = re.compile(r"(\d+)\s+suspicious file\(s\) detected", re.IGNORECASE)
_GENERIC_EXCLUDE_ONLY_RE = re.compile(
    r"^these files have been excluded from the output\.?$",
    re.IGNORECASE,
)
_STANDALONE_ALERT_RE = re.compile(
    r"can contain sensitive|\.env files were found",
    re.IGNORECASE,
)
_FILE_LIST_ITEM_RE = re.compile(r"^[-•*]\s+(.+)$")


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text)


def _normalize_cli_lines(cli_output: str) -> list[str]:
    """Split CLI output into logical lines (handles ``\\r`` progress rewrites)."""
    plain = _strip_ansi(cli_output)
    lines: list[str] = []
    for raw_line in re.split(r"[\r\n]+", plain):
        line = raw_line.strip()
        if line:
            lines.append(line)
    return lines


def _should_skip_security_line(line: str) -> bool:
    lower = line.lower()
    if "no suspicious" in lower:
        return True
    if _PROGRESS_LINE_RE.search(line):
        return True
    if _GENERIC_EXCLUDE_ONLY_RE.match(line):
        return True
    return bool(_SECURITY_HEADER_RE.match(line))


def _humanize_security_alert(line: str) -> str:
    """Convert Repomix security CLI text to concise Chinese for the UI."""
    stripped = line.strip()
    count_match = _COUNT_DETECTION_RE.search(stripped)
    if count_match:
        return f"检测到 {count_match.group(1)} 个可疑文件，已从输出中排除。"
    file_match = _FILE_LIST_ITEM_RE.match(stripped)
    if file_match:
        return f"已排除：{file_match.group(1).strip()}"
    if _STANDALONE_ALERT_RE.search(stripped):
        return "发现可能含敏感信息的文件（如 .env），已从输出中排除。"
    return stripped


def parse_repomix_security_alerts(cli_output: str) -> list[str]:
    """Parse Repomix CLI stderr for suspicious-file security messages."""
    alerts: list[str] = []
    pending_header: str | None = None
    pending_files: list[str] = []

    def flush_pending() -> None:
        nonlocal pending_header, pending_files
        if pending_header and _STANDALONE_ALERT_RE.search(pending_header):
            alerts.append(_humanize_security_alert(pending_header))
        elif pending_header and _COUNT_DETECTION_RE.search(pending_header):
            alerts.append(_humanize_security_alert(pending_header))
        for file_line in pending_files:
            alerts.append(_humanize_security_alert(file_line))
        pending_header = None
        pending_files = []

    for line in _normalize_cli_lines(cli_output):
        if _should_skip_security_line(line):
            flush_pending()
            continue

        if _STANDALONE_ALERT_RE.search(line):
            flush_pending()
            alerts.append(_humanize_security_alert(line))
            continue

        if _COUNT_DETECTION_RE.search(line):
            flush_pending()
            pending_header = line
            continue

        file_match = _FILE_LIST_ITEM_RE.match(line)
        if file_match:
            pending_files.append(line)
            continue

    flush_pending()
    return alerts
