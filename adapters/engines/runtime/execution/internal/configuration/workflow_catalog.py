"""Project workflow source files into versioned resources without implicit compilation."""

import asyncio
import os
from pathlib import Path
from typing import Literal

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.engines.runtime.execution.internal.configuration.workflow_files import (
    WorkflowFile,
    execution_digest,
    read_workflows,
)
from zeekagent.adapters.storage.api.configuration_tables import configuration_mutations
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import sha256_hex, utc_now
from zeekagent.domain.workflow_resources import Workflow
from zeekagent.domain.workflows import WorkflowDocument


def workflow_id(document_id: str, workspace_id: str | None) -> str:
    return "workflow_" + sha256_hex({"name": document_id, "workspace_id": workspace_id})[:32]


async def workflow_row(transaction: Transaction, identifier: str) -> RowMapping | None:
    return (
        (
            await transaction.connection.execute(
                select(resource_catalog).where(
                    resource_catalog.c.id == identifier, resource_catalog.c.kind == "workflow"
                )
            )
        )
        .mappings()
        .one_or_none()
    )


async def publish_workflow(
    transaction: Transaction,
    source: WorkflowFile,
    *,
    enabled: bool | None = None,
    compiled_version_id: str | None = None,
    deleted: bool = False,
    invalid_source: bool = False,
) -> Workflow:
    identifier = workflow_id(source.document.id, source.workspace_id)
    previous = await workflow_row(transaction, identifier)
    if previous is not None and enabled is None:
        enabled = previous["enabled_override"]
    current = compiled_version_id
    if current is None and previous is not None and not (deleted or invalid_source):
        old_document = WorkflowDocument.model_validate(previous["entry_json"])
        if execution_digest(old_document) == execution_digest(source.document):
            current = previous["snapshot_json"].get("current_version_id")
    scope: Literal["workspace_zeek", "user_zeek"] = (
        "workspace_zeek" if source.workspace_id else "user_zeek"
    )
    now = utc_now()
    resource = Workflow(
        id=identifier,
        version=previous["version"] + 1 if previous else 1,
        created_at=previous["created_at"] if previous else now,
        updated_at=now,
        name=source.name,
        description=source.description,
        source=ResourceSource(
            scope=scope,
            scope_id=source.workspace_id,
            path=str(source.root / source.relative_path),
            qualified_name=f"workspace:{source.workspace_id}:{source.document.id}"
            if source.workspace_id
            else "user:" + source.document.id,
            writable=True,
            digest=source.source_digest,
        ),
        enabled=enabled is True and current is not None and not (deleted or invalid_source),
        current_version_id=None if deleted or invalid_source else current,
        node_types=sorted({node.type for node in source.document.nodes.values()}),
    )
    body = resource.model_dump(mode="json")
    if (
        previous is not None
        and previous["deleted"] == deleted
        and previous["enabled_override"] == enabled
        and all(
            body[key] == previous["snapshot_json"].get(key)
            for key in body
            if key not in {"version", "updated_at"}
        )
    ):
        return Workflow.model_validate(previous["snapshot_json"])
    values = {
        "kind": "workflow",
        "root": str(source.root),
        "relative_path": source.relative_path,
        "workspace_id": source.workspace_id,
        "source_scope": scope,
        "source_key": source.document.id,
        "entry_json": source.document.model_dump(mode="json", by_alias=True),
        "source_digest": source.source_digest,
        "enabled_override": enabled,
        "deleted": deleted,
        "snapshot_json": body,
        "updated_at": now.isoformat(),
    }
    if previous is None:
        await transaction.connection.execute(
            insert(resource_catalog).values(
                id=identifier, version=1, created_at=now.isoformat(), **values
            )
        )
    else:
        await transaction.update_versioned(
            resource_catalog, identifier, previous["version"], values
        )
    await transaction.connection.execute(
        insert(resource_versions).values(
            resource_id=identifier, version=resource.version, snapshot_json=body
        )
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={
                "resource_kind": "workflow",
                "resource_id": identifier,
                "version": resource.version,
                "config_digest": source.source_digest,
            },
        )
    )
    return resource


