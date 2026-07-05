"""Tests for repack, upload utilities, and file metadata."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from gitingest.file_metadata import collect_files_from_tree, compute_top_files
from gitingest.schemas import FileSystemNode, FileSystemNodeType
from gitingest.upload_utils import (
    UnsafeArchiveError,
    humanize_upload_error,
    safe_extract_zip,
    save_uploaded_files,
)
from server.models import FileEntry, PatternType, RepackRequest
from server.query_processor import process_repack


def test_collect_files_from_tree_builds_entries(tmp_path: Path) -> None:
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    file_a = root_dir / "a.py"
    file_b = root_dir / "b.py"
    file_a.write_text("print('a')", encoding="utf-8")
    file_b.write_text("print('b')", encoding="utf-8")

    root = FileSystemNode(
        name="root",
        type=FileSystemNodeType.DIRECTORY,
        path_str="root",
        path=root_dir,
        children=[
            FileSystemNode(
                name="a.py",
                type=FileSystemNodeType.FILE,
                size=file_a.stat().st_size,
                file_count=1,
                path_str="root/a.py",
                path=file_a,
            ),
            FileSystemNode(
                name="b.py",
                type=FileSystemNodeType.FILE,
                size=file_b.stat().st_size,
                file_count=1,
                path_str="root/b.py",
                path=file_b,
            ),
        ],
    )

    files = collect_files_from_tree(root)

    assert len(files) == 2
    assert files[0].path == "root/a.py"
    assert files[0].chars == len("print('a')")


def test_compute_top_files_orders_by_chars() -> None:
    files = [
        FileEntry(path="small.txt", chars=10, tokens=3),
        FileEntry(path="large.txt", chars=1000, tokens=300),
    ]

    top = compute_top_files(files, limit=1)

    assert len(top) == 1
    assert top[0].path == "large.txt"


def test_repack_request_sets_include_patterns() -> None:
    request = RepackRequest(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        pattern_type=PatternType.EXCLUDE,
        selected_files=["src/main.py", "README.md"],
    )
    options = request.to_pack_options()

    assert options.include_patterns == "src/main.py,README.md"


def test_safe_extract_zip_rejects_path_traversal(tmp_path: Path) -> None:
    archive_path = tmp_path / "bad.zip"
    destination = tmp_path / "out"

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("../evil.txt", "bad")
    archive_path.write_bytes(buffer.getvalue())

    with pytest.raises(UnsafeArchiveError, match="Unsafe path"):
        safe_extract_zip(archive_path, destination)


def test_safe_extract_zip_extracts_valid_archive(tmp_path: Path) -> None:
    archive_path = tmp_path / "project.zip"
    destination = tmp_path / "out"

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("project/readme.md", "hello")
    archive_path.write_bytes(buffer.getvalue())

    extracted = safe_extract_zip(archive_path, destination)

    assert (extracted / "readme.md").read_text(encoding="utf-8") == "hello"


def test_save_uploaded_files_writes_relative_paths(tmp_path: Path) -> None:
    destination = tmp_path / "upload"
    root = save_uploaded_files(
        [("src/app.py", b"print('hi')")],
        destination,
    )

    assert (root / "src" / "app.py").read_text(encoding="utf-8") == "print('hi')"


def test_save_uploaded_files_rejects_windows_drive_path(tmp_path: Path) -> None:
    with pytest.raises(UnsafeArchiveError, match="Unsafe upload path"):
        save_uploaded_files([("C:/tmp/evil.txt", b"bad")], tmp_path / "dest")


def test_humanize_upload_error_size_limit() -> None:
    message = humanize_upload_error("ZIP uncompressed size exceeds 104857600 bytes")

    assert "100 MB" in message
    assert "node_modules" in message


def test_humanize_upload_error_respects_env_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIP_MAX_UNCOMPRESSED_MB", "200")
    from gitingest import upload_utils

    monkeypatch.setattr(upload_utils, "zip_max_uncompressed_bytes", lambda: 200 * 1024 * 1024)
    message = humanize_upload_error("Uploaded folder exceeds 209715200 bytes")

    assert "200 MB" in message


def test_parse_repomix_security_alerts_reads_stdout() -> None:
    from gitingest.file_metadata import parse_repomix_security_alerts

    output = "🔎 Security Check:\n2 suspicious file(s) detected and excluded from the output:"
    alerts = parse_repomix_security_alerts(output)

    assert alerts == ["检测到 2 个可疑文件，已从输出中排除。"]


def test_parse_repomix_security_alerts_strips_ansi_and_skips_clean_message() -> None:
    from gitingest.file_metadata import parse_repomix_security_alerts

    output = (
        "\x1b[32m\x1b[39m No suspicious files detected.\n"
        "2 suspicious file(s) detected and excluded from the output:\n"
        "  - .env"
    )
    alerts = parse_repomix_security_alerts(output)

    assert alerts == [
        "检测到 2 个可疑文件，已从输出中排除。",
        "已排除：.env",
    ]


def test_parse_repomix_security_alerts_skips_generic_exclude_only() -> None:
    from gitingest.file_metadata import parse_repomix_security_alerts

    output = "These files have been excluded from the output."
    alerts = parse_repomix_security_alerts(output)

    assert alerts == []


def test_parse_repomix_security_alerts_skips_progress_and_header() -> None:
    from gitingest.file_metadata import parse_repomix_security_alerts

    output = (
        "\x1b[?25l\x1b[K\x1b[?25h..: Running security check... (86/86) web/streamlit_app.py\r"
        "🔎 Security Check:\n"
        ".env files were found in the repository. These files can contain sensitive information."
    )
    alerts = parse_repomix_security_alerts(output)

    assert alerts == [
        "发现可能含敏感信息的文件（如 .env），已从输出中排除。",
    ]


@pytest.mark.asyncio
async def test_process_local_query_applies_include_patterns(tmp_path: Path, mocker: MockerFixture) -> None:
    from gitingest.schemas.pack_options import PackOptions
    from server.models import IngestSuccessResponse
    from server.query_processor import process_local_query

    project = tmp_path / "proj"
    project.mkdir()
    (project / "keep.py").write_text("x=1", encoding="utf-8")
    (project / "drop.md").write_text("# hi", encoding="utf-8")

    captured: dict[str, object] = {}

    async def fake_run(query, pack_options):  # noqa: ANN001
        captured["include_patterns"] = query.include_patterns
        return "summary", "tree", "content", [], []

    mocker.patch("server.query_processor._run_ingestion", side_effect=fake_run)

    result = await process_local_query(
        local_path=project,
        max_file_size=50,
        pack_options=PackOptions(include_patterns="*.py"),
    )

    assert isinstance(result, IngestSuccessResponse)
    assert captured["include_patterns"] is not None
    assert any("*.py" in pattern for pattern in captured["include_patterns"])


@pytest.mark.asyncio
async def test_process_repack_delegates_to_process_query(mocker: MockerFixture) -> None:
    mock_process = mocker.patch(
        "server.query_processor.process_query",
        new_callable=AsyncMock,
        return_value="ok",
    )

    await process_repack(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        pattern_type=PatternType.EXCLUDE,
        pattern="",
        token=None,
        pack_options=RepackRequest(
            input_text="https://github.com/octocat/Hello-World",
            max_file_size=50,
            selected_files=["src/main.py"],
        ).to_pack_options(),
        selected_files=["src/main.py"],
    )

    mock_process.assert_awaited_once()
    assert mock_process.await_args.kwargs["selected_paths"] == {"src/main.py"}
