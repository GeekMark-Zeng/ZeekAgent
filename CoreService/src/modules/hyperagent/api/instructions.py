"""Attribute each derived instruction to its issuing coordinator and intended work item."""

from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import (
    CoordinationInput,
    DelegatedInstruction,
    DelegationBinding,
)


def delegate_instruction(
    original: CoordinationInput, binding: DelegationBinding, text: str
) -> DelegatedInstruction:
    if original.objective_id != binding.objective_id or not text.strip():
        raise ValueError("A delegated instruction must belong to its source goal and contain text.")
    source = original.reference
    logical_key = content_digest(
        [
            "hyperagent/instruct/1",
            source.objective_id,
            source.input_id,
            source.revision,
            binding.work_item_id,
        ]
    )
    payload_digest = content_digest(
        [
            logical_key,
            source.content_digest,
            binding.workspace_id,
            binding.mandate_id,
            binding.mandate_revision,
            binding.control_epoch,
            binding.database_epoch,
            text,
        ]
    )
    return DelegatedInstruction(source, binding, text, logical_key, payload_digest)
