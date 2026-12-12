"""Reject unusable successful reconciliation before consuming an unknown operation."""

import asyncio
from dataclasses import dataclass, field

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_receipts import owns_file_snapshots
from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.operation_receipts import (
    git_receipt,
    process_output_receipt,
    process_receipt,
    share_receipt,
)
from zeekagent.domain.operations import Operation, OperationResolution
from zeekagent.domain.processes import Process
from zeekagent.domain.shares import SharePreview
from zeekagent.modules.capabilities.mcp.api.mcp_receipts import decode_receipt, receipt_artifact_id
from zeekagent.modules.execution.internal.application.command_receipts import (
    prepare_command_publication_receipt,
)
from zeekagent.modules.execution.internal.application.external_file_receipts import (
    prepare_external_file_receipt,
    publish_reconciled_file,
)
from zeekagent.modules.execution.internal.application.file_receipts import (
    PreparedFileReceipt,
    prepare_file_receipt,
    prepare_process_snapshots,
    recheck_file_snapshots,
)
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.jobs import job_row
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.process_records import publish_reconciled_output
from zeekagent.modules.storage.api.process_tables import processes
from zeekagent.modules.storage.api.transactions import Transaction


@dataclass
class ResolutionPreparation:
    result: JsonValue
    artifacts: dict[str, Artifact] = field(default_factory=dict)
    process: Process | None = None
    files: PreparedFileReceipt | None = None
    source_operation: Operation | None = None


async def prepare_resolution_artifacts(
    service: ArtifactService, operation: Operation, request: OperationResolution
) -> ResolutionPreparation:
    prepared = ResolutionPreparation(request.result)
    if request.outcome != "confirmed_succeeded":
        if request.outcome == "confirmed_not_executed" and operation.normalized_action.get(
            "tool"
        ) in {
            "apply_publication_file",
            "apply_task_changes",
            "apply_command_changes",
        }:
            from zeekagent.modules.execution.internal.application.publication_receipts import (
                check_unexecuted_publication,
            )

            try:
                await check_unexecuted_publication(service, operation)
            except ValueError as error:
                raise ServiceError(ErrorCode.INVALID_REQUEST, str(error), 422) from None
        return prepared
    schema = "MCP result artifact"
    try:
        if operation.normalized_action.get("tool") in {
            "apply_task_changes",
            "apply_publication_file",
        }:
            from zeekagent.modules.execution.internal.application.publication_receipts import (
                prepare_publication_receipt,
            )

            schema = "Publication receipt"
            prepared.files = await prepare_publication_receipt(service, operation, request.result)
            prepared.result = prepared.files.result
            return prepared
        if operation.normalized_action.get("tool") == "apply_command_changes":
            schema = "Command publication receipt"
            prepared.files, prepared.source_operation = await prepare_command_publication_receipt(
                service, operation, request.result
            )
            prepared.result = prepared.files.result
            prepared.artifacts.update(prepared.files.artifacts)
            return prepared
        if operation.normalized_action.get("kind") == "external_file":
            schema = "External file effect receipt"
            prepared.files = await prepare_external_file_receipt(service, operation, request.result)
            prepared.result = prepared.files.result
            prepared.artifacts.update(prepared.files.artifacts)
            return prepared
        if owns_file_snapshots(operation):
            schema = "File effect receipt"
            prepared.files = await prepare_file_receipt(service, operation, request.result)
            prepared.result = prepared.files.result
            prepared.artifacts.update(prepared.files.artifacts)
            return prepared
        if operation.normalized_action.get("kind") in ("mcp_tool", "mcp_round"):
            identifier = receipt_artifact_id(operation, request.result)
            artifact, data = await service.content(identifier)
            if (
                artifact.origin.get("kind") == "tool"
                and artifact.origin.get("operation_id") != operation.id
            ) or artifact.origin.get("run_id", operation.run_id) != operation.run_id:
                raise ValueError("The saved artifact belongs to another operation.")
            await asyncio.to_thread(decode_receipt, operation, request.result, data)
            prepared.artifacts[identifier] = artifact
            return prepared
        async with service.database.engine.connect() as connection:
            value = await connection.scalar(
                select(processes.c.snapshot_json).where(processes.c.operation_id == operation.id)
            )
        if value is None:
            return prepared
        schema = "Process result"
        process = Process.model_validate(value)
        prepared.process = process
        prepared.result = result = process_receipt(request.result, process, operation)
        prepared.files = await prepare_process_snapshots(service, operation, result)
        prepared.artifacts.update(prepared.files.artifacts)
        for stream in ("stdout", "stderr"):
            output_id = result[f"{stream}_artifact_id"]
            if isinstance(output_id, str):
                artifact, _ = await service.content(output_id)
                process_output_receipt(artifact, process, stream)
                prepared.artifacts[output_id] = artifact
        return prepared
    except (ValueError, TypeError, RecursionError):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The receipt must contain a valid result for the matching operation.",
            422,
            details={"field": "result", "result_schema": schema},
        ) from None


