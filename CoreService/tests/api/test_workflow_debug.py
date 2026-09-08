"""The HTTP debugger advances retained native checkpoints without running extra nodes."""

import asyncio
from copy import deepcopy

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.api.test_workflows import create
from tests.persistence.test_workflow_versions import approval_document as approval_document


async def test_debug_entry_pause_and_superstep_resume_reach_persistent_question(
    workflow_api, approval_document
):
    _, client = workflow_api
    _, _, accepted = await start(client, approval_document, debug=True)
    run = await wait_status(client, accepted["run_id"], {"paused", "failed", "recovery_required"})
    assert run["status"] == "paused", run
    before = await client.get(f"/api/v1/runs/{run['id']}/debug/state")
    assert before.status_code == 200, before.text
    assert_design_schema("DebugState", before.json())
    assert before.json()["next_nodes"] == [approval_document["entry"]]
    assert before.json()["values"]["input"] == {"topic": "topic"}
    assert "config_digest" not in before.json()["values"]
    invocations = (await client.get(f"/api/v1/runs/{run['id']}/invocations")).json()["items"]
    assert invocations[0]["debug_capabilities"] == ["events", "state", "node_breakpoints"]
    body = {
        "expected_version": run["version"],
        "expected_generation": run["generation"],
        "checkpoint_ref": run["checkpoint_ref"],
    }
    headers = {"If-Match": f'"{run["version"]}"', "Idempotency-Key": "step"}
    stepped = await client.post(f"/api/v1/runs/{run['id']}/debug/step", headers=headers, json=body)
    assert stepped.status_code == 202, stepped.text
    repeated = await client.post(f"/api/v1/runs/{run['id']}/debug/step", headers=headers, json=body)
    assert repeated.json() == stepped.json()
    current = await wait_status(client, run["id"], {"waiting_input", "failed", "recovery_required"})
    assert current["status"] == "waiting_input", current
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1


async def test_breakpoints_use_independent_cas_and_validate_declared_nodes(
    workflow_api, approval_document
):
    _, client = workflow_api
    _, _, accepted = await start(client, approval_document, debug=True)
    run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
    assert run["status"] == "paused", run
    path = f"/api/v1/runs/{run['id']}/debug/breakpoints"
    initial = await client.get(path)
    assert initial.status_code == 200, initial.text
    assert_design_schema("BreakpointSet", initial.json())
    assert initial.json()["breakpoints"] == [
        {"graph_path": [], "node_id": approval_document["entry"], "when": "before"}
    ]
    headers = {"If-Match": initial.headers["ETag"], "Idempotency-Key": "remove"}
    changed = await client.put(path, headers=headers, json={"breakpoints": []})
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"version": 2, "breakpoints": []}
    assert (
        await client.put(path, headers=headers, json={"breakpoints": []})
    ).json() == changed.json()
    stale = await client.put(
        path, headers={**headers, "Idempotency-Key": "stale"}, json={"breakpoints": []}
    )
    assert stale.status_code == 412, stale.text
    bad = await client.put(
        path,
        headers={"If-Match": changed.headers["ETag"], "Idempotency-Key": "bad"},
        json={
            "breakpoints": [{"graph_path": ["undeclared"], "node_id": "missing", "when": "after"}]
        },
    )
    assert bad.status_code == 422, bad.text
    assert (await client.get(path)).json() == changed.json()


async def advance(client, run, *, step=False):
    body = {
        "expected_version": run["version"],
        "expected_generation": run["generation"],
        "checkpoint_ref": run["checkpoint_ref"],
    }
    if not step:
        body["action"] = "continue"
    response = await client.post(
        f"/api/v1/runs/{run['id']}/" + ("debug/step" if step else "resume"),
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": f"advance-{run['version']}"},
        json=body,
    )
    assert response.status_code == 202, response.text
    async with asyncio.timeout(8):
        while True:
            current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
            if (
                current["status"]
                in {
                    "failed",
                    "recovery_required",
                    "succeeded",
                    "waiting_input",
                    "paused",
                }
                and current["version"] > response.json()["version"] + 1
            ):
                return current
            await asyncio.sleep(0.02)


