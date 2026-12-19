"""Manage layered agent YAML and publish responses only after coordinated source writes."""

import asyncio
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, JsonValue
from sqlalchemy import insert

from zeekagent.adapters.engines.runtime.agent.internal.application.agent_dependencies import (
    require_unreferenced,
)
from zeekagent.adapters.engines.runtime.execution.api.agent_catalog import (
    AgentCatalog,
    AgentScope,
    AgentSource,
    agent_id,
    agent_row,
    publish_agent,
)
from zeekagent.adapters.engines.runtime.execution.api.agent_definitions import resolve_definition
from zeekagent.adapters.engines.runtime.execution.api.agent_selection import select_main
from zeekagent.adapters.engines.runtime.execution.api.mutations import ConfigurationMutations
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest, read_bytes
from zeekagent.adapters.filesystem.api.resource_files import resource_path
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.tables import idempotency
from zeekagent.adapters.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.config import AppSettings
from zeekagent.domain.agents import (
    Agent,
    AgentBinding,
    AgentCreate,
    AgentDefinition,
    AgentPage,
    AgentPatch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now


class AgentMutation(StrictModel):
    resource_kind: Literal["agent"] = "agent"
    action: Literal["create", "patch", "delete"]
    root: str
    relative_path: str
    scope: AgentScope
    workspace_id: str | None
    definition: AgentDefinition
    source_digest: str
    enabled: bool | None = None
    expected_version: int | None = None
    idempotency_key: str | None = None
    request: dict[str, JsonValue] = Field(default_factory=dict)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class AgentService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.catalog = AgentCatalog(database, settings)
        self.mutations = ConfigurationMutations(database, settings.data_dir / "configuration-locks")
        self.paginator = Paginator(database)
        self.lock = asyncio.Lock()
        self.diagnostics: list[Diagnostic] = []

    async def finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        change = AgentMutation.model_validate(payload)
        identity = agent_id(change.definition.name, change.scope, change.workspace_id)
        previous = await agent_row(transaction.connection, identity)
        if change.expected_version is not None and (
            previous is None or previous["version"] != change.expected_version
        ):
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The agent version changed during its source write.",
                412,
            )
        if change.action == "create" and previous is not None and not previous["deleted"]:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The agent identity already exists.", 409
            )
        resource = await publish_agent(
            transaction,
            AgentSource(
                Path(change.root),
                change.relative_path,
                change.scope,
                change.workspace_id,
                change.definition,
                change.source_digest,
                change.diagnostics,
            ),
            enabled=change.enabled,
            deleted=change.action == "delete",
        )
        result = MutationResult(
            status_code=201
            if change.action == "create"
            else 204
            if change.action == "delete"
            else 200,
            body={} if change.action == "delete" else resource.model_dump(mode="json"),
            headers={}
            if change.action == "delete"
            else {"Location": "/api/v1/agents/" + resource.id, "ETag": f'"{resource.version}"'},
        )
        if change.idempotency_key is not None:
            await transaction.connection.execute(
                insert(idempotency).values(
                    method="POST",
                    normalized_path="/api/v1/agents",
                    key=change.idempotency_key,
                    request_hash=request_fingerprint(change.request),
                    response_json=result.model_dump(mode="json"),
                    created_at=utc_now().isoformat(),
                )
            )
        return result

    async def _recover(self) -> None:
        self.diagnostics = []
        for identifier in await self.mutations.pending():
            row = await self.mutations.get(identifier)
            if row["payload_json"].get("resource_kind") != "agent":
                continue
            try:
                await self.mutations.apply(identifier, self.finalize)
            except (OSError, ServiceError):
                self.diagnostics.append(
                    Diagnostic(
                        code="agent_recovery_required",
                        severity="error",
                        message="A pending agent definition write requires reconciliation.",
                        details={"operation_id": identifier},
                    )
                )

    async def recover(self) -> None:
        async with self.lock:
            await self._recover()

    async def bind_main(self, reference: str, workspace_id: str | None) -> AgentBinding:
        async with self.lock:
            await self._recover()
            return await select_main(self.catalog, reference, workspace_id)

    async def validate_main(self, reference: str, workspace_id: str | None) -> None:
        await self.bind_main(reference, workspace_id)

    async def get(self, identifier: str) -> Agent:
        async with self.lock:
            await self._recover()
            await self.catalog.refresh(None)
            row = await self.catalog.row(identifier)
            if row["workspace_id"] is not None:
                await self.catalog.refresh(row["workspace_id"])
                row = await self.catalog.row(identifier)
            return Agent.model_validate(row["snapshot_json"])

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> AgentPage:
        async with self.lock:
            values = []
            if cursor is None and snapshot_cursor is None:
                await self._recover()
                values = [
                    item.model_dump(mode="json")
                    for item in await self.catalog.effective(workspace_id)
                ]

            async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
                return values

            page = await self.paginator.page(
                {"kind": "agents", "workspace_id": workspace_id},
                read,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )
            return AgentPage.model_validate(page.model_dump())

    async def create(self, body: AgentCreate, key: str) -> MutationResult:
        request = body.model_dump(mode="json")
        async with self.lock:
            replay = await self.database.replay("POST", "/api/v1/agents", key, request)
            if replay is not None:
                return replay
            operation_id = "agent-create_" + sha256_hex({"key": key})
            try:
                pending = await self.mutations.get(operation_id)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if pending["payload_json"].get("request") != request:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This key has different agent semantics.",
                        409,
                    )
                return await self.mutations.apply(operation_id, self.finalize)
            await self._recover()
            workspace_id = body.write_scope.workspace_id
            await self.catalog.refresh(workspace_id)
            scope: AgentScope = "workspace_zeek" if workspace_id else "user_zeek"
            identity = agent_id(body.definition.name, scope, workspace_id)
            async with self.database.transaction() as transaction:
                existing = await agent_row(transaction.connection, identity)
            if existing is not None and not existing["deleted"]:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The source layer already defines this agent.",
                    409,
                )
            root = await self.catalog.root(workspace_id)
            relative = (".zeek/agents/" if workspace_id else "agents/") + identity + ".yaml"
            resolve_definition(body.definition)
            raw = self.serialize(body.definition)
            change = AgentMutation(
                action="create",
                root=str(root),
                relative_path=relative,
                scope=scope,
                workspace_id=workspace_id,
                definition=body.definition,
                source_digest=bytes_digest(raw),
                enabled=body.enabled,
                idempotency_key=key,
                request=request,
            )
            await self.mutations.prepare_write(
                operation_id,
                root,
                workspace_id is not None,
                relative,
                "missing",
                raw,
                change.model_dump(mode="json"),
            )
            return await self.mutations.apply(operation_id, self.finalize)

    @staticmethod
    def serialize(definition: AgentDefinition) -> bytes:
        return yaml.safe_dump(
            definition.model_dump(mode="json", exclude_unset=True),
            allow_unicode=False,
            sort_keys=False,
        ).encode("utf-8")

    async def change(
        self, identifier: str, body: AgentPatch | None, version: int
    ) -> MutationResult:
        async with self.lock:
            await self._recover()
            await self.catalog.refresh(None)
            row = await self.catalog.row(identifier)
            await self.catalog.refresh(row["workspace_id"])
            row = await self.catalog.row(identifier)
            if row["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The agent version changed.", 412)
            definition = (
                body.definition
                if body and body.definition is not None
                else AgentDefinition.model_validate(row["entry_json"])
            )
            if definition.name != row["source_key"]:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Create a new agent to use a different name.", 422
                )
            resolve_definition(definition)
            if row["source_scope"] == "builtin":
                if body is None or body.definition is not None or body.enabled is None:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Built-in definitions cannot be edited or deleted; create an override.",
                        403,
                    )
                async with self.database.transaction() as transaction:
                    current = await agent_row(transaction.connection, identifier)
                    if current is None or current["version"] != version:
                        raise ServiceError(
                            ErrorCode.VERSION_CONFLICT, "The agent version changed.", 412
                        )
                    resource = await publish_agent(
                        transaction,
                        AgentSource(None, None, "builtin", None, definition, row["source_digest"]),
                        enabled=body.enabled,
                    )
                return MutationResult(
                    status_code=200,
                    body=resource.model_dump(mode="json"),
                    headers={"ETag": f'"{resource.version}"'},
                )
            if body is None:
                await require_unreferenced(self.catalog, identifier)
            root, relative = Path(row["root"]), row["relative_path"]
            observed = await asyncio.to_thread(read_bytes, resource_path(root, relative))
            if bytes_digest(observed) != row["source_digest"]:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The source file changed before saving.", 409
                )
            raw = (
                self.serialize(definition)
                if body is not None and body.definition is not None
                else observed
                if body is not None
                else None
            )
            change = AgentMutation(
                action="patch" if body is not None else "delete",
                root=str(root),
                relative_path=relative,
                scope=row["source_scope"],
                workspace_id=row["workspace_id"],
                definition=definition,
                source_digest=bytes_digest(raw),
                enabled=body.enabled if body else None,
                expected_version=version,
                diagnostics=[
                    Diagnostic.model_validate(item)
                    for item in row["snapshot_json"]["diagnostics"]
                    if item["code"] != "unavailable_agent_tools"
                ]
                if body is not None and body.definition is None
                else [],
            )
            operation_id = new_id("agent-write")
            await self.mutations.prepare_write(
                operation_id,
                root,
                row["workspace_id"] is not None,
                relative,
                row["source_digest"],
                raw,
                change.model_dump(mode="json"),
            )
            return await self.mutations.apply(operation_id, self.finalize)
