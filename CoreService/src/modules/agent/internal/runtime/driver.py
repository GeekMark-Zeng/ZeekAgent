"""Drive native graphs independently of the initiating HTTP request."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal

import httpx
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.stream.run_stream import AsyncGraphRunStream
from langgraph.types import Command, Overwrite, StateSnapshot
from langsmith import tracing_context

from zeekagent.config import AppSettings
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.runs import CheckpointRef, PhaseSummary, Run, RunConfiguration
from zeekagent.domain.serialization import new_id
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.internal.application.run_continuations import RunContinuationService
from zeekagent.modules.agent.internal.application.workflow_versions import WorkflowVersionService
from zeekagent.modules.agent.internal.runtime.agent_execution import prepare_agent_execution
from zeekagent.modules.agent.internal.runtime.agent_runtime import AdmittedAgentRun, ZeekRuntime
from zeekagent.modules.agent.internal.runtime.continuation import restore_observer
from zeekagent.modules.agent.internal.runtime.development_baseline import prepare_main_baseline
from zeekagent.modules.agent.internal.runtime.file_tools import (
    FileContextMiddleware,
    FileToolMiddleware,
)
from zeekagent.modules.agent.internal.runtime.intent import IntentStage
from zeekagent.modules.agent.internal.runtime.intent_preparation import preparing_intent
from zeekagent.modules.agent.internal.runtime.memory_tools import MemoryTools
from zeekagent.modules.agent.internal.runtime.repair import RepairRunner
from zeekagent.modules.agent.internal.runtime.requested_tasks import (
    RequestedTasks,
    requested_task_set,
)
from zeekagent.modules.agent.internal.runtime.run_control_poll import RunControlPoll
from zeekagent.modules.agent.internal.runtime.startup_timings import StartupTimings
from zeekagent.modules.agent.internal.runtime.task_executor import TaskExecutor
from zeekagent.modules.agent.internal.runtime.verification_baseline import steered_baseline
from zeekagent.modules.agent.internal.runtime.verification_stage import VerificationStage
from zeekagent.modules.agent.internal.runtime.zeek_agent import create_zeek_agent
from zeekagent.modules.capabilities.models.api.models import (
    ModelFactory,
    model_retry_middleware,
    transient_model_error,
)
from zeekagent.modules.context.api.context import ContextAssembler
from zeekagent.modules.context.api.context_compression_middleware import (
    ContextCompressionMiddleware,
)
from zeekagent.modules.context.api.context_tool_middleware import ContextToolMiddleware
from zeekagent.modules.context.api.history_preflight import HistoryPreflight
from zeekagent.modules.context.api.memory_context import MemoryContextMiddleware
from zeekagent.modules.context.api.summary_environment import SummaryEnvironment
from zeekagent.modules.context.api.summary_runner import SummaryRunner
from zeekagent.modules.context.api.task_history_context import TaskHistoryContext
from zeekagent.modules.contracts.api.context_limits import is_context_overflow
from zeekagent.modules.contracts.api.threads import joined_thread
from zeekagent.modules.execution.api.agent_policy import AgentDispatchGate, AgentPolicy
from zeekagent.modules.execution.api.credentials import CredentialService
from zeekagent.modules.execution.api.event_projection import GraphEventProjection
from zeekagent.modules.execution.api.failure_diagnostics import (
    execution_failure_diagnostic,
    finalization_failure,
)
from zeekagent.modules.execution.api.graph_budgets import GraphStepBudgetExceeded, agent_config
from zeekagent.modules.execution.api.mcp_connections import McpConnectionService
from zeekagent.modules.execution.api.mcp_content import McpResultLoader
from zeekagent.modules.execution.api.mcp_elicitation import publish_questions
from zeekagent.modules.execution.api.model_fallback import open_run_models
from zeekagent.modules.execution.api.model_observer import ModelObserver
from zeekagent.modules.execution.api.model_scope import ModelCallScope
from zeekagent.modules.execution.api.policy import (
    ModelDispatchGate,
    ModelTargetPolicy,
    SteeringBoundary,
    managed_model_source,
)
from zeekagent.modules.execution.api.processes import ProcessService
from zeekagent.modules.execution.api.run_inputs import RunInputService
from zeekagent.modules.execution.api.workflow_questions import (
    publish_questions as publish_workflow_questions,
)
from zeekagent.modules.memory.api.memories import MemoryService
from zeekagent.modules.memory.api.read import MemoryReadView
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.connections import Connections
from zeekagent.modules.storage.api.continuation_queue import consume_continuation, read_continuation
from zeekagent.modules.storage.api.execution import ExecutionJournal
from zeekagent.modules.storage.api.run_context import RunContextQueries

StopReason = Literal["cancelled", "shutdown", "user_finished"]


@dataclass
class ExecutionControl:
    scope: ModelCallScope
    stream: AsyncGraphRunStream | None = None
    reason: StopReason | None = None
    failure: ServiceError | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def stop(self, reason: StopReason) -> None:
        async with self.lock:
            self.reason = self.reason or reason
            await self.scope.cancel()
            if self.stream is not None:
                await self.stream.abort()


class RunDriver:
    def __init__(
        self,
        runs: RunService,
        connections: Connections,
        settings: AppSettings,
        credentials: CredentialService,
        *,
        factory_builder: Callable[[Callable[..., Awaitable[None]]], ModelFactory] | None = None,
        capacity: asyncio.Semaphore | None = None,
        memories: MemoryService | None = None,
        processes: ProcessService | None = None,
        web_transport: httpx.AsyncBaseTransport | None = None,
        mcp_connections: McpConnectionService | None = None,
        workflow_versions: WorkflowVersionService | None = None,
    ) -> None:
        self.runs = runs
        self.connections = connections
        self.settings = settings
        self.credentials = credentials
        self.web_transport = web_transport
        self.mcp_connections = mcp_connections
        self.workflow_versions = workflow_versions
        self.journal = ExecutionJournal(runs.database)
        self.inputs = RunInputService(runs.database)
        self.policy = ModelTargetPolicy(runs.database, settings)
        self.factory_builder = factory_builder or (
            lambda authorize: ModelFactory(credentials, authorize, data_dir=settings.data_dir)
        )
        self.capacity = (
            capacity
            if capacity is not None
            else asyncio.Semaphore(settings.limits.concurrent_model_requests)
        )
        self.controls: dict[str, ExecutionControl] = {}
        self.control_poll = RunControlPoll(runs)
        self.memories = memories
        self.processes = processes or ProcessService(
            runs.database, ArtifactService(runs.database, settings), settings.processes
        )
        self.stopping = False
        from zeekagent.modules.agent.internal.runtime.agent_task_scheduler import AgentTaskScheduler

        self.task_scheduler = AgentTaskScheduler(self)

    def summary_environment(self) -> SummaryEnvironment:
        return SummaryEnvironment(
            journal=self.journal,
            authorize_model=self.policy.authorize,
            factory_builder=self.factory_builder,
            agent_policy=lambda configuration: AgentPolicy(
                self.runs.database, self.settings, configuration
            ),
            runs=self.runs,
            capacity=self.capacity,
        )

    async def _monitor(
        self, run: Run, configuration: RunConfiguration, control: ExecutionControl
    ) -> None:
        await self.runs.account_active_time(run.id, run.generation)
        anchor = monotonic()
        while True:
            state = await self.control_poll.wait(run.id)
            if control.reason is not None:
                return
            if state is None or state.generation != run.generation:
                await control.stop("shutdown")
                return
            if state.status == "cancelling":
                self.processes.request_stop_run(run.id)
                await control.stop("cancelled")
                return
            if state.status != "running":
                self.processes.request_stop_run(run.id)
                await control.stop("shutdown")
                return
            if state.has_pending_input and configuration.workflow is None:
                from zeekagent.modules.execution.api.user_decisions import latest_completion

                current = await self.runs.get(run.id)
                if (
                    current.generation != run.generation
                    or current.status != "running"
                    or not current.pending_input_ids
                ):
                    continue
                if await latest_completion(self.runs.database, current, pending=True):
                    self.processes.request_stop_run(run.id)
                    await control.stop("user_finished")
                    return
                control.scope.steer_generation()
            if monotonic() - anchor >= 5:
                await self.runs.account_active_time(run.id, run.generation)
                anchor = monotonic()

    async def _confirm(
        self, graph: CompiledStateGraph[Any, Any, Any, Any], run: Run
    ) -> StateSnapshot | None:
        state = await graph.aget_state({"configurable": {"thread_id": run.thread_id}})
        config = state.config.get("configurable", {})
        checkpoint_id = config.get("checkpoint_id")
        step = (state.metadata or {}).get("step")
        if checkpoint_id is None or not isinstance(step, int) or step < 0:
            return None
        if (
            run.origin_run_id is not None
            and run.checkpoint_ref is None
            and state.values.get("run_id") != run.id
        ):
            return None
        if (
            state.values.get("run_id") != run.id
            or state.values.get("config_digest") != run.config_digest
            or state.values.get("generation") != run.generation
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Checkpoint identity requires reconciliation.", 409
            )
        await self.runs.confirm_checkpoint(
            run.id,
            run.generation,
            CheckpointRef(
                thread_id=run.thread_id,
                checkpoint_ns=config.get("checkpoint_ns", ""),
                checkpoint_id=checkpoint_id,
                graph_version=run.graph_version,
                config_digest=run.config_digest,
            ),
            step,
        )
        return state

    async def _iteration(
        self, run: Run, configuration: RunConfiguration
    ) -> (
        StopReason
        | Literal["guided", "waiting_input", "waiting_approval", "awaiting_children"]
        | None
    ):
        startup = StartupTimings(run)
        assert configuration.model_binding is not None
        resume = await read_continuation(self.runs.database, run)
        if resume is not None and resume.get("terminal_recovery_boundary"):
            from zeekagent.modules.agent.internal.application.terminal_continuation import (
                check_recovery_files,
            )

            try:
                await check_recovery_files(self.runs, run, resume["terminal_recovery_boundary"])
            except ServiceError as inspection_error:
                inspection_error.details["recovery_required"] = True
                raise
        invocation = (
            await self.journal.reopen_invocation(resume["invocation_id"], run.id, run.generation)
            if resume is not None
            else await self.journal.begin_invocation(
                run.id,
                run.generation,
                new_id("main"),
                agent_ref=configuration.agent_ref,
                model_ref=configuration.model_ref,
            )
        )
        attempt = await self.journal.begin_attempt(invocation.id, new_id("graph"), kind="graph")
        observer = ModelObserver(
            self.journal,
            invocation.id,
            parent_attempt_id=attempt.id,
            model_profiles={
                binding.model_ref: binding.profile
                for binding in [configuration.model_binding, *configuration.fallback_bindings]
                if binding is not None
            },
            first_request=lambda: Diagnostic(
                code="startup_preparation",
                severity="info",
                message="Observed invocation preparation before the first execution model input.",
                details=startup.request_ready(),
            ),
        )
        from zeekagent.modules.agent.internal.runtime.replay import (
            configure_replay_observer,
            replay_start,
        )

        await configure_replay_observer(self.runs.database, configuration, observer)
        projection = GraphEventProjection(observer)
        control = ExecutionControl(ModelCallScope())
        self.controls[run.id] = control
        monitor: asyncio.Task[None] | None = None
        graph: CompiledStateGraph[Any, Any, Any, Any] | None = None
        error: BaseException | None = None
        guided = False
        awaiting_children = False
        native_user_waiting = False
        runtime: ZeekRuntime | None = None
        admitted: AdmittedAgentRun | None = None
        waiting: Literal["waiting_input", "waiting_approval"] | None = None
        delegation: TaskExecutor | None = None
        delegations: list[TaskExecutor] = []

        agent_policy = AgentPolicy(self.runs.database, self.settings, configuration)

        async def authorize(binding: Any) -> None:
            current = await self.runs.get(run.id)
            if current.status != "running" or current.generation != run.generation:
                raise ServiceError(
                    ErrorCode.RUN_GENERATION_CONFLICT, "Model dispatch is no longer current.", 409
                )
            await self.policy.authorize(binding)
            await agent_policy.current_limit()

        try:
            if self.stopping:
                raise asyncio.CancelledError("The service stopped before graph preparation.")
            monitor = asyncio.create_task(self._monitor(run, configuration, control))
            assert self.connections.saver is not None and self.connections.store is not None
            assignment = await requested_task_set(self.runs.database, run, configuration)
            forced = None
            pipeline_enabled = PipelineSettings.model_validate(configuration.pipeline).enabled
            intent_stage = (
                IntentStage(
                    self,
                    run,
                    configuration,
                    observer,
                    control.scope,
                    self.factory_builder(authorize),
                    startup,
                )
                if (pipeline_enabled or configuration.task_scope_required)
                else None
            )
            verification_stage = None
            with tracing_context(enabled=False):
                async with (
                    preparing_intent(intent_stage, enabled=resume is None),
                    AsyncExitStack() as resources,
                ):
                    file_tools = (
                        FileToolMiddleware(
                            run,
                            configuration,
                            self.settings,
                            observer,
                            projection,
                            self.processes,
                            self.credentials,
                            self.web_transport,
                            self.mcp_connections,
                        )
                        if configuration.tool_permissions is not None
                        else None
                    )
                    fresh_workspace = (
                        resume is None
                        and run.generation == 1
                        and configuration.replay_preview_id is None
                        and configuration.task_binding is None
                    )

                    async def prepare_workspace() -> None:
                        if file_tools is None:
                            return
                        with startup.step("file_capabilities"):
                            await file_tools.prepare()
                        if (
                            fresh_workspace
                            and configuration.model_binding
                            and configuration.model_binding.profile.tool_calling
                        ):
                            await resources.enter_async_context(
                                file_tools.execution_preflight.preparing(file_tools)
                            )
                        with startup.step("workspace_snapshot"):
                            file_tools.initial_snapshot = await file_tools.capture_boundary(
                                fresh=True
                            )

                    # Both preparations finish before the execution graph receives project input.
                    workspace_job = (
                        asyncio.create_task(prepare_workspace(), name="prepare_native_workspace")
                        if file_tools is not None and fresh_workspace
                        else None
                    )
                    try:
                        model, fallback_middleware = await resources.enter_async_context(
                            startup.opening(
                                "primary_model_open",
                                open_run_models(
                                    self.factory_builder(authorize), configuration, [observer]
                                ),
                            )
                        )
                        if workspace_job is None:
                            await prepare_workspace()
                        else:
                            await workspace_job
                    finally:
                        if workspace_job is not None:
                            if not workspace_job.done():
                                workspace_job.cancel()
                            await asyncio.gather(workspace_job, return_exceptions=True)
                    model.metadata = {**(model.metadata or {}), "zeek_invocation_id": invocation.id}
                    file_middleware: list[Any] = []
                    if file_tools is not None:
                        if self.memories is not None:
                            MemoryTools(self.memories, file_tools).register()
                        with startup.step("development_baseline"):
                            await prepare_main_baseline(file_tools)
                        delegation = TaskExecutor(self, file_tools, control.scope)
                        delegations.append(delegation)
                        with startup.step("coordination_restore"):
                            await delegation.register()
                            if delegation.tasks is not None:
                                await delegation.tasks.restore()
                        from zeekagent.modules.agent.internal.runtime.workflow_tools import (
                            WorkflowTools,
                        )

                        workflows = WorkflowTools(self, file_tools, control.scope)
                        workflows.capacity = delegation.capacity
                        with startup.step("workflow_registration"):
                            await workflows.register()
                        delegations.append(workflows)
                        if assignment is not None:
                            forced = RequestedTasks(delegation, assignment)
                        if configuration.model_binding.profile.tool_calling:
                            file_middleware.append(file_tools)
                        else:
                            file_middleware.append(FileContextMiddleware(file_tools))
                    assembler = ContextAssembler(
                        self.runs.database,
                        image_loader=ArtifactService(self.runs.database, self.settings).image_input,
                        tool_loader=McpResultLoader(
                            ArtifactService(self.runs.database, self.settings)
                        ),
                        max_projection_bytes=self.settings.max_request_bytes,
                        artifacts=ArtifactService(self.runs.database, self.settings),
                        compress_history=HistoryPreflight(
                            ArtifactService(self.runs.database, self.settings),
                            run,
                            configuration,
                            SummaryRunner(
                                self.summary_environment(),
                                run,
                                configuration,
                                observer,
                                control.scope,
                            ),
                            self.settings.max_request_bytes,
                        ),
                    )
                    middleware = [
                        control.scope,
                        model_retry_middleware(
                            on_retry=observer.retry, on_retry_async=observer.record_retry
                        ),
                        *fallback_middleware,
                        AgentDispatchGate(agent_policy),
                        *file_middleware,
                        *(
                            [
                                ContextToolMiddleware(
                                    ArtifactService(self.runs.database, self.settings),
                                    run,
                                    observer,
                                    configuration.context_epoch,
                                    read_context_settings(configuration.context).tool_preview_chars,
                                    configuration=configuration,
                                )
                            ]
                        ),
                        *(
                            [
                                MemoryContextMiddleware(
                                    MemoryReadView(self.memories.relevant),
                                    run.id,
                                    configuration,
                                    self.settings.max_request_bytes,
                                    run.generation,
                                    history=RunContextQueries(self.runs.database),
                                )
                            ]
                            if self.memories is not None
                            else []
                        ),
                    ]
                    middleware.append(
                        TaskHistoryContext(
                            ArtifactService(self.runs.database, self.settings),
                            run,
                            configuration,
                            observer,
                        )
                    )
                    middleware.append(
                        ContextCompressionMiddleware(
                            ArtifactService(self.runs.database, self.settings),
                            run,
                            configuration,
                            observer,
                            SummaryRunner(
                                self.summary_environment(),
                                run,
                                configuration,
                                observer,
                                control.scope,
                            ),
                        )
                    )
                    if configuration.tracks_workflow_guidance:
                        from zeekagent.modules.agent.internal.runtime.workflow_guidance import (
                            WorkflowGuidanceMiddleware,
                        )

                        middleware.append(
                            WorkflowGuidanceMiddleware(
                                ArtifactService(self.runs.database, self.settings),
                                run,
                                configuration,
                                observer,
                                apply_pending=False,
                            )
                        )
                    middleware.append(
                        ModelDispatchGate(
                            self.runs,
                            run.id,
                            run.generation,
                            self.capacity,
                            workflow_guidance=configuration.tracks_workflow_guidance,
                        )
                    )
                    if pipeline_enabled and delegation:
                        from .primary_collection import PrimaryEvidenceCollector
                        from .verification_execution import (
                            VerificationExecutionRunner,
                        )

                        verification_stage = VerificationStage(
                            delegation,
                            PipelineSettings.model_validate(configuration.pipeline).verification,
                            RepairRunner(delegation.parent, model, middleware, delegation.tasks),
                            VerificationExecutionRunner(delegation.parent, model, middleware),
                            PrimaryEvidenceCollector(delegation.parent, model, middleware),
                        )
                    with startup.step("execution_graph_preparation"):
                        execution = await joined_thread(
                            prepare_agent_execution,
                            model,
                            run,
                            configuration,
                            self.journal,
                            observer,
                            assembler,
                            middleware,
                            forced=forced,
                            intent_stage=intent_stage,
                            verification_stage=verification_stage,
                            task_coordinator=delegation.tasks if delegation is not None else None,
                            startup=startup,
                        )
                    runtime = ZeekRuntime()
                    admitted = await runtime.admit(execution)
                    with startup.step("agent_graph_compilation"):
                        graph = await joined_thread(
                            create_zeek_agent,
                            definition=configuration.agent_binding,
                            runtime=runtime,
                            checkpointer=self.connections.saver,
                            store=self.connections.store,
                        )
                    graph_input: Any = {
                        "run_id": run.id,
                        "invocation_id": invocation.id,
                        "generation": run.generation,
                        "config_digest": run.config_digest,
                        "messages": [],
                        "source_ids": [],
                        "context_diagnostics": [],
                        "delegated_results": Overwrite([]),
                        "verification_performed": False,
                        "verification_baseline": await steered_baseline(graph, run)
                        if resume is None and verification_stage is not None
                        else None,
                        "execution_finished": False,
                    }
                    graph_config: Any = {"configurable": {"thread_id": run.thread_id}}
                    if resume is not None:
                        graph_config = await restore_observer(
                            graph, run, configuration, observer, assembler, resume
                        )
                        graph_input = (
                            Command(resume=resume["resume_values"])
                            if resume.get("resume_values")
                            else None
                        )
                    elif configuration.replay_preview_id is not None and run.generation == 1:
                        graph_input, graph_config = await replay_start(
                            self, run, configuration, observer, assembler, graph
                        )
                    graph_config = agent_config(graph_config)
                    execution.initial.update(graph_input if isinstance(graph_input, dict) else {})
                    if isinstance(graph_input, dict):
                        graph_input = admitted.input
                    async with await graph.astream_events(
                        graph_input,
                        graph_config,
                        version="v3",
                        context=admitted.context,
                    ) as stream:
                        control.stream = stream
                        try:
                            async for event in stream:
                                await projection.consume(dict(event))
                                for active_delegation in delegations:
                                    await active_delegation.consume(dict(event))
                            if control.reason is None:
                                await stream.output()
                                state = await graph.aget_state(graph_config)
                                awaiting_children = (bool(state.interrupts)) and all(
                                    isinstance(item.value, dict)
                                    and item.value.get("kind") == "agent_tasks_wait"
                                    for item in state.interrupts
                                )
                                native_user_waiting = (
                                    bool(state.interrupts) and not awaiting_children
                                )
                                if not awaiting_children and not native_user_waiting:
                                    await self.processes.wait_run(run.id)
                                    if delegation is not None:
                                        await delegation.parent.capture_boundary()
                        except SteeringBoundary:
                            guided = True
                            raise
                        finally:
                            preserve_children = awaiting_children or guided
                            if not preserve_children:
                                self.processes.request_stop_run(run.id)
                            watcher = monitor
                            monitor = None
                            if control.reason is None:
                                watcher.cancel()
                            try:
                                with suppress(asyncio.CancelledError):
                                    await watcher
                            finally:
                                await control.scope.cancel()
        except SteeringBoundary:
            guided = True
        except asyncio.CancelledError as exc:
            error = exc
            control.reason = control.reason or "shutdown"
            await control.stop(control.reason)
        except GraphRecursionError as exc:
            error = (
                exc
                if isinstance(exc, GraphStepBudgetExceeded)
                else GraphStepBudgetExceeded("agent", agent_config()["recursion_limit"])
            )
        except BaseException as exc:
            error = exc
        finally:
            if runtime is not None and admitted is not None:
                runtime.release(admitted)
            if control.failure is not None and (
                error is None or isinstance(error, asyncio.CancelledError)
            ):
                error = control.failure
            for active_delegation in delegations:
                if active_delegation.tasks is not None:
                    try:
                        if (
                            (awaiting_children or guided)
                            and error is None
                            and control.reason is None
                        ):
                            continue
                        if native_user_waiting:
                            await self.task_scheduler.suspend(run.id, reason="parent_waiting")
                            continue
                        if isinstance(error, ServiceError) and error.details.get(
                            "external_request_exhausted"
                        ):
                            await self.task_scheduler.suspend(
                                run.id, reason="external_request_exhausted"
                            )
                            continue
                        if error is not None:
                            from zeekagent.modules.agent.internal.runtime.task_scope_guard import (
                                current_scope,
                            )

                            constraint = await current_scope(active_delegation.parent)
                            if constraint is not None and constraint.pending:
                                await self.task_scheduler.suspend(
                                    run.id, reason="scope_resolution_failed"
                                )
                                continue
                        await active_delegation.tasks.close(
                            cancelled=error is not None or control.reason is not None or guided
                        )
                    except Exception as exc:
                        error = error or exc
            if not (awaiting_children or guided):
                await self.processes.stop_run(run.id)
            if (await self.runs.get(run.id)).status == "cancelling":
                control.reason = "cancelled"
                control.failure = None
            if monitor is not None:
                monitor.cancel()
                with suppress(asyncio.CancelledError):
                    await monitor
            try:
                await projection.finalize(cancelled=control.reason is not None or guided)
                if graph is not None:
                    checkpoint = await self._confirm(graph, run)
                    if (
                        error is None
                        and control.reason is None
                        and not guided
                        and checkpoint is not None
                        and checkpoint.interrupts
                    ):
                        if not awaiting_children:
                            await publish_questions(self.inputs, run, checkpoint.interrupts)
                            await publish_workflow_questions(
                                self.inputs, run, checkpoint.interrupts
                            )
                            waiting = (
                                "waiting_approval"
                                if any(
                                    isinstance(item.value, dict)
                                    and item.value.get("kind") == "approval"
                                    for item in checkpoint.interrupts
                                )
                                else "waiting_input"
                            )
            except Exception as exc:
                error = finalization_failure(error, exc)
            cancelled = (control.reason is not None and control.failure is None) or guided
            status: Literal["succeeded", "failed", "cancelled"] = (
                "cancelled" if cancelled else ("failed" if error else "succeeded")
            )
            diagnostic = (
                Diagnostic(
                    code="graph_interrupted",
                    severity="error",
                    message="Graph execution did not finish normally.",
                )
                if cancelled
                else execution_failure_diagnostic(error)
                if error is not None
                else None
            )
            if diagnostic is not None and startup.finished is None:
                diagnostic = diagnostic.model_copy(
                    update={"details": {**diagnostic.details, "startup": startup.snapshot()}}
                )
            await self.journal.finish_attempt(attempt.id, status, error=diagnostic)
            if not awaiting_children:
                try:
                    await self.journal.finish_invocation(
                        invocation.id,
                        "paused"
                        if not cancelled and isinstance(error, GraphRecursionError)
                        else waiting or status,
                    )
                except ServiceError as exc:
                    error = finalization_failure(error, exc)
            if resume is not None:
                await consume_continuation(self.runs.database, run, resume)
            self.controls.pop(run.id, None)
        if error is not None and not cancelled:
            raise error
        return (
            "guided"
            if guided
            else "awaiting_children"
            if awaiting_children
            else waiting or control.reason
        )

    async def execute(self, claimed: Run) -> None:
        run = claimed
        source_token = None
        try:
            configuration = await self.runs.configuration(run.id)
            restricted = any(
                limit is not None and limit.allowed_model_routes is not None
                for limit in (claimed.execution_limit, configuration.execution_limit)
            )
            if not restricted:
                from zeekagent.modules.storage.api.run_access import needs_source_routing

                async with self.runs.database.engine.connect() as connection:
                    restricted = await needs_source_routing(connection, run.session_id, run.id)
            if restricted:
                source_token = managed_model_source.set((run.session_id, run.id))
            if configuration.model_binding is None and configuration.workflow is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "This run has no resolved model configuration.",
                    503,
                )
            while True:
                current = await self.runs.get(run.id)
                if current.status == "cancelling":
                    await self.runs.finish(run.id, current.generation, "cancelled")
                    return
                if self.stopping:
                    await self.runs.finish(
                        run.id,
                        current.generation,
                        "recovery_required",
                        "The service stopped before the next execution boundary.",
                    )
                    return
                from zeekagent.modules.storage.api.workflow_activity import workflow_in_progress

                if current.pending_hyper_adoption:
                    current = await self.runs.apply_live_adoption(current, configuration)
                    if current.execution_limit_ref and source_token is None:
                        source_token = managed_model_source.set((current.session_id, current.id))
                preserve = configuration.inline_workflow_guidance or (
                    configuration.tracks_workflow_guidance
                    and await workflow_in_progress(self.runs.database, current)
                )
                preserve = preserve or configuration.task_scope_required
                boundary = await self.inputs.boundary(
                    run.id,
                    current.generation,
                    preserve_generation=preserve,
                )
                run = boundary.run
                if configuration.workflow is not None:
                    if self.workflow_versions is None:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "The workflow runtime is unavailable.",
                            503,
                        )
                    from zeekagent.modules.agent.internal.runtime.workflow_driver import (
                        WorkflowIteration,
                    )

                    stopped = await WorkflowIteration(self).execute(run, configuration)
                else:
                    stopped = await self._iteration(run, configuration)
                if stopped == "awaiting_children":
                    from zeekagent.modules.agent.internal.application.async_run_waits import (
                        mark_waiting,
                    )

                    await mark_waiting(self.runs, run)
                    await self.task_scheduler.notify(run.id)
                    return
                if stopped == "waiting_input" or stopped == "waiting_approval":
                    await self.runs.set_waiting(
                        run.id,
                        run.generation,
                        stopped,
                        "The graph is waiting for a saved user decision.",
                    )
                    assert self.connections.saver is not None
                    await RunContinuationService(self.runs, self.connections.saver).queue_answered(
                        run.id
                    )
                    return
                if (await self.runs.get(run.id)).status not in {"running", "cancelling"}:
                    return
                if stopped == "paused":
                    return
                if stopped == "shutdown":
                    await self.runs.finish(
                        run.id,
                        run.generation,
                        "recovery_required",
                        "The service stopped during execution.",
                    )
                    return
                current = await self.runs.get(run.id)
                if stopped == "user_finished" and current.status == "running":
                    continue
                if stopped == "cancelled" or current.status == "cancelling":
                    await self.runs.finish(run.id, current.generation, "cancelled")
                    return
                if stopped == "guided" or current.pending_input_ids:
                    continue
                try:
                    await self.runs.finish(run.id, run.generation, "succeeded")
                    return
                except ServiceError as error:
                    if (
                        error.details.get("reason")
                        not in ("addressed_input_pending", "live_adoption_pending")
                        and not (await self.runs.get(run.id)).pending_input_ids
                    ):
                        raise
        except asyncio.CancelledError:
            current = await self.runs.get(run.id)
            if current.status == "running":
                await self.runs.finish(
                    run.id,
                    current.generation,
                    "recovery_required",
                    "The service stopped during execution.",
                )
            raise
        except Exception as error:
            current = await self.runs.get(run.id)
            if current.status == "cancelling":
                await self.runs.finish(run.id, current.generation, "cancelled")
            elif current.status == "running":
                diagnostic = execution_failure_diagnostic(error)
                reason = diagnostic.message
                for phase in reversed(current.phases):
                    if phase.status in {"started", "failed"} and phase.generation in {
                        None,
                        current.generation,
                    }:
                        await self.journal.phase(
                            run.id,
                            current.generation,
                            PhaseSummary(
                                phase=phase.phase,
                                iteration=phase.iteration,
                                status="failed",
                                reason=reason,
                                details={
                                    **phase.details,
                                    "diagnostic": diagnostic.model_dump(mode="json"),
                                },
                            ),
                        )
                        break
                recovery = (
                    isinstance(error, ServiceError)
                    and error.details.get("recovery_required") is True
                )
                if not recovery and (
                    transient_model_error(error)
                    or isinstance(error, ServiceError)
                    and error.details.get("external_request_exhausted") is True
                    or is_context_overflow(error)
                    or isinstance(error, GraphRecursionError)
                ):
                    await self.runs.set_waiting(run.id, current.generation, "paused", reason)
                else:
                    await self.runs.finish(
                        run.id,
                        current.generation,
                        "recovery_required" if recovery else "failed",
                        reason,
                    )
        finally:
            self.controls.pop(run.id, None)
            if source_token is not None:
                managed_model_source.reset(source_token)
