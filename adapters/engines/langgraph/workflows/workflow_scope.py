"""Intersect explicit workflow file effects with existing task and ownership policies."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.task_constraints import FileEffect, WriteScope

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class CoordinatorReadView(TaskReadView):
    """Freeze inputs; refresh only centrally applied files admitted to this coordinator."""

    def refresh(self, control: CaptureControl) -> None:
        super().refresh(control)
        for path in self.owned_paths:
            control.check()
            source, destination = self.workspace.target(path), self.files.target(path)
            if source.exists():
                data = self.workspace.bytes(path, control)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            elif destination.exists():
                destination.unlink()


def require_node_path(tools: "FileToolMiddleware", path: str, effect: FileEffect) -> None:
    configuration = tools.configuration
    if not configuration.workflow_parent:
        return
    scope = configuration.workflow_write_scope
    if (
        not configuration.execution_scope_id
        or scope is None
        or not WriteScope.model_validate(scope).permits(path, effect, fold_exclusions=True)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The file effect is outside this workflow node's explicit write scope.",
            403,
            details={"reason": "workflow_write_scope", "path": path, "effect": effect},
        )


async def reserve_node_scope(tools: "FileToolMiddleware") -> None:
    configuration = tools.configuration
    if not configuration.workflow_write_scope:
        return
    if tools.files is None or configuration.development_id is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "A writable Agent node requires a development.", 403
        )
    from zeekagent.adapters.storage.api.development_files import reserve_paths

    scope = WriteScope.model_validate(configuration.workflow_write_scope)
    async with tools.file_lock:
        async with tools.journal.database.transaction() as transaction:
            await reserve_paths(
                transaction.connection,
                configuration.development_id,
                tools.files.root,
                [item.path for item in scope.allow],
                "workflow:" + str(configuration.execution_scope_id),
            )


def guard_node_effect(tools: "FileToolMiddleware", name: str, arguments: dict[str, Any]) -> None:
    if not tools.configuration.workflow_parent or name not in {
        "write_file",
        "edit_file",
        "delete_file",
    }:
        return
    path = str(arguments.get("path", ""))
    effect: FileEffect = (
        "delete"
        if name == "delete_file"
        else "write"
        if tools.files is not None and tools.files.target(path).exists()
        else "create"
    )
    require_node_path(tools, path, effect)
