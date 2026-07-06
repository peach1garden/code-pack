"""Tests for Repomix bridge and pack options."""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

from gitingest.repomix_bridge import (
    RepomixBridgeError,
    _split_repomix_output,
    build_repomix_argv,
    repomix_pack,
)
from gitingest.schemas.pack_options import OutputStyle, PackOptions
from server.models import IngestSuccessResponse, PatternType
from server.query_processor import process_query
from server.s3_utils import generate_s3_file_path


def test_needs_repomix_engine_default_is_false() -> None:
    assert PackOptions().needs_repomix_engine() is False


def test_needs_repomix_engine_xml_style() -> None:
    assert PackOptions(output_style=OutputStyle.XML).needs_repomix_engine() is True


def test_needs_repomix_engine_compress_flag() -> None:
    assert PackOptions(compress=True).needs_repomix_engine() is True


def test_needs_repomix_engine_disabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPOMIX_ENABLED", "false")
    assert PackOptions(output_style=OutputStyle.PLAIN).needs_repomix_engine() is False


def test_build_repomix_argv_includes_flags(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "out.xml"
    options = PackOptions(
        output_style=OutputStyle.XML,
        compress=True,
        remove_comments=True,
        include_patterns="src/**",
        ignore_patterns="tests/**",
    )

    argv = build_repomix_argv(repo, output, options)

    assert str(repo) in argv
    assert "--output" in argv
    assert str(output) in argv
    assert "--style" in argv
    assert "xml" in argv
    assert "--compress" in argv
    assert "--remove-comments" in argv
    assert "--include" in argv
    assert "src/**" in argv
    assert "--ignore" in argv
    assert "tests/**" in argv
    assert "--quiet" not in argv


def test_build_repomix_argv_rejects_default_options(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="advanced pack options"):
        build_repomix_argv(tmp_path, tmp_path / "out.txt", PackOptions())


def test_build_repomix_argv_compress_with_digest_uses_plain(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    options = PackOptions(compress=True)

    argv = build_repomix_argv(repo, tmp_path / "out.txt", options)

    assert "--style" in argv
    assert "plain" in argv
    assert "--compress" in argv


def test_with_query_patterns_syncs_cli_and_api_filters() -> None:
    options = PackOptions(compress=True)
    synced = options.with_query_patterns(
        include_patterns={"*.py"},
        ignore_patterns={"*.md", "node_modules/**"},
    )

    assert synced.include_patterns == "*.py"
    assert "*.md" in synced.ignore_patterns
    assert "**/*.md" in synced.ignore_patterns
    assert synced.compress is True

    argv = build_repomix_argv(Path("/tmp/repo"), Path("/tmp/out.txt"), synced)

    assert "--include" in argv
    assert "*.py" in argv
    assert "--ignore" in argv
    ignore_index = argv.index("--ignore") + 1
    assert "**/*.md" in argv[ignore_index]


@pytest.mark.asyncio
async def test_repomix_pack_reads_output_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    packed = """File Summary
Files: 1

Directory structure:
src/

Files:
=====
hello
"""

    async def fake_run(argv: list[str]) -> str:
        output_path = Path(argv[argv.index("--output") + 1])
        output_path.write_text(packed, encoding="utf-8")
        return ""

    monkeypatch.setattr("gitingest.repomix_bridge._run_repomix_subprocess", fake_run)

    summary, tree, content, alerts = await repomix_pack(
        repo,
        PackOptions(output_style=OutputStyle.PLAIN),
    )

    assert "Estimated tokens:" in summary
    assert "Directory structure" in tree
    assert "hello" in content
    assert alerts == []


def test_split_repomix_output_plain_v116_banner() -> None:
    packed = """Intro line

================================================================
File Summary
================================================================
Files: 87

================================================================
Directory Structure
================================================================
api/__init__.py
web/streamlit_app.py

================================================================
Files
================================================================

================
File: api/__init__.py
================
content here
"""
    summary, tree, content = _split_repomix_output(packed)

    assert "File Summary" in summary
    assert "Directory Structure" in tree
    assert "api/__init__.py" in tree
    assert "web/streamlit_app.py" in tree
    assert "File: api/__init__.py" in content
    assert "content here" in content


def test_split_repomix_output_markdown_sections() -> None:
    packed = """# File Summary

# Directory Structure
a.py

# Files
## File: a.py
x=1
"""
    _summary, tree, content = _split_repomix_output(packed)

    assert "Directory Structure" in tree
    assert "a.py" in tree
    assert "## File: a.py" in content


def test_split_repomix_output_xml_sections() -> None:
    packed = """<file_summary>meta</file_summary>
<directory_structure>
a.py
</directory_structure>

<file path="a.py">x=1</file>
"""
    _summary, tree, content = _split_repomix_output(packed)

    assert "directory_structure" in tree
    assert "a.py" in tree
    assert '<file path="a.py">' in content


def test_run_repomix_sync_uses_shell_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from gitingest.repomix_bridge import _run_repomix_sync

    monkeypatch.setattr("gitingest.repomix_bridge.sys.platform", "win32")
    monkeypatch.setattr("gitingest.repomix_bridge.shutil.which", lambda name: f"C:/tools/{name}.cmd")
    captured: dict[str, object] = {}

    class FakeCompleted:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(cmd: str, **kwargs: object) -> FakeCompleted:
        captured["cmd"] = cmd
        captured["shell"] = kwargs.get("shell")
        return FakeCompleted()

    monkeypatch.setattr("gitingest.repomix_bridge.subprocess.run", fake_run)

    returncode, stdout, stderr = _run_repomix_sync(["npx", "repomix", "repo"])
    assert returncode == 0
    assert stdout == "ok"
    assert stderr == ""
    assert "npx.cmd" in str(captured["cmd"])
    assert "repomix" in str(captured["cmd"])
    assert captured["shell"] is True


@pytest.mark.asyncio
async def test_run_repomix_subprocess_uses_thread_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    from gitingest.repomix_bridge import _run_repomix_subprocess

    async def fake_to_thread(func: object, command: list[str]) -> tuple[int, str, str]:
        assert func.__name__ == "_run_repomix_sync"  # type: ignore[attr-defined]
        assert command[-1] == "repo"
        return 0, "", "done"

    monkeypatch.setattr("gitingest.repomix_bridge.asyncio.to_thread", fake_to_thread)

    result = await _run_repomix_subprocess(["repo"])
    assert result == "done"


@pytest.mark.asyncio
async def test_repomix_pack_raises_on_subprocess_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    async def fake_run(_argv: list[str]) -> None:
        raise RepomixBridgeError("Repomix failed (exit 1): boom")

    monkeypatch.setattr("gitingest.repomix_bridge._run_repomix_subprocess", fake_run)

    with pytest.raises(RepomixBridgeError, match="boom"):
        await repomix_pack(repo, PackOptions(output_style=OutputStyle.MARKDOWN))


@pytest.mark.asyncio
async def test_run_ingestion_repomix_uses_native_directory_tree(tmp_path: Path, mocker: MockerFixture) -> None:
    from gitingest.query_parser import parse_local_dir_path
    from server.query_processor import _run_ingestion

    project = tmp_path / "myproj"
    (project / "agent").mkdir(parents=True)
    (project / "agent" / "app.py").write_text("x=1", encoding="utf-8")

    query = parse_local_dir_path(str(project))
    query.ignore_patterns = set()
    query.include_patterns = None

    repomix_tree = "# Directory Structure\n```\nmyproj/agent/app.py\n```"
    repomix_content = "================\nFile: agent/app.py\n================\nx=1"

    mocker.patch(
        "server.query_processor.repomix_pack",
        new_callable=AsyncMock,
        return_value=("summary", repomix_tree, repomix_content, []),
    )

    _summary, tree, content, _files, _alerts, digest = await _run_ingestion(
        query,
        PackOptions(output_style=OutputStyle.XML),
    )

    assert "[FOR AI READERS" in digest

    assert "Directory structure:" in tree
    assert "└──" in tree or "├──" in tree
    assert "agent" in tree
    assert "# Directory Structure" not in tree
    assert "File: agent/app.py" in content


@pytest.mark.asyncio
async def test_run_ingestion_repomix_honors_no_directory_structure(tmp_path: Path, mocker: MockerFixture) -> None:
    from gitingest.query_parser import parse_local_dir_path
    from server.query_processor import _run_ingestion

    project = tmp_path / "myproj"
    project.mkdir()
    (project / "app.py").write_text("x=1", encoding="utf-8")

    query = parse_local_dir_path(str(project))
    query.ignore_patterns = set()
    query.include_patterns = None

    mocker.patch(
        "server.query_processor.repomix_pack",
        new_callable=AsyncMock,
        return_value=("summary", "# Directory Structure\napp.py", "content", []),
    )

    _summary, tree, _content, _files, _alerts, _digest = await _run_ingestion(
        query,
        PackOptions(compress=True, directory_structure=False),
    )

    assert tree == ""


@pytest.mark.asyncio
async def test_process_query_uses_repomix_when_advanced_options(mocker: MockerFixture) -> None:
    mock_parse = mocker.patch(
        "server.query_processor.parse_remote_repo",
        new_callable=AsyncMock,
    )
    mock_clone = mocker.patch("server.query_processor.clone_repo", new_callable=AsyncMock)
    mock_repomix = mocker.patch(
        "server.query_processor.repomix_pack",
        new_callable=AsyncMock,
        return_value=("summary", "tree", "content", []),
    )
    mocker.patch("server.query_processor.parse_repomix_file_metrics", return_value=[])
    mocker.patch("server.query_processor.collect_files_from_tree", return_value=[])
    mocker.patch("server.query_processor.build_filesystem_tree")
    mocker.patch("server.query_processor.is_s3_enabled", return_value=False)
    mocker.patch("server.query_processor._cleanup_repository")
    mocker.patch("server.query_processor._store_digest_content")

    query = MagicMock()
    query.url = "https://github.com/octocat/Hello-World"
    query.user_name = "octocat"
    query.repo_name = "Hello-World"
    query.commit = "abc123"
    query.subpath = "/"
    query.id = uuid.uuid4()
    query.local_path = Path("/tmp/fake")
    query.include_patterns = None
    query.ignore_patterns = set()
    query.extract_clone_config.return_value = MagicMock(local_path="/tmp/fake")
    mock_parse.return_value = query

    result = await process_query(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        pattern_type=PatternType.EXCLUDE,
        pattern="",
        pack_options=PackOptions(output_style=OutputStyle.XML),
    )

    mock_clone.assert_awaited_once()
    mock_repomix.assert_awaited_once()
    assert isinstance(result, IngestSuccessResponse)
    assert "summary" in result.summary
    assert "[FOR AI READERS" in result.summary


@pytest.mark.asyncio
async def test_process_query_repomix_receives_synced_legacy_patterns(mocker: MockerFixture) -> None:
    mock_parse = mocker.patch(
        "server.query_processor.parse_remote_repo",
        new_callable=AsyncMock,
    )
    mocker.patch("server.query_processor.clone_repo", new_callable=AsyncMock)
    mock_repomix = mocker.patch(
        "server.query_processor.repomix_pack",
        new_callable=AsyncMock,
        return_value=("summary", "tree", "content", []),
    )
    mocker.patch("server.query_processor.parse_repomix_file_metrics", return_value=[])
    mocker.patch("server.query_processor.is_s3_enabled", return_value=False)
    mocker.patch("server.query_processor._cleanup_repository")
    mocker.patch("server.query_processor._store_digest_content")

    from gitingest.schemas.ingestion import IngestionQuery

    query = IngestionQuery(
        slug="octocat/Hello-World",
        local_path=Path("/tmp/fake"),
        id=uuid.uuid4(),
        url="https://github.com/octocat/Hello-World",
        user_name="octocat",
        repo_name="Hello-World",
        commit="abc123",
        subpath="/",
    )
    mock_parse.return_value = query

    await process_query(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        pattern_type=PatternType.INCLUDE,
        pattern="*.py",
        pack_options=PackOptions(output_style=OutputStyle.XML),
    )

    repomix_options = mock_repomix.await_args.kwargs["pack_options"]

    assert repomix_options.include_patterns == "*.py"
    assert repomix_options.output_style == OutputStyle.XML


def test_ingest_request_to_pack_options() -> None:
    from server.models import IngestRequest, PatternType

    request = IngestRequest(
        input_text="https://github.com/octocat/Hello-World",
        max_file_size=50,
        pattern_type=PatternType.EXCLUDE,
        output_style=OutputStyle.XML,
        compress=True,
        include_patterns="src/**",
        ignore_patterns="tests/**",
    )
    options = request.to_pack_options()

    assert options.output_style == OutputStyle.XML
    assert options.compress is True
    assert options.include_patterns == "src/**"
    assert options.ignore_patterns == "tests/**"
    assert options.needs_repomix_engine() is True


def test_s3_cache_key_changes_with_pack_options() -> None:
    base_kwargs = {
        "source": "https://github.com/octocat/Hello-World",
        "user_name": "octocat",
        "repo_name": "Hello-World",
        "commit": "abc123",
        "subpath": "/",
        "include_patterns": None,
        "ignore_patterns": set(),
    }
    native_path = generate_s3_file_path(**base_kwargs, pack_options=PackOptions())
    repomix_path = generate_s3_file_path(
        **base_kwargs,
        pack_options=PackOptions(output_style=OutputStyle.XML),
    )
    assert native_path != repomix_path
