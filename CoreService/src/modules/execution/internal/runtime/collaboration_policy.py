"""Enforce frozen collaboration boundaries independently of prompts and live role names."""

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration

READ_TOOLS = frozenset(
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
        "web_search",
        "web_fetch",
        "fetch_url",
        "use_skill",
        "search_memory",
        "read_memory",
        "run_validation",
        "run_browser",
        "report_agent_blocked",
        "publish_module_delivery",
    }
)
WRITE_TOOLS = frozenset({"write_file", "edit_file", "delete_file"})
COORDINATION_TOOLS = frozenset(
    {
        "start_agent_task",
        "get_agent_tasks",
        "wait_agent_tasks",
        "reply_agent_task",
        "cancel_agent_task",
        "send_agent_task_message",
    }
)


def workflow_coordination_allowed(configuration: RunConfiguration, tool: str) -> bool:
    """Recognize a workflow main node without granting delegation to admitted workers."""
    if (
        not getattr(configuration, "workflow_parent", False)
        or configuration.task_binding is not None
        or configuration.delegation_task_id is not None
        or tool not in COORDINATION_TOOLS
    ):
        return False
    definition = configuration.execution_definition
    return definition is not None and definition.type == "main"


def check_collaboration_tool(configuration: RunConfiguration, tool: str) -> None:
    """Apply the root policy to all child dispatch paths, including workflow agent nodes."""
    if not configuration.task_scope_required:
        return
    is_child = (
        configuration.parent_agent_binding is not None
        or configuration.delegation_task_id is not None
        or bool(configuration.ancestor_agent_bindings)
    )
    if not is_child:
        return
    if workflow_coordination_allowed(configuration, tool):
        return
    if (
        configuration.workflow_parent
        and configuration.execution_scope_id
        and configuration.workflow_write_scope is not None
        and tool in WRITE_TOOLS
    ):
        return
    if tool in READ_TOOLS:
        return
    if (
        configuration.task_scope_required
        and configuration.delegation_task_id is not None
        and configuration.delegation_epoch is not None
        and configuration.delegated_write_paths
        and "." not in configuration.delegated_write_paths
        and tool in WRITE_TOOLS
    ):
        # The file tool performs the durable ownership, fencing and exact-path checks.
        return
    raise ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This collaboration assignment does not permit the requested side effect. "
        "Use the assigned file tools or isolated validation; "
        "return missing scope to the coordinator.",
        403,
        details={"reason": "collaboration_tool_scope", "tool": tool},
    )
