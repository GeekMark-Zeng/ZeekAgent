"""Own one root graph attempt from admission to durable settlement."""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from langsmith import tracing_context

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import CheckpointRef, Run, RunConfiguration
from zeekagent.modules.agent.internal.runtime.graph_stream import stream_graph
from zeekagent.modules.agent.internal.runtime.startup_timings import StartupTimings
from zeekagent.modules.agent.internal.runtime.workflow_values import WorkflowTerminated
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.execution.api.failure_diagnostics import (
    execution_failure_diagnostic,
    finalization_failure,
)
from zeekagent.modules.execution.api.graph_budgets import GraphStepBudgetExceeded, agent_config
from zeekagent.modules.execution.api.mcp_elicitation import (
    publish_questions as publish_mcp_questions,
)
from zeekagent.modules.execution.api.model_scope import ModelCallScope
from zeekagent.modules.execution.api.policy import SteeringBoundary
from zeekagent.modules.execution.api.workflow_questions import publish_questions
from zeekagent.modules.storage.api.execution import AttemptOutcome, GraphAttempt, InvocationOutcome

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.driver import RunDriver

StopReason = Literal["cancelled", "shutdown", "user_finished"]


@dataclass
class ExecutionControl:
    scope: ModelCallScope = field(default_factory=ModelCallScope)
    stream: asyncio.Task[Any] | None = None
    reason: StopReason | None = None
    failure: ServiceError | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def stop(self, reason: StopReason) -> None:
        async with self.lock:
            self.reason = self.reason or reason
            try:
                await self.scope.cancel()
            finally:
                if self.stream is not None:
                    self.stream.cancel()


type Waiting = Literal["waiting_input", "waiting_approval"]
type IterationExit = StopReason | Waiting | Literal["guided", "awaiting_children", "paused"] | None
type Graph = CompiledStateGraph[Any, Any, Any, Any]


