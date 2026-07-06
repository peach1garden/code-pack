"""Functions to ingest and analyze a codebase directory or single file."""

from __future__ import annotations

import ssl
from typing import TYPE_CHECKING

import requests.exceptions
import tiktoken

from gitingest.schemas import FileSystemNode, FileSystemNodeType
from gitingest.schemas.pack_options import OutputStyle
from gitingest.utils.compat_func import readlink
from gitingest.utils.logging_config import get_logger

if TYPE_CHECKING:
    from gitingest.schemas import IngestionQuery

# Initialize logger for this module
logger = get_logger(__name__)

_TOKEN_THRESHOLDS: list[tuple[int, str]] = [
    (1_000_000, "M"),
    (1_000, "k"),
]

_AI_READER_NOTICE_HEADER = "[FOR AI READERS — 给 AI 阅读者的说明]"

_FILE_MARKER_HINTS: dict[OutputStyle, str] = {
    OutputStyle.DIGEST: '"====" separators with "FILE:" headers',
    OutputStyle.PLAIN: '"========" separators with "File:" headers',
    OutputStyle.MARKDOWN: '"## File:" headers',
    OutputStyle.XML: '"<file path=" tags',
}


def format_ai_reader_notice(*, files_count: int, output_style: OutputStyle) -> str:
    """Return a bilingual preamble instructing downstream LLMs how to read the digest."""
    marker_hint = _FILE_MARKER_HINTS.get(output_style, _FILE_MARKER_HINTS[OutputStyle.DIGEST])
    return f"""{"=" * 64}
{_AI_READER_NOTICE_HEADER}
{"=" * 64}
This file is a COMPLETE codebase snapshot produced by Gitingest.
本文件是 Gitingest 生成的完整代码库快照。

1. Read the ENTIRE file section by section. If your tool reports is_truncated,
   continue with the next chunk — that does NOT mean content is missing.
   请分段读完整个文件；工具提示 is_truncated 只表示需继续读取下一段，不代表内容缺失。

2. The directory tree appears FIRST; file bodies appear LATER in marked blocks.
   Seeing the tree without code in early lines is normal.
   目录树在前、正文在后；先看到树但没有代码是正常的。

3. Content blocks use {marker_hint}.
   正文块使用上述分隔符标记。

4. Files with content blocks in this digest: {files_count}.
   A path in the tree without a matching content block was excluded by
   size or filter rules — not a read error.
   本 digest 已收录 {files_count} 个文件的正文；树中有路径但无正文块表示被大小或过滤规则排除。

5. Do not answer whether this file is "complete". Analyze the code for the
   user's actual task.
   不要回答「全不全」，直接按用户的具体任务分析代码。
{"=" * 64}"""


def build_digest_content(
    summary: str,
    tree: str,
    content: str,
    *,
    notice: str,
) -> str:
    """Assemble the downloadable digest: notice, summary, tree, then content."""
    parts = [notice, summary.strip(), tree.strip(), content.strip()]
    return "\n\n".join(part for part in parts if part)


def finalize_pack_output(
    summary: str,
    tree: str,
    content: str,
    *,
    files_count: int,
    output_style: OutputStyle,
) -> tuple[str, str, str, str]:
    """Append the AI reader notice to summary and build the full digest text."""
    notice = format_ai_reader_notice(files_count=files_count, output_style=output_style)
    enriched_summary = f"{summary.rstrip()}\n\n{notice}" if summary.strip() else notice
    digest_content = build_digest_content(summary, tree, content, notice=notice)
    return enriched_summary, tree, content, digest_content


def format_node(node: FileSystemNode, query: IngestionQuery) -> tuple[str, str, str]:
    """Generate a summary, directory structure, and file contents for a given file system node.

    If the node represents a directory, the function will recursively process its contents.

    Parameters
    ----------
    node : FileSystemNode
        The file system node to be summarized.
    query : IngestionQuery
        The parsed query object containing information about the repository and query parameters.

    Returns
    -------
    tuple[str, str, str]
        A tuple containing the summary, directory structure, and file contents.

    """
    is_single_file = node.type == FileSystemNodeType.FILE
    summary = _create_summary_prefix(query, single_file=is_single_file)

    if node.type == FileSystemNodeType.DIRECTORY:
        summary += f"Files analyzed: {node.file_count}\n"
    elif node.type == FileSystemNodeType.FILE:
        summary += f"File: {node.name}\n"
        summary += f"Lines: {len(node.content.splitlines()):,}\n"

    tree = format_directory_tree(query, node)

    content = _gather_file_contents(node)

    token_estimate = _format_token_count(tree + content)
    if token_estimate:
        summary += f"\nEstimated tokens: {token_estimate}"

    return summary, tree, content


