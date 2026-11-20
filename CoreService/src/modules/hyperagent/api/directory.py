"""The local user's single global directory, independent of the UI's workspace selection."""

from zeekagent.domain.hyper_objectives import HyperState
from zeekagent.domain.hyperagent import HyperAgentPage, HyperWorkspacePage
from zeekagent.modules.hyperagent.ports import ObjectiveJournalPort, WorkspaceDirectoryPort


class HyperAgent:
    def __init__(self, directory: WorkspaceDirectoryPort, objectives: ObjectiveJournalPort) -> None:
        self._directory = directory
        self.objectives = objectives

    async def state(self) -> HyperState:
        return HyperState(database_epoch=await self.objectives.epoch(), dispatch_enabled=False)

    async def workspaces(self, *, query: str, limit: int, cursor: str | None) -> HyperWorkspacePage:
        return await self._directory.workspaces(query=query.strip(), limit=limit, cursor=cursor)

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage:
        return await self._directory.agents(workspace_id=workspace_id, limit=limit, cursor=cursor)
