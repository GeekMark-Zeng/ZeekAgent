"""A node-local view of the existing scheduler, without a second task system."""

from typing import Any

from langgraph.types import interrupt

from zeekagent.domain.agent_tasks import AgentTask, needs_task_acceptance
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.agent.internal.runtime.agent_task_tools import (
    AgentTaskTools,
    TaskWaitInput,
    list_task_views,
    task_view,
)
from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
from zeekagent.modules.execution.api.file_mutations import FileMutationCall
from zeekagent.modules.storage.api.agent_task_repository import AgentTaskRepository


class ScopedTaskRepository(AgentTaskRepository):
    def __init__(self, source: AgentTaskRepository, parent_id: str) -> None:
        super().__init__(source.database, source.development_id)
        self.parent_id = parent_id

    def includes(self, task: AgentTask) -> bool:
        return (task.execution_binding or {}).get("parent_invocation_id") == self.parent_id

    async def get(self, identifier: str) -> AgentTask:
        task = await super().get(identifier)
        if not self.includes(task):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The task belongs to another Agent scope.", 403
            )
        return task

    async def list(self) -> list[AgentTask]:
        return [task for task in await super().list() if self.includes(task)]

    async def events(
        self,
        after: int,
        *,
        actionable: bool = False,
        limit: int = 256,
        run_id: str | None = None,
        generation: int | None = None,
    ) -> dict[str, Any]:
        page = await super().events(
            after, actionable=actionable, limit=limit, run_id=run_id, generation=generation
        )
        identifiers = {task.id for task in await self.list()}
        return {
            **page,
            "events": [item for item in page["events"] if item.get("task_id") in identifiers],
        }


class AgentTaskScope:
    def __init__(self, source: AgentTaskTools, parent: FileToolMiddleware) -> None:
        self.source, self.parent = source, parent
        self.repository = ScopedTaskRepository(source.repository, parent.observer.invocation_id)
        self.coordinator = source.coordinator
        self.module_pipeline = self

    async def final_summary(self) -> None:
        # A node cannot satisfy its obligation with a sibling or root module report.
        return None

    async def start(
        self, call: FileMutationCall, arguments: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        for identifier in arguments.get("depends_on", []):
            await self.repository.get(identifier)
        if "baseline_snapshot_id" not in kwargs and self.parent.read_view is not None:
            from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import (
                PipelineSnapshots,
            )

            current = await PipelineSnapshots(self.parent).capture()
            kwargs["baseline_snapshot_id"] = current["snapshot_id"] if current else None
        else:
            kwargs.setdefault(
                "baseline_snapshot_id", self.parent.configuration.baseline_snapshot_id
            )
        return await self.source.start(call, arguments, execution_parent=self.parent, **kwargs)

    async def get(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        return await list_task_views(self.repository, arguments)

    async def wait(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        request = TaskWaitInput.model_validate(arguments)
        page = await self.repository.events(request.after_cursor, actionable=True)
        status = await self.completion_status()
        if (
            request.timeout_seconds
            and not page["events"]
            and status["tasks"]
            and all(
                task["status"] in {"queued", "running", "cancelling"} for task in status["tasks"]
            )
        ):
            interrupt(
                {
                    "kind": "agent_tasks_wait",
                    "after_cursor": page["cursor"],
                    "task_ids": [task["task_id"] for task in status["tasks"]],
                }
            )
            return await self.repository.events(request.after_cursor, actionable=True)
        return {**page, **status}

    async def reply(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        await self.repository.get(arguments["task_id"])
        from zeekagent.modules.agent.internal.runtime.agent_task_tools import TaskReplyInput
        from zeekagent.modules.agent.internal.runtime.task_bindings import admit_artifact_inputs
        from zeekagent.modules.agent.internal.runtime.workflow_scope import require_node_path

        request = TaskReplyInput.model_validate(arguments)
        if request.contract_update is not None:
            await admit_artifact_inputs(self.parent, request.contract_update.input_artifact_ids)
        for path in arguments.get("writable_paths", []):
            require_node_path(
                self.parent,
                path,
                "write"
                if self.parent.files and self.parent.files.target(path).exists()
                else "create",
            )
        result = await self.source.reply(call, arguments)
        task = await self.repository.get(arguments["task_id"])
        if task.status == "accepted" and self.parent.read_view is not None:
            self.parent.read_view.owned_paths = tuple(
                dict.fromkeys(
                    [
                        *self.parent.read_view.owned_paths,
                        *task.contract.writable_paths,
                    ]
                )
            )
        return result

    async def cancel(self, call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        await self.repository.get(arguments["task_id"])
        return await self.source.cancel(call, arguments)

    async def send_message(
        self, call: FileMutationCall, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        await self.repository.get(arguments["task_id"])
        return await self.source.send_message(call, arguments)

    async def wait_result(self, identifier: str, **kwargs: Any) -> dict[str, Any]:
        await self.repository.get(identifier)
        return await self.source.wait_result(identifier, **kwargs)

    async def completion_status(self) -> dict[str, Any]:
        pending = [task for task in await self.repository.list() if needs_task_acceptance(task)]
        return {"complete": not pending, "tasks": [task_view(task) for task in pending]}

    async def barrier(self, *, include_verification: bool = True) -> None:
        pending = [
            task
            for task in await self.repository.list()
            if needs_task_acceptance(task)
            and (include_verification or task.managed_by != "verification")
        ]
        if pending:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "This Agent scope still has unsettled work. Progress is retained.",
                409,
            )

    async def close(self, *, cancelled: bool = True) -> None:
        if cancelled:
            for task in await self.repository.list():
                if task.status in {"queued", "running", "cancelling"}:
                    await self.coordinator.cancel(task.id, task.revision)
