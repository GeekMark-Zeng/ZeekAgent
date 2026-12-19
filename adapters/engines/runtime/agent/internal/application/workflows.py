"""Manage workflow source files with recoverable writes and immutable catalog revisions."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.engines.runtime.execution.api.mutations import ConfigurationMutations
from zeekagent.adapters.engines.runtime.execution.api.workflow_catalog import (
    WorkflowCatalog,
    publish_workflow,
    workflow_id,
    workflow_row,
)
from zeekagent.adapters.engines.runtime.execution.api.workflow_files import (
    WorkflowFile,
    render_workflow,
)
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_tables import resource_catalog
from zeekagent.adapters.storage.api.tables import idempotency
from zeekagent.adapters.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.adapters.storage.api.workflow_tables import workflow_versions
from zeekagent.adapters.storage.api.workflow_versions import (
    publish_version,
    require_no_workflow_references,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.domain.workflow_resources import (
    Workflow,
    WorkflowCreate,
    WorkflowDependencies,
    WorkflowPage,
    WorkflowPatch,
    WorkflowVersion,
)
from zeekagent.domain.workflows import WorkflowDocument


class WorkflowMutation(StrictModel):
    resource_kind: Literal["workflow"] = "workflow"
    action: Literal["create", "patch", "delete", "version"]
    root: str
    relative_path: str
    workspace_id: str | None
    document: WorkflowDocument
    source_digest: str
    expected_version: int | None = None
    enabled: bool | None = None
    idempotency_key: str | None = None
    request: dict[str, JsonValue] = Field(default_factory=dict)
    request_path: str = "/api/v1/workflows"
    compiled_version: WorkflowVersion | None = None
    dependencies: WorkflowDependencies | None = None


class WorkflowService:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        max_bytes: int,
        max_depth: int,
        max_items: int,
    ) -> None:
        self.database = database
        self.catalog = WorkflowCatalog(database, settings, max_bytes, max_depth, max_items)
        self.mutations = ConfigurationMutations(database, settings.data_dir / "configuration-locks")
        self.paginator = Paginator(database)
        self.lock = asyncio.Lock()
        self.diagnostics: list[Diagnostic] = []
        self.compile_initial: (
            Callable[
                [WorkflowDocument, str | None, str],
                Awaitable[tuple[WorkflowVersion, WorkflowDependencies]],
            ]
            | None
        ) = None

    async def finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        change = WorkflowMutation.model_validate(payload)
        identity = workflow_id(change.document.id, change.workspace_id)
        previous = await workflow_row(transaction, identity)
        if change.expected_version is not None and (
            previous is None or previous["version"] != change.expected_version
        ):
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT, "The workflow changed during its source write.", 412
            )
        if change.action == "create" and previous is not None and not previous["deleted"]:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The workflow source identity already exists.", 409
            )
        resource = await publish_workflow(
            transaction,
            WorkflowFile(
                Path(change.root),
                change.relative_path,
                change.workspace_id,
                change.document,
                change.source_digest,
            ),
            enabled=change.enabled,
            deleted=change.action == "delete",
            compiled_version_id=change.compiled_version.id if change.compiled_version else None,
        )
        if change.compiled_version is not None:
            if change.dependencies is None or change.compiled_version.workflow_id != resource.id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The prepared workflow compilation is inconsistent.",
                    409,
                )
            existing = await transaction.connection.scalar(
                select(workflow_versions.c.snapshot_json).where(
                    workflow_versions.c.id == change.compiled_version.id
                )
            )
            if existing is None:
                await publish_version(transaction, change.compiled_version, change.dependencies)
            elif WorkflowVersion.model_validate(existing) != change.compiled_version:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The immutable workflow version was changed.",
                    409,
                )
        result = MutationResult(
            status_code=201
            if change.action == "create"
            else 204
            if change.action == "delete"
            else 200,
            body={} if change.action == "delete" else resource.model_dump(mode="json"),
            headers={} if change.action == "delete" else {"ETag": f'"{resource.version}"'},
        )
        if change.action == "create":
            result.headers["Location"] = "/api/v1/workflows/" + resource.id
        if change.action == "version":
            assert change.compiled_version is not None
            result = MutationResult(
                status_code=201,
                body=change.compiled_version.model_dump(mode="json", by_alias=True),
                headers={
                    "Location": "/api/v1/workflows/"
                    + resource.id
                    + "/versions/"
                    + change.compiled_version.id,
                    "ETag": f'"{change.compiled_version.version}"',
                },
            )
        if change.idempotency_key is not None:
            await transaction.connection.execute(
                insert(idempotency).values(
                    method="POST",
                    normalized_path=change.request_path,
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
            if row["payload_json"].get("resource_kind") != "workflow":
                continue
            try:
                await self.mutations.apply(identifier, self.finalize)
            except (OSError, ServiceError):
                self.diagnostics.append(
                    Diagnostic(
                        code="workflow_recovery_required",
                        severity="error",
                        message="A pending workflow source write requires reconciliation.",
                        details={"operation_id": identifier},
                    )
                )

    async def recover(self) -> None:
        async with self.lock:
            await self._recover()

    async def get(self, identifier: str) -> Workflow:
        async with self.lock:
            await self._recover()
            await self.catalog.refresh(None)
            row = await self.catalog.row(identifier)
            if row["workspace_id"] is not None:
                await self.catalog.refresh(row["workspace_id"])
                row = await self.catalog.row(identifier)
            return Workflow.model_validate(row["snapshot_json"])

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> WorkflowPage:
        async with self.lock:
            values = []
            if cursor is None and snapshot_cursor is None:
                await self._recover()
                values = [
                    item.model_dump(mode="json")
                    for item in await self.catalog.available(workspace_id)
                ]

            async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
                return values

            page = await self.paginator.page(
                {"kind": "workflows", "workspace_id": workspace_id},
                read,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )
            return WorkflowPage.model_validate(page.model_dump())

    async def create(self, body: WorkflowCreate, key: str) -> MutationResult:
        request = body.model_dump(mode="json", by_alias=True)
        async with self.lock:
            replay = await self.database.replay("POST", "/api/v1/workflows", key, request)
            if replay is not None:
                return replay
            operation_id = "workflow-create_" + sha256_hex({"key": key})
            try:
                pending = await self.mutations.get(operation_id)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if pending["payload_json"].get("request") != request:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This key has different workflow semantics.",
                        409,
                    )
                return await self.mutations.apply(operation_id, self.finalize)
            await self._recover()
            workspace_id = body.write_scope.workspace_id
            await self.catalog.refresh(workspace_id)
            identity = workflow_id(body.document.id, workspace_id)
            async with self.database.transaction() as transaction:
                previous = await workflow_row(transaction, identity)
            if previous is not None and not previous["deleted"]:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This source layer already defines the workflow ID.",
                    409,
                )
            root = await self.catalog.root(workspace_id)
            relative = (".zeek/workflows/" if workspace_id else "workflows/") + identity + ".yaml"
            document = body.document.model_copy(deep=True)
            document.display.update(name=body.name, description=body.description)
            from zeekagent.adapters.engines.runtime.execution.api.workflow_validation import (
                validate_local,
            )

            await asyncio.to_thread(
                validate_local, document, self.catalog.max_depth, self.catalog.max_items
            )
            raw = render_workflow(document, body.name, body.description)
            if len(raw) > self.catalog.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workflow source is too large.", 413
                )
            compiled_version = None
            dependencies = None
            if body.enabled:
                if self.compile_initial is None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "The workflow compiler is unavailable.",
                        503,
                    )
                compiled_version, dependencies = await self.compile_initial(
                    document, workspace_id, identity
                )
            change = WorkflowMutation(
                action="create",
                root=str(root),
                relative_path=relative,
                workspace_id=workspace_id,
                document=document,
                source_digest=bytes_digest(raw),
                enabled=body.enabled,
                idempotency_key=key,
                request=request,
                compiled_version=compiled_version,
                dependencies=dependencies,
            )
            await self.mutations.prepare_write(
                operation_id,
                root,
                workspace_id is not None,
                relative,
                "missing",
                raw,
                change.model_dump(mode="json", by_alias=True),
            )
            return await self.mutations.apply(operation_id, self.finalize)

    async def change(
        self, identifier: str, body: WorkflowPatch | None, version: int
    ) -> MutationResult:
        async with self.lock:
            await self._recover()
            await self.catalog.refresh(None)
            row = await self.catalog.row(identifier)
            await self.catalog.refresh(row["workspace_id"])
            row = await self.catalog.row(identifier)
            if row["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The workflow version changed.", 412)
            current = Workflow.model_validate(row["snapshot_json"])
            if current.source.scope == "plugin":
                if body is None or body.model_fields_set != {"enabled"}:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Manage package definitions through their owning plugin.",
                        403,
                    )
                if body.enabled and current.current_version_id is None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "Compile the package template before enabling it.",
                        503,
                    )
                from zeekagent.adapters.engines.runtime.execution.api.plugins import (
                    change_component,
                )

                assert body.enabled is not None
                return await change_component(self.database, identifier, version, body.enabled)
            if body is not None and any(
                item.path == current.source.path for item in self.catalog.diagnostics
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Repair the workflow document before editing its metadata.",
                    409,
                )
            if not current.source.writable:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The workflow source is read-only.", 403
                )
            if body is not None and body.enabled is True and current.current_version_id is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Compile an immutable workflow version before enabling it.",
                    503,
                )
            if body is None:
                await self.require_unreferenced(current, row["source_key"])
            document = WorkflowDocument.model_validate(row["entry_json"])
            name = body.name if body and body.name is not None else current.name
            description = (
                body.description if body and body.description is not None else current.description
            )
            document.display.update(name=name, description=description)
            raw = render_workflow(document, name, description) if body is not None else None
            if raw is not None and len(raw) > self.catalog.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workflow source is too large.", 413
                )
            change = WorkflowMutation(
                action="patch" if body is not None else "delete",
                root=row["root"],
                relative_path=row["relative_path"],
                workspace_id=row["workspace_id"],
                document=document,
                source_digest=bytes_digest(raw),
                expected_version=version,
                enabled=body.enabled if body else False,
            )
            operation_id = new_id("workflow-mutation")
            await self.mutations.prepare_write(
                operation_id,
                Path(row["root"]),
                row["workspace_id"] is not None,
                row["relative_path"],
                row["source_digest"],
                raw,
                change.model_dump(mode="json", by_alias=True),
            )
            return await self.mutations.apply(operation_id, self.finalize)

    async def require_unreferenced(self, resource: Workflow, document_id: str) -> None:
        await require_no_workflow_references(self.database, "workflow", resource.id)
        aliases = {resource.id, resource.source.qualified_name, document_id}
        async with self.database.engine.connect() as connection:
            documents = await connection.scalars(
                select(resource_catalog.c.entry_json).where(
                    resource_catalog.c.kind == "workflow",
                    resource_catalog.c.id != resource.id,
                    resource_catalog.c.deleted.is_(False),
                )
            )
            for value in documents:
                candidate = WorkflowDocument.model_validate(value)
                if any(
                    node.type == "subgraph" and node.workflow_ref.partition("@")[0] in aliases
                    for node in candidate.nodes.values()
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Another workflow source references this workflow.",
                        409,
                    )
