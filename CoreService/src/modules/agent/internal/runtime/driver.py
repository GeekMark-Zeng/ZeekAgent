"""Drive native graphs independently of the initiating HTTP request."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from time import monotonic
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from langgraph.errors import GraphRecursionError
from langgraph.types import Command, Overwrite

from zeekagent.config import AppSettings
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.runs import PhaseSummary, Run, RunConfiguration
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.internal.application.run_continuations import RunContinuationService
from zeekagent.modules.agent.internal.application.workflow_versions import WorkflowVersionService
from zeekagent.modules.agent.internal.runtime.agent_execution import prepare_agent_execution
from zeekagent.modules.agent.internal.runtime.agent_runtime import ZeekRuntime
from zeekagent.modules.agent.internal.runtime.continuation import restore_observer
from zeekagent.modules.agent.internal.runtime.development_baseline import prepare_main_baseline
from zeekagent.modules.agent.internal.runtime.file_tools import (
    FileContextMiddleware,
    FileToolMiddleware,
)
from zeekagent.modules.agent.internal.runtime.graph_iteration import (
    ExecutionControl,
    GraphIteration,
    IterationExit,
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
)
from zeekagent.modules.execution.api.graph_budgets import agent_config
from zeekagent.modules.execution.api.mcp_connections import McpConnectionService
from zeekagent.modules.execution.api.mcp_content import McpResultLoader
from zeekagent.modules.execution.api.model_fallback import open_run_models
from zeekagent.modules.execution.api.model_observer import ModelObserver
from zeekagent.modules.execution.api.policy import (
    ModelDispatchGate,
    ModelTargetPolicy,
    managed_model_source,
)
from zeekagent.modules.execution.api.processes import ProcessService
from zeekagent.modules.execution.api.run_inputs import RunInputService
from zeekagent.modules.memory.api.memories import MemoryService
from zeekagent.modules.memory.api.read import MemoryReadView
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.connections import Connections
from zeekagent.modules.storage.api.continuation_queue import read_continuation
from zeekagent.modules.storage.api.execution import ExecutionJournal, GraphAttempt
from zeekagent.modules.storage.api.run_context import RunContextQueries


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
        self.artifacts = ArtifactService(runs.database, settings)
        self.processes = processes or ProcessService(
            runs.database, self.artifacts, settings.processes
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

    async def _iteration(self, run: Run, configuration: RunConfiguration) -> IterationExit:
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
        attempt = await self.journal.open_graph(run, configuration, resume)
        return await AgentIteration(self, run, configuration, attempt, resume, startup).execute()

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
                if current.generation != run.generation or current.status not in {
                    "running",
                    "cancelling",
                }:
                    return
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

                    stopped = await WorkflowIteration.start(self, run, configuration)
                else:
                    stopped = await self._iteration(run, configuration)
                current = await self.runs.get(run.id)
                if current.generation != run.generation or current.status not in {
                    "running",
                    "cancelling",
                }:
                    return
                if stopped == "cancelled" or current.status == "cancelling":
                    await self.runs.finish(run.id, run.generation, "cancelled")
                    return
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
                if stopped == "shutdown":
                    await self.runs.finish(
                        run.id,
                        run.generation,
                        "recovery_required",
                        "The service stopped during execution.",
                    )
                    return
                if stopped == "paused":
                    return
                if stopped in {"user_finished", "guided"} or current.pending_input_ids:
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
            if current.generation == run.generation and current.status == "running":
                await self.runs.finish(
                    run.id,
                    current.generation,
                    "recovery_required",
                    "The service stopped during execution.",
                )
            raise
        except Exception as error:
            current = await self.runs.get(run.id)
            if current.generation != run.generation:
                return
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
            if source_token is not None:
                managed_model_source.reset(source_token)


class AgentIteration(GraphIteration):
    """Assemble one native agent without leaking its tools, observers, or live admission."""

    def __init__(
        self,
        driver: RunDriver,
        run: Run,
        configuration: RunConfiguration,
        attempt: GraphAttempt,
        resume: dict[str, Any] | None,
        startup: StartupTimings,
    ) -> None:
        super().__init__(driver, run, configuration, attempt, resume, startup)
        self.observer = ModelObserver(
            driver.journal,
            self.attempt.invocation_id,
            parent_attempt_id=self.attempt.attempt_id,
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
        self.projection = GraphEventProjection(self.observer)
        self.delegations: list[TaskExecutor] = []
        self.agent_policy = AgentPolicy(driver.runs.database, driver.settings, configuration)

    async def authorize(self, binding: Any) -> None:
        self.check_dispatch()
        current = await self.driver.runs.get(self.run.id)
        if current.status != "running" or current.generation != self.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "Model dispatch is no longer current.", 409
            )
        await self.driver.policy.authorize(binding)
        await self.agent_policy.current_limit()

    async def _open(
        self, resources: AsyncExitStack
    ) -> tuple[BaseChatModel, list[Any], FileToolMiddleware | None]:
        driver, run, configuration = self.driver, self.run, self.configuration
        startup = self.startup
        assert startup is not None
        file_tools = (
            FileToolMiddleware(
                run,
                configuration,
                driver.settings,
                self.observer,
                self.projection,
                driver.processes,
                driver.credentials,
                driver.web_transport,
                driver.mcp_connections,
            )
            if configuration.tool_permissions is not None
            else None
        )
        fresh_workspace = (
            self.resume is None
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
                file_tools.initial_snapshot = await file_tools.capture_boundary(fresh=True)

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
                        driver.factory_builder(self.authorize), configuration, [self.observer]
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
        self.check_dispatch()
        model.metadata = {
            **(model.metadata or {}),
            "zeek_invocation_id": self.attempt.invocation_id,
        }
        return model, list(fallback_middleware), file_tools

    async def _delegate(self, file_tools: FileToolMiddleware) -> TaskExecutor:
        from zeekagent.modules.agent.internal.runtime.workflow_tools import WorkflowTools

        driver, startup = self.driver, self.startup
        assert startup is not None
        if driver.memories is not None:
            MemoryTools(driver.memories, file_tools).register()
        with startup.step("development_baseline"):
            await prepare_main_baseline(file_tools)
        delegation = TaskExecutor(driver, file_tools, self.control.scope)
        self.delegations.append(delegation)
        with startup.step("coordination_restore"):
            await delegation.register()
            if delegation.tasks is not None:
                await delegation.tasks.restore()
        workflows = WorkflowTools(driver, file_tools, self.control.scope)
        workflows.capacity = delegation.capacity
        with startup.step("workflow_registration"):
            await workflows.register()
        self.delegations.append(workflows)
        return delegation

    def _context(
        self,
        fallbacks: list[Any],
        tools: FileToolMiddleware | None,
    ) -> tuple[ContextAssembler, list[Any]]:
        driver, run, configuration = self.driver, self.run, self.configuration
        assert configuration.model_binding is not None
        artifacts = driver.artifacts
        summary = SummaryRunner(
            driver.summary_environment(), run, configuration, self.observer, self.control.scope
        )
        assembler = ContextAssembler(
            driver.runs.database,
            image_loader=artifacts.image_input,
            tool_loader=McpResultLoader(artifacts),
            max_projection_bytes=driver.settings.max_request_bytes,
            artifacts=artifacts,
            compress_history=HistoryPreflight(
                artifacts, run, configuration, summary, driver.settings.max_request_bytes
            ),
        )
        observer = self.observer
        middleware: list[Any] = [
            self.control.scope,
            model_retry_middleware(on_retry=observer.retry, on_retry_async=observer.record_retry),
            *fallbacks,
            AgentDispatchGate(self.agent_policy),
        ]
        if tools is not None:
            middleware.append(
                tools
                if configuration.model_binding.profile.tool_calling
                else FileContextMiddleware(tools)
            )
        middleware.append(
            ContextToolMiddleware(
                artifacts,
                run,
                observer,
                configuration.context_epoch,
                read_context_settings(configuration.context).tool_preview_chars,
                configuration=configuration,
            )
        )
        if driver.memories is not None and not (
            configuration.harness and configuration.harness.sim
        ):
            middleware.append(
                MemoryContextMiddleware(
                    MemoryReadView(driver.memories.relevant),
                    run.id,
                    configuration,
                    driver.settings.max_request_bytes,
                    run.generation,
                    history=RunContextQueries(driver.runs.database),
                )
            )
        middleware.append(TaskHistoryContext(artifacts, run, configuration, observer))
        middleware.append(
            ContextCompressionMiddleware(artifacts, run, configuration, observer, summary)
        )
        if (
            tools is not None
            and tools.files is not None
            and configuration.agent_ref == "builtin:zeekagent"
            and configuration.harness
            and configuration.harness.compact_sim
            and configuration.harness.enables("dynamic_tools")
            and not configuration.workflow
            and not configuration.task_binding
            and not configuration.parent_agent_binding
        ):
            from zeekagent.modules.agent.internal.runtime.sim_interface import SimInterface

            middleware.append(SimInterface(observer, run.id, run.generation))
        if configuration.tracks_workflow_guidance:
            from zeekagent.modules.agent.internal.runtime.workflow_guidance import (
                WorkflowGuidanceMiddleware,
            )

            middleware.append(
                WorkflowGuidanceMiddleware(
                    artifacts,
                    run,
                    configuration,
                    observer,
                    apply_pending=False,
                )
            )
        middleware.append(
            ModelDispatchGate(
                driver.runs,
                run.id,
                run.generation,
                driver.capacity,
                workflow_guidance=configuration.tracks_workflow_guidance,
            )
        )
        return assembler, middleware

    async def run_graph(self, resources: AsyncExitStack) -> None:
        from zeekagent.modules.agent.internal.runtime.replay import (
            configure_replay_observer,
            replay_start,
        )

        driver, run, configuration = self.driver, self.run, self.configuration
        observer, startup, resume = self.observer, self.startup, self.resume
        assert startup is not None
        await configure_replay_observer(driver.runs.database, configuration, observer)
        self.check_dispatch()
        assert driver.connections.saver is not None and driver.connections.store is not None
        assignment = await requested_task_set(driver.runs.database, run, configuration)
        pipeline = PipelineSettings.model_validate(configuration.pipeline)
        intent_stage = (
            IntentStage(
                driver,
                run,
                configuration,
                observer,
                self.control.scope,
                driver.factory_builder(self.authorize),
                startup,
            )
            if (pipeline.enabled or configuration.task_scope_required)
            else None
        )
        await resources.enter_async_context(preparing_intent(intent_stage, enabled=resume is None))
        model, fallbacks, file_tools = await self._open(resources)
        delegation = await self._delegate(file_tools) if file_tools is not None else None
        forced = (
            RequestedTasks(delegation, assignment)
            if delegation is not None and assignment is not None
            else None
        )
        assembler, middleware = self._context(fallbacks, file_tools)
        verification_stage = None
        if pipeline.enabled and delegation:
            from .primary_collection import PrimaryEvidenceCollector
            from .verification_execution import (
                VerificationExecutionRunner,
            )

            verification_stage = VerificationStage(
                delegation,
                pipeline.verification,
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
                driver.journal,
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
        resources.callback(runtime.release, admitted)
        with startup.step("agent_graph_compilation"):
            graph = await joined_thread(
                create_zeek_agent,
                definition=configuration.agent_binding,
                runtime=runtime,
                checkpointer=driver.connections.saver,
                store=driver.connections.store,
            )
        graph_input: Any = {
            "run_id": run.id,
            "invocation_id": self.attempt.invocation_id,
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
                Command(resume=resume["resume_values"]) if resume.get("resume_values") else None
            )
        elif configuration.replay_preview_id is not None and run.generation == 1:
            graph_input, graph_config = await replay_start(
                driver, run, configuration, observer, assembler, graph
            )
        graph_config = agent_config(graph_config)
        execution.initial.update(graph_input if isinstance(graph_input, dict) else {})
        if isinstance(graph_input, dict):
            graph_input = admitted.input
        await self.stream(
            graph,
            graph_input,
            graph_config,
            context=admitted.context,
            consume=self._consume,
            capture_boundary=file_tools.capture_boundary if file_tools is not None else None,
        )

    async def _consume(self, event: dict[str, Any]) -> None:
        await self.projection.consume(event)
        for delegation in self.delegations:
            await delegation.consume(event)

    async def before_checkpoint(self) -> None:
        for delegation in self.delegations:
            if delegation.tasks is None or self.preserve_children:
                continue
            with self.finalizing():
                reason = await self._suspension(delegation)
                if reason is not None:
                    await self.driver.task_scheduler.suspend(self.run.id, reason=reason)
                else:
                    await delegation.tasks.close(cancelled=self.error is not None or self.cancelled)
        await self.projection.finalize(cancelled=self.cancelled)

    async def _suspension(self, delegation: TaskExecutor) -> str | None:
        if self.snapshot is not None and self.snapshot.interrupts and not self.awaiting_children:
            return "parent_waiting"
        if isinstance(self.error, ServiceError) and self.error.details.get(
            "external_request_exhausted"
        ):
            return "external_request_exhausted"
        if self.error is not None:
            from zeekagent.modules.agent.internal.runtime.task_scope_guard import current_scope

            constraint = await current_scope(delegation.parent)
            if constraint is not None and constraint.pending:
                return "scope_resolution_failed"
        return None
