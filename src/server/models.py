"""Pydantic models for the query form."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Union

from pydantic import BaseModel, Field, field_validator

from gitingest.schemas.pack_options import OutputStyle, PackOptions
from gitingest.utils.compat_func import removesuffix
from server.server_config import MAX_FILE_SIZE_KB

# needed for type checking (pydantic)
if TYPE_CHECKING:
    from server.form_types import IntForm, OptStrForm, StrForm


class PatternType(str, Enum):
    """Enumeration for pattern types used in file filtering."""

    INCLUDE = "include"
    EXCLUDE = "exclude"


class IngestRequest(BaseModel):
    """Request model for the /api/ingest endpoint.

    Attributes
    ----------
    input_text : str
        The Git repository URL or slug to ingest.
    max_file_size : int
        Maximum file size slider position (0-500) for filtering files.
    pattern_type : PatternType
        Type of pattern to use for file filtering (include or exclude).
    pattern : str
        Glob/regex pattern string for file filtering.
    token : str | None
        GitHub personal access token (PAT) for accessing private repositories.
    output_style : OutputStyle
        Output format; ``digest`` uses the native fast path.
    compress : bool
        Repomix Tree-sitter compression (advanced path only).
    remove_comments : bool
        Strip code comments via Repomix.
    remove_empty_lines : bool
        Remove blank lines via Repomix.
    show_line_numbers : bool
        Prefix lines with numbers via Repomix.
    output_parsable : bool
        Escape special characters for strict parsing.
    file_summary : bool
        Include file summary section in Repomix output.
    directory_structure : bool
        Include directory tree in Repomix output.
    include_patterns : str
        Additional include globs (can combine with exclude).
    ignore_patterns : str
        Additional ignore globs (can combine with include).

    """

    input_text: str = Field(..., description="Git repository URL or slug to ingest")
    max_file_size: int = Field(..., ge=1, le=MAX_FILE_SIZE_KB, description="File size in KB")
    pattern_type: PatternType = Field(default=PatternType.EXCLUDE, description="Pattern type for file filtering")
    pattern: str = Field(default="", description="Glob/regex pattern for file filtering")
    token: str | None = Field(default=None, description="GitHub PAT for private repositories")
    output_style: OutputStyle = Field(default=OutputStyle.DIGEST, description="Output format")
    compress: bool = Field(default=False, description="Repomix compress flag")
    remove_comments: bool = Field(default=False, description="Remove comments via Repomix")
    remove_empty_lines: bool = Field(default=False, description="Remove empty lines via Repomix")
    show_line_numbers: bool = Field(default=False, description="Show line numbers via Repomix")
    output_parsable: bool = Field(default=False, description="Parsable output style via Repomix")
    file_summary: bool = Field(default=True, description="Include Repomix file summary")
    directory_structure: bool = Field(default=True, description="Include Repomix directory structure")
    include_patterns: str = Field(default="", description="Include glob patterns")
    ignore_patterns: str = Field(default="", description="Ignore glob patterns")

    @field_validator("input_text")
    @classmethod
    def validate_input_text(cls, v: str) -> str:
        """Validate that ``input_text`` is not empty."""
        if not v.strip():
            err = "input_text cannot be empty"
            raise ValueError(err)
        return removesuffix(v.strip(), ".git")

    @field_validator("pattern", "include_patterns", "ignore_patterns")
    @classmethod
    def validate_pattern(cls, v: str) -> str:
        """Validate pattern fields."""
        return v.strip()

    def to_pack_options(self) -> PackOptions:
        """Build ``PackOptions`` from request fields."""
        return PackOptions(
            output_style=self.output_style,
            compress=self.compress,
            remove_comments=self.remove_comments,
            remove_empty_lines=self.remove_empty_lines,
            show_line_numbers=self.show_line_numbers,
            output_parsable=self.output_parsable,
            file_summary=self.file_summary,
            directory_structure=self.directory_structure,
            include_patterns=self.include_patterns,
            ignore_patterns=self.ignore_patterns,
        )


class FileEntry(BaseModel):
    """Metadata for a single file in an ingest result."""

    path: str = Field(..., description="Repository-relative file path")
    chars: int | None = Field(default=None, description="Character count in packed output")
    tokens: int | None = Field(default=None, description="Estimated token count")
    selected: bool = Field(default=False, description="Whether the file is selected for repack")


class RepackRequest(IngestRequest):
    """Request model for repacking a subset of files from a repository."""

    selected_files: list[str] = Field(..., min_length=1, description="Paths to include in the repack")
    ingest_id: str | None = Field(default=None, description="Upload session ID for local repack")

    @field_validator("selected_files")
    @classmethod
    def validate_selected_files(cls, values: list[str]) -> list[str]:
        cleaned = [item.strip() for item in values if item.strip()]
        if not cleaned:
            err = "selected_files must contain at least one non-empty path"
            raise ValueError(err)
        return cleaned

    def to_pack_options(self) -> PackOptions:
        """Build repack options limited to the selected file paths."""
        options = super().to_pack_options()
        options.include_patterns = ",".join(self.selected_files)
        return options


class IngestSuccessResponse(BaseModel):
    """Success response model for the /api/ingest endpoint.

    Attributes
    ----------
    repo_url : str
        The original repository URL that was processed.
    short_repo_url : str
        Short form of repository URL (user/repo).
    summary : str
        Summary of the ingestion process including token estimates.
    digest_url : str
        URL to download the full digest content (either S3 URL or local download endpoint).
    tree : str
        File tree structure of the repository.
    content : str
        Processed content from the repository files.
    default_max_file_size : int
        The file size slider position used.
    pattern_type : str
        The pattern type used for filtering.
    pattern : str
        The pattern used for filtering.
    ingest_id : str | None
        Identifier for the ingest session (used by repack).
    files : list[FileEntry] | None
        All files discovered during ingest.
    top_files : list[FileEntry] | None
        Largest files by character count.
    security_alerts : list[str] | None
        Security warnings from Repomix or heuristics.

    """

    repo_url: str = Field(..., description="Original repository URL")
    short_repo_url: str = Field(..., description="Short repository URL (user/repo)")
    summary: str = Field(..., description="Ingestion summary with token estimates")
    digest_url: str = Field(..., description="URL to download the full digest content")
    tree: str = Field(..., description="File tree structure")
    content: str = Field(..., description="Processed file content")
    default_max_file_size: int = Field(..., description="File size slider position used")
    pattern_type: str = Field(..., description="Pattern type used")
    pattern: str = Field(..., description="Pattern used")
    ingest_id: str | None = Field(default=None, description="Ingest session identifier")
    files: list[FileEntry] | None = Field(default=None, description="Discovered files")
    top_files: list[FileEntry] | None = Field(default=None, description="Largest files")
    security_alerts: list[str] | None = Field(default=None, description="Security warnings")


class IngestErrorResponse(BaseModel):
    """Error response model for the /api/ingest endpoint.

    Attributes
    ----------
    error : str
        Error message describing what went wrong.

    """

    error: str = Field(..., description="Error message")


# Union type for API responses
IngestResponse = Union[IngestSuccessResponse, IngestErrorResponse]


class S3Metadata(BaseModel):
    """Model for S3 metadata structure.

    Attributes
    ----------
    summary : str
        Summary of the ingestion process including token estimates.
    tree : str
        File tree structure of the repository.
    content : str
        Processed content from the repository files.
    files : list[FileEntry] | None
        Per-file metadata for repack UI.
    top_files : list[FileEntry] | None
        Largest files by size.
    security_alerts : list[str] | None
        Security warnings from Repomix.
    ingest_id : str | None
        Ingest session identifier.

    """

    summary: str = Field(..., description="Ingestion summary with token estimates")
    tree: str = Field(..., description="File tree structure")
    content: str = Field(..., description="Processed file content")
    files: list[FileEntry] | None = Field(default=None, description="Discovered files")
    top_files: list[FileEntry] | None = Field(default=None, description="Largest files")
    security_alerts: list[str] | None = Field(default=None, description="Security warnings")
    ingest_id: str | None = Field(default=None, description="Ingest session identifier")


class QueryForm(BaseModel):
    """Form data for the query.

    Attributes
    ----------
    input_text : str
        Text or URL supplied in the form.
    max_file_size : int
        The maximum allowed file size for the input, specified by the user.
    pattern_type : str
        The type of pattern used for the query (``include`` or ``exclude``).
    pattern : str
        Glob/regex pattern string.
    token : str | None
        GitHub personal access token (PAT) for accessing private repositories.

    """

    input_text: str
    max_file_size: int
    pattern_type: str
    pattern: str
    token: str | None = None

    @classmethod
    def as_form(
        cls,
        input_text: StrForm,
        max_file_size: IntForm,
        pattern_type: StrForm,
        pattern: StrForm,
        token: OptStrForm,
    ) -> QueryForm:
        """Create a QueryForm from FastAPI form parameters.

        Parameters
        ----------
        input_text : StrForm
            The input text provided by the user.
        max_file_size : IntForm
            The maximum allowed file size for the input.
        pattern_type : StrForm
            The type of pattern used for the query (``include`` or ``exclude``).
        pattern : StrForm
            Glob/regex pattern string.
        token : OptStrForm
            GitHub personal access token (PAT) for accessing private repositories.

        Returns
        -------
        QueryForm
            The QueryForm instance.

        """
        return cls(
            input_text=input_text,
            max_file_size=max_file_size,
            pattern_type=pattern_type,
            pattern=pattern,
            token=token,
        )