async def test_one_superstep_persists_node_receipt_without_executing_completion(
    workflow_api, approval_document
):
    _, client = workflow_api
    approval_document["nodes"] = {
        "route": {
            "type": "branch",
            "input_schema": {"$ref": "#/$defs/Topic"},
            "bindings": {"topic": {"from": "/input/topic"}},
            "rules": [{"when": {"==": [1, 2]}, "to": "END"}],
            "default_to": "END",
        }
    }
    approval_document["entry"] = "route"
    approval_document["edges"] = []
    approval_document["output_schema"] = {
        "type": "object",
        "properties": {"matched": {"type": "boolean"}},
        "required": ["matched"],
    }
    approval_document["output_bindings"] = {"matched": {"from": "/nodes/route/output/matched"}}
    _, _, accepted = await start(client, approval_document, debug=True)
    run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
    assert run["status"] == "paused", run
    before = (await client.get(f"/api/v1/runs/{run['id']}/debug/state")).json()
    current = await advance(client, run, step=True)
    assert current["status"] == "paused", current
    after = (await client.get(f"/api/v1/runs/{run['id']}/debug/state")).json()
    assert after["superstep"] == before["superstep"] + 1
    assert after["next_nodes"] == ["route"]
    assert after["values"]["nodes"] == {}
    completed = await advance(client, current)
    assert completed["status"] == "succeeded", completed
    final = (await client.get(f"/api/v1/runs/{run['id']}/debug/state")).json()
    assert final["values"]["nodes"]["route"]["output"] == {"matched": False, "route": "END"}


async def test_declared_child_breakpoint_exposes_child_state_without_running_approval(
    workflow_api, approval_document
):
    app, client = workflow_api
    child = await create(client, approval_document, key="child-workflow", enabled=True)
    assert child.status_code == 201, child.text
    child = child.json()
    version = (
        await client.get(f"/api/v1/workflows/{child['id']}/versions/{child['current_version_id']}")
    ).json()
    parent = deepcopy(approval_document)
    parent["id"] = "debug-parent"
    parent["nodes"]["approve"] = {
        "type": "subgraph",
        "workflow_ref": child["id"],
        "workflow_digest": version["compiled_graph_digest"],
        "input_schema": {"$ref": "#/$defs/Topic"},
        "output_schema": {"$ref": "#/$defs/Draft"},
        "bindings": {"topic": {"from": "/input/topic"}},
    }
    _, _, accepted = await start(client, parent, debug=True)
    run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
    assert run["status"] == "paused", run
    path = f"/api/v1/runs/{run['id']}/debug/breakpoints"
    points = await client.get(path)
    response = await client.put(
        path,
        headers={"If-Match": points.headers["ETag"], "Idempotency-Key": "child-point"},
        json={"breakpoints": [{"graph_path": ["approve"], "node_id": "approve", "when": "before"}]},
    )
    assert response.status_code == 200, response.text
    current = await advance(client, run)
    assert current["status"] == "paused", current
    state = await client.get(
        f"/api/v1/runs/{run['id']}/debug/state", params={"graph_path": "approve"}
    )
    assert state.status_code == 200, state.text
    assert state.json()["next_nodes"] == ["approve"]
    assert state.json()["values"]["input"] == {"topic": "topic"}
    assert state.json()["checkpoint_ref"]["checkpoint_ns"]
    assert (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"] == []
    from tests.api.test_workflow_events import events

    progress = await events(app, run["id"])
    assert [(item.payload["graph_path"], item.payload["status"]) for item in progress] == [
        ([], "started"),
        ([], "waiting"),
    ]
    waiting = await advance(client, current)
    assert waiting["status"] == "waiting_input", waiting
    nested = [
        item for item in await events(app, run["id"]) if item.payload["graph_path"] == ["approve"]
    ]
    assert [(item.payload["stage"], item.payload["status"]) for item in nested] == [
        ("execute", "started"),
        ("execute", "waiting"),
    ]
    assert {item.payload["workflow_version_id"] for item in nested} == {child["current_version_id"]}
