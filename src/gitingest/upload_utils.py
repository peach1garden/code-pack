"""Safe extraction utilities for uploaded archives."""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

_DEFAULT_ZIP_MAX_FILES = 10_000
ZIP_MAX_PATH_LENGTH = 200
ZIP_MAX_COMPRESSION_RATIO = 100


def zip_max_uncompressed_bytes() -> int:
    """Return max allowed uncompressed upload size (bytes)."""
    mb = int(os.getenv("ZIP_MAX_UNCOMPRESSED_MB", "100"))
    return max(1, mb) * 1024 * 1024


def zip_max_files() -> int:
    """Return max allowed file count for uploaded folders and ZIP archives."""
    return max(1, int(os.getenv("ZIP_MAX_FILES", str(_DEFAULT_ZIP_MAX_FILES))))


def humanize_upload_error(message: str) -> str:
    """Map upload guard errors to user-facing Chinese messages."""
    lower = message.lower()
    max_bytes = zip_max_uncompressed_bytes()
    max_mb = max_bytes // (1024 * 1024)

    if "uncompressed size exceeds" in lower or "uploaded folder exceeds" in lower:
        return f"上传内容解压后总大小超过 {max_mb} MB 限制，请删除大文件、排除 node_modules/.git 后重试。"
    if "too many files" in lower or "too many uploaded files" in lower:
        return f"文件数量超过上限（最多 {zip_max_files()} 个）。"
    if "maximum number of files is" in lower:
        return (
            f"浏览器上传的文件数超过服务端 multipart 限制（当前配置最多 {zip_max_files()} 个）。"
            " 请排除 node_modules/.git 后重试，或改用 ZIP 上传。"
        )
    if "unsafe path" in lower:
        return "压缩包或文件夹路径不安全，请检查是否包含非法路径。"
    if "compression ratio" in lower:
        return "压缩包疑似 zip bomb，已拒绝解压。"
    if "no files received" in lower:
        return "未收到任何文件，请重新选择 ZIP 或文件夹。"
    return message


class UnsafeArchiveError(ValueError):
    """Raised when an uploaded archive fails security checks."""


def _normalize_relative_path(relative_path: str) -> str:
    return relative_path.replace("\\", "/").lstrip("/")


def _is_safe_relative_path(relative_path: str) -> bool:
    """Return True when *relative_path* stays inside the upload destination."""
    normalized = _normalize_relative_path(relative_path)
    if not normalized:
        return False
    # Block Windows drive-letter paths such as C:/tmp/evil.txt
    if len(normalized) >= 2 and normalized[1] == ":":
        return False
    if normalized.startswith("//"):
        return False
    parts = Path(normalized).parts
    if ".." in parts:
        return False
    return len(normalized) <= ZIP_MAX_PATH_LENGTH


def _resolve_upload_target(destination: Path, relative_path: str) -> Path:
    """Resolve a safe target path that cannot escape *destination*."""
    normalized = _normalize_relative_path(relative_path)
    if not _is_safe_relative_path(normalized):
        msg = f"Unsafe upload path: {relative_path!r}"
        raise UnsafeArchiveError(msg)

    destination_resolved = destination.resolve()
    target = (destination_resolved / normalized).resolve()
    try:
        target.relative_to(destination_resolved)
    except ValueError as exc:
        msg = f"Unsafe upload path escapes destination: {relative_path!r}"
        raise UnsafeArchiveError(msg) from exc
    return target


def safe_extract_zip(archive_path: Path, destination: Path) -> Path:
    """Extract a ZIP archive with path-traversal and zip-bomb guards."""
    destination.mkdir(parents=True, exist_ok=True)
    total_uncompressed = 0

    with zipfile.ZipFile(archive_path) as zf:
        members = [info for info in zf.infolist() if not info.is_dir()]
        if len(members) > zip_max_files():
            msg = f"ZIP contains too many files (max {zip_max_files()})"
            raise UnsafeArchiveError(msg)

        for info in members:
            if not _is_safe_relative_path(info.filename):
                msg = f"Unsafe path in ZIP: {info.filename!r}"
                raise UnsafeArchiveError(msg)

            if info.file_size > 0 and info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > ZIP_MAX_COMPRESSION_RATIO:
                    msg = f"Suspicious compression ratio in {info.filename!r}"
                    raise UnsafeArchiveError(msg)

            total_uncompressed += info.file_size
            max_bytes = zip_max_uncompressed_bytes()
            if total_uncompressed > max_bytes:
                msg = f"ZIP uncompressed size exceeds {max_bytes} bytes"
                raise UnsafeArchiveError(msg)

        for info in members:
            target = _resolve_upload_target(destination, info.filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    extracted_dirs = [path for path in destination.iterdir() if path.is_dir()]
    if len(extracted_dirs) == 1 and len(list(destination.iterdir())) == 1:
        return extracted_dirs[0]
    return destination


def save_uploaded_files(file_paths: list[tuple[str, bytes]], destination: Path) -> Path:
    """Write uploaded folder files preserving relative paths."""
    destination.mkdir(parents=True, exist_ok=True)
    if len(file_paths) > zip_max_files():
        msg = f"Too many uploaded files (max {zip_max_files()})"
        raise UnsafeArchiveError(msg)

    total_size = 0
    for relative_path, payload in file_paths:
        target = _resolve_upload_target(destination, relative_path)

        total_size += len(payload)
        max_bytes = zip_max_uncompressed_bytes()
        if total_size > max_bytes:
            msg = f"Uploaded folder exceeds {max_bytes} bytes"
            raise UnsafeArchiveError(msg)

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)

    return destination


def cleanup_path(path: Path) -> None:
    """Remove a temporary upload directory."""
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
