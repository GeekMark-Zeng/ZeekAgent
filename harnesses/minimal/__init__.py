"""Defer capabilities that can be rediscovered from the same authorized catalog."""

import re

from zeekagent.harnesses.facts import SelectionFacts

SHELL = re.compile(
    r"\b(?:shell|bash|powershell|terminal|npm|pnpm|yarn|pip|make|cmake|cargo|docker|pytest)\b"
    r"|\b(?:run|execute|start|install|build|compile)\s+(?:the\s+)?(?:command|server|tests?|build|project|python\d*)\b"
    r"|\u547d\u4ee4(?!\u884c)|\u7ec8\u7aef|\u7f16\u8bd1|\u6784\u5efa|\u5b89\u88c5|\u542f\u52a8\u670d\u52a1",
    re.I,
)
OUTPUT_TOOLS = frozenset(
    {"run_browser", "run_shell", "run_validation", "get_process", "web_fetch", "web_search"}
)
WORKSPACE_TOOLS = frozenset(
    {"list_directory", "read_file", "write_file", "edit_file", "run_validation"}
)


def select(facts: SelectionFacts, selected: set[str]) -> None:
    if facts.policy.single_agent and facts.builtin:
        if facts.policy.compact_sim and facts.local_files:
            selected.difference_update({"ask_user", "search_content"})
        if not SHELL.search(facts.text) and "run_validation" in facts.available:
            selected.discard("run_shell")
        if "read_artifact" in facts.available and not (
            facts.recent & OUTPUT_TOOLS
            or (
                facts.policy.compact_sim
                and "run_validation" in facts.available
                and facts.requires_review
                and facts.recent & WORKSPACE_TOOLS
            )
            or "artifact" in facts.text.casefold()
            or facts.readback
        ):
            selected.discard("read_artifact")
    if facts.requires_review or facts.managed:
        selected.add("run_validation")
