"""Tests for AI reader notice and digest assembly helpers."""

from __future__ import annotations

from gitingest.output_formatter import (
    build_digest_content,
    finalize_pack_output,
    format_ai_reader_notice,
)
from gitingest.schemas.pack_options import OutputStyle


def test_format_ai_reader_notice_includes_bilingual_header_and_file_count() -> None:
    notice = format_ai_reader_notice(files_count=42, output_style=OutputStyle.DIGEST)

    assert "[FOR AI READERS" in notice
    assert "给 AI 阅读者的说明" in notice
    assert "is_truncated" in notice
    assert "42" in notice
    assert "COMPLETE codebase snapshot" in notice
    assert "完整代码库快照" in notice


def test_format_ai_reader_notice_adapts_markers_by_output_style() -> None:
    digest_notice = format_ai_reader_notice(files_count=1, output_style=OutputStyle.DIGEST)
    xml_notice = format_ai_reader_notice(files_count=1, output_style=OutputStyle.XML)
    md_notice = format_ai_reader_notice(files_count=1, output_style=OutputStyle.MARKDOWN)
    plain_notice = format_ai_reader_notice(files_count=1, output_style=OutputStyle.PLAIN)

    assert '"FILE:" headers' in digest_notice
    assert '"<file path="' in xml_notice
    assert '"## File:"' in md_notice
    assert '"File:" headers' in plain_notice


def test_build_digest_content_orders_sections_and_skips_empty_parts() -> None:
    notice = "NOTICE"
    digest = build_digest_content("summary line", "tree line", "body line", notice=notice)

    assert digest.index("NOTICE") < digest.index("summary line")
    assert digest.index("summary line") < digest.index("tree line")
    assert digest.index("tree line") < digest.index("body line")


def test_build_digest_content_skips_blank_tree() -> None:
    digest = build_digest_content("summary", "", "content", notice="NOTICE")

    assert digest == "NOTICE\n\nsummary\n\ncontent"


def test_finalize_pack_output_appends_notice_to_summary_and_builds_digest() -> None:
    summary, tree, content, digest = finalize_pack_output(
        "Repository: user/repo\nFiles analyzed: 3\n",
        "Directory structure:\n└── app.py",
        "FILE: app.py\nprint('hi')",
        files_count=3,
        output_style=OutputStyle.DIGEST,
    )

    assert "[FOR AI READERS" in summary
    assert "[FOR AI READERS" in digest
    assert digest.index("[FOR AI READERS") < 100
    assert "Files analyzed: 3" in digest
    assert "Directory structure:" in digest
    assert "FILE: app.py" in digest
