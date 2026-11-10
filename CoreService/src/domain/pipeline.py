"""Conversation-stage settings and schema-validated intent decisions."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool

from zeekagent.domain.acceptance_outcomes import UserOutcome
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationSettings
from zeekagent.domain.verification_routes import VerificationRisk


class PipelineSettings(StrictModel):
    enabled: StrictBool = True
    intent: Literal["auto", "always", "off"] = "auto"
    intent_model_ref: Annotated[str, Field(min_length=1)] | None = None
    verification: VerificationSettings = Field(default_factory=VerificationSettings)


class IntentDecision(StrictModel):
    intent: Literal["code_change", "question", "debug", "research"]
    complexity: Literal["simple", "moderate", "complex"]
    estimated_files: Annotated[int, Field(strict=True, ge=0, le=100000)]
    needs_verification: StrictBool = Field(
        description="Whether the requested work needs additional post-execution acceptance. "
        "Read-only inspection, explanation or evidence gathering is the primary work itself; "
        "delegating that work does not by itself require a second review."
    )
    independent_verification: StrictBool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description="Whether the user or project explicitly requires a separate independent "
        "acceptance review after the primary work. Asking a child to perform the primary "
        "read-only analysis is not itself an additional independent acceptance requirement.",
    )
    verification_risks: Annotated[list[VerificationRisk], Field(max_length=6)] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    acceptance_outcomes: Annotated[list[UserOutcome], Field(max_length=16)] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="For work requiring acceptance, enumerate its user-visible results before "
        "implementation. Cover every requested capability without adding optional features. "
        "Include navigation to each required view, editing of existing records (all visible "
        "editable fields), data semantic validity and requested viewport contexts. An empty "
        "list is appropriate for discussion or legacy decisions only.",
    )
    reason: Annotated[str, Field(min_length=1, max_length=2048)]
