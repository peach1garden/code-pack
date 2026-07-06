"""Process a query by parsing input, cloning a repository, and generating a summary."""

from __future__ import annotations

import os
import shutil
import stat
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, cast
from uuid import UUID

from gitingest.clone import clone_repo
from gitingest.config import TMP_BASE_PATH
from gitingest.file_metadata import (
    collect_files_from_tree,
    compute_top_files,
    parse_repomix_file_metrics,
)
from gitingest.ingestion import build_filesystem_tree, ingest_query
from gitingest.output_formatter import finalize_pack_output, format_directory_tree
from gitingest.query_parser import parse_remote_repo
from gitingest.repomix_bridge import RepomixBridgeError, repomix_pack, should_fallback_to_native
from gitingest.schemas.pack_options import PackOptions
from gitingest.utils.git_utils import resolve_commit, validate_github_token
from gitingest.utils.logging_config import get_logger
from gitingest.utils.pattern_utils import apply_gitignores_to_query, process_patterns
from server.models import (
    FileEntry,
    IngestErrorResponse,
    IngestResponse,
    IngestSuccessResponse,
    PatternType,
    RepackRequest,
    S3Metadata,
)
from server.s3_utils import (
    _build_s3_url,
    check_s3_object_exists,
    generate_s3_file_path,
    get_metadata_from_s3,
    is_s3_enabled,
    upload_metadata_to_s3,
    upload_to_s3,
)
from server.server_config import MAX_DISPLAY_SIZE

# Initialize logger for this module
logger = get_logger(__name__)

if TYPE_CHECKING:
    from gitingest.schemas.cloning import CloneConfig
    from gitingest.schemas.ingestion import IngestionQuery


def _merge_pattern_inputs(
    pattern_type: PatternType,
    pattern: str,
    pack_options: PackOptions,
) -> tuple[str | None, str | None]:
    """Merge legacy single-pattern fields with explicit include/ignore pattern boxes."""
    exclude_parts: list[str] = []
    include_parts: list[str] = []

    if pack_options.ignore_patterns:
        exclude_parts.append(pack_options.ignore_patterns)
    if pattern_type == PatternType.EXCLUDE and pattern:
        exclude_parts.append(pattern)

    if pack_options.include_patterns:
        include_parts.append(pack_options.include_patterns)
    if pattern_type == PatternType.INCLUDE and pattern:
        include_parts.append(pattern)

    exclude_input = ",".join(exclude_parts) if exclude_parts else None
    include_input = ",".join(include_parts) if include_parts else None
    return exclude_input, include_input


async def _run_ingestion(
    query: IngestionQuery,
    pack_options: PackOptions,
) -> tuple[str, str, str, list[FileEntry], list[str], str]:
    """Run native or Repomix ingestion depending on pack options."""
    query.pack_options = pack_options
    security_alerts: list[str] = []
    files: list[FileEntry] = []

    if pack_options.needs_repomix_engine():
        repomix_options = pack_options.with_query_patterns(
            include_patterns=query.include_patterns,
            ignore_patterns=query.ignore_patterns,
        )
        try:
            summary, repomix_tree, content, security_alerts = await repomix_pack(
                local_path=query.local_path,
                pack_options=repomix_options,
                subpath=query.subpath,
            )
            files = parse_repomix_file_metrics(
                repomix_tree + "\n" + content,
                repomix_options.repomix_style(),
            )
            if pack_options.directory_structure:
                tree = format_directory_tree(query, build_filesystem_tree(query))
            else:
                tree = ""
        except RepomixBridgeError:
            if should_fallback_to_native():
                logger.warning("Repomix failed, falling back to native ingest", extra={"slug": query.slug})
                summary, tree, content = ingest_query(query)
                files = collect_files_from_tree(build_filesystem_tree(query))
            else:
                raise
    else:
        summary, tree, content = ingest_query(query)
        files = collect_files_from_tree(build_filesystem_tree(query))

    summary, tree, content, digest_content = finalize_pack_output(
        summary,
        tree,
        content,
        files_count=len(files),
        output_style=pack_options.output_style,
    )
    return summary, tree, content, files, security_alerts, digest_content


