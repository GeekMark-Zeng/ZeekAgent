"""Local-user views of the global coordinator; none is a project execution identity."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import RunStatus


class HyperWorkspaceActivityRef(StrictModel):
    id: str
    kind: Literal["report", "delivery"]
    version: PositiveInt
    digest: str
    task_id: str


class HyperWorkspaceSummary(StrictModel):
    id: str
    version: PositiveInt
    name: str
    root_path: str
    description: str = Field(default="", exclude_if=lambda value: not value)
    aliases: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    binding_revision: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    location_epoch: PositiveInt = Field(default=1, exclude_if=lambda v: v == 1)
    recent_match: HyperWorkspaceActivityRef | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperWorkspacePage(StrictModel):
    items: list[HyperWorkspaceSummary]
    next_cursor: str | None = None


class HyperWorkspaceActivity(HyperWorkspaceActivityRef):
    objective_id: str
    workspace_id: str
    session_id: str
    run_id: str
    generation: PositiveInt
    occurred_at: datetime
    summary: str


class HyperWorkspaceActivityPage(StrictModel):
    items: list[HyperWorkspaceActivity]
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
