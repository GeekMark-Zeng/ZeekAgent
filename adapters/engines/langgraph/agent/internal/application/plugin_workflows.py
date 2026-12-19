"""Compile exact package templates while preserving read-only reviewed source files."""

from typing import TYPE_CHECKING

from pydantic import JsonValue
from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.engines.runtime.execution.api.plugin_integrity import validate_component
from zeekagent.adapters.storage.api.installation_tables import (
    plugin_components,
    plugin_installations,
)
from zeekagent.adapters.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.adapters.storage.api.workflow_tables import workflow_versions
from zeekagent.adapters.storage.api.workflow_versions import publish_version
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workflow_resources import Workflow, WorkflowVersionCreate
from zeekagent.domain.workflows import McpToolNode, SubgraphNode, WorkflowDocument

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.application.workflow_versions import (
        WorkflowVersionService,
    )


async def compile_template(
    service: "WorkflowVersionService",
    row: RowMapping,
    request: WorkflowVersionCreate,
    version: int,
    key: str,
    semantics: dict[str, JsonValue],
    path: str,
) -> MutationResult:
    database = service.database
    resource = Workflow.model_validate(row["snapshot_json"])
    await validate_component(database, service.workflows.catalog.settings, resource.id)
    document = await service.parse(request.source)
    if document != WorkflowDocument.model_validate(row["entry_json"]):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Compile the exact package template or copy it into a separately "
            "managed workflow before editing.",
            403,
        )
    async with database.engine.connect() as connection:
        plugin_id = await connection.scalar(
            select(plugin_components.c.plugin_id).where(
                plugin_components.c.resource_id == resource.id
            )
        )
        members = (
            await connection.execute(
                select(
                    resource_catalog.c.kind, resource_catalog.c.source_key, resource_catalog.c.id
                )
                .join(plugin_components, plugin_components.c.resource_id == resource_catalog.c.id)
                .where(plugin_components.c.plugin_id == plugin_id)
            )
        ).all()
    references = {(kind, name): identifier for kind, name, identifier in members}
    for node in document.nodes.values():
        if isinstance(node, McpToolNode) and ("mcp", node.server_ref) in references:
            node.server_ref = references[("mcp", node.server_ref)]
        if isinstance(node, SubgraphNode) and ("workflow", node.workflow_ref) in references:
            node.workflow_ref = references[("workflow", node.workflow_ref)]
    compiled, dependencies = await service.prepare(document, row["workspace_id"], resource.id)

    async def publish(transaction: Transaction) -> MutationResult:
        owner = await transaction.connection.scalar(
            select(plugin_installations.c.id).where(
                plugin_installations.c.id == plugin_id, plugin_installations.c.deleted.is_(False)
            )
        )
        if owner is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The package owner was removed.", 404)
        value = await transaction.connection.scalar(
            select(workflow_versions.c.id).where(workflow_versions.c.id == compiled.id)
        )
        if value is None:
            await publish_version(transaction, compiled, dependencies)
        updated = resource.model_copy(
            update={
                "version": version + 1,
                "updated_at": utc_now(),
                "current_version_id": compiled.id,
            }
        )
        await transaction.update_versioned(
            resource_catalog,
            resource.id,
            version,
            {
                "updated_at": updated.updated_at.isoformat(),
                "snapshot_json": updated.model_dump(mode="json"),
            },
        )
        await transaction.connection.execute(
            insert(resource_versions).values(
                resource_id=resource.id,
                version=updated.version,
                snapshot_json=updated.model_dump(mode="json"),
            )
        )
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_id": resource.id,
                    "resource_kind": "workflow",
                    "version": updated.version,
                    "config_digest": compiled.compiled_graph_digest,
                },
            )
        )
        return MutationResult(
            status_code=201,
            body=compiled.model_dump(mode="json"),
            headers={"ETag": f'"{compiled.version}"'},
        )

    return await database.mutate("POST", path, key, semantics, publish)
