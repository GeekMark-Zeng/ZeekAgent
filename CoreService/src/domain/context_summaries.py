"""Source-bound summary catalog entries; original messages remain in the history store."""

from typing import Literal

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import NonnegativeInt


class ContextSummaryRecord(StrictModel):
    artifact_id: NonemptyString
    artifact_digest: Digest
    session_id: NonemptyString
    context_epoch: NonnegativeInt
    kind: Literal["automatic", "manual"]
    sources: list[ContextSource]
