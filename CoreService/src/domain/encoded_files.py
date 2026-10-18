"""Version-four file tool inputs with explicit raw-byte transport."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.file_tools import FilePath
from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_BASE64_CHARACTERS = 4 * ((MAX_FILE_BYTES + 2) // 3)
DEFAULT_READ_BYTES = 32 * 1024


class EncodedReadFileInput(StrictModel):
    path: FilePath
    encoding: Literal["utf-8", "base64"] = "utf-8"
    start_line: Annotated[int, Field(strict=True, ge=1)] | None = None
    max_lines: Annotated[int, Field(strict=True, ge=1, le=2000)] | None = None
    offset: Annotated[int, Field(strict=True, ge=0)] | None = None
    max_bytes: Annotated[int, Field(strict=True, ge=1, le=DEFAULT_READ_BYTES)] | None = None
    expected_digest: Digest | None = None

    @model_validator(mode="after")
    def require_one_pagination_mode(self) -> Self:
        if self.encoding == "utf-8":
            if any(
                value is not None for value in (self.offset, self.max_bytes, self.expected_digest)
            ):
                raise ValueError(
                    "Byte offsets and expected_digest require base64 encoding. "
                    "For UTF-8 text use start_line and max_lines, not offset or max_bytes."
                )
        elif self.start_line is not None or self.max_lines is not None:
            raise ValueError("Line pagination requires UTF-8 encoding.")
        return self


class EncodedWriteFileInput(StrictModel):
    path: FilePath
    content: Annotated[str, Field(max_length=MAX_BASE64_CHARACTERS)]
    encoding: Literal["utf-8", "base64"] = "utf-8"
    expected_digest: Digest | None = None
