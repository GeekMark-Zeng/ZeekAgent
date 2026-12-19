"""Shared, version-independent guidance for replies and stage handoffs."""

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
