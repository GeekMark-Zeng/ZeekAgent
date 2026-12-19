"""Verifier contracts retain actual acceptance facts without duplicated instructions."""

import json

import pytest

from tests.domain.test_module_pipeline_contracts import plan_payload
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_check_contract import (
    build_check_contract,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord, ModulePipelineState


def state():
    return ModulePipelineState(
        plan=ModulePipelinePlan.model_validate(plan_payload()), baseline_snapshot={}
    )


def test_contract_contains_real_requirements_module_acceptance_and_interactions():
    current = state()
    scope = current.plan.scopes[-1]
    contract = build_check_contract(current, scope)
    context = json.loads(contract.context)

    assert contract.task == scope.check.instructions
    assert scope.check.instructions not in contract.context
    assert context["requirements"] == current.plan.requirements
    assert context["relationships"][0]["contract"] == current.plan.relationships[0].contract
    assert (
        context["modules"][0]["acceptance_criteria"] == current.plan.modules[0].acceptance_criteria
    )
    assert context["modules"][0]["interface_contract"] == current.plan.modules[0].interface_contract
    assert context["scope"] == {
        "id": scope.id,
        "level": scope.level,
        "input_paths": scope.input_paths,
    }
    assert contract.result_format == "verification"
    assert contract.writable_paths == []
    expected = set(current.plan.requirements.values()) | {
        goal for module in current.plan.modules for goal in module.acceptance_criteria
    }
    assert set(contract.acceptance_criteria) == expected
    assert "mocks" in contract.role_brief.lower()


def test_module_contract_keeps_only_the_relevant_requirement_and_module_facts():
    current = state()
    current.plan.requirements["other"] = "An unrelated feature needs a separate check."
    contract = build_check_contract(current, current.plan.scopes[0])
    context = json.loads(contract.context)

    assert [module["id"] for module in context["modules"]] == ["logic"]
    assert "other" not in context["requirements"]
    assert context["relationships"] == []


def test_service_delta_artifact_is_an_explicit_verifier_input():
    current = state()
    contract = build_check_contract(
        current,
        current.plan.scopes[0],
        review_context={"details_artifact_id": "artifact-delta", "summary": "artifact-untrusted"},
    )
    assert contract.input_artifact_ids == ["artifact-delta"]


def test_maximum_instructions_are_not_extended_past_the_task_limit():
    current = state()
    scope = current.plan.scopes[0]
    scope.check.instructions = "x" * 32768
    scope.check.requires_process = True

    contract = build_check_contract(current, scope)

    assert contract.task == "x" * 32768
    assert "process" in contract.role_brief.lower()
    assert "required" in contract.role_brief.lower()


def test_runtime_contract_is_deterministic_and_preserves_receipt_and_version_identity():
    current = state()
    scope = current.plan.scopes[-1]
    record = ModuleCheckRecord(
        scope_id=scope.id,
        fingerprint="inputs",
        snapshot={},
        module_versions={"render": 3, "logic": 2},
        retained_process_ids=["process-1", "process-2"],
        run_id="run-1",
    )

    first = build_check_contract(current, scope, record)
    second = build_check_contract(current, scope, record.model_copy(deep=True))
    context = json.loads(first.context)

    assert first.model_dump_json() == second.model_dump_json()
    assert context["module_versions"] == {"logic": 2, "render": 3}
    assert context["retained_process_ids"] == ["process-1", "process-2"]
    assert "reuse" in first.role_brief.lower()


def test_oversized_architecture_fails_preflight_instead_of_truncating_acceptance():
    current = state()
    scope = current.plan.scopes[0]
    current.plan.modules[0].acceptance_criteria = ["a" * 4096] * 7

    with pytest.raises(ServiceError) as error:
        build_check_contract(current, scope)

    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert "smaller" in error.value.message.lower()
    assert len(current.plan.modules[0].acceptance_criteria) == 7


def test_oversized_runtime_receipt_context_is_rejected_without_dropping_receipt_ids():
    current = state()
    scope = current.plan.scopes[0]
    record = ModuleCheckRecord(
        scope_id=scope.id,
        fingerprint="inputs",
        snapshot={},
        module_versions={"logic": 1},
        retained_process_ids=[f"process-{index}-" + "x" * 490 for index in range(80)],
        run_id="run-1",
    )

    with pytest.raises(ServiceError) as error:
        build_check_contract(current, scope, record)

    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert len(record.retained_process_ids) == 80


def test_record_from_another_check_cannot_be_used_as_the_contract_input():
    current = state()
    record = ModuleCheckRecord(
        scope_id="another",
        fingerprint="inputs",
        snapshot={},
        module_versions={"logic": 1},
        run_id="run-1",
    )

    with pytest.raises(ServiceError) as error:
        build_check_contract(current, current.plan.scopes[0], record)

    assert error.value.code == ErrorCode.INVALID_REQUEST
