"""First-message creation is atomic, model-titled, and cannot create empty sessions."""

import asyncio
import json

import httpx
import httpx2
import pytest
from langsmith.run_helpers import get_tracing_context
from sqlalchemy import func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import PNG
from tests.api.test_run_execution import wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.config import AppSettings
from zeekagent.domain.session_starts import SessionFromMessage
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    sessions,
    turns,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_tables import runs


@pytest.fixture
async def start_service(tmp_path, request):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    # Startup tests exercise admission, not the separately tested physical context limit.
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    document = {
        "settings": {
            "default_model_ref": "test/test-model",
            "pipeline": {"intent": "off"},
        },
        "providers": {
            "test": {
                "enabled": True,
                "definition": definition,
            }
        },
    }
    if hasattr(request, "param"):
        document["settings"]["limits"] = {"concurrent_model_requests": request.param}
    config = tmp_path / "config.yaml"
    config.write_text(json.dumps(document), encoding="utf-8")
    controls = {
        "calls": [],
        "title": "Repair account lookup",
        "entered": asyncio.Event(),
        "release": asyncio.Event(),
        "main_release": asyncio.Event(),
        "main_entered": asyncio.Event(),
    }
    controls["release"].set()
    controls["main_release"].set()

    async def respond(request):
        payload = json.loads(request.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")).encode(),
            )
        controls["calls"].append(payload)
        if "Generate a concise conversation title" in json.dumps(payload["messages"]):
            controls["entered"].set()
            await controls["release"].wait()
            value = json_stream({"title": controls["title"]})
        else:
            controls["main_entered"].set()
            await controls["main_release"].wait()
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
            controls["main_release"].set()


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


async def wait_job(client, job_id, states=("succeeded", "failed")):
    async with asyncio.timeout(8):
        while True:
            response = await client.get(f"/api/v1/jobs/{job_id}")
            assert response.status_code == 200, response.text
            if response.json()["status"] in states:
                return response.json()
            await asyncio.sleep(0.01)


async def test_parallel_title_cannot_claim_before_its_first_run_but_can_overlap_it(tmp_path):
    from tests.runtime.test_configuration_continuation import configure

    configure(tmp_path)
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app):
        created = await app.state.session_starts.create(
            SessionFromMessage.model_validate(body()), "first-run-priority"
        )
        jobs = app.state.jobs
        assert await jobs.claim_next({"session_title"}) is None

        jobs.database.job_queue_changed.clear()
        run = await app.state.runs.claim("main-worker")
        assert run is not None and run.id == created.body["run"]["run_id"]
        assert jobs.database.job_queue_changed.is_set()
        title = await jobs.claim_next({"session_title"})
        assert title is not None and title.job.id == created.body["title_job_id"]


async def test_first_message_returns_provisional_title_then_publishes_generated_title(
    start_service,
):
    app, client, controls, *_ = start_service
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "first"}
    )
    assert response.status_code == 201, response.text
    value = response.json()
    assert_design_schema("SessionStarted", value)
    assert value["session"]["title"] == body()["input"]["content_blocks"][0]["text"]
    assert "title_usage" not in value
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "succeeded", job
    assert_design_schema("Job", job)
    assert job["result"]["applied"] is True
    assert job["result"]["title"] == "Repair account lookup"
    current = (await client.get(f"/api/v1/sessions/{value['session']['id']}")).json()
    assert current["title"] == "Repair account lookup"
    assert await counts(app) == [1, 1, 2, 1]
    assert len(controls["calls"]) == 2
    from zeekagent.modules.storage.internal.persistence.event_log import EventScope

    scope = EventScope(session_id=current["id"])
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    events = (await app.state.events.read(scope, cursor)).events
    assert any(
        e.type == "configuration.changed" and 1 < e.payload["version"] <= current["version"]
        for e in events
    )


async def test_concurrent_replay_creates_one_title_job_and_one_run(start_service):
    app, client, controls, *_ = start_service
    one, two = await asyncio.gather(
        *[
            client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "same"})
            for _ in range(2)
        ]
    )
    assert one.status_code == two.status_code == 201
    assert one.json() == two.json()
    job = await wait_job(client, one.json()["title_job_id"])
    assert job["status"] == "succeeded", job
    assert (await wait_status(client, one.json()["run"]["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert len(controls["calls"]) == 2
    assert await counts(app) == [1, 1, 2, 1]
    changed = await client.post(
        "/api/v1/sessions",
        json=body(input={"content_blocks": [{"type": "text", "text": "A different request."}]}),
        headers={"Idempotency-Key": "same"},
    )
    assert changed.status_code == 409


async def test_first_message_runs_with_an_unrelated_unsupported_shared_skill(start_service):
    app, client, controls, *_ = start_service
    directory = app.state.skills.catalog.home / ".agents" / "skills" / "grill-me"
    directory.mkdir(parents=True)
    source = (
        "---\nname: grill-me\ndescription: Interview a design.\n"
        "disable-model-invocation: true\n---\nOnly invoke this skill explicitly.\n"
    )
    (directory / "SKILL.md").write_text(source, encoding="utf-8")
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "unrelated-skill"}
    )
    assert response.status_code == 201, response.text
    value = response.json()
    run = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded", run
    history = (await client.get(f"/api/v1/sessions/{value['session']['id']}/messages")).json()[
        "items"
    ]
    assert [item["role"] for item in history] == ["user", "assistant"]
    assert history[-1]["content_blocks"][0]["text"] == "Hello"
    model_input = json.dumps(controls["calls"])
    assert "zeek-verification" in model_input
    assert "grill-me" not in model_input
    assert (directory / "SKILL.md").read_text(encoding="utf-8") == source


@pytest.mark.parametrize(
    "value", ["", "x" * 81, "First\nSecond", "First\u2028Second", "First\u0085Second"]
)
async def test_invalid_title_fails_only_the_job_and_keeps_the_reply(start_service, value):
    app, client, controls, *_ = start_service
    controls["title"] = value
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "invalid"}
    )
    assert response.status_code == 201, response.text
    value = response.json()
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "failed", job
    assert job["diagnostics"]
    run = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    session = (await client.get(f"/api/v1/sessions/{value['session']['id']}")).json()
    assert session["title"] == value["session"]["title"]
    assert await counts(app) == [1, 1, 2, 1]


