"""Conversation conversion freezes its evidence and returns a reviewed draft through a real job."""

import asyncio
import json

import httpx
import httpx2
import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_workflow_conversion import document as document
from tests.integrations.test_models import binding, chat_stream
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.domain.workflows import WorkflowConversion
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.event_log import EventScope


@pytest.fixture
async def drafting(tmp_path, approval_document):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        65536 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "pipeline": {"intent": "off", "verification": {"enabled": False}},
                },
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        ),
        encoding="utf-8",
    )
    controls = {
        "release": asyncio.Event(),
        "entered": asyncio.Event(),
        "yaml": yaml.safe_dump(approval_document),
        "calls": [],
    }
    controls["release"].set()

    async def respond(request):
        payload = json.loads(request.content)
        prompt = payload["messages"][-1]["content"]
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            content = json_stream(decision("question"))
        elif isinstance(prompt, str) and "Frozen conversation data:\n" in prompt:
            controls["calls"].append(payload)
            controls["entered"].set()
            await controls["release"].wait()
            content = json_stream({"yaml": controls["yaml"]})
        else:
            content = chat_stream()
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, content=content)

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        session = (
            await seed_session(
                client,
                headers={"Idempotency-Key": "session"},
                json={"workspace_id": None, "execution_mode": "trusted_local"},
            )
        ).json()
        accepted = await create_turn(
            client, session["id"], "source", "Draft a report and request approval."
        )
        run = await wait_status(client, accepted.json()["run_id"], {"succeeded", "failed"})
        assert run["status"] == "succeeded", run
        try:
            yield app, client, session, controls
        finally:
            controls["release"].set()


async def wait_job(client, identifier):
    async with asyncio.timeout(12):
        while True:
            result = await client.get(f"/api/v1/jobs/{identifier}")
            assert result.status_code == 200, result.text
            if result.json()["status"] in {"succeeded", "failed", "recovery_required"}:
                return result.json()
            await asyncio.sleep(0.02)


async def test_conversation_conversion_freezes_boundary_and_never_publishes_workflow(drafting):
    app, client, session, controls = drafting
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    controls["release"].clear()
    request = {
        "source": "conversation",
        "target": "graph",
        "session_id": session["id"],
        "through_message_id": history[0]["id"],
    }
    response = await client.post(
        "/api/v1/workflow-conversions", headers={"Idempotency-Key": "draft"}, json=request
    )
    assert response.status_code == 202, response.text
    assert_design_schema("JobAccepted", response.json())
    await asyncio.wait_for(controls["entered"].wait(), 8)
    await create_turn(client, session["id"], "later", "UNRELATED LATER MESSAGE")
    repeated = await client.post(
        "/api/v1/workflow-conversions", headers={"Idempotency-Key": "draft"}, json=request
    )
    assert repeated.json() == response.json()
    controls["release"].set()
    job = await wait_job(client, response.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert_design_schema("Job", job)
    assert job["result"]["draft"]["requires_confirmation"] is True
    assert job["result"]["draft"]["document"]["id"] == "approval"
    assert len(controls["calls"]) == 1
    prompt = controls["calls"][0]["messages"][-1]["content"]
    captured = json.loads(prompt.partition("Frozen conversation data:\n")[2])
    assert [item["id"] for item in captured] == [history[0]["id"]]
    assert "UNRELATED LATER MESSAGE" not in prompt
    assert (await client.get("/api/v1/workflows")).json()["items"] == []
    assert not controls["calls"][0].get("tools")
    scope = EventScope(session_id=session["id"])
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    batch = await app.state.events.read(scope, cursor)
    assert any(event.type == "job.status" and event.job_id == job["id"] for event in batch.events)


async def test_inferred_code_node_is_rejected_and_creates_no_workflow(drafting):
    _, client, session, controls = drafting
    value = yaml.safe_load(controls["yaml"])
    value["nodes"]["approve"] = {
        "type": "code",
        "language": "python",
        "code": "raise RuntimeError('must not execute')",
    }
    controls["yaml"] = yaml.safe_dump(value)
    response = await client.post(
        "/api/v1/workflow-conversions",
        headers={"Idempotency-Key": "code"},
        json={"source": "conversation", "target": "yaml", "session_id": session["id"]},
    )
    assert response.status_code == 202, response.text
    job = await wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["diagnostics"][0]["code"] == "node_type_not_supported"
    assert (await client.get("/api/v1/workflows")).json()["items"] == []


async def test_missing_conversation_boundary_does_not_enqueue_or_call_model(drafting):
    _, client, session, controls = drafting
    response = await client.post(
        "/api/v1/workflow-conversions",
        headers={"Idempotency-Key": "missing-boundary"},
        json={
            "source": "conversation",
            "target": "yaml",
            "session_id": session["id"],
            "through_message_id": "missing",
        },
    )
    assert response.status_code == 404, response.text
    assert controls["calls"] == []


async def test_prepared_workflow_draft_survives_job_reclaim_without_another_model_call(drafting):
    app, _, session, controls = drafting
    await app.state.job_dispatcher.stop()
    accepted = await app.state.workflow_drafting.accept(
        WorkflowConversion(source="conversation", target="yaml", session_id=session["id"]),
        "prepared",
    )
    lease = await app.state.jobs.claim_next({"workflow_conversion"})
    assert lease.job.id == accepted.body["job_id"]
    result = await app.state.workflow_drafting.execute(lease)
    assert result.draft.requires_confirmation
    await app.state.jobs.finish(lease, "queued")
    reclaimed = await app.state.jobs.claim_next({"workflow_conversion"})
    assert reclaimed.job.id == lease.job.id
    controls["yaml"] = "This must never be requested"
    restored = await app.state.workflow_drafting.execute(reclaimed)
    assert restored == result
    assert len(controls["calls"]) == 1
    await app.state.jobs.finish(reclaimed, "succeeded", result=restored)
