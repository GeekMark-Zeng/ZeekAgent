"""Bind the durable task scheduler to existing specialist graphs and controlled file tools."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from langgraph.errors import GraphInterrupt
from langgraph.types import interrupt
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import (
    AgentAssignment,
    TaskExecutor,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    helper_baseline,
    task_baseline,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_input_admission import (
    require_selected_inputs,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.model_scope import ModelCallScope
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.file_ownership import (
    accept_main_files,
    activate_files,
    claim_files,
    records,
    settle_files,
)
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_records import require_idle_processes
from zeekagent.adapters.storage.api.run_repository import read_input_boundary
from zeekagent.domain.agent_reports import AnalysisReport
from zeekagent.domain.agent_task_actions import task_actions
from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import Limits, StrictModel
from zeekagent.domain.steering import TaskContractUpdate
from zeekagent.domain.task_reports import DeliveryReport
from zeekagent.domain.verification import VerificationReport
from zeekagent.ports.api.cleanup import complete_cleanup


class TaskListInput(StrictModel):
    task_ids: list[str] = Field(default_factory=list, max_length=64)
    after_cursor: int = Field(
        default=0, ge=0, description="Return tasks changed after the last status cursor."
    )
    include_completed: bool = Field(
        default=False, description="Include accepted and historical tasks in the initial page."
    )
    limit: int = Field(default=32, ge=1, le=64)


class TaskWaitInput(StrictModel):
    after_cursor: int = Field(default=0, ge=0)
    timeout_seconds: float = Field(default=30, ge=0, le=30)


class TaskReplyInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)
    action: Literal["accept", "resume", "takeover", "retire"]
    contract_update: TaskContractUpdate | None = None
    message: str = Field(default="", max_length=32768)
    writable_paths: list[str] = Field(
        default_factory=list,
        max_length=256,
        description="Additional exact files for resume only; existing scope is retained.",
    )


class TaskCancelInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)


class TaskReviewInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)
    action: Literal["accept", "takeover", "retire"]
    contract_update: TaskContractUpdate | None = None
    message: str = Field(default="", max_length=32768)


class TaskBlockedInput(StrictModel):
    message: Annotated[str, Field(min_length=1, max_length=8192)]
    missing_fact: Annotated[str, Field(min_length=3, max_length=1024)] | None = Field(
        default=None,
        description="For a managed verification question, identify the specific external fact "
        "only the coordinator can provide. Omit this for a contract conflict.",
    )
    reason: Literal["missing_fact", "contract_conflict"] = "missing_fact"
    conflicting_requirements: list[Annotated[str, Field(min_length=8, max_length=2048)]] = Field(
        default_factory=list,
        max_length=8,
        description="For contract_conflict, quote two distinct requirements from this assignment.",
    )

    @field_validator("message")
    @classmethod
    def concrete_blocker(cls, value: str) -> str:
        if value.strip().casefold() in {"", "placeholder", "todo", "tbd", "..."}:
            raise ValueError(
                "Describe the concrete missing fact or conflicting requirement, not a stub. "
                "A verification verdict is not a request for coordination; return the required "
                "report with supported findings and any limitations."
            )
        return value


class TaskMessageInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=32768)
    kind: Literal["context", "clarification", "guidance"] = "context"


def text_only_analysis(contract: AgentTaskContract) -> bool:
    """Only an explicit no-tools, no-files assignment can omit workspace inputs."""
    return (
        contract.purpose == "analysis"
        and contract.requested_capabilities == []
        and contract.read_paths == []
        and not contract.writable_paths
        and not contract.depends_on
        and contract.owner_key is None
    )


def task_view(task: AgentTask, *, details: bool = False) -> dict[str, Any]:
    from zeekagent.security.task_contract_guidance import failure_view

    return {
        "task_id": task.id,
        "status": task.status,
        "revision": task.revision,
        "task": task.contract.task if details else task.contract.task[:256],
        "title": task.contract.title,
        "purpose": task.contract.purpose,
        "managed_by": task.managed_by,
        "writable_paths": task.contract.writable_paths,
        "depends_on": task.contract.depends_on,
        "invocation_id": task.invocation_id,
        "allowed_actions": task_actions(task),
        **(
            {"user_output": task.result["user_output"]}
            if task.status in {"succeeded", "accepted"} and "user_output" in task.result
            else {}
        ),
        **failure_view(task.result),
        **(
            {
                "result": task.result,
                "acceptance_criteria": task.contract.acceptance_criteria,
                **({"message": task.message} if task.message else {}),
            }
            if details
            else {
                "summary": str(task.result.get("summary", ""))[:512],
                "has_result": bool(task.result),
            }
        ),
    }


async def list_task_views(
    repository: AgentTaskRepository, arguments: dict[str, Any]
) -> dict[str, Any]:
    request = TaskListInput.model_validate(arguments)
    if request.task_ids:
        tasks = [await repository.get(identifier) for identifier in request.task_ids]
        return {"tasks": [task_view(task, details=True) for task in tasks]}
    page = await repository.status_page(
        after_cursor=request.after_cursor,
        include_completed=request.include_completed,
        limit=request.limit,
    )
    return {**page, "tasks": [task_view(task) for task in page["tasks"]]}


def register_task_blocker(tools: FileToolMiddleware) -> None:
    async def blocked(call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskBlockedInput.model_validate(arguments)
        extra: dict[str, Any] = (
            {"missing_fact": request.missing_fact} if request.missing_fact else {}
        )
        if request.reason == "contract_conflict":
            from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository

            identifier = tools.configuration.delegation_task_id
            if not identifier or not tools.run.development_id:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "A contract conflict needs an assigned task.", 422
                )
            task = await AgentTaskRepository(tools.journal.database, tools.run.development_id).get(
                identifier
            )
            context = "\n".join(
                [
                    task.contract.task,
                    task.contract.context,
                    *task.contract.acceptance_criteria,
                    *task.contract.non_goals,
                    task.message,
                ]
            )
            quotes = request.conflicting_requirements
            if len(set(quotes)) < 2 or any(
                not quote.strip() or quote not in context for quote in quotes
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Quote at least two distinct, exact requirements from the assigned contract "
                    "or coordinator reply. Do not invent a conflict or waive coverage.",
                    422,
                )
            extra = {"reason": "contract_conflict", "conflicting_requirements": quotes}
        response = interrupt({"kind": "agent_task_blocked", "message": request.message, **extra})
        return {"coordinator_reply": response}

    tools.catalog.register(
        handler=blocked,
        name="report_agent_blocked",
        description="Checkpoint this task and ask its coordinator for a missing fact. "
        "Only use this when an unanswered question prevents progress. Never use it to "
        "deliver a report or announce completion; call the report completion tool instead. "
        "Other tasks continue; resume keeps this task's identity and history. "
        "Before affected writes, report contradictions with reason=contract_conflict "
        "and at least two exact conflicting_requirements excerpts from the assignment. "
        "Ask for the smallest clarification; do not silently drop a criterion.",
        args_schema=TaskBlockedInput,
    )


class TaskDelegation(TaskExecutor):
    def __init__(self, owner: "AgentTaskTools", task: AgentTask) -> None:
        super().__init__(owner.delegation.driver, owner.parent, owner.child_scope)
        self.owner, self.task_record = owner, task
        self.prepared_invocation_id: str | None = None
        self.invocation_prefix = "agent-task:" + str(self.parent.run.generation) + ":"
        if task.result.get("constraint_suspended"):
            self.invocation_prefix += "scope-resume:" + str(task.execution_epoch) + ":"
        self.previous_invocation_id = task.invocation_id
        if task.contract.result_format == "verification":
            self.response_schema = VerificationReport
            self.assignment_instruction = (
                "Finish by calling the VerificationReport completion tool exactly once, without "
                "other execution tools in the same response. Preserve findings and limitations. "
                "A final blocked report is also a completion; report_agent_blocked is only for "
                "an unanswered coordinator question, never a report delivery channel."
            )
        elif task.contract.purpose == "implementation":
            self.response_schema = DeliveryReport
            self.assignment_instruction = (
                "Finish by calling the DeliveryReport completion tool exactly once, without "
                "other execution tools in the same response. Do not use report_agent_blocked "
                "to deliver completion or a final report. Account for "
                "every supplied criterion ID exactly once, with evidence and remaining risks. "
                "Use ready only when every criterion is supported; missing prerequisites are "
                "blocked. Cite actual process IDs, never invented executions. Ready means "
                "delivered for coordinator review, not accepted or globally verified."
            )
            from zeekagent.security.task_contract_guidance import CONTRACT_GUIDANCE

            self.assignment_instruction += " " + CONTRACT_GUIDANCE
        if task.contract.purpose == "analysis":
            self.response_schema = AnalysisReport
            self.assignment_instruction = (
                "Finish with the AnalysisReport completion tool exactly once, without other "
                'execution tools in the same response. Supply nonempty "user_answer" '
                'and "summary". '
                "user_answer is a brief natural explanation for the user in their reply "
                "language supplied in the task context; summary is the technical handoff "
                "with supporting facts, limitations and follow-up needs for the coordinator. "
                "Do not repeat source code or claim overall delivery. This is presentation "
                "only: do not run additional tools merely to format the answer."
            )
        elif self.response_schema is not None:
            self.assignment_instruction += (
                " In that same completion report, you must supply a nonempty user_answer "
                "as a short natural answer "
                "for the user. Follow the user's reply language supplied in the task context; "
                "technical service text and source-code language do not override it. Say what "
                "this assignment established and what still needs attention, without claiming "
                "the whole task is finished. Put technical evidence, findings, paths and receipt "
                "identifiers in summary and the other report fields for the coordinator. "
                "Do not emit a second report, a separate long explanation or repeat source code."
            )

    async def authorize_parent(self) -> None:
        from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
            current_permissions,
        )
        from zeekagent.domain.task_execution import TaskExecutionBinding

        assert self.task_record is not None
        binding = TaskExecutionBinding.model_validate(self.task_record.execution_binding)
        live = await current_permissions(
            self.parent.resolver, self.parent.run.session_id, self.parent.run.id
        )
        service_check = (
            binding.service_verification
            and self.task_record.managed_by == "verification"
            and self.task_record.contract.purpose == "verification"
        )
        if not binding.parent_permissions.permits_task_start(
            service_verification=service_check
        ) or any(
            limit.allowed_tools is not None and "start_agent_task" not in limit.allowed_tools
            for limit in live.limits("live")
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Current parent permissions exclude delegation.",
                403,
            )
        if not self.owner.coordinator.can_dispatch(self.task_record):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This task cannot dispatch in the current execution scope.",
                403,
            )
        await self.parent.check_generation()

    async def prepare_invocation(self, invocation: Invocation) -> None:
        assert self.task_record is not None
        parent = self.parent
        root = parent.files.root if parent.files is not None else None
        async with parent.file_lock:

            async def activate(connection: AsyncConnection, task: AgentTask) -> None:
                if root is not None:
                    await activate_files(
                        connection,
                        task.development_id,
                        task.id,
                        root,
                        invocation.id,
                        task.execution_epoch,
                    )

            current = await self.owner.repository.get(self.task_record.id)
            self.task_record = await self.owner.repository.change(
                current.id,
                current.revision,
                invocation_id=invocation.id,
                mutation=activate,
            )
            self.prepared_invocation_id = invocation.id


class AgentTaskTools:
    def __init__(self, delegation: TaskExecutor) -> None:
        self.delegation, self.parent = delegation, delegation.parent
        configuration = delegation.configuration
        self.child_scope = ModelCallScope()
        assert configuration.development_id is not None
        self.repository = AgentTaskRepository(
            self.parent.journal.database, configuration.development_id
        )
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline import (
            ModulePipeline,
        )

        self.module_pipeline = ModulePipeline(self)
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_recovery import (
            reconcile_task,
        )

        async def recover(task: AgentTask) -> AgentTask:
            return await reconcile_task(self, task)

        self.coordinator = AgentTaskCoordinator(
            self.repository,
            self.execute,
            run_id=self.parent.run.id,
            generation=self.parent.run.generation,
            capacity=Limits.model_validate(configuration.limits).subagents_per_run,
            admit=self.admit,
            accept_main=self.accept_main,
            recover=recover,
            on_changed=self.changed,
            on_external_failure=lambda diagnostic: (
                delegation.driver.task_scheduler.external_failure(self.parent.run.id, diagnostic)
            ),
            settle_result=self.settle_result,
            ready=self.module_ready,
        )
        self.coordinator.capacity = delegation.capacity
        definition = configuration.execution_definition
        self.delegation_enabled = enabled = definition is not None and definition.delegation.enabled
        self.coordinator.scheduling_enabled = enabled and configuration.task_scope_required
        self.coordinator.allow_verification = enabled and not configuration.task_scope_required
        delegation.driver.task_scheduler.attach(self)

    async def changed(self, identifier: str) -> None:
        from zeekagent.adapters.storage.api.execution_repository import get_invocation

        await self.delegation.driver.task_scheduler.notify(self.parent.run.id)
        task = await self.repository.get(identifier)
        if task.invocation_id is not None:
            async with self.parent.journal.database.engine.connect() as connection:
                invocation = await get_invocation(connection, task.invocation_id)
            await self.delegation.event(invocation)

    async def module_ready(self, task: AgentTask) -> bool:
        from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
            assignment_current,
        )

        from .module_pipeline_guard import (
            module_task_ready,
        )

        if not await assignment_current(self.parent, task):
            return False
        async with self.parent.journal.database.engine.connect() as connection:
            return await module_task_ready(connection, task)

    async def settle_result(self, connection: AsyncConnection, task: AgentTask) -> None:
        from zeekagent.adapters.storage.api.agent_task_leases import (
            fenced_worker_error,
            lease_matches,
        )
        from zeekagent.adapters.storage.api.agent_task_mailbox import AgentTaskMailbox

        lease = self.coordinator.held_leases.get(task.id)
        if lease is None or not await lease_matches(connection, lease):
            raise fenced_worker_error()
        await AgentTaskMailbox(self.repository).requeue_if_pending(connection, task)

    def register(self, target: FileToolMiddleware | None = None, handlers: Any = None) -> None:
        if self.parent.configuration.single_agent:
            # The service still owns verification and its recovery, never the model.
            return
        from .module_pipeline_tools import (
            register_module_tools,
        )

        target = target or self.parent
        handlers = handlers or self
        if target is self.parent:
            register_module_tools(target, self.module_pipeline)
        capacity = Limits.model_validate(self.parent.configuration.limits).subagents_per_run
        specifications: list[
            tuple[
                str,
                type[BaseModel],
                Callable[[FileMutationCall, dict[str, Any]], Awaitable[dict[str, Any]]],
                str,
            ]
        ] = [
            (
                "start_agent_task",
                AgentTaskContract,
                handlers.start,
                "Start an independent bounded task and immediately return its durable handle. "
                "Optionally describe its role with role_brief; role text never grants authority. "
                "Request only necessary capabilities. read_paths uses explicit file/subtree "
                "selectors; omission inherits the admitted view, [] forbids project reads. "
                "Include every writable file in an explicit read_paths scope, even files not "
                "created yet; for example read_paths=[{kind:'file',path:'game/storage.js'}] "
                "with writable_paths=['game/storage.js']. [] cannot accompany writes. "
                "Declare acceptance criteria, non-goals, dependencies and exact writable files. "
                f"At most {capacity} child tasks run concurrently in this run, shared with "
                "read-only specialists; excess tasks queue. Dispatch useful independent tasks "
                "together before waiting. Add depends_on only when an accepted output is needed, "
                "not merely because tasks share an interface. Keep tiny or coupled work local. "
                "For a registered module plan, use its original owner_key and that owner's "
                "exact files. A standalone assignment without a module plan may omit owner_key.",
            ),
            (
                "get_agent_tasks",
                TaskListInput,
                handlers.get,
                "List compact durable task status without copying child histories. "
                "After user steering, inspect outdated assignments before accepting them. "
                "Supply task_ids to read complete contracts and delivery evidence before "
                "accepting results; omit task_ids for active or unresolved tasks. Use after_cursor "
                "for changes, include_completed for history, and follow has_more without polling.",
            ),
            (
                "wait_agent_tasks",
                TaskWaitInput,
                handlers.wait,
                "Wait for actionable task events after a durable cursor. In service-managed "
                "runs, timeout_seconds=0 reads current events; a positive value opts into "
                "durable waiting until an event or new user input, without model polling. "
                "Handle a completed or blocked child while unrelated children continue. "
                "Read truncated reports with get_agent_tasks, matching the stated revision.",
            ),
            (
                "reply_agent_task",
                TaskReplyInput,
                handlers.reply,
                (
                    "Accept a successful coordinator-owned task or resume its original owner "
                    "with focused feedback. Tasks marked managed_by=verification belong to the "
                    "pipeline: inspect their reports and return your strategy or repaired "
                    "evidence so the pipeline schedules checks on a fresh snapshot. "
                    if self.coordinator.scheduling_enabled
                    else "Review and accept main-owned work, or take over settled historical work. "
                )
                + "Takeover gives a settled task's files to main; no other child can own them. "
                "When user steering supersedes an assignment, settle it first. Resume with "
                "contract_update={task:'Updated objective',acceptance_criteria:['Observable "
                "new behavior'],non_goals:[]} and a concrete message. This preserves capabilities, "
                "file ownership, candidate work and receipts. Or use retire to retain its history "
                "without publishing obsolete candidate files or claiming it passed. Main-owned "
                "work may supply contract_update when accepting its revised implementation.",
            ),
            (
                "cancel_agent_task",
                TaskCancelInput,
                handlers.cancel,
                "Cancel a task and settle its tools. Historical file ownership remains.",
            ),
        ]
        specifications.append(
            (
                "send_agent_task_message",
                TaskMessageInput,
                handlers.send_message,
                "Deliver a durable focused message to a queued, running or blocked task. "
                "The original worker reads it at a safe boundary; file scope does not change.",
            )
        )
        for name, schema, handler, description in specifications:
            if name == "start_agent_task" and not (
                self.coordinator.scheduling_enabled or self.coordinator.allow_verification
            ):
                continue
            target.catalog.register(
                handler=handler,
                name=name,
                description=description,
                args_schema=schema,
            )

    async def admit(self, connection: AsyncConnection, task: AgentTask) -> None:
        from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id
        from zeekagent.adapters.storage.api.task_scope_admission import check_file

        from .module_pipeline_guard import (
            admit_module_owner,
        )

        if task.managed_by == "verification":
            # Input may arrive while building the review contract. Check again in the
            # transaction that reserves the review, before charging a stale assignment.
            boundary = await read_input_boundary(
                connection,
                self.parent.run.id,
                include_adoption=self.parent.configuration.execution_scope_id
                in (None, self.parent.run.id),
            )
            require_running(boundary, self.parent.run.generation)
            if boundary.pending:
                raise SteeringBoundary()
        await admit_module_owner(connection, task)

        if task.execution_binding is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Task execution binding is required.", 403
            )
        if self.parent.files is None:
            if task.contract.writable_paths:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Source editing requires a workspace.", 403
                )
            return

        scope = await read_scope(connection, scope_id(self.parent.run))
        for path in task.contract.writable_paths:
            check_file(
                scope,
                self.parent.files.root,
                path,
                "write" if (self.parent.files.root / path).exists() else "create",
            )
        await claim_files(
            connection,
            task.development_id,
            task.id,
            self.parent.files.root,
            task.contract.writable_paths,
            scope_id=task.execution_binding.get("parent_invocation_id"),
        )

    async def accept_main(self, connection: AsyncConnection, task: AgentTask) -> None:
        if not task.contract.writable_paths:
            if task.invocation_id is not None:
                uncertain = await connection.scalar(
                    select(operations.c.id)
                    .where(
                        operations.c.snapshot_json["invocation_id"].as_string()
                        == task.invocation_id,
                        operations.c.status.in_(["running", "unknown"]),
                    )
                    .limit(1)
                )
                if uncertain is not None:
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "Reconcile the original task effects before acknowledging its outcome.",
                        409,
                    )
            return
        assert self.parent.files is not None
        if self.parent.copy_id is not None:
            await require_idle_processes(connection, self.parent.copy_id)
            uncertain = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == self.parent.copy_id,
                    operations.c.status.in_(["running", "unknown"]),
                )
                .limit(1)
            )
            if uncertain is not None:
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Settle workspace effects before accepting main-owned task output.",
                    409,
                )
        await accept_main_files(connection, task.development_id, task.id, self.parent.files.root)

    async def start(
        self,
        call: FileMutationCall,
        arguments: dict[str, Any],
        *,
        baseline_snapshot_id: str | None = None,
        managed_by: Literal["coordinator", "verification"] = "coordinator",
        command_check: dict[str, Any] | None = None,
        execution_parent: FileToolMiddleware | None = None,
        defer_image_validation: bool = False,
    ) -> dict[str, Any]:
        if managed_by != "verification" and self.parent.configuration.harness:
            self.parent.configuration.harness.require_delegation()
        request = AgentTaskContract.model_validate(arguments)
        if managed_by == "verification" and request.purpose != "verification":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Service-managed verification requires a read-only verification contract.",
                403,
            )
        if command_check is not None:
            from zeekagent.domain.verification import VerificationCheck

            check = VerificationCheck.model_validate(command_check)
            if (
                check.executor != "command"
                or managed_by != "verification"
                or request.purpose != "verification"
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Only the check service may admit a command check.",
                    403,
                )
        if not self.coordinator.scheduling_enabled and not (
            self.coordinator.allow_verification and not request.writable_paths
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Implementation delegation is not enabled in this task scope.",
                403,
            )
        if request.owner_key is not None and request.depends_on:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Module owners declare implementation prerequisites in the pipeline plan; "
                "do not mix them with whole-task depends_on inputs.",
                422,
            )
        existing = await self.repository.find(call.logical_key, request, self.parent.run.id)
        if existing is not None:
            return task_view(existing)
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import (
            prepare_binding,
        )
        from zeekagent.verification.verification_context import (
            ensure_verification_dispatch_allowed,
        )

        ensure_verification_dispatch_allowed(
            request,
            managed_by=managed_by,
            logical_key=call.logical_key,
        )
        binding = await prepare_binding(
            execution_parent or self.parent,
            request,
            service_verification=managed_by == "verification",
            defer_image_validation=defer_image_validation,
        )
        if self.parent.files is None and request.writable_paths:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Open a workspace before starting a development task.",
                409,
            )
        async with self.parent.file_lock:
            baseline = baseline_snapshot_id or (
                (
                    await helper_baseline(self.parent)
                    if request.purpose != "implementation"
                    and not self.parent.configuration.workflow_parent
                    else await task_baseline(self.parent, include_paths=request.writable_paths)
                )
                if self.parent.files and not text_only_analysis(request)
                else None
            )
            await require_selected_inputs(self.parent, request, baseline)
            task = await self.coordinator.start(
                call.logical_key,
                request,
                baseline,
                managed_by=managed_by,
                execution_binding=binding.model_dump(mode="json"),
                command_check=command_check,
            )
        return task_view(task)

    async def get(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        return await list_task_views(self.repository, arguments)

    async def send_message(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        from zeekagent.adapters.storage.api.agent_task_mailbox import AgentTaskMailbox

        request = TaskMessageInput.model_validate(arguments)
        message = await AgentTaskMailbox(self.repository).send(
            request.task_id,
            call.logical_key,
            request.content,
            kind=request.kind,
            expected_revision=request.expected_revision,
            expected_generation=self.parent.run.generation,
        )
        await self.delegation.driver.task_scheduler.notify(self.parent.run.id)
        return message.model_dump(mode="json")

    async def wait(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_mailbox import wait_page

        request = TaskWaitInput.model_validate(arguments)
        pending = await self.coordinator.pending()
        owner = getattr(self, "parent", None)
        events = await wait_page(
            self.repository, request.after_cursor, owner=owner, coordinator=self.coordinator
        )
        settled = [
            task for task in pending if task.status not in {"running", "queued", "cancelling"}
        ]
        if settled:
            return {
                **events,
                "needs_action": True,
                "tasks": [task_view(task) for task in settled],
                "next_step": "Waiting cannot resolve these settled tasks. Inspect their reports "
                "and use an allowed action at the current revision; do not repeat an empty wait.",
            }
        if request.timeout_seconds > 0:
            if not events["events"] and any(
                task.status in {"running", "queued", "cancelling"} for task in pending
            ):
                interrupt(
                    {
                        "kind": "agent_tasks_wait",
                        "after_cursor": events["cursor"],
                        "task_ids": [task.id for task in pending],
                    }
                )
                return await wait_page(
                    self.repository, events["cursor"], owner=owner, coordinator=self.coordinator
                )
        return events

    async def reply(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskReplyInput.model_validate(arguments)
        async with self.coordinator.decision_lock:
            return await AgentTaskTools._reply(self, call, request)

    async def _reply(self, call: FileMutationCall, request: TaskReplyInput) -> dict[str, Any]:
        current = await self.repository.get(request.task_id)
        if current.revision != request.expected_revision:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The assignment changed. Read its current revision before deciding; "
                "no candidate files were published by this request.",
                409,
                details={"task_id": current.id, "revision": current.revision},
            )
        if request.contract_update and request.contract_update.input_artifact_ids:
            from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import (
                admit_artifact_inputs,
            )

            await admit_artifact_inputs(self.parent, request.contract_update.input_artifact_ids)
        if current.managed_by == "verification":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The verification pipeline owns this check and its fixed input snapshot. "
                "Do not accept, resume or take over it through reply_agent_task. Inspect its "
                "report and return your strategy or repaired evidence; the pipeline will "
                "schedule the required checks on a fresh snapshot. Guidance cannot replace "
                "a check's captured files.",
                403,
                details={
                    "reason": "verification_pipeline_owned",
                    "task_id": current.id,
                    "revision": current.revision,
                    "allowed_actions": [action for action in task_actions(current)],
                },
            )
        from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
            stale_assignment,
        )
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
            current_scope,
        )

        scope = await current_scope(self.parent)
        outdated = stale_assignment(scope, current)
        revision = scope.steering_tasks.get(current.id, 0) if scope else 0

        async def validate_guidance(connection: AsyncConnection, task: AgentTask) -> None:
            from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id

            live = await read_scope(connection, scope_id(self.parent.run))
            if live is not None and (
                live.pending or scope is None or live.sequence != scope.sequence
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "New user guidance superseded this task decision. Read the current assignment.",
                    409,
                )

        if scope is not None and scope.pending:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Resolve new user guidance first.", 409
            )
        if current.retired:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "This assignment was retired.", 409)
        if (
            outdated
            and request.action in {"accept", "resume"}
            and (
                request.contract_update is None
                or not request.message.strip()
                or request.action == "accept"
                and not current.result.get("main_takeover")
            )
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The assignment is outdated. Resume it with contract_update and a concrete "
                "message, or retire it after settlement. Old results cannot be accepted.",
                409,
            )
        if request.action == "retire" and not outdated:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Only superseded assignments may be retired.", 422
            )
        if (
            request.contract_update is not None
            and request.action != "resume"
            and not (request.action == "accept" and current.result.get("main_takeover"))
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Update contracts on resume or main-owned acceptance.",
                422,
            )
        if request.action == "resume" and not self.delegation_enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Task delegation is disabled. Saved work remains available for permitted review "
                "or settled takeover; resuming a worker requires an authorized agent.",
                403,
                details={"reason": "task_delegation_disabled", "task_id": current.id},
            )
        if (
            request.action == "resume"
            and current.contract.writable_paths
            and not self.coordinator.scheduling_enabled
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Implementation scheduling is suspended; preserve the task and its file ownership.",
                403,
            )
        if request.writable_paths and request.action != "resume":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Additional file paths are only valid when resuming the original task.",
            )
        if request.action in {"takeover", "retire"}:
            worker = self.coordinator.workers.get(current.id)
            if current.status not in {
                "succeeded",
                "accepted",
                "blocked",
                "failed",
                "cancelled",
            } or (worker is not None and not worker.done()):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Settle the task before taking over its retained work.",
                    409,
                )
            if (
                request.action != "retire"
                and not outdated
                and current.contract.writable_paths
                and not current.result.get("main_takeover")
            ):
                from .task_publication import (
                    freeze_delivery,
                    publish_task_changes,
                )

                retained = await freeze_delivery(self.parent, current)
                await publish_task_changes(
                    self.parent,
                    current,
                    retained,
                    current.contract.writable_paths,
                    expected_revision=request.expected_revision,
                    decision=request.action,
                )
            async with self.parent.file_lock, self.coordinator.lock:
                current = await self.repository.get(request.task_id)
                if current.result.get("constraint_suspended") and not outdated:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "A scope-paused task retains its original file owner. "
                        "Resolve the scope and resume that owner before considering takeover.",
                        403,
                    )
                if current.status not in {
                    "succeeded",
                    "accepted",
                    "blocked",
                    "failed",
                    "cancelled",
                    "unknown",
                }:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Only a settled task with known effects can be taken over.",
                        409,
                    )
                root = self.parent.files.root if self.parent.files is not None else None
                if root is None and current.contract.writable_paths:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "A file-owning task requires its original workspace before takeover.",
                        403,
                    )
                worker = self.coordinator.workers.get(current.id)
                if worker is not None and not worker.done():
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Wait until the original task runner has settled.",
                        409,
                    )

                async def takeover(connection: AsyncConnection, task: AgentTask) -> None:
                    await validate_guidance(connection, task)
                    uncertain = (
                        await connection.scalar(
                            select(operations.c.id)
                            .where(
                                operations.c.snapshot_json["invocation_id"].as_string()
                                == task.invocation_id,
                                operations.c.status.in_(["running", "unknown"]),
                            )
                            .limit(1)
                        )
                        if task.invocation_id is not None
                        else None
                    )
                    if uncertain is not None:
                        raise ServiceError(
                            ErrorCode.OPERATION_RESULT_UNKNOWN,
                            "Reconcile all original task operations before takeover.",
                            409,
                        )
                    if root is None:
                        return
                    owned = [
                        row
                        for row in await records(connection, task.development_id, root)
                        if row["task_id"] == task.id
                    ]
                    epoch = max((row["epoch"] for row in owned), default=task.execution_epoch)
                    await settle_files(connection, task.development_id, task.id, root, epoch)
                    await settle_files(
                        connection,
                        task.development_id,
                        task.id,
                        root,
                        epoch,
                        takeover=True,
                    )

                task = await self.repository.change(
                    current.id,
                    request.expected_revision,
                    status="cancelled",
                    mutation=takeover,
                    result={**current.result, "main_takeover": True},
                    retired=request.action == "retire",
                    guidance_revision=revision
                    if request.action == "retire"
                    else current.guidance_revision,
                )
        elif request.action == "accept":
            from .module_pipeline_guard import (
                require_owner_deliveries,
            )

            async with self.parent.journal.database.engine.connect() as connection:
                await require_owner_deliveries(
                    connection,
                    await self.repository.get(request.task_id),
                )
            async with self.parent.file_lock:
                current = await self.repository.get(request.task_id)
            if (
                current.contract.purpose == "implementation"
                and current.status == "succeeded"
                and not current.result.get("main_takeover")
            ):
                from .task_publication import (
                    publish_task_changes,
                )

                snapshot = current.result.get("delivery", {})
                if not snapshot.get("snapshot_id"):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The task has no frozen delivery.", 409
                    )
                await publish_task_changes(
                    self.parent,
                    current,
                    snapshot,
                    current.contract.writable_paths,
                    expected_revision=request.expected_revision,
                    decision=request.action,
                )
            async with self.parent.file_lock:
                task = await self.coordinator.reply(
                    request.task_id,
                    request.expected_revision,
                    request.action,
                    request.message,
                    contract_update=request.contract_update,
                    guidance_revision=revision,
                    mutation=validate_guidance,
                )
        elif request.writable_paths and request.action == "resume":
            async with self.parent.file_lock:
                current = await self.repository.get(request.task_id)
                if current.contract.purpose != "implementation":
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Only implementation tasks can receive additional writable files.",
                        403,
                    )
                baseline = await task_baseline(self.parent, include_paths=request.writable_paths)
                task = await self.coordinator.reply(
                    request.task_id,
                    request.expected_revision,
                    request.action,
                    request.message,
                    writable_paths=request.writable_paths,
                    baseline_snapshot_id=baseline,
                    contract_update=request.contract_update,
                    guidance_revision=revision,
                    mutation=validate_guidance,
                )
        elif (
            request.action == "resume"
            and current.contract.purpose != "implementation"
            and not text_only_analysis(current.contract)
            and not self.parent.configuration.workflow_parent
            and self.parent.files is not None
        ):
            async with self.parent.file_lock:
                baseline = await helper_baseline(self.parent)
                await require_selected_inputs(self.parent, current.contract, baseline)
                task = await self.coordinator.reply(
                    request.task_id,
                    request.expected_revision,
                    request.action,
                    request.message,
                    baseline_snapshot_id=baseline,
                    contract_update=request.contract_update,
                    guidance_revision=revision,
                    mutation=validate_guidance,
                )
        else:
            assert request.action == "resume"
            task = await self.coordinator.reply(
                request.task_id,
                request.expected_revision,
                request.action,
                request.message,
                contract_update=request.contract_update,
                guidance_revision=revision,
                mutation=validate_guidance,
            )
        return task_view(task)

    async def cancel(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskCancelInput.model_validate(arguments)
        return task_view(await self.coordinator.cancel(request.task_id, request.expected_revision))

    async def wait_result(self, identifier: str, *, accept_summary: bool = False) -> dict[str, Any]:
        cursor = 0
        while True:
            events = await self.repository.events(cursor)
            cursor = events["cursor"]
            task = await self.repository.get(identifier)
            if task.status not in {"queued", "running", "cancelling"}:
                if (
                    accept_summary
                    and task.status == "succeeded"
                    and task.contract.purpose == "analysis"
                ):
                    task = await self.coordinator.reply(task.id, task.revision, "accept", "")
                return {
                    **task.result,
                    "task_id": task.id,
                    "invocation_id": task.invocation_id,
                    "task_status": task.status,
                    "task_revision": task.revision,
                }
            await self.coordinator.wait(cursor, 30)

    async def execute(self, task: AgentTask) -> dict[str, Any]:
        task, module_context = await self.module_pipeline.prepare_task(task)
        dependency_context = module_context
        if task.contract.depends_on:
            from zeekagent.kernel.planning.task_dependencies import (
                accepted_dependency_context,
            )

            tasks = {value.id: value for value in await self.repository.list()}
            accepted: set[str] = set()

            def dependencies(identifier: str) -> None:
                if identifier in accepted:
                    return
                dependency = tasks[identifier]
                if dependency.status != "accepted":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "A required task is no longer accepted.", 409
                    )
                accepted.add(identifier)
                for required in dependency.contract.depends_on:
                    dependencies(required)

            for identifier in task.contract.depends_on:
                dependencies(identifier)
            async with self.parent.file_lock:
                baseline = await task_baseline(
                    self.parent, sorted(accepted), include_paths=task.contract.writable_paths
                )
                current = await self.repository.get(task.id)
                task = await self.repository.change(
                    current.id, current.revision, baseline_snapshot_id=baseline
                )
            dependency_context += accepted_dependency_context(
                [tasks[identifier] for identifier in task.contract.depends_on]
            )
        child = TaskDelegation(self, task)
        from zeekagent.domain.task_execution import TaskExecutionBinding

        selected = TaskExecutionBinding.model_validate(task.execution_binding)
        configuration = child.child_configuration(
            selected, task.contract.writable_paths
        ).model_copy(
            update={
                "delegation_task_id": task.id,
                "delegation_epoch": task.execution_epoch,
                "baseline_snapshot_id": task.baseline_snapshot_id,
                **(
                    {
                        "delegation_worker_owner": self.coordinator.held_leases[task.id].owner,
                        "delegation_worker_token": self.coordinator.held_leases[task.id].token,
                    }
                ),
            }
        )
        policy = AgentPolicy(self.parent.journal.database, self.parent.settings, configuration)
        await policy.current_limit()
        from zeekagent.adapters.engines.langgraph.verification.goal_criterion_references import (
            presented_criterion,
            presented_review_context,
        )

        formal = task.managed_by == "verification"
        assignment = AgentAssignment(
            task=task.contract.task,
            images=task.contract.images,
            context=presented_review_context(task.contract.context, formal=formal)
            + "\nAcceptance criteria:\n"
            + "\n".join(
                presented_criterion(index, criterion, formal)
                for index, criterion in enumerate(task.contract.acceptance_criteria, 1)
            )
            + "\nNon-goals:\n"
            + "\n".join(task.contract.non_goals)
            + dependency_context,
        )
        result: dict[str, Any] = {}
        try:
            result = await child.invoke(
                FileMutationCall(logical_key=task.id), assignment, configuration, policy
            )
            if child.response_schema is DeliveryReport and result.get("status") == "succeeded":
                from .task_delivery import (
                    validate_delivery,
                )

                current = await self.repository.get(task.id)
                if (current.run_id, current.generation, current.execution_epoch) != (
                    task.run_id,
                    task.generation,
                    task.execution_epoch,
                ):
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "A replaced task execution cannot deliver evidence.",
                        409,
                    )
                result = await validate_delivery(
                    self.parent.journal.database, current, result, parent=self.parent
                )
                if "delivery" in result and "snapshot_id" not in result["delivery"]:
                    from .task_publication import (
                        freeze_delivery,
                    )

                    result["delivery"].update(await freeze_delivery(self.parent, current))
        except GraphInterrupt as error:
            values = [item.value for item in error.args[0]]
            conflict = any(
                isinstance(value, dict) and value.get("reason") == "contract_conflict"
                for value in values
            )
            result = {
                "status": "blocked",
                "summary": "Task contract contains unresolved contradictory requirements. "
                "Clarify the quoted requirements and resume the same owner."
                if conflict
                else "Task needs coordination.",
                **({"reason": "contract_conflict"} if conflict else {}),
                "questions": values,
                **(
                    {
                        "constraint_suspended": True,
                        "constraint_blocker": next(
                            value
                            for value in values
                            if isinstance(value, dict) and value.get("kind") == "task_constraint"
                        ),
                    }
                    if any(
                        isinstance(value, dict) and value.get("kind") == "task_constraint"
                        for value in values
                    )
                    else {}
                ),
            }
        finally:

            async def settle() -> None:
                current = await self.repository.get(task.id)
                if (
                    child.prepared_invocation_id is None
                    or current.invocation_id != child.prepared_invocation_id
                    or current.execution_epoch != task.execution_epoch
                ):
                    return
                if self.parent.files is None:
                    return
                async with self.parent.file_lock:
                    async with self.parent.journal.database.transaction() as transaction:
                        uncertain = await transaction.connection.scalar(
                            select(operations.c.id)
                            .where(
                                operations.c.snapshot_json["invocation_id"].as_string()
                                == current.invocation_id,
                                operations.c.status.in_(["running", "unknown"]),
                            )
                            .limit(1)
                        )
                        if uncertain is not None:
                            raise ServiceError(
                                ErrorCode.OPERATION_RESULT_UNKNOWN,
                                "Child file effects need reconciliation.",
                                409,
                            )
                        await settle_files(
                            transaction.connection,
                            task.development_id,
                            task.id,
                            self.parent.files.root,
                            task.execution_epoch,
                        )

            await complete_cleanup(settle())
        return result

    async def restore(self) -> None:
        from zeekagent.adapters.storage.api.development_repository import get_development

        async with self.parent.journal.database.engine.connect() as connection:
            owner = await get_development(connection, self.repository.development_id)
            if owner.session_id != self.parent.run.session_id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The development belongs to another conversation.",
                    409,
                )
        if not self.delegation_enabled:
            for task in await self.repository.list():
                if task.status == "queued":
                    await self.repository.change(
                        task.id,
                        task.revision,
                        status="blocked",
                        result={
                            **task.result,
                            "reason": "task_delegation_disabled",
                            "summary": "The current agent disabled task dispatch. The original "
                            "assignment and progress are retained for authorized continuation.",
                        },
                    )
        await self.coordinator.restore()

    async def completion_status(self) -> dict[str, Any]:
        from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
            stale_assignment,
        )
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
            current_scope,
        )

        pending = await self.coordinator.pending()
        if self.parent.configuration.single_agent and not pending:
            # No module plans or mutable worker contracts exist in this policy. The
            # caller still checks the barrier before any verification or delivery.
            return {"complete": True, "tasks": [], "verification_limit": None}
        scope = await current_scope(self.parent)
        pending_ids = {task.id for task in pending}
        pending.extend(
            task
            for task in await self.repository.list()
            if task.id not in pending_ids and stale_assignment(scope, task) and not task.retired
        )
        status = await self.module_pipeline.completion(refresh=not pending)
        views = [task_view(task) for task in pending]
        for task, view in zip(pending, views, strict=True):
            if stale_assignment(scope, task):
                view["requires_revision"] = True
                view["message"] = (
                    "User guidance superseded this assignment. Settle it, then resume with "
                    "contract_update or retire it; preserve existing files and receipts."
                )
        if status is not None and not status["complete"] and not pending:
            views.append(
                {
                    "task_id": "module-pipeline",
                    "status": "blocked",
                    "revision": status["revision"],
                    "result": status,
                    "allowed_actions": ["get_module_pipeline"],
                }
            )
        limited = None
        if (
            status is not None
            and status.get("review_limit")
            and not any(view.get("requires_revision") for view in views)
        ):
            from zeekagent.adapters.storage.api.verification_policy import (
                VerificationPolicyRepository,
            )

            limited = await VerificationPolicyRepository(
                self.parent.journal.database
            ).limited_module_completion(self.repository.development_id)
        return {
            "complete": not pending and (status is None or status["complete"]),
            "tasks": views,
            **({"verification_limit": limited} if limited is not None else {}),
        }

    async def barrier(self, *, include_verification: bool = True) -> None:
        from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
            require_current_assignment,
        )

        async with self.parent.journal.database.engine.connect() as connection:
            for task in await self.repository.list():
                if not task.retired and task.managed_by != "verification":
                    await require_current_assignment(connection, task)
        await self.coordinator.barrier(include_verification=include_verification)

    async def close(self, *, cancelled: bool = True) -> None:
        await self.delegation.driver.task_scheduler.release(self.parent.run.id, cancelled=cancelled)
