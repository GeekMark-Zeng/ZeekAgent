"""Compose model-visible tools and context without changing execution authority."""

from typing import TYPE_CHECKING, Any, cast

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    advertised_task_tool,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
    apply_scope_capability,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.session_capability import (
    apply_session_capability,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_access import (
    apply_shell_capability,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_feedback import (
    needs_tool_lookup,
)
from zeekagent.adapters.engines.langgraph.context.api.project_context import append_project_context
from zeekagent.adapters.engines.langgraph.sim_tools import concise_tools
from zeekagent.adapters.engines.langgraph.tool_selection import (
    browser_entry,
    select_tools,
    task_text,
)
from zeekagent.adapters.engines.langgraph.verification.verification_tools import (
    advertise_verification_tools,
)
from zeekagent.security.task_contract_guidance import PRIVATE_INPUT_GUIDANCE
from zeekagent.verification.cli_transaction_evidence import plans_cli
from zeekagent.verification.direct_intent import (
    CONVERSATION,
    READ,
    direct_decision,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def prepare_tool_request(
    source: "FileToolMiddleware", request: ModelRequest[Any]
) -> tuple[ModelRequest[Any], frozenset[str], frozenset[str] | None]:
    await source.projection.settle_completed()
    if request.state.get("zeek_finish_input_id"):
        return request.override(tools=[]), frozenset(), frozenset()
    if source.instructions is not None:
        request = request.override(
            system_message=await source.instructions.system(
                request.system_message,
                cast(list[str], request.state.get("zeek_instruction_paths", [])),
            )
        )
    if source.skill_context is not None:
        request = request.override(
            system_message=await source.skill_context.system(
                request.system_message,
                cast(dict[str, int], request.state.get("zeek_loaded_skills", {})),
            )
        )
    limit = await source.agent_policy.current_limit()
    if limit is not None:
        request = request.override(
            tools=[
                tool
                for tool in request.tools
                if isinstance(tool, BaseTool) and tool.name in limit.allowed_tools
            ]
        )
    request = await apply_scope_capability(source, request)
    intent = request.state.get("intent")
    reason = intent.get("reason") if isinstance(intent, dict) else None
    direct = (
        reason in (CONVERSATION, READ)
        and (decision := direct_decision(task_text(source, request), source.configuration))
        and decision.reason == reason
    )
    policy = source.configuration.harness
    if not (direct and policy and policy.single_agent):
        request = await apply_shell_capability(source, request, limit)
    if source.configuration.task_scope_required:
        request = request.override(
            tools=[
                tool
                for tool in request.tools
                if isinstance(tool, BaseTool)
                and advertised_task_tool(source.configuration, tool.name)
            ]
        )
    request, deferred = await apply_session_capability(source, request)
    if direct:
        allowed = (
            {"read_file", "list_directory", "search_files", "search_content", "manage_context"}
            if reason == READ
            else set()
        )
        request = request.override(
            tools=[
                tool
                for tool in request.tools
                if isinstance(tool, BaseTool) and tool.name in allowed
            ]
        )
        return concise_tools(source, request), frozenset(), frozenset()
    request = await advertise_verification_tools(request, source)
    candidates = request.tools
    request, discoverable = await select_tools(source, request)
    inspected = False
    if (
        discoverable
        and "run_browser" in discoverable
        and source.read_view is None
        and source.configuration.harness
        and not source.configuration.harness.sim
        and (
            source.configuration.execution_limit
            or (
                isinstance(intent, dict)
                and intent.get("intent") in {"code_change", "debug"}
                and not plans_cli([task_text(source, request)])
            )
        )
    ):
        # Both direct repairs and delegated checks can describe only the business result.
        # Reuse the authorized brief and keep the original tool order before native preflight.
        request = await append_project_context(source, request)
        inspected = True
        if browser_entry(request):
            discoverable = discoverable - {"run_browser"}
            request = request.override(
                tools=[
                    tool
                    for tool in candidates
                    if not isinstance(tool, BaseTool) or tool.name not in discoverable
                ]
            )
    request = await source.execution_preflight.apply(source, request)
    if discoverable is not None:
        # A later grant cannot convert a guess into a call in a reduced tool view.
        deferred = frozenset()
    elif not (
        source.configuration.task_binding and policy and policy.compact_sim
    ) and not needs_tool_lookup(list(request.messages)):
        request = request.override(
            tools=[tool for tool in request.tools if getattr(tool, "name", None) != "search_tools"]
        )
    request = concise_tools(source, request)
    if source.read_view is None:
        if not inspected:
            request = await append_project_context(source, request)
        return request, deferred, discoverable
    blocks = (
        [dict(block) for block in request.system_message.content_blocks]
        if request.system_message
        else []
    )
    updated = request.override(
        system_message=SystemMessage(
            content=[*blocks, {"type": "text", "text": PRIVATE_INPUT_GUIDANCE}],
            additional_kwargs=dict(request.system_message.additional_kwargs)
            if request.system_message
            else {},
        )
    )
    return updated, deferred, discoverable
