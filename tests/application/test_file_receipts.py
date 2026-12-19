"""Unknown copy writes require truthful, verifiable file and snapshot receipts."""

import copy
from pathlib import Path

import pytest
from sqlalchemy import delete, select, update

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import resolve_file_scope, services
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
    FileMutationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.operations import OperationResolution


@pytest.fixture
async def unknown_file(execution, tmp_path, monkeypatch, request):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await accept(runs, session)
    run = await runs.claim("worker")
    await resolve_file_scope(runs, run)
    invocation = await ExecutionJournal(runs.database).begin_invocation(
        run.id, run.generation, "file-test"
    )
    working_copy, copies, _ = await services(execution, session)
    root = Path(working_copy.root_path)
    kind = "write_file"
    if hasattr(request.node, "callspec"):
        kind = request.node.callspec.params.get("kind", kind)
    args = {"path": "new.txt", "content": "expected"}
    if kind == "delete_directory":
        (root / "removed/nested").mkdir(parents=True)
        (root / "removed/nested/data.bin").write_bytes(b"\x00\xff")
        args = {"path": "removed"}
    operations = OperationService(runs.database, copies.artifacts)
    service = FileMutationService(
        operations,
        driver.settings,
        FileWrites(ReadOnlyFiles(root), copies.store),
        run,
        invocation.id,
    )
    saved = []
    record = operations.record_result

    async def interrupted(lease, status, result):
        if status == "succeeded":
            saved.append(copy.deepcopy(result))
            raise OSError("The file effect and snapshots were saved but the receipt was lost.")
        return await record(lease, status, result)

    async def boundary():
        pass

    monkeypatch.setattr(operations, "record_result", interrupted)
    with pytest.raises(ServiceError, match="uncertain"):
        await service.execute(
            kind,
            args,
            working_copy,
            FileMutationCall("effect"),
            CaptureControl(10),
            boundary,
            boundary,
        )
    monkeypatch.setattr(operations, "record_result", record)
    operation = await operations.find_run_operation(run.id, "effect")
    assert operation.status == "unknown"
    evidence = await operations.artifacts.upload(
        b"Inspected the complete file effect",
        "text/plain",
        ArtifactUploadMetadata(purpose="evidence"),
        "evidence",
    )
    return service, working_copy, operation, saved[0], evidence.body["id"], kind, args


async def resolve_file(service, operation, evidence, result):
    return await service.operations.resolve(
        operation.id,
        OperationResolution(
            expected_version=operation.version,
            action_digest=operation.action_digest,
            outcome="confirmed_succeeded",
            result=result,
            evidence_artifact_ids=[evidence],
            note="Verified the file effect.",
        ),
        operation.version,
        "resolve",
    )


@pytest.mark.parametrize("kind", ["write_file", "delete_directory"])
@pytest.mark.parametrize("invalid", ["missing", "digest", "snapshot", "artifact"])
async def test_invalid_file_receipt_is_correctable_without_repeating_the_write(
    unknown_file, kind, invalid
):
    service, working_copy, operation, good, evidence, _, args = unknown_file
    bad = copy.deepcopy(good)
    if invalid == "missing":
        bad = None
    elif invalid == "digest":
        bad["digest"] = "sha256:" + "0" * 64
    elif invalid == "snapshot":
        bad["after_snapshot_id"] = good["before_snapshot_id"]
    else:
        bad["after_manifest_artifact_id"] = good["before_manifest_artifact_id"]
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, bad)
    assert rejected.value.status_code == 422
    assert await service.operations.get(operation.id) == operation
    accepted = await resolve_file(service, operation, evidence, good)
    assert accepted.body["result"] == good
    assert await resolve_file(service, operation, evidence, good) == accepted
    path = Path(working_copy.root_path) / args["path"]
    if kind == "delete_directory":
        path.mkdir()
        path /= "restored.txt"
    path.write_text("later user edit")

    async def forbidden_boundary():
        raise AssertionError("A confirmed write must not be dispatched again.")

    result = await service.execute(
        kind,
        args,
        working_copy,
        FileMutationCall("effect"),
        CaptureControl(10),
        forbidden_boundary,
        forbidden_boundary,
    )
    assert result == good
    assert path.read_text() == "later user edit"
    async with service.database.engine.connect() as connection:
        pins = set(
            (
                await connection.scalars(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.owner_kind == "operation_resolution"
                    )
                )
            ).all()
        )
    assert {good["before_snapshot_id"], good["after_snapshot_id"], evidence} <= pins


