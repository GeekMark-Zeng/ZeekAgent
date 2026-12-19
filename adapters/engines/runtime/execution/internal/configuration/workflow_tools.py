"""Freeze enabled executable workflow references before a conversational run starts."""

import asyncio

from zeekagent.adapters.engines.runtime.execution.internal.configuration.workflow_catalog import (
    WorkflowCatalog,
)
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.adapters.storage.api.workflow_versions import WorkflowVersionRepository
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflow_resources import WorkflowToolBinding
from zeekagent.workflows.workflow_schemas import SchemaProfile


async def freeze_workflows(
    database: Database, settings: AppSettings, workspace_id: str | None
) -> list[WorkflowToolBinding]:
    catalog = WorkflowCatalog(
        database,
        settings,
        settings.max_request_bytes,
        settings.max_document_depth,
        settings.max_document_items,
    )
    repository = WorkflowVersionRepository(database)
    result = []
    for resource in await catalog.available(workspace_id):
        if not resource.enabled or resource.current_version_id is None:
            continue
        version, _ = await repository.get(resource.id, resource.current_version_id)
        profile = SchemaProfile(
            version.document.definitions, settings.max_document_depth, settings.max_document_items
        )
        schema = await asyncio.to_thread(
            profile.resolve, version.document.input_schema, "/input_schema"
        )
        if not isinstance(schema, dict):
            raise ServiceError(
                ErrorCode.INVALID_WORKFLOW, "Workflow input must be an object schema.", 422
            )
        result.append(
            WorkflowToolBinding(
                workflow_id=resource.id,
                version_id=version.id,
                name=resource.source.qualified_name,
                display_name=resource.name,
                description=resource.description,
                compiled_graph_digest=version.compiled_graph_digest,
                input_schema=schema,
            )
        )
    return result
