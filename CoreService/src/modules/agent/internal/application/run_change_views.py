"""Review confirmed execution effects from immutable receipts, including partial runs."""

import asyncio
import io
from typing import Any, cast

from pydantic import JsonValue
from sqlalchemy import String, exists, func, or_, select
from sqlalchemy import cast as sql_cast

from zeekagent.domain.change_views import (
    ChangeView,
    FileChangePreview,
    RecordedFileChange,
    RunChanges,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.agent.internal.application.checkpoint_details import (
    recorded_paths,
    verification_cursor,
)
from zeekagent.modules.agent.internal.application.checkpoints import CheckpointService
from zeekagent.modules.agent.internal.application.delivery_line_stats import (
    enrich_files,
    repair_legacy_file,
)
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.change_documents import ChangeDocuments
from zeekagent.modules.storage.api.change_view_diffs import MAX_INPUT_BYTES, text_preview
from zeekagent.modules.storage.api.conversation_tables import sessions
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.recorded_file_changes import coalesce_files
from zeekagent.modules.storage.api.resource_scope import require_session
from zeekagent.modules.storage.api.run_repository import read_run, run_row
from zeekagent.modules.storage.api.run_tables import runs
from zeekagent.modules.storage.api.snapshot_file_change import snapshot_file_change


class RunChangeViews:
    def __init__(self, service: ArtifactService) -> None:
        self.artifacts = service
        self.database = service.database

    async def latest(
        self, session_id: str, limit: int, offset: int, revision: str | None
    ) -> RunChanges | None:
        async with self.database.engine.connect() as connection:
            session = await require_session(connection, session_id)
            successful = exists(
                select(operations.c.id).where(
                    operations.c.run_id == runs.c.id,
                    operations.c.status == "succeeded",
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == session["working_copy_id"],
                    func.json_array_length(
                        operations.c.snapshot_json["normalized_action"]["changes"]
                    )
                    > 0,
                )
            )
            historical = ~exists(select(operations.c.id).where(operations.c.run_id == runs.c.id))
            identifiers = list(
                await connection.scalars(
                    select(runs.c.id)
                    .where(
                        runs.c.session_id == session_id,
                        or_(
                            successful,
                            historical & sql_cast(runs.c.snapshot_json, String).contains('"files"'),
                        ),
                    )
                    .order_by(runs.c.created_at.desc(), runs.c.id.desc())
                )
            )
        for identifier in identifiers:
            _, files, _, _, current = await self.recorded(identifier)
            if files:
                self.check_revision(revision, current)
                return await self.overview(identifier, limit, offset, current)
        if revision is not None:
            self.check_revision(revision, "")
        return None

    async def recorded(self, identifier: str) -> tuple[Run, list[dict[str, Any]], int, int, str]:
        async with self.database.engine.connect() as connection:
            run = await read_run(connection, identifier)
            copy_id = await connection.scalar(
                select(sessions.c.working_copy_id).where(sessions.c.id == run.session_id)
            )
            rows = await connection.scalars(
                select(operations.c.snapshot_json).where(operations.c.run_id == identifier)
            )
            effects = [Operation.model_validate(value) for value in rows]
            owned = [
                effect
                for effect in effects
                if copy_id
                and effect.execution_context.working_copy_id == copy_id
                and effect.normalized_action.get("task_candidate") is not True
                and effect.normalized_action.get("kind") != "external_file"
                and effect.normalized_action.get("changes")
            ]
            unknown = sum(effect.status == "unknown" for effect in owned)
            active = sum(effect.status in {"not_started", "running"} for effect in owned)
            files = coalesce_files(effects, copy_id)
            if not effects:
                for phase in reversed(run.phases):
                    delivery = phase.details.get("delivery")
                    saved = delivery.get("files") if isinstance(delivery, dict) else None
                    if isinstance(saved, list):
                        files = [dict(item) for item in saved if isinstance(item, dict)]
                        break
            snapshots = {
                item.get(f"{side}_snapshot_id") for item in files for side in ("before", "after")
            }
            digests = {item.get(f"{side}_hash") for item in files for side in ("before", "after")}
            references = await connection.scalars(
                select(artifacts.c.snapshot_json).where(
                    artifacts.c.snapshot_json["origin"]["snapshot_id"]
                    .as_string()
                    .in_(snapshots - {None}),
                    artifacts.c.snapshot_json["digest"].as_string().in_(digests - {None}),
                )
            )
            available = {
                (item["origin"]["snapshot_id"], item["digest"]): item["id"] for item in references
            }
            for item in files:
                for side in ("before", "after"):
                    if not item.get(f"{side}_artifact_id"):
                        item[f"{side}_artifact_id"] = available.get(
                            (item.get(f"{side}_snapshot_id"), item.get(f"{side}_hash"))
                        )
        revision = content_digest(
            {"run": run.id, "files": cast(JsonValue, files), "unknown": unknown, "active": active}
        )
        return run, files, unknown, active, revision

    @staticmethod
    def check_revision(expected: str | None, actual: str) -> None:
        if expected is not None and expected != actual:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "Task changes were updated. Refresh the change list.",
                409,
            )

    async def overview(
        self, identifier: str, limit: int, offset: int, revision: str | None
    ) -> RunChanges:
        run, files, unknown, active, current = await self.recorded(identifier)
        self.check_revision(revision, current)
        page = await enrich_files(self.artifacts, files[offset : offset + limit])
        return RunChanges(
            run_id=run.id,
            session_id=run.session_id,
            status=run.status,
            revision=current,
            files=[
                RecordedFileChange.model_validate(
                    {
                        key: value
                        for key, value in item.items()
                        if key in RecordedFileChange.model_fields
                    }
                )
                for item in page
            ],
            total=len(files),
            next_offset=offset + limit if offset + limit < len(files) else None,
            unknown_operations=unknown,
            active_operations=active,
        )

    async def delivered_file(
        self, identifier: str, message_id: str, path: str
    ) -> dict[str, Any] | None:
        async with self.database.engine.connect() as connection:
            run = await read_run(connection, identifier)
        for phase in reversed(run.phases):
            delivery = phase.details.get("delivery")
            if (
                phase.phase != "response"
                or phase.status != "completed"
                or not isinstance(delivery, dict)
                or delivery.get("final_message_id") != message_id
            ):
                continue
            files = delivery.get("files")
            if not isinstance(files, list):
                return None
            item = next((f for f in files if isinstance(f, dict) and f.get("path") == path), None)
            if item and item.get("line_stats_unavailable") == "intervening_changes":
                _, recorded, unknown, active, _ = await self.recorded(identifier)
                if not unknown and not active:
                    current = next((f for f in recorded if f.get("path") == path), None)
                    return repair_legacy_file(item, current)
            return item
        return None

    async def diff(
        self,
        identifier: str,
        path: str,
        revision: str | None,
        delivery_message_id: str | None = None,
        *,
        checkpoint: tuple[CheckpointService, str] | None = None,
        documents: ChangeDocuments | None = None,
        view: ChangeView | None = None,
        document_id: str | None = None,
        offset: int = 0,
    ) -> FileChangePreview:
        scope: tuple[str | None, ...] = ("task", identifier, path, revision, delivery_message_id)
        if checkpoint:
            checkpoints, checkpoint_id = checkpoint
            if revision is not None or delivery_message_id is not None:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Choose one recorded file source.", 422
                )
            async with self.database.engine.connect() as connection:
                run = await read_run(connection, identifier)
            saved = await checkpoints.retained(run, checkpoint_id)
            scope = ("checkpoint", identifier, checkpoint_id, path)
        if documents and view and document_id:
            if not checkpoint:
                async with self.database.engine.connect() as connection:
                    await run_row(connection, identifier)
            return await asyncio.to_thread(documents.read, scope, document_id, view, offset)
        if checkpoint:
            cursor = verification_cursor(saved, run)
            item = None
            if path in recorded_paths(cursor):
                item = await snapshot_file_change(
                    self.artifacts,
                    run.session_id,
                    path,
                    cursor.get("baseline"),
                    cursor.get("snapshot"),
                )
        elif delivery_message_id is None:
            _, files, _, _, current = await self.recorded(identifier)
            self.check_revision(revision, current)
            item = next((item for item in files if item.get("path") == path), None)
        else:
            if revision is not None:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Choose a run revision or a delivery message.", 422
                )
            item = await self.delivered_file(identifier, delivery_message_id, path)
        if item is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The task did not record this file.", 404
            )
        result = FileChangePreview(
            path=path,
            before_artifact_id=item.get("before_artifact_id"),
            after_artifact_id=item.get("after_artifact_id"),
        )
        if item.get("omitted_reason") in ("metadata_only", "snapshot_unavailable"):
            result.omitted_reason = item["omitted_reason"]
            return result
        if item.get("continuous") is False:
            result.omitted_reason = "intervening_changes"
            return result
        contents: list[bytes] = []
        total = 0
        for side in ("before", "after"):
            if item.get("kind") == ("add" if side == "before" else "delete"):
                contents.append(b"")
                continue
            artifact_id = item.get(f"{side}_artifact_id")
            if not artifact_id:
                result.omitted_reason = "snapshot_unavailable"
                return result
            try:
                meta = await self.artifacts.get(artifact_id)
                if meta.status != "ready" or meta.digest != item.get(f"{side}_hash"):
                    result.omitted_reason = "snapshot_unavailable"
                    return result
                total += meta.byte_length
                if not view and total > MAX_INPUT_BYTES:
                    result.omitted_reason = "size_limit"
                    return result
                _, data = await self.artifacts.content(artifact_id)
                contents.append(data)
            except (ServiceError, OSError):
                result.omitted_reason = "snapshot_unavailable"
                return result
        if documents and view:
            return await asyncio.to_thread(
                documents.open,
                scope,
                view,
                result,
                io.BytesIO(contents[0]),
                io.BytesIO(contents[1]),
            )
        rendered = await asyncio.to_thread(text_preview, path, contents[0], contents[1])
        return rendered.model_copy(
            update={
                "before_artifact_id": result.before_artifact_id,
                "after_artifact_id": result.after_artifact_id,
            }
        )
