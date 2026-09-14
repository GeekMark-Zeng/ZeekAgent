"""Model-facing inputs for explicitly requested long-term memory writes."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, field_validator

from zeekagent.domain.memories import MemoryCategory
from zeekagent.domain.models import StrictModel


class RememberMemoryInput(StrictModel):
    content: Annotated[str, Field(min_length=1, max_length=16384)]
    category: MemoryCategory
    source_quote: Annotated[str, Field(min_length=1, max_length=4000)]
    scope: Literal["current", "user", "workspace"] = "current"
    never_forget: StrictBool = False

    @field_validator("content", "source_quote")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Memory content and source evidence cannot be blank.")
        return value
