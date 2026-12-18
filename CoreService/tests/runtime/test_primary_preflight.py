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
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.verification import VerificationReport, VerificationSettings
from zeekagent.modules.agent.internal.runtime.primary_collection import PrimaryEvidenceCollector
from zeekagent.modules.agent.internal.runtime.primary_scope import collection_scope
from zeekagent.modules.agent.internal.runtime.verification_reuse import RECEIPT_CATALOG_LIMIT
from zeekagent.modules.agent.internal.runtime.verification_stage import VerificationStage


async def finalization(
    execution, tmp_path, monkeypatch, *, mode="sim", strategy="standard", **intent
):
    import zeekagent.modules.agent.internal.runtime.pipeline_snapshots as inputs
    import zeekagent.modules.agent.internal.runtime.primary_collection as collection
    import zeekagent.modules.agent.internal.runtime.task_verification_policy as policies

    parent, snapshot, _, _, task, previous = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select(mode, {}, {}, ())}
    )
    paths = ["README.md", "app.py"]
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

    async def repair(state):
        events.append("repair")
        if len(events) == 1:
            (parent.files.root / "app.py").write_text("print(1)")
            (parent.files.root / "README.md").write_text("Updated benchmark.")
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
        "snapshot": snapshot,
        "invocation_id": task.invocation_id,
        "report": previous.model_dump(mode="json"),
    }
    result = await stage.finalize(
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "original_paths": paths,
            "changed_paths": [],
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
    import zeekagent.modules.agent.internal.runtime.task_verification_policy as policies
    from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots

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
