"""Create independent sessions from frozen prefixes without cloning execution state."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import insert, select, tuple_

from zeekagent.application.agents import AgentService
from zeekagent.application.fork_grants import inherit_network_grants
from zeekagent.application.jobs import JobLease, JobService
from zeekagent.application.resources import configuration_event, session_record
from zeekagent.application.working_copies import WorkingCopyService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.forks import ForkCreate, ForkPreview
from zeekagent.domain.jobs import ForkJobResult, JobResult, WorkingCopyJobResult
from zeekagent.domain.resources import Session
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.persistence.conversation_tables import message_versions, session_messages, sessions
from zeekagent.persistence.fork_anchors import save_anchor
from zeekagent.persistence.fork_tables import fork_anchors, fork_previews
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.transactions import Database, MutationResult, Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies


class ForkService:
    def __init__(
        self, database: Database, jobs: JobService, copies: WorkingCopyService, agents: AgentService
    ) -> None:
        self.database, self.jobs, self.copies, self.agents = database, jobs, copies, agents

    async def create(self, source_id: str, request: ForkCreate, key: str | None) -> MutationResult:
        async def prepare() -> None:
            async with self.database.engine.connect() as connection:
                payload = await connection.scalar(
                    select(fork_previews.c.payload_json).where(
                        fork_previews.c.id == request.preview_id,
                        fork_previews.c.source_session_id == source_id,
                    )
                )
            if payload is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Fork preview not found.", 404)
            await self.agents.bind_main(
                payload["source"]["mode"], payload["source"]["workspace_id"]
            )

        async def create(transaction: Transaction) -> MutationResult:
            row = (
                (
                    await transaction.connection.execute(
                        select(fork_previews).where(
                            fork_previews.c.id == request.preview_id,
                            fork_previews.c.source_session_id == source_id,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Fork preview not found.", 404)
            preview = ForkPreview.model_validate(row["snapshot_json"])
            payload = row["payload_json"]
            source_row = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == source_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if source_row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Source session not found.", 404)
            from zeekagent.persistence.resource_scope import require_session

            await require_session(transaction.connection, source_id, writable=True)
            source = session_record(source_row)
            if preview.expires_at <= utc_now():
                raise ServiceError(ErrorCode.PREVIEW_EXPIRED, "The fork preview expired.", 410)
            if source.version != payload["source"]["version"]:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The source session configuration changed.", 412
                )
            if (
                request.history_prefix_hash != preview.history_prefix_hash
                or content_digest(payload["prefix"]) != request.history_prefix_hash
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The frozen prefix digest does not match.", 409
                )
            if source.workspace_id is None:
                if request.file_snapshot_ref is not None:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "Workspace-free forks require a null file boundary.",
                        422,
                    )
            elif (
                request.file_snapshot_ref is not None
                and request.file_snapshot_ref not in preview.available_snapshot_ids
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Select an available file boundary explicitly.",
                    409,
                )
            elif request.file_snapshot_ref is not None:
                expected = next(
                    (
                        boundary.digest
                        for boundary in preview.available_snapshots
                        if boundary.snapshot_id == request.file_snapshot_ref
                    ),
                    None,
                )
                observed = await transaction.connection.scalar(
                    select(file_snapshots.c.snapshot_json["manifest"]["digest"].as_string()).where(
                        file_snapshots.c.id == request.file_snapshot_ref
                    )
                )
                if expected is None or observed != expected:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The preview's file snapshot digest is no longer available.",
                        409,
                    )
            now = utc_now()
            child = Session(
                id=new_id("session"),
                created_at=now,
                updated_at=now,
                workspace_id=source.workspace_id,
                title=request.title or source.title + " (fork)",
                mode=source.mode,
                model_ref=source.model_ref,
                reasoning_effort=source.reasoning_effort,
                execution_mode=source.execution_mode,
                permission_level=source.permission_level,
                parent_session_id=source.id,
                context_epoch=payload["context_epoch"],
            )
            await transaction.connection.execute(
                insert(sessions).values(
                    id=child.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    workspace_id=child.workspace_id,
                    title=child.title,
                    default_agent=child.mode,
                    model_ref=child.model_ref,
                    reasoning_effort=child.reasoning_effort,
                    execution_mode=child.execution_mode,
                    permission_level=child.permission_level,
                    parent_session_id=child.parent_session_id,
                    context_epoch=child.context_epoch,
                )
            )
            await self.inherit_prefix(
                transaction,
                source.id,
                child.id,
                payload["prefix"],
                set(preview.available_snapshot_ids),
            )
            for artifact_id in payload.get("artifact_ids", []):
                await transaction.connection.execute(
                    insert(retention_pins).values(
                        target_kind="artifact",
                        target_id=artifact_id,
                        owner_kind="session",
                        owner_id=child.id,
                        reason="Inherited attachment reference",
                    )
                )
            await inherit_network_grants(transaction, source, child)
            job_payload: dict[str, JsonValue] = {
                "session_id": child.id,
                "preview_id": preview.id,
                "projection_boundary": preview.projection_boundary,
            }
            if child.workspace_id is not None:
                child.working_copy_id = await self.copies.allocate(
                    transaction,
                    child,
                    source_snapshot_id=request.file_snapshot_ref,
                    job_kind="fork",
                    job_payload=job_payload,
                )
                job_id = await transaction.connection.scalar(
                    select(working_copies.c.job_id).where(
                        working_copies.c.id == child.working_copy_id,
                    )
                )
                assert isinstance(job_id, str)
            else:
                accepted = await self.jobs.enqueue_in_transaction(
                    transaction,
                    "fork",
                    {
                        **job_payload,
                        "working_copy_id": None,
                    },
                    recovery_policy="restart",
                )
                job_id = str(accepted.body["job_id"])
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="fork_preview",
                    target_id=preview.id,
                    owner_kind="job",
                    owner_id=job_id,
                    reason="Frozen fork creation input",
                )
            )
            await configuration_event(transaction, "session", child)
            return MutationResult(
                status_code=202,
                body={
                    "job_id": job_id,
                    "status": "queued",
                    "links": {
                        "job": "/api/v1/jobs/" + job_id,
                        "session": "/api/v1/sessions/" + child.id,
                    },
                },
                headers={"Location": "/api/v1/jobs/" + job_id},
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{source_id}/forks",
            key,
            request.model_dump(mode="json"),
            create,
            prepare=prepare,
        )

    async def inherit_prefix(
        self,
        transaction: Transaction,
        source_id: str,
        child_id: str,
        prefix: list[dict[str, Any]],
        available_snapshots: set[str],
    ) -> None:
        for offset in range(0, len(prefix), 250):
            batch = prefix[offset : offset + 250]
            rows = (
                (
                    await transaction.connection.execute(
                        select(message_versions).where(
                            tuple_(message_versions.c.message_id, message_versions.c.version).in_(
                                [(item["message_id"], item["version"]) for item in batch]
                            )
                        )
                    )
                )
                .mappings()
                .all()
            )
            versions = {(row["message_id"], row["version"]): row["snapshot_json"] for row in rows}
            for item in batch:
                saved = versions.get((item["message_id"], item["version"]))
                if saved is None or saved["content_digest"] != item["digest"]:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The frozen message version is unavailable.",
                        409,
                    )
            await transaction.connection.execute(
                insert(session_messages),
                [
                    {
                        "session_id": child_id,
                        "ordinal": item["ordinal"],
                        "message_id": item["message_id"],
                        "frozen_version": item["version"],
                        "inherited_from": source_id,
                        "pinned": item["pinned"],
                        "context_epoch": item["context_epoch"],
                    }
                    for item in batch
                ],
            )
            await transaction.connection.execute(
                insert(retention_pins),
                [
                    {
                        "target_kind": "message_version",
                        "target_id": item["message_id"] + ":" + str(item["version"]),
                        "owner_kind": "session",
                        "owner_id": child_id,
                        "reason": "Frozen inherited history",
                    }
                    for item in batch
                ],
            )
        last = prefix[-1]["ordinal"]
        anchors = list(
            (
                await transaction.connection.execute(
                    select(fork_anchors).where(
                        fork_anchors.c.source_session_id == source_id,
                        fork_anchors.c.message_ordinal <= last,
                    )
                )
            )
            .mappings()
            .all()
        )
        versions = {item["message_id"]: item["version"] for item in prefix}
        for anchor in anchors:
            if anchor["snapshot_id"] not in available_snapshots:
                continue
            if anchor["exact"] and versions.get(anchor["message_id"]) != anchor["message_version"]:
                continue
            await save_anchor(
                transaction,
                session_id=child_id,
                ordinal=anchor["message_ordinal"],
                snapshot_id=anchor["snapshot_id"],
                message_id=anchor["message_id"],
                message_version=anchor["message_version"],
            )

    async def execute(self, lease: JobLease) -> JobResult:
        copy_id = lease.payload.get("working_copy_id")
        root = None
        if copy_id is not None:
            result = await self.copies.execute(lease)
            assert isinstance(result, WorkingCopyJobResult)
            root = result.root_path
        return ForkJobResult(
            session_id=str(lease.payload["session_id"]),
            working_copy_id=str(copy_id) if copy_id is not None else None,
            projection_boundary=str(lease.payload["projection_boundary"])
            if lease.payload.get("projection_boundary") is not None
            else None,
            root_path=root,
        )
