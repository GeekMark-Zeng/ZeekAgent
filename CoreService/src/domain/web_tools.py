"""Bounded inputs and service settings for brokered web reads."""

from typing import Annotated

from pydantic import Field, field_validator

from zeekagent.domain.models import PositiveInt, StrictModel


class WebSettings(StrictModel):
    max_response_bytes: PositiveInt = 4 * 1024 * 1024
    preview_chars: PositiveInt = 2000
    max_redirects: Annotated[int, Field(strict=True, ge=0, le=10)] = 5


class WebFetchInput(StrictModel):
    url: Annotated[str, Field(min_length=1, max_length=8192)]
    allow_private: bool = False


class ReadArtifactInput(StrictModel):
    artifact_id: Annotated[str, Field(min_length=1, max_length=256)] = Field(
        description="Copy an actual artifact_id, stdout_artifact_id or stderr_artifact_id from "
        "an owned tool result. A process_id identifies a process, not an artifact; never "
        "convert an ID by replacing its prefix."
    )
    offset: Annotated[int, Field(strict=True, ge=0)] = 0
    max_chars: Annotated[int, Field(strict=True, ge=1, le=16384)] | None = None


class WebSearchInput(StrictModel):
    query: Annotated[str, Field(min_length=1, max_length=600)]
    max_results: Annotated[int, Field(strict=True, ge=1, le=20)] = 5

    @field_validator("query")
    @classmethod
    def nonempty_query(cls, value: str) -> str:
        if not value.strip() or len(value.split()) > 75:
            raise ValueError("Use a nonempty query of at most 75 words.")
        return value
