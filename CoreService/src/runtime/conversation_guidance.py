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
    "The work is not a final delivery yet. Return a short conversational progress update, "
    "not an internal handoff report. Speak to the user in the same voice and language as "
    "earlier updates. Usually one or two sentences should connect what actually changed, "
    "what the local evidence establishes, and what you will check next. Do not use a phase "
    "caption, a delivery inventory, ownership bookkeeping, or a second final-style report. "
    "For example, an implementation update could explain that the main behavior is in place "
    "and local checks pass, with interaction and boundary checks next. After a repair, "
    "connect the actual fix to the finding and say which behavior will be rechecked. These "
    "are tone examples, never claims to copy without evidence. Keep concrete blockers, "
    "required limitations and approval requests clear; brevity must not hide them. "
    "Do not say the overall task is complete, all acceptance checks passed, or nothing "
    "remains before independent verification finishes. Do not offer to run the already "
    "scheduled verification or ask the user whether to continue it. Leave the integrated "
    "delivery summary for the final response instead of repeating it before verification. "
)
