"""Select a stable subset of already filtered tools. This module grants no authority."""

import json
import re
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from zeekagent.builtin.agents import COORDINATION_TOOLS, MODULE_PIPELINE_CONTINUATION_TOOLS
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.modules.agent.internal.runtime.browser_interactions import touch_request
from zeekagent.modules.agent.internal.runtime.verification_context import primary_report_owner

if TYPE_CHECKING:
    from zeekagent.domain.runs import RunConfiguration
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

CORE = frozenset(
    {
        "read_file",
        "list_directory",
        "search_content",
        "write_file",
        "edit_file",
        "run_shell",
        "search_tools",
        "read_artifact",
        "manage_context",
        "ask_user",
        "submit_verification",
        "report_to_coordinator",
        "report_agent_blocked",
        "list_handoffs",
        "read_handoff",
    }
)
CONTROL = frozenset(COORDINATION_TOOLS) - {"start_agent_task"}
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
BROWSER = re.compile(
    r"\b(browser|playwright|chromium|viewport|webkit|responsive|website|html|frontend|page|ui)\b"
    r"|\u6d4f\u89c8\u5668|\u7a84\u5c4f|\u7f51\u9875|\u54cd\u5e94\u5f0f|\u524d\u7aef|\u89c6\u53e3"
    r"|\u9875\u9762|\u754c\u9762",
    re.I,
)
ASSIGNMENT = re.compile(
    r"\b(delegate|delegation|sub[- ]?agents?|parallel (?:workers|agents))\b"
    r"|\u5b50\u4efb\u52a1|\u5b50\u667a\u80fd\u4f53|\u5b50\s*agent|\u59d4\u6d3e",
    re.I,
)
REMOVAL = re.compile(
    r"\b(?:delet(?:e|ing|ion)|remov(?:e|ing|al)|rename)s?\b|\u5220\u9664|\u79fb\u9664", re.I
)
WEB = re.compile(r"\bweb (?:search|research)|https?://|\u8054\u7f51|\u7f51\u4e0a", re.I)
OFFLINE = re.compile(
    r"\b(?:no|without|do not|don't|avoid|skip) (?:any |a |using )*web (?:search|research)\b"
    r"|(?:\u65e0\u9700|\u4e0d\u9700\u8981|\u4e0d\u53ef|\u4e0d\u8981|\u4e0d\u7528|\u7981\u6b62|\u4e0d)"
    r"[ \t]*(?:\u8054\u7f51|\u4e0a\u7f51)",
    re.I,
)


def removal_check(config: "RunConfiguration") -> bool:
    """A configured review can specify the operation even when the turn says 'continue'."""
    verification = config.pipeline.get("verification")
    if not isinstance(verification, dict) or not verification.get("enabled", True):
        return False
    checks = verification.get("checks")
    return isinstance(checks, list) and any(
        isinstance(check, dict)
        and check.get("enabled", True)
        and REMOVAL.search(str(check.get("instructions") or ""))
        for check in checks
    )


def recent_selection(messages: list[Any], invocation: str) -> set[str]:
    """Bound the lifetime of optional tools in model turns, not by a wall clock."""
    names: set[str] = set()
    turns = 0
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.tool_calls:
            turns += 1
            if turns >= 12:
                break
        elif isinstance(message, ToolMessage) and message.status == "success":
            marker = message.additional_kwargs.get("zeek_tool_selection")
            if isinstance(marker, dict) and marker.get("invocation_id") == invocation:
                names.update(marker["names"])
    return names


def keep_selection(message: ToolMessage, name: str, invocation: str) -> None:
    """Record metadata on the native checkpoint only, never trust model-authored tool names."""
    if message.status != "success":
        return
    names = {name}
    if name == "search_tools":
        try:
            data = json.loads(message.text)
        except (TypeError, ValueError):
            return
        loaded = data.get("loaded", []) if isinstance(data, dict) else []
        if isinstance(loaded, list):
            names.update(item for item in loaded if isinstance(item, str))
    message.additional_kwargs["zeek_tool_selection"] = {
        "invocation_id": invocation,
        "names": sorted(names),
    }


