"""The local user's single global directory, independent of the UI's workspace selection."""

from zeekagent.domain.hyperagent import HyperAgentPage, HyperWorkspacePage
from zeekagent.modules.hyperagent.ports import WorkspaceDirectoryPort


class HyperAgent:
    def __init__(self, directory: WorkspaceDirectoryPort) -> None:
        self._directory = directory

    async def workspaces(self, *, query: str, limit: int, cursor: str | None) -> HyperWorkspacePage:
        return await self._directory.workspaces(query=query.strip(), limit=limit, cursor=cursor)

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage:
        return await self._directory.agents(workspace_id=workspace_id, limit=limit, cursor=cursor)