def _mark_selected_files(files: list[FileEntry], selected_paths: set[str] | None = None) -> list[FileEntry]:
    if not selected_paths:
        return files
    marked: list[FileEntry] = []
    for entry in files:
        marked.append(
            FileEntry(
                path=entry.path,
                chars=entry.chars,
                tokens=entry.tokens,
                selected=entry.path in selected_paths,
            ),
        )
    return marked


def _build_success_response(
    *,
    query: IngestionQuery,
    input_text: str,
    short_repo_url: str,
    summary: str,
    tree: str,
    content: str,
    digest_url: str,
    max_file_size: int,
    pattern_type: PatternType,
    pattern: str,
    files: list[FileEntry],
    security_alerts: list[str],
    selected_paths: set[str] | None = None,
) -> IngestSuccessResponse:
    marked_files = _mark_selected_files(files, selected_paths)
    top_files = compute_top_files(marked_files)
    display_content = content
    if len(display_content) > MAX_DISPLAY_SIZE:
        display_content = (
            f"(Files content cropped to {int(MAX_DISPLAY_SIZE / 1_000)}k characters, "
            "download full ingest to see more)\n" + display_content[:MAX_DISPLAY_SIZE]
        )

    return IngestSuccessResponse(
        repo_url=input_text,
        short_repo_url=short_repo_url,
        summary=summary,
        digest_url=digest_url,
        tree=tree,
        content=display_content,
        default_max_file_size=max_file_size,
        pattern_type=pattern_type.value,
        pattern=pattern,
        ingest_id=str(query.id),
        files=marked_files,
        top_files=top_files,
        security_alerts=security_alerts or None,
    )


def _cleanup_repository(clone_config: CloneConfig) -> None:
    """Clean up the cloned repository after processing."""
    try:
        local_path = Path(clone_config.local_path)
        if local_path.exists():
            _remove_tree(local_path)
            logger.info("Successfully cleaned up repository", extra={"local_path": str(local_path)})
    except (PermissionError, OSError):
        logger.exception("Could not delete repository", extra={"local_path": str(clone_config.local_path)})


def _remove_tree(path: Path) -> None:
    """Remove a directory tree, clearing read-only files on Windows."""

    def _on_rm_error(func: object, target: str, exc_info: object) -> None:
        exc = exc_info[1] if isinstance(exc_info, tuple) else exc_info
        if not isinstance(exc, PermissionError):
            raise exc
        os.chmod(target, stat.S_IWRITE)
        if func in (os.unlink, os.rmdir):
            func(target)  # type: ignore[operator]

    shutil.rmtree(path, onerror=_on_rm_error)


