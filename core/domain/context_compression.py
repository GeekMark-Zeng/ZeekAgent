"""Context compression policy independent of provider and persistence implementations."""

from typing import Any

from pydantic import Field, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel


class ContextSettings(StrictModel):
    automatic_compression: bool = True
    summary_model_ref: str | None = Field(default=None, min_length=1)
    tool_preview_chars: PositiveInt = 2000
    preview_ttl_seconds: PositiveInt = 1800


def read_context_settings(value: Any) -> ContextSettings:
    """Read old snapshots without exposing retired knobs on public update contracts."""
    if isinstance(value, dict):
        value = {
            key: item
            for key, item in value.items()
            if key not in {"recent_turns", "fact_boundary_turns"}
        }
    return ContextSettings.model_validate(value)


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
