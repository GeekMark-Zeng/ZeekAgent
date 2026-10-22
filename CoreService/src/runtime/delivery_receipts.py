"""Record delivery identity and historical file changes without scanning the live workspace."""

from typing import Any

from langchain_core.messages import AIMessage
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.delivery_line_stats import enrich_files
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.conversation_tables import messages, sessions
from zeekagent.persistence.execution_repository import get_invocation
from zeekagent.persistence.history_queries import latest_message, message_view
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.transactions import Database


def coalesce_files(effects: list[Operation], copy_id: str | None) -> list[dict[str, Any]]:
    """Only successful writes in the session's authoritative copy count as deliverables."""
    files: dict[str, dict[str, Any]] = {}
    published = {
        effect.normalized_action.get("publication_operation_id")
        for effect in effects
        if effect.normalized_action.get("tool") == "apply_publication_file"
        and effect.status == "succeeded"
    }
    for effect in sorted(effects, key=lambda item: (item.created_at, item.id)):
        if (
            effect.status != "succeeded"
            or not copy_id
            or effect.execution_context.working_copy_id != copy_id
            or effect.normalized_action.get("kind") == "external_file"
            or effect.id in published
        ):
            continue
        receipt = effect.result if isinstance(effect.result, dict) else {}
        changes = effect.normalized_action.get("changes", [])
        if not isinstance(changes, list):
            continue
        expanded: list[dict[str, Any]] = []
        for change in changes:
            if not isinstance(change, dict):
                continue
            old_path = change.get("old_path")
            if change.get("kind") == "rename" and isinstance(old_path, str):
                expanded.extend(
                    [
                        {
                            **change,
                            "path": old_path,
                            "after_state": None,
                            "after_artifact_id": None,
                        },
                        {**change, "before_state": None, "before_artifact_id": None},
                    ]
                )
            else:
                expanded.append(change)
        for change in expanded:
            path = change.get("path")
            if not isinstance(path, str):
                continue
            target = effect.target.get("path") == path
            previous = files.get(path)
            before = change.get("before_state")
            after = change.get("after_state")
            files[path] = {
                "path": path,
                "before_state": previous["before_state"] if previous else before,
                "after_state": after,
                "before_snapshot_id": previous["before_snapshot_id"]
                if previous
                else effect.normalized_action.get("before_snapshot_id"),
                "after_snapshot_id": effect.normalized_action.get("after_snapshot_id"),
                "before_artifact_id": previous["before_artifact_id"]
                if previous
                else None
                if before is None
                else receipt.get("before_file_artifact_id")
                if target
                else change.get("before_artifact_id"),
                "after_artifact_id": None
                if after is None
                else receipt.get("after_file_artifact_id")
                if target
                else change.get("after_artifact_id"),
                "continuous": previous["continuous"] and previous["after_state"] == before
                if previous
                else True,
            }
    result = []
    for value in files.values():
        before, after = value.pop("before_state"), value.pop("after_state")
        before = before if isinstance(before, dict) and before.get("kind") == "file" else None
        after = after if isinstance(after, dict) and after.get("kind") == "file" else None
        if before is None:
            value["before_artifact_id"] = None
        if after is None:
            value["after_artifact_id"] = None
        if before is None and after is None:
            continue
        if value["continuous"] and before == after:
            continue
        value["kind"] = "add" if before is None else "delete" if after is None else "modify"
        value["before_hash"] = before.get("digest") if isinstance(before, dict) else None
        value["after_hash"] = after.get("digest") if isinstance(after, dict) else None
        result.append(value)
    return sorted(result, key=lambda item: item["path"])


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
        if answer.turn_id != run.turn_id or not answer.invocation_id:
            return {}
        invocation = await get_invocation(connection, answer.invocation_id)
        if invocation.run_id != run.id or invocation.is_nested:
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
    return {
        "final_message_id": answer.id,
        "verification_status": verification_status,
        "files": files,
    }