async def _check_s3_cache(
    query: IngestionQuery,
    input_text: str,
    max_file_size: int,
    pattern_type: str,
    pattern: str,
    token: str | None,
    pack_options: PackOptions,
) -> IngestSuccessResponse | None:
    """Check if digest already exists on S3 and return response if found.

    Parameters
    ----------
    query : IngestionQuery
        The parsed query object.
    input_text : str
        Original input text.
    max_file_size : int
        Maximum file size in KB.
    pattern_type : str
        Pattern type (include/exclude).
    pattern : str
        Pattern string.
    token : str | None
        GitHub token.

    Returns
    -------
    IngestSuccessResponse | None
        Response if file exists on S3, None otherwise.

    """
    if not is_s3_enabled():
        return None

    try:
        # Use git ls-remote to get commit SHA without cloning
        clone_config = query.extract_clone_config()
        logger.info("Resolving commit for S3 cache check", extra={"repo_url": query.url})
        query.commit = await resolve_commit(clone_config, token=token)
        logger.info("Commit resolved successfully", extra={"repo_url": query.url, "commit": query.commit})

        # Generate S3 file path using the resolved commit
        s3_file_path = generate_s3_file_path(
            source=query.url,
            user_name=cast("str", query.user_name),
            repo_name=cast("str", query.repo_name),
            commit=query.commit,
            subpath=query.subpath,
            include_patterns=query.include_patterns,
            ignore_patterns=query.ignore_patterns,
            pack_options=pack_options,
        )

        # Check if file exists on S3
        if check_s3_object_exists(s3_file_path):
            # File exists on S3, serve it directly without cloning
            s3_url = _build_s3_url(s3_file_path)
            query.s3_url = s3_url

            short_repo_url = f"{query.user_name}/{query.repo_name}"

            # Try to get cached metadata
            metadata = get_metadata_from_s3(s3_file_path)

            if metadata:
                summary = metadata.summary
                tree = metadata.tree
                content = metadata.content
                files = metadata.files or []
                top_files = metadata.top_files or compute_top_files(files)
                security_alerts = metadata.security_alerts or []
            else:
                summary = "Digest served from cache (S3). Download the full digest to see content details."
                tree = "Digest served from cache. Download the full digest to see the file tree."
                content = "Digest served from cache. Download the full digest to see the content."
                files = []
                top_files = []
                security_alerts = []

            display_content = content
            if len(display_content) > MAX_DISPLAY_SIZE:
                display_content = (
                    f"(Files content cropped to {int(MAX_DISPLAY_SIZE / 1_000)}k characters, "
                    "download full ingest to see more)\n" + display_content[:MAX_DISPLAY_SIZE]
                )

            return IngestSuccessResponse(
                repo_url=input_text,
                short_repo_url=short_repo_url,
                summary=summary,
                digest_url=s3_url,
                tree=tree,
                content=display_content,
                default_max_file_size=max_file_size,
                pattern_type=pattern_type,
                pattern=pattern,
                ingest_id=metadata.ingest_id if metadata and metadata.ingest_id else str(query.id),
                files=files or None,
                top_files=top_files or None,
                security_alerts=security_alerts or None,
            )
    except Exception as exc:
        # Log the exception but don't fail the entire request
        logger.warning("S3 cache check failed, falling back to normal cloning", extra={"error": str(exc)})

    logger.info("Digest not found in S3 cache, proceeding with normal cloning", extra={"repo_url": query.url})
    return None


def _store_digest_content(
    query: IngestionQuery,
    clone_config: CloneConfig,
    digest_content: str,
    summary: str,
    tree: str,
    content: str,
    pack_options: PackOptions,
    files: list[FileEntry],
    security_alerts: list[str],
) -> None:
    """Store digest content either to S3 or locally based on configuration.

    Parameters
    ----------
    query : IngestionQuery
        The query object containing repository information.
    clone_config : CloneConfig
        The clone configuration object.
    digest_content : str
        The complete digest content to store.
    summary : str
        The summary content for metadata.
    tree : str
        The tree content for metadata.
    content : str
        The file content for metadata.

    """
    if is_s3_enabled():
        # Upload to S3 instead of storing locally
        s3_file_path = generate_s3_file_path(
            source=query.url,
            user_name=cast("str", query.user_name),
            repo_name=cast("str", query.repo_name),
            commit=query.commit,
            subpath=query.subpath,
            include_patterns=query.include_patterns,
            ignore_patterns=query.ignore_patterns,
            pack_options=pack_options,
        )
        s3_url = upload_to_s3(content=digest_content, s3_file_path=s3_file_path, ingest_id=query.id)

        # Also upload metadata JSON for caching
        metadata = S3Metadata(
            summary=summary,
            tree=tree,
            content=content,
            files=files,
            top_files=compute_top_files(files),
            security_alerts=security_alerts or None,
            ingest_id=str(query.id),
        )
        try:
            upload_metadata_to_s3(metadata=metadata, s3_file_path=s3_file_path, ingest_id=query.id)
            logger.info("Successfully uploaded metadata to S3")
        except Exception as metadata_exc:
            # Log the error but don't fail the entire request
            logger.warning("Failed to upload metadata to S3", extra={"error": str(metadata_exc)})

        # Store S3 URL in query for later use
        query.s3_url = s3_url
    else:
        # Store locally
        local_txt_file = Path(clone_config.local_path).with_suffix(".txt")
        with local_txt_file.open("w", encoding="utf-8") as f:
            f.write(digest_content)


