"""Recheck model targets and runtime boundaries immediately before dispatch."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.ports import RunReader
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
    select_provider,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.provider_catalog import (
    ProviderCatalog,
)
from zeekagent.adapters.storage.api.configuration_tables import configuration_mutations
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.provider_tables import providers
from zeekagent.adapters.storage.api.run_access import (
    HistorySources,
    read_run_model_routes,
    require_history_routes,
)
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.errors import SteeringBoundary as SteeringBoundary
from zeekagent.domain.providers import ModelBinding, Provider, ProviderDefinition
from zeekagent.ports.api.provider_identity import activation_digest, provider_id
from zeekagent.ports.api.run_model_routes import require_routes

managed_model_source: ContextVar[tuple[str, str] | None] = ContextVar(
    "managed_model_source", default=None
)
model_history_sources: ContextVar[HistorySources] = ContextVar("model_history_sources", default=())


class ModelTargetPolicy:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.resolver = ModelResolver(database, settings)
        self.database = database
        self.catalog = ProviderCatalog(database, settings)

    async def authorize(self, binding: ModelBinding) -> None:
        if sources := model_history_sources.get():
            async with self.database.engine.connect() as conn:
                await conn.exec_driver_sql("BEGIN")
                await require_history_routes(conn, binding, sources)
        source = managed_model_source.get()
        if source is not None:
            await self.authorize_run_source(binding, *source)
        await self._authorize(
            binding.provider_resource_id or binding.model_ref.partition("/")[0],
            binding.provider,
            binding.workspace_id,
            binding.provider_scope,
        )

    async def authorize_run_source(
        self, binding: ModelBinding, session_id: str, run_id: str
    ) -> None:
        async with self.database.engine.connect() as connection:
            allowed = await read_run_model_routes(connection, session_id, run_id)
        require_routes(binding, allowed)

    async def authorize_coordinator(self, binding: ModelBinding) -> None:
        if (
            binding.provider_scope != "user"
            or binding.workspace_id is not None
            or not binding.provider_resource_id
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Coordination requires a user-scoped model.", 403
            )
        current = await self._authorize(
            binding.provider_resource_id, binding.provider, None, "user"
        )
        if binding.profile not in current.model_profiles:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The accepted coordinator model changed.",
                403,
                details={"reason": "coordinator_binding_changed"},
            )

    async def authorize_provider(self, provider: Provider) -> None:
        await self._authorize(
            provider.id,
            provider.definition,
            provider.source.scope_id,
            "workspace" if provider.source.scope_id else "user",
        )

    async def authorize_embedding(self, provider: Provider) -> None:
        current = await self._authorize(
            provider.id,
            provider.definition,
            provider.source.scope_id,
            "workspace" if provider.source.scope_id else "user",
        )
        expected = provider.definition.embedding_profile
        actual = current.embedding_profile
        if (
            expected is None
            or actual is None
            or (expected.base_url, expected.credential_ref)
            != (actual.base_url, actual.credential_ref)
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The embedding target changed after this operation was accepted.",
                403,
            )

    async def _authorize(
        self,
        reference: str,
        definition: ProviderDefinition,
        workspace_id: str | None,
        expected_scope: Literal["user", "workspace"],
    ) -> ProviderDefinition:
        user, workspace = await self.resolver.documents(workspace_id)
        entry, scope = select_provider(
            user,
            workspace,
            workspace_id,
            reference,
        )
        current = entry.definition
        if (
            current.protocol,
            current.integration_id,
            current.sdk_runtime_ref,
            current.azure_openai,
            current.shroud,
            current.cloudflare,
            current.abso,
            current.vertex,
            current.bedrock,
            current.watsonx,
            current.oci,
            current.cloud_identity,
            current.kalibr,
            current.spendguard,
            current.base_url,
            current.credential_ref,
            scope,
        ) != (
            definition.protocol,
            definition.integration_id,
            definition.sdk_runtime_ref,
            definition.azure_openai,
            definition.shroud,
            definition.cloudflare,
            definition.abso,
            definition.vertex,
            definition.bedrock,
            definition.watsonx,
            definition.oci,
            definition.cloud_identity,
            definition.kalibr,
            definition.spendguard,
            definition.base_url,
            definition.credential_ref,
            expected_scope,
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The configured provider target changed after this run was accepted.",
                403,
            )
        scope_id = workspace_id if scope == "workspace" else None
        root = await self.catalog.root(scope_id)
        async with self.database.engine.connect() as connection:
            pending = await connection.scalar(
                select(configuration_mutations.c.id).where(
                    configuration_mutations.c.root == str(root),
                    configuration_mutations.c.workspace == (scope == "workspace"),
                    configuration_mutations.c.state == "prepared",
                )
            )
            if pending is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Provider configuration requires write reconciliation.",
                    503,
                )
            if scope == "workspace":
                activation = await connection.scalar(
                    select(providers.c.activation_digest).where(
                        providers.c.id == provider_id(entry, scope_id),
                        providers.c.deleted.is_(False),
                    )
                )
                if activation != activation_digest(current, scope_id):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Enable the workspace provider explicitly for this target and credential.",
                        403,
                    )
        return current


class ModelDispatchGate(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        runs: RunReader,
        run_id: str,
        generation: int,
        capacity: asyncio.Semaphore,
        *,
        inline_guidance: bool = False,
        workflow_guidance: bool = False,
    ) -> None:
        self.runs = runs
        self.run_id = run_id
        self.generation = generation
        self.capacity = capacity
        self.inline_guidance = inline_guidance
        self.workflow_guidance = workflow_guidance

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        async with self.capacity:
            # Addressed coordinator instructions can be ready before the native input exists.
            # Match the tool gate so a stale model turn cannot produce a discarded action.
            boundary = await self.runs.input_boundary(self.run_id)
            require_running(boundary, self.generation)
            if boundary.pending in ("addressed", "adoption"):
                raise SteeringBoundary()
            if boundary.pending == "native":
                if not self.inline_guidance and not self.workflow_guidance:
                    raise SteeringBoundary()
                run = await self.runs.get(self.run_id)
                require_running(run, self.generation)
                if run.pending_hyper_adoption and await self.runs.live_adoption_ready(run):
                    raise SteeringBoundary()
                if not self.inline_guidance and not await self.runs.has_workflow_in_progress(run):
                    raise SteeringBoundary()
            return await handler(request)
