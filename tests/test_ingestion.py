"""Tests for the ``query_ingestion`` module.

These tests validate directory scanning, file content extraction, notebook handling, and the overall ingestion logic,
including filtering patterns and subpaths.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, TypedDict

import pytest

from gitingest.ingestion import ingest_query
from gitingest.schemas import FileSystemNode, FileSystemNodeType

if TYPE_CHECKING:
    from pathlib import Path

    from gitingest.query_parser import IngestionQuery


def test_utf8_chinese_comments_in_python_file(tmp_path: Path) -> None:
    """Regression: UTF-8 Chinese comments must not become Latin-1 mojibake."""
    source = tmp_path / "agent.py"
    source.write_bytes(
        b"# \xe6\x95\xb4\xe4\xb8\xaaAgent\xe6\x99\xba\xe8\x83\xbd\xe4\xbd\x93\n"
        b"def log_before_model(): pass\n",
    )

    node = FileSystemNode(
        name=source.name,
        type=FileSystemNodeType.FILE,
        path_str=source.name,
        path=source,
    )

    assert "整个Agent" in node.content
    assert "æ" not in node.content


def test_utf16_python_file_is_read_as_text(tmp_path: Path) -> None:
    """UTF-16 source files should be packed as text, not reported as binary."""
    source = tmp_path / "agent_tools.py"
    source.write_text("print('hello')\n", encoding="utf-16")

    node = FileSystemNode(
        name=source.name,
        type=FileSystemNodeType.FILE,
        path_str=source.name,
        path=source,
    )

    assert "[Binary file]" not in node.content
    assert "print('hello')" in node.content


def test_nul_heavy_file_is_reported_as_binary(tmp_path: Path) -> None:
    """Files dominated by NUL bytes should still be reported as binary."""
    binary_file = tmp_path / "image.bin"
    binary_file.write_bytes(b"\x00" * 80 + b"abc" + b"\x00" * 20)

    node = FileSystemNode(
        name=binary_file.name,
        type=FileSystemNodeType.FILE,
        path_str=binary_file.name,
        path=binary_file,
    )

    assert node.content == "[Binary file]"


def test_file_reading_falls_back_when_sample_encoding_fails_later(tmp_path: Path, monkeypatch) -> None:
    """A later decode failure should try the next encoding instead of returning an error."""
    source = tmp_path / "react_agent.py"
    source.write_bytes(("#" * 1030 + "€\nprint('ok')\n").encode("utf-8"))
    monkeypatch.setattr("gitingest.schemas.filesystem._get_preferred_encodings", lambda: ["cp936", "utf-8"])

    node = FileSystemNode(
        name=source.name,
        type=FileSystemNodeType.FILE,
        path_str=source.name,
        path=source,
    )

    assert "Error reading file" not in node.content
    assert "print('ok')" in node.content


def test_file_reading_falls_back_after_utf16_truncated_data(tmp_path: Path, monkeypatch) -> None:
    """A false UTF-16 sample match should fall back to UTF-8 for the complete file."""
    source = tmp_path / "middleware.py"
    source.write_bytes(b"#" * 1024 + b"\nprint('ok')\n")
    monkeypatch.setattr("gitingest.schemas.filesystem._get_preferred_encodings", lambda: ["utf-16", "utf-8"])

    node = FileSystemNode(
        name=source.name,
        type=FileSystemNodeType.FILE,
        path_str=source.name,
        path=source,
    )

    assert "truncated data" not in node.content
    assert "print('ok')" in node.content


def test_run_ingest_query(temp_directory: Path, sample_query: IngestionQuery) -> None:
    """Test ``ingest_query`` to ensure it processes the directory and returns expected results.

    Given a directory with ``.txt`` and ``.py`` files:
    When ``ingest_query`` is invoked,
    Then it should produce a summary string listing the files analyzed and a combined content string.
    """
    sample_query.local_path = temp_directory
    sample_query.subpath = "/"
    sample_query.type = None

    summary, _, content = ingest_query(sample_query)

    assert "Repository: test_user/test_repo" in summary
    assert "Files analyzed: 8" in summary

    # Check presence of key files in the content
    assert "src/subfile1.txt" in content
    assert "src/subfile2.py" in content
    assert "src/subdir/file_subdir.txt" in content
    assert "src/subdir/file_subdir.py" in content
    assert "file1.txt" in content
    assert "file2.py" in content
    assert "dir1/file_dir1.txt" in content
    assert "dir2/file_dir2.txt" in content


def test_finalize_pack_output_wraps_native_ingest_query(temp_directory: Path, sample_query: IngestionQuery) -> None:
    """Native ingest digest should start with the AI reader notice and include summary metadata."""
    from gitingest.output_formatter import finalize_pack_output
    from gitingest.schemas.pack_options import OutputStyle

    sample_query.local_path = temp_directory
    sample_query.subpath = "/"
    sample_query.type = None

    summary, tree, content = ingest_query(sample_query)
    enriched_summary, _tree, _content, digest = finalize_pack_output(
        summary,
        tree,
        content,
        files_count=8,
        output_style=OutputStyle.DIGEST,
    )

    assert "[FOR AI READERS" in digest
    assert digest.index("[FOR AI READERS") < 100
    assert "Files analyzed: 8" in digest
    assert "[FOR AI READERS" in enriched_summary


# TODO: Additional tests:
# - Multiple include patterns, e.g. ["*.txt", "*.py"] or ["/src/*", "*.txt"].
# - Edge cases with weird file names or deep subdirectory structures.
# TODO : def test_include_nonexistent_extension


class PatternScenario(TypedDict):
    """A scenario for testing the ingestion of a set of patterns."""

    include_patterns: set[str]
    ignore_patterns: set[str]
    expected_num_files: int
    expected_content: set[str]
    expected_structure: set[str]
    expected_not_structure: set[str]


@pytest.mark.parametrize(
    "pattern_scenario",
    [
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {"file2.py", "dir2/file_dir2.txt"},
                    "ignore_patterns": {*()},
                    "expected_num_files": 2,
                    "expected_content": {"file2.py", "dir2/file_dir2.txt"},
                    "expected_structure": {"test_repo/", "dir2/"},
                    "expected_not_structure": {"src/", "subdir/", "dir1/"},
                },
            ),
            id="include-explicit-files",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {
                        "file1.txt",
                        "file2.py",
                        "file_dir1.txt",
                        "*/file_dir2.txt",
                    },
                    "ignore_patterns": {*()},
                    "expected_num_files": 4,
                    "expected_content": {"file1.txt", "file2.py", "dir1/file_dir1.txt", "dir2/file_dir2.txt"},
                    "expected_structure": {"test_repo/", "dir1/", "dir2/"},
                    "expected_not_structure": {"src/", "subdir/"},
                },
            ),
            id="include-wildcard-directory",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {"*.py"},
                    "ignore_patterns": {*()},
                    "expected_num_files": 3,
                    "expected_content": {
                        "file2.py",
                        "src/subfile2.py",
                        "src/subdir/file_subdir.py",
                    },
                    "expected_structure": {"test_repo/", "src/", "subdir/"},
                    "expected_not_structure": {"dir1/", "dir2/"},
                },
            ),
            id="include-wildcard-files",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {"**/file_dir2.txt", "src/**/*.py"},
                    "ignore_patterns": {*()},
                    "expected_num_files": 3,
                    "expected_content": {
                        "dir2/file_dir2.txt",
                        "src/subfile2.py",
                        "src/subdir/file_subdir.py",
                    },
                    "expected_structure": {"test_repo/", "dir2/", "src/", "subdir/"},
                    "expected_not_structure": {"dir1/"},
                },
            ),
            id="include-recursive-wildcard",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {*()},
                    "ignore_patterns": {"file2.py", "dir2/file_dir2.txt"},
                    "expected_num_files": 6,
                    "expected_content": {
                        "file1.txt",
                        "src/subfile1.txt",
                        "src/subfile2.py",
                        "src/subdir/file_subdir.txt",
                        "src/subdir/file_subdir.py",
                        "dir1/file_dir1.txt",
                    },
                    "expected_structure": {"test_repo/", "src/", "subdir/", "dir1/"},
                    "expected_not_structure": {"dir2/"},
                },
            ),
            id="exclude-explicit-files",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {*()},
                    "ignore_patterns": {"file1.txt", "file2.py", "*/file_dir1.txt"},
                    "expected_num_files": 5,
                    "expected_content": {
                        "src/subfile1.txt",
                        "src/subfile2.py",
                        "src/subdir/file_subdir.txt",
                        "src/subdir/file_subdir.py",
                        "dir2/file_dir2.txt",
                    },
                    "expected_structure": {"test_repo/", "src/", "subdir/", "dir2/"},
                    "expected_not_structure": {"dir1/"},
                },
            ),
            id="exclude-wildcard-directory",
        ),
        pytest.param(
            PatternScenario(
                {
                    "include_patterns": {*()},
                    "ignore_patterns": {"src/**/*.py"},
                    "expected_num_files": 6,
                    "expected_content": {
                        "file1.txt",
                        "file2.py",
                        "src/subfile1.txt",
                        "src/subdir/file_subdir.txt",
                        "dir1/file_dir1.txt",
                        "dir2/file_dir2.txt",
                    },
                    "expected_structure": {
                        "test_repo/",
                        "dir1/",
                        "dir2/",
                        "src/",
                        "subdir/",
                    },
                    "expected_not_structure": {*()},
                },
            ),
            id="exclude-recursive-wildcard",
        ),
    ],
)
def test_include_ignore_patterns(
    temp_directory: Path,
    sample_query: IngestionQuery,
    pattern_scenario: PatternScenario,
) -> None:
    """Test ``ingest_query`` to ensure included and ignored paths are included and ignored respectively.

    Given a directory with ``.txt`` and ``.py`` files, and a set of include patterns or a set of ignore patterns:
    When ``ingest_query`` is invoked,
    Then it should produce a summary string listing the files analyzed and a combined content string.
    """
    sample_query.local_path = temp_directory
    sample_query.subpath = "/"
    sample_query.type = None
    sample_query.include_patterns = pattern_scenario["include_patterns"]
    sample_query.ignore_patterns = pattern_scenario["ignore_patterns"]

    summary, structure, content = ingest_query(sample_query)

    assert "Repository: test_user/test_repo" in summary
    num_files_regex = re.compile(r"^Files analyzed: (\d+)$", re.MULTILINE)
    assert (num_files_match := num_files_regex.search(summary)) is not None
    assert int(num_files_match.group(1)) == pattern_scenario["expected_num_files"]

    # Check presence of key files in the content
    for expected_content_item in pattern_scenario["expected_content"]:
        assert expected_content_item in content

    # check presence of included directories in structure
    for expected_structure_item in pattern_scenario["expected_structure"]:
        assert expected_structure_item in structure

    # check non-presence of non-included directories in structure
    for expected_not_structure_item in pattern_scenario["expected_not_structure"]:
        assert expected_not_structure_item not in structure
