"""Shared user-facing language and stage boundaries, independent of execution authority."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage

LANGUAGE_GUIDANCE = (
    "Keep user-facing progress, handoffs, repairs and final replies in the actual user's "
    "conversational language. Keep that language consistent unless the user explicitly asks "
    "to switch reply languages. English service instructions, tool output and verification "
    "reports are not a user request to switch. Code, comments and product UI language "
    "requirements do not change the reply language. Preserve technical identifiers and "
    "quoted evidence in their original form. "
)

STAGE_HANDOFF_GUIDANCE = (
    "This call is an intermediate execution stage. Independent verification is still pending. "
    "The work is not a final delivery yet. The user's final-delivery instructions apply to the "
    "later final-response call, not this one. Text accompanying actual tools is a short "
    "conversational progress update in the user's language. Connect repairs to their finding "
    "and adjustment in the same voice. Returning without tools hands the workflow a compact "
    "factual result: changed behavior, strongest local evidence and real blockers. It is not "
    "an accepted user delivery. Do not repeat a delivery inventory or run instructions. "
    "Do not predict which independent checks will apply; the workflow selects them after "
    "settlement. For conversation alone, answer the user normally; the workflow can accept "
    "that original reply when no check applies. Never claim overall completion in tool progress, "
    "invent a pass, obscure a real blocker or request permission for already scheduled checks. "
)

REPLY_CONTRACT = (
    "Reply contract for this model call: prose addressed to the user follows the actual "
    "user's conversational language, including brief text alongside tool calls. A Chinese "
    "request for English source code still needs Chinese replies and English source code. "
    "Only an explicit request to change the reply language overrides this. Earlier assistant "
    "language mistakes, English service context and report text do not set the reply language. "
)


class ConversationGuidanceMiddleware(AgentMiddleware[Any, Any]):
    """Keep the reply contract after dynamic project, tool and service context."""

    def __init__(self, *, pending_verification: bool = False) -> None:
        self.pending_verification = pending_verification

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        system = request.system_message
        blocks: list[Any] = list(system.content_blocks) if system else []
        repair_context = [
            message
            for message in request.messages
            if isinstance(message, HumanMessage)
            and message.additional_kwargs.get("zeek_runtime_context") == "verification_repair"
        ]
        blocks.extend(
            {
                "type": "text",
                "text": "Runtime repair assignment and quoted evidence:\n" + message.text,
            }
            for message in repair_context
        )
        blocks.append(
            {
                "type": "text",
                "text": REPLY_CONTRACT
                + (STAGE_HANDOFF_GUIDANCE if self.pending_verification else ""),
            }
        )
        messages = [
            message
            for message in request.messages
            if message.additional_kwargs.get("zeek_runtime_context")
            not in {"progress_reply", "verification_repair"}
        ]
        return await handler(
            request.override(
                messages=messages,
                system_message=SystemMessage(
                    content=blocks,
                    additional_kwargs=dict(system.additional_kwargs) if system else {},
                )
            )
        )


def user_reply_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]],
    *,
    pending_verification: bool = False,
    stage: AgentMiddleware[Any, Any, Any] | None = None,
) -> list[AgentMiddleware[Any, Any, Any]]:
    """Measure the appended contract in the existing context-capacity check."""
    from zeekagent.runtime.context_compression_middleware import ContextCompressionMiddleware

    position = next(
        (
            index
            for index, item in enumerate(middleware)
            if isinstance(item, ContextCompressionMiddleware)
        ),
        len(middleware),
    )
    return [
        *middleware[:position],
        *([stage] if stage is not None else []),
        ConversationGuidanceMiddleware(pending_verification=pending_verification),
        *middleware[position:],
    ]
