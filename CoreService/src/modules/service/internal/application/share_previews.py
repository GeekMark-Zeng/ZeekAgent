"""Create bounded local Gist previews and bind one explicit publication to the exact bytes."""

import asyncio
from datetime import timedelta

from sqlalchemy import insert, select, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.exports import ExportSettings
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.shares import ShareCreate, ShareFile, SharePreview, SharePreviewCreate
from zeekagent.modules.service.internal.application.export_rendering import render_document
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.export_capture import capture_export
from zeekagent.modules.storage.api.jobs import JobService
from zeekagent.modules.storage.api.share_tables import share_previews
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction


def preview_digest(preview: SharePreview) -> str:
    return content_digest(
        {
            "visibility": preview.visibility,
            "description": preview.description,
            "files": [file.model_dump(mode="json") for file in preview.files],
        }
    )


def validate_files(files: list[ShareFile], description: str, settings: ExportSettings) -> None:
    sizes = [len(file.content.encode("utf-8")) for file in files]
    if (
        len(files) > settings.gist_max_files
        or any(size > settings.gist_file_bytes for size in sizes)
        or sum(sizes) + len(description.encode("utf-8")) > settings.gist_total_bytes
    ):
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE,
            "The Gist preview exceeds configured publication limits.",
            413,
        )


class SharePreviewService:
    def __init__(
        self,
        database: Database,
        jobs: JobService,
        artifacts: ArtifactService,
        settings: ExportSettings,
    ) -> None:
        self.database, self.jobs, self.artifacts, self.settings = (
            database,
            jobs,
            artifacts,
            settings,
        )
        self.capacity = asyncio.Semaphore(2)

    async def create(
        self, session_id: str, request: SharePreviewCreate, key: str
    ) -> MutationResult:
        path = f"/api/v1/sessions/{session_id}/share-previews"
        semantics = request.model_dump(mode="json")
        replay = await self.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        async with self.capacity:
            async with self.database.transaction() as transaction:
                document, artifacts, excluded = await capture_export(
                    transaction, session_id, request.options, self.settings.max_bytes
                )
            files: list[ShareFile] = []
            links = {}
            for artifact in artifacts:
                if artifact.media_type.startswith("image/"):
                    excluded.append(artifact.id)
                    continue
                data = await asyncio.to_thread(
                    self.artifacts.blobs.read, artifact.digest, artifact.byte_length
                )
                try:
                    text = data.decode("utf-8")
                    if any(ord(char) < 32 and char not in "\r\n\t" for char in text):
                        raise ValueError("Binary control character.")
                except (UnicodeDecodeError, ValueError):
                    excluded.append(artifact.id)
                    continue
                name = f"artifact-{artifact.digest[7:]}.txt"
                links[artifact.id] = name
                if not any(file.name == name for file in files):
                    files.append(ShareFile(name=name, content=text))
                validate_files(files, request.description, self.settings)
            rendered = await asyncio.to_thread(render_document, document, request.options, links)
            files.insert(
                0, ShareFile(name=rendered.filename, content=rendered.data.decode("utf-8"))
            )
            validate_files(files, request.description, self.settings)
            now = utc_now()
            identifier = new_id("preview")
            preview = SharePreview(
                id=identifier,
                preview_id=identifier,
                created_at=now,
                updated_at=now,
                visibility=request.visibility,
                description=request.description,
                content_digest="sha256:" + "0" * 64,
                files=files,
                excluded_artifact_ids=sorted(set(excluded)),
                expires_at=now + timedelta(seconds=self.settings.preview_ttl_seconds),
            )
            preview.content_digest = preview_digest(preview)

        async def publish(transaction: Transaction) -> MutationResult:
            await transaction.connection.execute(
                insert(share_previews).values(
                    id=identifier,
                    session_id=session_id,
                    workspace_id=document.session.workspace_id,
                    snapshot_json=preview.model_dump(mode="json"),
                )
            )
            return MutationResult(
                status_code=201, body=preview.model_dump(mode="json"), headers={"ETag": '"1"'}
            )

        return await self.database.mutate("POST", path, key, semantics, publish)

    async def accept(self, session_id: str, request: ShareCreate, key: str) -> MutationResult:
        semantics = request.model_dump(mode="json")

        async def accept(transaction: Transaction) -> MutationResult:
            row = (
                (
                    await transaction.connection.execute(
                        select(share_previews).where(
                            share_previews.c.id == request.preview_id,
                            share_previews.c.session_id == session_id,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Share preview not found in this session.", 404
                )
            preview = SharePreview.model_validate(row["snapshot_json"])
            if (
                request.content_digest != preview.content_digest
                or preview_digest(preview) != preview.content_digest
                or request.visibility != preview.visibility
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The publication does not match the reviewed preview.",
                    409,
                )
            if row["job_id"] is not None:
                if row["publish_request_json"] != semantics:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "This preview already belongs to another publication request.",
                        409,
                    )
                return MutationResult.model_validate(row["accepted_json"])
            if preview.expires_at <= utc_now():
                raise ServiceError(ErrorCode.PREVIEW_EXPIRED, "The share preview expired.", 410)
            validate_files(preview.files, preview.description, self.settings)
            accepted = await self.jobs.enqueue_in_transaction(
                transaction,
                "share",
                {
                    "preview": preview.model_dump(mode="json"),
                    "credential_ref": request.credential_ref,
                    "workspace_id": row["workspace_id"],
                },
                recovery_policy="reconcile",
            )
            await transaction.connection.execute(
                update(share_previews)
                .where(share_previews.c.id == preview.id)
                .values(
                    job_id=accepted.body["job_id"],
                    publish_request_json=semantics,
                    accepted_json=accepted.model_dump(mode="json"),
                )
            )
            return accepted

        return await self.database.mutate(
            "POST", f"/api/v1/sessions/{session_id}/shares", key, semantics, accept
        )
