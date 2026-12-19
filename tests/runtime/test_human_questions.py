"""Native questions persist across pauses and resume only with validated business answers."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.integration.test_models import binding, chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.config import AppSettings
from zeekagent.domain.runs import RunInputCreate
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def service(tmp_path):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    requests = []

    async def handle(request):
        requests.append(json.loads(request.content))
        result = (
            json_stream(decision("question"))
            if "task_constraint" in json.dumps(requests[-1].get("response_format", {}))
            else tool_stream(
                [("ask_user", {"prompt": "Which database?", "options": ["SQLite", "PostgreSQL"]})]
            )
            if len(requests) == 1
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(handle))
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
            yield app, client, session["id"], requests


async def paused_question(service):
    app, client, session, requests = service
    accepted = (await create_turn(client, session, "question")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed", "succeeded"})
    assert run["status"] == "waiting_input"
    assert len(requests) == 1
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1
    assert questions[0]["prompt"] == "Which database?"
    return run, questions[0]


async def test_http_answer_resumes_same_checkpoint_without_asking_twice(service):
    _, client, session, requests = service
    run, question = await paused_question(service)
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    answer = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        json={
            "kind": "answer",
            "question_id": question["id"],
            "expected_generation": run["generation"],
            "input": {"content_blocks": [{"type": "text", "text": "Use SQLite."}]},
        },
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "answer"},
    )
    assert answer.status_code == 202, answer.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded"
    assert final["generation"] == run["generation"]
    assert len(requests) == 3
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert json.loads(tool["content"])["answer"] == "Use SQLite."
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert [(item["id"], item["status"]) for item in questions] == [(question["id"], "answered")]
    invocations = (await client.get(f"/api/v1/runs/{run['id']}/invocations")).json()["items"]
    assert len(invocations) == 1
    assert invocations[0]["status"] == "succeeded"


async def test_unanswered_question_cannot_be_bypassed_with_resume_values(service):
    _, client, _, requests = service
    run, _ = await paused_question(service)
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    response = await client.post(
        f"/api/v1/runs/{run['id']}/resume",
        json={
            "action": "continue",
            "expected_version": current["version"],
            "expected_generation": current["generation"],
            "checkpoint_ref": current["checkpoint_ref"],
            "resume_values": {"invented": "approve"},
        },
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "bypass"},
    )
    assert response.status_code in {403, 409}
    assert len(requests) == 1
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["status"] == "waiting_input"


async def test_invalid_answer_is_rejected_without_consuming_the_question(service):
    _, client, _, requests = service
    run, question = await paused_question(service)
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        json={
            "kind": "answer",
            "question_id": question["id"],
            "expected_generation": run["generation"],
            "input": {"content_blocks": [{"type": "text", "text": "a" * 16385}]},
        },
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "invalid"},
    )
    assert response.status_code == 422
    assert len(requests) == 1
    assert (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0][
        "status"
    ] == "pending"


async def test_answer_resumes_long_running_task_and_preserves_elapsed_time(execution):
    runs, driver, session, requests, *_ = execution
    ticks = [0]
    runs.clock_ns = lambda: ticks[0]
    credentials = driver.factory_builder(driver.policy.authorize).credentials

    async def handle(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            result = tool_stream([("ask_user", {"prompt": "Continue?"})])
        elif "task_constraint" in json.dumps(requests[-1].get("response_format", {})):
            result = json_stream(decision("question"))
        else:
            await asyncio.sleep(0.2)
            result = chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    run = await accept(runs, session)
    claimed = await runs.claim("first")
    ticks[0] = 4_000_000_000_000
    await driver.execute(claimed)
    current = await runs.get(run.id)
    assert current.status == "waiting_input"
    page = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=page.items[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "yes"}]},
        ),
        current.version,
        "answer",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    resumed = await runs.claim("second")
    ticks[0] = 8_000_000_000_000
    await driver.execute(resumed)
    final = await runs.get(run.id)
    assert final.status == "succeeded"
    assert final.elapsed_ms >= 8_000_000
    assert len(requests) == 3


async def test_saved_answer_is_queued_after_service_restart(tmp_path):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        result = (
            json_stream(decision("question"))
            if "task_constraint" in json.dumps(requests[-1].get("response_format", {}))
            else tool_stream([("ask_user", {"prompt": "Which database?"})])
            if len(requests) == 1
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )

    transport = httpx2.MockTransport(respond)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=transport)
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
            accepted = (await create_turn(client, session["id"], "question")).json()
            run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
            assert run["status"] == "waiting_input"
            question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
            current = await app.state.runs.get(run["id"])
            await RunInputService(app.state.connections.business).submit(
                run["id"],
                RunInputCreate(
                    kind="answer",
                    question_id=question["id"],
                    expected_generation=current.generation,
                    input={"content_blocks": [{"type": "text", "text": "SQLite"}]},
                ),
                current.version,
                "answer-before-restart",
            )
    restarted = create_app(AppSettings(data_dir=tmp_path), model_transport=transport)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client:
            final = await wait_status(
                client, run["id"], {"succeeded", "failed", "recovery_required"}
            )
            assert final["status"] == "succeeded"
            assert len(requests) == 3
            assert (
                len((await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]) == 1
            )
