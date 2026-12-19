"""Project frozen checkpoint input without consulting later session history."""

from langchain_core.messages import HumanMessage, messages_from_dict

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import (
    ContextAssembler,
    PreparedContext,
)
from zeekagent.adapters.storage.api.replay_inputs import read_preview
from zeekagent.domain.models import Diagnostic


async def replay_context(
    assembler: ContextAssembler, identifier: str, prepared: PreparedContext
) -> PreparedContext:
    preview, payload = await read_preview(assembler.database, identifier)
    base = messages_from_dict(payload["messages"])
    if base and prepared.messages and isinstance(prepared.messages[0], HumanMessage):
        prepared.messages[0] = HumanMessage(
            id=prepared.messages[0].id,
            content="Resume the task from the selected historical checkpoint. "
            "Files in the current execution directory are retained. Review existing results before "
            "repeating effects; follow the current user goal and any new guidance.",
        )
    from zeekagent.domain.serialization import canonical_json

    size = sum(
        len(canonical_json(message.model_dump(mode="json")).encode())
        for message in [*base, *prepared.messages]
    )
    assembler._check_size(size)
    prepared.projected_bytes = size
    prepared.messages = [*base, *prepared.messages]
    prepared.diagnostics.append(
        Diagnostic(
            code="historical_replay_input",
            severity="info",
            message="Historical native input comes from the frozen checkpoint; "
            "subsequent original-session messages are excluded.",
            details={
                "preview_id": preview.id,
                "checkpoint_id": preview.checkpoint_ref.checkpoint_id,
            },
        )
    )
    return prepared