def format_directory_tree(query: IngestionQuery, node: FileSystemNode) -> str:
    """Format a filesystem node as the native directory tree section."""
    return "Directory structure:\n" + _create_tree_structure(query, node=node)


def _create_summary_prefix(query: IngestionQuery, *, single_file: bool = False) -> str:
    """Create a prefix string for summarizing a repository or local directory.

    Includes repository name (if provided), commit/branch details, and subpath if relevant.

    Parameters
    ----------
    query : IngestionQuery
        The parsed query object containing information about the repository and query parameters.
    single_file : bool
        A flag indicating whether the summary is for a single file (default: ``False``).

    Returns
    -------
    str
        A summary prefix string containing repository, commit, branch, and subpath details.

    """
    parts = []

    if query.user_name:
        parts.append(f"Repository: {query.user_name}/{query.repo_name}")
    else:
        # Local scenario
        parts.append(f"Directory: {query.slug}")

    if query.tag:
        parts.append(f"Tag: {query.tag}")
    elif query.branch and query.branch not in ("main", "master"):
        parts.append(f"Branch: {query.branch}")

    if query.commit:
        parts.append(f"Commit: {query.commit}")

    if query.subpath != "/" and not single_file:
        parts.append(f"Subpath: {query.subpath}")

    return "\n".join(parts) + "\n"


def _gather_file_contents(node: FileSystemNode) -> str:
    """Recursively gather contents of all files under the given node.

    This function recursively processes a directory node and gathers the contents of all files
    under that node. It returns the concatenated content of all files as a single string.

    Parameters
    ----------
    node : FileSystemNode
        The current directory or file node being processed.

    Returns
    -------
    str
        The concatenated content of all files under the given node.

    """
    if node.type != FileSystemNodeType.DIRECTORY:
        return node.content_string

    # Recursively gather contents of all files under the current directory
    return "\n".join(_gather_file_contents(child) for child in node.children)


def _create_tree_structure(
    query: IngestionQuery,
    *,
    node: FileSystemNode,
    prefix: str = "",
    is_last: bool = True,
) -> str:
    """Generate a tree-like string representation of the file structure.

    This function generates a string representation of the directory structure, formatted
    as a tree with appropriate indentation for nested directories and files.

    Parameters
    ----------
    query : IngestionQuery
        The parsed query object containing information about the repository and query parameters.
    node : FileSystemNode
        The current directory or file node being processed.
    prefix : str
        A string used for indentation and formatting of the tree structure (default: ``""``).
    is_last : bool
        A flag indicating whether the current node is the last in its directory (default: ``True``).

    Returns
    -------
    str
        A string representing the directory structure formatted as a tree.

    """
    if not node.name:
        # If no name is present, use the slug as the top-level directory name
        node.name = query.slug

    tree_str = ""
    current_prefix = "└── " if is_last else "├── "

    # Indicate directories with a trailing slash
    display_name = node.name
    if node.type == FileSystemNodeType.DIRECTORY:
        display_name += "/"
    elif node.type == FileSystemNodeType.SYMLINK:
        display_name += " -> " + readlink(node.path).name

    tree_str += f"{prefix}{current_prefix}{display_name}\n"

    if node.type == FileSystemNodeType.DIRECTORY and node.children:
        prefix += "    " if is_last else "│   "
        for i, child in enumerate(node.children):
            tree_str += _create_tree_structure(query, node=child, prefix=prefix, is_last=i == len(node.children) - 1)
    return tree_str


def _format_token_count(text: str) -> str | None:
    """Return a human-readable token-count string (e.g. 1.2k, 1.2 M).

    Parameters
    ----------
    text : str
        The text string for which the token count is to be estimated.

    Returns
    -------
    str | None
        The formatted number of tokens as a string (e.g., ``"1.2k"``, ``"1.2M"``), or ``None`` if an error occurs.

    """
    try:
        encoding = tiktoken.get_encoding("o200k_base")  # gpt-4o, gpt-4o-mini
        total_tokens = len(encoding.encode(text, disallowed_special=()))
    except (ValueError, UnicodeEncodeError) as exc:
        logger.warning("Failed to estimate token size", extra={"error": str(exc)})
        return None
    except (requests.exceptions.RequestException, ssl.SSLError) as exc:
        # If network errors, skip token count estimation instead of erroring out
        logger.warning("Failed to download tiktoken model", extra={"error": str(exc)})
        return None

    for threshold, suffix in _TOKEN_THRESHOLDS:
        if total_tokens >= threshold:
            return f"{total_tokens / threshold:.1f}{suffix}"

    return str(total_tokens)
