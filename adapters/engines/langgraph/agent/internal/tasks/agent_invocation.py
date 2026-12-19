"""Shared observed invocation lifecycle for complete Agents and leaf task executors."""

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

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_failures import (
    TaskFailureBoundary,
    settle_failed_task,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_images import (
    image_blocks,
    task_input_text,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
    FileContextMiddleware,
    FileToolMiddleware,
)
from zeekagent.adapters.engines.langgraph.agent_execution import system_prompt
from zeekagent.adapters.engines.langgraph.context.api.context_compression_middleware import (
    ContextCompressionMiddleware,
)
from zeekagent.adapters.engines.langgraph.context.api.context_tool_middleware import (
    ContextToolMiddleware,
)
from zeekagent.adapters.engines.langgraph.context.api.memory_context import MemoryContextMiddleware
from zeekagent.adapters.engines.langgraph.context.api.summary_runner import SummaryRunner
from zeekagent.adapters.engines.langgraph.continuation import restore_tool_owners
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import (
    AgentDispatchGate,
    AgentPolicy,
)
from zeekagent.adapters.engines.langgraph.execution.api.event_projection import GraphEventProjection
from zeekagent.adapters.engines.langgraph.execution.api.failure_diagnostics import (
    execution_failure_diagnostic,
    finalization_failure,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.graph_budgets import (
    agent_config,
    budget_boundary,
    invoke_agent,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_fallback import open_run_models
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.model_scope import ModelCallScope
from zeekagent.adapters.engines.langgraph.execution.api.policy import (
    ModelDispatchGate,
    SteeringBoundary,
)
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.adapters.engines.langgraph.execution.api.structured_messages import (
    record_structured_messages,
)
from zeekagent.adapters.engines.langgraph.execution.api.structured_output import (
    StructuredOutputFormat,
    StructuredResultSchema,
)
from zeekagent.adapters.engines.langgraph.execution.api.task_errors import TaskModelFailure
from zeekagent.adapters.engines.langgraph.graph_stream import stream_graph
from zeekagent.adapters.engines.langgraph.verification.goal_criterion_references import (
    retained_requirements,
)
from zeekagent.adapters.engines.langgraph.verification.review_progress import (
    ReviewProgressMiddleware,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    ReportOutputFormat,
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_guidance import (
    WorkflowGuidanceMiddleware,
)
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import (
    InvocationOutcome,
    artifact_references,
    final_outcome,
    task_result,
)
from zeekagent.adapters.models.api.models import model_retry_middleware
from zeekagent.adapters.storage.api.agent_task_leases import (
    TaskLease,
    TaskLeaseStore,
    lease_matches,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.execution_tables import attempts
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.adapters.storage.api.run_context import RunContextQueries
from zeekagent.domain.agent_reports import AnalysisReport
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import Diagnostic, Limits
from zeekagent.domain.resources import InputImageBlock
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.subagent_events import SubagentInvocationEventPayload
from zeekagent.domain.task_reports import DeliveryReport
from zeekagent.domain.verification import VerificationReport
from zeekagent.memory.api.read import MemoryReadView

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


class WorkerState(AgentState[Any]):
    zeek_invocation_id: str


@dataclass(frozen=True)
class AgentAssignment:
    task: str
    context: str = ""
    images: list[InputImageBlock] = field(default_factory=list)


class ObservedAgentInvocation:
    leaf_graph = True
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
        self.nested: list[ObservedAgentInvocation] = []
        self.child_capacity = self.capacity
        self.tasks: Any = None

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
        from zeekagent.adapters.engines.langgraph.continuation import (
            invocation_messages,
        )

        saver = self.driver.connections.saver
        assert saver is not None
        messages = await invocation_messages(
            saver, self.checkpoint_thread_id(), observer.invocation_id
        )
        await restore_tool_owners(
            observer,
            self.parent.run.session_id,
            messages,
            strict=self.parent.configuration.harness is not None,
        )

    async def invoke(
        self,
        call: FileMutationCall,
        request: AgentAssignment,
        configuration: RunConfiguration,
        policy: AgentPolicy,
    ) -> dict[str, Any]:
        if self.task_record is not None and self.task_record.command_check is not None:
            from ..delivery.command_checks import (
                execute_command_check,
            )

            return await execute_command_check(self, call, configuration, policy)
        journal, run = self.parent.journal, self.parent.run
        from zeekagent.adapters.engines.langgraph.execution.api.agent_task_lease_gate import (
            configuration_lease,
        )

        self.task_lease = configuration_lease(configuration)
        if self.task_record is not None:
            assert configuration.task_binding is not None
        assert configuration.execution_definition is not None
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import (
            execution_parent_id,
        )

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
                from zeekagent.adapters.engines.langgraph.execution.api.policy import (
                    managed_model_source,
                )

                if (
                    run.execution_limit
                    and run.execution_limit.allowed_model_routes is not None
                    and managed_model_source.get() != (run.session_id, run.id)
                ):
                    await self.driver.policy.authorize_run_source(binding, run.session_id, run.id)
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
                await self.prepare_tools(tools)
                if self.task_record is not None:
                    from .agent_task_tools import (
                        register_task_blocker,
                    )

                    register_task_blocker(tools)
                    if (
                        configuration.delegated_write_paths
                        and self.task_record.contract.owner_key is not None
                        and hasattr(self, "owner")
                    ):
                        from .module_pipeline_tools import (
                            register_module_tools,
                        )

                        register_module_tools(tools, self.owner.module_pipeline, child=True)
                middleware: list[Any] = [
                    TaskFailureBoundary(),
                    self.scope,
                    model_retry_middleware(
                        on_retry=observer.retry, on_retry_async=observer.record_retry
                    ),
                    *fallbacks,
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
                                read_context_settings(configuration.context).tool_preview_chars,
                                configuration=configuration,
                            )
                        ]
                    ),
                ]
                if self.task_record is not None:
                    from zeekagent.adapters.storage.api.agent_task_repository import (
                        AgentTaskRepository,
                    )

                    from ....execution.api.agent_task_lease_gate import (
                        TaskLeaseGate,
                    )
                    from .task_mailbox import (
                        TaskMailboxMiddleware,
                    )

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

                    from ..planning.implementation_progress import (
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
                if self.driver.memories is not None and not (
                    configuration.harness and configuration.harness.sim
                ):
                    middleware.append(
                        MemoryContextMiddleware(
                            MemoryReadView(self.driver.memories.relevant),
                            run.id,
                            configuration,
                            self.parent.settings.max_request_bytes,
                            run.generation,
                            retrieval_query=request.task + "\n" + request.context,
                            history=RunContextQueries(journal.database),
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
                    from zeekagent.adapters.engines.langgraph.verification.evidence_index import (
                        EvidenceIndex,
                    )

                    from ....verification.verification_delta import (
                        parse_review_context,
                    )

                    criteria = await retained_requirements(
                        self.task_record, self.parent.web.artifacts
                    )
                    evidence = None
                    review = {}
                    if configuration.harness and configuration.harness.enables(
                        "automatic_evidence_binding"
                    ):
                        if self.task_record and self.task_record.managed_by == "verification":
                            review = parse_review_context(self.task_record.contract.context)
                        evidence = EvidenceIndex.from_metadata(review.get("issued_evidence"))
                    receipts = ReportReceiptQueries(journal.database, run.id)
                    middleware.append(
                        VerificationOutputFormat(
                            evidence_index=evidence,
                            review_context=review,
                            evidence_owner=invocation.id,
                            receipt_lookup=receipts.known_ids,
                            command_inputs=receipts.command_inputs,
                            require_items=bool(criteria.requirements)
                            or (
                                self.task_record is not None
                                and self.task_record.verification_strategy == "goal"
                            ),
                            required_criteria=criteria.requirements,
                            required_coverage=criteria.coverage,
                            execution_minimums=criteria.execution_minimums,
                            coverage_labels=criteria.coverage_labels,
                            assigned_criteria=criteria.assigned,
                            compact_criteria=bool(criteria.requirements),
                            compact_sim=bool(
                                configuration.harness and configuration.harness.compact_sim
                            ),
                            managed_review_handoff=self.task_record is not None
                            and self.task_record.managed_by == "verification",
                        )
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
                        else ReportOutputFormat(AnalysisReport, immutable_fields=("summary",))
                        if self.response_schema is AnalysisReport
                        else StructuredOutputFormat(self.response_schema)
                    )
                middleware.append(
                    ContextCompressionMiddleware(
                        ArtifactService(self.driver.runs.database, self.parent.settings),
                        run,
                        configuration,
                        observer,
                        SummaryRunner(
                            self.driver.summary_environment(),
                            run,
                            configuration,
                            observer,
                            self.scope,
                        ),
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
                    from ....context.api.review_read_context import (
                        ReviewReadContext,
                    )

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
                    from zeekagent.adapters.storage.api.checkpoint_saver import ManagedSqliteSaver
                    from zeekagent.adapters.storage.api.task_checkpoint_saver import (
                        TaskLeaseCheckpointer,
                    )

                    if not isinstance(checkpointer, ManagedSqliteSaver):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "Background task recovery requires the transactional managed saver.",
                            503,
                        )
                    checkpointer = TaskLeaseCheckpointer(checkpointer, self.task_lease)
                graph = (
                    create_agent(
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
                    if self.leaf_graph
                    else None
                )
                content = task_input_text(
                    request.task,
                    request.context,
                    str((configuration.task_binding or {}).get("role_brief", "")),
                )
                images = await image_blocks(
                    self.parent.web.artifacts,
                    run,
                    request.images,
                    configuration,
                    max_bytes=self.parent.settings.max_request_bytes - len(content.encode("utf-8")),
                    input_artifact_ids=self.task_record.contract.input_artifact_ids
                    if self.task_record
                    else (),
                    invocation_id=invocation.id,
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
                response: Any
                if self.task_record is None:
                    response = await self.execute_component(
                        graph, child_input, model, middleware, tools, output_schema
                    )
                else:
                    assert graph is not None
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
                            from .task_checkpoint_handoff import (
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
                        response = await stream_graph(
                            graph, child_input, config, consume=projection.consume
                        )
                    checkpoint = await graph.aget_state(config)
                    from zeekagent.adapters.storage.api.agent_task_mailbox import AgentTaskMailbox
                    from zeekagent.adapters.storage.api.agent_task_repository import (
                        AgentTaskRepository,
                    )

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
            from zeekagent.ports.api.cleanup import complete_cleanup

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

    async def prepare_tools(self, tools: FileToolMiddleware) -> None:
        """Hosts may attach the shared task coordinator before model construction."""

    async def execute_component(
        self,
        graph: Any,
        inputs: dict[str, Any],
        model: Any,
        middleware: list[Any],
        tools: FileToolMiddleware,
        output_schema: StructuredResultSchema | None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = await invoke_agent(graph, inputs)
        return result
