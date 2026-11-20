"""Expose bounded pipeline controls without expanding file or delegation permissions."""

import asyncio
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from zeekagent.builtin.module_pipeline_example import MODULE_PIPELINE_EXAMPLE
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.modules.contracts.api.permissions import ActionFacts
from zeekagent.modules.execution.api.file_mutations import FileMutationCall
from zeekagent.modules.execution.api.permissions import PermissionPolicy
from zeekagent.modules.execution.api.session_permissions import current_permissions
from zeekagent.modules.execution.api.tool_contracts import create_runtime_tool
from zeekagent.modules.storage.api.task_constraints import read_scope, scope_id
from zeekagent.modules.storage.api.task_scope_admission import check_file, scope_lock

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
    from zeekagent.modules.agent.internal.runtime.module_pipeline import ModulePipeline


class ConfigureModulePipeline(StrictModel):
    plan: ModulePipelinePlan = Field(
        description="Reviewed architecture contract. Adapt the example to actual files and user "
        "requirements; it is not a requirement to split a task or add checks without purpose.",
        examples=[MODULE_PIPELINE_EXAMPLE],
    )
    expected_revision: int | None = Field(
        default=None,
        ge=1,
        description="Omit for first registration. To revise an existing plan, read "
        "get_module_pipeline and supply its current revision; preserve original ownership "
        "and required coverage.",
    )


class PublishModuleDelivery(StrictModel):
    module_id: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=32768)


class AcceptModuleDelivery(StrictModel):
    module_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)


class RepairModuleDeliveries(StrictModel):
    module_ids: list[str] = Field(min_length=1, max_length=64)
    feedback: str = Field(min_length=1, max_length=16384)


class GetModulePipeline(StrictModel):
    retry_check_ids: list[str] = Field(default_factory=list, max_length=16)


async def authorize_repair_dispatch(
    tools: "FileToolMiddleware", pipeline: "ModulePipeline", module_ids: list[str]
) -> None:
    """Check actual proposed writes without entering the post-admission repair guard."""
    state = await pipeline.load()
    selected = set(module_ids)
    if state is None or not selected or len(selected) != len(module_ids):
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Select unique admitted repair modules.", 422)
    modules = {module.id: module for module in state.plan.modules}
    if not selected <= modules.keys():
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The repair includes an unknown module.", 422)
    if tools.files is None:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Module repairs require a workspace.", 403)
    paths = sorted({path for identifier in selected for path in modules[identifier].files})
    targets = tuple(tools.files.target(path) for path in paths)
    live = await current_permissions(tools.resolver, tools.run.session_id, tools.run.id)
    live.agent = await tools.agent_policy.current_limit("repair_module_deliveries")
    limits = (*tools.frozen.limits("frozen"), *live.limits("live"))
    action = ActionFacts("repair_module_deliveries", "file_write", targets)
    for settings in (*tools.frozen.automatic_settings(frozen=True), *live.automatic_settings()):
        decision = await asyncio.to_thread(
            PermissionPolicy().evaluate,
            action,
            workspace=tools.files.root,
            automatic=settings.automatic_level,
            limits=limits,
        )
        if decision.disposition != "allow":
            raise ServiceError(ErrorCode.PERMISSION_DENIED, decision.reason, 403)
    async with tools.journal.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(tools.run))
    for path, target in zip(paths, targets, strict=True):
        check_file(scope, tools.files.root, path, "write" if target.exists() else "create")


def register_module_tools(
    tools: "FileToolMiddleware",
    pipeline: "ModulePipeline",
    *,
    child: bool = False,
) -> None:
    specifications: dict[str, tuple[type[BaseModel], str]] = {
        "configure_module_pipeline": (
            ConfigureModulePipeline,
            "Admit a minimal architecture contract with owners, module prerequisites, runtime "
            "relationships and module/group/overall checks before dispatch. Exact files only. "
            "scopes.input_paths lists extra files, not a root selector: omit it or use [] for "
            "module files already selected by module_ids; never use ['.'] here. Every module "
            "needs a required local check; link requirements and relationships explicitly by ID. "
            "See plan's valid two-module example. After an input error, correct the plan and "
            "resubmit before dispatching owners. Architect advice is not authority; this tool "
            "does not grant paths, reassign owners, or relax frozen-input checks.",
        ),
        "get_module_pipeline": (
            GetModulePipeline,
            "Read module deliveries, check reports, unresolved coverage and the repair budget. "
            "Use retry_check_ids only for readonly checks after the environment changed or an "
            "interrupted attempt has settled; the service enforces retry eligibility and caps.",
        ),
        "publish_module_delivery": (
            PublishModuleDelivery,
            "Publish one complete module from your fixed read view and owned files. This preserves "
            "your task and ownership and automatically queues applicable independent checks. "
            "Publishing is not acceptance; continue other ready modules in your contract.",
        ),
        "accept_module_delivery": (
            AcceptModuleDelivery,
            "Accept the exact module version after reviewing its service-validated local checks. "
            "This releases module prerequisites, not task file ownership or overall acceptance.",
        ),
        "repair_module_deliveries": (
            RepairModuleDeliveries,
            "Admit one bounded repair batch for failed checks. Original owners retain all files. "
            "Running owners receive guidance; settled owners resume. Environment blocks require "
            "reconciliation rather than speculative code repairs.",
        ),
    }
    for name, (schema, description) in specifications.items():
        if child and name != "publish_module_delivery":
            continue
        if not child and not tools.configuration.task_scope_required:
            if name == "configure_module_pipeline" or not getattr(
                tools, "has_module_pipeline", False
            ):
                continue
        if any(
            limit.allowed_tools is not None and name not in limit.allowed_tools
            for limit in tools.frozen.limits("frozen")
        ):
            continue

        async def handle(
            call: FileMutationCall,
            arguments: dict[str, Any],
            tool_name: str = name,
        ) -> dict[str, Any]:
            await tools.authorize(tool_name, arguments)
            if tool_name == "configure_module_pipeline":
                request = ConfigureModulePipeline.model_validate(arguments)
                return await pipeline.configure(request.plan, request.expected_revision)
            if tool_name == "publish_module_delivery":
                publication = PublishModuleDelivery.model_validate(arguments)
                return await pipeline.publish(
                    tools, call, publication.module_id, publication.summary
                )
            if tool_name == "accept_module_delivery":
                acceptance = AcceptModuleDelivery.model_validate(arguments)
                return await pipeline.accept(acceptance.module_id, acceptance.version)
            if tool_name == "repair_module_deliveries":
                repair = RepairModuleDeliveries.model_validate(arguments)
                # Metadata controls keep generation/tool restrictions without demanding writes.
                # Repair is different: it resumes writers and must recheck live file authority.
                async with scope_lock(tools.journal.database, scope_id(tools.run)):
                    await authorize_repair_dispatch(tools, pipeline, repair.module_ids)
                # Owner resumption may acquire the file lock, which precedes the scope lock.
                return await pipeline.repair(repair.module_ids, repair.feedback, call=call)
            inspection = GetModulePipeline.model_validate(arguments)
            if inspection.retry_check_ids:
                await pipeline.retry_checks(inspection.retry_check_ids)
            await pipeline.reconcile()
            state = await pipeline.load()
            return pipeline.summary(state) if state else {"configured": False}

        tools.external[name] = handle
        tools.tools.append(
            create_runtime_tool(
                coroutine=tools.executor(name),
                name=name,
                description=description,
                args_schema=schema,
            )
        )
