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
    "This call is an intermediate execution stage. The workflow decides applicable verification "
    "after work settles; it does not prescribe an implementation plan. "
    "The work is not a final delivery yet. After submitting complete primary verification "
    "evidence, draft the requested final answer; the workflow can publish that saved reply "
    "after its gates settle. If independent checks remain, give a natural handoff and leave "
    "final delivery to the later final-response call. Use a conversational progress update "
    "when it helps explain an action or change of approach; no fixed update template is required. "
    "Returning without tools hands your result and existing evidence to the workflow. Keep real "
    "blockers visible and distinguish implementation progress from an accepted delivery. "
    "A passing partial module does not complete the assigned task. If you say you will implement "
    "another required part next, issue that next action instead of a prose-only handoff. "
    "For conversation alone, answer normally; the workflow can accept that original reply "
    "when no check applies. Do not claim overall completion before the delivery gate settles. "
)

STRATEGY_GUIDANCE = (
    "You own the implementation strategy within the user's authorized objective. Choose direct "
    "work or useful collaboration based on actual parallel benefit; no fixed role sequence or "
    "architecture step is required. Evidence of a design flaw can justify redesign, changing "
    "module boundaries or replacing an approach instead of repeatedly patching symptoms. "
    "Explain the reason and affected behavior, preserve user changes and reconcile existing "
    "task ownership before editing. Expand relevant checks when dependencies or behavior change; "
    "reuse still-valid evidence and completed effects. A different strategy does not grant "
    "permissions, reset recovery limits or waive required verification. "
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

    def __init__(
        self,
        *,
        pending_verification: bool = False,
        concise: bool = False,
        repair_assignment: str = "",
    ) -> None:
        self.pending_verification = pending_verification
        self.concise = concise
        self.repair_assignment = repair_assignment

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        system = request.system_message
        blocks: list[Any] = list(system.content_blocks) if system else []
        # Older checkpoints stored the assignment as a runtime message.
        repair = self.repair_assignment or "\n".join(
            message.text
            for message in request.messages
            if isinstance(message, HumanMessage)
            and message.additional_kwargs.get("zeek_runtime_context") == "verification_repair"
        )
        if repair:
            blocks.append(
                {
                    "type": "text",
                    "text": "Runtime repair assignment and quoted evidence:\n" + repair,
                }
            )
        guidance = REPLY_CONTRACT + (STAGE_HANDOFF_GUIDANCE if self.pending_verification else "")
        if self.concise:
            guidance = (
                "Reply contract for this model call: Keep user-facing progress, handoffs, repairs "
                "and final replies in the user's language, including alongside tools. "
                "A Chinese request for English source code still needs Chinese replies. "
                "Only an explicit user language choice overrides this. "
            ) + (
                "This call is an intermediate execution stage. After submitting complete "
                "primary verification evidence, draft the final answer for gated publication. "
                "Otherwise hand off for any required review."
                if self.pending_verification
                else ""
            )
        blocks.append(
            {
                "type": "text",
                "text": guidance,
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
                ),
            )
        )


def user_reply_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]],
    *,
    concise: bool = False,
    pending_verification: bool = False,
    repair_assignment: str = "",
    stage: AgentMiddleware[Any, Any, Any] | None = None,
) -> list[AgentMiddleware[Any, Any, Any]]:
    """Measure the appended contract in the existing context-capacity check."""
    from zeekagent.modules.context.api.context_compression_middleware import (
        ContextCompressionMiddleware,
    )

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
        ConversationGuidanceMiddleware(
            pending_verification=pending_verification,
            concise=concise,
            repair_assignment=repair_assignment,
        ),
        *middleware[position:],
    ]
