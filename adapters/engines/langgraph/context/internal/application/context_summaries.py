"""Validate reusable summaries against exact message versions, scope, and immutable bytes."""

import json

from langchain_core.messages import HumanMessage, messages_from_dict

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError


async def load_summary(artifacts: ArtifactService, record: ContextSummaryRecord) -> HumanMessage:
    artifact, data = await artifacts.content(record.artifact_id)
    if (
        artifact.digest != record.artifact_digest
        or artifact.origin.get("kind") != "context"
        or artifact.origin.get("session_id") != record.session_id
        or artifact.origin.get("purpose") != "summary"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The cached summary artifact changed or has another scope.",
            409,
        )
    payload = json.loads(data)
    if [ContextSource.model_validate(item) for item in payload["sources"]] != record.sources:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The summary index differs from its immutable sources.",
            409,
        )
    native = messages_from_dict([payload["message"]])[0]
    if not isinstance(native, HumanMessage):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The cached summary is not a native summary message.",
            409,
        )
    return native.model_copy(
        update={
            "id": "summary_cache_" + artifact.id,
            "additional_kwargs": {
                **native.additional_kwargs,
                "zeek_summary_artifact": artifact.id,
                "zeek_summary_session": record.session_id,
                "zeek_summary_epoch": record.context_epoch,
                "zeek_summary_sources": [
                    source.model_dump(mode="json") for source in record.sources
                ],
                **(
                    {"zeek_summary_original_tokens": payload["original_input_tokens"]}
                    if type(payload.get("original_input_tokens")) is int
                    and payload["original_input_tokens"] > 0
                    else {}
                ),
            },
        }
    )
