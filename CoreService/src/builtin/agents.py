"""Built-in main and one-level specialist agent declarations."""

from zeekagent.builtin.build_mode_prompts import READ_ONLY_VALIDATION, build_mode_prompt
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
COORDINATION_TOOLS = [
    "start_agent_task",
    "get_agent_tasks",
    "wait_agent_tasks",
    "reply_agent_task",
    "cancel_agent_task",
    "send_agent_task_message",
]


def definitions() -> dict[str, AgentDefinition]:
    declarations = [
        AgentDefinition(
            name="deepbuild",
            permission="full",
            type="main",
            description="Implement in depth with one main writer and read-only specialists.",
            system_prompt=build_mode_prompt("deepbuild"),
            collaboration_mode="deepbuild",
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
                "run_validation",
                "get_agent_tasks",
                "reply_agent_task",
                "wait_agent_tasks",
                "cancel_agent_task",
            ],
            sub_agents=["researcher", "tester", "code-reviewer"],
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
            system_prompt=role_prompt("tester") + "\n\n" + READ_ONLY_VALIDATION.strip(),
            tools=[
                *READ_TOOLS,
                "write_file",
                "edit_file",
                "delete_file",
                "run_shell",
                "run_validation",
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
    build = declarations[0]
    implementation_tools = [
        name for name in build.tools if name not in {*COORDINATION_TOOLS, "run_validation"}
    ]
    declarations.extend(
        [
            build.model_copy(
                update={
                    "name": "ultrabuild",
                    "description": (
                        "Implement with adaptive parallel development and coordinated verification."
                    ),
                    "system_prompt": build_mode_prompt("ultrabuild"),
                    "collaboration_mode": "ultrabuild",
                    "tools": [
                        *implementation_tools,
                        *COORDINATION_TOOLS,
                        "report_agent_blocked",
                        "run_validation",
                    ],
                    "sub_agents": [
                        "code-reviewer",
                        "architect",
                        "tester",
                        "researcher",
                        "developer",
                    ],
                }
            ),
            AgentDefinition(
                name="developer",
                type="sub",
                permission="full",
                description="Implement one bounded task within exact owned files.",
                system_prompt=build_mode_prompt("developer"),
                tools=[
                    *(tool for tool in READ_TOOLS if tool != "git_log"),
                    "write_file",
                    "edit_file",
                    "delete_file",
                    "use_skill",
                    "report_agent_blocked",
                    "run_validation",
                ],
            ),
        ]
    )
    return {item.name: item.model_copy(update={"skills": ["*"]}) for item in declarations}