def _generate_digest_url(query: IngestionQuery) -> str:
    """Generate the digest URL based on S3 configuration.

    Parameters
    ----------
    query : IngestionQuery
        The query object containing repository information.

    Returns
    -------
    str
        The digest URL.

    Raises
    ------
    RuntimeError
        If S3 is enabled but no S3 URL was generated.

    """
    if is_s3_enabled():
        digest_url = getattr(query, "s3_url", None)
        if not digest_url:
            # This should not happen if S3 upload was successful
            msg = "S3 is enabled but no S3 URL was generated"
            raise RuntimeError(msg)
        return digest_url
    return f"/api/download/file/{query.id}"


async def process_query(
    input_text: str,
    max_file_size: int,
    pattern_type: PatternType,
    pattern: str,
    token: str | None = None,
    pack_options: PackOptions | None = None,
    selected_paths: set[str] | None = None,
) -> IngestResponse:
    """Process a query by parsing input, cloning a repository, and generating a summary.

    Handle user input, process Git repository data, and prepare
    a response for rendering a template with the processed results or an error message.

    Parameters
    ----------
    input_text : str
        Input text provided by the user, typically a Git repository URL or slug.
    max_file_size : int
        Max file size in KB to be include in the digest.
    pattern_type : PatternType
        Type of pattern to use (either "include" or "exclude")
    pattern : str
        Pattern to include or exclude in the query, depending on the pattern type.
    token : str | None
        GitHub personal access token (PAT) for accessing private repositories.
    pack_options : PackOptions | None
        Advanced pack options; defaults to native fast-path settings.

    Returns
    -------
    IngestResponse
        A union type, corresponding to IngestErrorResponse or IngestSuccessResponse

    Raises
    ------
    RuntimeError
        If the commit hash is not found (should never happen).

    """
    if token:
        validate_github_token(token)

    resolved_pack_options = pack_options or PackOptions()

    try:
        query = await parse_remote_repo(input_text, token=token)
    except Exception as exc:
        logger.warning("Failed to parse remote repository", extra={"input_text": input_text, "error": str(exc)})
        return IngestErrorResponse(error=str(exc))

    query.url = cast("str", query.url)
    query.max_file_size = max_file_size * 1024  # Convert to bytes since we currently use KB in higher levels

    exclude_input, include_input = _merge_pattern_inputs(pattern_type, pattern, resolved_pack_options)
    query.ignore_patterns, query.include_patterns = process_patterns(
        exclude_patterns=exclude_input,
        include_patterns=include_input,
    )

    # Check if digest already exists on S3 before cloning
    s3_response = await _check_s3_cache(
        query=query,
        input_text=input_text,
        max_file_size=max_file_size,
        pattern_type=pattern_type.value,
        pattern=pattern,
        token=token,
        pack_options=resolved_pack_options,
    )
    if s3_response:
        return s3_response

    clone_config = query.extract_clone_config()
    await clone_repo(clone_config, token=token)
    apply_gitignores_to_query(query)

    short_repo_url = f"{query.user_name}/{query.repo_name}"

    # The commit hash should always be available at this point
    if not query.commit:
        msg = "Unexpected error: no commit hash found"
        raise RuntimeError(msg)

    try:
        summary, tree, content, files, security_alerts, digest_content = await _run_ingestion(
            query,
            resolved_pack_options,
        )
        _store_digest_content(
            query,
            clone_config,
            digest_content,
            summary,
            tree,
            content,
            resolved_pack_options,
            files,
            security_alerts,
        )
    except Exception as exc:
        _print_error(query.url, exc, max_file_size, pattern_type, pattern)
        # Clean up repository even if processing failed
        _cleanup_repository(clone_config)
        return IngestErrorResponse(error=str(exc) or f"{type(exc).__name__}")

    _print_success(
        url=query.url,
        max_file_size=max_file_size,
        pattern_type=pattern_type,
        pattern=pattern,
        summary=summary,
    )

    digest_url = _generate_digest_url(query)

    # Clean up the repository after successful processing
    _cleanup_repository(clone_config)

    return _build_success_response(
        query=query,
        input_text=input_text,
        short_repo_url=short_repo_url,
        summary=summary,
        tree=tree,
        content=content,
        digest_url=digest_url,
        max_file_size=max_file_size,
        pattern_type=pattern_type,
        pattern=pattern,
        files=files,
        security_alerts=security_alerts,
        selected_paths=selected_paths,
    )


