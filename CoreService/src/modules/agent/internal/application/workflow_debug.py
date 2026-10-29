"""Inspect retained native state and atomically enqueue one debugger super-step."""

from typing import Any

from langgraph.types import StateSnapshot
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import CheckpointRef, Run
from zeekagent.domain.workflow_debug import (
    Breakpoint,
    BreakpointSet,
    BreakpointsUpdate,
    DebugState,
    DebugStep,
)
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.internal.application.run_continuations import RunContinuationService
from zeekagent.modules.agent.internal.application.workflow_versions import WorkflowVersionService
from zeekagent.modules.agent.internal.runtime.workflow_kernel import CompiledWorkflow
from zeekagent.modules.storage.api.continuation_tables import run_continuations
from zeekagent.modules.storage.api.debug_tables import workflow_debug
from zeekagent.modules.storage.api.run_repository import run_record, run_row
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


def public_values(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[redacted]"
            if any(
                word in key.casefold()
                for word in (
                    "password",
                    "secret",
                    "token",
                    "credential",
                    "authorization",
                    "api_key",
                    "apikey",
                )
            )
            else public_values(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [public_values(item) for item in value]
    return value


class WorkflowDebugService:
    def __init__(self, runs: RunService, versions: WorkflowVersionService, saver: Any) -> None:
        self.runs, self.versions, self.saver = runs, versions, saver
        self.database = runs.database

    async def binding(self, run_id: str) -> tuple[Run, Any, Any]:
        run = await self.runs.get(run_id)
        configuration = await self.runs.configuration(run_id)
        binding = configuration.workflow
        if binding is None:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "This run has no workflow debugger.", 422)
        version, dependencies = await self.versions.repository.get(
            binding.workflow_id, binding.version_id
        )
        return run, version, dependencies

    async def breakpoints(self, run_id: str) -> BreakpointSet:
        _, version, _ = await self.binding(run_id)
        binding = (await self.runs.configuration(run_id)).workflow
        assert binding is not None
        default = BreakpointSet(
            breakpoints=[Breakpoint(graph_path=[], node_id=version.document.entry, when="before")]
            if binding.debug
            else []
        )
        async with self.database.transaction() as transaction:
            await transaction.connection.execute(
                insert(workflow_debug)
                .values(run_id=run_id, snapshot_json=default.model_dump(mode="json"))
                .on_conflict_do_nothing(index_elements=[workflow_debug.c.run_id])
            )
            value = await transaction.connection.scalar(
                select(workflow_debug.c.snapshot_json).where(workflow_debug.c.run_id == run_id)
            )
        return BreakpointSet.model_validate(value)

    async def replace(
        self, run_id: str, request: BreakpointsUpdate, version: int, key: str
    ) -> MutationResult:
        _, root, _ = await self.binding(run_id)
        await self.breakpoints(run_id)
        registry = await self.versions.repository.closure(
            root, self.versions.factory.max_depth, self.versions.factory.max_items
        )
        identities = set()
        for point in request.breakpoints:
            current = root
            for name in point.graph_path:
                children = registry[current.id][1].subgraphs
                if name not in children:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "Breakpoints require a declared subgraph path.",
                        422,
                    )
                current = children[name]
            identity = (tuple(point.graph_path), point.node_id, point.when)
            if point.node_id not in current.document.nodes or identity in identities:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "A breakpoint node is missing or duplicated.", 422
                )
            identities.add(identity)

        async def replace(transaction: Transaction) -> MutationResult:
            run = run_record(await run_row(transaction.connection, run_id))
            if run.status not in {
                "paused",
                "waiting_input",
                "waiting_approval",
                "queued",
                "recovery_required",
            }:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Pause the workflow before changing breakpoints.",
                    409,
                )
            value = await transaction.connection.scalar(
                select(workflow_debug.c.snapshot_json).where(workflow_debug.c.run_id == run_id)
            )
            current = BreakpointSet.model_validate(value)
            if current.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The breakpoint version changed.", 412
                )
            result = BreakpointSet(version=version + 1, breakpoints=request.breakpoints)
            await transaction.connection.execute(
                update(workflow_debug)
                .where(workflow_debug.c.run_id == run_id)
                .values(snapshot_json=result.model_dump(mode="json"))
            )
            return MutationResult(
                status_code=200,
                body=result.model_dump(mode="json"),
                headers={"ETag": f'"{result.version}"'},
            )

        return await self.database.mutate(
            "PUT",
            f"/api/v1/runs/{run_id}/debug/breakpoints",
            key,
            request.model_dump(mode="json"),
            replace,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def inspect(
        self, run_id: str, graph_path: list[str], checkpoint_id: str | None
    ) -> DebugState:
        run, version, dependencies = await self.binding(run_id)
        if run.checkpoint_ref is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "No workflow checkpoint has been captured.", 404
            )
        kernel = await self.versions.factory.build(
            version.document, dependencies, version.id, checkpointer=self.saver
        )
        config: Any = {
            "configurable": {
                "thread_id": run.thread_id,
                "checkpoint_id": checkpoint_id or run.checkpoint_ref.checkpoint_id,
            }
        }
        state = await kernel.graph.aget_state(config, subgraphs=True)
        if not state.values or state.values.get("run_id") != run.id:
            raise ServiceError(
                ErrorCode.CHECKPOINT_EXPIRED,
                "The requested workflow checkpoint is unavailable.",
                410,
            )
        for name in graph_path:
            native = kernel.node_names.get(name)
            completion = kernel.completion_names.get(name)
            tasks = [
                task
                for task in state.tasks
                if task.name in {native, completion} and isinstance(task.state, StateSnapshot)
            ]
            if name not in dependencies.subgraphs or len(tasks) != 1:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND,
                    "The declared subgraph has no retained state at this boundary.",
                    404,
                )
            version = dependencies.subgraphs[name]
            version, dependencies = await self.versions.repository.get(
                version.workflow_id, version.id
            )
            nested = tasks[0].state
            assert isinstance(nested, StateSnapshot)
            state = nested
            kernel = await self.versions.factory.build(
                version.document, dependencies, version.id, checkpointer=self.saver
            )
        return self.project(run, kernel, state)

    @staticmethod
    def project(run: Run, kernel: CompiledWorkflow, state: StateSnapshot) -> DebugState:
        config = state.config["configurable"]
        reference = CheckpointRef(
            thread_id=run.thread_id,
            checkpoint_ns=config.get("checkpoint_ns", ""),
            checkpoint_id=config["checkpoint_id"],
            graph_version=run.graph_version,
            config_digest=run.config_digest,
        )
        names = {
            native: name
            for mapping in (kernel.node_names, kernel.completion_names)
            for name, native in mapping.items()
        }
        return DebugState(
            checkpoint_ref=reference,
            superstep=max(0, (state.metadata or {}).get("step", 0)),
            next_nodes=[names.get(name, name) for name in state.next],
            values=public_values(kernel.nodes.project(dict(state.values))),
            editable_fields=[
                name
                for name in kernel.nodes.fields
                if name not in kernel.nodes.bindings.document.reducers
                or kernel.nodes.bindings.document.reducers[name].kind == "replace"
            ],
            debug_capabilities=["state", "step", "node_breakpoints", "update"],
        )

    async def step(self, run_id: str, request: DebugStep, version: int, key: str) -> MutationResult:
        await self.binding(run_id)
        if version != request.expected_version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        config: Any = {
            "configurable": {
                "thread_id": request.checkpoint_ref.thread_id,
                "checkpoint_ns": request.checkpoint_ref.checkpoint_ns,
                "checkpoint_id": request.checkpoint_ref.checkpoint_id,
            }
        }
        saved = await self.saver.aget_tuple(config)

        async def step(transaction: Transaction) -> MutationResult:
            run = run_record(await run_row(transaction.connection, run_id))
            if run.status != "paused":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Single-step execution requires a paused workflow.",
                    409,
                )
            result = await RunContinuationService(self.runs, self.saver)._admit(
                transaction,
                run_id,
                RunResume(**request.model_dump(), action="continue"),
                version,
                saved,
                False,
            )
            payload = await transaction.connection.scalar(
                select(run_continuations.c.payload).where(run_continuations.c.run_id == run_id)
            )
            assert isinstance(payload, dict)
            await transaction.connection.execute(
                update(run_continuations)
                .where(run_continuations.c.run_id == run_id)
                .values(payload={**payload, "workflow_step": True})
            )
            return result

        return await self.database.mutate(
            "POST",
            f"/api/v1/runs/{run_id}/debug/step",
            key,
            request.model_dump(mode="json"),
            step,
            semantic_headers={"If-Match": f'"{version}"'},
        )
