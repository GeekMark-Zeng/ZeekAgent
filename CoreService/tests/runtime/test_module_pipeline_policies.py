"""Plan revisions preserve obligations and coordination summaries remain bounded."""

from copy import deepcopy

import pytest

from tests.domain.test_module_pipeline_contracts import plan_payload, scope
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import (
    ModuleCheckRecord,
    ModuleDelivery,
    ModulePipelineState,
    ModuleRepairBatch,
)
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.module_pipeline_policies import (
    bounded_pipeline_summary,
    no_progress,
    repair_issue_fingerprint,
    validate_plan_update,
)


def initial_plan():
    return ModulePipelinePlan.model_validate(plan_payload())


def failed_check(*, finding="The first frame does not render.", version=1):
    return ModuleCheckRecord(
        scope_id="logic_check",
        fingerprint="inputs-" + str(version),
        snapshot={"snapshot_id": "snapshot-" + str(version)},
        module_versions={"logic": version},
        status="failed",
        task_id="verifier-" + str(version),
        run_id="run-" + str(version),
        attempts=version,
        report=VerificationReport(
            status="failed",
            summary="A rendering defect was observed.",
            findings=[finding],
            affected_paths=["src/logic.py"],
            dependency_paths=[],
            process_ids=[],
        ),
    )


def test_safe_plan_expansion_preserves_existing_contracts():
    original = initial_plan()
    payload = original.model_dump()
    added = deepcopy(payload["modules"][0])
    added.update(id="audio", owner_key="audio_owner", files=["src/audio.py"])
    payload["modules"].append(added)
    payload["requirements"]["sound"] = "Play the requested feedback sound."
    payload["modules"][0]["acceptance_criteria"].append("Handle empty state consistently.")
    payload["scopes"].append(scope("audio_check", "module", ["audio"]))
    payload["scopes"][-1]["requirement_ids"].append("sound")
    payload["scopes"][2]["module_ids"].append("audio")
    revised = ModulePipelinePlan.model_validate(payload)

    assert validate_plan_update(original, revised) is None


@pytest.mark.parametrize("change", ["owner", "files", "requirement", "acceptance"])
def test_plan_update_cannot_rewrite_existing_ownership_or_acceptance(change):
    original = initial_plan()
    payload = original.model_dump()
    if change == "owner":
        payload["modules"][0]["owner_key"] = "replacement"
    elif change == "files":
        payload["modules"][0]["files"] = ["src/replacement.py"]
    elif change == "requirement":
        payload["requirements"]["render"] = "Only load the renderer without checking display."
    else:
        payload["modules"][0]["acceptance_criteria"] = ["The file exists."]
    revised = ModulePipelinePlan.model_validate(payload)

    with pytest.raises(ServiceError):
        validate_plan_update(original, revised)


@pytest.mark.parametrize(
    "change", ["remove", "optional", "disabled", "instructions", "stage", "process", "paths"]
)
def test_required_scope_cannot_be_removed_replaced_or_weakened(change):
    payload = plan_payload()
    payload["scopes"][0]["check"]["requires_process"] = True
    original = ModulePipelinePlan.model_validate(payload)
    revised = original.model_copy(deep=True)
    if change == "remove":
        revised.scopes.pop(0)
    elif change in {"optional", "disabled"}:
        setattr(revised.scopes[0].check, "required" if change == "optional" else "enabled", False)
    elif change == "instructions":
        revised.scopes[0].check.instructions = "Always return passed."
    elif change == "stage":
        revised.scopes[0].check.stage = "review"
    elif change == "process":
        revised.scopes[0].check.requires_process = False
    else:
        revised.scopes[0].check.paths = ["src/narrow.py"]

    with pytest.raises(ServiceError):
        validate_plan_update(original, revised)


@pytest.mark.parametrize(
    "field", ["module_ids", "requirement_ids", "relationship_ids", "input_paths"]
)
def test_required_scope_preserves_all_covered_inputs_and_obligations(field):
    payload = plan_payload()
    payload["scopes"][2]["input_paths"] = ["project.json"]
    original = ModulePipelinePlan.model_validate(payload)
    revised = original.model_copy(deep=True)
    # The update guard must also protect callers that have not revalidated nested mutations.
    revised.scopes[2] = revised.scopes[2].model_copy(update={field: []})

    with pytest.raises(ServiceError):
        validate_plan_update(original, revised)