@pytest.mark.parametrize("start_service", [1], indirect=True)
async def test_slow_title_does_not_block_first_reply_or_late_sse_subscription(start_service):
    app, client, controls, *_ = start_service
    controls["release"].clear()
    response = await asyncio.wait_for(
        client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "slow-title"}),
        2,
    )
    assert response.status_code == 201, response.text
    value = response.json()
    run = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded", run
    history = (await client.get(f"/api/v1/sessions/{value['session']['id']}/messages")).json()[
        "items"
    ]
    assert [item["role"] for item in history] == ["user", "assistant"]
    assert history[-1]["content_blocks"][0]["text"] == "Hello"
    assert "Generate a concise conversation title" not in json.dumps(controls["calls"][0])
    from tests.api.test_events import request as read_sse
    from zeekagent.modules.storage.internal.persistence.event_log import EventScope

    scope = EventScope(run_id=run["id"])
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    events = (await app.state.events.read(scope, cursor)).events
    completed = next(i for i, event in enumerate(events) if event.type == "message.completed")
    start, data = await read_sse(app, query={"run_id": run["id"]}, frames=completed + 1)
    assert start["status"] == 200
    assert b"event: message.completed" in data
    assert history[-1]["id"].encode() in data
    assert await counts(app) == [1, 1, 2, 1]


@pytest.mark.parametrize("rename", ["My title", "Fix the bug when looking up an account."])
async def test_delayed_title_never_overwrites_a_manual_rename(start_service, rename):
    _, client, controls, *_ = start_service
    controls["release"].clear()
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "rename"})
    ).json()
    await asyncio.wait_for(controls["entered"].wait(), 8)
    path = f"/api/v1/sessions/{value['session']['id']}"
    current = await client.get(path)
    updated = await client.patch(
        path, json={"title": rename}, headers={"If-Match": current.headers["etag"]}
    )
    assert updated.status_code == 200, updated.text
    controls["release"].set()
    job = await wait_job(client, value["title_job_id"])
    assert job["result"]["applied"] is False
    assert (await client.get(path)).json()["title"] == rename


async def test_failed_title_can_resume_without_repeating_the_first_run(start_service):
    app, client, controls, *_ = start_service
    controls["title"] = ""
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "resume"})
    ).json()
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "failed"
    controls["title"] = "Recovered title"
    response = await client.post(
        f"/api/v1/jobs/{job['id']}/resume",
        json={"expected_version": job["version"]},
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": "resume-title"},
    )
    assert response.status_code == 202, response.text
    done = await wait_job(client, job["id"])
    assert done["status"] == "succeeded", done
    assert (await client.get(f"/api/v1/sessions/{value['session']['id']}")).json()[
        "title"
    ] == "Recovered title"
    assert (await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert await counts(app) == [1, 1, 2, 1]


async def test_title_job_survives_worker_shutdown(start_service):
    app, client, controls, *_ = start_service
    controls["release"].clear()
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "restart"})
    ).json()
    await asyncio.wait_for(controls["entered"].wait(), 8)
    old = app.state.job_dispatcher
    await old.stop()
    assert (await client.get(f"/api/v1/jobs/{value['title_job_id']}")).json()["status"] == "queued"
    from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher

    resumed = JobDispatcher(app.state.jobs, old.handlers)
    controls["release"].set()
    await resumed.start()
    try:
        job = await wait_job(client, value["title_job_id"])
        assert job["status"] == "succeeded", job
        assert job["result"]["applied"] is True
    finally:
        await resumed.stop()
    assert (await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert await counts(app) == [1, 1, 2, 1]


async def test_title_timeout_keeps_first_reply(start_service):
    app, client, controls, *_ = start_service
    from zeekagent.modules.service.internal.runtime.job_dispatcher import JobHandler

    original = app.state.job_dispatcher.handlers["session_title"]
    app.state.job_dispatcher.handlers["session_title"] = JobHandler(
        original.execute, 0.05, original.publish
    )
    controls["release"].clear()
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "timeout"})
    ).json()
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "failed", job
    assert job["diagnostics"][0]["code"] == "job_timeout"
    assert (await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"


async def test_unbound_image_reaches_both_first_run_and_background_title(start_service):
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
    job = await wait_job(client, response.json()["title_job_id"])
    assert job["status"] == "succeeded", job
    title_request = next(
        item
        for item in controls["calls"]
        if "Generate a concise conversation title" in json.dumps(item)
    )
    content = title_request["messages"][-1]["content"]
    assert content[1]["image_url"]["detail"] == "low"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


async def test_background_title_disables_remote_tracing(start_service, monkeypatch):
    app, client, *_ = start_service
    generate = app.state.session_starts.model.generate
    observed = []

    async def capture(*args, **kwargs):
        observed.append(get_tracing_context()["enabled"])
        return await generate(*args, **kwargs)

    monkeypatch.setattr(app.state.session_starts.model, "generate", capture)
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "trace"})
    ).json()
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "succeeded", job
    assert observed == [False]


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


