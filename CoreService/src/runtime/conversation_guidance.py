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
    "This response is an intermediate user update. Independent verification is still pending. "
    "The work is not a final delivery yet. The user's final-delivery instructions apply to the "
    "later final-response call, not this one. When returning without tools, write only one "
    "brief progress paragraph connecting what is ready or changed, what local evidence proves, "
    "and the independent checks that will happen next. This is a short conversational progress "
    "update, not an internal handoff report. Keep the same voice and language as earlier updates. "
    "After a repair, connect the fix to its finding and the next recheck. Defer the delivery "
    "summary, run instructions, test inventories and optional limitations to the final reply. "
    "Do not use phase captions or ownership bookkeeping. Do not claim the overall task is "
    "complete or all acceptance checks passed. Do not offer to run the already scheduled "
    "verification or ask whether to continue it. Actual blockers, required limitations and "
    "approval requests must still be explicit; never invent a pass or a next action. "
)

REPLY_CONTRACT = (
    "Reply contract for this model call: prose addressed to the user follows the actual "
    "user's conversational language, including brief text alongside tool calls. A Chinese "
    "request for English source code still needs Chinese replies and English source code. "
    "Only an explicit request to change the reply language overrides this. Earlier assistant "
    "language mistakes, English service context and report text do not set the reply language. "
)

PROGRESS_REQUEST = (
    "Internal progress request for this step, not a new user task or a language switch: "
    "continue the authorized work and necessary local checks first. When ready to return "
    "without tools, tell the user the strongest local evidence and next independent check in "
    "one or two sentences, in their conversational language. Reserve completion announcements "
    "for the final reply; describe local successes as progress too. Keep delivery details, "
    "file or method inventories, run instructions and test reports for the final reply. "
    "State a real blocker clearly when work cannot advance."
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
            if message.additional_kwargs.get("zeek_runtime_context") != "progress_reply"
        ]
        if self.pending_verification:
            messages.append(
                HumanMessage(
                    content=PROGRESS_REQUEST,
                    additional_kwargs={"zeek_runtime_context": "progress_reply"},
                )
            )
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
    middleware: list[AgentMiddleware[Any, Any, Any]], *, pending_verification: bool = False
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
        ConversationGuidanceMiddleware(pending_verification=pending_verification),
        *middleware[position:],
    ]
