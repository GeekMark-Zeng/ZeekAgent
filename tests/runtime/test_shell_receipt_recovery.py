"""A reconciled shell call restores its public process result without another launch."""

import json
from pathlib import Path

import pytest
from sqlalchemy import delete, select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_shell_tools import approve, reviewed_command
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import ShellTools
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import (
    operations as operation_table,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.operations import OperationResolution
from zeekagent.domain.resources import WorkspaceCreate


@pytest.fixture
async def unknown_shell(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    # The effect must be captured even when pytest runs under an ignored repository directory.
    driver.settings.working_copies.include = ["effects.txt"]
    session, run, reviews, approval, requests = await reviewed_command(
        execution,
        tmp_path,
        code='from pathlib import Path; p=Path("effects.txt"); '
        'p.write_text(p.read_text()+"x" if p.exists() else "x"); print("only once")',
    )
    operations = driver.processes.operations
    record = operations.record_result
    saved = []

    async def lose_receipt(lease, status, result):
        if status == "succeeded":
            saved.append(result)
            raise OSError("The complete command receipt was lost.")
        return await record(lease, status, result)

    monkeypatch.setattr(operations, "record_result", lose_receipt)
    await approve(execution, reviews, approval)
    await driver.execute(await runs.claim("approved"))
    stopped = await runs.get(run.id)
    assert stopped.status == "recovery_required"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "unknown"
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path) / "effects.txt"
    assert target.read_text() == "x"
    target.write_text("later edit")
    evidence = await operations.artifacts.upload(
        b"Verified the completed command",
        "text/plain",
        ArtifactUploadMetadata(purpose="evidence"),
        "evidence",
    )
    monkeypatch.setattr(operations, "record_result", record)
    return operations, run, operation, saved[0], evidence.body["id"], target, requests


async def resolve_shell(operations, operation, result, evidence):
    return await operations.resolve(
        operation["id"],
        OperationResolution(
            expected_version=operation["version"],
            action_digest=operation["action_digest"],
            outcome="confirmed_succeeded",
            result=result,
            evidence_artifact_ids=[evidence],
            note="Inspected the completed effect.",
        ),
        operation["version"],
        "resolve",
    )


@pytest.mark.parametrize("existing_changed_request", [True, False])
async def test_receipt_replay_requires_matching_request_and_new_launch_keeps_writer_barrier(
    execution, unknown_shell, existing_changed_request
):
    runs, driver, *_ = execution
    operations, run, operation, receipt, evidence, target, _ = unknown_shell
    await resolve_shell(operations, operation, receipt, evidence)
    current = await runs.get(run.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        current.id, continuation(current), current.version, "resume-boundary"
    )
    active = await runs.claim("boundary-check")
    configuration = await runs.configuration(active.id)
    tools = ShellTools(
        driver.processes, driver.settings, active, configuration, operation["invocation_id"]
    )
    copy, _, _ = await services(execution, active.session_id)
    async with runs.database.engine.connect() as connection:
        logical_key = await connection.scalar(
            select(operation_table.c.logical_key).where(operation_table.c.id == operation["id"])
        )
    arguments = dict(operation["normalized_action"]["arguments"])
    if existing_changed_request:
        arguments["command"] += " "
    with pytest.raises(ServiceError) as rejected:
        await tools.execute(
            arguments,
            copy,
            ReadOnlyFiles(Path(copy.root_path)),
            FileMutationCall(
                logical_key=logical_key if existing_changed_request else "different-command-call"
            ),
        )
    assert rejected.value.code == (
        ErrorCode.DEPENDENCY_CONFLICT
        if existing_changed_request
        else ErrorCode.OPERATION_RESULT_UNKNOWN
    )
    assert target.read_text() == "later edit"
    assert len(await effect_rows(runs, run.id)) == 1


@pytest.mark.parametrize("complete", [True, False, "legacy"])
async def test_reconciled_shell_restores_output_or_explicit_unknown_without_repeating_effect(
    execution, unknown_shell, complete
):
    runs, driver, *_ = execution
    operations, run, operation, receipt, evidence, target, requests = unknown_shell
    resolved = await operations.resolve(
        operation["id"],
        OperationResolution(
            expected_version=operation["version"],
            action_digest=operation["action_digest"],
            outcome="confirmed_succeeded",
            result=receipt if complete is True else None,
            evidence_artifact_ids=[evidence],
            note="Inspected the completed effect.",
        ),
        operation["version"],
        "resolve",
    )
    assert resolved.status_code == 200
    if complete is True:
        async with operations.database.engine.connect() as connection:
            pinned = set(
                await connection.scalars(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.owner_kind == "operation_resolution",
                        retention_pins.c.target_kind == "snapshot",
                    )
                )
            )
        assert {receipt["before_snapshot_id"], receipt["after_snapshot_id"]} <= pinned
    if complete == "legacy":
        legacy = {**resolved.body, "result": None}
        async with runs.database.transaction() as transaction:
            await transaction.connection.execute(
                update(operation_table)
                .where(operation_table.c.id == operation["id"])
                .values(snapshot_json=legacy)
            )
    current = await runs.get(run.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        current.id, continuation(current), current.version, "resume"
    )
    await driver.execute(await runs.claim("reconciled"))
    assert (await runs.get(run.id)).status == "succeeded"
    message = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert message["content"].startswith("{"), message
    result = json.loads(message["content"])
    assert result["process_id"] == receipt["process_id"]
    assert result["status"] == "exited"
    assert result["exit_code"] == (0 if complete is True else None)
    if complete is True:
        assert result["stdout"].strip() == "only once"
    else:
        assert result["termination_reason"] == "unknown"
        assert "stdout" not in result
    assert target.read_text() == "later edit"
    assert len(await effect_rows(runs, run.id)) == 1


