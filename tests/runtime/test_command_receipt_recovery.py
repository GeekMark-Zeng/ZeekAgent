"""Command publication recovery validates bound snapshots and never repeats file effects."""

import pytest
from sqlalchemy import delete, select, update

from tests.runtime.test_command_publication import publication as publication
from tests.runtime.test_command_publication import publish
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    save_operation,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operations import OperationResolution
from zeekagent.domain.resources import WorkspaceCreate


@pytest.fixture
async def uncertain_publication(publication, monkeypatch):
    fixture = publication
    command, before, after = await fixture.command({**fixture.source, "first.txt": b"new first"})
    record = fixture.service.record_result
    receipts = []

    async def lose_receipt(lease, status, result):
        if (
            lease.operation.normalized_action.get("tool") == "apply_command_changes"
            and status == "succeeded"
        ):
            receipts.append(result)
            raise OSError("Publication receipt was not committed.")
        return await record(lease, status, result)

    monkeypatch.setattr(fixture.service, "record_result", lose_receipt)
    with pytest.raises(ServiceError):
        await publish(fixture, command, before, after, ["first.txt"])
    monkeypatch.setattr(fixture.service, "record_result", record)
    operation = await fixture.service.find_run_operation(fixture.tools.run.id, "command:publish")
    assert operation.status == "unknown"
    async with fixture.tools.journal.database.engine.connect() as connection:
        evidence = await connection.scalar(select(artifacts.c.id).limit(1))
    return fixture, operation, receipts[0], evidence


def resolution(operation, evidence, result):
    return OperationResolution(
        expected_version=operation.version,
        action_digest=operation.action_digest,
        outcome="confirmed_succeeded",
        result=result,
        evidence_artifact_ids=[evidence],
        note="Verified the published files against the saved command snapshots.",
    )


@pytest.mark.parametrize("invalid", ["missing", "wrong-paths", "wrong-source"])
async def test_invalid_publication_receipt_stays_unknown_and_can_be_corrected(
    uncertain_publication, invalid
):
    fixture, operation, good, evidence = uncertain_publication
    result = (
        None
        if invalid == "missing"
        else {
            **good,
            **(
                {"published_paths": ["second.txt"]}
                if invalid == "wrong-paths"
                else {"source_operation_id": "other-command"}
            ),
        }
    )
    with pytest.raises(ServiceError) as rejected:
        await fixture.service.resolve(
            operation.id, resolution(operation, evidence, result), operation.version, "bad-receipt"
        )
    assert rejected.value.status_code == 422
    assert (await fixture.service.get(operation.id)) == operation
    accepted = await fixture.service.resolve(
        operation.id, resolution(operation, evidence, good), operation.version, "good-receipt"
    )
    assert accepted.body["status"] == "succeeded"
    assert accepted.body["result"] == good
    assert (fixture.tools.files.root / "first.txt").read_bytes() == b"new first"
    assert (fixture.tools.files.root / "second.txt").read_bytes() == b"old second"
    assert (
        await fixture.service.resolve(
            operation.id, resolution(operation, evidence, good), operation.version, "good-receipt"
        )
    ).body == accepted.body


@pytest.mark.parametrize("invalid", ["unowned", "foreign-workspace"])
async def test_publication_recovery_rejects_snapshots_without_matching_ownership(
    uncertain_publication, invalid, tmp_path
):
    fixture, operation, good, evidence = uncertain_publication
    foreign_workspace = None
    if invalid == "foreign-workspace":
        root = tmp_path / "another-project"
        root.mkdir()
        foreign_workspace = await ResourceService(fixture.tools.journal.database).create_workspace(
            WorkspaceCreate(root_path=str(root)), "foreign-workspace"
        )
    async with fixture.tools.journal.database.transaction() as transaction:
        if invalid == "unowned":
            await transaction.connection.execute(
                delete(retention_pins).where(
                    retention_pins.c.owner_kind == "operation",
                    retention_pins.c.owner_id == operation.id,
                    retention_pins.c.target_kind == "snapshot",
                    retention_pins.c.target_id == "after",
                )
            )
        else:
            assert foreign_workspace is not None
            await transaction.connection.execute(
                update(file_snapshots)
                .where(file_snapshots.c.id == "after")
                .values(workspace_id=foreign_workspace.body["id"])
            )
    with pytest.raises(ServiceError) as rejected:
        await fixture.service.resolve(
            operation.id,
            resolution(operation, evidence, good),
            operation.version,
            "invalid-snapshot",
        )
    assert rejected.value.status_code == 422
    assert (await fixture.service.get(operation.id)) == operation


async def test_source_command_changed_during_receipt_inspection_cannot_be_reconciled(
    uncertain_publication, monkeypatch
):
    fixture, operation, good, evidence = uncertain_publication
    content = fixture.service.artifacts.content
    changed = False

    async def change_source(identifier):
        nonlocal changed
        artifact, data = await content(identifier)
        if artifact.origin.get("snapshot_id") == "after" and not changed:
            changed = True
            source = await fixture.service.get(good["source_operation_id"])
            async with fixture.tools.journal.database.transaction() as transaction:
                await save_operation(transaction, source, status="failed")
        return artifact, data

    monkeypatch.setattr(fixture.service.artifacts, "content", change_source)
    with pytest.raises(ServiceError) as rejected:
        await fixture.service.resolve(
            operation.id, resolution(operation, evidence, good), operation.version, "raced-source"
        )
    assert changed
    assert rejected.value.status_code == 409
    assert (await fixture.service.get(operation.id)) == operation


@pytest.mark.parametrize("exit_code", [1, False])
async def test_publication_recovery_requires_a_successful_source_process_receipt(
    uncertain_publication, exit_code
):
    fixture, operation, good, evidence = uncertain_publication
    source = await fixture.service.get(good["source_operation_id"])
    async with fixture.tools.journal.database.transaction() as transaction:
        await save_operation(transaction, source, result={**source.result, "exit_code": exit_code})
    with pytest.raises(ServiceError) as rejected:
        await fixture.service.resolve(
            operation.id, resolution(operation, evidence, good), operation.version, "failed-command"
        )
    assert rejected.value.status_code == 422
    assert (await fixture.service.get(operation.id)) == operation
