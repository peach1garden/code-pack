"""Tests for repack, upload utilities, and file metadata."""

from __future__ import annotations

import io
import uuid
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


def test_save_uploaded_files_preserves_utf8_chinese_bytes(tmp_path: Path) -> None:
    """Uploaded folder payloads must keep UTF-8 bytes unchanged on disk."""
    payload = "# 整个Agent智能体\n".encode("utf-8")
    destination = tmp_path / "upload"
    root = save_uploaded_files([("agent.py", payload)], destination)

    assert (root / "agent.py").read_bytes() == payload


@pytest.mark.asyncio
async def test_process_local_query_preserves_utf8_chinese(tmp_path: Path) -> None:
    from gitingest.schemas.pack_options import PackOptions
    from server.models import IngestSuccessResponse
    from server.query_processor import process_local_query

    chinese_comment = "整个Agent智能体中的状态记录"
    payload = f"# {chinese_comment}\ndef log_before_model(): pass\n".encode("utf-8")
    upload_root = save_uploaded_files([("agent.py", payload)], tmp_path / "upload")

    result = await process_local_query(
        local_path=upload_root,
        max_file_size=50,
        pack_options=PackOptions(),
    )

    assert isinstance(result, IngestSuccessResponse)
    assert chinese_comment in result.content
    assert "æ" not in result.content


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


def test_humanize_upload_error_respects_file_count_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIP_MAX_FILES", "15000")
    message = humanize_upload_error("Too many uploaded files (max 15000)")

    assert "15000" in message


def test_save_uploaded_files_respects_file_count_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIP_MAX_FILES", "2")
    payloads = [("a.txt", b"a"), ("b.txt", b"b"), ("c.txt", b"c")]

    with pytest.raises(UnsafeArchiveError, match="Too many uploaded files"):
        save_uploaded_files(payloads, tmp_path / "upload")


def test_save_uploaded_files_allows_files_within_env_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIP_MAX_FILES", "15000")
    payloads = [(f"file{i}.txt", b"x") for i in range(3)]

    save_uploaded_files(payloads, tmp_path / "upload")

    assert len(list((tmp_path / "upload").glob("*.txt"))) == 3


def test_api_upload_accepts_more_than_default_multipart_file_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from server.main import app

    monkeypatch.setenv("ZIP_MAX_FILES", "15000")
    client = TestClient(app, base_url="http://localhost")
    files = [("files", (f"proj/f{i}.txt", b"x", "text/plain")) for i in range(1500)]

    response = client.post(
        "/api/ingest/upload",
        files=files,
        data={"max_file_size": "5120", "output_style": "digest"},
    )

    assert "Maximum number of files is 1000" not in response.text
    assert response.status_code == 200, response.text[:500]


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
        return "summary", "tree", "content", [], [], "digest"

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
async def test_process_local_query_digest_includes_ai_reader_notice(tmp_path: Path) -> None:
    from server.models import IngestSuccessResponse
    from server.query_processor import process_local_query

    project = tmp_path / "proj"
    project.mkdir()
    (project / "main.py").write_text("x=1", encoding="utf-8")

    result = await process_local_query(local_path=project, max_file_size=50)

    assert isinstance(result, IngestSuccessResponse)
    assert "[FOR AI READERS" in result.summary

    digest_file = project.with_suffix(".txt")
    assert digest_file.exists()
    digest_text = digest_file.read_text(encoding="utf-8")
    assert "[FOR AI READERS" in digest_text
    assert digest_text.index("[FOR AI READERS") < 100
    assert "Files analyzed:" in digest_text
    assert "main.py" in digest_text


@pytest.mark.asyncio
async def test_process_local_query_merges_gitignore_before_advanced_pack(
    tmp_path: Path,
    mocker: MockerFixture,
) -> None:
    from gitingest.schemas.pack_options import OutputStyle, PackOptions
    from gitingest.utils.pattern_utils import format_ignore_patterns_for_repomix
    from server.models import IngestSuccessResponse
    from server.query_processor import process_local_query

    project = tmp_path / "proj"
    project.mkdir()
    (project / ".gitignore").write_text("build/\n*.out\n", encoding="utf-8")
    (project / "main.py").write_text("print('ok')", encoding="utf-8")

    captured: dict[str, object] = {}

    async def fake_run(query, pack_options):  # noqa: ANN001
        captured["ignore_patterns"] = set(query.ignore_patterns)
        synced_options = pack_options.with_query_patterns(
            include_patterns=query.include_patterns,
            ignore_patterns=query.ignore_patterns,
        )
        captured["repomix_ignore_patterns"] = synced_options.ignore_patterns
        return "summary", "tree", "content", [], [], "digest"

    mocker.patch("server.query_processor._run_ingestion", side_effect=fake_run)

    result = await process_local_query(
        local_path=project,
        max_file_size=50,
        pack_options=PackOptions(output_style=OutputStyle.XML),
    )

    assert isinstance(result, IngestSuccessResponse)
    assert {"build/", "*.out"}.issubset(captured["ignore_patterns"])
    expected_repomix_patterns = format_ignore_patterns_for_repomix({"build/", "*.out"})
    for pattern in expected_repomix_patterns.split(","):
        assert pattern in captured["repomix_ignore_patterns"]


@pytest.mark.asyncio
async def test_process_repack_delegates_to_process_query(mocker: MockerFixture) -> None:
    mock_process = mocker.patch(
        "server.query_processor.process_query",
        new_callable=AsyncMock,
        return_value="ok",
    )

    request = RepackRequest(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        selected_files=["src/main.py"],
    )
    await process_repack(request)

    mock_process.assert_awaited_once()
    assert mock_process.await_args.kwargs["selected_paths"] == {"src/main.py"}


@pytest.mark.asyncio
async def test_process_repack_uses_local_upload_session(tmp_path: Path, mocker: MockerFixture) -> None:
    from gitingest.config import TMP_BASE_PATH
    from server.models import IngestSuccessResponse

    ingest_id = uuid.uuid4()
    workspace = TMP_BASE_PATH / str(ingest_id) / "files"
    workspace.mkdir(parents=True)
    (workspace / "keep.py").write_text("x=1", encoding="utf-8")

    mock_local = mocker.patch(
        "server.query_processor.process_local_query",
        new_callable=AsyncMock,
        return_value=IngestSuccessResponse(
            repo_url="upload://proj",
            short_repo_url="upload/proj",
            summary="ok",
            digest_url=f"/api/download/file/{ingest_id}",
            tree="",
            content="x=1",
            default_max_file_size=50,
            pattern_type="exclude",
            pattern="",
            ingest_id=str(ingest_id),
        ),
    )

    request = RepackRequest(
        input_text="upload://proj",
        max_file_size=50,
        selected_files=["keep.py"],
        ingest_id=str(ingest_id),
    )
    await process_repack(request)

    mock_local.assert_awaited_once()
    assert mock_local.await_args.kwargs["upload_id"] == ingest_id
    assert mock_local.await_args.kwargs["pack_options"].include_patterns == "keep.py"
