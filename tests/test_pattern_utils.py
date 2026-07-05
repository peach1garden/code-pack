"""Test pattern utilities."""

from pathspec import PathSpec

from gitingest.utils.ignore_patterns import DEFAULT_IGNORE_PATTERNS
from gitingest.utils.pattern_utils import _parse_patterns, apply_gitignores_to_query, process_patterns


def test_process_patterns_empty_patterns() -> None:
    """Test ``process_patterns`` with empty patterns.

    Given empty ``include_patterns`` and ``exclude_patterns``:
    When ``process_patterns`` is called,
    Then ``include_patterns`` becomes ``None`` and ``DEFAULT_IGNORE_PATTERNS`` apply.
    """
    exclude_patterns, include_patterns = process_patterns(exclude_patterns="", include_patterns="")

    assert include_patterns is None
    assert exclude_patterns == DEFAULT_IGNORE_PATTERNS


def test_parse_patterns_valid() -> None:
    """Test ``_parse_patterns`` with valid comma-separated patterns.

    Given patterns like "*.py, *.md, docs/*":
    When ``_parse_patterns`` is called,
    Then it should return a set of parsed strings.
    """
    patterns = "*.py, *.md, docs/*"
    parsed_patterns = _parse_patterns(patterns)

    assert parsed_patterns == {"*.py", "*.md", "docs/*"}


def test_process_patterns_include_and_ignore_overlap() -> None:
    """Test ``process_patterns`` with overlapping patterns.

    Given include="*.py" and ignore={"*.py", "*.txt"}:
    When ``process_patterns`` is called,
    Then "*.py" should be removed from ignore patterns.
    """
    exclude_patterns, include_patterns = process_patterns(exclude_patterns={"*.py", "*.txt"}, include_patterns="*.py")

    assert include_patterns == {"*.py"}
    assert exclude_patterns is not None
    assert "*.py" not in exclude_patterns
    assert "*.txt" in exclude_patterns


def test_default_ignore_patterns_exclude_dev_index_files() -> None:
    """Generated ctags/cscope index files should be excluded by default."""
    spec = PathSpec.from_lines("gitwildmatch", DEFAULT_IGNORE_PATTERNS)

    assert spec.match_file(".vscode-ctags")
    assert spec.match_file("cscope.out")
    assert spec.match_file("main.c~")
    assert spec.match_file("tags")
    assert not spec.match_file("src/tags")


def test_apply_gitignores_to_query(tmp_path) -> None:
    """``apply_gitignores_to_query`` should merge rules from ``.gitignore``."""
    import uuid

    from gitingest.schemas.ingestion import IngestionQuery

    (tmp_path / ".gitignore").write_text("generated.txt\n", encoding="utf-8")
    query = IngestionQuery(id=uuid.uuid4(), local_path=tmp_path, slug="test")
    query.ignore_patterns = set()

    apply_gitignores_to_query(query)

    assert "generated.txt" in query.ignore_patterns


def test_format_ignore_patterns_for_repomix_expands_nested_globs() -> None:
    """Repomix needs ``**/`` prefixes to exclude nested dev artifacts."""
    from gitingest.utils.pattern_utils import format_ignore_patterns_for_repomix

    formatted = format_ignore_patterns_for_repomix({".vscode-ctags", "*.out", "vendor/x"})

    assert "**/.vscode-ctags" in formatted
    assert "**/*.out" in formatted
    assert "**/vendor/x" in formatted
