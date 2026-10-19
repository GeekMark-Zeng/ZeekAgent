"""Run one-level generic workers as native, independently checkpointed tool subgraphs."""

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentState
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphInterrupt, GraphRecursionError
from pydantic import BaseModel
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import Diagnostic, Limits
from zeekagent.domain.resources import InputImageBlock
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.subagent_events import SubagentInvocationEventPayload
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.task_reports import DeliveryReport
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.domain.verification import VerificationReport
from zeekagent.integrations.models import model_retry_middleware
from zeekagent.persistence.agent_task_leases import TaskLease, TaskLeaseStore, lease_matches
from zeekagent.persistence.execution_repository import execution_event, get_invocation
from zeekagent.persistence.execution_tables import attempts
from zeekagent.runtime.agent_policy import AgentDispatchGate, AgentPolicy
from zeekagent.runtime.context_compression_middleware import ContextCompressionMiddleware
from zeekagent.runtime.context_tool_middleware import ContextToolMiddleware
from zeekagent.runtime.continuation import restore_tool_owners
from zeekagent.runtime.event_projection import GraphEventProjection
from zeekagent.runtime.failure_diagnostics import execution_failure_diagnostic, finalization_failure
from zeekagent.runtime.file_tools import FileContextMiddleware, FileToolMiddleware
from zeekagent.runtime.graph_budgets import agent_config, budget_boundary, invoke_agent
from zeekagent.runtime.main_graph import system_prompt
from zeekagent.runtime.memory_context import MemoryContextMiddleware
from zeekagent.runtime.model_fallback import open_run_models
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.policy import ModelDispatchGate, SteeringBoundary
from zeekagent.runtime.review_progress import ReviewProgressMiddleware
from zeekagent.runtime.structured_messages import record_structured_messages
from zeekagent.runtime.structured_output import StructuredOutputFormat, StructuredResultSchema
from zeekagent.runtime.summary_runner import SummaryRunner
from zeekagent.runtime.task_failures import (
    TaskFailureBoundary,
    TaskModelFailure,
    settle_failed_task,
)
from zeekagent.runtime.task_images import image_blocks
from zeekagent.runtime.task_results import (
    InvocationOutcome,
    artifact_references,
    final_outcome,
    task_result,
)
from zeekagent.runtime.verification_output import (
    ReportOutputFormat,
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.runtime.workflow_guidance import WorkflowGuidanceMiddleware

if TYPE_CHECKING:
    from zeekagent.runtime.driver import RunDriver


class WorkerState(AgentState[Any]):
    zeek_invocation_id: str


@dataclass(frozen=True)
class AgentAssignment:
    task: str
    context: str = ""
    images: list[InputImageBlock] = field(default_factory=list)


class TaskExecutor:
    task_lease: TaskLease | None = None
    response_schema: type[BaseModel] | dict[str, Any] | None = None
    invocation_prefix = "task:"
    assignment_instruction = "Return a concise supported summary of this assignment."
    task_record: AgentTask | None = None
    previous_invocation_id: str | None = None

    def __init__(
        self,
        driver: "RunDriver",
        parent: FileToolMiddleware,
        scope: ModelCallScope,
    ) -> None:
        self.driver, self.parent, self.scope = driver, parent, scope
        self.configuration = parent.configuration
        self.capacity = asyncio.Semaphore(
            Limits.model_validate(self.configuration.limits).subagents_per_run
        )
        self.projections: list[GraphEventProjection] = []
        self.nested: list[TaskExecutor] = []
        self.child_capacity = self.capacity
        self.tasks: Any = None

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
            from zeekagent.domain.agent_tasks import needs_task_acceptance
            from zeekagent.persistence.agent_task_repository import AgentTaskRepository

            repository = AgentTaskRepository(
                self.parent.journal.database, self.configuration.development_id
            )
            if not any(needs_task_acceptance(task) for task in await repository.list()):
                return
        from zeekagent.runtime.agent_task_tools import AgentTaskTools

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

    async def consume(self, event: dict[str, Any]) -> None:
        for projection in list(self.projections):
            await projection.consume(event)
        for child in tuple(self.nested):
            await child.consume(event)

    async def event(self, invocation: Invocation) -> None:
        async with self.parent.journal.database.transaction() as transaction:
            if self.task_lease is not None and not await lease_matches(
                transaction.connection, self.task_lease
            ):
                return
            await execution_event(
                transaction,
                self.parent.run,
                invocation,
                "subagent.event",
                SubagentInvocationEventPayload(
                    invocation_id=invocation.id,
                    parent_invocation_id=invocation.parent_id,
                    agent_name=invocation.agent_ref,
                    status=invocation.status,
                    summary=invocation.summary,
                    context_url="/api/v1/invocations/" + invocation.id + "/context",
                ).model_dump(mode="json"),
            )

    async def restore(self, observer: ModelObserver) -> None:
        saver = self.driver.connections.saver
        assert saver is not None
        messages: dict[str, AIMessage] = {}
        seen = set()
        async for checkpoint in saver.alist(
            {"configurable": {"thread_id": self.checkpoint_thread_id()}}
        ):
            namespace = checkpoint.config.get("configurable", {}).get("checkpoint_ns", "")
            if namespace in seen:
                continue
            seen.add(namespace)
            values = checkpoint.checkpoint["channel_values"]
            if values.get("zeek_invocation_id") == observer.invocation_id:
                messages.update(
                    {
                        value.id: value
                        for value in values.get("messages", [])
                        if isinstance(value, AIMessage) and value.id is not None
                    }
                )
        await restore_tool_owners(observer, self.parent.run.session_id, messages)

    async def execute_report(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        if self.tasks is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Verification task dispatch is unavailable.", 409
            )
        from zeekagent.runtime.check_task_recovery import existing_verification_task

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
                "acceptance_criteria": [
                    "Return supported findings and actual verification evidence."
                ],
            }
            baseline = arguments.get("baseline_snapshot_id")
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
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The verification task returned no validated report.",
                422,
                details={"invocation_id": result.get("invocation_id")},
            )
        return result

    async def invoke(
        self,
        call: FileMutationCall,
        request: AgentAssignment,
        configuration: RunConfiguration,
        policy: AgentPolicy,
    ) -> dict[str, Any]:
        if self.task_record is not None and self.task_record.command_check is not None:
            from zeekagent.runtime.command_checks import execute_command_check

            return await execute_command_check(self, call, configuration, policy)
        journal, run = self.parent.journal, self.parent.run
        from zeekagent.runtime.agent_task_lease_gate import configuration_lease

        self.task_lease = configuration_lease(configuration)
        if self.task_record is not None:
            assert configuration.task_binding is not None
        assert configuration.execution_definition is not None
        from zeekagent.runtime.task_bindings import execution_parent_id

        parent_id = (
            await execution_parent_id(
                self.parent, configuration.task_binding["parent_invocation_id"]
            )
            if configuration.task_binding
            else self.parent.observer.invocation_id
        )
        invocation = await journal.begin_invocation(
            run.id,
            run.generation,
            self.invocation_prefix + call.logical_key,
            kind="subagent",
            agent_ref=configuration.agent_ref,
            model_ref=configuration.model_ref,
            parent_id=parent_id,
            task_id=self.task_record.id if self.task_record else None,
            title=self.task_record.contract.title if self.task_record else None,
        )
        interrupted = False
        if invocation.status == "failed":
            async with journal.database.engine.connect() as connection:
                error = await connection.scalar(
                    select(attempts.c.snapshot_json["error"])
                    .where(attempts.c.invocation_id == invocation.id, attempts.c.kind == "graph")
                    .order_by(attempts.c.ordinal.desc())
                    .limit(1)
                )
            interrupted = isinstance(error, dict) and error.get("code") == "worker_interrupted"
        if self.task_record is None and (
            invocation.status == "succeeded" or (invocation.status == "failed" and not interrupted)
        ):
            return await self.invocation_result(invocation)
        if invocation.status != "running":
            invocation = await journal.reopen_invocation(invocation.id, run.id, run.generation)
        await self.event(invocation)
        attempt = await journal.begin_attempt(
            invocation.id,
            new_id("subgraph"),
            kind="graph",
            parent_attempt_id=call.attempt_id or None,
        )
        observer = ModelObserver(
            journal,
            invocation.id,
            parent_attempt_id=attempt.id,
            model_profiles={
                binding.model_ref: binding.profile
                for binding in [configuration.model_binding, *configuration.fallback_bindings]
                if binding is not None
            },
        )
        observer.checkpoint_sources = list(self.parent.observer.checkpoint_sources)
        projection = GraphEventProjection(observer)
        self.projections.append(projection)
        status: InvocationOutcome = "failed"
        summary = None
        structured_result = None
        report_failure = None
        suspended = False
        tools: FileToolMiddleware | None = None
        output_schema = (
            StructuredResultSchema(self.response_schema)
            if self.response_schema is not None
            else None
        )
        try:
            await self.prepare_invocation(invocation)
            await self.restore(observer)

            async def authorize(binding: Any) -> None:
                await self.authorize_parent()
                await self.driver.policy.authorize(binding)
                await policy.current_limit()

            async with open_run_models(
                self.driver.factory_builder(authorize), configuration, [observer]
            ) as (
                model,
                fallbacks,
            ):
                model.metadata = {**(model.metadata or {}), "zeek_invocation_id": invocation.id}
                tools = FileToolMiddleware(
                    run,
                    configuration,
                    self.parent.settings,
                    observer,
                    projection,
                    self.parent.processes,
                    self.driver.credentials,
                    self.driver.web_transport,
                    self.tool_connections(),
                )
                tools.file_lock = self.parent.file_lock
                assert configuration.model_binding is not None
                await tools.prepare()
                tasks = None
                if (
                    configuration.workflow_parent
                    and configuration.execution_definition.delegation.enabled
                ):
                    tasks = self.driver.task_scheduler.entries.get(run.id)
                    if tasks is None:
                        coordinator = TaskExecutor(self.driver, tools, self.scope)
                        coordinator.capacity = self.child_capacity
                        await coordinator.register()
                        tasks = coordinator.tasks
                    if tasks is not None:
                        from zeekagent.runtime.workflow_task_tools import register_workflow_tasks

                        register_workflow_tasks(tools, tasks)
                if self.task_record is not None:
                    from zeekagent.runtime.agent_task_tools import register_task_blocker

                    register_task_blocker(tools)
                    if configuration.delegated_write_paths and hasattr(self, "owner"):
                        from zeekagent.runtime.module_pipeline_tools import register_module_tools

                        register_module_tools(tools, self.owner.module_pipeline, child=True)
                middleware: list[Any] = [
                    TaskFailureBoundary(),
                    *fallbacks,
                    model_retry_middleware(),
                    self.scope,
                    AgentDispatchGate(policy),
                    tools
                    if configuration.model_binding.profile.tool_calling
                    else FileContextMiddleware(tools),
                    *(
                        [
                            ContextToolMiddleware(
                                ArtifactService(self.driver.runs.database, self.parent.settings),
                                run,
                                observer,
                                configuration.context_epoch,
                                ContextSettings.model_validate(
                                    configuration.context
                                ).tool_preview_chars,
                                configuration=configuration,
                            )
                        ]
                    ),
                ]
                if configuration.workflow_parent and tasks is not None:
                    from zeekagent.runtime.workflow_task_gate import WorkflowTaskGate

                    middleware.append(WorkflowTaskGate(tasks, invocation.id))
                if configuration.workflow_parent:
                    from zeekagent.runtime.intent import IntentStage
                    from zeekagent.runtime.task_constraint_intent import ScopeResolutionMiddleware

                    middleware.insert(
                        0,
                        ScopeResolutionMiddleware(
                            IntentStage(
                                self.driver,
                                run,
                                configuration,
                                observer,
                                self.scope,
                                self.driver.factory_builder(authorize),
                            )
                        ),
                    )
                if self.task_record is not None:
                    from zeekagent.persistence.agent_task_repository import AgentTaskRepository
                    from zeekagent.runtime.agent_task_lease_gate import TaskLeaseGate
                    from zeekagent.runtime.task_mailbox import TaskMailboxMiddleware

                    middleware.extend(
                        [
                            TaskLeaseGate(journal.database, configuration),
                            TaskMailboxMiddleware(
                                AgentTaskRepository(
                                    journal.database, self.task_record.development_id
                                ),
                                self.task_record.id,
                            ),
                        ]
                    )
                    from langgraph.types import interrupt

                    from zeekagent.runtime.implementation_progress import (
                        ImplementationProgressMiddleware,
                    )

                    async def report_stalled(notice: str) -> str | None:
                        reply = interrupt({"kind": "agent_task_blocked", "message": notice})
                        return str(reply.get("message", "")) if isinstance(reply, dict) else None

                    middleware.append(
                        ImplementationProgressMiddleware(
                            RunInputService(journal.database),
                            run,
                            report_blocker=report_stalled,
                        )
                    )
                if self.driver.memories is not None:
                    middleware.append(
                        MemoryContextMiddleware(
                            self.driver.memories,
                            run.id,
                            configuration,
                            self.parent.settings.max_request_bytes,
                            run.generation,
                            retrieval_query=request.task + "\n" + request.context,
                        )
                    )
                if (
                    configuration.task_binding is not None
                    and configuration.task_binding["purpose"] == "verification"
                ):
                    middleware.append(
                        ReviewProgressMiddleware(
                            journal.database,
                            invocation.id,
                            previous_invocation_id=self.previous_invocation_id,
                            report_name=output_schema.name if output_schema is not None else None,
                            task_id=self.task_record.id if self.task_record is not None else None,
                            run_id=run.id,
                        )
                    )
                if self.response_schema is not None:
                    middleware.append(
                        VerificationOutputFormat()
                        if (self.response_schema is VerificationReport)
                        else ReportOutputFormat(
                            DeliveryReport,
                            immutable_fields=(
                                "status",
                                "summary",
                                "criteria",
                                "process_ids",
                                "findings",
                                "risks",
                            ),
                        )
                        if self.response_schema is DeliveryReport
                        else StructuredOutputFormat(self.response_schema)
                    )
                middleware.append(
                    ContextCompressionMiddleware(
                        ArtifactService(self.driver.runs.database, self.parent.settings),
                        run,
                        configuration,
                        observer,
                        SummaryRunner(self.driver, run, configuration, observer, self.scope),
                    )
                )
                if configuration.inline_workflow_guidance or configuration.tracks_workflow_guidance:
                    middleware.append(
                        WorkflowGuidanceMiddleware(
                            ArtifactService(self.driver.runs.database, self.parent.settings),
                            run,
                            configuration,
                            observer,
                            apply_pending=configuration.inline_workflow_guidance,
                        )
                    )
                if self.response_schema is VerificationReport:
                    from zeekagent.runtime.review_read_context import ReviewReadContext

                    # Run after native context replacement so references cannot outlive
                    # their complete anchor in a compressed checkpoint.
                    middleware.append(ReviewReadContext())
                middleware.append(
                    ModelDispatchGate(
                        self.driver.runs,
                        run.id,
                        run.generation,
                        self.driver.capacity,
                        inline_guidance=configuration.inline_workflow_guidance,
                        workflow_guidance=configuration.tracks_workflow_guidance,
                    )
                )
                checkpointer: BaseCheckpointSaver[Any] | None = (
                    self.driver.connections.saver if self.task_record is not None else None
                )
                if self.task_lease is not None:
                    from zeekagent.persistence.checkpoint_saver import ManagedSqliteSaver
                    from zeekagent.persistence.task_checkpoint_saver import TaskLeaseCheckpointer

                    if not isinstance(checkpointer, ManagedSqliteSaver):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "Background task recovery requires the transactional managed saver.",
                            503,
                        )
                    checkpointer = TaskLeaseCheckpointer(checkpointer, self.task_lease)
                graph = create_agent(
                    model,
                    tools=[],
                    middleware=middleware,
                    state_schema=WorkerState,
                    response_format=AutoStrategy(output_schema.schema)
                    if output_schema is not None
                    else None,
                    name="worker",
                    checkpointer=checkpointer,
                    system_prompt=system_prompt()
                    + "\n\n"
                    + configuration.execution_definition.system_prompt
                    + "\n"
                    + (
                        "\nFrozen task identity (data):\n"
                        + canonical_json(
                            {
                                "title": self.task_record.contract.title,
                                "purpose": self.task_record.contract.purpose,
                            }
                        )
                        if self.task_record
                        else ""
                    )
                    + self.assignment_instruction
                    + " "
                    "Do not assume access to the parent conversation.",
                )
                content = request.task + (
                    "\n\nNecessary context supplied by the parent:\n" + request.context
                    if request.context
                    else ""
                )
                images = await image_blocks(
                    self.parent.web.artifacts,
                    run,
                    request.images,
                    configuration,
                    max_bytes=self.parent.settings.max_request_bytes - len(content.encode("utf-8")),
                )
                child_input: Any = {
                    "messages": [
                        HumanMessage(
                            content=[{"type": "text", "text": content}, *images]
                            if images
                            else content
                        )
                    ],
                    "zeek_invocation_id": invocation.id,
                }
                if configuration.workflow_parent and observer.checkpoint_sources:
                    identifier = "workflow-input:" + invocation.id
                    child_input["messages"][0].id = identifier
                    observer.checkpoint_message_ids.add(identifier)
                if self.task_record is None:
                    response = await invoke_agent(graph, child_input)
                else:
                    from langgraph.types import Command

                    config: Any = agent_config(
                        {"configurable": {"thread_id": self.checkpoint_thread_id()}}
                    )
                    saved = await graph.aget_state(config)
                    rebased = False
                    if (
                        saved.next
                        and self.previous_invocation_id is not None
                        and (
                            self.previous_invocation_id != invocation.id
                            or self.task_record.result.get("constraint_suspended")
                        )
                    ):
                        if self.task_record.result.get("constraint_suspended"):
                            from zeekagent.runtime.task_checkpoint_handoff import (
                                discard_pending_dispatch,
                            )

                            await discard_pending_dispatch(
                                graph,
                                config,
                                saved,
                                invocation.id,
                                database=journal.database,
                                source_invocation_id=self.previous_invocation_id,
                            )
                            rebased = True
                        else:
                            raise ServiceError(
                                ErrorCode.DEPENDENCY_CONFLICT,
                                "Task checkpoint tools belong to an earlier execution line. "
                                "Main must take over settled files; "
                                "those tools cannot be replayed.",
                                409,
                            )
                    if self.task_record.execution_epoch > 1:
                        if rebased:
                            child_input["messages"] = [
                                HumanMessage(
                                    content="Continue the SAME assigned task after "
                                    "a safe execution handoff. "
                                    "The prior history is retained, but file observations and any "
                                    "unexecuted tools are stale. Read the current baseline before "
                                    "editing; do not replay the old dispatch. Coordinator reply:\n"
                                    + self.task_record.message
                                )
                            ]
                        elif saved.tasks and any(task.interrupts for task in saved.tasks):
                            child_input = Command(resume={"message": self.task_record.message})
                        elif saved.next:
                            child_input = None
                        else:
                            child_input["messages"] = [
                                HumanMessage(
                                    content="Continue this same assignment. Coordinator reply:\n"
                                    + self.task_record.message
                                )
                            ]
                    with budget_boundary("agent", config["recursion_limit"]):
                        async with await graph.astream_events(
                            child_input, config, version="v3"
                        ) as stream:
                            async for event in stream:
                                await projection.consume(dict(event))
                            response = await stream.output()
                    checkpoint = await graph.aget_state(config)
                    from zeekagent.persistence.agent_task_mailbox import AgentTaskMailbox
                    from zeekagent.persistence.agent_task_repository import AgentTaskRepository

                    await AgentTaskMailbox(
                        AgentTaskRepository(journal.database, self.task_record.development_id)
                    ).confirm(
                        self.task_record.id,
                        checkpoint.values.get("task_message_cursor", 0),
                        publish_event=True,
                    )
                    pending_interrupts = tuple(
                        item for task in checkpoint.tasks for item in task.interrupts
                    )
                    if pending_interrupts:
                        raise GraphInterrupt(pending_interrupts)
                if response.get("__interrupt__"):
                    raise GraphInterrupt(tuple(response["__interrupt__"]))
                await self.parent.processes.wait_invocation(invocation.id)
                await projection.settle_completed()
                summary = next(
                    (
                        message.text
                        for message in reversed(response["messages"])
                        if isinstance(message, AIMessage) and not message.tool_calls
                    ),
                    "",
                )
                if output_schema is not None:
                    if response.get("structured_response") is None:
                        raise TaskModelFailure(
                            Diagnostic(
                                code="agent_report_missing",
                                severity="error",
                                message="The execution ended without a validated "
                                + output_schema.name
                                + ". Completed work is retained. Inspect pending tool-call "
                                "errors and resume the same task; an absent report does not "
                                "mean the report was too long or the implementation failed.",
                                details={
                                    "failure_stage": "completion",
                                    "report_name": output_schema.name,
                                },
                            )
                        )
                    structured_result = output_schema.validate(response["structured_response"])
                    summary = str(structured_result.get("summary", summary or ""))
                    await record_structured_messages(observer, run, response, output_schema.name)
                status = "succeeded"
        except (VerificationReportFailure, TaskModelFailure) as error:
            error.invocation_id = invocation.id
            report_failure = error.diagnostic
            summary = error.diagnostic.message
            await settle_failed_task(self.parent, invocation.id)
        except GraphRecursionError as error:
            report_failure = execution_failure_diagnostic(error)
            summary = report_failure.message
            await settle_failed_task(self.parent, invocation.id)
        except GraphInterrupt as error:
            suspended = True
            status = (
                "waiting_approval"
                if any(
                    isinstance(item.value, dict) and item.value.get("kind") == "approval"
                    for item in error.args[0]
                )
                else "waiting_input"
            )
            raise
        except (asyncio.CancelledError, SteeringBoundary):
            status = "cancelled"
            raise
        finally:
            from zeekagent.runtime.cleanup import complete_cleanup

            async def finalize() -> Invocation:
                nonlocal report_failure, summary, structured_result
                if self.task_lease is not None and not await TaskLeaseStore(
                    journal.database, self.task_lease.owner
                ).valid(self.task_lease.task_id, self.task_lease.token, live=False):
                    await journal.finish_attempt(attempt.id, "cancelled")
                    async with journal.database.engine.connect() as connection:
                        return await get_invocation(connection, invocation.id)
                final_status = final_outcome(
                    status,
                    owner_cancelling=(await self.driver.runs.get(run.id)).status == "cancelling",
                )
                try:
                    await projection.finalize(cancelled=final_status != "succeeded")
                except Exception as error:
                    primary = TaskModelFailure(report_failure) if report_failure else None
                    report_failure = execution_failure_diagnostic(
                        finalization_failure(primary, error)
                    )
                    if final_status != "cancelled":
                        final_status = "failed"
                    summary = report_failure.message
                    structured_result = None
                finally:
                    try:
                        await journal.finish_attempt(
                            attempt.id,
                            "succeeded"
                            if final_status == "succeeded"
                            else "cancelled"
                            if suspended or final_status == "cancelled"
                            else "failed",
                            error=report_failure,
                        )
                    finally:
                        artifacts = await artifact_references(
                            journal.database, run.session_id, invocation.id
                        )
                        completed = await journal.finish_invocation(
                            invocation.id,
                            final_status,
                            summary,
                            artifact_ids=artifacts,
                            structured_result=structured_result,
                            task_lease=self.task_lease,
                        )
                        await self.event(completed)
                return completed

            try:
                invocation = await complete_cleanup(finalize())
            finally:
                if tools is not None and tools.read_view is not None:
                    tools.read_view.close()
        return await self.invocation_result(invocation)

    async def invocation_result(self, invocation: Invocation) -> dict[str, Any]:
        result = task_result(invocation, self.parent.run.session_id)
        if invocation.status == "failed":
            async with self.parent.journal.database.engine.connect() as connection:
                diagnostic = await connection.scalar(
                    select(attempts.c.snapshot_json["error"])
                    .where(attempts.c.invocation_id == invocation.id, attempts.c.kind == "graph")
                    .order_by(attempts.c.ordinal.desc())
                    .limit(1)
                )
            if isinstance(diagnostic, dict):
                result["error"] = Diagnostic.model_validate(diagnostic).model_dump(mode="json")
        return result

    async def authorize_parent(self) -> None:
        await self.parent.authorize("start_agent_task", {})

    def checkpoint_thread_id(self) -> str:
        return (
            "agent-task:" + self.task_record.id
            if self.task_record is not None
            else self.parent.run.thread_id
        )

    async def prepare_invocation(self, invocation: Invocation) -> None:
        """Dynamic task adapters activate their write lease before any model dispatch."""

    def tool_connections(self) -> Any:
        return None
