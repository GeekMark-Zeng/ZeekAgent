"""Bounded content-search inputs for native agent tools."""

from typing import Annotated

from pydantic import Field, StrictBool, field_validator

from zeekagent.domain.models import StrictModel


class ContentSearchInput(StrictModel):
    pattern: Annotated[str, Field(min_length=1, max_length=4096)]
    path: Annotated[str, Field(min_length=1, max_length=4096)] = "."
    regex: StrictBool = Field(
        default=False,
        description="Use ripgrep Rust regex syntax. Look-around and backreferences "
        "are unsupported. The default false searches literal text.",
    )
    case_sensitive: StrictBool = True
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200

    @field_validator("pattern")
    @classmethod
    def single_line(cls, value: str) -> str:
        if any(char in value for char in "\r\n\x00"):
            raise ValueError("Search expressions must be nonempty single-line strings.")
        return value
