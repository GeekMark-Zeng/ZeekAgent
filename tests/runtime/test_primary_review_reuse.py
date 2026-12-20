"""Historical independent judgments can retain already-authorized main receipts."""

from copy import deepcopy

import pytest
from sqlalchemy import insert, select

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.adapters.engines.langgraph.verification.primary_review_history import (
    has_reviewed_outcome,
    primary_review_history,
    recovery_reports,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.domain.verification import AcceptanceEvidence


async def root_receipt(parent, snapshot, identifier):
    async with parent.journal.database.transaction() as transaction:
        process_row = dict(
            (
                await transaction.connection.execute(
                    select(processes).where(processes.c.id == identifier)
                )
            )
            .mappings()
            .one()
        )
        operation_row = dict(
            (
                await transaction.connection.execute(
                    select(operations).where(operations.c.id == process_row["operation_id"])
                )
            )
            .mappings()
            .one()
        )
        process = deepcopy(process_row["snapshot_json"])
        operation = deepcopy(operation_row["snapshot_json"])
        process_id, operation_id = "process-main-reuse", "operation-main-reuse"
        process.update(
            id=process_id, operation_id=operation_id, invocation_id=parent.observer.invocation_id
        )
        operation.update(id=operation_id, invocation_id=parent.observer.invocation_id)
        action = operation["normalized_action"]
        action.pop("delegation_task_id", None)
        action.pop("delegation_epoch", None)
        action["capture_config_digest"] = snapshot["capture_config_digest"]
        operation["result"]["process_id"] = process_id
        await transaction.connection.execute(
            insert(operations).values(
                {
                    **operation_row,
                    "id": operation_id,
                    "logical_key": "main-reused-receipt",
                    "snapshot_json": operation,
                }
            )
        )
        await transaction.connection.execute(
            insert(processes).values(
                {
                    **process_row,
                    "id": process_id,
                    "operation_id": operation_id,
                    "snapshot_json": process,
                }
            )
        )
    return process_id


@pytest.mark.parametrize("wrong_epoch", [False, True])
async def test_history_preserves_main_receipt_reuse_without_losing_child_epoch(
    execution, tmp_path, monkeypatch, wrong_epoch
):
    parent, snapshot, identifier, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    main = await root_receipt(parent, snapshot, identifier)
    assert main in await reusable_processes(parent, snapshot)
    await repository.change(
        task.id,
        task.revision,
        execution_epoch=task.execution_epoch + int(wrong_epoch),
        result={
            **task.result,
            "structured_result": report.model_copy(
                update={"process_ids": [identifier, main]}
            ).model_dump(mode="json"),
        },
    )
    result = await primary_review_history(parent, snapshot)
    assert len(result) == (0 if wrong_epoch else 1)
    if not wrong_epoch:
        assert next(iter(result.values()))["report"]["process_ids"] == [identifier, main]


async def test_blocked_review_keeps_completed_observations_and_unresolved_requirements(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, identifier, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    report = report.model_copy(
        update={
            "status": "blocked",
            "acceptance_items": [
                AcceptanceEvidence(
                    requirement="The existing content was independently inspected.",
                    status="passed",
                    evidence="Read the assigned immutable content and output.",
                    dependency_paths=["file.txt"],
                    process_ids=[identifier],
                ),
                AcceptanceEvidence(
                    requirement="A separate required recovery check remains unverified.",
                    status="blocked",
                    evidence="No usable recovery observation is available.",
                    dependency_paths=["file.txt"],
                    process_ids=[],
                ),
            ],
        }
    )
    await repository.change(
        task.id,
        task.revision,
        result={
            **task.result,
            "structured_result": report.model_dump(mode="json"),
        },
    )
    history = await primary_review_history(parent, snapshot)
    assert len(history) == 1
    retained = next(iter(history.values()))["report"]
    assert retained["status"] == "blocked"
    assert [item["status"] for item in retained["acceptance_items"]] == ["passed", "blocked"]
    assert retained["process_ids"] == [identifier]


@pytest.mark.parametrize("defect", [None, "no_receipt", "unobserved", "main", "no_owner"])
def test_mixed_review_requires_an_independent_observed_outcome(defect):
    entry = {
        "invocation_id": None if defect == "no_owner" else "independent-review",
        "verification_executor": "main" if defect == "main" else "independent",
        "report": {
            "status": "blocked",
            "acceptance_items": [
                {
                    "status": "blocked" if defect == "unobserved" else "passed",
                    "process_ids": [] if defect == "no_receipt" else ["owned-receipt"],
                }
            ],
        },
    }
    assert has_reviewed_outcome(entry) is (defect is None)


@pytest.mark.parametrize("receipt", [None, "foreign", "failed", "verified"])
def test_rejected_claims_cannot_establish_an_independent_review_without_admitted_receipts(receipt):
    observed = {
        "process_id": "other" if receipt == "foreign" else "claimed",
        "status": "exited",
        "termination_reason": "completed",
        "exit_code": 1 if receipt == "failed" else 0,
    }
    entry = {
        "invocation_id": "independent",
        "failure": {"error": {"code": "verification_evidence_invalid"}},
        "receipts": [observed] if receipt else [],
        "report": {
            "status": "blocked",
            "acceptance_items": [
                {"status": "passed", "process_ids": ["claimed"]},
                {"status": "blocked", "process_ids": []},
            ],
        },
    }
    assert has_reviewed_outcome(entry) is (receipt == "verified")


def test_unobserved_required_outcome_survives_rejected_closure_without_review_credit():
    from tests.runtime.test_primary_collection import outcome
    from zeekagent.adapters.engines.langgraph.verification.primary_scope import (
        latest_reviewed_snapshot,
    )
    from zeekagent.domain.verification import VerificationReport
    from zeekagent.verification.primary_requirements import missing_primary_requirements

    previous = outcome("blocked")
    previous["acceptance_items"][0]["requirement"] = "Reopen after failure."
    reports = {
        "acceptance": {
            "invocation_id": "blocked-review",
            "report": previous,
            "snapshot": {"digest": "first"},
        }
    }
    rejected = VerificationReport.model_validate(outcome("blocked"))
    current = recovery_reports(
        reports, [{"name": "acceptance"}], rejected, {"digest": "same"}, "main"
    )
    assert latest_reviewed_snapshot(current) is None
    assert missing_primary_requirements(rejected, current) == ["Reopen after failure."]
