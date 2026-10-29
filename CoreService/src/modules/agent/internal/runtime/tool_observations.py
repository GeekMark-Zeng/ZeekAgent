"""Bind native tool observations to their real dispatcher, independently of tool content."""

from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from zeekagent.domain.runs import Run


def bind_tool_observation(message: ToolMessage, name: str, run: Run, invocation_id: str) -> None:
    message.additional_kwargs["zeek_tool_observation"] = {
        "tool": name,
        "run_id": run.id,
        "generation": run.generation,
        "invocation_id": invocation_id,
    }


def observed_calls(
    messages: list[Any], owner: dict[str, Any] | None = None
) -> Iterator[tuple[str, dict[str, Any], ToolMessage]]:
    calls: dict[str, dict[str, Any]] = {}
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                identifier = call.get("id")
                if isinstance(identifier, str) and identifier:
                    calls[identifier] = dict(call)
        if not isinstance(message, ToolMessage):
            continue
        identity = message.additional_kwargs.get("zeek_tool_observation", {})
        if owner is not None and (
            not isinstance(identity, dict)
            or any(identity.get(key) != value for key, value in owner.items())
        ):
            continue
        original = calls.get(message.tool_call_id, {})
        name = identity.get("tool") if owner is not None else message.name or original.get("name")
        if isinstance(name, str):
            yield name, original.get("args", {}), message
