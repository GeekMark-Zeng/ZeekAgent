"""Record delivery identity and historical file changes without scanning the live workspace."""

from typing import Any

from langchain_core.messages import AIMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.application.delivery_line_stats import (
    enrich_files,
)
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import messages, sessions
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.history_queries import latest_message, message_view
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.recorded_file_changes import coalesce_files
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run


async def delivery_receipt(
    database: Database,
    run: Run,
    state: dict[str, Any],
    verification_status: str,
    artifact_service: ArtifactService | None = None,
) -> dict[str, Any]:
    candidate = next(
        (
            message
            for message in reversed(state["messages"])
            if isinstance(message, AIMessage)
            and not message.tool_calls
            and message.additional_kwargs.get("zeek_workflow_output", {}).get("message_id")
        ),
        None,
    )
    if candidate is None:
        return {}
    source = candidate.additional_kwargs["zeek_workflow_output"]["message_id"]
    async with database.engine.connect() as connection:
        answer = await latest_message(connection, source)
        derived = await connection.scalar(
            message_view(run.session_id, "assistant").where(messages.c.source_ids == [source])
        )
        if derived is not None:
            answer = Message.model_validate(derived)
        if (
            answer.turn_id != run.turn_id
            or answer.role != "assistant"
            or answer.status != "completed"
            or not answer.invocation_id
        ):
            return {}
        invocation = await get_invocation(connection, answer.invocation_id)
        if (
            invocation.run_id != run.id
            or invocation.generation != run.generation
            or invocation.is_nested
        ):
            return {}
        copy_id = await connection.scalar(
            select(sessions.c.working_copy_id).where(sessions.c.id == run.session_id)
        )
        rows = await connection.scalars(
            select(operations.c.snapshot_json).where(
                operations.c.run_id == run.id, operations.c.status == "succeeded"
            )
        )
        files = coalesce_files([Operation.model_validate(value) for value in rows], copy_id)
        snapshot_ids = {
            item[f"{side}_snapshot_id"] for item in files for side in ("before", "after")
        }
        digests = {item[f"{side}_hash"] for item in files for side in ("before", "after")}
        references: list[dict[str, Any]] = []
        if files:
            references = list(
                await connection.scalars(
                    select(artifacts.c.snapshot_json).where(
                        artifacts.c.snapshot_json["origin"]["snapshot_id"]
                        .as_string()
                        .in_(snapshot_ids - {None}),
                        artifacts.c.snapshot_json["digest"].as_string().in_(digests - {None}),
                    )
                )
            )
        available = {
            (item["origin"]["snapshot_id"], item["digest"]): item["id"] for item in references
        }
        for item in files:
            for side in ("before", "after"):
                item[f"{side}_artifact_id"] = item[f"{side}_artifact_id"] or available.get(
                    (item[f"{side}_snapshot_id"], item[f"{side}_hash"])
                )
    if artifact_service is not None:
        files = await enrich_files(artifact_service, files)
    refreshed = []
    if run.execution_limit and artifact_service and verification_status == "completed":
        from zeekagent.adapters.storage.api.hyperagent import retained_file_receipts

        refreshed = await retained_file_receipts(artifact_service, run, {f["path"] for f in files})
    return {
        "final_message_id": answer.id,
        "final_message_version": answer.version,
        "final_message_digest": answer.content_digest,
        "user_ended": bool(state.get("zeek_finish_input_id")),
        "verification_status": verification_status,
        "files": files,
        **({"revalidated_handoffs": refreshed} if refreshed else {}),
    }
