"""One built-in main agent; worker responsibilities are admitted task contracts."""

from zeekagent.domain.agents import AgentDefinition, DelegationPolicy
from zeekagent.resources.prompts.execution_prompt import execution_prompt

READ_TOOLS = [
    "search_tools",
    "manage_context",
    "read_file",
    "list_directory",
    "search_files",
    "search_content",
    "git_status",
    "git_diff",
    "git_log",
    "web_search",
    "web_fetch",
    "read_artifact",
    "list_handoffs",
    "read_handoff",
]
COORDINATION_TOOLS = [
    "start_agent_task",
    "get_agent_tasks",
    "wait_agent_tasks",
    "reply_agent_task",
    "cancel_agent_task",
    "send_agent_task_message",
]
MODULE_PIPELINE_CONTINUATION_TOOLS = [
    "get_module_pipeline",
    "publish_module_delivery",
    "accept_module_delivery",
    "repair_module_deliveries",
]
MODULE_PIPELINE_TOOLS = ["configure_module_pipeline", *MODULE_PIPELINE_CONTINUATION_TOOLS]


def definitions() -> dict[str, AgentDefinition]:
    common = [
        *READ_TOOLS,
        "write_file",
        "edit_file",
        "delete_file",
        "delete_directory",
        "git_commit",
        "git_push",
        "git_pull",
        "run_shell",
        "get_process",
        "stop_process",
        "ask_user",
        "use_skill",
        "run_workflow",
        "remember_memory",
        "mcp:*",
        "run_validation",
        "run_browser",
        "submit_verification",
        "report_agent_blocked",
        "report_to_coordinator",
        *COORDINATION_TOOLS,
    ]
    return {
        "zeekagent": AgentDefinition(
            name="zeekagent",
            permission="full",
            type="main",
            description="Deliver verified changes with adaptive parallel tasks "
            "and controlled integration.",
            system_prompt=execution_prompt(),
            tools=[*common, *MODULE_PIPELINE_TOOLS],
            skills=["*"],
            delegation=DelegationPolicy(enabled=True),
        )
    }
