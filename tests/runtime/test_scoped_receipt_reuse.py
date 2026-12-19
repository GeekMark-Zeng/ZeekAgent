"""Closed input validation survives unrelated edits but cannot borrow ambient files."""

from sqlalchemy import select

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from tests.runtime.test_verification_child_receipts import accepted_child
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
    process_input_digests,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.verification import VerificationCheck, VerificationReport


async def test_scoped_validation_reuses_the_real_process_after_an_unrelated_file_changes(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, input_paths=["file.txt"]
    )
    (parent.files.root / "unrelated.txt").write_text("Changed unrelated input.")
    snapshot = await PipelineSnapshots(parent).capture()
    candidates = await reusable_processes(parent, snapshot)
    assert len(candidates) == 1
    identifier, receipt = next(iter(candidates.items()))
    assert receipt["input_paths"] == ["file.txt"]
    assert receipt["source_snapshot_digest"] != snapshot["digest"]
    checked, evidence = await validate_receipts(
        parent.journal.database,
        VerificationReport(
            status="passed",
            summary="The actual file check passed.",
            findings=[],
            affected_paths=[],
            dependency_paths=["file.txt"],
            process_ids=[identifier],
        ),
        VerificationCheck(
            name="local", stage="test", requires_process=True, instructions="Check the file."
        ),
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="verifier",
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
        reusable_process_snapshots=await process_input_digests(parent, snapshot, [identifier]),
    )
    assert checked.status == "passed" and evidence[0]["process_id"] == identifier
    (parent.files.root / "file.txt").write_text("Changed required input.")
    changed = await PipelineSnapshots(parent).capture()
    assert await reusable_processes(parent, changed) == {}
    async with parent.journal.database.engine.connect() as connection:
        assert len((await connection.scalars(select(operations.c.id))).all()) == 1


async def test_settled_pipeline_verifier_receipts_are_offered_to_the_follow_up(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, identifier, repository, task = await accepted_child(
        execution, tmp_path, monkeypatch
    )
    await repository.change(
        task.id,
        task.revision,
        status="succeeded",
        managed_by="verification",
        contract=task.contract.model_copy(update={"purpose": "verification"}),
    )
    candidates = await reusable_processes(parent, snapshot)
    assert list(candidates) == [identifier]
