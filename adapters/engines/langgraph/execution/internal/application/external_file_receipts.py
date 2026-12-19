"""Verify immutable external file evidence and attribute manually recovered bytes."""

from pathlib import Path
from typing import cast

from pydantic import JsonValue
from sqlalchemy import insert

from zeekagent.adapters.engines.langgraph.execution.internal.application.file_receipts import (
    PreparedFileReceipt,
)
from zeekagent.adapters.filesystem.api.encoded_files import decode_file_content
from zeekagent.adapters.filesystem.api.text_edits import apply_text_edits
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.encoded_files import MAX_FILE_BYTES, EncodedWriteFileInput
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.external_file_receipts import external_file_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.ports.api.blob_identity import content_digest


async def prepare_external_file_receipt(
    service: ArtifactService, operation: Operation, value: JsonValue
) -> PreparedFileReceipt:
    prepared = PreparedFileReceipt(external_file_receipt(value, operation))
    action = operation.normalized_action
    arguments = action["arguments"]
    assert isinstance(arguments, dict)
    contents = {}
    for side in ("before", "after"):
        identifier = prepared.result[f"{side}_file_artifact_id"]
        if not isinstance(identifier, str):
            continue
        artifact, data = await service.content(identifier)
        origin = artifact.origin
        if artifact.status != "ready" or (
            origin.get("kind") != "upload"
            and (
                origin.get("kind") != "tool"
                or origin.get("operation_id") != operation.id
                or origin.get("run_id") != operation.run_id
                or origin.get("file_stage") != side
            )
        ):
            raise ValueError("The file evidence belongs to another operation or file stage.")
        digest = arguments.get("expected_digest") if side == "before" else prepared.result["digest"]
        if artifact.digest != digest or len(data) > MAX_FILE_BYTES:
            raise ValueError("The file evidence does not match the declared content.")
        prepared.artifacts[identifier] = artifact
        contents[side] = data
    expected = None
    if action["tool"] == "write_file":
        request = EncodedWriteFileInput.model_validate(arguments)
        expected = decode_file_content(cast(str, request.content), request.encoding, MAX_FILE_BYTES)
    elif action["tool"] == "edit_file" and "before" in contents:
        text = contents["before"].decode("utf-8")
        try:
            expected = apply_text_edits(text, arguments, MAX_FILE_BYTES).encode("utf-8")
        except ServiceError as error:
            raise ValueError("The recovered original does not satisfy the frozen edit.") from error
    if expected is not None and (
        len(expected) > MAX_FILE_BYTES or content_digest(expected) != prepared.result["digest"]
    ):
        raise ValueError("The resulting file differs from the frozen content or edit.")
    return prepared


async def publish_reconciled_file(
    transaction: Transaction, operation: Operation, stage: str, source: Artifact
) -> Artifact:
    identifier, now = new_id("artifact"), utc_now()
    resource = source.model_copy(
        update={
            "id": identifier,
            "version": 1,
            "created_at": now,
            "updated_at": now,
            "filename": Path(str(operation.target["path"])).name,
            "content_url": f"/api/v1/artifacts/{identifier}/content",
            "origin": {
                "kind": "tool",
                "operation_id": operation.id,
                "run_id": operation.run_id,
                "file_stage": stage,
                "reconciled_from": source.id,
            },
        }
    )
    await transaction.connection.execute(
        insert(artifacts).values(id=resource.id, snapshot_json=resource.model_dump(mode="json"))
    )
    return resource
