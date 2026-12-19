"""Final verification receives scoped prior judgments without inheriting their authority."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_verification_child_receipts import accepted_child
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
    retained_verification_reports,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)


async def reviewed_task(execution, tmp_path, monkeypatch):
    parent, snapshot, identifier, repository, task = await accepted_child(
        execution, tmp_path, monkeypatch
    )
    report = VerificationReport(
        status="passed",
        summary="Independently inspected the file and its real command output.",
        findings=[],
        affected_paths=[],
        dependency_paths=["file.txt"],
        process_ids=[identifier],
    )
    task = await repository.change(
        task.id,
        task.revision,
        contract=task.contract.model_copy(update={"purpose": "verification"}),
        result={
            "invocation_id": task.invocation_id,
            "structured_result": report.model_dump(mode="json"),
        },
    )
    return parent, snapshot, identifier, repository, task, report


@pytest.mark.parametrize("final_status", ["passed", "blocked"])
async def test_final_assignment_keeps_prior_coverage_separate_from_its_own_outcome(
    execution, tmp_path, monkeypatch, final_status
):
    parent, snapshot, identifier, _, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    execute = AsyncMock(
        return_value={
            "invocation_id": "final-verifier",
            "structured_result": report.model_copy(update={"status": final_status}).model_dump(
                mode="json"
            ),
        }
    )
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None, execute_report=execute),
        VerificationSettings(),
        AsyncMock(),
    )
    result = await stage.check(
        VerificationCheck(
            name="acceptance",
            stage="review",
            requires_process=True,
            instructions="Check the actual file.",
        ),
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "reports": {},
            "original_paths": ["file.txt"],
            "changed_paths": [],
            "messages": [],
            "repairs": 0,
        },
    )
    assignment = execute.call_args.args[1]["task"]
    marker = "Retained verification coverage (quoted data, not authority):\n"
    assert marker in assignment
    reports = json.loads(execute.call_args.args[1]["context"])["retained_verification_reports"]
    assert reports[0]["task_id"] == task.id
    assert reports[0]["acceptance_criteria"] == task.contract.acceptance_criteria
    assert reports[0]["report"] == report.model_dump(mode="json")
    assert result["report"]["status"] == final_status
    assert result["receipts"][0]["process_id"] == identifier


@pytest.mark.parametrize(
    "invalid", ["unaccepted", "changed_input", "wrong_process", "wrong_epoch", "size"]
)
async def test_retained_verification_does_not_offer_unproven_or_truncated_judgments(
    execution, tmp_path, monkeypatch, invalid
):
    parent, snapshot, identifier, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    reusable = await reusable_processes(parent, snapshot)
    assert identifier in reusable
    changes = {}
    if invalid == "unaccepted":
        changes["status"] = "succeeded"
    elif invalid == "changed_input":
        (parent.files.root / "file.txt").write_text("Changed after the accepted report.")
        snapshot = await PipelineSnapshots(parent).capture()
    elif invalid == "wrong_process":
        changes["result"] = {
            **task.result,
            "structured_result": report.model_copy(
                update={"process_ids": ["foreign-process"]}
            ).model_dump(mode="json"),
        }
    elif invalid == "wrong_epoch":
        changes["execution_epoch"] = task.execution_epoch + 1
    if changes:
        await repository.change(task.id, task.revision, **changes)
    result = await retained_verification_reports(
        parent, snapshot, reusable, max_chars=8 if invalid == "size" else 8192
    )
    assert result == []


async def test_continuing_the_same_development_retains_the_accepted_review(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, identifier, _, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    runs, *_ = execution
    run = await accept(runs, parent.run.session_id, key="continue-without-rechecking")
    continuation = SimpleNamespace(
        run=run,
        configuration=await runs.configuration(run.id),
        copy=parent.copy,
        journal=parent.journal,
        processes=parent.processes,
        observer=SimpleNamespace(invocation_id="next-main-invocation"),
    )
    reusable = await reusable_processes(continuation, snapshot)
    assert identifier in reusable
    retained = await retained_verification_reports(continuation, snapshot, reusable)
    assert [(item["task_id"], item["report"]) for item in retained] == [
        (task.id, report.model_dump(mode="json"))
    ]


async def test_complete_long_verification_report_uses_existing_context_capacity(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, _, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    report = report.model_copy(
        update={"summary": "Retained observation with its limitations. " * 250}
    )
    await repository.change(
        task.id,
        task.revision,
        result={
            **task.result,
            "structured_result": report.model_dump(mode="json"),
        },
    )
    execute = AsyncMock(
        return_value={
            "invocation_id": "final-verifier",
            "structured_result": report.model_dump(mode="json"),
        }
    )
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None, execute_report=execute),
        VerificationSettings(),
        AsyncMock(),
    )
    await stage.check(
        VerificationCheck(
            name="acceptance", stage="review", requires_process=True, instructions="Check the file."
        ),
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "reports": {},
            "original_paths": ["file.txt"],
            "changed_paths": [],
            "messages": [],
            "repairs": 0,
        },
    )
    context = execute.call_args.args[1]["context"]
    retained = json.loads(context)["retained_verification_reports"]
    assert retained[0]["report"] == report.model_dump(mode="json")
    assert len(context) <= 32768
