"""Check current provider references before removing their writable definition."""

from collections.abc import Iterator
from typing import Any
from urllib.parse import unquote

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_catalog import (
    AgentCatalog,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    resolve_definition,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.provider_catalog import (
    ProviderCatalog,
)
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.api.workflow_versions import require_no_workflow_references
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import Provider, ProviderFileEntry


def binding_tree(values: list[Any]) -> Iterator[dict[str, Any]]:
    pending = list(values)
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            yield value
            children = value.get("dependencies", {})
            if isinstance(children, dict):
                pending.extend(children.values())


async def provider_dependencies(
    catalog: ProviderCatalog, resource: Provider, entry: ProviderFileEntry
) -> list[JsonValue]:
    await require_no_workflow_references(catalog.database, "provider", resource.id)
    keys = {resource.id, entry.definition.name}
    if entry.id:
        keys.add(entry.id)

    def matches(reference: str | None) -> bool:
        return bool(reference and unquote(reference.partition("/")[0]) in keys)

    dependencies: list[JsonValue] = []
    agents = AgentCatalog(catalog.database, catalog.settings)
    async with catalog.database.engine.connect() as connection:
        pending_jobs = (
            (
                await connection.execute(
                    select(jobs.c.id).where(
                        jobs.c.status.not_in(["succeeded", "failed", "cancelled"]),
                        jobs.c.payload_json["provider_id"].as_string() == resource.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        dependencies.extend("job:" + job_id for job_id in pending_jobs)
        extraction_jobs = (
            await connection.execute(
                select(jobs.c.id, jobs.c.kind, jobs.c.payload_json).where(
                    jobs.c.kind.in_(["memory_extraction", "provider_test", "session_title"]),
                    jobs.c.status.not_in(["succeeded", "failed", "cancelled"]),
                )
            )
        ).all()
        for job_id, kind, payload in extraction_jobs:
            configuration = payload.get("configuration", {})
            bindings = [
                payload.get("binding"),
                configuration.get("model_binding") if kind == "session_title" else None,
                *(configuration.get("fallback_bindings", []) if kind == "session_title" else []),
                configuration.get("extraction_binding"),
                *configuration.get("extraction_fallback_bindings", []),
            ]
            if any(
                isinstance(binding, dict) and binding.get("provider_resource_id") == resource.id
                for binding in binding_tree(bindings)
            ):
                dependencies.append("job:" + job_id)
        scope_ids = list((await connection.scalars(select(workspaces.c.id))).all())
        session_rows = (
            (
                await connection.execute(
                    select(sessions.c.id, sessions.c.workspace_id, sessions.c.model_ref)
                )
            )
            .mappings()
            .all()
        )
        for session in session_rows:
            if (
                resource.source.scope_id is None
                or session["workspace_id"] == resource.source.scope_id
            ) and matches(session["model_ref"]):
                dependencies.append("session:" + session["id"])
        active = (
            (
                await connection.execute(
                    select(runs.c.id, config_snapshots.c.snapshot_json)
                    .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
                    .where(runs.c.status.not_in(["succeeded", "failed", "cancelled"]))
                )
            )
            .mappings()
            .all()
        )
        for run in active:
            configuration = run["snapshot_json"]
            bindings = [
                configuration.get("model_binding"),
                *configuration.get("fallback_bindings", []),
                configuration.get("intent_binding"),
                *configuration.get("intent_fallback_bindings", []),
                configuration.get("summary_binding"),
                configuration.get("extraction_binding"),
                *configuration.get("summary_fallback_bindings", []),
                *configuration.get("extraction_fallback_bindings", []),
            ]
            task_binding = configuration.get("task_binding")
            if task_binding:
                bindings.extend([task_binding.get("model"), *task_binding.get("fallbacks", [])])
            frozen_reference = any(
                isinstance(binding, dict)
                and (
                    binding.get("provider_resource_id") == resource.id
                    or (
                        not binding.get("provider_resource_id")
                        and matches(binding.get("model_ref"))
                    )
                )
                for binding in binding_tree(bindings)
            )
            if (
                resource.source.scope_id is None
                or configuration.get("workspace_id") == resource.source.scope_id
            ) and (
                frozen_reference
                or (
                    not configuration.get("model_binding")
                    and matches(configuration.get("model_ref"))
                )
            ):
                dependencies.append("run:" + run["id"])
        task_values = await connection.scalars(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.snapshot_json["status"].as_string().not_in(["accepted", "cancelled"])
            )
        )
        for task in task_values:
            binding = task.get("execution_binding") or {}
            models = [binding.get("model"), *binding.get("fallbacks", [])]
            if any(
                isinstance(model, dict) and model.get("provider_resource_id") == resource.id
                for model in binding_tree(models)
            ):
                dependencies.append("task:" + task["id"])
    for scope_id in [None, *scope_ids]:
        if resource.source.scope_id is not None and scope_id != resource.source.scope_id:
            continue
        for agent in await agents.available(scope_id):
            if matches(resolve_definition(agent.definition).model_ref):
                reference_id = "agent:" + agent.id
                if reference_id not in dependencies:
                    dependencies.append(reference_id)
        document = (await catalog.read(scope_id)).document
        setting_key = "model_ref" if scope_id else "default_model_ref"
        reference = document.settings.get(setting_key)
        if scope_id is None and setting_key not in document.settings:
            reference = catalog.settings.default_model_ref
        if isinstance(reference, str) and matches(reference):
            dependencies.append("configuration:" + (scope_id or "user"))
        pipeline = document.settings.get("pipeline", {})
        intent_model = pipeline.get("intent_model_ref") if isinstance(pipeline, dict) else None
        if scope_id is None and not intent_model:
            intent_model = catalog.settings.pipeline.intent_model_ref
        if isinstance(intent_model, str) and matches(intent_model):
            dependencies.append("configuration:pipeline:" + (scope_id or "user"))
        for section, field in (
            ("memory", "embedding_provider_ref"),
            ("memory", "extraction_model_ref"),
            ("context", "summary_model_ref"),
        ):
            configuration = document.settings.get(section, {})
            selected = configuration.get(field) if isinstance(configuration, dict) else None
            if scope_id is None and (
                not isinstance(configuration, dict) or field not in configuration
            ):
                selected = getattr(getattr(catalog.settings, section), field)
            if isinstance(selected, str) and matches(selected):
                dependencies.append("configuration:" + section + ":" + (scope_id or "user"))
        for provider in document.providers.values():
            wrapper_refs = (
                list(provider.definition.kalibr.paths.values())
                if provider.definition.kalibr
                else [provider.definition.spendguard.model_ref]
                if provider.definition.spendguard
                else []
            )
            if provider.definition.name != entry.definition.name and any(
                matches(value) for value in wrapper_refs
            ):
                dependencies.append("wrapper:" + provider.definition.name)
            if provider.definition.name != entry.definition.name and any(
                matches(value) for value in provider.definition.fallback_model_refs
            ):
                dependencies.append("fallback:" + provider.definition.name)
    return dependencies


async def check_provider_dependencies(
    catalog: ProviderCatalog, resource: Provider, entry: ProviderFileEntry
) -> None:
    dependencies = await provider_dependencies(catalog, resource, entry)
    if dependencies:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Current resources still reference this provider.",
            409,
            details={"dependencies": dependencies},
        )
