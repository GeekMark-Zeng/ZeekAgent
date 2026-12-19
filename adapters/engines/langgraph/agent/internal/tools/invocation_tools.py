"""Bind model-facing schemas, dispatch handlers and lock ownership in one invocation."""

from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, overload

from langchain_core.tools import BaseTool
from pydantic import BaseModel

from zeekagent.adapters.engines.langgraph.agent.internal.tools.mcp_tools import (
    McpTools,
    writable_container,
)
from zeekagent.adapters.engines.langgraph.execution.api.external_reads import READ_NAMES
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.tool_contracts import create_runtime_tool
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot

type Handler = Callable[[FileMutationCall, dict[str, Any]], Awaitable[Any]]
type Executor = Callable[[str], Callable[..., Awaitable[Any]]]

# Shell, snapshot checks and extension handlers acquire their own effect-specific locks.
_INDEPENDENT = frozenset(
    {
        "ask_user",
        "read_artifact",
        "web_fetch",
        "web_search",
        "get_process",
        "stop_process",
        "run_shell",
    }
)
_REVIEWED = READ_NAMES | WRITE_TOOLS | {"run_shell"}


@dataclass(frozen=True)
class ToolEntry:
    tool: BaseTool
    handler: Handler | None
    workspace_lock: bool
    review: bool


class InvocationTools(Sequence[BaseTool]):
    """Advertise only complete, unambiguous entries. Runtime permission checks still apply."""

    def __init__(self, frozen: ToolPermissionSnapshot, executor: Executor) -> None:
        self._executor = executor
        self._entries: dict[str, ToolEntry] = {}
        self._schemas: list[BaseTool] = []
        self._limits = tuple(
            frozenset(limit.allowed_tools)
            for limit in frozen.limits("frozen")
            if limit.allowed_tools is not None
        )
        self.mcp_bindings: dict[str, McpToolBinding] = {}

    def __iter__(self) -> Iterator[BaseTool]:
        return iter(self._schemas)

    def __len__(self) -> int:
        return len(self._schemas)

    @overload
    def __getitem__(self, index: int) -> BaseTool: ...

    @overload
    def __getitem__(self, index: slice) -> list[BaseTool]: ...

    def __getitem__(self, index: int | slice) -> BaseTool | list[BaseTool]:
        return self._schemas[index]

    def get(self, name: str) -> ToolEntry | None:
        return self._entries.get(name)

    def handler(self, name: str) -> Handler | None:
        entry = self.get(name)
        return entry.handler if entry else None

    def allows(self, name: str) -> bool:
        return all(name in bound for bound in self._limits)

    def register(
        self,
        *,
        name: str,
        description: str,
        args_schema: type[BaseModel] | dict[str, Any],
        handler: Handler | None = None,
        examples: list[dict[str, Any]] | None = None,
        external_paths: bool = False,
    ) -> None:
        if not self.allows(name):
            return
        tool = create_runtime_tool(
            name=name,
            description=description,
            args_schema=args_schema,
            coroutine=self._executor(name),
            examples=examples,
            external_paths=external_paths,
        )
        self._add(
            ToolEntry(
                tool,
                handler,
                workspace_lock=handler is None and name not in _INDEPENDENT,
                review=name in _REVIEWED,
            )
        )

    def register_mcp(self, mcp: McpTools, binding: McpToolBinding) -> None:
        # MCP permissions can reference qualified names, so always use the MCP resolver.
        if not mcp.eligible(binding):
            return
        item = binding.tool
        tool = create_runtime_tool(
            name=item.id,
            description=item.qualified_name + ": " + item.description,
            args_schema=item.input_schema,
            coroutine=self._executor(item.id),
            metadata={"mcp": {"server_id": binding.server.id, "tool_name": item.name}},
        )
        self._add(
            ToolEntry(
                tool,
                None,
                workspace_lock=not mcp.configuration.task_scope_required
                and writable_container(binding),
                review=True,
            )
        )
        self.mcp_bindings[item.id] = binding

    def _add(self, entry: ToolEntry) -> None:
        name = entry.tool.name
        if name in self._entries:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Two runtime tools share a name. Resolve the tool catalog before execution.",
                409,
                details={"reason": "duplicate_tool_name"},
            )
        self._entries[name] = entry
        self._schemas.append(entry.tool)
