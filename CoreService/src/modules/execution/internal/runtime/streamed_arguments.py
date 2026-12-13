"""Keep streaming previews from turning incomplete JSON into executable tool arguments."""

import json
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.messages.tool import invalid_tool_call


@dataclass(slots=True)
class StreamedArguments:
    identities: dict[int, str] = field(default_factory=dict)
    fragments: dict[int, list[str]] = field(default_factory=dict)

    def observe(self, message: AIMessageChunk) -> None:
        for position, chunk in enumerate(message.tool_call_chunks):
            index = chunk.get("index")
            slot = index if index is not None else position
            if identifier := chunk.get("id"):
                self.identities[slot] = identifier
            if arguments := chunk.get("args"):
                self.fragments.setdefault(slot, []).append(arguments)

    def finish(self, message: AIMessage) -> None:
        # LangChain's incremental JSON parser can close an unfinished object or
        # escape a literal newline. Validate the original stream before dispatch.
        rejected: dict[str, str] = {}
        try:
            for slot, parts in self.fragments.items():
                identifier = self.identities.get(slot)
                if not identifier:
                    continue
                raw = "".join(parts)
                try:
                    if not isinstance(json.loads(raw), dict):
                        rejected[identifier] = raw
                except (ValueError, RecursionError):
                    rejected[identifier] = raw
        finally:
            self.clear()
        if not rejected:
            return
        for call in message.tool_calls:
            identifier = call.get("id")
            if identifier and identifier in rejected:
                message.invalid_tool_calls.append(
                    invalid_tool_call(
                        id=identifier,
                        name=call["name"],
                        args=rejected[identifier],
                        error="The original tool arguments were not a complete JSON object.",
                    )
                )
        message.tool_calls = [call for call in message.tool_calls if call.get("id") not in rejected]
        if isinstance(message.content, list):
            message.content = [
                block
                for block in message.content
                if not (
                    isinstance(block, dict)
                    and block.get("type") in {"tool_call", "tool_call_chunk"}
                    and block.get("id") in rejected
                )
            ]

    def clear(self) -> None:
        self.fragments.clear()
        self.identities.clear()