@pytest.mark.parametrize(
    "failure,expected",
    [
        ("missing", 404),
        ("unowned", 422),
        ("manifest", 503),
        ("file", 503),
        ("race", 409),
        ("artifact", 404),
        ("workspace", 422),
    ],
)
async def test_shell_snapshot_references_require_complete_owned_content(
    unknown_shell, monkeypatch, tmp_path, failure, expected
):
    operations, _, operation, receipt, evidence, _, _ = unknown_shell
    identifier = receipt["after_snapshot_id"]
    async with operations.database.engine.connect() as connection:
        metadata = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == identifier)
        )
    if failure == "missing":
        async with operations.database.transaction() as transaction:
            await transaction.connection.execute(
                delete(file_snapshots).where(file_snapshots.c.id == identifier)
            )
    elif failure == "artifact":
        async with operations.database.transaction() as transaction:
            await transaction.connection.execute(
                delete(artifacts).where(
                    artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string() == identifier,
                    artifacts.c.snapshot_json["digest"].as_string()
                    == metadata["manifest"]["digest"],
                )
            )
    elif failure == "workspace":
        root = tmp_path / "other-project"
        root.mkdir()
        workspace = await ResourceService(operations.database).create_workspace(
            WorkspaceCreate(root_path=str(root)), "other-workspace"
        )
        async with operations.database.transaction() as transaction:
            await transaction.connection.execute(
                update(file_snapshots)
                .where(file_snapshots.c.id == identifier)
                .values(workspace_id=workspace.body["id"])
            )
    elif failure == "unowned":
        async with operations.database.transaction() as transaction:
            await transaction.connection.execute(
                delete(retention_pins).where(
                    retention_pins.c.target_kind == "snapshot",
                    retention_pins.c.target_id == identifier,
                    retention_pins.c.owner_kind == "operation",
                    retention_pins.c.owner_id == operation["id"],
                )
            )
    elif failure in {"manifest", "file"}:
        reference = SnapshotBlob.model_validate(metadata["manifest"])
        digest = reference.digest
        if failure == "file":
            from zeekagent.adapters.storage.internal.persistence.file_snapshots import (
                SnapshotContentStore,
            )

            manifest = SnapshotContentStore(operations.artifacts.blobs).read_manifest(reference)
            digest = next(item.digest for item in manifest.files if item.path == "effects.txt")
        (operations.artifacts.blobs.root / digest[7:]).write_bytes(b"corrupt")
    else:
        content = operations.artifacts.content

        async def read_then_remove(artifact_id):
            result = await content(artifact_id)
            if artifact_id == evidence:
                async with operations.database.transaction() as transaction:
                    await transaction.connection.execute(
                        delete(file_snapshots).where(file_snapshots.c.id == identifier)
                    )
            return result

        monkeypatch.setattr(operations.artifacts, "content", read_then_remove)
    with pytest.raises(ServiceError) as rejected:
        await resolve_shell(operations, operation, receipt, evidence)
    assert rejected.value.status_code == expected
    assert (await operations.get(operation["id"])).model_dump(mode="json") == operation
    observed = {key: value for key, value in receipt.items() if not key.endswith("snapshot_id")}
    accepted = await resolve_shell(operations, operation, observed, evidence)
    assert accepted.body["result"] == observed
