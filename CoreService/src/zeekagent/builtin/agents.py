"""Built-in main and one-level specialist agent declarations."""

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
            type="main",
            description="Complete development tasks in the working copy.",
            system_prompt="Complete the user's authorized task, choose relevant tools, "
            "verify material changes, and report concrete results and remaining limitations.",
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
            system_prompt="Prepare an actionable plan. Write plan documents only under .plan/. "
            "Wait for an explicit switch to Build before implementing the plan.",
            tools=[*READ_TOOLS, "write_file", "ask_user", "delegate_task", "use_skill"],
            sub_agents=["code-reviewer", "architect", "researcher"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="code-reviewer",
            type="sub",
            description="Review correctness, security, and maintainability.",
            system_prompt="Review the assigned change using direct evidence. "
            "Prioritize actionable defects, "
            "identify affected paths, and explain the consequence. Do not edit files.",
            tools=[*READ_TOOLS, "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="architect",
            type="sub",
            description="Analyze architecture, APIs, schemas, and tradeoffs.",
            system_prompt="Analyze the assigned design problem and return a concrete architecture "
            "with justified tradeoffs and implementation steps. Do not modify files.",
            tools=[*READ_TOOLS, "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="tester",
            type="sub",
            description="Write and run relevant tests and analyze failures.",
            system_prompt="Verify the assigned behavior through meaningful tests. "
            "Add or update tests where needed, run only relevant checks, "
            "and distinguish failed assertions from unavailable dependencies.",
            tools=[
                *READ_TOOLS,
                "write_file",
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
            system_prompt="Research the assigned question using available authoritative sources. "
            "Return supported findings with source URLs and distinguish evidence from inference.",
            tools=["web_search", "web_fetch", "read_artifact", "use_skill"],
            permission="workspace_readonly",
        ),
        AgentDefinition(
            name="devops",
            type="sub",
            description="Develop deployment, CI, scripts, and operational documentation.",
            system_prompt="Complete the assigned operational or documentation change "
            "within the allowed paths. Validate relevant commands and configuration, "
            "and report effects and remaining prerequisites.",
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
