"""Utility functions for working with files and directories."""

from __future__ import annotations

import locale
import platform
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    locale.setlocale(locale.LC_ALL, "C")

_CHUNK_SIZE = 1024  # bytes
_NUL_BINARY_THRESHOLD = 0.30


def _is_valid_utf8(data: bytes) -> bool:
    """Return ``True`` when *data* is a well-formed UTF-8 byte sequence."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _get_preferred_encodings(chunk: bytes | None = None) -> list[str]:
    """Get list of encodings to try, prioritized for the current platform.

    Parameters
    ----------
    chunk : bytes | None
        Optional leading bytes used to detect UTF-16 BOM markers.

    Returns
    -------
    list[str]
        List of encoding names to try in priority order.

    """
    encodings = ["utf-8-sig", "utf-8"]

    if chunk:
        if chunk.startswith(b"\xff\xfe"):
            encodings.extend(["utf-16", "utf-16le"])
        elif chunk.startswith(b"\xfe\xff"):
            encodings.append("utf-16")

    if platform.system() == "Windows":
        encodings.extend(["gbk", "cp936"])

    locale_encoding = locale.getpreferredencoding()
    if locale_encoding:
        encodings.append(locale_encoding)

    return list(dict.fromkeys(encodings))


def _read_chunk(path: Path) -> bytes | None:
    """Attempt to read the first *size* bytes of *path* in binary mode.

    Parameters
    ----------
    path : Path
        The path to the file to read.

    Returns
    -------
    bytes | None
        The first ``_CHUNK_SIZE`` bytes of ``path``, or ``None`` on any ``OSError``.

    """
    try:
        with path.open("rb") as fp:
            return fp.read(_CHUNK_SIZE)
    except OSError:
        return None


def _decodes(chunk: bytes, encoding: str) -> bool:
    """Return ``True`` if ``chunk`` decodes cleanly with ``encoding``.

    Parameters
    ----------
    chunk : bytes
        The chunk of bytes to decode.
    encoding : str
        The encoding to use to decode the chunk.

    Returns
    -------
    bool
        ``True`` if the chunk decodes cleanly with the encoding, ``False`` otherwise.

    """
    try:
        chunk.decode(encoding)
    except UnicodeDecodeError:
        return False
    return True


def _looks_binary(chunk: bytes) -> bool:
    """Return ``True`` when a byte sample is likely binary data.

    UTF-16 text contains frequent NUL bytes, so NUL presence alone is too
    aggressive. Treat it as binary only when NULs dominate the sample and no
    Unicode BOM identifies it as UTF-16 text.
    """
    if not chunk:
        return False
    if chunk.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    return chunk.count(b"\x00") / len(chunk) > _NUL_BINARY_THRESHOLD
