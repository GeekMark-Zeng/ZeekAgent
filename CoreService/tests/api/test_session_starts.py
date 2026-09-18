"""First-message creation is atomic, model-titled, and cannot create empty sessions."""

import asyncio
import json

import httpx
import httpx2
import pytest
from langsmith.run_helpers import get_tracing_context
from sqlalchemy import func, select

from tests.api.test_artifacts import PNG
from tests.api.test_run_execution import wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings
from zeekagent.persistence.conversation_tables import messages, sessions, turns
from zeekagent.persistence.job_tables import jobs
from zeekagent.persistence.run_tables import runs


@pytest.fixture
async def start_service(tmp_path):
    document = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {
            "test": {
                "enabled": True,
                "definition": binding("openai_chat").provider.model_dump(mode="json"),
            }
        },
    }
    config = tmp_path / "config.yaml"
    config.write_text(json.dumps(document), encoding="utf-8")
    controls = {
        "calls": [],
        "title": "Repair account lookup",
        "entered": asyncio.Event(),
        "release": asyncio.Event(),
    }
    controls["release"].set()

    async def respond(request):
        payload = json.loads(request.content)
        controls["calls"].append(payload)
        if "Generate a concise conversation title" in json.dumps(payload["messages"]):
            controls["entered"].set()
            await controls["release"].wait()
            value = json_stream({"title": controls["title"]})
        else:
            value = chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=value.encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        try:
            yield app, client, controls, config, document
        finally:
            controls["release"].set()


def body(**fields):
    return {
        "workspace_id": None,
        "execution_mode": "trusted_local",
        "input": {
            "content_blocks": [{"type": "text", "text": "Fix the bug when looking up an account."}]
        },
        **fields,
    }


async def counts(app):
    async with app.state.connections.business.engine.connect() as connection:
        return [
            await connection.scalar(select(func.count()).select_from(table))
            for table in (sessions, turns, messages, runs)
        ]


async def test_first_message_returns_model_title_and_executes_exactly_one_initial_turn(
    start_service,
):
    app, client, controls, *_ = start_service
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "first"}
    )
    assert response.status_code == 201, response.text
    value = response.json()
    assert value["session"]["title"] == "Repair account lookup"
    assert value["run"]["status"] == "queued"
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    history = (await client.get(f"/api/v1/sessions/{value['session']['id']}/messages")).json()[
        "items"
    ]
    assert [item["role"] for item in history] == ["user", "assistant"]
    assert history[0]["content_blocks"][0]["text"] == body()["input"]["content_blocks"][0]["text"]
    assert value["title_usage"]["total_tokens"] is None
    assert len(controls["calls"]) == 2
    assert await counts(app) == [1, 1, 2, 1]


async def test_concurrent_replay_generates_one_title_and_one_session(start_service):
    app, client, controls, *_ = start_service
    controls["release"].clear()
    first = asyncio.create_task(
        client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "same"})
    )
    await asyncio.wait_for(controls["entered"].wait(), 5)
    second = asyncio.create_task(
        client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "same"})
    )
    assert await counts(app) == [0, 0, 0, 0]
    controls["release"].set()
    one, two = await asyncio.gather(first, second)
    assert one.status_code == two.status_code == 201
    assert one.json() == two.json()
    assert (
        sum(
            "Generate a concise conversation title" in json.dumps(item)
            for item in controls["calls"]
        )
        == 1
    )
    changed = await client.post(
        "/api/v1/sessions", json=body(mode="plan"), headers={"Idempotency-Key": "same"}
    )
    assert changed.status_code == 409


@pytest.mark.parametrize(
    "value", ["", "x" * 81, "First\nSecond", "First\u2028Second", "First\u0085Second"]
)
async def test_invalid_model_title_leaves_no_conversation(start_service, value):
    app, client, controls, *_ = start_service
    controls["title"] = value
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "invalid"}
    )
    assert response.status_code == 503, response.text
    assert await counts(app) == [0, 0, 0, 0]


async def test_failure_after_admission_rolls_back_session_message_run_and_copy_job(
    start_service, monkeypatch, tmp_path
):
    app, client, _, *_ = start_service
    project = tmp_path / "project"
    project.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(project)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    original = app.state.runs.admit_turn

    async def reject(*args, **kwargs):
        await original(*args, **kwargs)
        raise ValueError("Injected transaction failure")

    monkeypatch.setattr(app.state.runs, "admit_turn", reject)
    with pytest.raises(ValueError, match="Injected"):
        await client.post(
            "/api/v1/sessions",
            json=body(workspace_id=workspace["id"]),
            headers={"Idempotency-Key": "rollback"},
        )
    assert await counts(app) == [0, 0, 0, 0]
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(jobs)) == 0