@pytest.mark.parametrize("invalid", ["count-type", "count", "tree-digest"])
@pytest.mark.parametrize("kind", ["delete_directory"])
async def test_directory_receipt_matches_the_entire_frozen_deletion(unknown_file, kind, invalid):
    service, _, operation, good, evidence, *_ = unknown_file
    if invalid == "count-type":
        good["deleted_entries"] = float(good["deleted_entries"])
    elif invalid == "count":
        good["deleted_entries"] += 1
    else:
        good["before_tree_digest"] = "sha256:" + "0" * 64
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, good)
    assert rejected.value.status_code == 422
    assert await service.operations.get(operation.id) == operation


@pytest.mark.parametrize("failure", ["manifest", "unreferenced-file"])
async def test_complete_file_receipt_verifies_all_snapshot_bytes(unknown_file, failure):
    service, _, operation, good, evidence, *_ = unknown_file
    identifier = good["after_manifest_artifact_id"]
    artifact = await service.operations.artifacts.get(identifier)
    if failure == "unreferenced-file":
        from zeekagent.domain.file_snapshots import SnapshotBlob

        manifest = service.writes.store.read_manifest(
            SnapshotBlob(digest=artifact.digest, byte_length=artifact.byte_length)
        )
        artifact = next(item for item in manifest.files if item.path == "file.txt")
    (service.operations.artifacts.blobs.root / artifact.digest[7:]).write_bytes(b"corrupt")
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, good)
    assert rejected.value.status_code == 503
    assert await service.operations.get(operation.id) == operation


@pytest.mark.parametrize(
    "invalid", ["implicit-gap", "dangling-reference", "false-gap", "missing-file", "wrong-file"]
)
async def test_file_receipt_does_not_hide_or_mislabel_snapshot_gaps(unknown_file, invalid):
    service, _, operation, result, evidence, *_ = unknown_file
    if invalid == "implicit-gap":
        for key in ("snapshot_id", "manifest_artifact_id", "file_artifact_id"):
            result[f"after_{key}"] = None
    elif invalid == "dangling-reference":
        result.update(snapshot_status="unavailable", after_snapshot_id=None)
    elif invalid == "false-gap":
        result["snapshot_status"] = "unavailable"
    elif invalid == "missing-file":
        result["after_file_artifact_id"] = None
    else:
        result["after_file_artifact_id"] = result["after_manifest_artifact_id"]
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, result)
    assert rejected.value.status_code == 422
    assert await service.operations.get(operation.id) == operation


@pytest.mark.parametrize("change", ["missing", "unowned", "removed-during-read"])
async def test_file_receipt_rechecks_snapshot_existence_and_ownership(
    unknown_file, monkeypatch, change
):
    service, _, operation, result, evidence, *_ = unknown_file
    identifier = result["after_snapshot_id"]

    async def remove():
        async with service.database.transaction() as transaction:
            if change == "unowned":
                await transaction.connection.execute(
                    delete(retention_pins).where(
                        retention_pins.c.target_kind == "snapshot",
                        retention_pins.c.target_id == identifier,
                        retention_pins.c.owner_kind == "operation",
                        retention_pins.c.owner_id == operation.id,
                    )
                )
            else:
                await transaction.connection.execute(
                    delete(file_snapshots).where(file_snapshots.c.id == identifier)
                )

    if change == "removed-during-read":
        content = service.operations.artifacts.content

        async def read_then_remove(artifact_id):
            value = await content(artifact_id)
            if artifact_id == result["after_file_artifact_id"]:
                await remove()
            return value

        monkeypatch.setattr(service.operations.artifacts, "content", read_then_remove)
    else:
        await remove()
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, result)
    assert (
        rejected.value.status_code
        == {"missing": 404, "unowned": 422, "removed-during-read": 409}[change]
    )
    assert await service.operations.get(operation.id) == operation


