"""Invoke frozen workflows as durable native tool subgraphs inside a conversation."""

import asyncio
from typing import Any

from langgraph.errors import GraphInterrupt
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.context.api.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.execution.api.event_projection import GraphEventProjection
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.tool_contracts import (
    advertised_schema,
    schema_examples,
)
from zeekagent.adapters.engines.langgraph.graph_stream import stream_graph
from zeekagent.adapters.engines.langgraph.workflows.workflow_context import WorkflowExecutionContext
from zeekagent.adapters.engines.langgraph.workflows.workflow_events import WorkflowEvents
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import COMPILER_VERSION
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import InvocationOutcome
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.workflow_resources import (
    WorkflowCallInput,
    WorkflowDependencies,
    WorkflowRunBinding,
    WorkflowVersion,
)
from zeekagent.ports.api.cleanup import complete_cleanup
from zeekagent.workflows.workflow_capabilities import validate_workflow_capabilities
from zeekagent.workflows.workflow_schemas import validate_value
from zeekagent.workflows.workflow_values import WorkflowTerminated


class WorkflowTools(TaskExecutor):
    async def _check_closure(
        self, version: WorkflowVersion, dependencies: WorkflowDependencies
    ) -> bool:
        versions = self.driver.workflow_versions
        assert versions is not None
        uses_agents = await validate_workflow_capabilities(
            version.document,
            dependencies,
            versions.repository,
            max_depth=versions.factory.max_depth,
            max_items=versions.factory.max_items,
        )
        if uses_agents and self.configuration.harness:
            self.configuration.harness.require_delegation()
        return uses_agents

    async def register(self) -> None:
        if (
            (self.configuration.parent_agent_binding is not None)
            or self.configuration.workflow is not None
            or not self.configuration.workflow_tools
            or self.driver.workflow_versions is None
            or not self.parent.catalog.allows("run_workflow")
        ):
            return
        description = (
            "Execute one frozen workflow and return its actual summary and output artifact. "
        )
        description += (
            "The workflow inherits this run's workspace and permissions. Available versions: "
        )
        catalog: list[JsonValue] = []
        examples: list[dict[str, Any]] = []
        for item in self.configuration.workflow_tools:
            if self.configuration.single_agent:
                try:
                    version, dependencies = await self.driver.workflow_versions.repository.get(
                        item.workflow_id, item.version_id
                    )
                    await self._check_closure(version, dependencies)
                except ServiceError:
                    # An unavailable or unsupported closure cannot become a model tool.
                    continue
            entry = item.model_dump(mode="json")
            valid_inputs = schema_examples(item.input_schema)
            entry["input_schema"] = advertised_schema(item.input_schema)
            catalog.append(entry)
            examples.extend(
                {"workflow_id": item.workflow_id, "input": value} for value in valid_inputs
            )
        if not catalog:
            return
        description += canonical_json(catalog)
        if len(description.encode("utf-8")) > self.parent.settings.max_request_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The workflow tool catalog is too large.", 413
            )
        self.parent.catalog.register(
            handler=self.execute,
            name="run_workflow",
            description=description,
            args_schema=WorkflowCallInput,
            examples=examples[:2],
        )

    async def execute(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = WorkflowCallInput.model_validate(arguments)
        selected = next(
            (
                item
                for item in self.configuration.workflow_tools
                if request.workflow_id in {item.workflow_id, item.name}
            ),
            None,
        )
        if selected is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Select a workflow from the frozen catalog.", 403
            )
        validate_value(selected.input_schema, request.input, "/input")
        versions = self.driver.workflow_versions
        assert versions is not None
        version, dependencies = await versions.repository.get(
            selected.workflow_id, selected.version_id
        )
        baseline = self.configuration.baseline_snapshot_id
        if self.configuration.task_scope_required or self.configuration.single_agent:
            uses_agents = await self._check_closure(version, dependencies)
            if uses_agents and self.parent.files is not None:
                from ..agent.internal.tasks.task_file_policy import (
                    helper_baseline,
                )

                async with self.parent.file_lock:
                    baseline = await helper_baseline(self.parent)
        run = self.parent.run
        journal = self.driver.journal
        invocation = await journal.begin_invocation(
            run.id,
            run.generation,
            "workflow-tool:" + call.logical_key,
            kind="workflow",
            agent_ref=selected.name,
            parent_id=self.parent.observer.invocation_id,
        )
        if invocation.status == "succeeded":
            return self.result(invocation, selected.version_id)
        if invocation.status != "running":
            invocation = await journal.reopen_invocation(invocation.id, run.id, run.generation)
        attempt = await journal.begin_attempt(
            invocation.id, new_id("workflow-tool"), kind="graph", parent_attempt_id=call.attempt_id
        )
        configuration = self.configuration.model_copy(
            update={
                "baseline_snapshot_id": baseline,
                "workflow": WorkflowRunBinding(
                    workflow_id=selected.workflow_id,
                    version_id=selected.version_id,
                    compiled_graph_digest=selected.compiled_graph_digest,
                    input=request.input,
                ),
            },
            deep=True,
        )
        observer = ModelObserver(journal, invocation.id, parent_attempt_id=attempt.id)
        projection = GraphEventProjection(observer)
        parent = FileToolMiddleware(
            run,
            configuration,
            self.parent.settings,
            observer,
            projection,
            self.parent.processes,
            self.driver.credentials,
            self.driver.web_transport,
            self.driver.mcp_connections,
        )
        parent.file_lock = self.parent.file_lock
        status: InvocationOutcome = "failed"
        summary = None
        artifacts: list[str] = []
        events = None

        async def authorize(version_id: str) -> None:
            await parent.check_generation()
            await self.parent.agent_policy.current_limit("run_workflow")
            live = await current_permissions(
                self.parent.resolver,
                self.parent.run.session_id,
                self.parent.run.id,
            )
            if any(
                limit.permission == "workspace_readonly"
                or limit.allowed_tools is not None
                and "run_workflow" not in limit.allowed_tools
                for limit in (*self.parent.frozen.limits("frozen"), *live.limits("live"))
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The workflow tool was disabled.", 403
                )
            await versions.require_dispatch(version_id, configuration.workspace_id)

        try:
            await authorize(selected.version_id)
            await parent.prepare()
            if version.compiler_version != COMPILER_VERSION:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The workflow requires an unavailable compiler version.",
                    503,
                )
            if version.compiled_graph_digest != selected.compiled_graph_digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The frozen workflow identity changed.", 409
                )
            kernel = await versions.factory.build(version.document, dependencies, version.id)
            if kernel.compiled_graph_digest != selected.compiled_graph_digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The recompiled workflow differs from its frozen version.",
                    409,
                )
            context = WorkflowExecutionContext(
                self.driver,
                parent,
                self.scope,
                authorize,
                self.capacity,
            )
            events = WorkflowEvents(kernel, parent)
            initial = {
                **kernel.initial(request.input),
                "run_id": run.id,
                "generation": run.generation,
                "invocation_id": invocation.id,
                "config_digest": run.config_digest,
            }
            response = await stream_graph(
                kernel.graph,
                initial,
                context=context,
                consume=context.consume,
                tasks=events.consume,
            )
            if response is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The workflow produced no retained output.", 409
                )
            if response.get("__interrupt__"):
                raise GraphInterrupt(tuple(response["__interrupt__"]))
            await events.reconcile_records(response.get("workflow_records", {}))
            output = response["workflow_output"]
            data = canonical_json(output).encode("utf-8")
            if len(data) > self.parent.settings.max_request_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The workflow output exceeds its publication limit.",
                    413,
                )
            artifact = await publish_context_artifact(
                self.driver.artifacts,
                run,
                invocation.id,
                "workflow-output:" + invocation.id,
                data,
                "tool_output",
            )
            artifacts = [artifact.id]
            summary = data.decode("utf-8")[:2000]
            await self.driver.runs.history.publish_workflow_output(
                run,
                invocation.id,
                attempt.id,
                [
                    ContentBlock(type="text", text=summary),
                    ContentBlock(type="artifact", artifact_id=artifact.id),
                ],
            )
            status = "succeeded"
        except GraphInterrupt as error:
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
        except WorkflowTerminated:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow was terminated by its saved decision.",
                409,
            ) from None
        finally:

            async def finalize() -> Any:
                if events is not None:
                    await events.finalize(
                        "waiting"
                        if status.startswith("waiting")
                        else "completed"
                        if status == "succeeded"
                        else status
                    )
                await projection.finalize(cancelled=status != "succeeded")
                await journal.finish_attempt(
                    attempt.id,
                    "succeeded"
                    if status == "succeeded"
                    else "cancelled"
                    if status in {"waiting_input", "waiting_approval", "cancelled"}
                    else "failed",
                )
                return await journal.finish_invocation(
                    invocation.id, status, summary, artifact_ids=artifacts
                )

            invocation = await complete_cleanup(finalize())
        return self.result(invocation, selected.version_id)

    @staticmethod
    def result(invocation: Any, version_id: str) -> dict[str, Any]:
        return {
            "invocation_id": invocation.id,
            "workflow_version_id": version_id,
            "status": invocation.status,
            "summary": invocation.summary,
            "artifact_ids": invocation.artifact_ids,
            "invocation_url": "/api/v1/invocations/" + invocation.id,
        }
