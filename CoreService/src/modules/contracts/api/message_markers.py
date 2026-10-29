"""Validate explicit source markers in native model messages."""

from typing import Any

from langchain_core.messages import BaseMessage, SystemMessage

from zeekagent.domain.serialization import content_digest


def observed_skills(messages: list[list[BaseMessage]]) -> list[str]:
    return list(
        dict.fromkeys(
            value["name"]
            for value in observed_markers(messages, "zeek_skill_source")
            if isinstance(value.get("name"), str)
        )
    )


def observed_markers(messages: list[list[BaseMessage]], marker_name: str) -> list[dict[str, Any]]:
    values = []
    for group in messages:
        for message in group:
            if not isinstance(message, SystemMessage):
                continue
            digests = {
                content_digest(str(block.get("text")))
                for block in message.content_blocks
                if block.get("type") == "text"
            }
            for marker in message.additional_kwargs.get(marker_name, []):
                if isinstance(marker, dict) and marker.get("block_digest") in digests:
                    values.append(marker)
    return values


def observed_sources(messages: list[list[BaseMessage]], marker_name: str) -> list[dict[str, Any]]:
    sources: dict[tuple[str, int], dict[str, Any]] = {}
    for marker in observed_markers(messages, marker_name):
        source = {key: marker[key] for key in ("id", "version", "digest")}
        sources[(source["id"], source["version"])] = source
    return list(sources.values())