class GraphIteration(ABC):
    """Keep graph-specific assembly and output separate from control and recovery."""

    def __init__(
        self,
        driver: "RunDriver",
        run: Run,
        configuration: RunConfiguration,
        attempt: GraphAttempt,
        resume: dict[str, Any] | None,
        startup: StartupTimings | None = None,
    ) -> None:
        self.driver = driver
        self.run = run
        self.configuration = configuration
        self.attempt = attempt
        self.resume = resume
        self.startup = startup
        self.control = ExecutionControl()
        self.graph: Graph | None = None
        self.snapshot: StateSnapshot | None = None
        self.error: BaseException | None = None
        self.waiting: Waiting | None = None
        self.paused = False
        self.guided = False
        self.terminated = False
        self.awaiting_children = False

    @abstractmethod
    async def run_graph(self, resources: AsyncExitStack) -> None:
        """Prepare the graph and pass it to stream while its resources remain live."""

    async def before_checkpoint(self) -> None:
        """Flush native output and subordinate handlers before confirming a checkpoint."""
        return None

    async def reconcile(self, checkpoint: StateSnapshot) -> None:
        """Recover graph-specific outputs that may have missed live projection."""
        return None

    async def after_checkpoint(self) -> None:
        """Close observers whose status depends on the confirmed checkpoint."""
        return None

    @property
    def cancelled(self) -> bool:
        return self.control.reason == "cancelled" or (
            self.error is None and (self.guided or self.control.reason is not None)
        )

    @property
    def can_continue(self) -> bool:
        return self.error is None and self.control.reason is None and not self.terminated

    @property
    def preserve_children(self) -> bool:
        return (self.guided or self.awaiting_children) and self.can_continue

    def check_dispatch(self) -> None:
        if self.driver.stopping or self.control.reason is not None:
            raise asyncio.CancelledError("The service stopped before graph dispatch.")

    async def _watch(self) -> None:
        try:
            await self.driver._monitor(self.run, self.configuration, self.control)
        except Exception:
            # Without the control channel it is no longer safe to dispatch effects.
            self.control.failure = self.control.failure or ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Execution monitoring stopped. Review the saved run before resuming.",
                503,
                details={"recovery_required": True, "reason": "monitor_failed"},
            )
            try:
                self.driver.processes.request_stop_run(self.run.id)
            finally:
                await self.control.stop("shutdown")

    async def stream(
        self,
        graph: Graph,
        graph_input: Any,
        config: RunnableConfig,
        *,
        context: Any,
        consume: Callable[[dict[str, Any]], Awaitable[None]],
        capture_boundary: Callable[[], Awaitable[Any]] | None,
        **options: Any,
    ) -> None:
        self.check_dispatch()
        self.graph = graph
        # Cancel only the owned stream. The driver must still settle tools and checkpoints.
        self.control.stream = asyncio.create_task(
            stream_graph(graph, graph_input, config, context=context, consume=consume, **options),
            name=f"graph:{self.run.id}",
        )
        try:
            await self.control.stream
        except asyncio.CancelledError:
            if self.control.reason is None:
                raise
        finally:
            self.control.stream = None
        if self.control.reason is None:
            # A replay config may point to an older checkpoint. Read the new root head once.
            self.snapshot = await self._read_head(graph)
            interrupts = self.snapshot.interrupts
            self.awaiting_children = bool(interrupts) and all(
                isinstance(item.value, dict) and item.value.get("kind") == "agent_tasks_wait"
                for item in interrupts
            )
            if not interrupts:
                await self.driver.processes.wait_run(self.run.id)
                if capture_boundary is not None:
                    await capture_boundary()

    async def _read_head(self, graph: Graph) -> StateSnapshot:
        return await graph.aget_state({"configurable": {"thread_id": self.run.thread_id}})

    async def _confirm(self) -> StateSnapshot | None:
        if self.graph is None:
            return None
        state = self.snapshot or await self._read_head(self.graph)
        run = self.run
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
        await self.driver.runs.confirm_checkpoint(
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

    @contextmanager
    def finalizing(self) -> Iterator[None]:
        """One failed cleanup must not skip later checkpoint and journal writes."""
        try:
            yield
        except Exception as exc:
            self.error = finalization_failure(self.error, exc)

    async def _drive(self, resources: AsyncExitStack) -> None:
        self.check_dispatch()
        watcher = asyncio.create_task(self._watch(), name=f"monitor:{self.run.id}")
        try:
            await self.run_graph(resources)
        except SteeringBoundary:
            self.guided = True
        except WorkflowTerminated as termination:
            if self.configuration.workflow is not None:
                self.terminated = True
            else:
                self.error = termination
        except GraphRecursionError as error:
            self.error = error
            if self.configuration.workflow is None and not isinstance(
                error, GraphStepBudgetExceeded
            ):
                self.error = GraphStepBudgetExceeded("agent", agent_config()["recursion_limit"])
        except Exception as failure:
            self.error = failure
        finally:
            if not self.preserve_children:
                with self.finalizing():
                    self.driver.processes.request_stop_run(self.run.id)
            if self.control.reason is None:
                watcher.cancel()
            (result,) = await asyncio.gather(watcher, return_exceptions=True)
            if self.control.failure is not None:
                self.error = self.control.failure
            if isinstance(result, Exception):
                self.error = finalization_failure(self.error, result)
            with self.finalizing():
                await self.control.scope.cancel()

    async def execute(self) -> IterationExit:
        controls = self.driver.controls
        controls[self.run.id] = self.control
        try:
            try:
                # Record graph failures before model clients and preflight resources are closed.
                with self.finalizing(), tracing_context(enabled=False):
                    async with AsyncExitStack() as resources:
                        await self._drive(resources)
            except asyncio.CancelledError:
                with self.finalizing():
                    await self.control.stop("shutdown")
            except BaseException as error:
                self.error = error
            if self.control.failure is not None and self.error is None:
                self.error = self.control.failure
            await complete_cleanup(self._settle())
        finally:
            if controls.get(self.run.id) is self.control:
                del controls[self.run.id]
        if self.error is not None and not self.cancelled:
            raise self.error
        if self.control.reason is not None:
            return self.control.reason
        if self.terminated:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow was terminated by its declared policy or user decision.",
                409,
            )
        if self.guided:
            return "guided"
        if self.awaiting_children:
            return "awaiting_children"
        return "paused" if self.paused else self.waiting

    async def _settle(self) -> None:
        run = self.run
        with self.finalizing():
            current = await self.driver.runs.get(run.id)
            if current.generation == run.generation and current.status == "cancelling":
                self.control.reason = "cancelled"
        with self.finalizing():
            await self.before_checkpoint()
        if not self.preserve_children:
            with self.finalizing():
                await self.driver.processes.stop_run(run.id)
        with self.finalizing():
            checkpoint = await self._confirm()
            if checkpoint is not None:
                await self.reconcile(checkpoint)
                if self.can_continue and not self.guided and not self.awaiting_children:
                    await self._publish_wait(checkpoint)
        with self.finalizing():
            await self.after_checkpoint()
        with self.finalizing():
            await self._seal()
        if self.paused and self.can_continue:
            await self.driver.runs.set_waiting(
                run.id, run.generation, "paused", "The workflow reached a debug boundary."
            )

    async def _publish_wait(self, checkpoint: StateSnapshot) -> None:
        if checkpoint.interrupts:
            await publish_mcp_questions(self.driver.inputs, self.run, checkpoint.interrupts)
            await publish_questions(self.driver.inputs, self.run, checkpoint.interrupts)
            approval = any(
                isinstance(item.value, dict) and item.value.get("kind") == "approval"
                for item in checkpoint.interrupts
            )
            self.waiting = "waiting_approval" if approval else "waiting_input"
        elif self.configuration.workflow is not None and checkpoint.next:
            self.paused = True

    async def _seal(self) -> None:
        status: AttemptOutcome = "succeeded"
        diagnostic = None
        if self.cancelled:
            status = "cancelled"
            diagnostic = Diagnostic(
                code="graph_interrupted",
                severity="error",
                message="Graph execution did not finish normally.",
            )
        elif self.error is not None or self.terminated:
            status = "failed"
            if self.error is not None:
                diagnostic = execution_failure_diagnostic(self.error)
        if diagnostic is not None and self.startup is not None and self.startup.finished is None:
            diagnostic = diagnostic.model_copy(
                update={"details": {**diagnostic.details, "startup": self.startup.snapshot()}}
            )
        invocation_status: InvocationOutcome | None = status
        if self.can_continue and self.awaiting_children:
            invocation_status = None
        elif not self.cancelled and isinstance(self.error, GraphRecursionError):
            invocation_status = "paused"
        elif self.can_continue and (self.paused or self.waiting):
            invocation_status = "waiting_input" if self.paused else self.waiting
        await self.driver.journal.seal_graph(
            self.run,
            self.attempt,
            status,
            invocation_status=invocation_status,
            diagnostic=diagnostic,
            resume=self.resume,
        )
