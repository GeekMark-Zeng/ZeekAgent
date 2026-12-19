"""Validate, compile, and atomically publish immutable workflow versions with their source."""

import asyncio
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import func, or_, select

from zeekagent.adapters.engines.langgraph.execution.api.workflow_dependencies import (
    WorkflowDependencyResolver,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_factory import WorkflowGraphFactory
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import COMPILER_VERSION
from zeekagent.adapters.engines.runtime.agent.internal.application.workflows import (
    WorkflowMutation,
    WorkflowService,
)
from zeekagent.adapters.engines.runtime.execution.api.agent_catalog import AgentCatalog
from zeekagent.adapters.engines.runtime.execution.api.mcp_catalog import McpCatalog
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.engines.runtime.execution.api.workflow_conversion import (
    check_tree_budget,
    parse_yaml,
)
from zeekagent.adapters.engines.runtime.execution.api.workflow_files import (
    display_metadata,
    render_workflow,
)
from zeekagent.adapters.engines.runtime.execution.api.workflow_validation import validate_local
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_tables import resource_catalog
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.adapters.storage.api.workflow_tables import workflow_versions
from zeekagent.adapters.storage.api.workflow_versions import WorkflowVersionRepository
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.domain.workflow_resources import (
    JsonWorkflowSource,
    Workflow,
    WorkflowDependencies,
    WorkflowSource,
    WorkflowValidation,
    WorkflowValidationResult,
    WorkflowVersion,
    WorkflowVersionCreate,
    WorkflowVersionPage,
)
from zeekagent.domain.workflows import WorkflowDocument


class WorkflowVersionService:
    def __init__(
        self,
        workflows: WorkflowService,
        agents: AgentCatalog,
        mcp: McpCatalog,
        models: ModelResolver,
    ) -> None:
        self.workflows = workflows
        self.database = workflows.database
        catalog = workflows.catalog
        self.repository = WorkflowVersionRepository(self.database)
        self.factory = WorkflowGraphFactory(self.repository, catalog.max_depth, catalog.max_items)
        self.resolver = WorkflowDependencyResolver(
            agents, models, mcp, self.lookup, catalog.max_depth, catalog.max_items
        )
        self.paginator = Paginator(self.database)
        self.capacity = asyncio.Semaphore(2)

    async def require_dispatch(self, version_id: str, workspace_id: str | None) -> None:
        """A frozen version does not freeze its owner's live permission or workspace."""
        owner = await self.repository.owner(version_id)
        resource = await self.workflows.get(owner) if owner is not None else None
        if (
            resource is None
            or not resource.enabled
            or resource.source.scope_id not in {None, workspace_id}
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The workflow is disabled or outside this workspace.",
                403,
            )

    async def parse(self, source: WorkflowSource) -> WorkflowDocument:
        if isinstance(source, JsonWorkflowSource):
            return source.document.model_copy(deep=True)
        catalog = self.workflows.catalog
        return await asyncio.to_thread(
            parse_yaml, source.yaml, catalog.max_bytes, catalog.max_depth, catalog.max_items
        )

    async def prepare(
        self, document: WorkflowDocument, workspace_id: str | None, workflow_id: str
    ) -> tuple[WorkflowVersion, WorkflowDependencies]:
        async with self.capacity:
            display_metadata(document)
            catalog = self.workflows.catalog
            bindings = await asyncio.to_thread(
                validate_local, document, catalog.max_depth, catalog.max_items
            )
            dependencies = await self.resolver.resolve(bindings, workspace_id)
            await asyncio.to_thread(
                check_tree_budget,
                dependencies.model_dump(mode="json", by_alias=True),
                catalog.max_depth,
                catalog.max_items,
            )
            identifier = new_id("workflow_version")
            compiled = await self.factory.build(document, dependencies, identifier)
            async with self.database.engine.connect() as connection:
                existing = await connection.scalar(
                    select(workflow_versions.c.id).where(
                        workflow_versions.c.workflow_id == workflow_id,
                        workflow_versions.c.compiled_graph_digest == compiled.compiled_graph_digest,
                    )
                )
                ordinal = await connection.scalar(
                    select(func.max(workflow_versions.c.version)).where(
                        workflow_versions.c.workflow_id == workflow_id
                    )
                )
            if existing is not None:
                return await self.repository.get(workflow_id, existing)
            now = utc_now()
            return WorkflowVersion(
                id=identifier,
                workflow_id=workflow_id,
                version=(ordinal or 0) + 1,
                created_at=now,
                updated_at=now,
                document=document,
                document_digest=compiled.document_digest,
                compiled_graph_digest=compiled.compiled_graph_digest,
                resource_digests=dependencies.digests,
                compiler_version=COMPILER_VERSION,
            ), dependencies

    async def validate(self, request: WorkflowValidation) -> WorkflowValidationResult:
        document = await self.parse(request.source)
        version, dependencies = await self.prepare(document, request.workspace_id, "validation")
        diagnostics = []
        if any(node.type == "agent" and node.model_ref is None for node in document.nodes.values()):
            diagnostics.append(
                Diagnostic(
                    code="workflow_inherits_run_model",
                    severity="info",
                    message="Inherited Agent models will be selected and checked "
                    "when a run is accepted.",
                )
            )
        return WorkflowValidationResult(
            valid=True, diagnostics=diagnostics, compiled_graph_digest=version.compiled_graph_digest
        )

    async def lookup(
        self, reference: str, digest: str, workspace_id: str | None
    ) -> WorkflowVersion:
        available = await self.workflows.catalog.available(workspace_id)
        async with self.database.engine.connect() as connection:
            rows = (
                await connection.execute(
                    select(resource_catalog.c.id, resource_catalog.c.source_key).where(
                        resource_catalog.c.id.in_([item.id for item in available])
                    )
                )
            ).all()
            keys = {str(row.id): str(row.source_key) for row in rows}
        matches = [
            item
            for item in available
            if reference in {item.id, item.source.qualified_name, keys[item.id]}
        ]
        hint = None
        if not matches:
            name, separator, candidate_hint = reference.rpartition("@")
            if separator:
                hint = candidate_hint
                matches = [
                    item
                    for item in available
                    if name in {item.id, item.source.qualified_name, keys[item.id]}
                ]
        if len(matches) != 1:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND if not matches else ErrorCode.DEPENDENCY_CONFLICT,
                "Select one available workflow resource for the subgraph.",
                404 if not matches else 409,
            )
        workflow = matches[0]
        if not workflow.enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The referenced subgraph workflow is disabled.", 403
            )
        statement = select(workflow_versions.c.id).where(
            workflow_versions.c.workflow_id == workflow.id,
            or_(
                workflow_versions.c.document_digest == digest,
                workflow_versions.c.compiled_graph_digest == digest,
            ),
        )
        if hint is not None:
            statement = statement.where(
                or_(
                    workflow_versions.c.id == hint,
                    workflow_versions.c.snapshot_json["document"]["version"].as_string() == hint,
                )
            )
        async with self.database.engine.connect() as connection:
            identifiers = list((await connection.scalars(statement.limit(2))).all())
        if len(identifiers) != 1:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow reference and digest do not select one immutable version.",
                409,
            )
        return (await self.repository.get(workflow.id, identifiers[0]))[0]

    async def get(self, workflow_id: str, version_id: str) -> WorkflowVersion:
        return (await self.repository.get(workflow_id, version_id))[0]

    async def list(
        self,
        workflow_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> WorkflowVersionPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            parent = await transaction.connection.scalar(
                select(resource_catalog.c.id).where(
                    resource_catalog.c.id == workflow_id, resource_catalog.c.kind == "workflow"
                )
            )
            if parent is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workflow not found.", 404)
            return list(
                (
                    await transaction.connection.scalars(
                        select(workflow_versions.c.snapshot_json)
                        .where(workflow_versions.c.workflow_id == workflow_id)
                        .order_by(workflow_versions.c.version.desc())
                    )
                ).all()
            )

        page = await self.paginator.page(
            {"kind": "workflow_versions", "workflow_id": workflow_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return WorkflowVersionPage.model_validate(page.model_dump())

    async def create(
        self, workflow_id: str, request: WorkflowVersionCreate, version: int, key: str
    ) -> MutationResult:
        path = "/api/v1/workflows/" + workflow_id + "/versions"
        semantics: dict[str, JsonValue] = {
            "version": version,
            "source": request.model_dump(mode="json", by_alias=True),
        }
        async with self.workflows.lock:
            replay = await self.database.replay("POST", path, key, semantics)
            if replay is not None:
                return replay
            operation_id = "workflow-version_" + sha256_hex(
                {"workflow_id": workflow_id, "key": key}
            )
            try:
                pending = await self.workflows.mutations.get(operation_id)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if pending["payload_json"].get("request") != semantics:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This key has different workflow version semantics.",
                        409,
                    )
                return await self.workflows.mutations.apply(operation_id, self.workflows.finalize)
            await self.workflows._recover()
            await self.workflows.catalog.refresh(None)
            row = await self.workflows.catalog.row(workflow_id)
            await self.workflows.catalog.refresh(row["workspace_id"])
            row = await self.workflows.catalog.row(workflow_id)
            if row["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The workflow version changed.", 412)
            resource = Workflow.model_validate(row["snapshot_json"])
            if resource.source.scope == "plugin":
                from .plugin_workflows import (
                    compile_template,
                )

                return await compile_template(self, row, request, version, key, semantics, path)
            if not resource.source.writable:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The workflow source is read-only.", 403
                )
            document = await self.parse(request.source)
            if document.id != row["source_key"]:
                raise ServiceError(
                    ErrorCode.INVALID_WORKFLOW,
                    "A workflow version cannot change its document ID.",
                    422,
                )
            document.display.setdefault("name", resource.name)
            document.display.setdefault("description", resource.description)
            compiled, dependencies = await self.prepare(document, row["workspace_id"], workflow_id)
            raw = render_workflow(document, *display_metadata(document))
            if len(raw) > self.workflows.catalog.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workflow source is too large.", 413
                )
            change = WorkflowMutation(
                action="version",
                root=row["root"],
                relative_path=row["relative_path"],
                workspace_id=row["workspace_id"],
                document=document,
                source_digest=bytes_digest(raw),
                expected_version=version,
                compiled_version=compiled,
                dependencies=dependencies,
                idempotency_key=key,
                request=semantics,
                request_path=path,
            )
            await self.workflows.mutations.prepare_write(
                operation_id,
                Path(row["root"]),
                row["workspace_id"] is not None,
                row["relative_path"],
                row["source_digest"],
                raw,
                change.model_dump(mode="json", by_alias=True),
            )
            return await self.workflows.mutations.apply(operation_id, self.workflows.finalize)
