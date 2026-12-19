"""Project layered agent sources into stable resources and immutable versions."""

import asyncio
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy.engine import RowMapping

from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    parse_agent,
    resolve_definition,
)
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest, read_bytes
from zeekagent.adapters.filesystem.api.resource_files import resource_path
from zeekagent.adapters.storage.api.agent_authority import read_agent_authority
from zeekagent.adapters.storage.api.agent_sources import (
    AgentLayer,
    AgentPublication,
    workspace_root,
)
from zeekagent.adapters.storage.api.agent_sources import agent_row as agent_row
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.agents import Agent, AgentDefinition
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now
from zeekagent.resources.agents import (
    COORDINATION_TOOLS,
    MODULE_PIPELINE_TOOLS,
    READ_TOOLS,
    definitions,
)

REGISTERED_TOOLS = frozenset(
    [
        *READ_TOOLS,
        *COORDINATION_TOOLS,
        *MODULE_PIPELINE_TOOLS,
        "report_agent_blocked",
        "report_to_coordinator",
        "run_validation",
        "run_browser",
        "submit_verification",
        "write_file",
        "edit_file",
        "delete_file",
        "delete_directory",
        "git_commit",
        "git_push",
        "git_pull",
        "run_shell",
        "get_process",
        "stop_process",
        "ask_user",
        "start_agent_task",
        "use_skill",
        "run_workflow",
        "remember_memory",
    ]
)
SCOPE_ORDER = {"builtin": 0, "user_zeek": 1, "workspace_zeek": 2}
AgentScope = Literal["builtin", "user_zeek", "workspace_zeek"]


def agent_id(name: str, scope: str, workspace_id: str | None) -> str:
    return "agent_" + sha256_hex({"name": name, "scope": scope, "workspace_id": workspace_id})[:32]


def resolve_reference(candidates: list[Agent], reference: str) -> Agent | None:
    for agent in candidates:
        if agent.id == reference:
            return agent
    for agent in candidates:
        if agent.source.qualified_name == reference:
            return agent
    matches = [agent for agent in candidates if agent.definition.name == reference]
    return max(matches, key=lambda agent: SCOPE_ORDER[agent.source.scope]) if matches else None


@dataclass
class AgentSource:
    root: Path | None
    relative_path: str | None
    scope: AgentScope
    workspace_id: str | None
    definition: AgentDefinition
    digest: str
    diagnostics: list[Diagnostic] = field(default_factory=list)


def project_agent(
    source: AgentSource,
    previous: RowMapping | None,
    *,
    enabled: bool | None = None,
    deleted: bool = False,
) -> AgentPublication | None:
    identifier = agent_id(source.definition.name, source.scope, source.workspace_id)
    if enabled is None and previous is not None:
        enabled = previous["enabled_override"]
    diagnostics = list(source.diagnostics)
    effective = resolve_definition(source.definition)
    missing = sorted(
        tool
        for tool in set(effective.tools) - REGISTERED_TOOLS
        if not tool.startswith(("mcp:", "mcp_tool_"))
    )
    if missing:
        diagnostics.append(
            Diagnostic(
                code="unavailable_agent_tools",
                severity="warning",
                message="Some declared tools are not registered in this service yet.",
                details={"tools": [item for item in missing]},
            )
        )
    qualified = (
        "builtin:" + effective.name
        if source.scope == "builtin"
        else "user:" + effective.name
        if source.workspace_id is None
        else f"workspace:{source.workspace_id}:{effective.name}"
    )
    now = utc_now()
    resource = Agent(
        id=identifier,
        version=previous["version"] + 1 if previous else 1,
        created_at=previous["created_at"] if previous else now,
        updated_at=now,
        definition=source.definition,
        source=ResourceSource(
            scope=source.scope,
            scope_id=source.workspace_id,
            path=str(source.root / source.relative_path)
            if source.root and source.relative_path
            else None,
            qualified_name=qualified,
            writable=source.scope != "builtin",
            digest=source.digest,
        ),
        enabled=enabled is not False
        and not deleted
        and not any(d.severity == "error" for d in diagnostics),
        effective_tools=[
            tool
            for tool in effective.tools
            if (tool in REGISTERED_TOOLS or tool.startswith(("mcp:", "mcp_tool_")))
        ],
        diagnostics=diagnostics,
    )
    body = resource.model_dump(mode="json")
    if previous is not None and previous["deleted"] == deleted:
        old = previous["snapshot_json"]
        if (
            all(
                body.get(key) == old.get(key)
                for key in body
                if key not in {"version", "updated_at"}
            )
            and previous["enabled_override"] == enabled
        ):
            return None
    return AgentPublication(resource, source.root, source.relative_path, enabled, deleted)


async def publish_agent(
    transaction: Transaction,
    source: AgentSource,
    *,
    enabled: bool | None = None,
    deleted: bool = False,
) -> Agent:
    identifier = agent_id(source.definition.name, source.scope, source.workspace_id)
    previous = await agent_row(transaction.connection, identifier)
    change = project_agent(source, previous, enabled=enabled, deleted=deleted)
    if change is None:
        assert previous is not None
        return Agent.model_validate(previous["snapshot_json"])
    return await change.publish(transaction)


