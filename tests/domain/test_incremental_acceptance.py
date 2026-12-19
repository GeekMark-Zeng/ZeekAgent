"""Unscheduled acceptance obligations stay visible during incremental admission."""

from zeekagent.domain.module_pipeline import ModulePipelinePlan


def test_incremental_plan_preserves_unassigned_requirements_until_a_check_covers_them():
    plan = ModulePipelinePlan.model_validate(
        {
            "design_summary": "Admit the available independent unit before scheduling its check.",
            "requirements": {"behavior": "The value is visible to the user."},
            "modules": [
                {
                    "id": "value",
                    "owner_key": "value-owner",
                    "files": ["value.js"],
                    "parallel_notes": "Independent unit with a stable value export.",
                    "objective": "Implement the visible value.",
                    "interface_contract": "Export the value.",
                    "acceptance_criteria": ["The value equals the requested value."],
                }
            ],
            "scopes": [],
        }
    )
    assert plan.pending_coverage()["requirements"] == ["behavior"]
    assert plan.pending_coverage()["modules"] == ["value"]
