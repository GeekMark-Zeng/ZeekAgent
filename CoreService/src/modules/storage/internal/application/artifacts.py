"""Publish uploaded artifacts and resolve verified model inputs."""

import asyncio
import base64
import re
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.artifacts import Artifact, ArtifactPage, ArtifactUploadMetadata
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.storage.internal.application.context_history import ContextHistoryQueries
from zeekagent.modules.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.modules.storage.internal.persistence.blobs import BlobStore
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    sessions,
    turns,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.modules.storage.internal.persistence.pagination import Paginator
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.modules.storage.internal.persistence.working_copy_tables import file_snapshots


def sniff_media(data: bytes, declared: str, purpose: str) -> str:
    declared = declared.split(";", 1)[0].strip().lower()
    image = None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        image = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        image = "image/jpeg"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        image = "image/gif"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        image = "image/webp"
    generic = declared in {"", "application/octet-stream"}
    if image and (generic or declared == image):
        return image
    if not image and (generic or declared.startswith("text/") or declared == "application/json"):
        try:
            text = data.decode("utf-8")
            if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
                raise ValueError("Binary control character.")
            return "text/plain" if generic else declared
        except (UnicodeDecodeError, ValueError):
            pass
    if purpose in {"import", "evidence"}:
        return "application/octet-stream"
    raise ServiceError(
        ErrorCode.UNSUPPORTED_MEDIA_TYPE,
        "Message artifacts require UTF-8 text or a supported image with a matching MIME type.",
        415,
    )


def display_filename(value: str | None) -> str | None:
    if value is None:
        return None
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:240]
    return name if name not in {"", ".", ".."} else None