def task_text(source: "FileToolMiddleware", request: ModelRequest[Any]) -> str:
    # Never use retrieved data, assistant prose or tool output as a user instruction.
    return "\n".join(
        message.text
        for message in request.messages
        if isinstance(message, HumanMessage)
        and not message.additional_kwargs.get("zeek_runtime_context")
        and message.additional_kwargs.get("zeek_turn_id", source.run.turn_id) == source.run.turn_id
    )


def browser_entry(request: ModelRequest[Any]) -> bool:
    """Consider only the service's already authorized root listing, never file contents."""
    system = request.system_message
    briefs = system.additional_kwargs.get("zeek_project_brief", []) if system else []
    return any(
        entry.get("kind") == "file" and entry.get("path") in {"index.htm", "index.html"}
        for brief in briefs
        for entry in brief["snapshot"]["root_entries"]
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


async def select_tools(
    source: "FileToolMiddleware", request: ModelRequest[Any]
) -> tuple[ModelRequest[Any], frozenset[str] | None]:
    config = source.configuration
    policy = config.harness
    if not policy or not policy.enables("dynamic_tools"):
        return request, None
    names = {tool.name for tool in request.tools if isinstance(tool, BaseTool)}
    # A custom agent which cannot use discovery must retain all of its declared capabilities.
    if "search_tools" not in names or config.workflow is not None:
        return request, None
    intent = request.state.get("intent") or {}
    if not isinstance(intent, dict):
        intent = {}
    private = config.task_binding is not None or config.parent_agent_binding is not None
    if not policy.sim and not (
        config.execution_limit
        or intent.get("acceptance_outcomes")
        or intent.get("needs_verification")
        or intent.get("intent") in {"code_change", "debug", "research"}
    ):
        # No grounded work contract: keep the existing general-purpose or specialist tool view.
        return request, None
    if private:
        binding = config.task_binding or {}
        targets = binding.get("read_paths")
        # Only a sealed review of explicitly named non-page files has a known narrow view.
        # Mixed and directory scopes, browser inputs and custom reviewers retain their tools.
        if not (
            policy.single_agent
            and binding.get("purpose") == "verification"
            and not binding.get("template")
            and targets
            and all(
                t["kind"] == "file"
                and t["path"].casefold().endswith((".md", ".rst", ".txt", ".py", ".csv", ".sql"))
                for t in targets
            )
        ):
            return request, None
        recent = recent_selection(list(request.messages), source.observer.invocation_id)
        deferred = names.intersection({"run_browser"}) - recent
        if not deferred:
            return request, None
        return request.override(
            tools=[
                t for t in request.tools if not isinstance(t, BaseTool) or t.name not in deferred
            ]
        ), frozenset(deferred)
    selected = set(CORE)
    recent = recent_selection(list(request.messages), source.observer.invocation_id)
    text = task_text(source, request)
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
    if not policy.sim or intent.get("needs_verification") or config.execution_limit:
        selected.add("run_validation")
    if (
        BROWSER.search(text)
        or touch_request("behavior", text)
        or any(
            touch_request(item.get("kind", ""), item.get("requirement", ""))
            or (not policy.sim and item.get("viewports"))
            for item in intent.get("acceptance_outcomes", [])
        )
    ):
        selected.add("run_browser")
    if re.search(r"\bgit\b", text, re.I):
        selected.update({"git_status", "git_log", "git_diff"})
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
    if recent.intersection({"run_shell", "get_process", "stop_process"}):
        selected.update({"get_process", "stop_process"})
    if request.state.get("zeek_loaded_skills") or (not policy.sim and config.skills):
        selected.add("use_skill")
    if REMOVAL.search(text) or (not policy.sim and removal_check(config)):
        selected.add("delete_file")
    # Ignore only the negated phrase for preloading. Other requests in the same
    # message and explicitly selected tools still apply, subject to the usual policy.
    if WEB.search(OFFLINE.sub(" ", text)):
        selected.update({"web_fetch", "web_search"})
    # Explicit names narrow schema loading but cannot add anything to the candidate view.
    selected.update(names.intersection(re.findall(r"[\w-]+", text)))
    selected.update(recent & names)
    if selected & source.mcp_bindings.keys():
        requested = selected & source.mcp_bindings.keys()
        allowed = {t.name for t in await source.feedback.permitted(requested)}
        selected.difference_update(requested - allowed)
    keep = [
        tool for tool in request.tools if not isinstance(tool, BaseTool) or tool.name in selected
    ]
    return request.override(tools=keep), frozenset(names - selected)
