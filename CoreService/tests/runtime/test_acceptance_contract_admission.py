"""New intent contracts are mandatory where needed and remain exact across review modes."""

from types import SimpleNamespace

import pytest

from tests.runtime.test_intent_pipeline import decision
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.modules.agent.internal.runtime.intent import IntentFormat
from zeekagent.modules.agent.internal.runtime.task_constraint_format import grounded_scope_schema
from zeekagent.modules.agent.internal.verification.goal_criterion_references import (
    retained_requirements,
)
from zeekagent.modules.agent.internal.verification.outcome_coverage import outcome_requirements


@pytest.mark.parametrize("missing", [True, False])
def test_new_implementation_intent_cannot_omit_or_empty_its_user_outcomes(missing):
    value = decision()
    value.pop("task_constraint")
    value.pop("acceptance_outcomes") if missing else value.update(acceptance_outcomes=[])
    with pytest.raises(ServiceError, match="outcomes"):
        IntentFormat().result_schema.validate(value)
    assert IntentDecision.model_validate(value).acceptance_outcomes == []


def test_discussion_does_not_create_implementation_outcomes():
    value = decision(intent="question")
    value.pop("task_constraint")
    result = IntentFormat().result_schema.validate(value)
    assert not result.get("acceptance_outcomes")
    assert result["intent"] == "question"


def test_contract_validation_preserves_the_original_permission_evidence_validator():
    value = decision()
    value["task_constraint"].update(
        action="restrict",
        evidence="Invented user authority.",
        write_scope={"allow": [], "deny": []},
    )
    with pytest.raises(ValueError, match="verbatim"):
        IntentFormat(grounded_scope_schema(["Read the project."])).result_schema.validate(value)


@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_first_formal_review_receives_frozen_user_criteria_in_both_modes(strategy):
    requirement = outcome_requirements(decision())[0]
    task = AgentTask.model_validate(
        {
            "id": "task",
            "run_id": "run",
            "development_id": "dev",
            "generation": 1,
            "logical_key": "review",
            "managed_by": "verification",
            "verification_strategy": strategy,
            "contract": {
                "title": "Review",
                "purpose": "verification",
                "task": "Check the requested result.",
                "acceptance_criteria": [requirement.id + "\n" + requirement.requirement],
                "context": "{}",
            },
        }
    )
    restored = AgentTask.model_validate_json(task.model_dump_json())
    criteria = await retained_requirements(restored, SimpleNamespace())
    assert criteria.requirements == {requirement.id: requirement.requirement}
    assert criteria.coverage == {}


def test_data_risk_adds_semantic_values_when_the_proposal_only_lists_other_results():
    intent = {**decision(), "verification_risks": ["data_integrity"]}
    requirements = outcome_requirements(intent)
    assert len(requirements) == 2
    assert requirements[1].kind == "data_semantics"
    assert "calendar validity" in requirements[1].requirement


def test_evidence_plan_distinguishes_executed_measurements_from_documentation():
    from zeekagent.modules.agent.internal.verification.outcome_coverage import evidence_plan

    outcomes = outcome_requirements(
        {
            "verification_risks": ["data_integrity"],
            "acceptance_outcomes": [
                {
                    "requirement": "Measure throughput",
                    "kind": "behavior",
                    "viewports": [],
                    "persistent": False,
                },
                {
                    "requirement": "Document entry",
                    "kind": "documentation",
                    "viewports": [],
                    "persistent": False,
                },
            ],
        }
    )
    plan = evidence_plan(outcomes)
    assert [entry["minimum_distinct_assertions"] for entry in plan] == [1, 0, 2]
    assert [entry["requirement"] for entry in plan] == [o.requirement for o in outcomes]
    assert all("id" not in entry for entry in plan)
    assert plan[0]["command_reference"] == ["process_id", "test_path", "test_name"]
    assert "command_reference" not in plan[1]


def test_implementation_receives_the_same_data_obligations_as_the_independent_reviewer():
    from zeekagent.modules.agent.internal.verification.behavior_coverage import (
        coverage_checks,
        implementation_contract,
    )

    intent = {**decision(), "verification_risks": ["data_integrity", "isolation", "recovery"]}
    contract = implementation_contract(intent)
    check = coverage_checks(
        [{"name": "acceptance", "stage": "review", "instructions": "Check behavior."}],
        intent,
        ["app.py"],
        goal=False,
    )[0]
    assert contract["behavior_obligations"] == [
        {
            "coverage_id": row["id"],
            "requirement": row["requirement"],
            "inspection_allowed": row["inspection_allowed"],
        }
        for row in check["coverage_requirements"]
    ]
    assert len(contract["behavior_obligations"]) == 5
    assert contract["independent_review_risks"] == ["isolation"]
    assert implementation_contract(decision("question"))["behavior_obligations"] == []
