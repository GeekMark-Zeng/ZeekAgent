"""User-owned, source-backed knowledge for coordination, separate from project memory."""

import re
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.memories import Memory
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import Usage


class CoordinationMemoryBasis(StrictModel):
    objective_id: NonemptyString
    input_id: NonemptyString
    input_revision: PositiveInt
    input_digest: NonemptyString
    start_offset: int = Field(ge=0)
    end_offset: PositiveInt
    strength: Literal[
        "user_statement", "user_correction", "inferred_experience", "confirmed_experience"
    ]
    policy_revision: PositiveInt | None = None
    report: HyperReportReference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class InferredLesson(StrictModel):
    content: NonemptyString
    quote: NonemptyString


class ReportLessons(StrictModel):
    lessons: list[InferredLesson]


class PreparedReportLessons(ReportLessons):
    source_key: NonemptyString
    offset: int = Field(ge=0)
    routes: dict[str, str] = Field(default_factory=dict)
    usage: Usage = Field(default_factory=Usage)


class CoordinationMemory(Memory):
    scope: Literal["user"] = "user"
    basis: CoordinationMemoryBasis
    source_available: bool = True


class CoordinationMemoryPage(StrictModel):
    database_epoch: NonemptyString
    items: list[CoordinationMemory]
    next_cursor: str | None = None


class CoordinationMemoryRevision(StrictModel):
    database_epoch: NonemptyString
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CoordinationMemoryReceipt(StrictModel):
    id: NonemptyString
    version: PositiveInt
    supersedes: str | None = None


_REMEMBER = re.compile(
    r"\s*(?:/remember(?:\s+|[:\uff1a]\s*)|"
    r"(?:please\s+)?remember\s+(?:(?:this|my)\s+coordination preference|"
    r"for future coordination)\s*[:,-]\s*|"
    r"(?:\u8bf7)?\u8bb0\u4f4f(?:\u6211\u7684)?(?:\u957f\u671f)?\u534f\u8c03\u504f\u597d\s*[:\uff1a]\s*|"
    r"(?:\u4ee5\u540e|\u4eca\u540e)\u534f\u8c03\u65f6[\uff0c,]?\s*(?:\u8bf7)?\u8bb0\u4f4f\s*[:\uff1a]\s*)"
    r"(?P<fact>[^\r\n]+?)\s*",
    re.IGNORECASE,
)


def explicit_preference(text: str) -> tuple[int, int] | None:
    """Only a direct, standalone user instruction authorizes durable cross-objective recall."""
    match = _REMEMBER.fullmatch(text)
    return match.span("fact") if match and match["fact"].strip() else None
