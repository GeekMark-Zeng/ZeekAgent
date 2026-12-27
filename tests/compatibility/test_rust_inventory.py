"""Behavior-level constraints on the migration comparison report."""

from copy import deepcopy

import pytest

from tooling.rust_inventory import (
    BASELINE,
    ROOT,
    checklist,
    compare_surface,
    divergences,
    inventory,
    read,
    reviewed_extensions,
)

BASE = {"operations": {"GET /a": "readA B/service digest", "POST /b": "writeB B/service digest"}}


def test_only_the_reviewed_provider_and_harness_extensions_differ_from_the_frozen_inventory():
    baseline, current = read(BASELINE), inventory(ROOT)
    expected = [
        "interfaces/contracts/runtime/harness.schema.json",
        "schemas/HarnessPolicy",
        "schemas/ProviderDefinition",
    ]
    assert divergences(baseline, current) == expected
    assert sorted(reviewed_extensions(ROOT, baseline, current)) == expected


def test_unreviewed_provider_changes_still_fail_the_frozen_contract_check():
    baseline, current = read(BASELINE), inventory(ROOT)
    current["schemas"]["ProviderDefinition"] = "other-schema"
    assert "schemas/ProviderDefinition" not in reviewed_extensions(ROOT, baseline, current)


@pytest.mark.parametrize(
    "group, key",
    [("interfaces", "contracts/runtime/harness.schema.json"), ("schemas", "HarnessPolicy")],
)
def test_the_harness_extension_requires_both_exact_schemas(group, key):
    baseline, current = read(BASELINE), inventory(ROOT)
    current[group][key] = "another-change"
    assert list(reviewed_extensions(ROOT, baseline, current)) == ["schemas/ProviderDefinition"]


def test_all_desktop_requests_need_a_behavior_review_including_recovery_overrides():
    items = checklist(read(ROOT / "contracts/api/openapi/openapi.json"))
    owners = {
        item["route"]: item["owner"]
        for item in items
        if item["review"] and item["gate"] == "required"
    }
    assert owners.keys() == read(BASELINE)["operations"].keys()
    assert next(item for item in items if item["id"] == "resumeRun")["owner"] == "H/history"


def test_candidate_cannot_substitute_an_operation_on_the_right_route():
    actual = {"operations": [{"method": "get", "path": "/a", "id": "writeB"}]}
    assert compare_surface(BASE, actual)["mismatched"] == ["GET /a"]


def test_unknown_routes_and_unimplemented_routes_are_not_counted_as_compatible():
    actual = {"operations": [{"method": "post", "path": "/a", "id": "writeB"}]}
    assert compare_surface(BASE, actual) == {
        "missing": ["GET /a", "POST /b"],
        "extra": ["POST /a"],
        "mismatched": [],
    }


def test_ambiguous_route_registration_is_rejected():
    op = {"method": "get", "path": "/a", "id": "readA"}
    with pytest.raises(ValueError, match="Duplicate route"):
        compare_surface(BASE, {"operations": [op, op]})


def test_schema_change_cannot_hide_behind_an_unchanged_operation_count():
    baseline = {"schemas": {"Request": "abc", "Response": "def"}, **BASE}
    actual = deepcopy(baseline)
    actual["schemas"]["Response"] = "changed"
    assert divergences(baseline, actual) == ["schemas/Response"]
