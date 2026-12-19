"""Standard development and continuation tools for authorized task scopes."""

import re
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import HumanMessage, ToolMessage

from zeekagent.builtin.agents import COORDINATION_TOOLS, MODULE_PIPELINE_CONTINUATION_TOOLS

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

CONTROL = frozenset(COORDINATION_TOOLS) - {"start_agent_task"}
ASSIGNMENT = re.compile(
    r"\b(delegate|delegation|sub[- ]?agents?|parallel (?:workers|agents))\b"
    r"|\u5b50\u4efb\u52a1|\u5b50\u667a\u80fd\u4f53|\u5b50\s*agent|\u59d4\u6d3e",
    re.I,
)


def select(
    source: "FileToolMiddleware",
    request: ModelRequest[Any],
    selected: set[str],
    recent: set[str],
    text: str,
    intent: dict[str, Any],
    names: set[str],
) -> None:
    config = source.configuration
    policy = config.harness
    assert policy is not None
    if not policy.single_agent:
        if (
            config.required_delegations
            or ASSIGNMENT.search(text)
            or (
                not policy.sim
                and (
                    config.execution_limit
                    or intent.get("intent") == "research"
                    or intent.get("complexity") == "complex"
                )
            )
        ):
            selected.add("start_agent_task")
        # Starting a specialist is independent of controlling an existing one.
        # Mail, recovery or an observed task immediately restores the continuation view.
        if (
            recent.intersection(COORDINATION_TOOLS)
            or config.required_delegations
            or (config.development_epoch or 0) > 1
            or any(
                (
                    isinstance(item, ToolMessage)
                    and item.name == "start_agent_task"
                    and item.status == "success"
                )
                or (
                    isinstance(item, HumanMessage)
                    and item.additional_kwargs.get("zeek_runtime_context")
                    in ("task_mail", "task_event")
                )
                for item in request.messages
            )
        ):
            selected.update(CONTROL)
        elif "start_agent_task" in selected:
            selected.add("get_agent_tasks")
        if source.has_module_pipeline or "configure_module_pipeline" in recent:
            selected.update(MODULE_PIPELINE_CONTINUATION_TOOLS)
    if not policy.sim:
        selected.add("run_validation")
        if config.skills:
            selected.add("use_skill")
