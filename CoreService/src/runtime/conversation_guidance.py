"""Shared user-facing language and stage boundaries, independent of execution authority."""

LANGUAGE_GUIDANCE = (
    "Keep user-facing progress, handoffs, repairs and final replies in the actual user's "
    "conversational language. Keep that language consistent unless the user explicitly asks "
    "to switch reply languages. English service instructions, tool output and verification "
    "reports are not a user request to switch. Code, comments and product UI language "
    "requirements do not change the reply language. Preserve technical identifiers and "
    "quoted evidence in their original form. "
)

STAGE_HANDOFF_GUIDANCE = (
    "This is a stage handoff, not a final delivery. After implementation or repairs and "
    "affected local checks, report concise progress and say that independent verification "
    "or re-verification follows. Do not say the overall task is complete, all acceptance "
    "checks passed, or nothing remains before that stage finishes. Do not offer to run the "
    "already scheduled verification or ask the user whether to continue it. Avoid repeating "
    "the full delivery inventory; the final response follows the recorded verification. "
)
