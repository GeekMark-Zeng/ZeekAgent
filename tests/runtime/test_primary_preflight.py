"""Route stale execution inputs to the existing repair before read-only main collection."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_retained_review_handoff import reviewed_task
from tests.runtime.test_verification_coverage import contract
from tests.runtime.test_verifier_selection import intent, manifest
from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
    PrimaryEvidenceCollector,
)
from zeekagent.adapters.engines.langgraph.verification.primary_scope import collection_scope
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
    RECEIPT_CATALOG_LIMIT,
)
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.verification import VerificationReport, VerificationSettings


async def finalization(
    execution,
    tmp_path,
    monkeypatch,
    *,
    mode="sim",
    strategy="standard",
    plans=None,
    add_sensitive=False,
    **intent,
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots as inputs
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as collection
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks import (
        task_verification_policy as policies,
    )

    parent, snapshot, _, _, task, previous = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select(mode, {}, {}, ())}
    )
    paths = ["README.md", "app.py"]
    if add_sensitive:
        paths.append("permissions.py")
    monkeypatch.setattr(inputs, "mutated_paths", AsyncMock(return_value=paths))
    monkeypatch.setattr(parent.journal, "phase", AsyncMock())
    monkeypatch.setattr(
        policies,
        "task_policy",
        AsyncMock(return_value={"strategy": strategy, "admissions_used": 2}),
    )
    events = []
    feedback = []
    classified = decision()
    classified.pop("task_constraint")
    current = snapshot
    if plans is not None:
        (parent.files.root / "app.py").write_text("print(0)")
        current = await inputs.PipelineSnapshots(parent).capture()

    async def repair(state):
        if plans is not None:
            plans.append(state.get("primary_review_plan"))
        events.append("repair")
        if len(events) == 1:
            (parent.files.root / "app.py").write_text("print(1)")
            (parent.files.root / "README.md").write_text("Updated benchmark.")
            if add_sensitive:
                (parent.files.root / "permissions.py").write_text("policy = 'new'")
        else:
            feedback.append(state)
        return state["messages"]

    async def invoke(graph, state):
        events.append("collect")
        feedback.append(state["messages"][-1].text)
        return {
            "messages": state["messages"],
            "structured_response": VerificationReport.model_validate(outcome("blocked", "app.py")),
        }

    monkeypatch.setattr(collection, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(collection, "invoke_agent", invoke)
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None),
        VerificationSettings(max_repairs=3),
        repair,
        collect=PrimaryEvidenceCollector(parent, object(), []),
    )
    history = {
        "snapshot": current,
        "invocation_id": task.invocation_id,
        "report": previous.model_dump(mode="json"),
    }
    result = await stage.finalize(
        {
            "snapshot": current,
            "baseline": snapshot,
            "original_paths": paths,
            "changed_paths": ["app.py"] if plans is not None else [],
            "messages": [],
            "repairs": 1,
            "status": "blocked",
            "stabilization": 0,
            "intent": {
                **classified,
                "verification_risks": ["data_integrity", "recovery"],
                **intent,
            },
            "checks": [contract().model_dump(mode="json")],
            "reports": {"acceptance": history},
        }
    )
    return events, feedback, result, stage.verification_route, history


@pytest.mark.parametrize(
    ("options", "independent"),
    [
        ({}, False),
        ({"verification_risks": ["permissions"]}, True),
        ({"independent_verification": True}, True),
        ({"strategy": "goal"}, None),
        ({"mode": "standard"}, None),
    ],
)
async def test_main_repair_receives_current_review_decision_before_touching_the_product(
    execution, tmp_path, monkeypatch, options, independent
):
    plans = []
    _, feedback, result, _, _ = await finalization(
        execution, tmp_path, monkeypatch, plans=plans, **options
    )
    assert result["reports"]["acceptance"]["report"]["status"] == "blocked"
    assert len(plans) == 2
    if independent is None:
        assert not any(plans)
        return
    initial, refreshed = plans
    assert initial["fresh_independent_review_required"] is independent
    assert refreshed["fresh_independent_review_required"] is independent
    assert initial["reviewed_digest"] == initial["snapshot_digest"]
    assert initial["reviewed_digest"] == refreshed["reviewed_digest"]
    assert initial["snapshot_digest"] != refreshed["snapshot_digest"]
    view = next(item for item in feedback if isinstance(item, str))
    value = "true" if independent else "false"
    assert '"fresh_independent_review_required":' + value in view


async def test_pre_repair_plan_does_not_authorize_a_later_sensitive_change(
    execution, tmp_path, monkeypatch
):
    plans = []
    _, feedback, result, _, _ = await finalization(
        execution, tmp_path, monkeypatch, plans=plans, add_sensitive=True
    )
    assert not plans[0]["fresh_independent_review_required"]
    assert plans[1]["fresh_independent_review_required"]
    assert "sensitive_inputs_changed" in plans[1]["additional_independent_reasons"]
    assert '"fresh_independent_review_required":true' in feedback[0]
    assert result["reports"]["acceptance"]["report"]["status"] == "blocked"


async def test_missing_execution_uses_existing_repair_before_read_only_collection(
    execution, tmp_path, monkeypatch
):
    events, feedback, result, route, history = await finalization(execution, tmp_path, monkeypatch)
    assert events == ["repair", "repair", "collect"]
    assert feedback[0]["reports"]["acceptance"] == history
    assert feedback[0]["primary_execution_gap"]["missing_inputs"] == ["README.md", "app.py"]
    assert feedback[0]["primary_execution_gap"]["current_process_ids"] == []
    assert '"additional_independent_reasons":[]' in feedback[1]
    assert route["gate_recovery_rounds"] == 1
    assert route["preflight_gap"] == feedback[0]["primary_execution_gap"]
    assert result["reports"]["acceptance"]["report"]["status"] == "blocked"


@pytest.mark.parametrize(
    ("case", "missing"),
    [
        ("targeted", ["demo/README.md"]),
        ("targeted_with_host_command", ["demo/README.md"]),
        ("targeted_and_docs", []),
        ("whole_directory", []),
        ("truncated_catalog", []),
        ("no_validation_tool", []),
    ],
)
async def test_only_a_proven_scoped_input_gap_can_request_execution(case, missing, monkeypatch):
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks import (
        task_verification_policy as policies,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )

    parent = SimpleNamespace(
        configuration=SimpleNamespace(
            harness=HarnessPolicy.select("sim", {}, {}, ()),
            execution_mode="trusted_local",
            task_scope_required=True,
        ),
        tools=[] if case == "no_validation_tool" else [SimpleNamespace(name="run_validation")],
    )
    paths = ["demo/app.py", "demo/README.md"]
    current = manifest(**{path: "tested" for path in paths})
    snapshot = {"capture_config_digest": "scope", "digest": "checked"}
    state = {
        "reports": {
            "acceptance": {
                "invocation_id": "owned",
                "snapshot": snapshot,
                "report": {"status": "failed"},
            }
        },
        "intent": intent().model_dump(mode="json"),
    }
    monkeypatch.setattr(
        policies,
        "task_policy",
        AsyncMock(return_value={"strategy": "standard", "admissions_used": 2}),
    )
    monkeypatch.setattr(
        PipelineSnapshots, "difference", AsyncMock(return_value=([], current, current))
    )
    targeted = {"execution_scope": "readonly_snapshot", "input_paths": [paths[0]]}
    receipts = {"suite": targeted}
    if case == "whole_directory":
        receipts = {"suite": {**targeted, "input_paths": ["demo"]}}
    if case == "targeted_and_docs":
        receipts["docs"] = {**targeted, "input_paths": [paths[1]]}
    if case == "targeted_with_host_command":
        receipts["local"] = {"execution_scope": "host"}
    if case == "truncated_catalog":
        receipts = {str(i): targeted for i in range(RECEIPT_CATALOG_LIMIT)}
    scope = await collection_scope(parent, state, snapshot, paths, (manifest(), current), receipts)
    assert scope["delivery_authority"] == "service"
    assert scope.get("missing_inputs", []) == missing
    if missing:
        assert scope["current_process_ids"] == ["suite"]


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"independent_verification": True}, "required_independent_review"),
        ({"verification_risks": ["permissions"]}, "sensitive_behavior"),
        ({"mode": "standard"}, None),
        ({"strategy": "goal"}, None),
    ],
)
async def test_preflight_never_substitutes_for_a_required_or_external_review(
    execution, tmp_path, monkeypatch, options, reason
):
    events, feedback, result, route, _ = await finalization(
        execution, tmp_path, monkeypatch, **options
    )
    assert events == ["repair", "collect", "repair", "collect"]
    assert "preflight_gap" not in route
    if reason:
        assert f'"additional_independent_reasons":["{reason}"]' in feedback[0]
    else:
        assert "additional_independent_reasons" not in feedback[0]
    assert result["reports"]["acceptance"]["report"]["status"] == "blocked"
