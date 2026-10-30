"""Focused repair preserves unaffected observations without weakening verdict or receipt gates."""

import pytest
from pydantic import ValidationError

from tests.runtime.test_verification_delta import trees
from tests.runtime.test_verification_graph import report
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.verification_items import unchanged_acceptance_items


def outcome():
    return {
        **report(dependencies=["core.js", "view.js"]),
        "process_ids": ["receipt"],
        "acceptance_items": [
            {
                "requirement": "Rules",
                "status": "passed",
                "evidence": "Boundary assertions passed.",
                "dependency_paths": ["core.js"],
                "process_ids": ["receipt"],
            },
            {
                "requirement": "Layout",
                "status": "passed",
                "evidence": "The viewport has no overflow.",
                "dependency_paths": ["view.js"],
                "process_ids": [],
            },
        ],
    }


@pytest.mark.parametrize("change", ["dependency", "policy", "unscoped", "missing"])
def test_only_exact_unchanged_scoped_items_are_offered_again(tmp_path, change):
    _, before, after = trees(
        tmp_path, {"core.js": b"rules", "view.js": b"old"}, {"core.js": b"rules", "view.js": b"new"}
    )
    value = outcome()
    if change == "unscoped":
        value["acceptance_items"][0]["dependency_paths"] = []
    if change == "missing":
        value = None
    items = unchanged_acceptance_items(value, before, after, compatible=change != "policy")
    assert [item["requirement"] for item in items] == (["Rules"] if change == "dependency" else [])


@pytest.mark.parametrize(
    "patch",
    [{"status": "blocked"}, {"process_ids": ["foreign"]}, {"dependency_paths": ["other.js"]}],
)
def test_per_item_evidence_cannot_contradict_the_validated_report(patch):
    value = outcome()
    value["acceptance_items"][0].update(patch)
    with pytest.raises(ValidationError):
        VerificationReport.model_validate(value)


@pytest.mark.parametrize("change", ["external", "member", "empty_directory"])
def test_directory_scoped_items_reuse_only_an_unchanged_complete_tree(tmp_path, change):
    _, before, after = trees(
        tmp_path,
        {"owned/core.js": b"stable"},
        {
            "owned/core.js": b"stable",
            "owned/new.js" if change == "member" else "other.js": b"new",
        },
    )
    if change == "empty_directory":
        after = after.model_copy(update={"directories": ("owned", "owned/empty")})
    value = {
        **report(dependencies=["owned"]),
        "acceptance_items": [
            {
                "requirement": "Rules",
                "status": "passed",
                "evidence": "Inspected the complete source tree.",
                "dependency_paths": ["owned"],
                "process_ids": [],
            }
        ],
    }
    items = unchanged_acceptance_items(value, before, after, compatible=True)
    assert [item["requirement"] for item in items] == (["Rules"] if change == "external" else [])