async def test_explicit_snapshot_gap_can_cover_both_missing_sides(unknown_file):
    service, working_copy, operation, result, evidence, kind, args = unknown_file
    async with service.database.transaction() as transaction:
        await transaction.connection.execute(
            delete(file_snapshots).where(
                file_snapshots.c.id.in_([result["before_snapshot_id"], result["after_snapshot_id"]])
            )
        )
    result["snapshot_status"] = "unavailable"
    for side in ("before", "after"):
        for key in ("snapshot_id", "manifest_artifact_id", "file_artifact_id"):
            result[f"{side}_{key}"] = None
    accepted = await resolve_file(service, operation, evidence, result)
    assert accepted.body["result"] == result
    (Path(working_copy.root_path) / args["path"]).write_text("later edit")

    async def no_effect():
        raise AssertionError("The confirmed effect must not run again.")

    assert (
        await service.execute(
            kind,
            args,
            working_copy,
            FileMutationCall("effect"),
            CaptureControl(10),
            no_effect,
            no_effect,
        )
        == result
    )
    assert (Path(working_copy.root_path) / args["path"]).read_text() == "later edit"


async def test_valid_snapshot_bytes_cannot_claim_a_different_frozen_target_state(unknown_file):
    service, _, operation, result, evidence, *_ = unknown_file
    manifest_artifact = await service.operations.artifacts.get(result["after_manifest_artifact_id"])
    original = service.writes.store.read_manifest(
        SnapshotBlob(digest=manifest_artifact.digest, byte_length=manifest_artifact.byte_length)
    )
    wrong = service.writes.store.put_file("new.txt", b"different state")
    reference = service.writes.store.publish(
        [*[item for item in original.files if item.path != "new.txt"], wrong],
        directories=original.directories,
    )
    async with service.database.transaction() as transaction:
        metadata = await transaction.connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == result["after_snapshot_id"]
            )
        )
        metadata["manifest"] = reference.model_dump(mode="json")
        await transaction.connection.execute(
            update(file_snapshots)
            .where(file_snapshots.c.id == result["after_snapshot_id"])
            .values(snapshot_json=metadata)
        )
        changed = manifest_artifact.model_copy(
            update={"digest": reference.digest, "byte_length": reference.byte_length}
        )
        await transaction.connection.execute(
            update(artifacts)
            .where(artifacts.c.id == changed.id)
            .values(snapshot_json=changed.model_dump(mode="json"))
        )
    with pytest.raises(ServiceError) as rejected:
        await resolve_file(service, operation, evidence, result)
    assert rejected.value.status_code == 422
    assert await service.operations.get(operation.id) == operation


@pytest.mark.parametrize("kind", ["write_file", "delete_directory"])
async def test_file_receipt_dependencies_are_discoverable_in_run_artifacts(unknown_file, kind):
    service, _, operation, result, *_ = unknown_file
    expected = {
        value for key, value in result.items() if key.endswith("artifact_id") and value is not None
    }
    actual, cursor = [], None
    while True:
        page = await service.operations.artifacts.list_run(
            operation.run_id, limit=1, cursor=cursor, snapshot_cursor=None
        )
        actual.extend(page.items)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert {item.id for item in actual} == expected
    for artifact in actual:
        assert artifact.origin["snapshot_id"] in {
            result["before_snapshot_id"],
            result["after_snapshot_id"],
        }
        assert artifact.origin["snapshot_role"] == (
            "manifest"
            if artifact.id
            in {result["before_manifest_artifact_id"], result["after_manifest_artifact_id"]}
            else "file"
        )
