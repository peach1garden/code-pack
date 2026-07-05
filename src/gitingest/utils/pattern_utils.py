"""Pattern utilities for the Gitingest package."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Iterable

from gitingest.utils.ignore_patterns import DEFAULT_IGNORE_PATTERNS, load_ignore_patterns

if TYPE_CHECKING:
    from gitingest.schemas.ingestion import IngestionQuery

_PATTERN_SPLIT_RE = re.compile(r"[,\s]+")


def process_patterns(
    exclude_patterns: str | set[str] | None = None,
    include_patterns: str | set[str] | None = None,
) -> tuple[set[str], set[str] | None]:
    """Process include and exclude patterns.

    Parameters
    ----------
    exclude_patterns : str | set[str] | None
        Exclude patterns to process.
    include_patterns : str | set[str] | None
        Include patterns to process.

    Returns
    -------
    tuple[set[str], set[str] | None]
        A tuple containing the processed ignore patterns and include patterns.

    """
    # Combine default ignore patterns + custom patterns
    ignore_patterns_set = DEFAULT_IGNORE_PATTERNS.copy()
    if exclude_patterns:
        ignore_patterns_set.update(_parse_patterns(exclude_patterns))

    # Process include patterns and override ignore patterns accordingly
    if include_patterns:
        parsed_include = _parse_patterns(include_patterns)
        # Override ignore patterns with include patterns
        ignore_patterns_set = set(ignore_patterns_set) - set(parsed_include)
    else:
        parsed_include = None

    return ignore_patterns_set, parsed_include


def apply_gitignores_to_query(query: IngestionQuery) -> None:
    """Merge ``.gitignore`` and ``.gitingestignore`` rules into ``query.ignore_patterns``."""
    for filename in (".gitignore", ".gitingestignore"):
        query.ignore_patterns.update(load_ignore_patterns(query.local_path, filename=filename))


def format_ignore_patterns_for_repomix(patterns: set[str]) -> str:
    """Expand gitwildmatch patterns so Repomix ``--ignore`` matches nested paths.

    Repomix glob matching differs from gitwildmatch: bare patterns like ``.vscode-ctags``
    or ``*.out`` only match at the repository root unless prefixed with ``**/``.
    """
    expanded: set[str] = set()
    for pattern in patterns:
        if pattern.startswith("!"):
            continue
        expanded.add(pattern)
        if pattern.startswith("**/"):
            continue
        if pattern.startswith("/"):
            trimmed = pattern.lstrip("/")
            if trimmed:
                expanded.add(f"**/{trimmed}")
            continue
        if "/" in pattern:
            expanded.add(f"**/{pattern}")
            continue
        expanded.add(f"**/{pattern}")
    return ",".join(sorted(expanded))


def _parse_patterns(patterns: str | Iterable[str]) -> set[str]:
    """Normalize a collection of file or directory patterns.

    Parameters
    ----------
    patterns : str | Iterable[str]
        One pattern string or an iterable of pattern strings. Each pattern may contain multiple comma- or
        whitespace-separated sub-patterns, e.g. "src/*, tests *.md".

    Returns
    -------
    set[str]
        Normalized patterns with Windows back-slashes converted to forward-slashes and duplicates removed.

    """
    # Treat a lone string as the iterable [string]
    if isinstance(patterns, str):
        patterns = [patterns]

    # Flatten, split on commas/whitespace, strip empties, normalise slashes
    return {
        part.replace("\\", "/")
        for pat in patterns
        for part in _PATTERN_SPLIT_RE.split(pat.strip())
        if part  # discard empty tokens
    }
