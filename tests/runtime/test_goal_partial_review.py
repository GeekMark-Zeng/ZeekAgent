"""Exercise partial independent reports through real admission and Goal retention."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.acceptance_outcomes import OutcomeRequirement
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import (
    AcceptanceEvidence,
    VerificationCheck,
    VerificationSettings,
    inspection_key,
)
from zeekagent.verification.goal_progress import (
    criterion_key,
    retain_obligations,
)


@pytest.mark.parametrize(
    "case", ["current", "legacy", "changed", "nested_change", "similar_directory", "broad"]
)
async def test_goal_carries_only_authenticated_unchanged_file_inspections(case):
    snapshot = {"digest": "snapshot", "capture_config_digest": "policy"}
    old = submission(paths=["guide.md"])["report"]
    item = old["acceptance_items"][0]
    item.update(requirement="Inspect the guide.", evidence_kind="inspection")
    identity = criterion_key("review", item["requirement"])
    proof = inspection_key(item["requirement"], item["evidence"])
    previous = {
        "snapshot": snapshot,
        "report": old,
        "policy_strategy": "goal",
        "assigned_sources": {identity: item["requirement"]},
    }
    if case != "legacy":
        previous["inspections"] = {proof: ["guide.md"]}
    if case == "broad":
        item["dependency_paths"] = old["dependency_paths"] = []
    if case in {"nested_change", "similar_directory"}:
        item["dependency_paths"] = old["dependency_paths"] = ["guide.md", "release"]
    current = submission(paths=["release.md"])["report"]
    current["acceptance_items"][0]["requirement"] = "Inspect the release."
    changes = {
        "changed": ["guide.md"],
        "nested_change": ["release/notes/update.md"],
        "similar_directory": ["release-draft/notes/update.md"],
    }.get(case, [])
    result = await retain_obligations(
        SimpleNamespace(
            changed=AsyncMock(return_value=changes), evidence_current=AsyncMock(return_value=True)
        ),
        {
            "snapshot": snapshot,
            "reports": {"review": {"snapshot": snapshot, "report": current}},
            "goal_obligations": {"review": previous},
        },
    )
    entry = result["reports"]["review"]
    (retained,) = [
        row for row in entry["report"]["acceptance_items"] if row["criterion_id"] == identity
    ]
    if case in {"current", "similar_directory"}:
        assert retained["status"] == "passed" and entry["inspections"][proof] == ["guide.md"]
    else:
        assert retained["status"] == "blocked" and proof not in entry.get("inspections", {})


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
