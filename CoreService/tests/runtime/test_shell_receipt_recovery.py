"""A reconciled shell call restores its public process result without another launch."""

import json
from pathlib import Path

import pytest
from sqlalchemy import update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_shell_tools import approve, reviewed_command
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.operations import OperationResolution
from zeekagent.persistence.operation_tables import operations as operation_table


@pytest.mark.parametrize("complete", [True, False, "legacy"])
async def test_reconciled_shell_restores_output_or_explicit_unknown_without_repeating_effect(
    execution, tmp_path, monkeypatch, complete
):
    runs, driver, *_ = execution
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
    await approve(reviews, approval)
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
    resolved = await operations.resolve(
        operation["id"],
        OperationResolution(
            expected_version=operation["version"],
            action_digest=operation["action_digest"],
            outcome="confirmed_succeeded",
            result=saved[0] if complete is True else None,
            evidence_artifact_ids=[evidence.body["id"]],
            note="Inspected the completed effect.",
        ),
        operation["version"],
        "resolve",
    )
    assert resolved.status_code == 200
    if complete == "legacy":
        legacy = {**resolved.body, "result": None}
        async with runs.database.transaction() as transaction:
            await transaction.connection.execute(
                update(operation_table)
                .where(operation_table.c.id == operation["id"])
                .values(snapshot_json=legacy)
            )
    monkeypatch.setattr(operations, "record_result", record)
    current = await runs.get(run.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        current.id, continuation(current), current.version, "resume"
    )
    await driver.execute(await runs.claim("reconciled"))
    assert (await runs.get(run.id)).status == "succeeded"
    message = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert message["content"].startswith("{"), message
    result = json.loads(message["content"])
    assert result["process_id"] == saved[0]["process_id"]
    assert result["status"] == "exited"
    assert result["exit_code"] == (0 if complete is True else None)
    if complete is True:
        assert result["stdout"].strip() == "only once"
    else:
        assert result["termination_reason"] == "unknown"
        assert "stdout" not in result
    assert target.read_text() == "later edit"
    assert len(await effect_rows(runs, run.id)) == 1