class ArtifactService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.history = ContextHistoryQueries(database)
        self.blobs = BlobStore(
            settings.data_dir,
            max(
                settings.max_request_bytes,
                settings.exports.max_bytes,
                settings.working_copies.max_file_bytes,
                settings.processes.max_output_bytes,
                settings.web.max_response_bytes,
            ),
        )
        self.paginator = Paginator(database)

    async def upload(
        self, data: bytes, declared: str, metadata: ArtifactUploadMetadata, key: str
    ) -> MutationResult:
        media_type = sniff_media(data, declared, metadata.purpose)
        digest = content_digest(data)
        semantics = metadata.model_dump(mode="json")
        semantics.update(digest=digest, media_type=media_type, byte_length=len(data))

        async def prepare() -> None:
            await asyncio.to_thread(self.blobs.put, data)

        async def publish(transaction: Transaction) -> MutationResult:
            if (
                metadata.session_id is not None
                and await transaction.connection.scalar(
                    select(sessions.c.id).where(sessions.c.id == metadata.session_id)
                )
                is None
            ):
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            identifier = new_id("artifact")
            now = utc_now()
            resource = Artifact(
                id=identifier,
                created_at=now,
                updated_at=now,
                digest=digest,
                media_type=media_type,
                byte_length=len(data),
                filename=display_filename(metadata.filename),
                status="ready",
                content_url=f"/api/v1/artifacts/{identifier}/content",
                origin={
                    "kind": "upload",
                    "purpose": metadata.purpose,
                    "session_id": metadata.session_id,
                },
            )
            body = resource.model_dump(mode="json")
            await transaction.connection.execute(
                insert(artifacts).values(id=identifier, snapshot_json=body)
            )
            await transaction.append_event(
                EventDraft(
                    type="artifact.created",
                    session_id=metadata.session_id,
                    payload={
                        "artifact_id": identifier,
                        "digest": digest,
                        "media_type": media_type,
                        "byte_length": len(data),
                    },
                )
            )
            return MutationResult(
                status_code=201,
                body=body,
                headers={
                    "Location": f"/api/v1/artifacts/{identifier}",
                    "ETag": '"1"',
                },
            )

        return await self.database.mutate(
            "POST", "/api/v1/artifacts", key, semantics, publish, prepare=prepare
        )

    async def get(self, artifact_id: str) -> Artifact:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(artifacts.c.snapshot_json).where(artifacts.c.id == artifact_id)
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Artifact not found.", 404)
        return Artifact.model_validate(value)

    async def metadata_many(self, identifiers: set[str]) -> dict[str, Artifact]:
        async with self.database.engine.connect() as connection:
            rows = await connection.scalars(
                select(artifacts.c.snapshot_json).where(artifacts.c.id.in_(identifiers))
            )
            return {item["id"]: Artifact.model_validate(item) for item in rows}

    async def publish_generated(
        self,
        identifier: str,
        job_id: str,
        session_id: str | None,
        data: bytes,
        media_type: str,
        filename: str,
    ) -> Artifact:
        digest = content_digest(data)
        semantics: dict[str, JsonValue] = {
            "job_id": job_id,
            "session_id": session_id,
            "digest": digest,
            "byte_length": len(data),
            "media_type": media_type,
            "filename": display_filename(filename),
        }

        async def prepare() -> None:
            await asyncio.to_thread(self.blobs.put, data)

        async def publish(transaction: Transaction) -> MutationResult:
            for table, owner_id in ((jobs, job_id), (sessions, session_id)):
                if owner_id is None:
                    continue
                if (
                    await transaction.connection.scalar(
                        select(table.c.id).where(table.c.id == owner_id)
                    )
                    is None
                ):
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND, "The artifact owner is missing.", 404
                    )
            now = utc_now()
            artifact = Artifact(
                id=identifier,
                created_at=now,
                updated_at=now,
                digest=digest,
                media_type=media_type,
                byte_length=len(data),
                filename=display_filename(filename),
                status="ready",
                content_url=f"/api/v1/artifacts/{identifier}/content",
                origin={"kind": "generated", "job_id": job_id, "session_id": session_id},
            )
            await transaction.connection.execute(
                insert(artifacts).values(
                    id=identifier, snapshot_json=artifact.model_dump(mode="json")
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="artifact",
                    target_id=identifier,
                    owner_kind="job",
                    owner_id=job_id,
                    reason="Generated job result",
                )
            )
            await transaction.append_event(
                EventDraft(
                    type="artifact.created",
                    session_id=session_id,
                    job_id=job_id,
                    payload={
                        "artifact_id": identifier,
                        "digest": digest,
                        "media_type": media_type,
                        "byte_length": len(data),
                    },
                )
            )
            return MutationResult(status_code=201, body=artifact.model_dump(mode="json"))

        result = await self.database.mutate(
            "POST", "/internal/generated-artifacts", identifier, semantics, publish, prepare=prepare
        )
        return Artifact.model_validate(result.body)

    async def content(self, artifact_id: str) -> tuple[Artifact, bytes]:
        resource = await self.get(artifact_id)
        data = await asyncio.to_thread(self.blobs.read, resource.digest, resource.byte_length)
        return resource, data

    async def image_input(
        self, artifact_id: str, detail: Literal["auto", "low", "high"]
    ) -> dict[str, Any]:
        resource, data = await self.content(artifact_id)
        if (
            not resource.media_type.startswith("image/")
            or resource.origin.get("purpose") == "import"
        ):
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE, "The artifact is not a message image.", 415
            )
        return {
            "type": "image_url",
            "image_url": {
                "url": f"data:{resource.media_type};base64,"
                + base64.b64encode(data).decode("ascii"),
                "detail": detail,
            },
        }

    async def list_run(
        self,
        run_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ArtifactPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            turn_id = await transaction.connection.scalar(
                select(runs.c.turn_id).where(runs.c.id == run_id)
            )
            if turn_id is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Run not found.", 404)
            source = await transaction.connection.scalar(
                select(turns.c.input_json).where(turns.c.id == turn_id)
            )
            references = set((source or {}).get("attachments", []))
            blocks = (
                (
                    await transaction.connection.execute(
                        select(messages.c.content_json).where(messages.c.turn_id == turn_id)
                    )
                )
                .scalars()
                .all()
            )
            for group in blocks:
                references.update(
                    block["artifact_id"] for block in group if block.get("artifact_id")
                )
            snapshot_output = (
                select(operations.c.id)
                .join(
                    file_snapshots,
                    (
                        file_snapshots.c.id
                        == operations.c.snapshot_json["normalized_action"][
                            "before_snapshot_id"
                        ].as_string()
                    )
                    | (
                        file_snapshots.c.id
                        == operations.c.snapshot_json["normalized_action"][
                            "after_snapshot_id"
                        ].as_string()
                    ),
                )
                .where(
                    operations.c.run_id == run_id,
                    artifacts.c.snapshot_json["origin"]["kind"].as_string() == "snapshot",
                    artifacts.c.snapshot_json["origin"]["run_id"].as_string() == run_id,
                    artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string()
                    == file_snapshots.c.id,
                    (
                        artifacts.c.snapshot_json["digest"].as_string()
                        == file_snapshots.c.snapshot_json["manifest"]["digest"].as_string()
                    )
                    | (
                        artifacts.c.snapshot_json["filename"].as_string()
                        == operations.c.snapshot_json["target"]["path"].as_string()
                    ),
                )
                .correlate(artifacts)
                .exists()
            )
            values = (
                (
                    await transaction.connection.execute(
                        select(artifacts.c.snapshot_json)
                        .where(
                            artifacts.c.id.in_(references)
                            | snapshot_output
                            | (
                                select(operations.c.id)
                                .where(
                                    operations.c.run_id == run_id,
                                    operations.c.snapshot_json["normalized_action"][
                                        "kind"
                                    ].as_string()
                                    == "external_file",
                                    artifacts.c.snapshot_json["origin"]["kind"].as_string()
                                    == "tool",
                                    artifacts.c.snapshot_json["origin"]["operation_id"].as_string()
                                    == operations.c.id,
                                    artifacts.c.snapshot_json["origin"]["run_id"].as_string()
                                    == run_id,
                                    artifacts.c.snapshot_json["origin"]["file_stage"]
                                    .as_string()
                                    .in_(["before", "after"]),
                                )
                                .correlate(artifacts)
                                .exists()
                            )
                            | (
                                (
                                    artifacts.c.snapshot_json["origin"]["kind"].as_string()
                                    == "context"
                                )
                                & (
                                    artifacts.c.snapshot_json["origin"]["run_id"].as_string()
                                    == run_id
                                )
                            )
                            | (
                                (
                                    artifacts.c.snapshot_json["origin"]["kind"].as_string()
                                    == "process"
                                )
                                & (
                                    artifacts.c.snapshot_json["origin"]["run_id"].as_string()
                                    == run_id
                                )
                                & artifacts.c.snapshot_json["origin"]["complete"].as_boolean()
                            )
                        )
                        .order_by(artifacts.c.id)
                    )
                )
                .scalars()
                .all()
            )
            return list(values)

        page = await self.paginator.page(
            {"resource": "run_artifacts", "run_id": run_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ArtifactPage.model_validate(page.model_dump())