def read_sources(
    root: Path, workspace_id: str | None
) -> tuple[list[AgentSource], list[Diagnostic]]:
    relative = ".zeek/agents" if workspace_id else "agents"
    folder = resource_path(root, relative)
    if not folder.exists():
        return [], []
    paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".yaml", ".yml"})
    if len(paths) > 256:
        raise ServiceError(
            ErrorCode.CAPACITY_EXCEEDED, "The agent directory exceeds 256 definitions.", 409
        )
    sources, diagnostics = [], []
    total = 0
    for path in paths:
        raw = None
        try:
            checked = resource_path(root, path.relative_to(root).as_posix())
            if checked.stat().st_nlink != 1:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Agent files cannot share inodes.", 403
                )
            raw = read_bytes(checked)
            if raw is None:
                continue
            total += len(raw)
            if total > 8 * 1024 * 1024:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The agent directory exceeds its total byte limit.",
                    413,
                )
            definition, warnings = parse_agent(raw)
            resolve_definition(definition)
            sources.append(
                AgentSource(
                    root,
                    path.relative_to(root).as_posix(),
                    "workspace_zeek" if workspace_id else "user_zeek",
                    workspace_id,
                    definition,
                    bytes_digest(raw),
                    warnings,
                )
            )
        except (ServiceError, OSError) as error:
            if total > 8 * 1024 * 1024:
                raise
            diagnostics.append(
                Diagnostic(
                    code="invalid_agent_source",
                    severity="error",
                    path=str(path),
                    message=error.message
                    if isinstance(error, ServiceError)
                    else "The agent source could not be read.",
                    details={"source_digest": bytes_digest(raw)},
                )
            )
    names = Counter(source.definition.name for source in sources)
    for source in sources:
        if names[source.definition.name] > 1:
            diagnostic = Diagnostic(
                code="duplicate_agent_source",
                severity="error",
                path=str(root / str(source.relative_path)),
                message="The source layer contains duplicate agent names.",
            )
            source.diagnostics.append(diagnostic)
            diagnostics.append(diagnostic)
    return sources, diagnostics


def scan_layer(layer: AgentLayer) -> tuple[list[AgentPublication], list[Diagnostic]]:
    root, workspace_id, prior = layer.root, layer.workspace_id, layer.records
    sources, diagnostics = read_sources(root, workspace_id)
    scope: AgentScope = "workspace_zeek" if workspace_id else "user_zeek"
    previous = [
        row for row in prior.values() if not row["deleted"] and row["source_scope"] == scope
    ]
    known_paths = {
        os.path.normcase(str(root / row["relative_path"]))
        for row in previous
        if row["relative_path"] is not None
    }
    for diagnostic in diagnostics:
        if (
            diagnostic.code == "invalid_agent_source"
            and os.path.normcase(diagnostic.path or "") not in known_paths
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "A new invalid agent source prevents resolving this scope safely.",
                422,
                details={"path": diagnostic.path},
            )
    updates: list[AgentPublication] = []

    def include(source: AgentSource, *, deleted: bool = False) -> None:
        identifier = agent_id(source.definition.name, source.scope, source.workspace_id)
        projection = project_agent(source, prior.get(identifier), deleted=deleted)
        if projection is not None:
            updates.append(projection)

    if workspace_id is None:
        for definition in definitions().values():
            include(
                AgentSource(
                    None,
                    None,
                    "builtin",
                    None,
                    definition,
                    content_digest(definition.model_dump(mode="json")),
                )
            )
    seen: set[str] = set()
    for source in sources:
        if source.definition.name not in seen:
            seen.add(source.definition.name)
            include(source)
    invalid = {os.path.normcase(item.path or ""): item for item in diagnostics}
    for row in previous:
        if row["source_key"] in seen:
            continue
        path = str(root / row["relative_path"])
        failure = invalid.get(os.path.normcase(path))
        include(
            AgentSource(
                root,
                row["relative_path"],
                scope,
                workspace_id,
                AgentDefinition.model_validate(row["entry_json"]),
                str(failure.details.get("source_digest", row["source_digest"]))
                if failure
                else row["source_digest"],
                [failure] if failure else [],
            ),
            deleted=failure is None,
        )
    return updates, diagnostics


class AgentCatalog:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database, self.settings = database, settings
        self.diagnostics: list[Diagnostic] = []

    async def root(self, workspace_id: str | None) -> Path:
        if workspace_id is None:
            return self.settings.data_dir
        return await workspace_root(self.database, workspace_id)

    async def refresh(self, workspace_id: str | None) -> None:
        # Read and project YAML off the event loop. Retry if another discovery or
        # configuration mutation committed before publication.
        for _ in range(3):
            root = await self.root(workspace_id)
            layer = await AgentLayer.read(self.database, root, workspace_id)
            updates, diagnostics = await asyncio.to_thread(scan_layer, layer)
            if await layer.apply(self.database, updates):
                self.diagnostics = diagnostics
                return
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Agent sources changed during discovery.",
            409,
            retryable=True,
        )

    async def row(self, identifier: str) -> RowMapping:
        async with self.database.engine.connect() as connection:
            row = await agent_row(connection, identifier)
        if row is None or row["deleted"]:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Agent not found.", 404)
        return row

    async def available(self, workspace_id: str | None) -> list[Agent]:
        await self.refresh(None)
        if workspace_id is not None:
            await self.refresh(workspace_id)
        authority = await read_agent_authority(self.database, workspace_id, agent_ids=None)
        return sorted(
            authority.agents.values(),
            key=lambda agent: (SCOPE_ORDER[agent.source.scope], agent.definition.name),
        )

    async def effective(self, workspace_id: str | None) -> list[Agent]:
        result = {}
        for agent in await self.available(workspace_id):
            result[agent.definition.name] = agent
        return [result[key] for key in sorted(result)]
