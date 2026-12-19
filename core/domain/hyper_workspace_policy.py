"""A registered workspace can decline new assignments from the local coordinator."""

from typing import Literal

from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.models import PositiveInt

WorkspaceIntake = Literal["inherit", "paused"]


class HyperWorkspacePolicyPatch(HyperEpochRequest):
    intake: WorkspaceIntake


class HyperWorkspacePolicy(HyperWorkspacePolicyPatch):
    workspace_id: str
    version: PositiveInt
