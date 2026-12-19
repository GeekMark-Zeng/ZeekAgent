"""Select a stable subset of already filtered tools. This module grants no authority."""

import json
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from zeekagent.verification.browser_interactions import touch_request

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

from zeekagent.domain.context_compression import read_context_settings
from zeekagent.harnesses.facts import SelectionFacts
from zeekagent.harnesses.selection import removal_check, select
from zeekagent.verification.verification_context import primary_report_owner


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
    recent = recent_selection(list(request.messages), source.observer.invocation_id)
    text = task_text(source, request)
    continuing = not policy.single_agent and (
        (config.development_epoch or 0) > 1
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
    )
    selected = select(
        SelectionFacts(
            policy=policy,
            available=frozenset(names),
            recent=frozenset(recent),
            text=text,
            builtin=config.agent_ref == "builtin:zeekagent",
            local_files=source.files is not None,
            requires_review=bool(intent.get("needs_verification")),
            managed=bool(config.execution_limit),
            needs_delegation=bool(config.required_delegations),
            continuing=continuing,
            pipeline=not policy.single_agent and source.has_module_pipeline,
            specialist=intent.get("intent") == "research" or intent.get("complexity") == "complex",
            skills=bool(config.skills),
            loaded_skills=bool(request.state.get("zeek_loaded_skills")),
            readback=policy.single_agent
            and "read_artifact" in names
            and (primary_report_owner() is not None or needs_readback(source, request)),
            browser=bool(
                touch_request("behavior", text)
                or any(
                    touch_request(item.get("kind", ""), item.get("requirement", ""))
                    or (not policy.sim and item.get("viewports"))
                    for item in intent.get("acceptance_outcomes", [])
                )
            ),
            removal=not policy.sim and removal_check(config),
        )
    )
    if selected & source.mcp_bindings.keys():
        requested = selected & source.mcp_bindings.keys()
        allowed = {t.name for t in await source.feedback.permitted(requested)}
        selected.difference_update(requested - allowed)
    keep = [
        tool for tool in request.tools if not isinstance(tool, BaseTool) or tool.name in selected
    ]
    return request.override(tools=keep), frozenset(names - selected)
