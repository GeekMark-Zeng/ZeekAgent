"""Scope inputs follow real dependency versions without substituting historical workspace bytes."""

import pytest

from tests.runtime.test_command_snapshots import command_tools as command_tools
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_snapshots import (
    module_tools as module_tools,
)
from tests.runtime.test_module_snapshots import (
    saved_snapshot,
    snapshot_contents,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import ModuleDelivery, ModulePipelineState
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.agent.internal.runtime.module_snapshots import (
    compose_scope_snapshot,
    project_snapshot,
)
from zeekagent.modules.execution.internal.runtime.module_scope_inputs import (
    delivery_input_paths,
    prerequisite_ids,
    resolve_scope_inputs,
)


def state_with_modules(*, dependencies=None, local_inputs=None, group_inputs=None):
    dependencies, local_inputs = dependencies or {}, local_inputs or {}
    modules = [
        {
            "id": name,
            "owner_key": "owner-" + name,
            "objective": "Implement module " + name,
            "files": [name + ".py"],
            "acceptance_criteria": ["The declared behavior is correct."],
            "parallel_notes": "Independent against its declared accepted inputs.",
            "depends_on": dependencies.get(name, []),
            "dependency_notes": "Uses its accepted prerequisite outputs.",
        }
        for name in ("a", "b", "c", "d")
    ]
    scopes = [
        {
            "id": name,
            "level": "module",
            "module_ids": [name],
            "input_paths": local_inputs.get(name, []),
            "requirement_ids": ["behavior"],
            "check": {
                "name": name,
                "stage": "review",
                "instructions": "Inspect this module and its actual input versions.",
            },
        }
        for name in ("a", "b", "c", "d")
    ]
    scopes.extend(
        [
            {
                "id": "group",
                "level": "group",
                "module_ids": ["a", "b"],
                "input_paths": group_inputs or [],
                "requirement_ids": ["behavior"],
                "check": {
                    "name": "group",
                    "stage": "review",
                    "instructions": "Inspect the real module interaction.",
                },
            },
            {
                "id": "overall",
                "level": "overall",
                "module_ids": ["a", "b", "c", "d"],
                "requirement_ids": ["behavior"],
                "check": {
                    "name": "overall",
                    "stage": "review",
                    "instructions": "Inspect the entire application.",
                },
            },
        ]
    )
    return ModulePipelineState(
        plan=ModulePipelinePlan.model_validate(
            {
                "design_summary": "Small modules with declared dependencies and fixed inputs.",
                "requirements": {"behavior": "Produce the required combined behavior."},
                "modules": modules,
                "scopes": scopes,
            }
        ),
        baseline_snapshot={"snapshot_id": "baseline", "digest": "baseline"},
    )


def scope(state, identifier):
    return next(item for item in state.plan.scopes if item.id == identifier)


def deliver(state, identifier, *, version=1, status="accepted", inputs=None, dependencies=None):
    digests = {identifier + ".py": content_digest(identifier)} | (inputs or {})
    delivery = ModuleDelivery(
        module_id=identifier,
        version=version,
        status=status,
        snapshot={
            "snapshot_id": identifier + str(version),
            "digest": content_digest(digests),
            "input_paths": sorted(digests),
            "file_digests": digests,
        },
        dependency_versions=dependencies or {},
        summary="Frozen module delivery.",
        publication_key=identifier + str(version),
    )
    state.deliveries[identifier] = delivery
    return delivery


def test_prerequisites_expand_real_and_local_input_edges_without_unrelated_group_members():
    state = state_with_modules(dependencies={"a": ["c"], "c": ["d"]}, group_inputs=["b.py"])
    assert prerequisite_ids(state, ["a"]) == {"c", "d"}
    assert prerequisite_ids(state, ["a", "b"]) == {"c", "d"}
    scope(state, "a").input_paths = ["b.py"]
    assert prerequisite_ids(state, ["a"]) == {"b", "c", "d"}


def test_module_publication_freezes_group_configuration_without_waiting_for_group_peers():
    state = state_with_modules(group_inputs=["settings.json"], dependencies={"a": ["c"]})
    assert delivery_input_paths(state, "a") == ["a.py", "c.py", "settings.json"]
    assert prerequisite_ids(state, ["a"]) == {"c"}


def test_group_only_external_owned_input_is_not_frozen_into_independent_module_delivery():
    state = state_with_modules(group_inputs=["c.py", "settings.json"])
    assert delivery_input_paths(state, "a") == ["a.py", "settings.json"]
    assert prerequisite_ids(state, ["a"]) == set()
    scope(state, "a").input_paths = ["c.py"]
    assert delivery_input_paths(state, "a") == ["a.py", "c.py", "settings.json"]


def test_overall_only_external_owned_input_does_not_create_a_developer_prerequisite():
    state = state_with_modules()
    scope(state, "overall").input_paths = ["c.py", "settings.json"]
    assert delivery_input_paths(state, "a") == ["a.py", "settings.json"]
    assert prerequisite_ids(state, ["a"]) == set()


def test_local_check_does_not_wait_for_unrelated_later_module_of_same_owner():
    state = state_with_modules()
    state.plan.modules[1].owner_key = state.plan.modules[0].owner_key
    deliver(state, "a", status="delivered")
    result = resolve_scope_inputs(state, scope(state, "a"))
    assert result.module_versions == {"a": 1}
    assert result.local_snapshot == state.deliveries["a"].snapshot


def test_local_inputs_cannot_form_a_hidden_circular_prerequisite():
    state = state_with_modules(local_inputs={"a": ["b.py"], "b": ["a.py"]})
    with pytest.raises(ServiceError, match="cycle"):
        prerequisite_ids(state, ["a"])


@pytest.mark.parametrize("status", ["delivered", "stale"])
def test_group_external_input_requires_current_accepted_owner(status):
    state = state_with_modules(group_inputs=["c.py"])
    deliver(state, "a")
    deliver(state, "b")
    deliver(state, "c", status=status)
    with pytest.raises(ServiceError, match="module input"):
        resolve_scope_inputs(state, scope(state, "group"))


def test_group_identity_includes_external_input_owner_and_recursive_dependency_versions():
    state = state_with_modules(group_inputs=["c.py"], dependencies={"c": ["d"]})
    deliver(state, "a")
    deliver(state, "b")
    deliver(state, "c", version=2, dependencies={"d": 3})
    deliver(state, "d", version=3)
    result = resolve_scope_inputs(state, scope(state, "group"))
    assert result.module_versions == {"a": 1, "b": 1, "c": 2, "d": 3}
    assert result.input_paths == ["a.py", "b.py", "c.py", "d.py"]
    assert [paths for _, paths in result.sources] == [["a.py"], ["b.py"], ["c.py"], ["d.py"]]


def test_local_check_rejects_new_dependency_bytes_not_present_in_original_delivery():
    state = state_with_modules(dependencies={"a": ["c"]})
    deliver(state, "c", version=2)
    deliver(state, "a", status="delivered", inputs={"c.py": "old-bytes"}, dependencies={"c": 2})
    with pytest.raises(ServiceError, match="different accepted input"):
        resolve_scope_inputs(state, scope(state, "a"))


def test_local_check_keeps_its_frozen_dependency_version_and_snapshot():
    state = state_with_modules(dependencies={"a": ["c"], "c": ["d"]})
    deliver(state, "d", version=3)
    deliver(state, "c", version=2, dependencies={"d": 3})
    delivered = deliver(
        state,
        "a",
        status="delivered",
        dependencies={"c": 2, "d": 3},
        inputs={"c.py": content_digest("c"), "d.py": content_digest("d")},
    )
    result = resolve_scope_inputs(state, scope(state, "a"))
    assert result.module_versions == {"a": 1, "c": 2, "d": 3}
    assert result.local_snapshot == delivered.snapshot
    assert result.sources == []


def test_old_dependency_version_blocks_group_even_if_each_member_is_accepted():
    state = state_with_modules(dependencies={"a": ["c"]})
    deliver(state, "a", dependencies={"c": 1})
    deliver(state, "b")
    deliver(state, "c", version=2)
    with pytest.raises(ServiceError, match="no longer current"):
        resolve_scope_inputs(state, scope(state, "group"))


@pytest.mark.parametrize("missing", [False, True])
def test_unowned_configuration_must_be_explicitly_frozen_and_agree(missing):
    state = state_with_modules(group_inputs=["settings.json"])
    deliver(state, "a", inputs={"settings.json": "version-a"})
    deliver(state, "b", inputs={} if missing else {"settings.json": "version-b"})
    with pytest.raises(ServiceError, match="freeze|conflicting configuration"):
        resolve_scope_inputs(state, scope(state, "group"))


def test_explicit_configuration_absence_is_not_replaced_with_baseline_file():
    state = state_with_modules(group_inputs=["settings.json"])
    first = deliver(state, "a", inputs={"settings.json": None})
    deliver(state, "b", inputs={"settings.json": None})
    result = resolve_scope_inputs(state, scope(state, "group"))
    assert result.sources[-1] == (first.snapshot, ["settings.json"])


async def test_composed_group_uses_accepted_external_module_and_matching_frozen_config(
    module_tools,
):
    state = state_with_modules(group_inputs=["c.py", "settings.json"])
    state.baseline_snapshot = await saved_snapshot(
        module_tools, {"a.py": b"old", "b.py": b"old", "c.py": b"old", "settings.json": b"old"}
    )
    for name in ("a", "b", "c"):
        files = {name + ".py": ("new " + name).encode(), "settings.json": b"frozen config"}
        delivery = deliver(state, name)
        delivery.snapshot = await project_snapshot(
            module_tools, await saved_snapshot(module_tools, files), list(files)
        )
    resolved = resolve_scope_inputs(state, scope(state, "group"))
    snapshot = await compose_scope_snapshot(
        module_tools, resolved.baseline_snapshot, resolved.sources, resolved.input_paths
    )
    assert await snapshot_contents(module_tools, snapshot) == {
        "a.py": b"new a",
        "b.py": b"new b",
        "c.py": b"new c",
        "settings.json": b"frozen config",
    }


def test_overall_input_identity_covers_all_modules():
    state = state_with_modules()
    for name in ("a", "b", "c", "d"):
        deliver(state, name)
    assert resolve_scope_inputs(state, scope(state, "overall")).module_versions == {
        "a": 1,
        "b": 1,
        "c": 1,
        "d": 1,
    }
