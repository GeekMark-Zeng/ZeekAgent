"""Compile task instructions and least authority without catalog worker identities."""

from typing import TYPE_CHECKING

from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.runtime.execution.api.agent_catalog import (
    AgentCatalog,
    resolve_reference,
)
from zeekagent.adapters.engines.runtime.execution.api.agent_selection import bind_definition
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.resources.prompts.coding_prompts import SIM_REVIEW, task_prompt

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

CAPABILITY_TOOLS = {
    "file_read": {
        "read_file",
        "list_directory",
        "search_files",
        "search_content",
        "git_status",
        "git_diff",
        "git_log",
    },
    "file_edit": {"write_file", "edit_file", "delete_file", "publish_module_delivery"},
    "validation": {"run_validation", "run_browser", "get_process", "stop_process"},
    "web_read": {"web_search", "web_fetch"},
    "artifact_read": {"read_artifact"},
    "skill_read": {"use_skill"},
}
CAPABILITY_ENTRY_TOOLS = {
    **CAPABILITY_TOOLS,
    "file_edit": {"write_file", "edit_file", "delete_file"},
    "validation": {"run_validation", "run_browser"},
}


async def execution_parent_id(parent: "FileToolMiddleware", identifier: str) -> str:
    """Retain admission ancestry while anchoring a continued main task in its current run."""
    async with parent.journal.database.engine.connect() as connection:
        original = await get_invocation(connection, identifier)
        if (original.run_id, original.generation) == (parent.run.id, parent.run.generation):
            return original.id
        previous = run_record(await run_row(connection, original.run_id))
        current = await get_invocation(connection, parent.observer.invocation_id)
    if (
        original.kind != "main_agent"
        or original.depth != 0
        or current.kind != "main_agent"
        or current.depth != 0
        or (current.run_id, current.generation) != (parent.run.id, parent.run.generation)
        or previous.development_id is None
        or previous.development_id != parent.run.development_id
        or previous.session_id != parent.run.session_id
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The original task parent cannot be transferred into this execution scope.",
            403,
        )
    return current.id


