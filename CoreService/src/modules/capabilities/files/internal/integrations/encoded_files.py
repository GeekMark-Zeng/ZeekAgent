"""Bounded Base64 pages and exact decoding for managed regular-file effects."""

import base64
import binascii
from typing import Any

from zeekagent.domain.encoded_files import DEFAULT_READ_BYTES, EncodedReadFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.integrations.file_content import read_text_page
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.contracts.api.blob_identity import content_digest


def decode_file_content(content: str, encoding: str, max_bytes: int) -> bytes:
    if encoding == "utf-8":
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The content is not valid UTF-8 text.", 422
            ) from None
    elif encoding == "base64":
        if len(content) > 4 * ((max_bytes + 2) // 3):
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "The replacement exceeds the file limit.", 413
            )
        try:
            data = base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Use canonical standard Base64 without whitespace.", 422
            ) from None
        if base64.b64encode(data).decode("ascii") != content:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Use canonical standard Base64 padding and pad bits.",
                422,
            )
    else:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Unsupported file content encoding.", 422)
    if len(data) > max_bytes:
        raise ServiceError(
            ErrorCode.CAPACITY_EXCEEDED, "The replacement exceeds the file limit.", 413
        )
    return data


def read_encoded_file(
    files: ReadOnlyFiles, request: EncodedReadFileInput, control: CaptureControl
) -> dict[str, Any]:
    if request.encoding == "utf-8":
        return files.read_file(request.path, request.start_line or 1, request.max_lines, control)
    data = files.bytes(request.path, control)
    return read_encoded_bytes(data, request, files.max_output_bytes)


def read_encoded_bytes(
    data: bytes, request: EncodedReadFileInput, max_output_bytes: int = 64 * 1024
) -> dict[str, Any]:
    if request.encoding == "utf-8":
        return read_text_page(
            data, request.path, request.start_line or 1, request.max_lines, max_output_bytes
        )
    digest = content_digest(data)
    if request.expected_digest is not None and request.expected_digest != digest:
        raise ServiceError(
            ErrorCode.MERGE_CONFLICT, "The file changed between byte pages; restart the read.", 409
        )
    offset = request.offset or 0
    if offset > len(data):
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The byte offset exceeds the file size.", 422)
    limit = min(request.max_bytes or DEFAULT_READ_BYTES, (max_output_bytes // 4) * 3)
    if limit < 1:
        raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "The byte output limit is too small.", 413)
    page = data[offset : offset + limit]
    end = offset + len(page)
    return {
        "path": request.path,
        "encoding": "base64",
        "content": base64.b64encode(page).decode("ascii"),
        "digest": digest,
        "byte_length": len(data),
        "offset": offset,
        "next_offset": end if end < len(data) else None,
    }
