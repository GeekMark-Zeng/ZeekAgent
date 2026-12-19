"""Execute bounded leaf tasks without recursively starting a complete delivery pipeline."""

from typing import Any, cast

from pydantic import JsonValue, ValidationError

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation import (
    AgentAssignment as AgentAssignment,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation import (
    ObservedAgentInvocation,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.task_errors import TaskModelFailure
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.tool_permissions import AgentToolLimit


class TaskExecutor(ObservedAgentInvocation):
    async def register(self) -> None:
        binding = self.configuration.agent_binding
        if (
            self.configuration.task_binding is not None
            or binding is None
            or binding.definition.type != "main"
            or self.configuration.development_id is None
        ):
            return
        if not binding.definition.delegation.enabled and not self.parent.has_module_pipeline:
            from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
            from zeekagent.domain.agent_tasks import needs_task_acceptance

            repository = AgentTaskRepository(
                self.parent.journal.database, self.configuration.development_id
            )
            if not any(needs_task_acceptance(task) for task in await repository.list()):
                return
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
            AgentTaskTools,
        )

        self.tasks = AgentTaskTools(self)
        self.tasks.register()

    def child_configuration(
        self, selected: TaskExecutionBinding, paths: list[str]
    ) -> RunConfiguration:
        permissions = selected.parent_permissions.model_copy(deep=True)
        if permissions.parent is not None:
            permissions.ancestors.append(permissions.parent)
        permissions.parent = permissions.agent
        permissions.agent = AgentToolLimit(
            permission=selected.definition.permission,
            allowed_tools=selected.definition.tools,
        )
        return self.configuration.model_copy(
            update={
                "agent_binding": None,
                "task_binding": selected.model_dump(mode="json"),
                "parent_agent_binding": selected.parent,
                "ancestor_agent_bindings": selected.ancestors,
                "workflow_parent": False,
                "model_ref": selected.model.model_ref,
                "model_binding": selected.model,
                "fallback_bindings": selected.fallbacks,
                "tool_permissions": permissions.model_dump(mode="json"),
                "delegated_write_paths": paths,
            }
        )

    async def execute_report(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        if self.tasks is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Verification task dispatch is unavailable.", 409
            )
        from zeekagent.adapters.engines.runtime.agent.internal.tasks.check_task_recovery import (
            existing_verification_task,
        )

        saved = await existing_verification_task(
            self.tasks.repository,
            call.logical_key,
            self.parent.run.id,
            self.parent.run.generation,
        )
        if saved is not None:
            contract = saved.contract.model_dump(mode="json")
            baseline = saved.baseline_snapshot_id
        else:
            contract = {
                "title": arguments.get("title", "Verify requested behavior"),
                "purpose": "verification",
                "template_ref": arguments.get("template_ref"),
                "task": arguments["task"],
                "context": arguments.get("context", ""),
                "input_artifact_ids": arguments.get("input_artifact_ids", []),
                "read_paths": arguments.get("read_paths"),
                "acceptance_criteria": arguments.get("acceptance_criteria")
                or [arguments.get("title", "Verify the scoped assignment's requested behavior.")],
            }
            baseline = arguments.get("baseline_snapshot_id")
            try:
                AgentTaskContract.model_validate(contract)
            except ValidationError as error:
                issues = [
                    {
                        "path": ".".join(str(part) for part in item["loc"]),
                        "code": item["type"],
                        "message": item["msg"],
                    }
                    for item in error.errors(
                        include_input=False, include_context=False, include_url=False
                    )
                ]
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "The verification assignment could not be admitted: "
                    + "; ".join(item["path"] + ": " + item["message"] for item in issues)
                    + ". Progress is retained; no verification worker was started.",
                    422,
                    details={
                        "reason": "verification_contract_invalid",
                        "issues": cast(JsonValue, issues),
                    },
                ) from None
        started = await self.tasks.start(
            call,
            contract,
            baseline_snapshot_id=baseline,
            managed_by="verification",
            command_check=saved.command_check if saved else arguments.get("command_check"),
        )
        result: dict[str, Any] = await self.tasks.wait_result(started["task_id"])
        if result.get("structured_result") is None:
            blocker = result.get("constraint_blocker")
            if result.get("constraint_suspended") and isinstance(blocker, dict):
                message = str(blocker.get("message") or "The current task scope needs resolution.")
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Verification is blocked by task constraints: " + message[:2048],
                    403,
                    details={
                        "reason": "verification_task_constraint",
                        "invocation_id": result.get("invocation_id"),
                        "task_id": result.get("task_id"),
                        "task_revision": result.get("task_revision"),
                        "constraint_blocker": blocker,
                    },
                )
            if result.get("error"):
                raise TaskModelFailure(Diagnostic.model_validate(result["error"]), result)
            questions = result.get("questions")
            blockers = (
                [
                    str(item["message"])
                    for item in questions
                    if isinstance(item, dict)
                    and item.get("kind") == "agent_task_blocked"
                    and item.get("message")
                ]
                if isinstance(questions, list)
                else []
            )
            if blockers:
                raise TaskModelFailure(
                    Diagnostic(
                        code="verification_task_blocked",
                        severity="error",
                        message="Verification requested coordinator guidance: "
                        + " | ".join(blockers)[:2048],
                        details={"reason": "coordination_required"},
                    ),
                    result,
                )
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The verification task returned no validated report.",
                422,
                details={"invocation_id": result.get("invocation_id")},
            )
        return result
