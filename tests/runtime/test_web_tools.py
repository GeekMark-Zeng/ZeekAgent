"""Native network reviews and search publish complete, immutable tool artifacts."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.integration.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_native_approvals import decide
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def web_service(tmp_path):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    # These cases exercise approvals and artifact ownership, not input-capacity thresholds.
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    document = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(document))
    models, requests = [], []
    call = {"name": "web_fetch", "arguments": {"url": "https://example.com/page"}}
    responses = [
        httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            content=b"<h1>Full page</h1><p>" + b"A" * 3000 + b"</p>",
        )
    ]

    def model(request):
        payload = json.loads(request.content)
        if (
            payload.get("response_format", {}).get("json_schema", {}).get("name")
            == "ConversationSummary"
        ):
            from tests.runtime.test_intent_pipeline import json_stream

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(
                    {
                        "narrative": "The approved page read completed "
                        "and its immutable artifact remains available.",
                        "facts": [],
                        "constraints": ["Preserve network grants and artifact session boundaries."],
                        "open_tasks": [],
                    }
                ).encode(),
            )
        models.append(payload)
        forced = call.pop("force", False)
        result = (
            tool_stream([(call["name"], call["arguments"])])
            if forced or not any(item["role"] == "tool" for item in payload["messages"])
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )

    def web(request):
        requests.append(request)
        return responses.pop(0)

    app = create_app(
        AppSettings(data_dir=tmp_path),
        model_transport=httpx2.MockTransport(model),
        web_transport=httpx.MockTransport(web),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    json={
                        "workspace_id": None,
                        "execution_mode": "trusted_local",
                    },
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            yield app, client, session["id"], models, requests, call, responses, path, document


async def fetch_review(service):
    _, client, session, *_ = service
    accepted = (await create_turn(client, session, "Read the page")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approvals = (await client.get(f"/api/v1/approvals?run_id={run['id']}")).json()["items"]
    return run, approvals[0]


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_agent_without_workspace_fetches_only_after_native_review(web_service, decision):
    app, client, _, models, requests, *_ = web_service
    run, approval = await fetch_review(web_service)
    assert not requests
    assert approval["normalized_action"]["url"] == "https://example.com/page"
    response = await decide(client, approval, decision)
    assert response.status_code == 200, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    tool = next(item for item in models[-1]["messages"] if item["role"] == "tool")
    if decision == "reject":
        assert not requests
        assert tool["content"] == "The user did not approve this operation."
        return
    assert len(requests) == 1
    receipt = json.loads(tool["content"])
    assert len(receipt["text"]) == 2000 and receipt["truncated"] is True
    artifact = await app.state.artifacts.get(receipt["artifact_id"])
    downloaded = await client.get(artifact.content_url)
    assert downloaded.status_code == 200
    assert downloaded.text == "Full page\n\n" + "A" * 3000
    operation = await app.state.operations.get(approval["operation_id"])
    assert operation.status == "succeeded"
    assert operation.result == receipt
    artifacts = (await client.get(f"/api/v1/runs/{run['id']}/artifacts")).json()["items"]
    assert artifact.id in {item["id"] for item in artifacts}


async def test_redirect_target_requires_separate_review_without_refetching_first_hop(web_service):
    _, client, _, models, requests, _, responses, *_ = web_service
    responses.insert(0, httpx.Response(302, headers={"Location": "https://other.example/page"}))
    run, approval = await fetch_review(web_service)
    assert (await decide(client, approval, "approve")).status_code == 200
    for _ in range(100):
        await asyncio.sleep(0.05)
        approvals = (await client.get(f"/api/v1/approvals?run_id={run['id']}")).json()["items"]
        pending = [item for item in approvals if item["status"] == "pending"]
        if pending:
            break
    assert len(requests) == 1
    assert len(pending) == 1
    assert pending[0]["normalized_action"]["url"] == "https://other.example/page"
    assert (await decide(client, pending[0], "approve")).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert [str(item.url) for item in requests] == [
        "https://example.com/page",
        "https://other.example/page",
    ]
    assert len(models) == 2


async def test_live_tool_disable_blocks_previously_approved_fetch(web_service):
    _, client, _, models, requests, _, _, path, document = web_service
    agent_path = path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[web_fetch, ask_user]\n")
    run, approval = await fetch_review(web_service)
    agent_path.write_text(declaration + "[ask_user]\n")
    assert (await decide(client, approval, "approve")).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert not requests
    tool = next(item for item in models[-1]["messages"] if item["role"] == "tool")
    assert "does not allow" in tool["content"]


@pytest.mark.parametrize("provider", ["tavily", "brave"])
async def test_personal_search_configuration_authorizes_target_and_preserves_usage(
    web_service, monkeypatch, provider
):
    _, client, session, models, requests, call, responses, path, document = web_service
    monkeypatch.setenv("ZEEK_SEARCH_TEST_KEY", "search-secret")
    credential = await client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "search-key"},
        json={
            "source": "env",
            "kind": "search_api_key",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_SEARCH_TEST_KEY",
        },
    )
    assert credential.status_code == 201
    document["settings"]["search"] = {
        "provider": provider,
        "credential_ref": credential.json()["id"],
    }
    path.write_text(json.dumps(document))
    call.update(name="web_search", arguments={"query": "native graphs", "max_results": 2})
    item = {"url": "https://example.com/result", "title": "Result", "content": "Answer"}
    raw = (
        {"query": "native graphs", "results": [item], "usage": {"credits": 1}}
        if provider == "tavily"
        else {"web": {"results": [{**item, "description": "Answer"}]}}
    )
    responses[:] = [httpx.Response(200, json=raw)]
    run = (await create_turn(client, session, "search")).json()
    final = await wait_status(client, run["run_id"], {"succeeded", "failed", "waiting_approval"})
    assert final["status"] == "succeeded", final
    assert len(requests) == 1
    receipt = json.loads(
        next(item for item in models[-1]["messages"] if item["role"] == "tool")["content"]
    )
    assert receipt["results"] == [item]
    assert receipt["usage"]["credits"] == (1 if provider == "tavily" else None)
    assert receipt["usage"]["cost_amount"] is None
    assert "search-secret" not in json.dumps(receipt)
    full = await client.get(f"/api/v1/artifacts/{receipt['artifact_id']}/content")
    assert full.json()["results"][0]["content"] == "Answer"
    assert (await client.get(f"/api/v1/approvals?run_id={run['run_id']}")).json()["items"] == []


async def test_missing_search_key_is_visible_without_remote_request(web_service):
    _, client, session, models, requests, call, *_ = web_service
    call.update(name="web_search", arguments={"query": "test"})
    run = (await create_turn(client, session, "search")).json()
    final = await wait_status(client, run["run_id"], {"succeeded", "failed", "waiting_approval"})
    assert final["status"] == "succeeded", final
    assert not requests
    result = next(item for item in models[-1]["messages"] if item["role"] == "tool")
    assert "search_api_key" in result["content"]


async def test_private_network_request_cannot_offer_reusable_grants(web_service):
    _, _, _, _, requests, call, *_ = web_service
    call["arguments"] = {"url": "http://127.0.0.1:8123/status", "allow_private": True}
    _, approval = await fetch_review(web_service)
    assert approval["high_risk"] is True
    assert approval["allowed_grant_scopes"] == ["none"]
    assert not requests


async def test_read_artifact_pages_complete_text_and_rejects_other_session(web_service):
    app, client, session, models, _, call, *_ = web_service
    run, approval = await fetch_review(web_service)
    assert (await decide(client, approval, "approve")).status_code == 200
    assert (await wait_status(client, run["id"], {"succeeded", "failed"}))["status"] == "succeeded"
    receipt = json.loads(
        next(item for item in models[-1]["messages"] if item["role"] == "tool")["content"]
    )
    call.update(
        name="read_artifact",
        arguments={"artifact_id": receipt["artifact_id"], "offset": 2000, "max_chars": 1000},
        force=True,
    )
    second = (await create_turn(client, session, "read-rest")).json()
    assert (await wait_status(client, second["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    result = json.loads(
        [item for item in models[-1]["messages"] if item["role"] == "tool"][-1]["content"]
    )
    assert result["text"] == "A" * 1000
    assert result["next_offset"] == 3000
    assert result["total_chars"] == 3011
    with pytest.raises(ServiceError) as caught:
        await read_artifact(app.state.artifacts, "another-session", call["arguments"])
    assert caught.value.status_code == 403


async def test_remembered_exact_target_is_reused_until_revoked(web_service):
    _, client, session, _, requests, call, responses, *_ = web_service
    run, approval = await fetch_review(web_service)
    decision = await client.post(
        f"/api/v1/approvals/{approval['id']}/decisions",
        headers={"If-Match": f'"{approval["version"]}"', "Idempotency-Key": "remember"},
        json={
            "expected_version": approval["request_version"],
            "action_digest": approval["action_digest"],
            "decision": "approve",
            "grant_scope": "session",
        },
    )
    assert decision.status_code == 200, decision.text
    assert (await wait_status(client, run["id"], {"succeeded", "failed"}))["status"] == "succeeded"
    responses.append(httpx.Response(200, text="New contents"))
    call["force"] = True
    second = (await create_turn(client, session, "fetch-again")).json()
    final = await wait_status(client, second["run_id"], {"succeeded", "failed", "waiting_approval"})
    assert final["status"] == "succeeded", final
    assert len(requests) == 2
    grants = (await client.get("/api/v1/grants")).json()["items"]
    assert len(grants) == 1
    grant = grants[0]
    revoked = await client.delete(
        f"/api/v1/grants/{grant['id']}", headers={"If-Match": f'"{grant["version"]}"'}
    )
    assert revoked.status_code == 204, revoked.text
    call["force"] = True
    third = (await create_turn(client, session, "fetch-after-revoke")).json()
    final = await wait_status(client, third["run_id"], {"succeeded", "failed", "waiting_approval"})
    assert final["status"] == "waiting_approval", final
    assert len(requests) == 2
