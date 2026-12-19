"""Small correction hints and explicit lookup within the calling model's tool view."""

import json
import re
from difflib import get_close_matches
from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from zeekagent.adapters.engines.langgraph.agent.internal.tools.mcp_tools import writable_container
from zeekagent.adapters.engines.langgraph.agent.internal.tools.session_capability import (
    WRITE_TOOLS,
    session_requires_readonly_tools,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import (
    ModelObserver,
    ObservedModelCall,
)
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.runtime.execution.api.mcp_bindings import permits
from zeekagent.adapters.storage.api.mcp_repository import tools_by_ids
from zeekagent.domain.browser_tools import ALLOWED_TOOLS
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import WRITE_TOOLS as FILE_WRITES
from zeekagent.domain.mcp import McpServer
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.tool_discovery import SearchToolsInput

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def tool_owner(
    observer: ModelObserver, call_id: str, *, name: str | None = None
) -> ObservedModelCall | None:
    # A provider may reuse an ID on another turn. Never look past the latest matching output.
    for owner in reversed(observer.calls.values()):
        if owner.output is None:
            continue
        matches = [item["name"] for item in owner.output.tool_calls if item["id"] == call_id]
        if matches:
            if len(matches) != 1 or name is not None and matches[0] != name:
                return None
            return owner
    return None


def needs_tool_lookup(messages: list[Any]) -> bool:
    """Keep lookup off healthy requests and do not add a correction model call."""
    results: dict[str, ToolMessage] = {}
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return False
        if isinstance(message, ToolMessage):
            results[message.tool_call_id] = message
        if isinstance(message, AIMessage) and message.tool_calls:
            for call in message.tool_calls:
                if call["name"] == "search_tools":
                    return True
                result = results.get(call["id"] or "")
                if result is None or result.status != "error":
                    continue
                try:
                    feedback = json.loads(result.text)
                except (ValueError, TypeError):
                    continue
                if isinstance(feedback, dict) and feedback.get("error") == "tool_unavailable":
                    return True
            return False
    return False


class ToolFeedback:
    def __init__(self, source: "FileToolMiddleware") -> None:
        self.source = source

    def register(self) -> None:
        source = self.source

        async def lookup(call: Any, arguments: dict[str, Any]) -> Any:
            return await self.search(call.tool_call_id, SearchToolsInput.model_validate(arguments))

        source.catalog.register(
            handler=lookup,
            name="search_tools",
            description="Discover authorized tools by keyword (browser, git, process, skill, MCP, "
            "web, agent, memory). To use a missing tool, query its exact name with load=true, "
            "then call it on the next turn. For nested browser parameters query "
            "'run_browser.browser_press_key' with include_schema=true. No actions or grants.",
            args_schema=SearchToolsInput,
        )

    async def available(
        self, call_id: str | None, *, lookup_hint: bool = False, discovery: bool = False
    ) -> list[BaseTool]:
        source = self.source
        if not call_id:
            return []
        owner = tool_owner(source.observer, call_id)
        # No fallback to the global registry when a request's tool view is unavailable.
        if owner is None:
            return []
        names = set(owner.tool_names)
        if discovery and "search_tools" in names:
            names.update(getattr(owner, "discoverable_tools", ()))
        if lookup_hint and names:
            names.add("search_tools")
        return await self.permitted(names)

    async def permitted(self, names: set[str]) -> list[BaseTool]:
        source = self.source
        try:
            live = await current_permissions(source.resolver, source.run.session_id, source.run.id)
            live.agent = await source.agent_policy.current_limit()
        except ServiceError as error:
            if error.code == ErrorCode.PERMISSION_DENIED:
                return []
            raise
        limits = (*source.frozen.limits("frozen"), *live.limits("live"))
        readonly = session_requires_readonly_tools(
            live.session.automatic_level, has_workspace=source.files is not None
        ) or any(limit.permission == "workspace_readonly" for limit in limits)
        candidates = []
        for tool in source.tools:
            if tool.name not in names:
                continue
            binding = source.mcp_bindings.get(tool.name)
            if any(
                not permits(limit.allowed_tools, binding.tool)
                if binding is not None
                else limit.allowed_tools is not None and tool.name not in limit.allowed_tools
                for limit in limits
            ):
                continue
            if readonly and (
                tool.name in WRITE_TOOLS
                or (
                    binding is not None
                    and (
                        binding.tool.annotations.get("read_only_hint") is not True
                        or writable_container(binding)
                    )
                )
            ):
                continue
            candidates.append(tool)
        mcp_names = [tool.name for tool in candidates if tool.name in source.mcp_bindings]
        if not mcp_names:
            return candidates
        if source.mcp is None:
            return [tool for tool in candidates if tool.name not in mcp_names]
        current = await tools_by_ids(source.journal.database, mcp_names)
        permitted = set()
        servers: dict[str, McpServer | None] = {}
        for name in mcp_names:
            binding = source.mcp_bindings[name]
            current_tool = current.get(name)
            if (
                current_tool is None
                or not current_tool.enabled
                or not current_tool.catalog_approved
                or current_tool.catalog_digest != binding.tool.catalog_digest
            ):
                continue
            if binding.server.id not in servers:
                try:
                    servers[binding.server.id] = await source.mcp.manager.servers.get(
                        binding.server.id
                    )
                except ServiceError:
                    servers[binding.server.id] = None
            server = servers[binding.server.id]
            if (
                server is not None
                and server.enabled
                and server.connection == binding.server.connection
            ):
                permitted.add(name)
        return [tool for tool in candidates if tool.name not in mcp_names or tool.name in permitted]

    async def _unavailable_reason(self, name: str) -> str:
        # Explain the actual constraint without resolving paths or requesting an approval.
        if name in FILE_WRITES:
            source = self.source
            live = await current_permissions(source.resolver, source.run.session_id, source.run.id)
            if source.files is None and live.session.automatic_level != "full":
                return "Task-scoped writes require a registered workspace."
            try:
                live.agent = await source.agent_policy.current_limit(name)
            except ServiceError as error:
                if error.code != ErrorCode.PERMISSION_DENIED:
                    raise
                return "The selected agent does not allow this tool."
            for limit in (*source.frozen.limits("frozen"), *live.limits("live")):
                if limit.permission == "workspace_readonly":
                    return f"Writing is prohibited by {limit.source}."
        return "This tool is not available in the current execution."

    async def reject(self, name: str, call_id: str | None) -> None:
        await self.source.check_generation()
        tools = await self.available(call_id, lookup_hint=True)
        names = sorted(tool.name for tool in tools if tool.name != "search_tools")
        candidates = get_close_matches(name[:160], names, n=3, cutoff=0.78)
        message = await self._unavailable_reason(name) + " No operation was executed. "
        message += "Choose an advertised tool and submit a new explicit call."
        owner = tool_owner(self.source.observer, call_id) if call_id else None
        if owner and owner.projected_tools:
            from zeekagent.adapters.engines.langgraph.sim_interface import ALIASES, route_hint

            message += route_hint(name, names)
            candidates = list(dict.fromkeys(ALIASES.get(item, item) for item in candidates))
        if any(tool.name == "search_tools" for tool in tools):
            message += " If unclear, use search_tools with a relevant keyword."
        if name in ALLOWED_TOOLS and "run_browser" in names:
            message += " Browser actions are nested calls of run_browser, not standalone tools."
            if any(tool.name == "search_tools" for tool in tools):
                message += (
                    " For an action's parameters query search_tools with "
                    "query='run_browser." + name + "', include_schema=true."
                )
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            canonical_json(
                {
                    "error": "tool_unavailable",
                    "tool": name[:160],
                    "executed": False,
                    "candidates": [candidate for candidate in candidates],
                    "message": message,
                }
            ),
            422,
        )

    async def search(self, call_id: str, query: SearchToolsInput) -> dict[str, Any]:
        tools = [
            tool
            for tool in await self.available(call_id, discovery=True)
            if tool.name != "search_tools"
        ]
        exact = next((tool for tool in tools if tool.name == query.query), None)
        owner = tool_owner(self.source.observer, call_id)
        deferred = getattr(owner, "discoverable_tools", ())
        hint = ""
        if owner and owner.projected_tools:
            from zeekagent.adapters.engines.langgraph.sim_interface import (
                current_tool,
                route_hint,
            )

            alias = current_tool(query.query, tools, owner.tool_names)
            if alias:
                definition = convert_to_openai_tool(alias)["function"]
                if not query.include_schema:
                    definition = {"name": alias.name, "description": alias.description}
                return {"matches": [definition], "has_more": False}
            if exact is not None:
                hint = route_hint(exact.name, [exact.name])

        def load(name: str) -> dict[str, Any]:
            return {"loaded": [name]} if query.load and name in deferred else {}

        if query.include_schema:
            if (
                exact is None
                and query.query.startswith("run_browser.")
                and any(tool.name == "run_browser" for tool in tools)
            ):
                from zeekagent.adapters.browser.api.browser_sdk_runtime import (
                    browser_action_schema,
                )

                action = query.query.removeprefix("run_browser.")
                schema = browser_action_schema(action)
                if schema is not None:
                    fields = schema.get("properties")
                    if (
                        action in {"browser_upload", "browser_corrupt_saved_json"}
                        and isinstance(fields, dict)
                        and "download_step" in fields
                    ):
                        fields["download_step"] = {
                            "oneOf": [
                                fields["download_step"],
                                {"const": "only", "description": "Exactly one earlier download."},
                            ]
                        }
                    return {
                        **load("run_browser"),
                        "matches": [
                            {"name": action, "parent_tool": "run_browser", "parameters": schema}
                        ],
                        "message": "Metadata only; no page, snapshot or browser was started. "
                        "Use this action inside run_browser.calls with tool and arguments. "
                        "The action is not a standalone tool. All execution permissions, "
                        "input snapshots and evidence checks still apply.",
                    }
            if exact is None:
                return {
                    "matches": [],
                    "message": "Schema lookup requires an exact available tool name.",
                }
            return {
                **load(exact.name),
                "matches": [convert_to_openai_tool(exact)["function"]],
                **({"message": hint.strip()} if hint else {}),
            }
        terms = re.findall(r"\w+", query.query.casefold())
        ranked = []
        for tool in tools:
            description = tool.description.split("\n", 1)[0]
            text = (tool.name + " " + description).casefold()
            binding = self.source.mcp_bindings.get(tool.name)
            if binding is not None:
                text += " mcp " + binding.tool.qualified_name.casefold()
            if terms and all(term in text for term in terms):
                ranked.append((tool.name != query.query, tool.name, description))
        ranked.sort()
        choice = exact.name if exact else ranked[0][1] if len(ranked) == 1 else None
        result: dict[str, Any] = {
            **(load(choice) if choice else {}),
            "matches": [
                {"name": name, "description": description[:240]}
                for _, name, description in ranked[: query.limit]
            ],
            "has_more": len(ranked) > query.limit,
            "message": "Use an exact name and load=true to expose its schema on the next turn. "
            "Matches do not grant execution permission." + hint,
        }
        if query.load and choice is None:
            result["message"] = (
                "No unique match loaded. Refine the query or name exactly one available tool."
            )
        if (
            "skill" in terms
            and any(t.name == "use_skill" for t in tools)
            and self.source.skill_context
        ):
            skills = await self.source.skill_context.available()
            result["skills"] = [
                {"name": s.source.qualified_name, "description": s.definition.description[:160]}
                for s in skills
                if all(
                    term == "skill"
                    or term in (s.source.qualified_name + " " + s.definition.description).casefold()
                    for term in terms
                )
            ][: query.limit]
        return result
