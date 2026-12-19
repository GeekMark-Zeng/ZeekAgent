"""Create frozen previews and select their exact bytes for compatible future model inputs."""

import asyncio
from datetime import timedelta

from langchain_core.messages import message_to_dict
from langchain_core.messages.utils import count_tokens_approximately
from sqlalchemy import insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from zeekagent.adapters.engines.langgraph.context.internal.application.compression_capture import (
    capture,
    verify_capture,
)
from zeekagent.adapters.engines.langgraph.context.internal.application.context_summaries import (
    load_summary,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.live_compression import (
    supports_live_compression,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.manual_summary import (
    generate_summary,
)
from zeekagent.adapters.engines.langgraph.execution.api.job_models import StructuredJobModel
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.engines.runtime.execution.api.runtime import RunConfigurationResolver
from zeekagent.adapters.storage.api.artifact_tables import artifacts as artifact_table
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.compression_tables import compression_previews
from zeekagent.adapters.storage.api.context_revisions import next_context_revision
from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.api.summary_tables import context_summaries
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import Context
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.manual_compression import (
    CompressionApplyResult,
    CompressionCapture,
    CompressionPreview,
    CompressionPreviewResult,
    ContextCompression,
)
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunConfiguration, TurnCreate
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now


class ManualCompressionService:
    def __init__(
        self,
        artifacts: ArtifactService,
        resolver: RunConfigurationResolver,
        model: StructuredJobModel,
    ) -> None:
        self.artifacts, self.resolver, self.model = artifacts, resolver, model
        self.database = artifacts.database
        self.lock = asyncio.Lock()

    async def execute(
        self, session_id: str, request: ContextCompression, version: int, key: str
    ) -> MutationResult:
        if version != request.expected_context_version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match must match expected_context_version.", 422
            )
        path = f"/api/v1/sessions/{session_id}/context/compressions"
        semantics = request.model_dump(mode="json", exclude_none=True)
        headers = {"If-Match": f'"{version}"'}
        async with self.lock:
            replay = await self.database.replay(
                "POST", path, key, semantics, semantic_headers=headers
            )
            if replay is not None:
                return replay
            if request.action == "apply":
                assert request.preview_id is not None
                frozen, preview, artifact = await self._read(session_id, request.preview_id)
                if preview.context_version != version:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The preview has another context version.", 412
                    )
                record = ContextSummaryRecord(
                    artifact_id=artifact.id,
                    artifact_digest=artifact.digest,
                    session_id=session_id,
                    context_epoch=frozen.context_epoch,
                    kind="manual",
                    sources=frozen.sources,
                )
                await load_summary(self.artifacts, record)

                async def apply(transaction: Transaction) -> MutationResult:
                    return await self._apply(transaction, frozen, preview, record)

                return await self.database.mutate(
                    "POST", path, key, semantics, apply, semantic_headers=headers
                )
            session = await ResourceService(self.database).get_session(session_id)
            configuration = await self.resolver.prepare(
                session,
                TurnCreate(
                    input=UserInput.model_validate(
                        {
                            "content_blocks": [
                                {"type": "text", "text": "Preview context compression."}
                            ]
                        }
                    )
                ),
                conversation=False,
            )
            async with self.database.transaction() as transaction:
                frozen = await capture(
                    transaction, self.artifacts, session_id, version, configuration
                )
            summary, usage = await generate_summary(self.model, frozen, self.database)
            now, identifier = utc_now(), new_id("compression")
            data = canonical_json(
                {
                    "document": summary.document.model_dump(mode="json"),
                    "sources": [item.model_dump(mode="json") for item in frozen.sources],
                    "message": message_to_dict(summary.message.model_copy(update={"id": None})),
                }
            ).encode("utf-8")
            digest = await asyncio.to_thread(self.artifacts.blobs.put, data)
            artifact_id = new_id("artifact")
            artifact = Artifact(
                id=artifact_id,
                created_at=now,
                updated_at=now,
                digest=digest,
                byte_length=len(data),
                media_type="application/json",
                filename="context-summary.json",
                status="ready",
                content_url=f"/api/v1/artifacts/{artifact_id}/content",
                origin={
                    "kind": "context",
                    "purpose": "summary",
                    "session_id": session_id,
                    "preview_id": identifier,
                },
            )
            preview = CompressionPreview(
                id=identifier,
                preview_id=identifier,
                created_at=now,
                updated_at=now,
                context_version=version,
                source_message_ids=[source.id for source in frozen.sources],
                summary=summary.message.text,
                tokens_before=frozen.tokens_before,
                tokens_after=frozen.retained_tokens
                + int(count_tokens_approximately([summary.message])),
                expires_at=now
                + timedelta(
                    seconds=read_context_settings(configuration.context).preview_ttl_seconds
                ),
                usage=usage,
            )

            async def publish(transaction: Transaction) -> MutationResult:
                await verify_capture(transaction, frozen)
                await transaction.connection.execute(
                    insert(artifact_table).values(
                        id=artifact.id, snapshot_json=artifact.model_dump(mode="json")
                    )
                )
                await transaction.connection.execute(
                    insert(compression_previews).values(
                        id=identifier,
                        session_id=session_id,
                        artifact_id=artifact.id,
                        capture_json=frozen.model_dump(mode="json"),
                        preview_json=preview.model_dump(mode="json"),
                    )
                )
                for kind, target in [
                    ("artifact", artifact.id),
                    *[("message", source.id) for source in frozen.sources],
                ]:
                    await transaction.connection.execute(
                        sqlite_insert(retention_pins)
                        .values(
                            owner_kind="compression_preview",
                            owner_id=identifier,
                            target_kind=kind,
                            target_id=target,
                            reason="Frozen manual summary preview",
                        )
                        .on_conflict_do_nothing()
                    )
                await transaction.append_event(
                    EventDraft(
                        type="artifact.created",
                        session_id=session_id,
                        payload={
                            "artifact_id": artifact.id,
                            "digest": digest,
                            "byte_length": len(data),
                            "media_type": artifact.media_type,
                        },
                    )
                )
                return MutationResult(
                    status_code=200,
                    body=CompressionPreviewResult(preview=preview).model_dump(mode="json"),
                )

            return await self.database.mutate(
                "POST", path, key, semantics, publish, semantic_headers=headers
            )

    async def _read(
        self, session_id: str, identifier: str
    ) -> tuple[CompressionCapture, CompressionPreview, Artifact]:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(compression_previews).where(
                            compression_previews.c.id == identifier,
                            compression_previews.c.session_id == session_id,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "Compression preview not found in this session.", 404
            )
        return (
            CompressionCapture.model_validate(row["capture_json"]),
            CompressionPreview.model_validate(row["preview_json"]),
            await self.artifacts.get(row["artifact_id"]),
        )

    async def _apply(
        self,
        transaction: Transaction,
        frozen: CompressionCapture,
        preview: CompressionPreview,
        record: ContextSummaryRecord,
    ) -> MutationResult:
        existing = await transaction.connection.scalar(
            select(compression_previews.c.applied_json).where(
                compression_previews.c.id == preview.id
            )
        )
        if existing is not None:
            return MutationResult(status_code=200, body=existing)
        if utc_now() >= preview.expires_at:
            raise ServiceError(ErrorCode.PREVIEW_EXPIRED, "The compression preview expired.", 410)
        await verify_capture(transaction, frozen)
        revision = await next_context_revision(transaction, frozen.session_id)
        await transaction.connection.execute(
            update(sessions)
            .where(sessions.c.id == frozen.session_id)
            .values(version=sessions.c.version + 1, updated_at=utc_now().isoformat())
        )
        await transaction.connection.execute(
            update(context_summaries)
            .where(
                context_summaries.c.session_id == frozen.session_id,
                context_summaries.c.context_epoch == frozen.context_epoch,
                context_summaries.c.kind == "manual",
            )
            .values(active=False)
        )
        await transaction.connection.execute(
            insert(context_summaries).values(
                artifact_id=record.artifact_id,
                session_id=record.session_id,
                context_epoch=record.context_epoch,
                kind="manual",
                active=True,
                created_at=utc_now().isoformat(),
                snapshot_json=record.model_dump(mode="json"),
            )
        )
        now = utc_now()
        projection = Context(
            id=new_id("projection"),
            version=revision,
            created_at=now,
            updated_at=now,
            kind="projection",
            session_id=frozen.session_id,
            context_epoch=frozen.context_epoch,
            message_ids=[*preview.source_message_ids, *frozen.retained_ids],
            message_sources=frozen.sources,
            input_digest=content_digest(
                {"artifact": record.artifact_digest, "history": frozen.history_digest}
            ),
            estimated_input_tokens=preview.tokens_after,
            diagnostics=[
                Diagnostic(
                    code="manual_compression_applied",
                    severity="info",
                    message="The exact preview is selected for compatible future model inputs; "
                    "observed history is unchanged.",
                    details={"artifact_id": record.artifact_id, "preview_id": preview.id},
                )
            ],
        )
        active = await transaction.connection.scalar(
            select(config_snapshots.c.snapshot_json)
            .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
            .join(sessions, sessions.c.active_run_id == runs.c.id)
            .where(sessions.c.id == frozen.session_id)
        )
        compatible = False
        if active is not None:
            configuration = RunConfiguration.model_validate(active)
            compatible = (
                supports_live_compression(configuration)
                and configuration.context_epoch == frozen.context_epoch
            )
        result = CompressionApplyResult(
            context=projection, effective_at="next_model_call" if compatible else "next_turn"
        )
        await transaction.connection.execute(
            update(compression_previews)
            .where(compression_previews.c.id == preview.id)
            .values(applied_json=result.model_dump(mode="json"))
        )
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                session_id=frozen.session_id,
                payload={
                    "resource_id": frozen.session_id,
                    "resource_kind": "context_compression",
                    "version": revision,
                    "config_digest": projection.input_digest,
                },
            )
        )
        return MutationResult(status_code=200, body=result.model_dump(mode="json"))
