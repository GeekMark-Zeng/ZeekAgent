"""Independent acceptance belongs to every explicitly named workspace."""

import os

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import ROOT, install, objective, wait_plan
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)


@pytest.mark.parametrize("split", [True, False])
def test_a_local_test_obligation_stays_with_each_named_deliverable(tmp_path, split):
    names = ["StoneLedger", "StoneRoster"]
    work = [f"Implement the README in {name}." for name in names]
    check = "Run regression tests and verify each workspace separately."
    text = "\n".join([*work, check])
    edges = [(0, 2), (1, 3), (0, 4), (2, 4), (1, 5), (3, 5)] if split else []
    plan = {
        "summary": "Implement and verify",
        "proposals": [
            {"outcome": f"{verb} {name}", "workspace_reference": name}
            for verb in (["Implement", "Test", "Review"] if split else ["Implement"])
            for name in names
        ],
        "dependencies": [
            {"upstream_index": a, "downstream_index": b, "required_result": "Completed phase"}
            for a, b in edges
        ],
        "source_assignments": [
            {"quote": part, "owner_index": i, "participant_indices": [i]}
            for i, part in enumerate(work)
        ],
    }
    with (
        local_model(route(lambda _: response(tool="CurrentPlan", **plan))) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = install(client, url)
        for name in names:
            project = tmp_path / name
            project.mkdir()
            post(client, "/workspaces", {"root_path": str(project)})
        path = objective(client, epoch, text)
        detail = wait_plan(client, path)
        assert detail["planning"]["status"] == "proposed", detail["planning"].get("reason")
        assert detail["work_item_count"] == 2
        committed = detail["planning"]["plan"]
        assert not committed["dependencies"]
        for index, proposal in enumerate(committed["proposals"]):
            original = work[names.index(proposal["workspace_reference"])]
            claims = [row for row in committed["source_assignments"] if row["owner_index"] == index]
            assert sorted(row["quote"] for row in claims) == sorted([original, check])
            assert all(row["participant_indices"] == [index] for row in claims)
        rows = resource(client, path + "/requirements")["items"]
        assert len(rows) == 3 and {row["state"] for row in rows} == {"awaiting_evidence"}
        shared = next(row for row in rows if row["text"] == check)
        assert {item["workspace_name"] for item in shared["participants"]} == set(names)
        assert len(resource(client, ROOT + "/tasks?objective_id=" + detail["id"])["items"]) == 2
        assert len(calls) == 1
        assert not resource(client, "/sessions")["items"]
