"""Restartable session exports use frozen input and deterministic attachment bundles."""

import asyncio
import io
import json
import zipfile

from sqlalchemy import insert

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.exports import ExportDocument, ExportOptions, ExportPayload, ExportSettings
from zeekagent.domain.jobs import ExportJobResult, JobResult
from zeekagent.domain.serialization import new_id
from zeekagent.modules.service.internal.application.export_rendering import (
    RenderedDocument,
    render_document,
)
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.export_capture import capture_export, export_payload
from zeekagent.modules.storage.api.jobs import JobLease, JobService
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction


def attachment_name(artifact: Artifact) -> str:
    # Digest names cannot escape the bundle even when an opaque resource ID contains separators.
    return f"attachments/{artifact.digest[7:]}"


def bundle(
    document: ExportDocument,
    options: ExportOptions,
    items: list[tuple[Artifact, bytes]],
    excluded: list[str],
    max_bytes: int,
) -> RenderedDocument:
    links = {artifact.id: attachment_name(artifact) for artifact, _ in items}
    rendered = render_document(document, options, links)
    if not (options.include_images or options.include_artifacts):
        if len(rendered.data) > max_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The export exceeds the configured size limit.", 413
            )
        return rendered
    manifest = {
        "schema_version": "1.0",
        "document": rendered.filename,
        "artifacts": [
            {**artifact.model_dump(mode="json"), "bundle_path": links[artifact.id]}
            for artifact, _ in items
        ],
        "excluded_artifact_ids": excluded,
    }
    files = {
        rendered.filename: rendered.data,
        "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
    }
    files.update({links[artifact.id]: data for artifact, data in items})
    if sum(map(len, files.values())) > max_bytes:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE, "The export exceeds the configured size limit.", 413
        )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    data = output.getvalue()
    if len(data) > max_bytes:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE,
            "The export archive exceeds the configured size limit.",
            413,
        )
    return RenderedDocument("conversation.zip", "application/zip", data)


class ExportService:
    def __init__(
        self,
        database: Database,
        jobs: JobService,
        artifacts: ArtifactService,
        settings: ExportSettings,
    ) -> None:
        self.database = database
        self.jobs = jobs
        self.artifacts = artifacts
        self.settings = settings

    async def accept(self, session_id: str, options: ExportOptions, key: str) -> MutationResult:
        async def capture(transaction: Transaction) -> MutationResult:
            document, selected, excluded = await capture_export(
                transaction, session_id, options, self.settings.max_bytes
            )
            if sum(artifact.byte_length for artifact in selected) > self.settings.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "Selected artifacts exceed the export limit.", 413
                )
            payload = export_payload(document, options, selected, excluded)
            payload["artifact_id"] = new_id("artifact")
            accepted = await self.jobs.enqueue_in_transaction(
                transaction, "export", payload, recovery_policy="restart"
            )
            for artifact in selected:
                await transaction.connection.execute(
                    insert(retention_pins).values(
                        target_kind="artifact",
                        target_id=artifact.id,
                        owner_kind="job",
                        owner_id=accepted.body["job_id"],
                        reason="Frozen export input",
                    )
                )
            return accepted

        return await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{session_id}/exports",
            key,
            options.model_dump(mode="json"),
            capture,
        )

    async def execute(self, lease: JobLease) -> JobResult:
        payload = ExportPayload.model_validate(lease.payload)
        document, options, selected = payload.document, payload.options, payload.artifacts
        items = []
        total = 0
        for artifact in selected:
            total += artifact.byte_length
            if total > self.settings.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "Selected artifacts exceed the export limit.", 413
                )
            data = await asyncio.to_thread(
                self.artifacts.blobs.read, artifact.digest, artifact.byte_length
            )
            items.append((artifact, data))
        excluded = payload.excluded_artifact_ids
        result = await asyncio.to_thread(
            bundle, document, options, items, excluded, self.settings.max_bytes
        )
        identifier = payload.artifact_id
        artifact = await self.artifacts.publish_generated(
            identifier,
            lease.job.id,
            document.session.id,
            result.data,
            result.media_type,
            result.filename,
        )
        return ExportJobResult(artifact_id=artifact.id, format=options.format)
