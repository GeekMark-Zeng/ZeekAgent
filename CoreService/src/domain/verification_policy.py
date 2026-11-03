"""User-selected verification effort is independent of execution authority."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel

VerificationStrategy = Literal["standard", "goal"]
STANDARD_REVIEW_LIMIT = 2


class VerificationPolicy(StrictModel):
    format: Literal["zeek.verification-policy/1"] = "zeek.verification-policy/1"
    strategy: VerificationStrategy = "standard"
    revision: PositiveInt = 1
    source_id: str | None = Field(
        default=None, max_length=512, exclude_if=lambda value: value is None
    )


class VerificationPolicyTarget(StrictModel):
    development_id: str = Field(min_length=1)
    expected_revision: int = Field(ge=0, strict=True)