def _resolve_upload_source_dir(ingest_id: uuid.UUID) -> Path | None:
    """Locate extracted upload files for a prior ingest session."""
    workspace = (TMP_BASE_PATH / str(ingest_id)).resolve()
    if not str(workspace).startswith(str(TMP_BASE_PATH.resolve())):
        return None

    files_dir = workspace / "files"
    if files_dir.is_dir() and any(files_dir.iterdir()):
        return files_dir

    extracted_dir = workspace / "extracted"
    if extracted_dir.is_dir():
        children = [path for path in extracted_dir.iterdir() if path.is_dir()]
        if len(children) == 1 and len(list(extracted_dir.iterdir())) == 1:
            return children[0]
        if any(extracted_dir.iterdir()):
            return extracted_dir

    return None


async def process_repack(repack_request: RepackRequest) -> IngestResponse:
    """Re-ingest using only the selected file paths."""
    if repack_request.ingest_id or repack_request.input_text.startswith("upload://"):
        return await _process_local_repack(repack_request)

    return await process_query(
        input_text=repack_request.input_text,
        max_file_size=repack_request.max_file_size,
        pattern_type=repack_request.pattern_type,
        pattern=repack_request.pattern,
        token=repack_request.token,
        pack_options=repack_request.to_pack_options(),
        selected_paths=set(repack_request.selected_files),
    )


async def _process_local_repack(repack_request: RepackRequest) -> IngestResponse:
    """Re-pack selected files from a prior local upload session."""
    if not repack_request.ingest_id:
        return IngestErrorResponse(error="缺少上传会话 ID，请重新上传后再试。")

    try:
        ingest_id = uuid.UUID(repack_request.ingest_id)
    except ValueError:
        return IngestErrorResponse(error="无效的上传会话 ID。")

    source_dir = _resolve_upload_source_dir(ingest_id)
    if source_dir is None:
        return IngestErrorResponse(error="上传会话已过期或不存在，请重新上传后再试。")

    return await process_local_query(
        local_path=source_dir,
        max_file_size=repack_request.max_file_size,
        pack_options=repack_request.to_pack_options(),
        upload_id=ingest_id,
    )


