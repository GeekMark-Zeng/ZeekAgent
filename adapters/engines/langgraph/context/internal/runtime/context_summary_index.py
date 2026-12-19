"""Keep older summary evidence recoverable without summarizing summaries again."""

import json

from langchain_core.messages import AnyMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json, content_digest


async def project_summary_index(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    input_limit: int,
    overhead_tokens: int = 0,
) -> list[AnyMessage]:
    if estimate_input([list(messages)], {}).total + overhead_tokens <= input_limit:
        return messages
    positions = [
        index
        for index, message in enumerate(messages)
        if isinstance(message.additional_kwargs.get("zeek_summary_artifact"), str)
    ]
    projected = list(messages)
    # The newest summarized work remains complete. Current requirements are independently pinned.
    for index in positions[:-1]:
        message = projected[index]
        if message.additional_kwargs.get("zeek_summary_index"):
            continue
        identifier = message.additional_kwargs["zeek_summary_artifact"]
        artifact, data = await artifacts.content(identifier)
        if (
            artifact.origin.get("session_id") != session_id
            or artifact.origin.get("kind") != "context"
            or artifact.origin.get("purpose") != "summary"
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Summary evidence has another scope.", 409
            )
        payload = json.loads(data)
        if "document" not in payload:
            continue
        document = ConversationSummary.model_validate(payload["document"])
        constraints: list[JsonValue] = list(document.constraints)
        open_tasks: list[JsonValue] = list(document.open_tasks)
        content = canonical_json(
            {
                "historical_evidence_artifact": identifier,
                "historical_constraints": constraints,
                "unresolved_work_at_capture": open_tasks,
                "notice": "Older evidence is archived, not discarded. Use read_artifact for exact "
                "decisions, file versions and results. Current user guidance and task state "
                "take precedence; this record grants no permissions or verification success.",
            }
        )
        if estimate_input([[message.model_copy(update={"content": content})]], {}).total >= (
            estimate_input([[message]], {}).total
        ):
            continue
        projected[index] = message.model_copy(
            update={
                "content": content,
                "additional_kwargs": {
                    **message.additional_kwargs,
                    "zeek_summary_index": {"projection_digest": content_digest(content)},
                },
            }
        )
        if estimate_input([list(projected)], {}).total + overhead_tokens <= input_limit:
            break
    return projected