class WorkflowCatalog:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        max_bytes: int,
        max_depth: int,
        max_items: int,
    ) -> None:
        self.database, self.settings = database, settings
        self.max_bytes, self.max_depth, self.max_items = max_bytes, max_depth, max_items
        self.diagnostics: list[Diagnostic] = []

    async def root(self, workspace_id: str | None) -> Path:
        if workspace_id is None:
            return self.settings.data_dir
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
        return Path(value)

    async def refresh(self, workspace_id: str | None) -> None:
        root = await self.root(workspace_id)
        files, diagnostics = await asyncio.to_thread(
            read_workflows,
            root,
            workspace_id,
            max_bytes=self.max_bytes,
            max_depth=self.max_depth,
            max_items=self.max_items,
        )
        self.diagnostics = diagnostics
        async with self.database.transaction() as transaction:
            rows = (
                (
                    await transaction.connection.execute(
                        select(resource_catalog).where(
                            resource_catalog.c.kind == "workflow",
                            resource_catalog.c.source_scope != "plugin",
                            resource_catalog.c.workspace_id.is_(None)
                            if workspace_id is None
                            else resource_catalog.c.workspace_id == workspace_id,
                            resource_catalog.c.deleted.is_(False),
                        )
                    )
                )
                .mappings()
                .all()
            )
            known = {os.path.normcase(str(root / row["relative_path"])) for row in rows}
            for diagnostic in diagnostics:
                if os.path.normcase(diagnostic.path or "") not in known:
                    raise ServiceError(
                        ErrorCode.INVALID_WORKFLOW,
                        "Repair the new invalid workflow source before resolving this scope.",
                        422,
                        details={"path": diagnostic.path},
                    )
            pending = await transaction.connection.scalars(
                select(configuration_mutations.c.relative_path).where(
                    configuration_mutations.c.state == "prepared",
                    configuration_mutations.c.root == str(root),
                )
            )
            prefix = ".zeek/workflows/" if workspace_id else "workflows/"
            if any(path and path.startswith(prefix) for path in pending):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Reconcile the pending workflow source write first.",
                    409,
                )
            seen = set()
            for source in files:
                seen.add(source.document.id)
                await publish_workflow(transaction, source)
            failures = {os.path.normcase(item.path or ""): item for item in diagnostics}
            for row in rows:
                if row["source_key"] in seen:
                    continue
                failure = failures.get(os.path.normcase(str(root / row["relative_path"])))
                await publish_workflow(
                    transaction,
                    WorkflowFile(
                        root,
                        row["relative_path"],
                        workspace_id,
                        WorkflowDocument.model_validate(row["entry_json"]),
                        str(failure.details["source_digest"]) if failure else row["source_digest"],
                    ),
                    deleted=failure is None,
                    invalid_source=failure is not None,
                )

    async def row(self, identifier: str) -> RowMapping:
        async with self.database.transaction() as transaction:
            row = await workflow_row(transaction, identifier)
        if row is None or row["deleted"]:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workflow not found.", 404)
        return row

    async def available(self, workspace_id: str | None) -> list[Workflow]:
        await self.refresh(None)
        if workspace_id is not None:
            await self.refresh(workspace_id)
        async with self.database.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        select(resource_catalog)
                        .where(
                            resource_catalog.c.kind == "workflow",
                            resource_catalog.c.deleted.is_(False),
                        )
                        .order_by(
                            resource_catalog.c.workspace_id.is_not(None), resource_catalog.c.id
                        )
                    )
                )
                .mappings()
                .all()
            )
        selected = {}
        for row in rows:
            if row["workspace_id"] in {None, workspace_id}:
                value = Workflow.model_validate(row["snapshot_json"])
                selected[
                    value.source.qualified_name
                    if value.source.scope == "plugin"
                    else row["source_key"]
                ] = value
        return [selected[key] for key in sorted(selected)]
