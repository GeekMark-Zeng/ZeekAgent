"""Native waiting tasks remain recoverable without relying on retained SSE history."""

import json
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import httpx2

from tests.api.contracts import assert_design_schema
from tests.api.test_events import request
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_working_copies import create_session
from tests.integration.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_native_approvals import decide
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.config import AppSettings
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app


@asynccontextmanager
async def running_service(data_dir, transport):
    app = create_app(
        AppSettings(data_dir=data_dir, pipeline={"verification": {"enabled": False}}),
        model_transport=transport,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            yield app, client


async def answer(client, run_id, question, key):
    current = (await client.get(f"/api/v1/runs/{run_id}")).json()
    response = await client.post(
        f"/api/v1/runs/{run_id}/inputs",
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": key},
        json={
            "kind": "answer",
            "question_id": question["id"],
            "expected_generation": current["generation"],
            "input": {"content_blocks": [{"type": "text", "text": key}]},
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


async def test_restarted_run_recovers_questions_and_approval_after_sse_expiry(tmp_path):
    data = tmp_path / "core"
    data.mkdir()
    target = tmp_path / "new.txt"
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (data / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                },
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    proposals = [
        ("ask_user", {"prompt": "Which database?"}),
        ("ask_user", {"prompt": "Which module?"}),
        ("write_file", {"path": str(target), "content": "reviewed content"}),
    ]
    calls = []

    def respond(message):
        payload = json.loads(message.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            from tests.runtime.test_intent_pipeline import decision, json_stream

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")),
            )
        calls.append(payload)
        content = tool_stream(proposals) if len(calls) == 1 else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    transport = httpx2.MockTransport(respond)
    root = tmp_path / "project"
    root.mkdir()
    async with running_service(data, transport) as (app, client):
        created, _ = await create_session(client, root)
        session = created.json()
        current = await client.get(f"/api/v1/sessions/{session['id']}")
        changed = await client.patch(
            f"/api/v1/sessions/{session['id']}",
            json={"permission_level": "workspace_full"},
            headers={"If-Match": current.headers["ETag"]},
        )
        assert changed.status_code == 200
        accepted = (await create_turn(client, session["id"], "mixed-wait")).json()
        run_id = accepted["run_id"]
        run = await wait_status(client, run_id, {"waiting_input", "waiting_approval", "failed"})
        assert run["status"] in {"waiting_input", "waiting_approval"}, run
        snapshot = (await client.get(f"/api/v1/runs/{run_id}/snapshot")).json()
        assert len(snapshot["questions"]) == 2
        assert len(snapshot["approvals"]) == 1
        assert all(item["status"] == "pending" for item in snapshot["questions"])
        old_cursor = await app.state.events.start(
            EventScope(run_id=run_id), cursor=None, initial="replay"
        )
        original_invocation = snapshot["invocations"][0]["id"]
        assert not target.exists()

    async with running_service(data, transport) as (app, client):
        await app.state.events.prune(utc_now() + timedelta(seconds=1))
        start, body = await request(app, query={"run_id": run_id, "after": old_cursor})
        assert start["status"] == 410
        error = json.loads(body)
        assert_design_schema("ErrorResponse", error)
        recovered = (await client.get(error["error"]["details"]["snapshot_url"])).json()
        assert_design_schema("RunSnapshot", recovered)
        assert {item["id"] for item in recovered["questions"]} == {
            item["id"] for item in snapshot["questions"]
        }
        assert len(calls) == 1
        other_session = (
            await seed_session(
                client,
                headers={"Idempotency-Key": "other-session"},
                json={"workspace_id": None, "execution_mode": "trusted_local"},
            )
        ).json()
        other = (await create_turn(client, other_session["id"], "unrelated-run")).json()
        other_run = await wait_status(client, other["run_id"], {"succeeded", "failed"})
        assert other_run["status"] == "succeeded"
        frozen = await RunSnapshotService(app.state.connections.business, page_size=1).capture(
            run_id
        )
        assert "questions" in frozen.page_links
        approval = recovered["approvals"][0]
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as second_client:
            approved = await decide(second_client, approval, "approve")
            assert approved.status_code == 200, approved.text
            assert approved.json()["resume_queued"] is False
            first = await answer(client, run_id, recovered["questions"][0], "SQLite")
            pending = (await second_client.get(f"/api/v1/runs/{run_id}/snapshot")).json()
            assert pending["inputs"][0]["id"] == first["id"]
            assert pending["inputs"][0]["status"] == "pending"
            assert not target.exists()
            assert len(calls) == 2
            await answer(second_client, run_id, recovered["questions"][1], "API")
            final = await wait_status(client, run_id, {"succeeded", "failed", "recovery_required"})
            assert final["status"] == "succeeded", final
            assert target.read_text() == "reviewed content"
            assert len(calls) == 3
            assert (await decide(client, approval, "approve")).json() == approved.json()
        page = (await client.get(frozen.page_links["questions"])).json()
        assert page["items"][0]["status"] == "pending"
        finished = (await client.get(f"/api/v1/runs/{run_id}/snapshot")).json()
        assert all(item["status"] == "answered" for item in finished["questions"])
        assert all(item["status"] == "applied" for item in finished["inputs"])
        assert finished["run"]["pending_approval_ids"] == []
        assert finished["invocations"][0]["id"] == original_invocation
        assert all(message["session_id"] == session["id"] for message in finished["messages"])
        assert all(item["run_id"] == run_id for item in finished["invocations"])
        operation = await app.state.operations.get(approval["operation_id"])
        assert operation.status == "succeeded"
        emitted = (
            await app.state.events.read(EventScope(run_id=run_id), recovered["snapshot_cursor"])
        ).events
        for event in emitted:
            assert event.run_id == run_id
            assert event.session_id == session["id"]
            assert_design_schema("ServerEvent", event.model_dump(mode="json"))
        assert {event.type for event in emitted} >= {
            "approval.resolved",
            "input.applied",
            "message.completed",
            "run.status",
        }
        assert (
            sum(
                event.type == "tool.execution"
                and event.payload["status"] == "succeeded"
                and event.payload["tool_name"] == "write_file"
                for event in emitted
            )
            == 1
        )
