"""Bound completion snapshots to a session scope without connecting or invoking models."""

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.runtime.execution.api.agent_catalog import AgentCatalog
from zeekagent.adapters.engines.runtime.execution.api.mcp_catalog import McpCatalog
from zeekagent.adapters.engines.runtime.execution.api.provider_catalog import ProviderCatalog
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.engines.runtime.execution.api.skill_catalog import SkillCatalog
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.provider_tables import providers
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.commands import (
    ARGUMENTS,
    SESSION_COMMANDS,
    CatalogItem,
    CatalogKind,
    CatalogPage,
    Command,
    CommandPage,
)
from zeekagent.domain.providers import Provider

DESCRIPTIONS = {
    "model": "Select the session model for subsequent turns.",
    "tree": "Read the session tree.",
    "fork": "Preview an isolated fork from a saved message.",
    "export": "Export a frozen copy of the conversation.",
    "clear": "Clear future context while preserving history.",
    "help": "Read built-in command documentation.",
    "agents": "Read available agent completion candidates.",
    "skills": "Read available skill completion candidates.",
    "mcp": "Read MCP server candidates without connecting.",
    "permissions": "Inspect independent permission ceilings and grants.",
    "goal": "Enable, disable or inspect continuous verification for the current task.",
}


class CatalogService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database, self.settings = database, settings
        self.paginator = Paginator(database)

    async def commands(self, session_id: str | None) -> list[Command]:
        session = (
            await ResourceService(self.database).get_session(session_id) if session_id else None
        )
        return [
            Command(
                name=name,
                description=description,
                argument_schema=ARGUMENTS[name].model_json_schema(),
                available=name not in SESSION_COMMANDS
                or session is not None
                and not session.archived,
            )
            for name, description in DESCRIPTIONS.items()
        ]

    async def command_page(
        self, session_id: str | None, *, limit: int, cursor: str | None, snapshot_cursor: str | None
    ) -> CommandPage:
        rows = (
            []
            if cursor or snapshot_cursor
            else [item.model_dump(mode="json") for item in await self.commands(session_id)]
        )

        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return rows

        result = await self.paginator.page(
            {"kind": "commands", "session_id": session_id},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return CommandPage.model_validate(result.model_dump())

    async def items(self, kind: CatalogKind, session_id: str | None) -> list[CatalogItem]:
        workspace_id = (
            (await ResourceService(self.database).get_session(session_id)).workspace_id
            if session_id
            else None
        )
        if kind == "commands":
            return [
                CatalogItem(
                    id="command:" + item.name,
                    name=item.name,
                    description=item.description,
                    available=item.available,
                )
                for item in await self.commands(session_id)
            ]
        if kind == "agents":
            return [
                CatalogItem(
                    id=item.id,
                    name=item.definition.name,
                    qualified_name=item.source.qualified_name,
                    description=item.definition.description or "",
                    available=item.enabled,
                    source=item.source,
                    diagnostics=item.diagnostics,
                )
                for item in await AgentCatalog(self.database, self.settings).available(workspace_id)
            ]
        if kind == "skills":
            return [
                CatalogItem(
                    id=item.id,
                    name=item.definition.name,
                    qualified_name=item.source.qualified_name,
                    description=item.definition.description,
                    available=item.enabled,
                    source=item.source,
                    diagnostics=item.diagnostics,
                )
                for item in await SkillCatalog(
                    self.database, self.settings, self.settings.user_home
                ).available(workspace_id)
            ]
        if kind == "mcp":
            return [
                CatalogItem(
                    id=item.id,
                    name=item.name,
                    qualified_name=item.source.qualified_name,
                    description="MCP server",
                    available=item.enabled,
                    source=item.source,
                    diagnostics=item.diagnostics,
                )
                for item in await McpCatalog(self.database, self.settings).available(workspace_id)
            ]
        catalog = ProviderCatalog(self.database, self.settings)
        await catalog.refresh(None)
        if workspace_id:
            await catalog.refresh(workspace_id)
        async with self.database.engine.connect() as connection:
            values = await connection.scalars(
                select(providers.c.snapshot_json).where(
                    providers.c.deleted.is_(False),
                    providers.c.workspace_id.is_(None) | (providers.c.workspace_id == workspace_id),
                )
            )
            resources = [Provider.model_validate(value) for value in values]
        return [
            CatalogItem(
                id=item.id + "/" + profile.name,
                name=item.definition.name + "/" + profile.name,
                qualified_name=item.id + "/" + profile.name,
                description=(
                    f"Context window: {profile.context_window_tokens}; "
                    if profile.context_window_tokens is not None
                    else ""
                )
                + f"Maximum output capability: {profile.max_output_tokens} tokens",
                available=item.enabled,
                source=item.source,
                diagnostics=item.diagnostics,
            )
            for item in resources
            for profile in item.definition.model_profiles
        ]

    async def page(
        self,
        kind: CatalogKind,
        session_id: str | None,
        query: str | None,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> CatalogPage:
        rows = []
        if not cursor and not snapshot_cursor:
            rows = [
                item.model_dump(mode="json")
                for item in sorted(
                    await self.items(kind, session_id),
                    key=lambda item: (item.name.casefold(), item.id),
                )
                if not query
                or query.casefold()
                in (
                    item.name + " " + (item.qualified_name or "") + " " + item.description
                ).casefold()
            ]

        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return rows

        result = await self.paginator.page(
            {"resource": "catalog", "kind": kind, "session_id": session_id, "query": query},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return CatalogPage.model_validate(result.model_dump())