async def validate_resolution_receipt(
    transaction: Transaction,
    operation: Operation,
    request: OperationResolution,
    prepared: ResolutionPreparation,
) -> JsonValue:
    if prepared.source_operation is not None:
        value = await transaction.connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.id == prepared.source_operation.id
            )
        )
        if value is None or Operation.model_validate(value) != prepared.source_operation:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The source command changed before publication reconciliation.",
                409,
            )
    if prepared.files is not None:
        await recheck_file_snapshots(transaction, operation, prepared.files)
    for identifier, expected in prepared.artifacts.items():
        value = await transaction.connection.scalar(
            select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
        )
        if value is None or Artifact.model_validate(value) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The verified receipt artifact changed before reconciliation.",
                409,
            )
    if prepared.files is not None and operation.normalized_action.get("kind") == "external_file":
        result = dict(prepared.files.result)
        for stage in ("before", "after"):
            file_identifier = result[f"{stage}_file_artifact_id"]
            source = (
                prepared.artifacts.get(file_identifier)
                if isinstance(file_identifier, str)
                else None
            )
            if source is not None and source.origin.get("kind") == "upload":
                published = await publish_reconciled_file(transaction, operation, stage, source)
                result[f"{stage}_file_artifact_id"] = published.id
                prepared.artifacts[published.id] = published
        prepared.result = result
    if prepared.process is not None:
        value = await transaction.connection.scalar(
            select(processes.c.snapshot_json).where(processes.c.id == prepared.process.id)
        )
        if (
            value is None
            or Process.model_validate(value) != prepared.process
            or prepared.process.status in {"starting", "running", "stopping"}
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Wait for the process to settle and recheck its current result.",
                409,
            )
        assert isinstance(prepared.result, dict)
        result = dict(prepared.result)
        for stream in ("stdout", "stderr"):
            output_id = result[f"{stream}_artifact_id"]
            artifact = prepared.artifacts.get(output_id) if isinstance(output_id, str) else None
            if artifact is not None and artifact.origin.get("kind") == "upload":
                published = await publish_reconciled_output(
                    transaction, prepared.process, stream, artifact
                )
                result[f"{stream}_artifact_id"] = published.id
                prepared.artifacts[published.id] = published
        prepared.result = result
    if request.outcome != "confirmed_succeeded" or operation.job_id is None:
        return prepared.result
    owner = await job_row(transaction, operation.job_id)
    kind, action = owner["kind"], operation.normalized_action.get("tool")
    schema = None
    try:
        if kind == "share" and action == "create_gist":
            schema = "ShareJobResult"
            preview = SharePreview.model_validate(owner["payload_json"]["preview"])
            share_receipt(request.result, preview)
        elif kind == "git" and action in {"git_commit", "git_push", "git_pull"}:
            schema = "GitJobResult"
            payload = GitJobPayload.model_validate(owner["payload_json"])
            git_receipt(request.result, operation.id, payload)
    except ValueError:
        # Do not include submitted receipt values or persisted configuration in public errors.
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The successful receipt must match the frozen operation before reconciliation.",
            422,
            details={"field": "result", "result_schema": schema},
        ) from None
    return prepared.result
