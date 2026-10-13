"""Context compression policy independent of provider and persistence implementations."""

from typing import Annotated

from pydantic import Field, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel


class ContextSettings(StrictModel):
    automatic_compression: bool = True
    trigger_fraction: Annotated[float, Field(gt=0, lt=1)] = 0.85
    recent_turns: PositiveInt = 20
    fact_boundary_turns: PositiveInt = 50
    summary_model_ref: str | None = Field(default=None, min_length=1)
    summary_max_output_tokens: PositiveInt = 2048
    summary_chunk_tokens: PositiveInt = 8192
    tool_preview_chars: PositiveInt = 2000
    preview_ttl_seconds: PositiveInt = 1800

    @model_validator(mode="after")
    def tier_order(self) -> "ContextSettings":
        if self.fact_boundary_turns <= self.recent_turns:
            raise ValueError("The fact boundary must be older than the recent-turn window.")
        return self


class SummaryFact(StrictModel):
    action: str = Field(min_length=1)
    result: str = Field(min_length=1)


class ConversationSummary(StrictModel):
    narrative: str
    facts: list[SummaryFact]
    constraints: list[str]
    open_tasks: list[str]

    @model_validator(mode="after")
    def nonempty_summary(self) -> "ConversationSummary":
        if not self.narrative.strip() and not any((self.facts, self.constraints, self.open_tasks)):
            raise ValueError("A summary must retain substantive conversation information.")
        return self