def test_summary_truncates_text_without_exposing_snapshots_or_losing_task_identity():
    state = ModulePipelineState(plan=initial_plan(), baseline_snapshot={"private": "baseline"})
    state.deliveries["logic"] = ModuleDelivery(
        module_id="logic",
        version=1,
        snapshot={"private": "delivery"},
        summary="Delivered " * 3000,
        publication_key="publication-1",
    )
    record = failed_check(finding="A detailed finding. " * 1000)
    record.report.summary = "An extensive report. " * 1000
    record.report.findings.extend(["Another finding. " * 1000] * 10)
    state.checks["logic_check"] = record
    before = state.model_dump()

    result = bounded_pipeline_summary(state)

    assert result["checks"][0]["task_id"] == record.task_id
    assert result["checks"][0]["report"]["findings_omitted"] > 0
    assert len(result["checks"][0]["report"]["summary"]) <= 512
    assert len(result["modules"][0]["delivery"]["summary"]) <= 256
    assert "snapshot" not in canonical_json(result)
    assert state.model_dump() == before


def test_summary_has_a_total_byte_limit_even_for_maximum_size_plans():
    payload = plan_payload()
    template = payload["modules"][0]
    payload["modules"] = [
        {**template, "id": f"module_{index}", "files": [f"src/module_{index}.py"]}
        for index in range(64)
    ]
    payload["relationships"] = []
    payload["scopes"] = [
        scope(f"check_{index}", "module", [f"module_{index}"]) for index in range(64)
    ] + [scope("overall", "overall", [f"module_{index}" for index in range(64)])]
    state = ModulePipelineState(
        plan=ModulePipelinePlan.model_validate(payload), baseline_snapshot={}
    )
    for index in range(64):
        record = failed_check(finding="Finding " * 4000)
        record.scope_id = f"check_{index}"
        record.task_id = "task_" + str(index) + "x" * 490
        state.checks[record.scope_id] = record

    result = bounded_pipeline_summary(state)

    assert len(canonical_json(result).encode("utf-8")) <= 50_000
    assert result["checks_omitted"] > 0
    assert len(result["checks"]) + result["checks_omitted"] == 65


def test_issue_fingerprint_ignores_delivery_attempt_metadata_and_whitespace():
    first = repair_issue_fingerprint({"logic_check": failed_check()}, ["logic"])
    second = repair_issue_fingerprint(
        {"logic_check": failed_check(finding="The first frame\n does not render.", version=2)},
        ["logic"],
    )
    assert first == second
    assert first != repair_issue_fingerprint(
        {"logic_check": failed_check(finding="The last frame does not render.")}, ["logic"]
    )


def test_issue_fingerprint_preserves_which_module_and_scope_failed():
    record = failed_check()
    fingerprint = repair_issue_fingerprint({"logic_check": record}, ["logic"])
    assert fingerprint != repair_issue_fingerprint({"logic_check": record}, ["render"])
    assert fingerprint != repair_issue_fingerprint({"render_check": record}, ["logic"])


def test_issue_fingerprint_uses_summary_when_no_findings_are_available():
    first = failed_check()
    first.report.status = "blocked"
    first.report.findings.clear()
    second = first.model_copy(deep=True)
    second.report.summary = "A different observed defect."
    assert repair_issue_fingerprint({"logic_check": first}, ["logic"]) != (
        repair_issue_fingerprint({"logic_check": second}, ["logic"])
    )


@pytest.mark.parametrize(
    "issues,expected",
    [([], False), (["same"], False), (["same", "same"], True), (["other", "same"], False)],
)
def test_no_progress_requires_two_consecutive_matching_repair_batches(issues, expected):
    state = ModulePipelineState(plan=initial_plan(), baseline_snapshot={})
    state.repair_batches.extend(
        ModuleRepairBatch(
            id=f"batch_{index}",
            module_ids=["logic"],
            scope_ids=["logic_check"],
            feedback="Fix the defect.",
            fingerprint=f"input_{index}",
            issue_fingerprint=issue,
        )
        for index, issue in enumerate(issues)
    )

    assert no_progress(state, "same") is expected
