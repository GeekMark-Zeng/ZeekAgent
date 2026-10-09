"""Public directory health and explicit workspace reassociation contracts."""

from datetime import datetime
from typing import Literal

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString

DirectoryStatus = Literal["available", "missing", "inaccessible", "changed", "unknown"]


class WorkspaceAvailability(StrictModel):
    workspace_id: NonemptyString
    workspace_version: PositiveInt
    root_path: str
    status: DirectoryStatus
    checked_at: datetime


class WorkspaceReassociate(StrictModel):
    root_path: NonemptyString
