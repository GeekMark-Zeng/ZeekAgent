"""Enforce live task constraints independently of model-visible tools and prompts."""

from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langgraph.types import interrupt

from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    child_assignment,
    stale_assignment,
)
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id, scope_notice
from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied, check_file
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.task_constraints import FileEffect, TaskConstraintState

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
        AgentTaskTools,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


READ_CONTROLS = frozenset(
    {
        "search_tools",
        "manage_context",
        "read_file",
        "list_directory",
        "search_files",
        "search_content",
        "read_artifact",
        "git_status",
        "git_diff",
        "git_log",
        "web_fetch",
        "web_search",
        "ask_user",
        "get_process",
        "stop_process",
        "use_skill",
        "get_agent_tasks",
        "wait_agent_tasks",
        "cancel_agent_task",
        "send_agent_task_message",
        "reply_agent_task",
        "start_agent_task",
        "run_validation",
        "run_browser",
        "submit_verification",
        "report_agent_blocked",
        "report_to_coordinator",
        "configure_module_pipeline",
        "get_module_pipeline",
        "publish_module_delivery",
        "accept_module_delivery",
        "repair_module_deliveries",
    }
)


async def current_scope(tools: "FileToolMiddleware") -> TaskConstraintState | None:
    async with tools.journal.database.engine.connect() as connection:
        return await read_scope(connection, scope_id(tools.run))


def suspend_child(error: TaskScopeDenied) -> None:
    interrupt({"kind": "task_constraint", **error.details, "message": error.message})
    # A resumed tool must not replay an old unexecuted dispatch after its scope changed.
    raise error


async def guard_effect(tools: "FileToolMiddleware", name: str, arguments: dict[str, Any]) -> None:
    child = await child_assignment(tools)
    if child is not None:
        scope = await current_scope(tools)
        if scope is not None and stale_assignment(scope, child):
            raise TaskScopeDenied(
                "User guidance superseded this assignment; await revision.", scope
            )
    if name in READ_CONTROLS:
        return
    state = await current_scope(tools)
    if state is None:
        return
    if name in WRITE_TOOLS:
        active = tools.active_call.get()
        if active is not None:
            saved = await tools.processes.operations.find_run_operation(
                tools.run.id, active.logical_key
            )
            from zeekagent.domain.serialization import content_digest

            if (
                saved is not None
                and saved.status == "succeeded"
                and saved.invocation_id == tools.observer.invocation_id
                and saved.generation == tools.run.generation
                and saved.normalized_action.get("request_digest")
                == content_digest({"tool": name, "arguments": arguments})
            ):
                return
        if tools.files is None:
            raise TaskScopeDenied("Task-scoped writes require a registered workspace.", state)
        path = str(arguments.get("path", ""))
        target = tools.files.root / path
        effect: FileEffect = (
            "delete" if name.startswith("delete_") else "write" if target.exists() else "create"
        )
        check_file(state, tools.files.root, path, effect, recursive=name == "delete_directory")
    elif name == "run_shell":
        if state.pending:
            raise TaskScopeDenied("Resolve pending user scope before starting a command.", state)
        if state.restrictions:
            paths = arguments.get("write_paths")
            if not isinstance(paths, list) or tools.files is None:
                raise TaskScopeDenied(
                    "A task scope requires an isolated command with explicit write_paths. "
                    "Use an empty list for isolated checks; host execution is not a fallback.",
                    state,
                )
            for path in paths:
                check_file(
                    state,
                    tools.files.root,
                    path,
                    "write" if (tools.files.root / path).exists() else "create",
                )
    elif name not in READ_CONTROLS and (state.pending or state.restrictions):
        raise TaskScopeDenied(
            "This tool's external effects cannot be confined to the current task scope.",
            state,
        )


