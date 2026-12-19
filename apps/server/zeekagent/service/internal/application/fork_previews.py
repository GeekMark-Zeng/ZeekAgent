"""Freeze a canonical history prefix and expose only proven file boundaries."""

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.context.api.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.execution.api.mcp_content import McpResultLoader
from zeekagent.adapters.engines.runtime.agent.api.fork_boundaries import describe_boundaries
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import (
    message_versions,
    messages,
    session_messages,
    sessions,
)
from zeekagent.adapters.storage.api.execution_repository import nested_invocation_ids
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.fork_anchors import save_anchor
from zeekagent.adapters.storage.api.fork_tables import fork_anchors, fork_previews
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots, working_copies
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.forks import ForkPreview, ForkPreviewCreate, ForkSettings
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now


class ForkPreviewService:
    def __init__(
        self, database: Database, artifacts: ArtifactService, settings: ForkSettings
    ) -> None:
        self.database, self.artifacts, self.settings = database, artifacts, settings

    async def prepare(self, session_id: str, request: ForkPreviewCreate) -> dict[str, Any]:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            row = (
                (await connection.execute(select(sessions).where(sessions.c.id == session_id)))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            source = session_record(row)
            selected = (
                await connection.execute(
                    select(
                        session_messages.c.ordinal,
                        session_messages.c.context_epoch,
                        func.coalesce(session_messages.c.frozen_version, messages.c.version).label(
                            "version"
                        ),
                    )
                    .join(messages, messages.c.id == session_messages.c.message_id)
                    .where(
                        session_messages.c.session_id == session_id,
                        session_messages.c.message_id == request.message_id,
                    )
                )
            ).one_or_none()
            if selected is None:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The message is not in this session.", 404
                )
            if selected.version != request.expected_message_version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The visible message version changed.", 412
                )
            query = (
                select(session_messages, message_versions.c.snapshot_json)
                .join(
                    messages,
                    messages.c.id == session_messages.c.message_id,
                )
                .join(
                    message_versions,
                    (message_versions.c.message_id == messages.c.id)
                    & (
                        message_versions.c.version
                        == func.coalesce(session_messages.c.frozen_version, messages.c.version)
                    ),
                )
                .where(
                    session_messages.c.session_id == session_id,
                    session_messages.c.ordinal <= selected.ordinal,
                )
                .order_by(session_messages.c.ordinal)
            )
            prefix: list[dict[str, Any]] = []
            records: list[Message] = []
            size = 0
            async with connection.stream(query) as rows:
                async for item in rows.mappings():
                    message = Message.model_validate(item["snapshot_json"])
                    size += len(canonical_json(item["snapshot_json"]).encode("utf-8"))
                    if (
                        len(records) >= self.settings.max_preview_messages
                        or size > self.settings.max_preview_bytes
                    ):
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "The fork prefix exceeds its configured limit.",
                            413,
                        )
                    records.append(message)
                    prefix.append(
                        {
                            "message_id": message.id,
                            "version": message.version,
                            "ordinal": item["ordinal"],
                            "context_epoch": item["context_epoch"],
                            "digest": message.content_digest,
                        }
                    )
            nested = set(
                (
                    await connection.scalars(
                        nested_invocation_ids().where(
                            invocations.c.id.in_(
                                [
                                    message.invocation_id
                                    for message in records
                                    if message.invocation_id
                                ]
                            ),
                        )
                    )
                ).all()
            )
            anchors = list(
                (
                    await connection.execute(
                        select(fork_anchors)
                        .where(
                            fork_anchors.c.source_session_id == session_id,
                            fork_anchors.c.message_ordinal <= selected.ordinal,
                        )
                        .order_by(fork_anchors.c.message_ordinal, fork_anchors.c.id)
                    )
                )
                .mappings()
                .all()
            )
            initial = None
            if source.working_copy_id is not None and source.parent_session_id is None:
                copy = await connection.scalar(
                    select(working_copies.c.snapshot_json).where(
                        working_copies.c.id == source.working_copy_id,
                    )
                )
                initial_id = (
                    copy.get("initial_snapshot_id") or copy["base_snapshot_id"] if copy else None
                )
                if initial_id:
                    initial = await connection.scalar(
                        select(file_snapshots.c.id).where(file_snapshots.c.id == initial_id)
                    )
        effective = [
            message
            for item, message in zip(prefix, records, strict=True)
            if item["context_epoch"] == selected.context_epoch
            and message.invocation_id not in nested
        ]
        projection = await ContextAssembler(
            self.database,
            image_loader=self.artifacts.image_input,
            tool_loader=McpResultLoader(self.artifacts),
            max_projection_bytes=self.settings.max_preview_bytes,
        ).project(
            effective,
            ModelProfile(
                name="structural-fork-projection",
                context_window_tokens=2,
                max_output_tokens=1,
                vision=True,
                tool_calling=True,
                structured_output=True,
                reasoning=True,
            ),
        )
        available = list(
            dict.fromkeys(
                [*([initial] if initial else []), *[anchor["snapshot_id"] for anchor in anchors]]
            )
        )
        exact = list(
            dict.fromkeys(
                anchor["snapshot_id"]
                for anchor in anchors
                if anchor["exact"]
                and anchor["message_id"] == request.message_id
                and anchor["message_version"] == request.expected_message_version
            )
        )
        boundaries = await describe_boundaries(self.database, available, anchors, request)
        omitted = set(projection.omitted_message_ids)
        group_omissions = [
            message.id
            for message in effective
            if message.id in omitted
            and (
                message.role == "tool"
                or any(block.type == "tool_call" for block in message.content_blocks)
            )
        ]
        diagnostics = list(projection.diagnostics)
        if source.workspace_id is not None and len(exact) != 1:
            diagnostics.append(
                Diagnostic(
                    code="fork_file_boundary_required",
                    severity="warning",
                    message="No unique exact file boundary exists for this message version. "
                    "Select a listed saved boundary explicitly; no boundary is substituted.",
                )
            )
        streaming_versions = {
            (message.id, message.version) for message in records if message.status == "streaming"
        }
        return {
            "captured_messages": [
                message.model_dump(mode="json")
                for message in records
                if message.status == "streaming"
            ],
            "captured_anchors": [
                dict(anchor)
                for anchor in anchors
                if (anchor["message_id"], anchor["message_version"]) in streaming_versions
            ],
            "artifact_ids": sorted(
                {
                    block.artifact_id
                    for message in records
                    for block in message.content_blocks
                    if block.artifact_id
                }
            ),
            "source": source.model_dump(mode="json"),
            "prefix": prefix,
            "context_epoch": selected.context_epoch,
            "initial_snapshot_id": initial,
            "projection_digest": content_digest(
                [message.model_dump(mode="json") for message in projection.messages]
            ),
            "public": {
                "history_prefix_hash": content_digest(list(prefix)),
                "requested_message_id": request.message_id,
                "projection_boundary": projection.source_ids[-1] if projection.source_ids else None,
                "omitted_open_group_ids": group_omissions,
                "omitted_message_ids": projection.omitted_message_ids,
                "file_snapshot_ref": exact[0] if len(exact) == 1 else None,
                "available_snapshot_ids": available,
                "available_snapshots": [
                    boundary.model_dump(mode="json") for boundary in boundaries
                ],
                "diagnostics": [item.model_dump(mode="json") for item in diagnostics],
            },
        }

    async def create(
        self, session_id: str, request: ForkPreviewCreate, key: str | None
    ) -> MutationResult:
        prepared: dict[str, Any] = {}

        async def prepare() -> None:
            prepared.update(await self.prepare(session_id, request))

        async def create(transaction: Transaction) -> MutationResult:
            version = await transaction.connection.scalar(
                select(sessions.c.version).where(sessions.c.id == session_id)
            )
            if version != prepared["source"]["version"]:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The source session changed during preview.", 412
                )
            history = HistoryService(self.database)
            for value in prepared["captured_messages"]:
                await history.preserve_version(transaction, Message.model_validate(value))
            for anchor in prepared["captured_anchors"]:
                await save_anchor(
                    transaction,
                    session_id=session_id,
                    ordinal=anchor["message_ordinal"],
                    snapshot_id=anchor["snapshot_id"],
                    message_id=anchor["message_id"],
                    message_version=anchor["message_version"],
                )
            # Retain canonical references, not another copy of the captured message bodies.
            payload = {
                name: value
                for name, value in prepared.items()
                if name not in {"captured_messages", "captured_anchors"}
            }
            now = utc_now()
            identifier = new_id("fork_preview")
            public = ForkPreview(
                id=identifier,
                preview_id=identifier,
                created_at=now,
                updated_at=now,
                expires_at=now + timedelta(seconds=self.settings.preview_ttl_seconds),
                **prepared["public"],
            )
            await transaction.connection.execute(
                insert(fork_previews).values(
                    id=identifier,
                    source_session_id=session_id,
                    expires_at=public.expires_at.isoformat(),
                    snapshot_json=public.model_dump(mode="json"),
                    payload_json=payload,
                )
            )
            for item in prepared["prefix"]:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="message_version",
                        target_id=item["message_id"] + ":" + str(item["version"]),
                        owner_kind="fork_preview",
                        owner_id=identifier,
                        reason="Frozen fork prefix",
                    )
                    .on_conflict_do_nothing()
                )
            for snapshot in public.available_snapshot_ids:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="snapshot",
                        target_id=snapshot,
                        owner_kind="fork_preview",
                        owner_id=identifier,
                        reason="Selectable frozen file boundary",
                    )
                    .on_conflict_do_nothing()
                )
            for artifact_id in prepared["artifact_ids"]:
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="artifact",
                        target_id=artifact_id,
                        owner_kind="fork_preview",
                        owner_id=identifier,
                        reason="Frozen fork attachment reference",
                    )
                    .on_conflict_do_nothing()
                )
            if prepared["initial_snapshot_id"]:
                await save_anchor(
                    transaction,
                    session_id=session_id,
                    ordinal=0,
                    snapshot_id=prepared["initial_snapshot_id"],
                )
            return MutationResult(
                status_code=201, body=public.model_dump(mode="json"), headers={"ETag": '"1"'}
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{session_id}/fork-previews",
            key,
            request.model_dump(mode="json"),
            create,
            prepare=prepare,
        )
