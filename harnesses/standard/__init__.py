"""Choose tools for standard development, including explicit worker coordination."""

import re

from zeekagent.harnesses.facts import SelectionFacts
from zeekagent.resources.agents import COORDINATION_TOOLS, MODULE_PIPELINE_CONTINUATION_TOOLS

CONTROL = frozenset(COORDINATION_TOOLS) - {"start_agent_task"}
ASSIGNMENT = re.compile(
    r"\b(delegate|delegation|sub[- ]?agents?|parallel (?:workers|agents))\b"
    r"|\u5b50\u4efb\u52a1|\u5b50\u667a\u80fd\u4f53|\u5b50\s*agent|\u59d4\u6d3e",
    re.I,
)


def select(facts: SelectionFacts, selected: set[str]) -> None:
    if (
        facts.needs_delegation
        or ASSIGNMENT.search(facts.text)
        or (not facts.policy.sim and (facts.managed or facts.specialist))
    ):
        selected.add("start_agent_task")
    if facts.continuing or facts.needs_delegation or facts.recent.intersection(COORDINATION_TOOLS):
        selected.update(CONTROL)
    elif "start_agent_task" in selected:
        selected.add("get_agent_tasks")
    if facts.pipeline or "configure_module_pipeline" in facts.recent:
        selected.update(MODULE_PIPELINE_CONTINUATION_TOOLS)
    if not facts.policy.sim:
        selected.add("run_validation")
        if facts.skills:
            selected.add("use_skill")
