"""Frozen extraction inputs and source-bound durable facts."""

from typing import Annotated

from pydantic import Field

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.memories import Memory, MemoryCategory, MemoryScope
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import Message, NonemptyString
from zeekagent.domain.runs import RunConfiguration, Usage


class ExtractedFact(StrictModel):
    content: NonemptyString
    category: MemoryCategory
    scope: MemoryScope
    confidence: Annotated[float, Field(ge=0, le=1)]
    source_ids: Annotated[list[NonemptyString], Field(min_length=1, max_length=64)]
    supersedes: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)


class ExtractedMemories(StrictModel):
    summary: NonemptyString
    facts: Annotated[list[ExtractedFact], Field(max_length=32)]


class MemoryExtractionPayload(StrictModel):
    session_id: str
    run_id: str
    source_digest: str
    sources: list[ContextSource]
    messages: list[Message]
    configuration: RunConfiguration
    prepared_result: list[ExtractedMemories] = Field(default_factory=list)
    segment_digest: str | None = None
    preparation_complete: bool = False
    replacement_enabled: bool = False
    replacement_candidates: dict[str, Memory] = Field(default_factory=dict)
    candidate_segments: list[list[str]] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
