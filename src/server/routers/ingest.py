"""Ingest endpoint for the API."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path
from typing import Union

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from starlette.datastructures import UploadFile as StarletteUploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from prometheus_client import Counter

from gitingest.config import TMP_BASE_PATH
from gitingest.schemas.pack_options import OutputStyle, PackOptions
from gitingest.upload_utils import (
    UnsafeArchiveError,
    cleanup_path,
    humanize_upload_error,
    safe_extract_zip,
    save_uploaded_files,
    zip_max_files,
)
from server.models import IngestRequest, RepackRequest
from server.routers_utils import COMMON_INGEST_RESPONSES, _perform_ingestion, _perform_repack, _wrap_ingest_result
from server.query_processor import process_local_query
from server.s3_utils import is_s3_enabled
from server.server_config import DEFAULT_FILE_SIZE_KB
from server.server_utils import limiter

ingest_counter = Counter("gitingest_ingest_total", "Number of ingests", ["status", "url"])
repack_counter = Counter("gitingest_repack_total", "Number of repacks", ["status"])
upload_counter = Counter("gitingest_upload_total", "Number of uploads", ["status"])

router = APIRouter()


def _parse_bool_form(value: str | None, *, default: bool) -> bool:
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _pack_options_from_form(
    *,
    output_style: str | None,
    compress: str | None,
    remove_comments: str | None,
    remove_empty_lines: str | None,
    show_line_numbers: str | None,
    output_parsable: str | None,
    file_summary: str | None,
    directory_structure: str | None,
    include_patterns: str | None,
    ignore_patterns: str | None,
) -> PackOptions:
    style = OutputStyle(output_style or OutputStyle.DIGEST.value)
    return PackOptions(
        output_style=style,
        compress=_parse_bool_form(compress, default=False),
        remove_comments=_parse_bool_form(remove_comments, default=False),
        remove_empty_lines=_parse_bool_form(remove_empty_lines, default=False),
        show_line_numbers=_parse_bool_form(show_line_numbers, default=False),
        output_parsable=_parse_bool_form(output_parsable, default=False),
        file_summary=_parse_bool_form(file_summary, default=True),
        directory_structure=_parse_bool_form(directory_structure, default=True),
        include_patterns=(include_patterns or "").strip(),
        ignore_patterns=(ignore_patterns or "").strip(),
    )


def _upload_multipart_limits() -> tuple[int, int]:
    """Return Starlette multipart parser limits aligned with app upload guards."""
    return max(zip_max_files() + 100, 1000), 100


def _form_text(form: object, key: str) -> str | None:
    value = form.get(key)  # type: ignore[attr-defined]
    if value is None or isinstance(value, (StarletteUploadFile, UploadFile)):
        return None
    return str(value)


def _form_upload_files(form: object) -> list[UploadFile]:
    items = form.getlist("files")  # type: ignore[attr-defined]
    return [item for item in items if isinstance(item, (StarletteUploadFile, UploadFile))]


@router.post("/api/ingest", responses=COMMON_INGEST_RESPONSES)
@limiter.limit("10/minute")
async def api_ingest(
    request: Request,  # noqa: ARG001 (unused-function-argument) # pylint: disable=unused-argument
    ingest_request: IngestRequest,
) -> JSONResponse:
    """Ingest a Git repository and return processed content.

    **This endpoint processes a Git repository by cloning it, analyzing its structure,**
    and returning a summary with the repository's content. The response includes
    file tree structure, processed content, and metadata about the ingestion.

    **Parameters**

    - **ingest_request** (`IngestRequest`): Pydantic model containing ingestion parameters

    **Returns**

    - **JSONResponse**: Success response with ingestion results or error response with appropriate HTTP status code

    """
    response = await _perform_ingestion(
        input_text=ingest_request.input_text,
        max_file_size=ingest_request.max_file_size,
        pattern_type=ingest_request.pattern_type.value,
        pattern=ingest_request.pattern,
        token=ingest_request.token,
        pack_options=ingest_request.to_pack_options(),
    )
    # limit URL to 255 characters
    ingest_counter.labels(status=response.status_code, url=ingest_request.input_text[:255]).inc()
    return response


@router.post("/api/repack", responses=COMMON_INGEST_RESPONSES)
@limiter.limit("10/minute")
async def api_repack(
    request: Request,  # noqa: ARG001 (unused-function-argument) # pylint: disable=unused-argument
    repack_request: RepackRequest,
) -> JSONResponse:
    """Re-pack a repository using only the selected file paths."""
    response = await _perform_repack(repack_request)
    repack_counter.labels(status=response.status_code).inc()
    return response


@router.post("/api/ingest/upload", responses=COMMON_INGEST_RESPONSES)
@limiter.limit("10/minute")
async def api_ingest_upload(
    request: Request,
) -> JSONResponse:
    """Ingest an uploaded ZIP archive or folder and return processed content."""
    if is_s3_enabled():
        error = JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"error": "Upload ingest is not available when S3 is enabled."},
        )
        upload_counter.labels(status=error.status_code).inc()
        return error

    max_files_limit, max_fields_limit = _upload_multipart_limits()
    form = await request.form(max_files=max_files_limit, max_fields=max_fields_limit)

    max_file_size = int(_form_text(form, "max_file_size") or DEFAULT_FILE_SIZE_KB)
    archive_field = form.get("archive")
    archive = archive_field if isinstance(archive_field, (StarletteUploadFile, UploadFile)) else None
    files = _form_upload_files(form)

    output_style = _form_text(form, "output_style")
    compress = _form_text(form, "compress")
    remove_comments = _form_text(form, "remove_comments")
    remove_empty_lines = _form_text(form, "remove_empty_lines")
    show_line_numbers = _form_text(form, "show_line_numbers")
    output_parsable = _form_text(form, "output_parsable")
    file_summary = _form_text(form, "file_summary")
    directory_structure = _form_text(form, "directory_structure")
    include_patterns = _form_text(form, "include_patterns")
    ignore_patterns = _form_text(form, "ignore_patterns")

    if (archive is None or not archive.filename) and not files:
        error = JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": "Provide a ZIP archive or folder files to upload."},
        )
        upload_counter.labels(status=error.status_code).inc()
        return error

    upload_id = uuid.uuid4()
    workspace = TMP_BASE_PATH / str(upload_id)
    workspace.mkdir(parents=True, exist_ok=True)
    source_dir: Path | None = None
    slug = "upload"
    response: JSONResponse

    try:
        if archive and archive.filename:
            slug = Path(archive.filename).stem or slug
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                tmp.write(await archive.read())
                zip_path = Path(tmp.name)
            try:
                source_dir = safe_extract_zip(zip_path, workspace / "extracted")
            finally:
                zip_path.unlink(missing_ok=True)
        elif files:
            max_files = zip_max_files()
            file_count = sum(1 for item in files if item.filename)
            if file_count > max_files:
                msg = f"Too many uploaded files (max {max_files})"
                raise UnsafeArchiveError(msg)

            payloads: list[tuple[str, bytes]] = []
            for item in files:
                if not item.filename:
                    continue
                payloads.append((item.filename.replace("\\", "/"), await item.read()))
            if not payloads:
                raise UnsafeArchiveError("No files received in folder upload")
            slug = Path(payloads[0][0]).parts[0] if "/" in payloads[0][0] else slug
            source_dir = save_uploaded_files(payloads, workspace / "files")

        if source_dir is None:
            raise UnsafeArchiveError("Failed to prepare uploaded content")

        pack_options = _pack_options_from_form(
            output_style=output_style,
            compress=compress,
            remove_comments=remove_comments,
            remove_empty_lines=remove_empty_lines,
            show_line_numbers=show_line_numbers,
            output_parsable=output_parsable,
            file_summary=file_summary,
            directory_structure=directory_structure,
            include_patterns=include_patterns,
            ignore_patterns=ignore_patterns,
        )

        result = await process_local_query(
            local_path=source_dir,
            max_file_size=max_file_size,
            pack_options=pack_options,
            slug=slug,
            upload_id=upload_id,
        )
        response = _wrap_ingest_result(result)
    except UnsafeArchiveError as exc:
        cleanup_path(workspace)
        response = JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": humanize_upload_error(str(exc))},
        )
    except Exception as exc:
        cleanup_path(workspace)
        response = JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content={"error": str(exc)})
    finally:
        if response.status_code != status.HTTP_200_OK:
            cleanup_path(workspace)

    upload_counter.labels(status=response.status_code).inc()
    return response


@router.get("/api/{user}/{repository}", responses=COMMON_INGEST_RESPONSES)
@limiter.limit("10/minute")
async def api_ingest_get(
    request: Request,  # noqa: ARG001 (unused-function-argument) # pylint: disable=unused-argument
    user: str,
    repository: str,
    max_file_size: int = DEFAULT_FILE_SIZE_KB,
    pattern_type: str = "exclude",
    pattern: str = "",
    token: str = "",
) -> JSONResponse:
    """Ingest a GitHub repository via GET and return processed content.

    **This endpoint processes a GitHub repository by analyzing its structure and returning a summary**
    with the repository's content. The response includes file tree structure, processed content, and
    metadata about the ingestion. All ingestion parameters are optional and can be provided as query parameters.

    **Path Parameters**
    - **user** (`str`): GitHub username or organization
    - **repository** (`str`): GitHub repository name

    **Query Parameters**
    - **max_file_size** (`int`, optional): Maximum file size in KB to include in the digest (default: 5120 KB)
    - **pattern_type** (`str`, optional): Type of pattern to use ("include" or "exclude", default: "exclude")
    - **pattern** (`str`, optional): Pattern to include or exclude in the query (default: "")
    - **token** (`str`, optional): GitHub personal access token for private repositories (default: "")

    **Returns**
    - **JSONResponse**: Success response with ingestion results or error response with appropriate HTTP status code
    """
    response = await _perform_ingestion(
        input_text=f"{user}/{repository}",
        max_file_size=max_file_size,
        pattern_type=pattern_type,
        pattern=pattern,
        token=token or None,
    )
    # limit URL to 255 characters
    ingest_counter.labels(status=response.status_code, url=f"{user}/{repository}"[:255]).inc()
    return response


@router.get("/api/download/file/{ingest_id}", response_model=None)
async def download_ingest(
    ingest_id: uuid.UUID,
) -> Union[RedirectResponse, FileResponse]:  # noqa: FA100 (future-rewritable-type-annotation) (pydantic)
    """Download the first text file produced for an ingest ID.

    **This endpoint retrieves the first ``*.txt`` file produced during the ingestion process**
    and returns it as a downloadable file. When S3 is enabled, this endpoint is disabled
    and clients should use the S3 URL provided in the ingest response instead.

    **Parameters**

    - **ingest_id** (`UUID`): Identifier that the ingest step emitted

    **Returns**

    - **FileResponse**: Streamed response with media type ``text/plain`` for local files

    **Raises**

    - **HTTPException**: **503** - endpoint is disabled when S3 is enabled
    - **HTTPException**: **404** - digest directory is missing or contains no ``*.txt`` file
    - **HTTPException**: **403** - the process lacks permission to read the directory or file

    """
    # Disable download endpoint when S3 is enabled
    if is_s3_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Download endpoint is disabled when S3 is enabled. "
            "Use the S3 URL provided in the ingest response instead.",
        )

    # Fall back to local file serving
    # Normalize and validate the directory path
    directory = (TMP_BASE_PATH / str(ingest_id)).resolve()
    if not str(directory).startswith(str(TMP_BASE_PATH.resolve())):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Invalid ingest ID: {ingest_id!r}")

    if not directory.is_dir():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Digest {ingest_id!r} not found")

    try:
        first_txt_file = next(directory.rglob("*.txt"))
    except StopIteration as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No .txt file found for digest {ingest_id!r}",
        ) from exc

    try:
        return FileResponse(path=first_txt_file, media_type="text/plain", filename=first_txt_file.name)
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permission denied for {first_txt_file}",
        ) from exc
