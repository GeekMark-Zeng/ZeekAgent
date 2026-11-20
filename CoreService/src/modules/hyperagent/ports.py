"""Consumer-owned capabilities. A directory supplies summaries, never a project executor."""

from typing import Protocol

from zeekagent.domain.hyperagent import HyperAgentPage, HyperWorkspacePage


class WorkspaceDirectoryPort(Protocol):
    async def workspaces(
        self, *, query: str, limit: int, cursor: str | None
    ) -> HyperWorkspacePage: ...

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage: ...
