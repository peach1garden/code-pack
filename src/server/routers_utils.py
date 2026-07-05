"""Utility functions for the ingest endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import status
from fastapi.responses import JSONResponse

from gitingest.schemas.pack_options import PackOptions
from server.models import IngestErrorResponse, IngestSuccessResponse, PatternType, RepackRequest
from server.query_processor import process_query, process_repack

COMMON_INGEST_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_200_OK: {"model": IngestSuccessResponse, "description": "Successful ingestion"},
    status.HTTP_400_BAD_REQUEST: {"model": IngestErrorResponse, "description": "Bad request or processing error"},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": IngestErrorResponse, "description": "Internal server error"},
}


def _wrap_ingest_result(result: IngestSuccessResponse | IngestErrorResponse) -> JSONResponse:
    if isinstance(result, IngestErrorResponse):
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=result.model_dump())
    return JSONResponse(status_code=status.HTTP_200_OK, content=result.model_dump())


async def _perform_ingestion(
    input_text: str,
    max_file_size: int,
    pattern_type: str,
    pattern: str,
    token: str | None,
    pack_options: PackOptions | None = None,
) -> JSONResponse:
    """Run ``process_query`` and wrap the result in a ``FastAPI`` ``JSONResponse``.

    Consolidates error handling shared by the ``POST`` and ``GET`` ingest endpoints.
    """
    try:
        pattern_type_enum = PatternType(pattern_type)

        result = await process_query(
            input_text=input_text,
            max_file_size=max_file_size,
            pattern_type=pattern_type_enum,
            pattern=pattern,
            token=token,
            pack_options=pack_options,
        )

        return _wrap_ingest_result(result)

    except ValueError as ve:
        error_response = IngestErrorResponse(error=f"Validation error: {ve!s}")
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=error_response.model_dump())

    except Exception as exc:
        error_response = IngestErrorResponse(error=f"Internal server error: {exc!s}")
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=error_response.model_dump())


async def _perform_repack(repack_request: RepackRequest) -> JSONResponse:
    """Run ``process_repack`` for a subset of selected files."""
    try:
        result = await process_repack(
            input_text=repack_request.input_text,
            max_file_size=repack_request.max_file_size,
            pattern_type=repack_request.pattern_type,
            pattern=repack_request.pattern,
            token=repack_request.token,
            pack_options=repack_request.to_pack_options(),
            selected_files=repack_request.selected_files,
        )
        return _wrap_ingest_result(result)

    except ValueError as ve:
        error_response = IngestErrorResponse(error=f"Validation error: {ve!s}")
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=error_response.model_dump())

    except Exception as exc:
        error_response = IngestErrorResponse(error=f"Internal server error: {exc!s}")
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=error_response.model_dump())
