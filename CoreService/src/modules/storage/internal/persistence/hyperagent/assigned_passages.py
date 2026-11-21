"""Distinguish host-assigned acceptance excerpts from user-selected result references."""

from typing import Any, Literal

from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel


class AcceptanceScope(StrictModel):
    kind: Literal["acceptance_assignment"] = "acceptance_assignment"
    review_id: str
    source_digest: str
    ranges: list[tuple[int, int]]


def assignment_scope(refs: list[Any] | None) -> AcceptanceScope | None:
    entries = [v for v in refs or [] if isinstance(v, dict)]
    if not any(v.get("kind") == "acceptance_assignment" for v in entries):
        return None
    if len(entries) == 1:
        try:
            return AcceptanceScope.model_validate(entries[0])
        except ValidationError:
            pass
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The acceptance source needs review.",
        409,
        details={"reason": "source_revision_changed"},
    )