async def test_openapi_exposes_only_message_based_creation(start_service):
    _, client, *_ = start_service
    schema = (await client.get("/openapi.json")).json()
    operation = schema["paths"]["/api/v1/sessions"]["post"]
    assert operation["operationId"] == "createSessionFromMessage"
    assert "SessionCreate" not in schema["components"]["schemas"]
    assert "input" in schema["components"]["schemas"]["SessionFromMessage"]["required"]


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


async def test_first_message_uses_the_single_agent_without_mode_configuration(start_service):
    app, client, controls, path, document = start_service
    path.write_text(json.dumps(document), encoding="utf-8")
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "no-mode"}
    )
    assert response.status_code == 201, response.text
    value = response.json()
    assert "mode" not in value["session"]
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert "mode" not in final
    await wait_job(client, value["title_job_id"])
    assert len(controls["calls"]) == 2


async def test_first_run_waits_for_working_copy_without_agent_selection(start_service, tmp_path):
    _, client, controls, *_ = start_service
    project = tmp_path / "project"
    (project / ".zeek").mkdir(parents=True)
    (project / ".zeek/config.yaml").write_text("settings: {}\n", encoding="utf-8")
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
    assert "mode" not in value["session"]
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    copy = await client.get(f"/api/v1/working-copies/{value['session']['working_copy_id']}")
    assert copy.json()["status"] == "ready"
    await wait_job(client, value["title_job_id"])
    assert len(controls["calls"]) == 2


async def test_title_is_published_while_the_first_run_is_still_executing(
    start_service,
):
    _, client, controls, *_ = start_service
    controls["main_release"].clear()
    value = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "priority"})
    ).json()
    await asyncio.wait_for(controls["main_entered"].wait(), 5)
    job = await wait_job(client, value["title_job_id"])
    assert job["status"] == "succeeded"
    assert job["result"]["applied"] is True
    path = f"/api/v1/sessions/{value['session']['id']}"
    assert (await client.get(path)).json()["title"] == controls["title"]
    run = (await client.get(f"/api/v1/runs/{value['run']['run_id']}")).json()
    assert run["status"] == "running"
    controls["main_release"].set()
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded"
    assert len(controls["calls"]) == 2


async def test_pending_title_protects_its_frozen_provider_reference(start_service):
    _, client, controls, *_ = start_service
    controls["release"].clear()
    value = (
        await client.post(
            "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "dependency"}
        )
    ).json()
    await asyncio.wait_for(controls["entered"].wait(), 8)
    settings = await client.get("/api/v1/service/settings")
    changed = await client.patch(
        "/api/v1/service/settings",
        json={"default_model_ref": None},
        headers={"If-Match": settings.headers["etag"], "Idempotency-Key": "clear-default"},
    )
    assert changed.status_code == 200, changed.text
    provider = (await client.get("/api/v1/providers")).json()["items"][0]
    rejected = await client.delete(
        f"/api/v1/providers/{provider['id']}",
        headers={"If-Match": f'"{provider["version"]}"', "Idempotency-Key": "delete-provider"},
    )
    assert rejected.status_code == 409, rejected.text
    assert "job:" + value["title_job_id"] in rejected.json()["error"]["details"]["dependencies"]


async def test_title_job_is_discoverable_without_the_original_creation_response(start_service):
    _, client, controls, *_ = start_service
    controls["release"].clear()
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "discover"}
    )
    value = response.json()
    found = await client.get(f"/api/v1/sessions/{value['session']['id']}/title-job")
    assert found.status_code == 200, found.text
    assert found.json()["id"] == value["title_job_id"]
    assert found.headers["etag"] == f'"{found.json()["version"]}"'
    from tests.session_seeds import seed_session

    legacy = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "legacy"},
        )
    ).json()
    assert (await client.get(f"/api/v1/sessions/{legacy['id']}/title-job")).status_code == 404
    assert (await client.get("/api/v1/sessions/missing/title-job")).status_code == 404
