"""Bind the durable task scheduler to existing specialist graphs and controlled file tools."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from langchain_core.tools import StructuredTool
from langgraph.errors import GraphInterrupt
from langgraph.types import interrupt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.process_records import require_idle_processes
from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract
from zeekagent.domain.developer_reports import DeveloperReport
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import Limits, StrictModel
from zeekagent.domain.verification import VerificationReport
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.file_ownership import (
    accept_main_files,
    activate_files,
    claim_files,
    records,
    settle_files,
)
from zeekagent.persistence.operation_tables import operations
from zeekagent.runtime.agent_policy import AgentPolicy
from zeekagent.runtime.agent_task_coordinator import AgentTaskCoordinator
from zeekagent.runtime.cleanup import complete_cleanup
from zeekagent.runtime.delegation import AgentAssignment, Delegation
from zeekagent.runtime.file_tools import FileToolMiddleware
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.task_file_policy import task_baseline


class TaskListInput(StrictModel):
    task_ids: list[str] = Field(default_factory=list, max_length=64)


class TaskWaitInput(StrictModel):
    after_cursor: int = Field(default=0, ge=0)
    timeout_seconds: float = Field(default=30, ge=0, le=30)


class TaskReplyInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)
    action: Literal["accept", "resume", "takeover"]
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
    action: Literal["accept", "takeover"]
    message: str = Field(default="", max_length=32768)


class TaskBlockedInput(StrictModel):
    message: Annotated[str, Field(min_length=1, max_length=8192)]


class TaskMessageInput(StrictModel):
    task_id: str
    expected_revision: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=32768)
    kind: Literal["context", "clarification", "guidance"] = "context"


def task_view(task: AgentTask, *, details: bool = False) -> dict[str, Any]:
    return {
        "task_id": task.id,
        "status": task.status,
        "revision": task.revision,
        "task": task.contract.task if details else task.contract.task[:256],
        "agent": task.contract.agent,
        "writable_paths": task.contract.writable_paths,
        "depends_on": task.contract.depends_on,
        "invocation_id": task.invocation_id,
        **(
            {"result": task.result, "acceptance_criteria": task.contract.acceptance_criteria}
            if details
            else {
                "summary": str(task.result.get("summary", ""))[:512],
                "has_result": bool(task.result),
            }
        ),
    }


def register_task_blocker(tools: FileToolMiddleware) -> None:
    async def blocked(call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskBlockedInput.model_validate(arguments)
        response = interrupt({"kind": "agent_task_blocked", "message": request.message})
        return {"coordinator_reply": response}

    tools.external["report_agent_blocked"] = blocked
    tools.tools.append(
        StructuredTool.from_function(
            coroutine=tools.executor("report_agent_blocked"),
            name="report_agent_blocked",
            description="Checkpoint this task and ask its coordinator for a missing fact. "
            "Other tasks continue; resume keeps this task's identity and history.",
            args_schema=TaskBlockedInput,
        )
    )


class TaskDelegation(Delegation):
    def __init__(self, owner: "AgentTaskTools", task: AgentTask) -> None:
        super().__init__(owner.delegation.driver, owner.parent, owner.child_scope)
        self.owner, self.task_record = owner, task
        self.invocation_prefix = "agent-task:" + str(self.parent.run.generation) + ":"
        self.previous_invocation_id = task.invocation_id
        if task.contract.result_format == "verification":
            self.response_schema = VerificationReport
            self.assignment_instruction = (
                "Return the final VerificationReport using the required structured output schema, "
                "not Markdown. Preserve observed findings, evidence and limitations."
            )
        elif owner.delegation.select(task.contract.agent).agent.definition.name == "developer":
            self.response_schema = DeveloperReport
            self.assignment_instruction = (
                "Return a concise DeveloperReport through the required schema. Account for "
                "every supplied criterion ID exactly once, with evidence and remaining risks. "
                "Use ready only when every criterion is supported; missing prerequisites are "
                "blocked. Cite actual process IDs, never invented executions. Ready means "
                "delivered for coordinator review, not accepted or globally verified."
            )

    async def prepare_invocation(self, invocation: Invocation) -> None:
        assert self.task_record is not None
        parent = self.parent
        assert parent.files is not None
        root = parent.files.root
        async with parent.file_lock:

            async def activate(connection: AsyncConnection, task: AgentTask) -> None:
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


class AgentTaskTools:
    def __init__(self, delegation: Delegation) -> None:
        self.delegation, self.parent = delegation, delegation.parent
        configuration = delegation.configuration
        self.child_scope = ModelCallScope()
        assert configuration.development_id is not None
        self.repository = AgentTaskRepository(
            self.parent.journal.database, configuration.development_id
        )
        self.coordinator = AgentTaskCoordinator(
            self.repository,
            self.execute,
            run_id=self.parent.run.id,
            generation=self.parent.run.generation,
            capacity=Limits.model_validate(configuration.limits).subagents_per_run,
            admit=self.admit,
            accept_main=self.accept_main,
            on_changed=(self.changed),
            settle_result=(self.settle_result),
        )
        self.coordinator.capacity = delegation.capacity
        self.coordinator.scheduling_enabled = configuration.collaboration_mode == "ultrabuild"
        from zeekagent.runtime.agent_task_recovery import reconcile_task

        async def recover(task: AgentTask) -> AgentTask:
            return await reconcile_task(self, task)

        self.coordinator.recover = recover
        delegation.driver.task_scheduler.attach(self)

    async def changed(self, identifier: str) -> None:
        from zeekagent.persistence.execution_repository import get_invocation

        await self.delegation.driver.task_scheduler.notify(self.parent.run.id)
        task = await self.repository.get(identifier)
        if task.invocation_id is not None:
            async with self.parent.journal.database.engine.connect() as connection:
                invocation = await get_invocation(connection, task.invocation_id)
            await self.delegation.event(invocation)

    async def settle_result(self, connection: AsyncConnection, task: AgentTask) -> None:
        from zeekagent.persistence.agent_task_leases import fenced_worker_error, lease_matches
        from zeekagent.persistence.agent_task_mailbox import AgentTaskMailbox

        lease = self.coordinator.held_leases.get(task.id)
        if lease is None or not await lease_matches(connection, lease):
            raise fenced_worker_error()
        await AgentTaskMailbox(self.repository).requeue_if_pending(connection, task)

    def register(self) -> None:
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
                self.start,
                "Start an independent bounded task and immediately return its durable handle. "
                "Declare acceptance criteria, non-goals, dependencies and exact writable files. "
                f"At most {capacity} child tasks run concurrently in this run, shared with "
                "read-only specialists; excess tasks queue. Dispatch useful independent tasks "
                "together before waiting. Add depends_on only when an accepted output is needed, "
                "not merely because tasks share an interface. Keep tiny or coupled work local.",
            ),
            (
                "get_agent_tasks",
                TaskListInput,
                self.get,
                "List compact durable task status without copying child histories. "
                "Supply task_ids to read complete contracts and delivery evidence before "
                "accepting results; omit task_ids for a bounded summary of each task.",
            ),
            (
                "wait_agent_tasks",
                TaskWaitInput,
                self.wait,
                "Wait for actionable task events after a durable cursor. In service-managed "
                "runs, timeout_seconds=0 reads current events; a positive value opts into "
                "durable waiting until an event or new user input, without model polling. "
                "Handle a completed or blocked child while unrelated children continue.",
            ),
            (
                "reply_agent_task",
                TaskReplyInput if self.coordinator.scheduling_enabled else TaskReviewInput,
                self.reply,
                (
                    "Accept a successful task or resume its original owner with focused feedback. "
                    if self.coordinator.scheduling_enabled
                    else "Review and accept main-owned work, or take over settled historical work. "
                )
                + "Takeover gives a settled task's files to main; no other child can own them.",
            ),
            (
                "cancel_agent_task",
                TaskCancelInput,
                self.cancel,
                "Cancel a task and settle its tools. Historical file ownership remains.",
            ),
        ]
        specifications.append(
            (
                "send_agent_task_message",
                TaskMessageInput,
                self.send_message,
                "Deliver a durable focused message to a queued, running or blocked task. "
                "The original worker reads it at a safe boundary; file scope does not change.",
            )
        )
        for name, schema, handler, description in specifications:
            if name == "start_agent_task" and not self.coordinator.scheduling_enabled:
                continue
            if any(
                limit.allowed_tools is not None and name not in limit.allowed_tools
                for limit in self.parent.frozen.limits("frozen")
            ):
                continue
            self.parent.external[name] = handler
            self.parent.tools.append(
                StructuredTool.from_function(
                    coroutine=self.parent.executor(name),
                    name=name,
                    description=description,
                    args_schema=schema,
                )
            )

    async def admit(self, connection: AsyncConnection, task: AgentTask) -> None:
        assert self.parent.files is not None
        await claim_files(
            connection,
            task.development_id,
            task.id,
            self.parent.files.root,
            task.contract.writable_paths,
        )

    async def accept_main(self, connection: AsyncConnection, task: AgentTask) -> None:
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
    ) -> dict[str, Any]:
        if not self.coordinator.scheduling_enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This mode reviews existing tasks; it cannot start developer tasks.",
                403,
            )
        request = AgentTaskContract.model_validate(arguments)
        existing = await self.repository.find(call.logical_key, request, self.parent.run.id)
        if existing is not None:
            return task_view(existing)
        selected = self.delegation.select(request.agent)
        if request.writable_paths and request.result_format == "verification":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Writable assignments require a developer delivery report, not a verifier report.",
                422,
            )
        if request.writable_paths and selected.agent.definition.name != "developer":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Only the generic developer role can own writable task files. "
                "Other specialists must return read-only findings.",
                403,
            )
        if self.parent.files is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Open a workspace before starting a development task.",
                409,
            )
        async with self.parent.file_lock:
            baseline = baseline_snapshot_id or await task_baseline(self.parent)
            task = await self.coordinator.start(
                call.logical_key, request, baseline, managed_by=managed_by
            )
        return task_view(task)

    async def get(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskListInput.model_validate(arguments)
        tasks = (
            [await self.repository.get(identifier) for identifier in request.task_ids]
            if request.task_ids
            else await self.repository.list()
        )
        return {"tasks": [task_view(task, details=bool(request.task_ids)) for task in tasks]}

    async def send_message(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        from zeekagent.persistence.agent_task_mailbox import AgentTaskMailbox

        request = TaskMessageInput.model_validate(arguments)
        message = await AgentTaskMailbox(self.repository).send(
            request.task_id,
            call.logical_key,
            request.content,
            kind=request.kind,
            expected_revision=request.expected_revision,
            expected_generation=self.parent.run.generation,
        )
        return message.model_dump(mode="json")

    async def wait(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskWaitInput.model_validate(arguments)
        if request.timeout_seconds > 0:
            events = await self.repository.events(request.after_cursor, actionable=True)
            pending = await self.coordinator.pending()
            if not events["events"] and any(
                task.status in {"running", "queued", "cancelling"} for task in pending
            ):
                interrupt(
                    {
                        "kind": "agent_tasks_wait",
                        "after_cursor": request.after_cursor,
                        "task_ids": [task.id for task in pending],
                    }
                )
            return await self.repository.events(request.after_cursor, actionable=True)
        return await self.coordinator.wait(request.after_cursor, request.timeout_seconds)

    async def reply(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskReplyInput.model_validate(arguments)
        if request.action == "resume" and not self.coordinator.scheduling_enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "DeepBuild cannot restart a delegated developer; main owns implementation.",
                403,
            )
        if request.writable_paths and request.action != "resume":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Additional file paths are only valid when resuming the original task.",
            )
        if request.action == "takeover":
            async with self.parent.file_lock, self.coordinator.lock:
                current = await self.repository.get(request.task_id)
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
                assert self.parent.files is not None
                root = self.parent.files.root
                worker = self.coordinator.workers.get(current.id)
                if worker is not None and not worker.done():
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Wait until the original task runner has settled.",
                        409,
                    )

                async def takeover(connection: AsyncConnection, task: AgentTask) -> None:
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
                )
        elif request.action == "accept":
            async with self.parent.file_lock:
                task = await self.coordinator.reply(
                    request.task_id, request.expected_revision, request.action, request.message
                )
        elif request.writable_paths:
            async with self.parent.file_lock:
                current = await self.repository.get(request.task_id)
                selected = self.delegation.select(current.contract.agent)
                if selected.agent.definition.name != "developer":
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Only developer tasks can receive additional writable files.",
                        403,
                    )
                baseline = await task_baseline(self.parent)
                task = await self.coordinator.reply(
                    request.task_id,
                    request.expected_revision,
                    request.action,
                    request.message,
                    writable_paths=request.writable_paths,
                    baseline_snapshot_id=baseline,
                )
        else:
            task = await self.coordinator.reply(
                request.task_id, request.expected_revision, request.action, request.message
            )
        return task_view(task)

    async def cancel(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskCancelInput.model_validate(arguments)
        return task_view(await self.coordinator.cancel(request.task_id, request.expected_revision))

    async def execute(self, task: AgentTask) -> dict[str, Any]:
        dependency_context = ""
        if task.contract.depends_on:
            from zeekagent.runtime.task_dependencies import accepted_dependency_context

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
                baseline = await task_baseline(self.parent, sorted(accepted))
                current = await self.repository.get(task.id)
                task = await self.repository.change(
                    current.id, current.revision, baseline_snapshot_id=baseline
                )
            dependency_context = accepted_dependency_context(
                [tasks[identifier] for identifier in task.contract.depends_on]
            )
        child = TaskDelegation(self, task)
        selected = self.delegation.select(task.contract.agent)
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
        assignment = AgentAssignment(
            task=task.contract.task,
            images=task.contract.images,
            context=task.contract.context
            + "\nAcceptance criteria:\n"
            + "\n".join(
                f"criterion-{index}: {criterion}"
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
            if child.response_schema is DeveloperReport and result.get("status") == "succeeded":
                from zeekagent.runtime.developer_delivery import validate_delivery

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
                result = await validate_delivery(self.parent.journal.database, current, result)
        except GraphInterrupt as error:
            values = [item.value for item in error.args[0]]
            result = {
                "status": "blocked",
                "summary": "Task needs coordination.",
                "questions": values,
            }
        finally:

            async def settle() -> None:
                current = await self.repository.get(task.id)
                if current.invocation_id is None:
                    return
                assert self.parent.files is not None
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
        if "delivery" in result and self.parent.files is not None:
            async with self.parent.journal.database.engine.connect() as connection:
                owned = await records(connection, task.development_id, self.parent.files.root)
            result["delivery"]["file_versions"] = [
                {"path": item["path"], "digest": item["settled_digest"]}
                for item in owned
                if item["task_id"] == task.id and item["epoch"] == task.execution_epoch
            ]
        return result

    async def restore(self) -> None:
        from zeekagent.persistence.development_repository import get_development

        async with self.parent.journal.database.engine.connect() as connection:
            owner = await get_development(connection, self.repository.development_id)
            if owner.session_id != self.parent.run.session_id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The development belongs to another conversation.",
                    409,
                )
        await self.coordinator.restore()

    async def completion_status(self) -> dict[str, Any]:
        pending = await self.coordinator.pending()
        return {"complete": not pending, "tasks": [task_view(task) for task in pending]}

    async def barrier(self) -> None:
        await self.coordinator.barrier()

    async def close(self, *, cancelled: bool = True) -> None:
        await self.delegation.driver.task_scheduler.release(self.parent.run.id, cancelled=cancelled)
