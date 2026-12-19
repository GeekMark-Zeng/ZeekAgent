"""Drive immutable workflow graphs with the service's run clock, checkpoint, and input journal."""

import asyncio
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, StateSnapshot

from zeekagent.adapters.engines.langgraph.agent.internal.application.workflow_debug import (
    WorkflowDebugService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.event_projection import GraphEventProjection
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.graph_iteration import GraphIteration
from zeekagent.adapters.engines.langgraph.workflows.workflow_context import WorkflowExecutionContext
from zeekagent.adapters.engines.langgraph.workflows.workflow_events import WorkflowEvents
from zeekagent.adapters.storage.api.continuation_queue import read_continuation
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json
from zeekagent.kernel.control import IterationExit

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


class WorkflowIteration(GraphIteration):
    node_events: WorkflowEvents | None = None

    @classmethod
    async def start(
        cls, driver: "RunDriver", run: Run, configuration: RunConfiguration
    ) -> IterationExit:
        resume = await read_continuation(driver.runs.database, run)
        attempt = await driver.journal.open_graph(run, configuration, resume)
        return await cls(driver, run, configuration, attempt, resume).execute()

    async def run_graph(self, resources: AsyncExitStack) -> None:
        driver, run, configuration = self.driver, self.run, self.configuration
        resume = self.resume
        versions = driver.workflow_versions
        binding = configuration.workflow
        assert versions is not None and binding is not None
        observer = ModelObserver(
            driver.journal, self.attempt.invocation_id, parent_attempt_id=self.attempt.attempt_id
        )
        projection = GraphEventProjection(observer)
        parent = FileToolMiddleware(
            run,
            configuration,
            driver.settings,
            observer,
            projection,
            driver.processes,
            driver.credentials,
            driver.web_transport,
            driver.mcp_connections,
        )

        async def authorize(version_id: str) -> None:
            self.check_dispatch()
            await parent.check_generation()
            await versions.require_dispatch(version_id, configuration.workspace_id)

        await parent.prepare()
        self.check_dispatch()
        version, dependencies = await versions.repository.get(
            binding.workflow_id, binding.version_id
        )
        if version.compiled_graph_digest != binding.compiled_graph_digest:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The workflow compilation identity changed.", 409
            )
        await authorize(version.id)
        breakpoints = await WorkflowDebugService(
            driver.runs, versions, driver.connections.saver
        ).breakpoints(run.id)
        kernel = await versions.factory.build(
            version.document,
            dependencies,
            version.id,
            checkpointer=driver.connections.saver,
            store=driver.connections.store,
            breakpoints=breakpoints.breakpoints,
        )
        if kernel.compiled_graph_digest != binding.compiled_graph_digest:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow cannot be restored with this compiler.",
                409,
            )
        graph = kernel.graph
        node_events = self.node_events = WorkflowEvents(kernel, parent)
        if configuration.replay_preview_id is not None:
            from zeekagent.adapters.storage.api.replay_inputs import read_preview

            preview, replay_payload = await read_preview(
                driver.runs.database, configuration.replay_preview_id
            )
            node_events.inherited_records = set(
                replay_payload.get("workflow_inherited_records", [])
            )
            observer.checkpoint_sources = [preview.checkpoint_ref]
        graph_config: RunnableConfig = {
            "configurable": {"thread_id": run.thread_id},
            "recursion_limit": driver.settings.max_document_items,
        }
        graph_input: Any = {
            **kernel.initial(binding.input),
            "run_id": run.id,
            "invocation_id": self.attempt.invocation_id,
            "generation": run.generation,
            "config_digest": run.config_digest,
        }
        if run.checkpoint_ref is not None:
            state = await graph.aget_state(graph_config)
            if state.config.get("configurable", {}).get(
                "checkpoint_id"
            ) != run.checkpoint_ref.checkpoint_id or (
                state.values.get("run_id"),
                state.values.get("generation"),
                state.values.get("config_digest"),
            ) != (run.id, run.generation, run.config_digest):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The workflow checkpoint requires reconciliation.",
                    409,
                    details={"recovery_required": True},
                )
            graph_input = (
                Command(resume=resume["resume_values"])
                if resume and resume.get("resume_values")
                else None
            )
        elif configuration.replay_preview_id is not None and run.generation == 1:
            from zeekagent.adapters.engines.langgraph.workflows.workflow_replay import (
                start_workflow_replay,
            )

            graph_input, graph_config = await start_workflow_replay(
                driver, run, configuration, observer
            )
        context = WorkflowExecutionContext(
            driver,
            parent,
            self.control.scope,
            authorize,
            asyncio.Semaphore(Limits.model_validate(configuration.limits).subagents_per_run),
        )
        await self.stream(
            graph,
            graph_input,
            graph_config,
            context=context,
            consume=context.consume,
            capture_boundary=parent.capture_boundary,
            interrupt_after="*" if resume and resume.get("workflow_step") else None,
            tasks=node_events.consume,
        )

    async def reconcile(self, checkpoint: StateSnapshot) -> None:
        if self.node_events is not None:
            await self.node_events.reconcile(checkpoint)
        if (
            self.can_continue
            and not self.guided
            and not checkpoint.interrupts
            and not checkpoint.next
            and "workflow_output" in checkpoint.values
        ):
            await self.driver.runs.history.publish_workflow_output(
                self.run,
                self.attempt.invocation_id,
                self.attempt.attempt_id,
                [
                    ContentBlock(
                        type="text", text=canonical_json(checkpoint.values["workflow_output"])
                    )
                ],
            )

    async def after_checkpoint(self) -> None:
        if not self.preserve_children:
            with self.finalizing():
                if self.waiting or self.paused:
                    await self.driver.task_scheduler.suspend(self.run.id, reason="parent_waiting")
                else:
                    await self.driver.task_scheduler.release(
                        self.run.id, cancelled=self.cancelled or not self.can_continue
                    )
        if self.node_events is not None:
            await self.node_events.finalize(
                "cancelled"
                if self.cancelled
                else "waiting"
                if self.paused or self.waiting
                else "failed"
            )
