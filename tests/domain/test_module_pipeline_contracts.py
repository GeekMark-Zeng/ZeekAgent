"""Public validation of architecture, ownership, and verification boundaries."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from zeekagent.domain.module_pipeline import ModulePipelinePlan


def plan_payload() -> dict:
    return {
        "design_summary": "Reuse the existing event interface and split only independent files.",
        "requirements": {"render": "Display the current game state."},
        "modules": [
            {
                "id": "logic",
                "owner_key": "implementation",
                "objective": "Advance the game state.",
                "files": ["src/logic.py"],
                "acceptance_criteria": ["Updates produce deterministic state."],
                "interface_contract": "Produces GameState through update().",
                "parallel_notes": "Can develop against the accepted GameState interface.",
            },
            {
                "id": "render",
                "owner_key": "presentation",
                "objective": "Display game state.",
                "files": ["src/render.py"],
                "acceptance_criteria": ["Renders the supplied GameState."],
                "interface_contract": "Consumes GameState through draw().",
                "parallel_notes": "Can develop against the accepted GameState interface.",
            },
        ],
        "relationships": [
            {
                "id": "state_flow",
                "source": "logic",
                "target": "render",
                "kind": "data",
                "contract": "The runtime passes the updated GameState to the renderer.",
            }
        ],
        "scopes": [
            scope("logic_check", "module", ["logic"]),
            scope("render_check", "module", ["render"]),
            scope("integration", "overall", ["logic", "render"], ["state_flow"]),
        ],
    }


def scope(
    name: str, level: str, modules: list[str], relationships: list[str] | None = None
) -> dict:
    return {
        "id": name,
        "level": level,
        "module_ids": modules,
        "requirement_ids": ["render"],
        "relationship_ids": relationships or [],
        "check": {
            "name": name,
            "stage": "test",
            "instructions": "Check the declared observable behavior using fixed inputs.",
        },
    }


def test_runtime_relationships_do_not_impose_implementation_dependencies():
    payload = plan_payload()
    payload["relationships"].append(
        {
            "id": "feedback",
            "source": "render",
            "target": "logic",
            "kind": "call",
            "contract": "Input events call the controller without changing the interface.",
        }
    )
    payload["scopes"][-1]["relationship_ids"].append("feedback")

    plan = ModulePipelinePlan.model_validate(payload)

    assert all(not module.depends_on for module in plan.modules)
    assert len(plan.relationships) == 2
    assert ModulePipelinePlan.model_validate_json(plan.model_dump_json()) == plan


def test_same_stable_owner_can_deliver_multiple_units_with_shared_files():
    payload = plan_payload()
    payload["modules"][1]["owner_key"] = "implementation"
    payload["modules"][1]["files"].append("src/logic.py")
    payload["modules"][1]["depends_on"] = ["logic"]
    payload["modules"][1]["dependency_notes"] = "Requires the accepted logic implementation."

    plan = ModulePipelinePlan.model_validate(payload)

    assert len({module.id for module in plan.modules}) == 2
    assert len({module.owner_key for module in plan.modules}) == 1
    assert plan.modules[1].depends_on == ["logic"]


@pytest.mark.parametrize("path", ["src/logic.py", "SRC/LOGIC.PY", "src/logic.py/child"])
def test_different_owners_cannot_claim_overlapping_files(path):
    payload = plan_payload()
    payload["modules"][1]["files"] = [path]

    with pytest.raises(ValidationError, match="overlap|ownership"):
        ModulePipelinePlan.model_validate(payload)


@pytest.mark.parametrize("path", ["../escape", "src/**", "/root/file", ".git/config"])
def test_file_proposals_must_be_exact_safe_relative_paths(path):
    payload = plan_payload()
    payload["modules"][0]["files"] = [path]

    with pytest.raises(ValidationError):
        ModulePipelinePlan.model_validate(payload)


def test_implementation_dependency_cycles_are_rejected():
    payload = plan_payload()
    for index, dependency in enumerate(["render", "logic"]):
        payload["modules"][index]["depends_on"] = [dependency]
        payload["modules"][index]["dependency_notes"] = "Requires accepted upstream output."

    with pytest.raises(ValidationError, match="cycle"):
        ModulePipelinePlan.model_validate(payload)


@pytest.mark.parametrize("target", ["dependency", "relationship", "scope", "requirement"])
def test_unknown_references_are_rejected(target):
    payload = plan_payload()
    if target == "dependency":
        payload["modules"][0]["depends_on"] = ["missing"]
        payload["modules"][0]["dependency_notes"] = "Requires unknown input."
    elif target == "relationship":
        payload["relationships"][0]["target"] = "missing"
    elif target == "scope":
        payload["scopes"][0]["module_ids"] = ["missing"]
    else:
        payload["scopes"][0]["requirement_ids"] = ["missing"]

    with pytest.raises(ValidationError, match="unknown"):
        ModulePipelinePlan.model_validate(payload)


def test_dependencies_require_an_explanation_of_the_accepted_prerequisite():
    payload = plan_payload()
    payload["modules"][1]["depends_on"] = ["logic"]

    with pytest.raises(ValidationError, match="dependency_notes"):
        ModulePipelinePlan.model_validate(payload)


@pytest.mark.parametrize("mutation", ["optional", "disabled", "missing", "partial"])
def test_missing_required_integration_coverage_stays_pending(mutation):
    payload = plan_payload()
    if mutation == "optional":
        payload["scopes"][-1]["check"]["required"] = False
    elif mutation == "disabled":
        payload["scopes"][-1]["check"]["enabled"] = False
    elif mutation == "missing":
        payload["scopes"].pop()
    else:
        payload["scopes"][-1]["module_ids"] = ["logic"]
        payload["scopes"][-1]["relationship_ids"] = []

    plan = ModulePipelinePlan.model_validate(payload)
    assert plan.pending_coverage() == {
        "modules": [],
        "requirements": [],
        "relationships": ["state_flow"],
    }


def test_required_overall_check_can_cover_a_module_without_a_duplicate_local_check():
    payload = plan_payload()
    payload["scopes"][0]["check"]["required"] = False

    plan = ModulePipelinePlan.model_validate(payload)
    assert plan.pending_coverage() == {"modules": [], "requirements": [], "relationships": []}


def test_unchecked_runtime_relationship_stays_pending():
    payload = plan_payload()
    payload["scopes"][-1]["relationship_ids"] = []

    plan = ModulePipelinePlan.model_validate(payload)
    assert plan.pending_coverage()["relationships"] == ["state_flow"]


def test_unchecked_requirement_stays_pending():
    payload = plan_payload()
    payload["requirements"]["save"] = "Persist game progress."

    plan = ModulePipelinePlan.model_validate(payload)
    assert plan.pending_coverage()["requirements"] == ["save"]


def test_group_checks_require_all_members_of_the_declared_relationship():
    payload = plan_payload()
    extra = deepcopy(payload["modules"][0])
    extra.update(id="audio", owner_key="sound", files=["src/audio.py"])
    payload["modules"].append(extra)
    payload["scopes"].append(scope("audio_check", "module", ["audio"]))
    payload["scopes"][-2]["module_ids"].append("audio")
    payload["scopes"].append(scope("bad_group", "group", ["logic", "audio"], ["state_flow"]))

    with pytest.raises(ValidationError, match="endpoints"):
        ModulePipelinePlan.model_validate(payload)


def test_one_module_can_use_one_overall_check_without_artificial_groups():
    payload = plan_payload()
    payload["modules"] = payload["modules"][:1]
    payload["relationships"] = []
    payload["scopes"] = [scope("complete", "overall", ["logic"])]

    plan = ModulePipelinePlan.model_validate(payload)

    assert len(plan.scopes) == 1
    assert plan.scopes[0].level == "overall"


def test_root_input_error_identifies_the_item_and_explains_module_selection():
    payload = plan_payload()
    payload["scopes"][-1]["input_paths"] = ["."]

    with pytest.raises(ValidationError) as caught:
        ModulePipelinePlan.model_validate(payload)

    error = caught.value.errors(include_url=False)[0]
    assert error["loc"] == ("scopes", 2, "input_paths", 0)
    assert "module_ids" in error["msg"]
    assert "input_paths=[]" in error["msg"]
    assert "Git metadata" not in error["msg"]
    assert payload["scopes"][-1]["input_paths"] == ["."]


def test_pending_coverage_lists_missing_requirements_and_relationships():
    payload = plan_payload()
    payload["scopes"] = payload["scopes"][-1:]
    payload["scopes"][0]["requirement_ids"] = []
    payload["scopes"][0]["relationship_ids"] = []

    plan = ModulePipelinePlan.model_validate(payload)
    assert plan.pending_coverage() == {
        "modules": [],
        "requirements": ["render"],
        "relationships": ["state_flow"],
    }


@pytest.mark.parametrize(
    "path",
    [
        ".",
        "./src/logic.py",
        "../escape",
        "C:/private/file",
        "/root/file",
        ".GIT/config",
        "src/**",
        "src/",
        "src\\logic.py",
        "src/logic.py.",
    ],
)
def test_scope_inputs_cannot_broaden_or_alias_the_frozen_file_set(path):
    payload = plan_payload()
    payload["scopes"][-1]["input_paths"] = [path]

    with pytest.raises(ValidationError):
        ModulePipelinePlan.model_validate(payload)
