"""Keep owned image reads native and recoverable through existing tool-result history."""

from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolMessage

from zeekagent.adapters.engines.langgraph.context.api.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.execution.api.artifact_tools import read_artifact
from zeekagent.domain.serialization import canonical_json, content_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def read_artifact_result(
    tools: "FileToolMiddleware", arguments: dict[str, Any]
) -> str | ToolMessage:
    binding = tools.configuration.model_binding
    result = await read_artifact(
        tools.web.artifacts,
        tools.run.session_id,
        arguments,
        invocation_id=tools.observer.invocation_id,
        image_profile=binding.profile if binding is not None else None,
        test_revision=getattr(tools, "may_read_test_revision", None),
    )
    image = result.pop("image", None)
    if not isinstance(image, dict):
        return canonical_json(result)
    call = tools.active_call.get()
    assert call is not None
    preview = canonical_json(result)
    message = ToolMessage(
        content=[{"type": "text", "text": preview}, image],
        name="read_artifact",
        tool_call_id=call.tool_call_id,
    )
    data = message.model_dump_json().encode("utf-8")
    saved = await publish_context_artifact(
        tools.web.artifacts,
        tools.run,
        tools.observer.invocation_id,
        content_digest(
            {
                "image_readback": call.logical_key,
                "invocation_id": tools.observer.invocation_id,
                "generation": tools.run.generation,
                "result": result,
            }
        ),
        data,
        "tool_result",
    )
    message.artifact = {
        "native_tool_result": True,
        "artifact_id": saved.id,
        "preview": preview,
    }
    return message
