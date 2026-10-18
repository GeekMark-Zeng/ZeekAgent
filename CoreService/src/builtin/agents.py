"""Built-in main modes; worker responsibilities are admitted task contracts."""

from typing import Literal

from zeekagent.builtin.build_mode_prompts import build_mode_prompt
from zeekagent.domain.agents import AgentDefinition, DelegationPolicy

READ_TOOLS = [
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
        "report_agent_blocked",
        *COORDINATION_TOOLS,
    ]
    modes: tuple[Literal["deepbuild", "ultrabuild"], ...] = ("deepbuild", "ultrabuild")
    return {
        mode: AgentDefinition(
            name=mode,
            permission="full",
            type="main",
            description=(
                "Implement with one main writer and bounded read-only tasks."
                if mode == "deepbuild"
                else "Deliver verified changes with adaptive parallel tasks "
                "and controlled integration."
            ),
            system_prompt=build_mode_prompt(mode),
            collaboration_mode=mode,
            tools=[
                *common,
                *(
                    MODULE_PIPELINE_TOOLS
                    if mode == "ultrabuild"
                    else MODULE_PIPELINE_CONTINUATION_TOOLS
                ),
            ],
            skills=["*"],
            delegation=DelegationPolicy(enabled=True),
        )
        for mode in modes
    }
