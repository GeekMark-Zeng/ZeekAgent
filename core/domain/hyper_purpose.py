"""User-reviewed, source-linked changes to a registered workspace's purpose."""

from datetime import datetime
from typing import Literal

from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString

PurposeState = Literal["unverified", "verified", "stale", "review_needed", "conflicting"]


class HyperPurposeEvidence(HyperReportReference):
    objective_id: str
    reported_at: datetime
    summary: str


class HyperPurposeSuggestion(StrictModel):
    id: str
    description: str
    source: HyperPurposeEvidence


class HyperWorkspaceProfileReview(StrictModel):
    workspace_id: str
    version: PositiveInt
    database_epoch: str
    description: str
    state: PurposeState
    verified_source: HyperPurposeEvidence | None = None
    checked_at: datetime | None = None
    checked_state: PurposeState | None = None
    suggestions: list[HyperPurposeSuggestion]
    next_cursor: str | None = None


class HyperPurposeDecision(HyperEpochRequest):
    decision: Literal["accept", "ignore"]
    source_id: NonemptyString
    source_version: PositiveInt
    source_digest: NonemptyString


class HyperPurposeDecisionReceipt(StrictModel):
    suggestion_id: str
    workspace_id: str
    version: PositiveInt
    decision: Literal["accept", "ignore"]
    source_id: str
    decided_at: datetime
