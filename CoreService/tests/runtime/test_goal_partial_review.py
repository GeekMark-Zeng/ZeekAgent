"""Exercise partial independent reports through real admission and Goal retention."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.domain.acceptance_outcomes import OutcomeRequirement
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import (
    AcceptanceEvidence,
    VerificationCheck,
    VerificationSettings,
)
from zeekagent.modules.agent.internal.runtime.goal_progress import retain_obligations
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.runtime.verification_stage import VerificationStage


@pytest.mark.parametrize(
    "change",
    [None, "contract", "configuration", "revision", "receipt", "snapshot", "ordinary", "main"],
)
async def test_omitted_goal_result_keeps_only_independently_current_evidence(
    execution, tmp_path, monkeypatch, change
):
    parent, snapshot, receipt, _, task, base = await reviewed_task(execution, tmp_path, monkeypatch)
    outcomes = [
        OutcomeRequirement(id="criterion:" + digit * 64, requirement=name, kind="documentation")
        for digit, name in (
            ("1", "Inspect startup."),
            ("2", "Inspect recovery."),
            ("3", "Inspect limits."),
        )
    ]
    check = VerificationCheck(
        name="acceptance",
        stage="review",
        instructions="Check the guide.",
        outcome_requirements=outcomes,
    )
    prior_items = [
        AcceptanceEvidence(
            criterion_id=outcome.id,
            requirement=outcome.requirement,
            status="passed",
            evidence="Inspected the guide and the successful command output.",
            dependency_paths=["file.txt"],
            process_ids=[receipt],
        )
        for outcome in outcomes[:2]
    ]
    previous = {
        "report": base.model_copy(update={"acceptance_items": prior_items}).model_dump(mode="json"),
        "invocation_id": task.invocation_id,
        "policy_strategy": "standard" if change == "ordinary" else "goal",
        "verification_executor": "main" if change == "main" else "independent",
        "check_digest": "changed"
        if change == "contract"
        else content_digest(check.model_dump(mode="json")),
        "configuration_digest": "changed"
        if change == "configuration"
        else parent.run.config_digest,
        "acceptance_revision": 1 if change == "revision" else 0,
        "snapshot": snapshot,
    }
    if change == "snapshot":
        (parent.files.root / "file.txt").write_text("Updated after verification.", encoding="utf-8")
        snapshot = await PipelineSnapshots(parent).capture()
    if change == "receipt":
        previous["report"]["process_ids"] = ["unavailable", receipt]
        previous["report"]["acceptance_items"][0]["process_ids"] = ["unavailable"]
    explicit = prior_items[1].model_copy(
        update={"status": "blocked", "evidence": "Required user outcome has no submitted evidence."}
    )
    native = base.model_copy(update={"status": "blocked", "acceptance_items": [explicit]})
    stage = VerificationStage(
        SimpleNamespace(
            parent=parent,
            tasks=None,
            execute_report=AsyncMock(
                return_value={
                    "invocation_id": "next-review",
                    "structured_result": native.model_dump(mode="json"),
                }
            ),
        ),
        VerificationSettings(),
        AsyncMock(),
    )
    monkeypatch.setattr(stage, "policy", AsyncMock(return_value={"strategy": "goal"}))
    state = {
        "checks": [check.model_dump(mode="json")],
        "snapshot": snapshot,
        "baseline": snapshot,
        "reports": {"acceptance": previous},
        "goal_obligations": {"acceptance": previous},
        "original_paths": ["file.txt"],
        "changed_paths": [],
        "messages": [],
        "repairs": 0,
    }
    admitted = await stage.check(check, state)
    result = await retain_obligations(
        stage, {**state, "reports": {"acceptance": {**admitted, "policy_strategy": "goal"}}}
    )
    report = result["reports"]["acceptance"]["report"]
    rows = {item["criterion_id"]: item for item in report["acceptance_items"]}

    assert report["status"] == "blocked"
    assert rows[outcomes[1].id]["status"] == rows[outcomes[2].id]["status"] == "blocked"
    assert rows[outcomes[0].id]["status"] == ("blocked" if change else "passed")
    if not change:
        assert rows[outcomes[0].id] == prior_items[0].model_dump(mode="json")
        assert outcomes[0].requirement not in report["summary"]
        assert outcomes[1].requirement in report["summary"]
