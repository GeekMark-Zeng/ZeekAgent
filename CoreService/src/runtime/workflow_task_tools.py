"""Expose the same durable task service to an authorized workflow main-agent node."""

from typing import TYPE_CHECKING, Any

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.runtime.agent_task_tools import (
    TaskCancelInput,
    TaskListInput,
    TaskMessageInput,
    TaskReplyInput,
    TaskWaitInput,
)
from zeekagent.runtime.tool_contracts import create_runtime_tool

if TYPE_CHECKING:
    from zeekagent.runtime.agent_task_tools import AgentTaskTools
    from zeekagent.runtime.file_tools import FileToolMiddleware


def register_workflow_tasks(tools: "FileToolMiddleware", tasks: "AgentTaskTools") -> None:
    async def start(call: FileMutationCall, arguments: dict[str, Any]) -> dict[str, Any]:
        return await tasks.start(call, arguments, execution_parent=tools)

    for name, schema, method in (
        ("start_agent_task", AgentTaskContract, start),
        ("get_agent_tasks", TaskListInput, tasks.get),
        ("wait_agent_tasks", TaskWaitInput, tasks.wait),
        ("reply_agent_task", TaskReplyInput, tasks.reply),
        ("cancel_agent_task", TaskCancelInput, tasks.cancel),
        ("send_agent_task_message", TaskMessageInput, tasks.send_message),
    ):
        if any(
            limit.allowed_tools is not None and name not in limit.allowed_tools
            for limit in tools.frozen.limits("workflow node")
        ):
            continue
        tools.external[name] = method
        if not any(tool.name == name for tool in tools.tools):
            tools.tools.append(
                create_runtime_tool(
                    coroutine=tools.executor(name),
                    name=name,
                    description="Coordinate a bounded durable task using the shared task service. "
                    "Workflow ancestors, source reductions, exact file ownership "
                    "and task scope apply.",
                    args_schema=schema,
                )
            )