async def prepare_binding(
    parent: "FileToolMiddleware",
    contract: AgentTaskContract,
    *,
    service_verification: bool = False,
    defer_image_validation: bool = False,
) -> TaskExecutionBinding:
    configuration = parent.configuration
    from zeekagent.domain.pipeline import PipelineSettings

    verification_admission = (
        service_verification
        and configuration.workflow_parent
        and contract.purpose == "verification"
        and PipelineSettings.model_validate(configuration.pipeline).enabled
        and PipelineSettings.model_validate(configuration.pipeline).verification.enabled
    )
    from zeekagent.adapters.engines.langgraph.workflows.workflow_scope import require_node_path

    for path in contract.writable_paths:
        require_node_path(
            parent,
            path,
            "write"
            if parent.files is not None and parent.files.target(path).exists()
            else "create",
        )
    root = configuration.agent_binding
    if (
        configuration.task_binding is not None
        or root is None
        or not root.definition.delegation.enabled
    ):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Task delegation is not enabled.", 403)
    if contract.purpose == "implementation" and not configuration.task_scope_required:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Implementation tasks require an admitted conversation task scope.",
            403,
        )
    current = await AgentPolicy(
        parent.journal.database, parent.settings, configuration
    ).parent_for_task(service_verification=verification_admission)
    await admit_artifact_inputs(parent, contract.input_artifact_ids)
    template = None
    model = configuration.model_binding
    fallbacks = list(configuration.fallback_bindings)
    if contract.template_ref is not None:
        catalog = AgentCatalog(parent.journal.database, parent.settings)
        candidates = await catalog.available(configuration.workspace_id)
        selected = resolve_reference(candidates, contract.template_ref)
        allowed = {
            item.id
            for reference in root.definition.delegation.template_refs
            if (item := resolve_reference(candidates, reference)) is not None
        }
        if (
            selected is None
            or selected.id not in allowed
            or not selected.enabled
            or selected.definition.type != "sub"
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The requested task template is unavailable in the parent scope.",
                403,
            )
        template = bind_definition(selected, candidates)
        if template.definition.model_ref:
            resolver = ModelResolver(parent.journal.database, parent.settings)
            user, workspace = await resolver.documents(configuration.workspace_id)
            model = resolver.resolve_documents(
                user,
                workspace,
                workspace_id=configuration.workspace_id,
                turn_model=None,
                turn_model_present=False,
                session_model=None,
                agent_model=template.definition.model_ref,
            )
            fallbacks = []
            for reference in model.provider.fallback_model_refs:
                candidate = resolver.resolve_documents(
                    user,
                    workspace,
                    workspace_id=configuration.workspace_id,
                    turn_model=reference,
                    turn_model_present=True,
                    session_model=None,
                )
                if candidate.model_ref != model.model_ref:
                    fallbacks.append(candidate)
    if model is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Select a model before starting a task.", 409
        )
    if contract.images and not defer_image_validation:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_images import (
            task_input_text,
            validate_image_inputs,
        )
        from zeekagent.adapters.storage.api.artifacts import ArtifactService

        content = task_input_text(contract.task, contract.context, contract.role_brief)
        await validate_image_inputs(
            ArtifactService(parent.journal.database, parent.settings),
            parent.run,
            contract.images,
            configuration.model_copy(update={"model_binding": model}),
            max_bytes=parent.settings.max_request_bytes - len(content.encode("utf-8")),
            input_artifact_ids=contract.input_artifact_ids,
            invocation_id=parent.observer.invocation_id,
        )
    capabilities = contract.requested_capabilities
    if capabilities is None:
        capabilities = ["file_read", "artifact_read", "skill_read"]
        capabilities += (
            ["file_edit", "validation"]
            if contract.purpose == "implementation"
            else ["validation"]
            if contract.purpose == "verification"
            else []
        )
    tools = {"report_agent_blocked", "search_tools"} if capabilities else {"report_agent_blocked"}
    if (
        capabilities
        and parent.configuration.harness
        and parent.configuration.harness.enables("working_context")
    ):
        tools.add("manage_context")
    for capability in capabilities:
        tools.update(CAPABILITY_TOOLS[capability])
    tools &= set(current.allowed_tools or []) & set(root.definition.tools)
    for limit in parent.frozen.limits("parent"):
        if limit.allowed_tools is not None:
            tools &= set(limit.allowed_tools)
    if template is not None:
        tools &= set(template.definition.tools)
    if contract.requested_capabilities is not None:
        denied = [
            capability
            for capability in contract.requested_capabilities
            if not (CAPABILITY_ENTRY_TOOLS[capability] & tools)
        ]
        if denied:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The requested task capabilities are outside the admitted parent authority.",
                403,
                details={
                    "reason": "task_capability_denied",
                    "capabilities": [str(item) for item in denied],
                },
            )
    permission = "workspace_full" if contract.purpose == "implementation" else "workspace_readonly"
    levels = ["workspace_readonly", "workspace_full", "full"]
    permission = min(
        [permission, current.permission, *([template.definition.permission] if template else [])],
        key=levels.index,
    )
    if contract.purpose == "implementation" and (
        permission == "workspace_readonly" or not {"write_file", "edit_file"} & tools
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The task has no permitted source editing capability.", 403
        )
    policy = configuration.harness
    guidance = (
        SIM_REVIEW
        if policy and policy.compact_sim and service_verification
        else task_prompt(verification=contract.purpose == "verification")
    )
    if template:
        guidance += "\n\nProfessional task guidance:\n" + template.definition.system_prompt
    return TaskExecutionBinding.seal(
        {
            "task_id": "pending",
            "contract_digest": content_digest(contract.model_dump(mode="json")),
            "parent": root.model_dump(mode="json"),
            "ancestors": [
                source.model_dump(mode="json")
                for source in [
                    *configuration.ancestor_agent_bindings,
                    *(
                        [configuration.parent_agent_binding]
                        if configuration.parent_agent_binding
                        else []
                    ),
                ]
            ],
            "parent_permissions": configuration.tool_permissions,
            "parent_invocation_id": parent.observer.invocation_id,
            "purpose": contract.purpose,
            "title": contract.title,
            **({"role_brief": contract.role_brief} if contract.role_brief else {}),
            **(
                {"read_paths": [item.model_dump(mode="json") for item in contract.read_paths]}
                if contract.read_paths is not None
                else {}
            ),
            **(
                {"requested_capabilities": contract.requested_capabilities}
                if contract.requested_capabilities is not None
                else {}
            ),
            "authority_digest": content_digest(
                {
                    "parent": root.model_dump(mode="json"),
                    "permissions": configuration.tool_permissions,
                    "live_limit": current.model_dump(mode="json"),
                }
            ),
            **({"service_verification": True} if verification_admission else {}),
            "system_prompt": guidance,
            "tools": sorted(tools),
            "permission": permission,
            "model": model.model_dump(mode="json"),
            "fallbacks": [item.model_dump(mode="json") for item in fallbacks],
            "template": template.model_dump(mode="json") if template else None,
        }
    )


async def admit_artifact_inputs(parent: "FileToolMiddleware", identifiers: list[str]) -> None:
    if not identifiers:
        return
    from zeekagent.adapters.engines.langgraph.execution.api.artifact_tools import (
        require_artifact_access,
    )
    from zeekagent.adapters.storage.api.artifacts import ArtifactService

    artifacts = ArtifactService(parent.journal.database, parent.settings)
    for identifier in identifiers:
        artifact = await artifacts.get(identifier)
        if artifact.origin.get("purpose") == "task_history":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Main task history cannot be delegated. "
                "Share only the relevant facts in the contract.",
                403,
            )
        await parent.authorize("read_artifact", {"artifact_id": identifier})
        await require_artifact_access(
            artifacts, parent.run.session_id, artifact, invocation_id=parent.observer.invocation_id
        )
