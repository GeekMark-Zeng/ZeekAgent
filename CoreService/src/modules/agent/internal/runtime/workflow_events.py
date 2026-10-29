"""Project native task events into stable public workflow node progress records."""

from typing import Any

from langgraph.stream import ProtocolEvent, StreamTransformer
from langgraph.types import StateSnapshot

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
from zeekagent.modules.agent.internal.runtime.workflow_kernel import CompiledWorkflow
from zeekagent.modules.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


class WorkflowEvents:
    before_builtins = True

    def __init__(self, kernel: CompiledWorkflow, parent: FileToolMiddleware) -> None:
        self.kernel, self.parent = kernel, parent
        self.active: dict[str, dict[str, Any]] = {}
        self.root_scope: tuple[str, ...] | None = None
        self.inherited_records: set[str] = set()

    def __call__(self, scope: tuple[str, ...]) -> StreamTransformer:
        if self.root_scope is None:
            self.root_scope = scope
        return WorkflowTaskTransformer(scope, self)

    def locate(
        self, namespace: list[str], native_name: str
    ) -> tuple[CompiledWorkflow, list[str], str, str] | None:
        kernel = self.kernel
        path = []
        for segment in namespace:
            native = segment.split(":", 1)[0]
            logical = next(
                (name for name, value in kernel.node_names.items() if value == native), None
            )
            if logical not in kernel.children:
                return None
            path.append(logical)
            kernel = kernel.children[logical]
        for stage, names in [("execute", kernel.node_names), ("complete", kernel.completion_names)]:
            for name, native in names.items():
                if native == native_name:
                    return kernel, path, name, stage
        return None

    async def consume(self, event: ProtocolEvent, *, base_namespace: tuple[str, ...] = ()) -> None:
        if event["method"] != "tasks":
            return
        params = event["params"]
        data = params["data"]
        namespace = params["namespace"]
        if tuple(namespace[: len(base_namespace)]) != base_namespace:
            return
        found = self.locate(namespace[len(base_namespace) :], data["name"])
        if found is None:
            return
        kernel, path, name, stage = found
        identifier = data["id"]
        payload = {
            "workflow_version_id": kernel.version_id,
            "graph_path": path,
            "node_id": name,
            "native_task_id": identifier,
            "stage": stage,
        }
        if "result" not in data:
            self.active[identifier] = payload
            await self.record({**payload, "status": "started"})
            return
        self.active.pop(identifier, None)
        result = data.get("result") or {}
        outcome = result.get(kernel.nodes.outcomes[name], {}) if isinstance(result, dict) else {}
        status = (
            "failed"
            if data.get("error") or outcome.get("status") == "failed"
            else "waiting"
            if data.get("interrupts")
            else "completed"
        )
        await self.record({**payload, "status": status})

    async def record(self, payload: dict[str, Any]) -> None:
        run = self.parent.run

        async def append(transaction: Transaction) -> MutationResult:
            invocation = await get_invocation(
                transaction.connection, self.parent.observer.invocation_id
            )
            await execution_event(
                transaction,
                run,
                invocation,
                "workflow.node",
                payload,
                attempt_id=self.parent.observer.parent_attempt_id,
            )
            return MutationResult(status_code=200)

        try:
            await self.parent.journal.database.mutate(
                "POST",
                f"/internal/runs/{run.id}/workflow-events",
                content_digest([run.generation, payload]),
                payload,
                append,
            )
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Workflow progress was not saved; reconcile its checkpoint before continuing.",
                409,
                details={"recovery_required": True},
            ) from error

    async def finalize(self, status: str) -> None:
        for payload in self.active.values():
            await self.record({**payload, "status": status})
        self.active.clear()

    async def reconcile(self, state: StateSnapshot) -> None:
        await self.reconcile_records(state.values.get("workflow_records", {}))

    async def reconcile_records(self, records: dict[str, Any]) -> None:
        for identifier, record in records.items():
            if identifier in self.inherited_records:
                continue
            await self.record(
                {
                    "workflow_version_id": self.kernel.version_id,
                    "graph_path": [],
                    "node_id": record["node_id"],
                    "native_task_id": identifier,
                    "stage": "complete",
                    "status": "completed",
                }
            )


class WorkflowTaskTransformer(StreamTransformer):
    before_builtins = True
    required_stream_modes = ("tasks",)

    def __init__(self, scope: tuple[str, ...], events: WorkflowEvents) -> None:
        super().__init__(scope)
        self.events = events

    def init(self) -> dict[str, Any]:
        return {}

    async def aprocess(self, event: ProtocolEvent) -> bool:
        if self.scope == self.events.root_scope:
            await self.events.consume(event, base_namespace=self.scope)
        return True
