"""Admit immutable workflow runs through the same durable session queue as conversation turns."""

import asyncio

from zeekagent.adapters.engines.langgraph.agent.api.runs import (
    RunAdmission,
    RunPreparer,
    RunService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.workflow_versions import (
    WorkflowVersionService,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import COMPILER_VERSION
from zeekagent.adapters.engines.runtime.execution.api.runtime import RunConfigurationResolver
from zeekagent.adapters.engines.runtime.execution.api.workflow_validation import validate_local
from zeekagent.adapters.storage.api.transactions import MutationResult
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Session, UserInput
from zeekagent.domain.runs import RunConfiguration, TurnCreate
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.workflow_resources import WorkflowRunBinding, WorkflowRunCreate
from zeekagent.workflows.workflow_schemas import validate_value


class WorkflowRunService:
    def __init__(self, runs: RunService, versions: WorkflowVersionService) -> None:
        self.runs, self.versions = runs, versions
        self.resolver = RunConfigurationResolver(runs.database, runs.settings)

    def preparer(self, workflow_id: str, request: WorkflowRunCreate) -> RunPreparer:
        async def prepare(session: Session, turn: TurnCreate) -> RunConfiguration:
            resource = await self.versions.workflows.get(workflow_id)
            if resource.source.scope_id not in {None, session.workspace_id}:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The workflow belongs to another workspace.", 403
                )
            if not resource.enabled:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Enable the workflow before running it.", 403
                )
            version, _ = await self.versions.repository.get(workflow_id, request.version_id)
            if version.compiler_version != COMPILER_VERSION:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The workflow requires an unavailable compiler version.",
                    409,
                )
            registry = await self.versions.repository.closure(
                version, self.versions.factory.max_depth, self.versions.factory.max_items
            )
            for child, _ in registry.values():
                current = await self.versions.workflows.get(child.workflow_id)
                if not current.enabled or current.source.scope_id not in {
                    None,
                    session.workspace_id,
                }:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "A referenced workflow is disabled or outside this workspace.",
                        403,
                    )
            bindings = await asyncio.to_thread(
                validate_local,
                version.document,
                self.versions.factory.max_depth,
                self.versions.factory.max_items,
            )
            await asyncio.to_thread(validate_value, bindings.input, request.input, "/input")
            requires_model = any(
                node.type == "agent" and node.model_ref is None
                for child, _ in registry.values()
                for node in child.document.nodes.values()
            )
            configuration = await self.resolver.prepare(
                session, turn, require_model=requires_model, conversation=False
            )
            if requires_model and configuration.model_binding is not None:
                requires_tools = any(
                    node.type == "agent" and node.model_ref is None and node.tools
                    for child, _ in registry.values()
                    for node in child.document.nodes.values()
                )
                for model in [configuration.model_binding, *configuration.fallback_bindings]:
                    if requires_tools and not model.profile.tool_calling:
                        raise ServiceError(
                            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                            "Inherited workflow models must support the node's declared tools.",
                            422,
                        )
                    if not (model.profile.structured_output or model.profile.tool_calling):
                        raise ServiceError(
                            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                            "Inherited workflow models require structured output or tool calling.",
                            422,
                        )
            return configuration.model_copy(
                update={
                    "task_scope_required": any(
                        node.type == "agent"
                        for child, _ in registry.values()
                        for node in child.document.nodes.values()
                    ),
                    "workflow": WorkflowRunBinding(
                        workflow_id=workflow_id,
                        version_id=version.id,
                        compiled_graph_digest=version.compiled_graph_digest,
                        input=request.input,
                        debug=request.debug,
                    ),
                },
                deep=True,
            )

        return prepare

    async def create(
        self, workflow_id: str, request: WorkflowRunCreate, key: str
    ) -> MutationResult:
        turn = TurnCreate(
            input=UserInput.model_validate(
                {
                    "content_blocks": [
                        {
                            "type": "text",
                            "text": "Workflow request:\n"
                            + canonical_json(
                                {
                                    "workflow_id": workflow_id,
                                    "version_id": request.version_id,
                                    "input": request.input,
                                }
                            ),
                        }
                    ]
                }
            ),
            busy_action=request.busy_action,
        )
        admission = RunAdmission(
            path="/api/v1/workflows/" + workflow_id + "/runs",
            semantics=request.model_dump(mode="json"),
            prepare=self.preparer(workflow_id, request),
            workflow_version_id=request.version_id,
            graph_version=COMPILER_VERSION,
        )
        return await self.runs.create_turn(request.session_id, turn, key, admission=admission)
