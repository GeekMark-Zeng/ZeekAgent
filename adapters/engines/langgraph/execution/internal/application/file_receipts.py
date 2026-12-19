"""Verify retained file snapshots outside write transactions, then fence their metadata."""

import asyncio
from dataclasses import dataclass, field

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.change_diffs import manifest_states
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots, working_copies
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_receipts import SIDES, file_changes, file_receipt
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json, content_digest


@dataclass
class PreparedFileReceipt:
    result: dict[str, JsonValue]
    artifacts: dict[str, Artifact] = field(default_factory=dict)
    snapshots: dict[str, dict[str, JsonValue]] = field(default_factory=dict)


def validate_snapshot_state(operation: Operation, side: str, manifest: FileManifest) -> None:
    states = manifest_states(manifest)
    for item in file_changes(operation):
        expected = item.before_state if side == "before" else item.after_state
        if states.get(item.path) != expected:
            raise ValueError("The snapshot does not match the frozen file state.")
    if operation.normalized_action.get("tool") == "delete_directory" and side == "before":
        root = str(operation.target["path"])
        tree: list[JsonValue] = [
            {"path": path, "state": state.model_dump(mode="json")}
            for path, state in sorted(states.items())
            if path == root or path.startswith(root + "/")
        ]
        if content_digest(tree) != operation.normalized_action["tree_digest"]:
            raise ValueError("The snapshot does not match the complete deleted directory.")


def validate_snapshot_artifact(artifact: Artifact, operation: Operation, snapshot_id: str) -> None:
    if (
        artifact.origin.get("kind") != "snapshot"
        or artifact.origin.get("snapshot_id") != snapshot_id
        or artifact.origin.get("run_id") != operation.run_id
    ):
        raise ValueError("The artifact belongs to another snapshot or execution line.")


async def prepare_file_receipt(
    service: ArtifactService, operation: Operation, result: JsonValue
) -> PreparedFileReceipt:
    prepared = PreparedFileReceipt(file_receipt(result, operation))
    for side in SIDES:
        identifier = prepared.result[f"{side}_snapshot_id"]
        if not isinstance(identifier, str):
            continue
        artifact_id = prepared.result[f"{side}_manifest_artifact_id"]
        assert isinstance(artifact_id, str)
        manifest = await prepare_owned_snapshot(
            service,
            operation,
            prepared,
            identifier,
            str(operation.target["workspace_id"]),
            artifact_id,
        )
        validate_snapshot_state(operation, side, manifest)
        file_id = prepared.result[f"{side}_file_artifact_id"]
        if isinstance(file_id, str):
            artifact, _ = await service.content(file_id)
            validate_snapshot_artifact(artifact, operation, identifier)
            entry = next(item for item in manifest.files if item.path == operation.target["path"])
            if (artifact.digest, artifact.byte_length) != (entry.digest, entry.byte_length):
                raise ValueError("The file artifact does not match the snapshot entry.")
            prepared.artifacts[file_id] = artifact
    return prepared


async def prepare_process_snapshots(
    service: ArtifactService, operation: Operation, result: dict[str, JsonValue]
) -> PreparedFileReceipt:
    prepared = PreparedFileReceipt(result)
    identifiers = [
        result[f"{side}_snapshot_id"] for side in SIDES if f"{side}_snapshot_id" in result
    ]
    if not identifiers:
        return prepared
    async with service.database.engine.connect() as connection:
        workspace_id = await connection.scalar(
            select(working_copies.c.workspace_id).where(
                working_copies.c.id == operation.execution_context.working_copy_id
            )
        )
    if workspace_id is None or operation.run_id is None:
        raise ValueError("Process snapshot references require a managed working copy and run.")
    for identifier in identifiers:
        assert isinstance(identifier, str)
        await prepare_owned_snapshot(service, operation, prepared, identifier, workspace_id)
    return prepared


async def prepare_owned_snapshot(
    service: ArtifactService,
    operation: Operation,
    prepared: PreparedFileReceipt,
    identifier: str,
    workspace_id: str,
    artifact_id: str | None = None,
) -> FileManifest:
    async with service.database.engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    select(file_snapshots).where(file_snapshots.c.id == identifier)
                )
            )
            .mappings()
            .one_or_none()
        )
        owned = await connection.scalar(
            select(retention_pins.c.owner_id).where(
                retention_pins.c.target_kind == "snapshot",
                retention_pins.c.target_id == identifier,
                retention_pins.c.owner_kind == "operation",
                retention_pins.c.owner_id == operation.id,
            )
        )
        if row is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The recorded file snapshot is missing.", 404
            )
        if row["workspace_id"] != workspace_id or owned != operation.id:
            raise ValueError("The file snapshot belongs to another operation or workspace.")
        prepared.snapshots[identifier] = dict(row)
        reference = SnapshotBlob.model_validate(row["snapshot_json"]["manifest"])
        if artifact_id is None:
            artifact_id = await connection.scalar(
                select(artifacts.c.id)
                .where(
                    artifacts.c.snapshot_json["origin"]["kind"].as_string() == "snapshot",
                    artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string() == identifier,
                    artifacts.c.snapshot_json["origin"]["run_id"].as_string() == operation.run_id,
                    artifacts.c.snapshot_json["digest"].as_string() == reference.digest,
                )
                .order_by(artifacts.c.id)
                .limit(1)
            )
    if artifact_id is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The snapshot manifest artifact is missing.", 404
        )
    artifact, _ = await service.content(artifact_id)
    validate_snapshot_artifact(artifact, operation, identifier)
    if (artifact.digest, artifact.byte_length) != (reference.digest, reference.byte_length):
        raise ValueError("The manifest artifact does not match the saved snapshot.")
    manifest = await asyncio.to_thread(SnapshotContentStore(service.blobs).verify, reference)
    prepared.artifacts[artifact_id] = artifact
    return manifest


async def recheck_file_snapshots(
    transaction: Transaction, operation: Operation, prepared: PreparedFileReceipt
) -> None:
    for identifier, expected in prepared.snapshots.items():
        row = (
            (
                await transaction.connection.execute(
                    select(file_snapshots).where(file_snapshots.c.id == identifier)
                )
            )
            .mappings()
            .one_or_none()
        )
        owned = await transaction.connection.scalar(
            select(retention_pins.c.owner_id).where(
                retention_pins.c.target_kind == "snapshot",
                retention_pins.c.target_id == identifier,
                retention_pins.c.owner_kind == "operation",
                retention_pins.c.owner_id == operation.id,
            )
        )
        if (
            row is None
            or canonical_json(dict(row)) != canonical_json(expected)
            or owned != operation.id
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The verified file snapshot changed before reconciliation.",
                409,
            )
