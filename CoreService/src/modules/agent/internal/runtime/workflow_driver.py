"""Drive immutable workflow graphs with the service's run clock, checkpoint, and input journal."""

import asyncio
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from langsmith import tracing_context
from sqlalchemy import select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, Limits
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.modules.agent.internal.application.workflow_debug import WorkflowDebugService
from zeekagent.modules.agent.internal.runtime.continuation import (
    consume_continuation,
    read_continuation,
)
from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
from zeekagent.modules.agent.internal.runtime.workflow_context import WorkflowExecutionContext
from zeekagent.modules.agent.internal.runtime.workflow_events import WorkflowEvents
from zeekagent.modules.agent.internal.runtime.workflow_values import WorkflowTerminated
from zeekagent.modules.execution.api.event_projection import GraphEventProjection
from zeekagent.modules.execution.api.mcp_elicitation import (
    publish_questions as publish_mcp_questions,
)
from zeekagent.modules.execution.api.model_observer import ModelObserver
from zeekagent.modules.execution.api.model_scope import ModelCallScope
from zeekagent.modules.execution.api.policy import SteeringBoundary
from zeekagent.modules.execution.api.workflow_questions import publish_questions
from zeekagent.modules.storage.api.conversation_tables import messages
from zeekagent.modules.storage.api.execution_repository import execution_event

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.driver import RunDriver


