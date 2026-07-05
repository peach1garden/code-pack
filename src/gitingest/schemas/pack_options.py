"""Pack options aligned with Repomix CLI flags."""

from __future__ import annotations

import os
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from gitingest.utils.pattern_utils import format_ignore_patterns_for_repomix


class OutputStyle(str, Enum):
    """Output format for repository packing."""

    DIGEST = "digest"
    XML = "xml"
    MARKDOWN = "markdown"
    PLAIN = "plain"


class PackOptions(BaseModel):
    """Options controlling native vs Repomix packing engines."""

    output_style: OutputStyle = Field(default=OutputStyle.DIGEST, description="Output format")
    compress: bool = False
    remove_comments: bool = False
    remove_empty_lines: bool = False
    show_line_numbers: bool = False
    output_parsable: bool = False
    file_summary: bool = True
    directory_structure: bool = True
    include_patterns: str = ""
    ignore_patterns: str = ""

    def needs_repomix_engine(self) -> bool:
        """Return True when advanced options require the Repomix Node engine."""
        if os.getenv("REPOMIX_ENABLED", "true").lower() == "false":
            return False
        if self.output_style != OutputStyle.DIGEST:
            return True
        return any(
            (
                self.compress,
                self.remove_comments,
                self.remove_empty_lines,
                self.show_line_numbers,
                self.output_parsable,
                not self.file_summary,
                not self.directory_structure,
            ),
        )

    def repomix_style(self) -> str:
        """Map output style to Repomix ``--style`` value.

        ``digest`` has no Repomix equivalent; advanced flags with digest use ``plain``.
        """
        if self.output_style == OutputStyle.DIGEST:
            return "plain"
        return {
            OutputStyle.XML: "xml",
            OutputStyle.MARKDOWN: "markdown",
            OutputStyle.PLAIN: "plain",
        }[self.output_style]

    def with_query_patterns(
        self,
        *,
        include_patterns: set[str] | None,
        ignore_patterns: set[str],
    ) -> PackOptions:
        """Return a copy with processed query include/ignore patterns for Repomix CLI."""
        include = ",".join(sorted(include_patterns)) if include_patterns else ""
        ignore = format_ignore_patterns_for_repomix(ignore_patterns)
        return self.model_copy(update={"include_patterns": include, "ignore_patterns": ignore})

    def cache_key_payload(self) -> dict[str, Any]:
        """Normalized dict for S3 cache key hashing."""
        return self.model_dump(mode="json")
