"""Match stateless Responses history without editing canonical message records."""

from langchain_core.messages import AIMessage, AnyMessage

from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelBinding


def stateless_reasoning_projection(
    messages: list[AnyMessage], binding: ModelBinding
) -> tuple[list[AnyMessage], Diagnostic | None]:
    if binding.provider.protocol != "openai_responses" or binding.provider.sdk_runtime_ref:
        return messages, None
    projected: list[AnyMessage] = []
    omitted = 0
    for message in messages:
        if isinstance(message, AIMessage) and isinstance(message.content, list):
            content = []
            for block in message.content:
                if isinstance(block, dict) and block.get("type") == "reasoning":
                    extras = block.get("extras")
                    encrypted = block.get("encrypted_content") or (
                        extras.get("encrypted_content") if isinstance(extras, dict) else None
                    )
                    if not encrypted:
                        omitted += 1
                        continue
                content.append(block)
            if content != message.content:
                message = message.model_copy(update={"content": content})
        projected.append(message)
    diagnostic = (
        Diagnostic(
            code="context_reasoning_projection",
            severity="info",
            message="Unencrypted historical reasoning is omitted from stateless Responses input "
            "and its compression estimate. Canonical output history remains unchanged.",
            details={"omitted_blocks": omitted, "protocol": "openai_responses", "store": False},
        )
        if omitted
        else None
    )
    return projected, diagnostic
