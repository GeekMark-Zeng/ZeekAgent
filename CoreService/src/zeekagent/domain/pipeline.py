"""Conversation-stage settings and schema-validated intent decisions."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool

from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationSettings


class PipelineSettings(StrictModel):
    enabled: StrictBool = True
    intent: Literal["auto", "always", "off"] = "auto"
    intent_model_ref: Annotated[str, Field(min_length=1)] | None = None
    intent_max_output_tokens: Annotated[int, Field(strict=True, ge=64, le=4096)] = 4096
    verification: VerificationSettings = Field(default_factory=VerificationSettings)


class IntentDecision(StrictModel):
    intent: Literal["code_change", "question", "debug", "plan", "research"]
    complexity: Literal["simple", "moderate", "complex"]
    estimated_files: Annotated[int, Field(strict=True, ge=0, le=100000)]
    needs_plan: StrictBool
    needs_verification: StrictBool
    suggested_sub_agents: Annotated[list[str], Field(max_length=64)]
    reason: Annotated[str, Field(min_length=1, max_length=2048)]

    @property
    def plan_only(self) -> bool:
        return self.intent == "plan"

    @property
    def plan_first(self) -> bool:
        return self.plan_only or (
            self.intent == "code_change" and (self.needs_plan or self.complexity != "simple")
        )
