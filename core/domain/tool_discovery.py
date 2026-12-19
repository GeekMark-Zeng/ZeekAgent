"""Local metadata lookup; discovering a tool never authorizes its execution."""

from typing import Annotated

from pydantic import Field

from zeekagent.domain.models import StrictModel


class SearchToolsInput(StrictModel):
    query: Annotated[str, Field(min_length=1, max_length=160, pattern=r"\S")]
    load: bool = Field(
        default=False,
        strict=True,
        description="Load one exact or unique match next turn without executing it.",
    )
    include_schema: bool = Field(
        default=False,
        description="Return one tool's schema only when query is its exact available name.",
    )
    limit: Annotated[int, Field(strict=True, ge=1, le=5)] = 3
