"""Native file reviews preserve the exact proposal and gate the actual effect."""

import json
from contextlib import asynccontextmanager

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_working_copies import create_session
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@asynccontextmanager
async def reviewed_service(tmp_path, proposals=None):
    proposals = proposals or [("write_file", {"path": "new.txt", "content": "reviewed content"})]
    external = tmp_path / "external"
    external.mkdir()
    proposals = [
        (name, {**arguments, "path": str(external / arguments["path"])})
        for name, arguments in proposals
    ]
    data = tmp_path / "core"
    data.mkdir()
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    document = {
        "settings": {
            "default_model_ref": "test/test-model",
        },
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    config = data / "config.yaml"
    config.write_text(json.dumps(document))
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        content = tool_stream(proposals) if len(requests) == 1 else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    root = tmp_path / "project"
    root.mkdir()
    app = create_app(
        AppSettings(data_dir=data, pipeline={"verification": {"enabled": False}}),
        model_transport=httpx2.MockTransport(respond),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            response, _ = await create_session(client, root)
            session = response.json()
            current = await client.get(f"/api/v1/sessions/{session['id']}")
            changed = await client.patch(
                f"/api/v1/sessions/{session['id']}",
                json={"permission_level": "workspace_full"},
                headers={"If-Match": current.headers["ETag"]},
            )
            assert changed.status_code == 200
            accepted = (await create_turn(client, session["id"], "write")).json()
            run = await wait_status(
                client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"}
            )
            assert run["status"] == "waiting_approval", run
            approvals = (await client.get(f"/api/v1/approvals?run_id={run['id']}")).json()["items"]
            assert len(approvals) == len(proposals)
            approval = next(
                value
                for value in approvals
                if value["normalized_action"]["arguments"]["path"] == proposals[0][1]["path"]
            )
            target = external / "new.txt"
            assert not target.exists()
            assert approval["normalized_action"]["arguments"]["content"] == "reviewed content"
            yield app, client, run, approval, target, requests, config, document


@pytest.fixture
async def reviewed(tmp_path):
    async with reviewed_service(tmp_path) as value:
        yield value


async def decide(client, approval, decision):
    return await client.post(
        f"/api/v1/approvals/{approval['id']}/decisions",
        headers={"If-Match": f'"{approval["version"]}"', "Idempotency-Key": "decision"},
        json={
            "expected_version": approval["request_version"],
            "action_digest": approval["action_digest"],
            "decision": decision,
            "grant_scope": "none",
        },
    )


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_review_resumes_once_and_only_approval_writes(reviewed, decision):
    app, client, run, approval, target, requests, *_ = reviewed
    operation = await app.state.operations.get(approval["operation_id"])
    assert operation.status == "not_started"
    response = await decide(client, approval, decision)
    assert response.status_code == 200, response.text
    assert response.json()["resume_queued"] is True
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert final["generation"] == run["generation"]
    assert (await decide(client, approval, decision)).json() == response.json()
    assert len(requests) == 2
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    operation = await app.state.operations.get(approval["operation_id"])
    if decision == "approve":
        assert target.read_text() == "reviewed content"
        assert operation.status == "succeeded"
        assert json.loads(tool["content"])["operation_id"] == operation.id
    else:
        assert not target.exists()
        assert operation.status == "not_started"
        assert tool["content"] == "The user did not approve this operation."
    assert final["pending_approval_ids"] == []


@pytest.mark.parametrize("change", ["target", "permission"])
async def test_approval_cannot_override_changed_target_or_live_hard_limit(reviewed, change):
    _, client, run, approval, target, requests, config, document = reviewed
    if change == "target":
        target.write_text("user content")
    else:
        session_path = f"/api/v1/sessions/{run['session_id']}"
        current = await client.get(session_path)
        changed = await client.patch(
            session_path,
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": current.headers["ETag"]},
        )
        assert changed.status_code == 200
    response = await decide(client, approval, "approve")
    assert response.status_code == 200, response.text
    assert response.json()["resume_queued"] is True
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert len(requests) == 2
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    if change == "target":
        assert "without expected_digest only creates new files" in tool["content"]
        assert target.read_text() == "user content"
    else:
        assert "workspace bound" in tool["content"]
        assert not target.exists()


async def test_rejected_proposal_stays_rejected_after_automatic_scope_expands(reviewed):
    _, client, run, approval, target, requests, config, document = reviewed
    session_path = f"/api/v1/sessions/{run['session_id']}"
    current = await client.get(session_path)
    changed = await client.patch(
        session_path,
        json={"permission_level": "full"},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert changed.status_code == 200
    response = await decide(client, approval, "reject")
    assert response.status_code == 200, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded"
    assert not target.exists()
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert tool["content"] == "The user did not approve this operation."
