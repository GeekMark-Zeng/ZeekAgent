"""Conversation tools execute immutable workflows and resume native user decisions."""

import json
import re
from contextlib import asynccontextmanager

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_events import events
from tests.api.test_workflows import create
from tests.integrations.test_models import binding, chat_stream
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name
from tests.session_seeds import seed_session
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings


@asynccontextmanager
async def workflow_tool_service(tmp_path, approval_document, *, mode="deepbuild"):
    provider = binding("openai_chat").provider.model_dump(mode="json")
    # Include the complete coordinated tool catalog and receipts, not an artificial budget limit.
    provider["model_profiles"][0]["context_window_tokens"] = (
        32768 + provider["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": provider}},
            }
        ),
        encoding="utf-8",
    )
    requests, selected = [], {}

    async def respond(request):
        payload = json.loads(request.content)
        if schema_name(payload) == "IntentDecision":
            scope_reply = selected.get("scope_reply")
            value = await scope_reply(payload) if scope_reply else decision(intent="question")
            result = (
                json_stream(value)
                if payload.get("response_format")
                else tool_stream([("IntentDecision", value)])
            )
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
            )
        requests.append(payload)
        replies = [item for item in payload["messages"] if item["role"] == "tool"]
        if payload.get("response_format"):
            callback = selected.pop("node_callback", None)
            if callback is not None:
                await callback()
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(
                    {
                        "output": {
                            "text": "OBSOLETE NODE OUTPUT" if callback else "ACTUAL AGENT OUTPUT"
                        }
                    }
                ).encode(),
            )
        callback = selected.pop("root_callback", None)
        if callback is not None:
            await callback()
        result = (
            chat_stream()
            if replies
            else tool_stream(
                [
                    (
                        "run_workflow",
                        {
                            "workflow_id": selected["id"],
                            "input": {"topic": "WORKFLOW INPUT " + str(index)},
                        },
                    )
                    for index in range(2 if selected.get("parallel") else 1)
                ]
            )
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://127.0.0.1:8765",
        ) as client,
    ):
        created = await create(client, approval_document, enabled=True)
        assert created.status_code == 201, created.text
        selected.update(created.json())
        session = (
            await seed_session(
                client,
                headers={"Idempotency-Key": "workflow-tool-session"},
                json={"workspace_id": None, "execution_mode": "trusted_local", "mode": mode},
            )
        ).json()
        yield app, client, session, selected, requests


@pytest.fixture
async def workflow_tool_api(tmp_path, approval_document):
    async with workflow_tool_service(tmp_path, approval_document) as service:
        yield service


@pytest.mark.parametrize("scenario", ["ordinary", "guide", "version"])
async def test_main_agent_workflow_tool_waits_then_returns_actual_output_artifact(
    workflow_tool_api,
    scenario,
):
    app, client, session, workflow, requests = workflow_tool_api
    accepted = (await create_turn(client, session["id"], "run-workflow")).json()
    run = await wait_status(
        client, accepted["run_id"], {"waiting_input", "failed", "succeeded", "recovery_required"}
    )
    assert run["status"] == "waiting_input", run
    advertised = next(
        item["function"]
        for item in requests[0]["tools"]
        if item["function"]["name"] == "run_workflow"
    )
    assert workflow["name"] in advertised["description"]
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["reason"] == "workflow"
    progress = await events(app, run["id"])
    assert [(item.payload["node_id"], item.payload["status"]) for item in progress] == [
        ("approve", "started"),
        ("approve", "waiting"),
    ]
    if scenario == "guide":
        guided = await client.post(
            f"/api/v1/runs/{run['id']}/inputs",
            headers={"Idempotency-Key": "workflow-tool-guide", "If-Match": f'"{run["version"]}"'},
            json={
                "kind": "steer",
                "expected_generation": run["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "WORKFLOW GUIDANCE"}]},
            },
        )
        assert guided.status_code == 202, guided.text
        run = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    if scenario == "version":
        version = (
            await client.get(
                f"/api/v1/workflows/{workflow['id']}/versions/{workflow['current_version_id']}"
            )
        ).json()
        version["document"]["output_bindings"] = {"text": {"value": "NEW VERSION OUTPUT"}}
        changed = await client.post(
            f"/api/v1/workflows/{workflow['id']}/versions",
            headers={"Idempotency-Key": "new-version", "If-Match": f'"{workflow["version"]}"'},
            json={"source": {"format": "json", "document": version["document"]}},
        )
        assert changed.status_code == 201, changed.text
        assert changed.json()["id"] != workflow["current_version_id"]
    answer = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "workflow-tool-answer", "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": questions[0]["id"],
            "input": {
                "content_blocks": [
                    {"type": "text", "text": '{"approved":true,"text":"ACTUAL WORKFLOW OUTPUT"}'}
                ]
            },
        },
    )
    assert answer.status_code == 202, answer.text
    finished = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert finished["status"] == "succeeded", finished
    assert finished["generation"] == run["generation"]
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    child = next(item for item in snapshot["invocations"] if item["kind"] == "workflow")
    assert child["status"] == "succeeded" and child["parent_id"] is not None
    assert child["debug_capabilities"] == ["events"]
    assert len(child["artifact_ids"]) == 1
    output = await client.get(f"/api/v1/artifacts/{child['artifact_ids'][0]}/content")
    assert output.json() == {"text": "ACTUAL WORKFLOW OUTPUT"}
    assert len(requests) == 2
    assert "ACTUAL WORKFLOW OUTPUT" in str(requests[-1]["messages"])
    assert workflow["current_version_id"] in str(requests[-1]["messages"])
    if scenario == "guide":
        assert "WORKFLOW GUIDANCE" in str(requests[-1]["messages"])


@pytest.mark.parametrize("mode", ["ultrabuild", "deepbuild"])
async def test_coordinated_mode_executes_a_controlled_workflow(tmp_path, approval_document, mode):
    async with workflow_tool_service(tmp_path, approval_document, mode=mode) as service:
        await test_main_agent_workflow_tool_waits_then_returns_actual_output_artifact(
            service, "ordinary"
        )


async def test_workflow_examples_use_the_frozen_identity_and_exclude_invalid_catalog_samples(
    tmp_path, approval_document
):
    approval_document["input_schema"]["examples"] = [
        {"topic": ["private-invalid-example"]},
        {"topic": "An illustrative topic"},
    ]
    async with workflow_tool_service(tmp_path, approval_document) as service:
        _, client, session, workflow, requests = service
        accepted = (await create_turn(client, session["id"], "example-contract")).json()
        run = await wait_status(
            client, accepted["run_id"], {"waiting_input", "failed", "recovery_required"}
        )
        assert run["status"] == "waiting_input", run
        advertised = next(
            item["function"]
            for item in requests[0]["tools"]
            if item["function"]["name"] == "run_workflow"
        )
        description = advertised["description"]
        assert "private-invalid-example" not in description
        samples = [
            json.loads(value) for value in re.findall(r"```json\n(.*?)\n```", description, re.S)
        ]
        assert samples == [
            {"workflow_id": workflow["id"], "input": {"topic": "An illustrative topic"}}
        ]
