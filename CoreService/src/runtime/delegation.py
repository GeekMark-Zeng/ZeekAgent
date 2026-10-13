"""Run one-level specialists as native, independently checkpointed tool subgraphs."""

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import AgentState
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphInterrupt
from pydantic import BaseModel, Field
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.run_inputs import RunInputService
from zeekagent.configuration.agent_mentions import select_specialist
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.developer_reports import DeveloperReport
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import Limits, StrictModel
from zeekagent.domain.resources import InputImageBlock
from zeekagent.domain.runs import RunConfiguration, SubagentBinding
from zeekagent.domain.serialization import new_id
from zeekagent.domain.subagent_events import SubagentInvocationEventPayload
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot
from zeekagent.domain.verification import VerificationReport
from zeekagent.integrations.models import model_retry_middleware
from zeekagent.persistence.agent_task_leases import TaskLease, TaskLeaseStore, lease_matches
from zeekagent.persistence.execution_repository import execution_event, get_invocation
from zeekagent.persistence.execution_tables import attempts
from zeekagent.runtime.agent_capacity import agent_capacity
from zeekagent.runtime.agent_policy import AgentDispatchGate, AgentPolicy
from zeekagent.runtime.context_compression_middleware import ContextCompressionMiddleware
from zeekagent.runtime.context_partition import ULTRABUILD_WORKING_INPUT_LIMIT
from zeekagent.runtime.context_tool_middleware import ContextToolMiddleware
from zeekagent.runtime.continuation import restore_tool_owners
from zeekagent.runtime.delegation_images import image_blocks
from zeekagent.runtime.delegation_results import (
    InvocationOutcome,
    artifact_references,
    delegate_result,
    final_outcome,
)
from zeekagent.runtime.event_projection import GraphEventProjection
from zeekagent.runtime.file_tools import FileContextMiddleware, FileToolMiddleware
from zeekagent.runtime.main_graph import system_prompt
from zeekagent.runtime.memory_context import MemoryContextMiddleware
from zeekagent.runtime.model_fallback import open_run_models
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.policy import ModelDispatchGate, SteeringBoundary
from zeekagent.runtime.structured_messages import record_structured_messages
from zeekagent.runtime.structured_output import StructuredOutputFormat, StructuredResultSchema
from zeekagent.runtime.summary_runner import SummaryRunner
from zeekagent.runtime.verification_output import (
    ReportOutputFormat,
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.runtime.workflow_guidance import WorkflowGuidanceMiddleware

if TYPE_CHECKING:
    from zeekagent.runtime.driver import RunDriver


class DelegateInput(StrictModel):
    agent: Annotated[str, Field(min_length=1, max_length=512)]
    task: Annotated[str, Field(min_length=1, max_length=32768)]
    context: Annotated[str, Field(max_length=32768)] = ""
    images: Annotated[list[InputImageBlock], Field(max_length=16)] = Field(default_factory=list)


class AsyncDelegateInput(DelegateInput):
    execution_mode: Literal["sync", "async"] = Field(
        default="sync",
        description="Wait when the result is needed immediately; use async when independent "
        "parent work can continue. Both choices use the same durable task identity.",
    )


class SpecialistState(AgentState[Any]):
    zeek_invocation_id: str


@dataclass(frozen=True)
class AgentAssignment:
    task: str
    context: str = ""
    images: list[InputImageBlock] = field(default_factory=list)


class Delegation:
    task_lease: TaskLease | None = None
    response_schema: type[BaseModel] | dict[str, Any] | None = None
    invocation_prefix = "delegate:"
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
        self.nested: list[Delegation] = []
        self.child_capacity = self.capacity
        self.tasks: Any = None

    def register(self) -> None:
        if (
            self.configuration.parent_agent_binding is not None
            and not self.configuration.workflow_parent
        ):
            return
        if (
            self.configuration.collaboration_mode in {"ultrabuild", "deepbuild"}
            and self.configuration.policy_mode == "build"
            and self.configuration.parent_agent_binding is None
        ):
            from zeekagent.runtime.agent_task_tools import AgentTaskTools

            self.tasks = AgentTaskTools(self)
            self.tasks.register()
        if not self.configuration.subagent_bindings:
            return
        if any(
            limit.allowed_tools is not None and "delegate_task" not in limit.allowed_tools
            for limit in self.parent.frozen.limits("frozen")
        ):
            return
        available = "; ".join(
            item.agent.source.qualified_name + ": " + item.agent.definition.description
            for item in self.configuration.subagent_bindings
        )
        self.parent.external["delegate_task"] = self.execute
        self.parent.tools.append(
            StructuredTool.from_function(
                coroutine=self.parent.executor("delegate_task"),
                name="delegate_task",
                description="Delegate a bounded task to a specialist with independent context. "
                "Supply only necessary context. In UltraBuild and DeepBuild, this tool is "
                "read-only. UltraBuild development assignments use "
                "start_agent_task with an explicit file ownership contract instead. "
                "When execution_mode is available, choose sync for an immediately needed result "
                "or async when independent work can continue. Specialists cannot "
                "delegate again and inherit all parent restrictions. Available: " + available,
                args_schema=AsyncDelegateInput
                if (self.configuration.collaboration_mode == "ultrabuild")
                else (DelegateInput),
            )
        )

    def select(self, reference: str) -> SubagentBinding:
        return select_specialist(self.configuration.subagent_bindings, reference)

    def child_configuration(self, selected: SubagentBinding, paths: list[str]) -> RunConfiguration:
        permissions = ToolPermissionSnapshot.model_validate(self.configuration.tool_permissions)
        if permissions.parent is not None:
            permissions.ancestors.append(permissions.parent)
        permissions.parent = permissions.agent
        if permissions.parent is not None:
            permissions.parent = permissions.parent.model_copy(
                update={"plan_write_exception": False}
            )
        permissions.agent = AgentToolLimit(
            permission=selected.agent.definition.permission,
            allowed_tools=selected.agent.definition.tools,
        )
        return self.configuration.model_copy(
            update={
                "agent_binding": selected.agent,
                "parent_agent_binding": self.configuration.agent_binding,
                "ancestor_agent_bindings": [
                    *self.configuration.ancestor_agent_bindings,
                    *(
                        [self.configuration.parent_agent_binding]
                        if self.configuration.parent_agent_binding is not None
                        else []
                    ),
                ],
                "workflow_parent": False,
                "model_ref": selected.model.model_ref,
                "model_binding": selected.model,
                "fallback_bindings": selected.fallbacks,
                "subagent_bindings": [],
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

    async def execute(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = (
            AsyncDelegateInput.model_validate(arguments)
            if (self.configuration.collaboration_mode == "ultrabuild")
            else DelegateInput.model_validate(arguments)
        )
        selected = self.select(request.agent)
        if selected.agent.definition.name == "developer":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Use an admitted UltraBuild task for development writes. "
                "Direct specialist delegation is read-only.",
                403,
            )
        if (
            isinstance(request, AsyncDelegateInput)
            and self.tasks is not None
            and self.parent.files is not None
        ):
            from zeekagent.runtime.specialist_tasks import execute_specialist_task

            await self.parent.authorize("delegate_task", arguments)
            return await execute_specialist_task(self, call, request)
        configuration = self.child_configuration(selected, [])
        if self.configuration.collaboration_mode != "none" and self.parent.files is not None:
            from zeekagent.runtime.task_file_policy import helper_baseline

            assert self.configuration.development_id is not None
            async with self.parent.file_lock:
                baseline = await helper_baseline(self.parent)
            configuration = configuration.model_copy(update={"baseline_snapshot_id": baseline})
        policy = AgentPolicy(self.parent.journal.database, self.parent.settings, configuration)
        async with agent_capacity(self.capacity):
            await self.parent.authorize("delegate_task", arguments)
            await policy.current_limit()
            return await self.invoke(call, request, configuration, policy)

    async def execute_report(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        reporter = Delegation(self.driver, self.parent, self.scope)
        reporter.capacity, reporter.projections = self.capacity, self.projections
        reporter.tasks = self.tasks
        reporter.response_schema = VerificationReport
        reporter.assignment_instruction = (
            "Return the final VerificationReport using the required structured output schema, "
            "not Markdown or a prose report. Preserve every observed finding and limitation. "
            "Cite actual process IDs and unique, relative workspace paths."
        )
        result = await reporter.execute(call, arguments)
        if result.get("structured_result") is None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The verifier returned no schema-validated report.",
                422,
                details={"invocation_id": result.get("invocation_id")},
            )
        return result

    async def invoke(
        self,
        call: FileMutationCall,
        request: DelegateInput | AgentAssignment,
        configuration: RunConfiguration,
        policy: AgentPolicy,
    ) -> dict[str, Any]:
        journal, run = self.parent.journal, self.parent.run
        from zeekagent.runtime.agent_task_lease_gate import configuration_lease

        self.task_lease = configuration_lease(configuration)
        assert configuration.agent_binding is not None
        invocation = await journal.begin_invocation(
            run.id,
            run.generation,
            self.invocation_prefix + call.logical_key,
            kind="subagent",
            agent_ref=configuration.agent_ref,
            model_ref=configuration.model_ref,
            parent_id=self.parent.observer.invocation_id,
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
            return delegate_result(invocation, run.session_id)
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
                if self.task_record is not None:
                    from zeekagent.runtime.agent_task_tools import register_task_blocker

                    register_task_blocker(tools)
                if configuration.workflow_parent and configuration.subagent_bindings:
                    child_delegation = Delegation(self.driver, tools, self.scope)
                    child_delegation.capacity = self.child_capacity
                    child_delegation.register()
                    self.nested.append(child_delegation)
                middleware: list[Any] = [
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
                            )
                        ]
                    ),
                ]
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

                    from zeekagent.runtime.build_progress import BuildProgressMiddleware

                    async def report_stalled(notice: str) -> str | None:
                        reply = interrupt({"kind": "agent_task_blocked", "message": notice})
                        return str(reply.get("message", "")) if isinstance(reply, dict) else None

                    middleware.append(
                        BuildProgressMiddleware(
                            RunInputService(journal.database), run, report_blocker=report_stalled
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
                if self.response_schema is not None:
                    middleware.append(
                        VerificationOutputFormat()
                        if (self.response_schema is VerificationReport)
                        else ReportOutputFormat(
                            DeveloperReport,
                            immutable_fields=(
                                "status",
                                "summary",
                                "criteria",
                                "process_ids",
                                "findings",
                                "risks",
                            ),
                        )
                        if self.response_schema is DeveloperReport
                        else StructuredOutputFormat(self.response_schema)
                    )
                middleware.append(
                    ContextCompressionMiddleware(
                        ArtifactService(self.driver.runs.database, self.parent.settings),
                        run,
                        configuration,
                        observer,
                        SummaryRunner(self.driver, run, configuration, observer, self.scope),
                        working_input_limit=ULTRABUILD_WORKING_INPUT_LIMIT
                        if configuration.collaboration_mode == "ultrabuild"
                        else None,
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
                    state_schema=SpecialistState,
                    response_format=AutoStrategy(output_schema.schema)
                    if output_schema is not None
                    else None,
                    name="specialist",
                    checkpointer=checkpointer,
                    system_prompt=system_prompt(self.prompt_mode(configuration))
                    + "\n\n"
                    + configuration.agent_binding.definition.system_prompt
                    + "\n"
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
                    response = await graph.ainvoke(child_input)
                else:
                    from langgraph.types import Command

                    config: Any = {"configurable": {"thread_id": self.checkpoint_thread_id()}}
                    saved = await graph.aget_state(config)
                    rebased = False
                    if (
                        saved.next
                        and self.previous_invocation_id is not None
                        and self.previous_invocation_id != invocation.id
                    ):
                        if self.task_record.result.get(
                            "resumed_after_primary_execution"
                        ) or self.task_record.result.get("handoff_suspended"):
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
                    if "structured_response" not in response:
                        raise ServiceError(
                            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                            "The verifier returned no structured report.",
                            422,
                        )
                    structured_result = output_schema.validate(response["structured_response"])
                    summary = str(structured_result.get("summary", summary or ""))
                    await record_structured_messages(observer, run, response, output_schema.name)
                status = "succeeded"
        except VerificationReportFailure as error:
            error.invocation_id = invocation.id
            report_failure = error.diagnostic
            raise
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
        return delegate_result(invocation, run.session_id)

    async def authorize_parent(self) -> None:
        await self.parent.authorize(
            "start_agent_task" if self.task_record is not None else "delegate_task", {}
        )

    def checkpoint_thread_id(self) -> str:
        return (
            "agent-task:" + self.task_record.id
            if self.task_record is not None
            else self.parent.run.thread_id
        )

    async def prepare_invocation(self, invocation: Invocation) -> None:
        """Dynamic task adapters activate their write lease before any model dispatch."""

    def prompt_mode(self, configuration: RunConfiguration) -> str:
        return self.configuration.policy_mode

    def tool_connections(self) -> Any:
        return None
