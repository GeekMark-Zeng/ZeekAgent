"""The local user's global coordination entry, independent of the UI's workspace selection."""

from zeekagent.domain.hyper_objectives import HyperState
from zeekagent.domain.hyper_purpose import HyperPurposeDecision, HyperWorkspaceProfileReview
from zeekagent.domain.hyperagent import (
    HyperAgentPage,
    HyperWorkspaceActivityPage,
    HyperWorkspacePage,
)
from zeekagent.domain.mutations import MutationResult
from zeekagent.modules.hyperagent.ports import (
    CoordinatorSettingsPort,
    NotificationPort,
    ObjectiveJournalPort,
    TargetJournalPort,
    WorkItemQueuePort,
    WorkspaceDirectoryPort,
)


class HyperAgent:
    def __init__(
        self,
        directory: WorkspaceDirectoryPort,
        objectives: ObjectiveJournalPort,
        settings: CoordinatorSettingsPort,
        targets: TargetJournalPort,
        tasks: WorkItemQueuePort,
        notifications: NotificationPort,
    ) -> None:
        self._directory = directory
        self.objectives = objectives
        self.settings = settings
        self.targets = targets
        self.tasks = tasks
        self.notifications = notifications

    async def state(self) -> HyperState:
        return await self.settings.state()

    async def workspaces(self, *, query: str, limit: int, cursor: str | None) -> HyperWorkspacePage:
        return await self._directory.workspaces(query=query.strip(), limit=limit, cursor=cursor)

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage:
        return await self._directory.agents(workspace_id=workspace_id, limit=limit, cursor=cursor)

    async def workspace_activity(
        self, workspace_id: str, limit: int, cursor: str | None, task_id: str | None
    ) -> HyperWorkspaceActivityPage:
        return await self._directory.activity(workspace_id, limit, cursor, task_id)

    async def workspace_profile(
        self, workspace: str, limit: int, cursor: str | None
    ) -> HyperWorkspaceProfileReview:
        return await self._directory.profile(workspace, limit, cursor)

    async def decide_purpose(
        self, workspace: str, suggestion: str, body: HyperPurposeDecision, key: str, version: int
    ) -> MutationResult:
        return await self._directory.decide_purpose(workspace, suggestion, body, key, version)
