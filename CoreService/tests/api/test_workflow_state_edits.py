"""State editing branches native checkpoints and recovers an interrupted business commit."""

import asyncio
from copy import deepcopy

import httpx
import pytest
from langgraph.graph.state import CompiledStateGraph

from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_debug import advance
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


def with_state(document):
    document["state_schema"] = {
        "type": "object",
        "properties": {"note": {"type": "string"}, "api_key": {"type": "string"}},
        "required": ["note"],
        "additionalProperties": False,
    }
    document["initial_state"] = {"note": "Before", "api_key": "private-value"}
    return document


def edit_request(run, **changes):
    return {
        "expected_version": run["version"],
        "expected_generation": run["generation"],
        "checkpoint_ref": run["checkpoint_ref"],
        "mode": "update",
        "values": {"note": "After"},
        **changes,
    }


async def edit(client, run, key="edit", **changes):
    return await client.post(
        f"/api/v1/runs/{run['id']}/debug/updates",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": key},
        json=edit_request(run, **changes),
    )


async def test_state_edit_validates_fields_preserves_old_checkpoint_and_redacts_keys(
    workflow_api, approval_document
):
    _, client = workflow_api
    _, _, accepted = await start(client, with_state(approval_document), debug=True)
    run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
    assert run["status"] == "paused", run
    bad = await edit(client, run, key="bad-type", values={"note": 12})
    assert bad.status_code == 422, bad.text
    unknown = await edit(client, run, key="internal", values={"generation": 123})
    assert unknown.status_code == 422, unknown.text
    changed = await edit(client, run)
    assert changed.status_code == 200, changed.text
    assert changed.json()["values"]["state"] == {"note": "After", "api_key": "[redacted]"}
    assert changed.json()["checkpoint_ref"] != run["checkpoint_ref"]
    assert (await edit(client, run)).json() == changed.json()
    old = await client.get(
        f"/api/v1/runs/{run['id']}/debug/state",
        params={"checkpoint_id": run["checkpoint_ref"]["checkpoint_id"]},
    )
    assert old.status_code == 200, old.text
    assert old.json()["values"]["state"]["note"] == "Before"
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert current["status"] == "paused"
    assert current["checkpoint_ref"] == changed.json()["checkpoint_ref"]


async def test_prepared_edit_recovers_after_native_checkpoint_before_business_finalize(
    tmp_path, approval_document, monkeypatch
):
    app = create_app(AppSettings(data_dir=tmp_path))
    original = CompiledStateGraph.aupdate_state
    calls = []

    async def interrupted(self, *args, **kwargs):
        result = await original(self, *args, **kwargs)
        calls.append(result)
        raise RuntimeError("Simulated exit after the native checkpoint commit")

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        _, _, accepted = await start(client, with_state(approval_document), debug=True)
        run = await wait_status(client, accepted["run_id"], {"paused", "failed"})
        assert run["status"] == "paused", run
        monkeypatch.setattr(CompiledStateGraph, "aupdate_state", interrupted)
        with pytest.raises(RuntimeError, match="Simulated exit"):
            await edit(client, run)
        pending = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        assert pending["status"] == "recovery_required"
        blocked = await client.post(
            f"/api/v1/runs/{run['id']}/resume",
            headers={"If-Match": f'"{pending["version"]}"', "Idempotency-Key": "blocked-resume"},
            json={
                "expected_version": pending["version"],
                "expected_generation": pending["generation"],
                "checkpoint_ref": pending["checkpoint_ref"],
                "action": "continue",
            },
        )
        assert blocked.status_code == 409, blocked.text
    restarted = create_app(AppSettings(data_dir=tmp_path))
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        assert current["status"] == "paused", current
        repeated = await edit(client, run)
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["values"]["state"]["note"] == "After"
        assert len(calls) == 1


async def test_failed_node_replacement_resumes_completion_and_supersedes_old_question(
    workflow_api, approval_document
):
    _, client = workflow_api
    approval_document["$defs"]["Topic"]["properties"]["detail"] = {"type": "string"}
    approval_document["nodes"]["approve"]["input_schema"] = {
        "type": "object",
        "properties": {"detail": {"type": "string"}},
        "required": ["detail"],
    }
    approval_document["nodes"]["approve"]["bindings"] = {"detail": {"from": "/input/detail"}}
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    bad = await edit(
        client,
        run,
        key="bad-replacement",
        mode="skip",
        node_id="approve",
        replacement_output={"approved": True, "text": 7},
    )
    assert bad.status_code == 422, bad.text
    response = await edit(
        client,
        run,
        mode="skip",
        node_id="approve",
        replacement_output={"approved": True, "text": "Replacement"},
    )
    assert response.status_code == 200, response.text
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["status"] == "superseded"
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert current["status"] == "paused", current
    completed = await advance(client, current)
    assert completed["status"] == "succeeded", completed
    result = (await client.get(f"/api/v1/runs/{run['id']}/debug/state")).json()
    assert result["values"]["nodes"]["approve"]["output"]["text"] == "Replacement"


@pytest.mark.parametrize("field", ["values", "node_id"])
async def test_optional_debug_fields_reject_explicit_null(workflow_api, field):
    _, client = workflow_api
    response = await client.post(
        "/api/v1/runs/missing/debug/updates",
        headers={"If-Match": '"1"', "Idempotency-Key": "null"},
        json={
            "expected_version": 1,
            "expected_generation": 1,
            "checkpoint_ref": {
                "thread_id": "thread",
                "checkpoint_ns": "",
                "checkpoint_id": "checkpoint",
                "graph_version": "graph",
                "config_digest": "sha256:" + "a" * 64,
            },
            "mode": "update",
            "values": {},
            field: None,
        },
    )
    assert response.status_code == 422


async def test_parallel_questions_remain_answerable_when_debug_skip_is_rejected(
    workflow_api, approval_document
):
    _, client = workflow_api
    start_node = deepcopy(approval_document["nodes"]["approve"])
    failed = deepcopy(start_node)
    failed["input_schema"] = {
        "type": "object",
        "properties": {"detail": {"type": "string"}},
        "required": ["detail"],
    }
    failed["bindings"] = {"detail": {"from": "/input/detail"}}
    approval_document["$defs"]["Topic"]["properties"]["detail"] = {"type": "string"}
    approval_document["entry"] = "begin"
    approval_document["nodes"] = {"begin": start_node, "left": failed, "right": deepcopy(failed)}
    approval_document["edges"] = [{"from": "begin", "to": name} for name in ["left", "right"]] + [
        {"from": name, "to": "END"} for name in ["left", "right"]
    ]
    approval_document["output_bindings"] = {"text": {"from": "/nodes/left/output/text"}}
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    answer = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "begin-answer"},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question["id"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":true,"text":"Begin"}'}]
            },
        },
    )
    assert answer.status_code == 202, answer.text
    async with asyncio.timeout(8):
        while True:
            run = (await client.get(f"/api/v1/runs/{run['id']}")).json()
            questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
            pending = [item for item in questions if item["status"] == "pending"]
            if len(pending) == 2 and run["status"] == "waiting_input":
                break
            await asyncio.sleep(0.02)
    response = await edit(
        client,
        run,
        mode="skip",
        node_id="left",
        replacement_output={"approved": True, "text": "Left"},
    )
    assert response.status_code == 409, response.text
    unchanged = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert [item for item in unchanged if item["status"] == "pending"] == pending