async def test_cancelled_title_does_not_leave_a_session(start_service):
    app, client, controls, *_ = start_service
    controls["release"].clear()
    task = asyncio.create_task(
        client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "cancel"})
    )
    await asyncio.wait_for(controls["entered"].wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await counts(app) == [0, 0, 0, 0]


async def test_configuration_change_during_title_requires_retry(start_service):
    app, client, controls, path, document = start_service
    controls["release"].clear()
    task = asyncio.create_task(
        client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "changed"})
    )
    await asyncio.wait_for(controls["entered"].wait(), 5)
    document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"] = 256
    path.write_text(json.dumps(document), encoding="utf-8")
    controls["release"].set()
    response = await task
    assert response.status_code == 409, response.text
    assert await counts(app) == [0, 0, 0, 0]


@pytest.mark.parametrize(
    "payload",
    [
        {"workspace_id": None, "execution_mode": "trusted_local"},
        body(title="Client title"),
        body(input={"content_blocks": [{"type": "text", "text": "  "}]}),
    ],
)
async def test_old_empty_or_client_titled_creation_is_rejected(start_service, payload):
    app, client, controls, *_ = start_service
    response = await client.post(
        "/api/v1/sessions", json=payload, headers={"Idempotency-Key": "legacy"}
    )
    assert response.status_code == 422, response.text
    assert await counts(app) == [0, 0, 0, 0]
    assert controls["calls"] == []


async def test_unbound_image_can_be_the_first_message(start_service):
    _, client, controls, *_ = start_service
    uploaded = await client.post(
        "/api/v1/artifacts",
        files={"file": ("picture.png", PNG, "image/png")},
        headers={"Idempotency-Key": "image"},
    )
    assert uploaded.status_code == 201, uploaded.text
    response = await client.post(
        "/api/v1/sessions",
        json=body(
            input={
                "content_blocks": [
                    {"type": "image", "artifact_id": uploaded.json()["id"], "detail": "low"}
                ]
            }
        ),
        headers={"Idempotency-Key": "image-first"},
    )
    assert response.status_code == 201, response.text
    content = controls["calls"][0]["messages"][-1]["content"]
    assert content[1]["image_url"]["detail"] == "low"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


async def test_openapi_exposes_only_message_based_creation(start_service):
    _, client, *_ = start_service
    schema = (await client.get("/openapi.json")).json()
    operation = schema["paths"]["/api/v1/sessions"]["post"]
    assert operation["operationId"] == "createSessionFromMessage"
    assert "SessionCreate" not in schema["components"]["schemas"]
    assert "input" in schema["components"]["schemas"]["SessionFromMessage"]["required"]


async def test_title_timeout_leaves_no_session_and_allows_retry(start_service, monkeypatch):
    app, client, controls, *_ = start_service
    monkeypatch.setattr("zeekagent.application.session_starts.TITLE_TIMEOUT_SECONDS", 0.05)
    controls["release"].clear()
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "timeout"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["details"] == {"stage": "session_title"}
    assert await counts(app) == [0, 0, 0, 0]
    monkeypatch.setattr("zeekagent.application.session_starts.TITLE_TIMEOUT_SECONDS", 60)
    controls["release"].set()
    retried = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "timeout"}
    )
    assert retried.status_code == 201, retried.text


async def test_missing_model_rejects_creation_without_calling_provider(start_service):
    app, client, controls, path, document = start_service
    document["settings"]["default_model_ref"] = None
    path.write_text(json.dumps(document), encoding="utf-8")
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "no-model"}
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["details"]["configuration_required"] == "model_ref"
    assert await counts(app) == [0, 0, 0, 0]
    assert controls["calls"] == []


async def test_first_run_waits_for_working_copy_and_uses_workspace_default_agent(
    start_service, tmp_path
):
    _, client, controls, *_ = start_service
    project = tmp_path / "project"
    (project / ".zeek").mkdir(parents=True)
    (project / ".zeek/config.yaml").write_text(
        "settings:\n  default_agent: plan\n", encoding="utf-8"
    )
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(project)},
            headers={"Idempotency-Key": "project"},
        )
    ).json()
    response = await client.post(
        "/api/v1/sessions",
        json=body(workspace_id=workspace["id"]),
        headers={"Idempotency-Key": "project-first"},
    )
    assert response.status_code == 201, response.text
    value = response.json()
    assert value["session"]["mode"] == "plan"
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    copy = await client.get(f"/api/v1/working-copies/{value['session']['working_copy_id']}")
    assert copy.json()["status"] == "ready"
    assert len(controls["calls"]) == 2


async def test_title_generation_explicitly_disables_remote_tracing(start_service, monkeypatch):
    app, client, *_ = start_service
    generate = app.state.session_starts.model.generate
    observed = []

    async def capture(*args, **kwargs):
        observed.append(get_tracing_context()["enabled"])
        return await generate(*args, **kwargs)

    monkeypatch.setattr(app.state.session_starts.model, "generate", capture)
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "tracing"}
    )
    assert response.status_code == 201, response.text
    assert observed == [False]
