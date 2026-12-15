"""Successful runs atomically enqueue source-frozen extraction and publish durable facts."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def extraction_job(client, status):
    async with asyncio.timeout(15):
        while True:
            page = (await client.get("/api/v1/memory-extraction-jobs")).json()
            if page["items"] and page["items"][-1]["status"] in status:
                return page["items"][-1]
            await asyncio.sleep(0.02)


def extraction_app(tmp_path, native="native"):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    definition["model_profiles"][0]["structured_output"] = native == "native"
    definition["model_profiles"][0]["tool_calling"] = native != "text"
    if native == "text":
        definition["model_profiles"].append(
            {
                **definition["model_profiles"][0],
                "name": "intent-model",
                "structured_output": True,
                "tool_calling": True,
            }
        )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "pipeline": {
                        "intent": "off",
                        **({"intent_model_ref": "test/intent-model"} if native == "text" else {}),
                    },
                    "memory": {"automatic_extraction": True},
                },
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        ),
        encoding="utf-8",
    )
    calls = []
    controls = {"fail": False, "entered": asyncio.Event(), "release": asyncio.Event()}
    controls["release"].set()

    async def respond(request):
        payload = json.loads(request.content)
        schema = schema_name(payload)
        if schema == "IntentDecision" or any(
            item["function"]["name"] == "IntentDecision" for item in payload.get("tools", [])
        ):
            from tests.runtime.test_intent_pipeline import decision

            content = (
                json_stream(decision("question"))
                if not payload.get("tools")
                else tool_stream([("IntentDecision", decision("question"))])
            )
            return httpx2.Response(
                200, headers={"Content-Type": "text/event-stream"}, content=content
            )
        calls.append(payload)
        prompts = [
            item["content"]
            for item in payload["messages"]
            if isinstance(item.get("content"), str) and "Conversation data:\n" in item["content"]
        ]
        extraction = bool(prompts) or any(
            item["function"]["name"] == "ExtractedMemories" for item in payload.get("tools", [])
        )
        if extraction:
            controls["entered"].set()
            await controls["release"].wait()
            if controls["fail"]:
                return httpx2.Response(503, json={"error": {"message": "Unavailable"}})
            prompt = prompts[-1]
            records = json.loads(prompt.partition("Conversation data:\n")[2])
            value = {
                "summary": "The user prefers Python",
                "facts": [
                    {
                        "content": "Prefer Python",
                        "category": "preference",
                        "scope": "user",
                        "confidence": 0.95,
                        "source_ids": [records["allowed_source_ids"][0]],
                    }
                ],
            }
            if controls.get("replacement"):
                value["facts"][0].update(controls["replacement"])
            stream = (
                json_stream(value)
                if payload.get("response_format") or native == "text"
                else tool_stream([("ExtractedMemories", value)])
            )
        else:
            stream = chat_stream()
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, content=stream)

    settings = AppSettings(
        data_dir=tmp_path,
        limits={"concurrent_model_requests": 1},
        pipeline={"verification": {"enabled": False}},
    )
    app = create_app(settings, model_transport=httpx2.MockTransport(respond))
    return app, calls, controls


@pytest.fixture
async def extractor(tmp_path, request):
    app, calls, controls = extraction_app(tmp_path, getattr(request, "param", "native"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            try:
                yield app, client, session, calls, controls
            finally:
                controls["release"].set()


@pytest.mark.parametrize("extractor", ["native", "tool", "text"], indirect=True)
async def test_successful_task_extracts_source_bound_memory_without_chat_messages(extractor):
    app, client, session, calls, _ = extractor
    accepted = (await create_turn(client, session["id"], "first", text="I prefer Python")).json()
    assert (await wait_status(client, accepted["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    job = await extraction_job(client, {"succeeded", "failed"})
    assert job["status"] == "succeeded", job
    assert_design_schema("Job", job)
    assert (
        len(
            [
                call
                for call in calls
                if call.get("response_format", {}).get("json_schema", {}).get("name")
                != "IntentDecision"
                and not any(
                    item["function"]["name"] == "IntentDecision" for item in call.get("tools", [])
                )
            ]
        )
        == 2
    )
    memory = await app.state.memories.get(job["result"]["memory_ids"][0])
    assert (
        memory.content == "Prefer Python" and memory.source_digest == job["result"]["source_digest"]
    )
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    assert len(history) == 2
    assert memory.source_ids == [history[0]["id"]]
    assert job["result"]["usage"]["source"] == "provider"


async def test_a_fitting_conversation_uses_one_extraction_even_with_long_source_text(extractor):
    _, client, session, calls, _ = extractor
    text = "I prefer Python. " + "repeatable experiment. " * 900
    await create_turn(client, session["id"], "long", text=text)
    job = await extraction_job(client, {"succeeded", "failed"})
    assert job["status"] == "succeeded", job
    prompts = [
        json.loads(message["content"].partition("Conversation data:\n")[2])
        for call in calls
        for message in call["messages"]
        if isinstance(message.get("content"), str) and "Conversation data:\n" in message["content"]
    ]
    assert len(prompts) == 1
    assert text in prompts[0]["segment"]


async def test_three_extraction_failures_notify_without_changing_successful_run(extractor):
    app, client, session, calls, controls = extractor
    controls["fail"] = True
    accepted = (await create_turn(client, session["id"], "first", text="I prefer Python")).json()
    job = await extraction_job(client, {"failed"})
    assert job["attempts"] == 3
    assert (
        len(
            [
                call
                for call in calls
                if call.get("response_format", {}).get("json_schema", {}).get("name")
                != "IntentDecision"
                and not any(
                    item["function"]["name"] == "IntentDecision" for item in call.get("tools", [])
                )
            ]
        )
        == 4
    )
    assert job["diagnostics"][0]["code"] == "background_retry_exhausted"
    assert (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()["status"] == "succeeded"
    filtered = await client.get(
        "/api/v1/memory-extraction-jobs", params={"session_id": session["id"], "status": "failed"}
    )
    assert [item["id"] for item in filtered.json()["items"]] == [job["id"]]
    assert (
        await client.get("/api/v1/memory-extraction-jobs", params={"status": "succeeded"})
    ).json()["items"] == []
    assert (
        await client.get("/api/v1/memory-extraction-jobs", params={"session_id": "missing"})
    ).status_code == 404
    from zeekagent.modules.storage.internal.persistence.event_log import EventScope

    scope = EventScope(session_id=session["id"])
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    events = (await app.state.events.read(scope, cursor)).events
    assert any(
        item.type == "job.status"
        and item.job_id == job["id"]
        and item.payload["status"] == "failed"
        for item in events
    )
