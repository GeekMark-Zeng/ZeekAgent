"""Publish one reviewed preview and journal unknown external outcomes without blind retries."""

import asyncio

from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
from zeekagent.adapters.network.api.gists import GistClient, GistRejected
from zeekagent.adapters.storage.api.jobs import JobLease
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobResult
from zeekagent.domain.operation_receipts import share_receipt
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.shares import SharePreview
from zeekagent.service.internal.application.share_previews import preview_digest


class SharePublisher:
    def __init__(
        self, credentials: CredentialService, operations: OperationService, client: GistClient
    ) -> None:
        self.credentials, self.operations, self.client = credentials, operations, client

    async def execute(self, lease: JobLease) -> JobResult:
        preview = SharePreview.model_validate(lease.payload["preview"])
        if preview_digest(preview) != preview.content_digest:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The frozen preview failed integrity validation.",
                409,
            )
        operation = await self.operations.register(
            "create-gist",
            {
                "tool": "create_gist",
                "preview_id": preview.id,
                "content_digest": preview.content_digest,
            },
            {"url": GistClient.endpoint, "purpose": "publish_reviewed_gist"},
            ExecutionContext(mode="trusted_local"),
            job_id=lease.job.id,
        )
        if operation.status == "succeeded":
            try:
                return share_receipt(operation.result, preview)
            except ValueError:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The reconciled publication result differs from the preview.",
                    409,
                ) from None
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the existing Gist operation before continuing.",
                409,
                details={"operation_id": operation.id},
            )
        credential_ref = lease.payload["credential_ref"]
        workspace_id = lease.payload["workspace_id"]
        assert isinstance(credential_ref, str) and (
            workspace_id is None or isinstance(workspace_id, str)
        )
        token = await self.credentials.resolve(
            credential_ref, kind="github_token", workspace_id=workspace_id
        )
        if not isinstance(token, str):
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "Gist publication requires a token credential.",
                503,
            )
        effect = await self.operations.record_start(operation.id, operation.version)
        try:
            result = await self.client.create(preview, token)
        except GistRejected:
            await self.operations.record_result(effect, "failed", None)
            raise
        except BaseException as error:
            await self.operations.record_result(effect, "unknown", None)
            if isinstance(error, asyncio.CancelledError):
                raise
            if not isinstance(error, Exception):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The Gist publication outcome is unknown; reconcile it before retrying.",
                409,
                details={"operation_id": operation.id},
            ) from None
        await self.operations.record_result(effect, "succeeded", result.model_dump(mode="json"))
        return result
