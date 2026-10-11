"""Built-in main and one-level specialist agent declarations."""

from zeekagent.builtin.coding_prompts import role_prompt
from zeekagent.domain.agents import AgentDefinition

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
SUB_AGENTS = ["code-reviewer", "architect", "tester", "researcher", "devops"]


def definitions() -> dict[str, AgentDefinition]:
    declarations = [
        AgentDefinition(
            name="build",
            permission="full",
            type="main",
            description="Complete development tasks in the workspace.",
            system_prompt=role_prompt("build"),
            tools=[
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
                "delegate_task",
                "use_skill",
                "run_workflow",
                "remember_memory",
                "mcp:*",
            ],
            sub_agents=SUB_AGENTS,
        ),
        AgentDefinition(
            name="plan",
            type="main",
            description="Analyze requirements and produce an actionable plan.",
            system_prompt=role_prompt("plan"),
            tools=[*READ_TOOLS, "write_file", "ask_user", "delegate_task", "use_skill"],
            sub_agents=["code-reviewer", "architect", "researcher"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="code-reviewer",
            type="sub",
            description="Review correctness, security, and maintainability.",
            system_prompt=role_prompt("code-reviewer"),
            tools=[*READ_TOOLS, "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="architect",
            type="sub",
            description="Analyze architecture, APIs, schemas, and tradeoffs.",
            system_prompt=role_prompt("architect"),
            tools=[*READ_TOOLS, "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="tester",
            permission="full",
            type="sub",
            description="Write and run relevant tests and analyze failures.",
            system_prompt=role_prompt("tester"),
            tools=[
                *READ_TOOLS,
                "write_file",
                "edit_file",
                "delete_file",
                "run_shell",
                "get_process",
                "stop_process",
                "use_skill",
            ],
        ),
        AgentDefinition(
            name="researcher",
            type="sub",
            description="Research official documentation and compare approaches.",
            system_prompt=role_prompt("researcher"),
            tools=["web_search", "web_fetch", "read_artifact", "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="devops",
            permission="full",
            type="sub",
            description="Develop deployment, CI, scripts, and operational documentation.",
            system_prompt=role_prompt("devops"),
            tools=[
                *READ_TOOLS,
                "write_file",
                "edit_file",
                "run_shell",
                "get_process",
                "stop_process",
                "use_skill",
            ],
        ),
    ]
    return {item.name: item.model_copy(update={"skills": ["*"]}) for item in declarations}