async def process_local_query(
    local_path: Path,
    max_file_size: int,
    pack_options: PackOptions | None = None,
    *,
    slug: str | None = None,
    upload_id: uuid.UUID | None = None,
) -> IngestResponse:
    """Ingest an extracted upload directory without cloning a remote repository."""
    import uuid as uuid_module

    from gitingest.query_parser import parse_local_dir_path

    resolved_pack_options = pack_options or PackOptions()
    query = parse_local_dir_path(str(local_path))
    if slug:
        query.slug = slug
    query.id = upload_id or uuid_module.uuid4()
    query.max_file_size = max_file_size * 1024
    query.url = f"upload://{query.slug}"
    query.user_name = "upload"
    query.repo_name = query.slug
    query.commit = "local"

    exclude_input, include_input = _merge_pattern_inputs(PatternType.EXCLUDE, "", resolved_pack_options)
    query.ignore_patterns, query.include_patterns = process_patterns(
        exclude_patterns=exclude_input,
        include_patterns=include_input,
    )
    apply_gitignores_to_query(query)

    short_repo_url = f"upload/{query.slug}"
    input_text = query.url

    try:
        summary, tree, content, files, security_alerts, digest_content = await _run_ingestion(
            query,
            resolved_pack_options,
        )

        local_txt_file = query.local_path.with_suffix(".txt")
        local_txt_file.write_text(digest_content, encoding="utf-8")
        query.s3_url = None
    except Exception as exc:
        return IngestErrorResponse(error=str(exc) or f"{type(exc).__name__}")

    digest_url = f"/api/download/file/{query.id}"

    return _build_success_response(
        query=query,
        input_text=input_text,
        short_repo_url=short_repo_url,
        summary=summary,
        tree=tree,
        content=content,
        digest_url=digest_url,
        max_file_size=max_file_size,
        pattern_type=PatternType.EXCLUDE,
        pattern="",
        files=files,
        security_alerts=security_alerts,
    )


def _print_query(url: str, max_file_size: int, pattern_type: str, pattern: str) -> None:
    """Print a formatted summary of the query details for debugging.

    Parameters
    ----------
    url : str
        The URL associated with the query.
    max_file_size : int
        The maximum file size allowed for the query, in bytes.
    pattern_type : str
        Specifies the type of pattern to use, either "include" or "exclude".
    pattern : str
        The actual pattern string to include or exclude in the query.

    """
    default_max_file_kb = 50
    logger.info(
        "Processing query",
        extra={
            "url": url,
            "max_file_size_kb": int(max_file_size / 1024),
            "pattern_type": pattern_type,
            "pattern": pattern,
            "custom_size": int(max_file_size / 1024) != default_max_file_kb,
        },
    )


def _print_error(url: str, exc: Exception, max_file_size: int, pattern_type: str, pattern: str) -> None:
    """Print a formatted error message for debugging.

    Parameters
    ----------
    url : str
        The URL associated with the query that caused the error.
    exc : Exception
        The exception raised during the query or process.
    max_file_size : int
        The maximum file size allowed for the query, in bytes.
    pattern_type : str
        Specifies the type of pattern to use, either "include" or "exclude".
    pattern : str
        The actual pattern string to include or exclude in the query.

    """
    logger.error(
        "Query processing failed",
        extra={
            "url": url,
            "max_file_size_kb": int(max_file_size / 1024),
            "pattern_type": pattern_type,
            "pattern": pattern,
            "error": str(exc),
        },
    )


def _print_success(url: str, max_file_size: int, pattern_type: str, pattern: str, summary: str) -> None:
    """Print a formatted success message for debugging.

    Parameters
    ----------
    url : str
        The URL associated with the successful query.
    max_file_size : int
        The maximum file size allowed for the query, in bytes.
    pattern_type : str
        Specifies the type of pattern to use, either "include" or "exclude".
    pattern : str
        The actual pattern string to include or exclude in the query.
    summary : str
        A summary of the query result, including details like estimated tokens.

    """
    extra: dict[str, str | int | bool] = {
        "url": url,
        "max_file_size_kb": int(max_file_size / 1024),
        "pattern_type": pattern_type,
        "pattern": pattern,
    }
    token_marker = "Estimated tokens:"
    if token_marker in summary:
        extra["estimated_tokens"] = summary[summary.index(token_marker) + len("Estimated ") :]
    logger.info("Query processing completed successfully", extra=extra)