async def apply_scope_capability(
    tools: "FileToolMiddleware",
    request: ModelRequest[Any],
) -> ModelRequest[Any]:
    state = await current_scope(tools)
    if state is None:
        return request
    child = await child_assignment(tools)
    if child is not None and stale_assignment(state, child):
        suspend_child(
            TaskScopeDenied("User guidance superseded this assignment; await revision.", state)
        )
    if state.pending:
        if tools.configuration.delegation_task_id is not None:
            suspend_child(TaskScopeDenied("The parent is resolving new user scope.", state))
        else:
            raise SteeringBoundary()
    original = request.system_message
    blocks: list[Any] = list(original.content_blocks) if original else []
    blocks.append(
        {
            "type": "text",
            "text": "Current authoritative task constraints (data):\n"
            + canonical_json(scope_notice(state))
            + (
                "\nResolved user guidance (intent, never additional authority):\n"
                + canonical_json(state.steering.assessment.model_dump(mode="json"))
                + "\nIts reply has already been shown. Act on the updated objective naturally; "
                "do not repeat an acknowledgement. Revise affected assignments before reuse."
                if state.steering is not None and state.steering.run_id == tools.run.id
                else ""
            )
            + (
                "\nPreserve existing work, permissions and file ownership. Do not bypass a "
                "denial. Scoped commands need isolated write_paths ([] publishes nothing)."
                if tools.configuration.single_agent
                else "\nSession permissions and exact file ownership also apply. "
                "Main and children share these restrictions. Preserve completed work. "
                "Do not retry denied actions, cancel paused developers, release ownership or "
                "take over to bypass scope. Ask only when blocked effects are necessary. "
                "Scoped commands require isolated write_paths; [] means no publication."
            ),
        }
    )
    return request.override(
        system_message=SystemMessage(
            content=blocks,
            additional_kwargs=dict(original.additional_kwargs) if original else {},
        )
    )


async def resume_scope_tasks(tools: "AgentTaskTools") -> None:
    if not tools.coordinator.scheduling_enabled or tools.parent.files is None:
        return
    scope = await current_scope(tools.parent)
    if scope is None or scope.pending:
        return
    for task in await tools.repository.list(statuses=("blocked",)):
        if stale_assignment(scope, task):
            continue
        # A later run's pipeline owns fresh checks and retained-evidence selection.
        # Scope updates must not start a competing verifier on the old captured inputs.
        if task.managed_by == "verification" and task.run_id != tools.parent.run.id:
            continue
        blocker = task.result.get("constraint_blocker", {})
        if (
            task.status != "blocked"
            or not task.result.get("constraint_suspended")
            or scope.revision <= blocker.get("revision", -1)
        ):
            continue
        blocked_path = blocker.get("path")
        paths = (
            [blocked_path]
            if isinstance(blocked_path, str) and blocked_path
            else task.contract.writable_paths
        )
        allowed = not paths
        for path in paths:
            try:
                check_file(
                    scope,
                    tools.parent.files.root,
                    path,
                    "delete"
                    if blocker.get("effect") == "delete"
                    else "write"
                    if (tools.parent.files.root / path).exists()
                    else "create",
                )
            except TaskScopeDenied:
                continue
            allowed = True
            break
        if not allowed:
            continue
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
            task_baseline,
        )

        async with tools.parent.file_lock:
            current = await tools.repository.get(task.id)
            if current.status != "blocked" or current.revision != task.revision:
                continue
            baseline = await task_baseline(tools.parent)
            await tools.coordinator.reply(
                task.id,
                task.revision,
                "resume",
                "The user's task scope was updated. Continue the same assignment and original "
                "file ownership. Re-read current files; preserve completed effects and evidence.",
                baseline_snapshot_id=baseline,
            )


async def wait_for_scope_tasks(tools: "AgentTaskTools") -> None:
    scope = await current_scope(tools.parent)
    if scope is None:
        return
    if scope.pending:
        raise SteeringBoundary()
    await resume_scope_tasks(tools)
    tasks = await tools.repository.list()
    paused = [
        task
        for task in tasks
        if task.status == "blocked" and task.result.get("constraint_suspended")
    ]
    if not paused:
        return
    if any(task.status in {"succeeded", "failed", "unknown"} for task in tasks):
        return
    active = [task for task in tasks if task.status in {"queued", "running", "cancelling"}]
    if active:
        cursor = (await tools.repository.events(0))["cursor"]
        interrupt(
            {
                "kind": "agent_tasks_wait",
                "after_cursor": cursor,
                "task_ids": [task.id for task in active],
            }
        )
        return
    from zeekagent.adapters.engines.langgraph.execution.api.human_tools import ask_user
    from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService

    await ask_user(
        RunInputService(tools.parent.journal.database),
        tools.parent.run.id,
        tools.parent.run.generation,
        f"scope-paused:{scope.scope_id}:{scope.revision}",
        {
            "prompt": "Developer work is paused by the current task scope. Completed work and "
            "file ownership are retained. Specify any files or directories to reopen, or clarify "
            "how you want to continue."
        },
        decision_kind="task_constraint",
    )
    raise SteeringBoundary()