class WorkflowIteration:
    def __init__(self, driver: "RunDriver") -> None:
        self.driver = driver

    async def execute(self, run: Run, configuration: RunConfiguration) -> Any:
        from zeekagent.modules.agent.internal.runtime.driver import ExecutionControl

        driver = self.driver
        versions = driver.workflow_versions
        binding = configuration.workflow
        assert versions is not None and binding is not None
        resume = await read_continuation(driver.runs.database, run)
        invocation = (
            await driver.journal.reopen_invocation(resume["invocation_id"], run.id, run.generation)
            if resume
            else await driver.journal.begin_invocation(
                run.id, run.generation, "workflow-root", kind="workflow"
            )
        )
        if invocation.status != "running":
            invocation = await driver.journal.reopen_invocation(
                invocation.id, run.id, run.generation
            )
        attempt = await driver.journal.begin_attempt(
            invocation.id, new_id("workflow-graph"), kind="graph"
        )
        observer = ModelObserver(driver.journal, invocation.id, parent_attempt_id=attempt.id)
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
        control = ExecutionControl(ModelCallScope())
        driver.controls[run.id] = control
        graph = None
        monitor = None
        error: BaseException | None = None
        waiting: Literal["waiting_input", "waiting_approval"] | None = None
        guided = False
        paused = False
        terminated = False
        awaiting_children = False
        node_events = None

        async def authorize(version_id: str) -> None:
            await parent.check_generation()
            async with driver.runs.database.engine.connect() as connection:
                from zeekagent.modules.storage.api.workflow_tables import workflow_versions

                owner = await connection.scalar(
                    select(workflow_versions.c.workflow_id).where(
                        workflow_versions.c.id == version_id
                    )
                )
            if owner is None or not (await versions.workflows.get(owner)).enabled:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The workflow version is unavailable or disabled.",
                    403,
                )

        try:
            if driver.stopping:
                raise asyncio.CancelledError("The service stopped before workflow preparation.")
            await parent.prepare()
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
            node_events = WorkflowEvents(kernel, parent)
            if configuration.replay_preview_id is not None:
                from zeekagent.modules.storage.api.replay_inputs import read_preview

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
                "invocation_id": invocation.id,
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
                from zeekagent.modules.agent.internal.runtime.workflow_replay import (
                    start_workflow_replay,
                )

                graph_input, graph_config = await start_workflow_replay(
                    driver, run, configuration, observer
                )
            context = WorkflowExecutionContext(
                driver,
                parent,
                control.scope,
                authorize,
                asyncio.Semaphore(Limits.model_validate(configuration.limits).subagents_per_run),
            )
            with tracing_context(enabled=False):
                async with await graph.astream_events(
                    graph_input,
                    graph_config,
                    context=context,
                    version="v3",
                    interrupt_after="*" if resume and resume.get("workflow_step") else None,
                    transformers=[node_events],
                ) as stream:
                    control.stream = stream
                    monitor = asyncio.create_task(driver._monitor(run, configuration, control))
                    async for event in stream:
                        await context.consume(dict(event))
                    if control.reason is None:
                        await stream.output()
                        saved = await graph.aget_state(graph_config)
                        awaiting_children = bool(saved.interrupts) and all(
                            isinstance(item.value, dict)
                            and item.value.get("kind") == "agent_tasks_wait"
                            for item in saved.interrupts
                        )
                        if not saved.interrupts:
                            await driver.processes.wait_run(run.id)
                            await parent.capture_boundary()
        except WorkflowTerminated:
            terminated = True
        except SteeringBoundary:
            guided = True
        except asyncio.CancelledError as failure:
            error = failure
            control.reason = control.reason or "shutdown"
            await control.stop(control.reason)
        except BaseException as failure:
            error = failure
        finally:
            if not (awaiting_children or guided):
                await driver.processes.stop_run(run.id)
            if monitor is not None:
                monitor.cancel()
                with suppress(asyncio.CancelledError):
                    await monitor
            await control.scope.cancel()
            if (await driver.runs.get(run.id)).status == "cancelling":
                control.reason = "cancelled"
            try:
                checkpoint = await driver._confirm(graph, run) if graph is not None else None
                if checkpoint is not None and node_events is not None:
                    await node_events.reconcile(checkpoint)
                if (
                    error is None
                    and control.reason is None
                    and not guided
                    and not terminated
                    and checkpoint is not None
                ):
                    if checkpoint.interrupts:
                        if not awaiting_children:
                            await publish_mcp_questions(driver.inputs, run, checkpoint.interrupts)
                            await publish_questions(driver.inputs, run, checkpoint.interrupts)
                            waiting = (
                                "waiting_approval"
                                if any(
                                    isinstance(item.value, dict)
                                    and item.value.get("kind") == "approval"
                                    for item in checkpoint.interrupts
                                )
                                else "waiting_input"
                            )
                    elif checkpoint.next:
                        paused = True
                    elif "workflow_output" in checkpoint.values:
                        await self.publish_output(
                            run, invocation.id, attempt.id, checkpoint.values["workflow_output"]
                        )
            except Exception as failure:
                error = ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Workflow records require reconciliation.",
                    409,
                    details={"recovery_required": True},
                )
                error.__cause__ = failure
            cancelled = control.reason is not None or guided
            if not (awaiting_children or guided):
                if waiting or paused:
                    await driver.task_scheduler.suspend(run.id, reason="parent_waiting")
                else:
                    await driver.task_scheduler.release(
                        run.id, cancelled=bool(error or cancelled or terminated)
                    )
            if node_events is not None:
                await node_events.finalize(
                    "cancelled" if cancelled else "waiting" if paused or waiting else "failed"
                )
            status: Literal["succeeded", "failed", "cancelled"] = (
                "cancelled" if cancelled else "failed" if error or terminated else "succeeded"
            )
            await driver.journal.finish_attempt(
                attempt.id,
                status,
                error=Diagnostic(
                    code="workflow_failed",
                    severity="error",
                    message="The workflow did not finish normally.",
                )
                if error
                else None,
            )
            if not awaiting_children:
                await driver.journal.finish_invocation(
                    invocation.id, "waiting_input" if paused else waiting or status
                )
            if resume is not None:
                await consume_continuation(driver.runs.database, run.id)
            if paused:
                await driver.runs.set_waiting(
                    run.id, run.generation, "paused", "The workflow reached a debug boundary."
                )
            driver.controls.pop(run.id, None)
        if error is not None and not cancelled:
            raise error
        if terminated:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow was terminated by its declared policy or user decision.",
                409,
            )
        return (
            "guided"
            if guided
            else "awaiting_children"
            if awaiting_children
            else "paused"
            if paused
            else waiting or control.reason
        )

    async def publish_output(
        self, run: Run, invocation_id: str, attempt_id: str, output: Any
    ) -> None:
        async with self.driver.runs.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(messages.c.id).where(
                    messages.c.invocation_id == invocation_id,
                    messages.c.role == "assistant",
                    messages.c.agent_name == "workflow",
                )
            )
            if existing is not None:
                return
            message = await self.driver.runs.history.record_message(
                transaction,
                run.session_id,
                "assistant",
                [ContentBlock(type="text", text=canonical_json(output))],
                turn_id=run.turn_id,
                invocation_id=invocation_id,
                attempt_id=attempt_id,
                agent_name="workflow",
            )
            from zeekagent.modules.storage.api.execution_repository import get_invocation

            invocation = await get_invocation(transaction.connection, invocation_id)
            await execution_event(
                transaction,
                run,
                invocation,
                "message.completed",
                {
                    "message_id": message.id,
                    "version": message.version,
                    "content_digest": message.content_digest,
                },
                attempt_id,
            )
