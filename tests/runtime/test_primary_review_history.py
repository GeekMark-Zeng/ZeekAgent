"""Settled coordinator reviews remain historical input, never current passing evidence."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.primary_collection import PrimaryCollection
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)


@pytest.mark.parametrize(
    "defect",
    [None, "unaccepted", "epoch", "foreign_receipt", "stale_submission", "partial_submission"],
)
async def test_final_collection_gets_only_owned_settled_review_history(
    execution, tmp_path, monkeypatch, defect
):
    parent, baseline, _, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    changes = {}
    if defect == "unaccepted":
        changes["status"] = "succeeded"
    elif defect == "epoch":
        changes["execution_epoch"] = task.execution_epoch + 1
    elif defect == "foreign_receipt":
        changes["result"] = {
            **task.result,
            "structured_result": report.model_copy(update={"process_ids": ["foreign"]}).model_dump(
                mode="json"
            ),
        }
    if changes:
        await repository.change(task.id, task.revision, **changes)
    (parent.files.root / "file.txt").write_text("A later main-agent repair.")
    current = await PipelineSnapshots(parent).capture()
    blocked = VerificationReport(
        status="blocked",
        summary="Current evidence is still required.",
        findings=[],
        affected_paths=[],
        dependency_paths=[],
        process_ids=[],
    )

    async def collect(state, messages):
        historical = [entry for entry in state["reports"].values() if entry.get("historical")]
        assert len(historical) == (
            1 if defect in {None, "stale_submission", "partial_submission"} else 0
        )
        if historical:
            assert historical[0]["task_id"] == task.id
            assert historical[0]["snapshot"]["digest"] == baseline["digest"]
            assert historical[0]["snapshot"]["digest"] != current["digest"]
        return PrimaryCollection(messages, blocked, None)

    collector = AsyncMock(side_effect=collect)
    monkeypatch.setattr(parent.journal, "phase", AsyncMock())
    messages = []
    if defect in {"stale_submission", "partial_submission"}:
        envelope = {"snapshot": baseline}
        if defect == "partial_submission":
            envelope = {
                "run_id": parent.run.id,
                "generation": parent.run.generation,
                "config_digest": parent.run.config_digest,
                "invocation_id": parent.observer.invocation_id,
                "acceptance_revision": await acceptance_revision(parent),
                "snapshot": current,
                "submission": {
                    "executor": "main",
                    "change_scope": "documentation",
                    "reason": "Only the new local correction was inspected.",
                    "report": report.model_copy(update={"acceptance_items": []}).model_dump(
                        mode="json"
                    ),
                },
            }
        messages = [
            ToolMessage(
                content="The old draft was submitted.",
                tool_call_id="old-submission",
                name="submit_verification",
                additional_kwargs={
                    "zeek_tool_observation": {"tool": "submit_verification"},
                    "zeek_verification_submission": envelope,
                },
            )
        ]
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None),
        VerificationSettings(max_repairs=1),
        AsyncMock(return_value=messages),
        collect=collector,
    )
    result = await stage.finalize(
        {
            "snapshot": current,
            "baseline": baseline,
            "original_paths": ["file.txt"],
            "changed_paths": ["file.txt"],
            "messages": [],
            "repairs": 0,
            "status": "blocked",
            "stabilization": 0,
            "intent": decision("question"),
            "checks": [
                VerificationCheck(
                    name="acceptance", stage="review", instructions="Verify current content."
                ).model_dump(mode="json")
            ],
            "reports": {
                "acceptance": {"report": blocked.model_dump(mode="json"), "snapshot": current}
            },
        }
    )
    assert collector.await_count == 1
    assert result["reports"]["acceptance"]["report"]["status"] == "blocked"
