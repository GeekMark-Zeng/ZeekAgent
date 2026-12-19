"""Reduce the candidate catalog without granting or dispatching any tool."""

import re
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import ToolMessage

from zeekagent.domain.context_compression import read_context_settings
from zeekagent.modules.agent.internal.verification.verification_context import primary_report_owner

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

from zeekagent.modules.agent.internal.harnesses.standard import select as select_delegation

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


def needs_readback(source: "FileToolMiddleware", request: ModelRequest[Any]) -> bool:
    """Tool selection precedes preview generation, so fresh outputs have no preview marker yet."""
    preview = read_context_settings(source.configuration.context).tool_preview_chars
    for message in reversed(request.messages):
        if not isinstance(message, ToolMessage):
            continue
        if message.additional_kwargs.get("zeek_tool_preview"):
            return True
        if not isinstance(message.content, str) or len(message.content) <= preview:
            continue
        # Current file pages have their own inline/paged access. Old completed reads can
        # instead be indexed as prior-turn evidence on the very first follow-up.
        owner = message.additional_kwargs.get("zeek_tool_observation")
        if (
            message.name != "read_file"
            or not isinstance(owner, dict)
            or owner.get("invocation_id") != source.observer.invocation_id
        ):
            return True
    return False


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
    if policy.single_agent and config.agent_ref == "builtin:zeekagent":
        if policy.compact_sim and source.files is not None:
            selected.difference_update({"ask_user", "search_content"})
        # Only defer tools that can be reloaded from this exact authorized view.
        if not SHELL.search(text) and "run_validation" in names:
            selected.discard("run_shell")
        if "read_artifact" in names and not (
            recent & OUTPUT_TOOLS
            # Group readback with the first local exchange in a verified development
            # task. This does not add tools outside the currently permitted catalog.
            or (
                policy.compact_sim
                and "run_validation" in names
                and intent.get("needs_verification")
                and recent & WORKSPACE_TOOLS
            )
            or "artifact" in text.casefold()
            or primary_report_owner() is not None
            or needs_readback(source, request)
        ):
            selected.discard("read_artifact")
    if not policy.single_agent:
        # Frozen version-one tasks must retain their original delegation controls.
        select_delegation(source, request, selected, recent, text, intent, names)
    if intent.get("needs_verification") or config.execution_limit:
        selected.add("run_validation")
