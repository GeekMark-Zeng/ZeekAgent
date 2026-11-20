"""Local-user views of the global coordinator; none is a project execution identity."""

from datetime import datetime

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import RunStatus


class HyperWorkspaceSummary(StrictModel):
    id: str
    version: PositiveInt
    name: str
    root_path: str


class HyperWorkspacePage(StrictModel):
    items: list[HyperWorkspaceSummary]
    next_cursor: str | None = None


class HyperAgentSummary(StrictModel):
    session_id: str
    workspace_id: str
    workspace_name: str
    session_title: str
    updated_at: datetime
    run_id: str | None
    run_status: RunStatus | None


class HyperAgentPage(StrictModel):
    items: list[HyperAgentSummary]
    next_cursor: str | None = None
