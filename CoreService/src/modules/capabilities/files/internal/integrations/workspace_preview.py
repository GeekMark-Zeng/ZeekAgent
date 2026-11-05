"""Build a passive preview from an already scoped workspace reader."""

import base64
import codecs
import os
import stat
from collections.abc import Callable
from typing import BinaryIO

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workspace_preview import WorkspacePreview, WorkspacePreviewEntry
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl

TEXT_BYTES = 128 * 1024
IMAGE_BYTES = 2 * 1024 * 1024


def image_type(header: bytes) -> str | None:
    for signature, mime in (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
    ):
        if header.startswith(signature):
            return mime
    return "image/webp" if header.startswith(b"RIFF") and header[8:12] == b"WEBP" else None


def preview(
    files: ReadOnlyFiles,
    control: CaptureControl,
    path: str,
    offset: int,
    limit: int,
    render_text: Callable[[WorkspacePreview, BinaryIO], WorkspacePreview] | None = None,
) -> WorkspacePreview:
    try:
        info = files.target(path).lstat()
        if stat.S_ISDIR(info.st_mode):
            entries = sorted(
                (
                    (key, kind)
                    for key, kind in files.entries(path, control)
                    if kind in {"directory", "file"}
                ),
                key=lambda item: (item[1] != "directory", item[0].casefold(), item[0]),
            )
            return WorkspacePreview(
                path=path,
                kind="directory",
                entries=[
                    WorkspacePreviewEntry(
                        path=key, kind="directory" if kind == "directory" else "file"
                    )
                    for key, kind in entries[offset : offset + limit]
                ],
                next_offset=offset + limit if offset + limit < len(entries) else None,
            )
        with files.regular_file(path, control) as source:
            opened = os.fstat(source.fileno())
            if opened.st_nlink > 1:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Linked files cannot be previewed.", 403
                )
            size = opened.st_size
            head = source.read(16)
            mime = image_type(head)
            if mime and size <= IMAGE_BYTES:
                data = head + source.read(IMAGE_BYTES - len(head))
                return WorkspacePreview(
                    path=path,
                    kind="image",
                    byte_length=size,
                    media_type=mime,
                    content_base64=base64.b64encode(data).decode("ascii"),
                )
            if not mime:
                if render_text:
                    source.seek(0)
                    return render_text(
                        WorkspacePreview(path=path, kind="text", byte_length=size), source
                    )
                data = head + source.read(TEXT_BYTES - len(head))
                encoding = "utf-8-sig"
                if head.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
                    encoding = "utf-32"
                elif head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
                    encoding = "utf-16"
                try:
                    text = codecs.getincrementaldecoder(encoding)().decode(
                        data, final=size <= TEXT_BYTES
                    )
                    if not any(ord(char) < 32 and char not in "\r\n\t\f" for char in text):
                        return WorkspacePreview(
                            path=path,
                            kind="text",
                            text=text,
                            byte_length=size,
                            truncated=size > TEXT_BYTES,
                        )
                except UnicodeError:
                    pass
            return WorkspacePreview(
                path=path, kind="binary", byte_length=size, truncated=bool(mime)
            )
    except (FileNotFoundError, NotADirectoryError) as error:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The workspace entry no longer exists.", 404
        ) from error
