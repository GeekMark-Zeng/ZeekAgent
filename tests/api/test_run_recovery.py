"""Questions and accepted inputs remain recoverable after event expiry."""

import json
from datetime import timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_events import request, seed_run
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunInputCreate
from zeekagent.domain.serialization import utc_now


def input_text(value="Please use the public API."):
    return UserInput.model_validate({"content_blocks": [{"type": "text", "text": value}]})


async def test_pending_question_and_steering_survive_event_expiry(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    inputs = RunInputService(app.state.connections.business)
    question_id = await inputs.request_question(
        run.id, 1, "Which module?", UserInput.model_json_schema(), "clarification"
    )
    current = await app.state.runs.get(run.id)
    accepted = await inputs.submit(
        run.id,
        RunInputCreate(kind="steer", input=input_text(), expected_generation=1),
        current.version,
        "steer",
    )
    await app.state.events.prune(utc_now() + timedelta(seconds=1))
    start, body = await request(app, path=f"/api/v1/runs/{run.id}/snapshot")
    snapshot = json.loads(body)
    assert start["status"] == 200
    assert_design_schema("RunSnapshot", snapshot)
    assert snapshot["questions"][0]["id"] == question_id
    assert snapshot["questions"][0]["prompt"] == "Which module?"
    assert snapshot["questions"][0]["input_schema"] == UserInput.model_json_schema()
    assert snapshot["questions"][0]["status"] == "pending"
    assert snapshot["inputs"][0]["id"] == accepted.body["id"]
    assert snapshot["inputs"][0]["status"] == "pending"
    assert snapshot["inputs"][0]["input"] == input_text().model_dump(mode="json")


async def test_answer_received_and_applied_states_can_be_read_without_sse(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    inputs = RunInputService(app.state.connections.business)
    question_id = await inputs.request_question(
        run.id, 1, "Which module?", UserInput.model_json_schema(), "clarification"
    )
    current = await app.state.runs.get(run.id)
    accepted = await inputs.submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=question_id,
            input=input_text("The API module."),
            expected_generation=1,
        ),
        current.version,
        "answer",
    )
    _, body = await request(app, path=f"/api/v1/runs/{run.id}/questions")
    questions = json.loads(body)
    assert_design_schema("RunQuestionPage", questions)
    assert questions["items"][0]["status"] == "answer_received"
    assert questions["items"][0]["input_id"] == accepted.body["id"]
    await inputs.boundary(run.id, 1)
    _, body = await request(app, path=f"/api/v1/runs/{run.id}/inputs")
    records = json.loads(body)
    assert_design_schema("RunInputPage", records)
    assert records["items"][0]["status"] == "applied"
    assert records["items"][0]["applied_generation"] == 1
    _, body = await request(app, path=f"/api/v1/runs/{run.id}/questions")
    assert json.loads(body)["items"][0]["status"] == "answered"


async def test_snapshot_question_and_input_pages_remain_frozen_after_application(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    database = app.state.connections.business
    inputs = RunInputService(database)
    questions = []
    for index in range(2):
        questions.append(
            await inputs.request_question(
                run.id, 1, f"Question {index}", UserInput.model_json_schema(), "clarification"
            )
        )
    input_ids = []
    for index, question_id in enumerate(questions):
        current = await app.state.runs.get(run.id)
        accepted = await inputs.submit(
            run.id,
            RunInputCreate(
                kind="answer", question_id=question_id, input=input_text(), expected_generation=1
            ),
            current.version,
            f"answer-{index}",
        )
        input_ids.append(accepted.body["id"])
    snapshot = await RunSnapshotService(database, page_size=1).capture(run.id)
    assert set(snapshot.page_links) == {"questions", "inputs"}
    await inputs.boundary(run.id, 1)
    for collection, expected in [("questions", questions[1]), ("inputs", input_ids[1])]:
        link = urlsplit(snapshot.page_links[collection])
        start, body = await request(app, path=link.path, query=parse_qsl(link.query))
        page = json.loads(body)
        assert start["status"] == 200
        assert [item["id"] for item in page["items"]] == [expected]
        assert page["items"][0]["status"] == (
            "answer_received" if collection == "questions" else "pending"
        )
        assert page["next_cursor"] is None


@pytest.mark.parametrize("collection", ["questions", "inputs"])
async def test_same_tick_snapshot_keeps_acceptance_order_after_event_expiry(
    app, collection, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.execution.internal.application import run_inputs

    run = await seed_run(app)
    await app.state.runs.claim("worker")
    inputs = RunInputService(app.state.connections.business)
    now = utc_now()
    suffixes = iter(("f" * 32, "a" * 32))
    monkeypatch.setattr(run_inputs, "utc_now", lambda: now)
    monkeypatch.setattr(run_inputs, "new_id", lambda prefix: f"{prefix}_{next(suffixes)}")
    expected = []
    for text in ("First", "Second"):
        if collection == "questions":
            expected.append(
                await inputs.request_question(
                    run.id, 1, text, UserInput.model_json_schema(), "clarification"
                )
            )
        else:
            current = await app.state.runs.get(run.id)
            result = await inputs.submit(
                run.id,
                RunInputCreate(kind="steer", input=input_text(text), expected_generation=1),
                current.version,
                text,
            )
            expected.append(result.body["id"])
    await app.state.events.prune(now + timedelta(seconds=1))
    start, body = await request(app, path=f"/api/v1/runs/{run.id}/snapshot")
    assert start["status"] == 200
    assert [item["id"] for item in json.loads(body)[collection]] == expected


@pytest.mark.parametrize("collection", ["questions", "inputs"])
async def test_unknown_run_collections_are_not_reported_as_empty_success(app, collection):
    start, body = await request(app, path=f"/api/v1/runs/missing/{collection}")
    assert start["status"] == 404
    assert json.loads(body)["error"]["code"] == "resource_not_found"


async def test_applied_image_input_preserves_requested_detail_in_raw_history(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    inputs = RunInputService(app.state.connections.business)
    current = await app.state.runs.get(run.id)
    accepted = await inputs.submit(
        run.id,
        RunInputCreate(
            kind="steer",
            expected_generation=1,
            input={
                "content_blocks": [
                    {"type": "image", "artifact_id": "image-reference", "detail": "high"}
                ]
            },
        ),
        current.version,
        "image",
    )
    await inputs.boundary(run.id, 1)
    snapshot = await RunSnapshotService(app.state.connections.business).capture(run.id)
    message = next(item for item in snapshot.messages if accepted.body["id"] in item.source_ids)
    assert message.content_blocks[0].data == {"detail": "high"}


async def test_steering_uses_acceptance_order_after_clock_reversal_and_event_expiry(
    app, monkeypatch
):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    inputs = RunInputService(app.state.connections.business)
    accepted_ids = []
    now = utc_now()
    for index, text in enumerate(["First instruction", "Second instruction"]):
        instant = now - timedelta(hours=index)
        monkeypatch.setattr(
            "zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs.utc_now",
            lambda instant=instant: instant,
        )
        current = await app.state.runs.get(run.id)
        item = await inputs.submit(
            run.id,
            RunInputCreate(
                kind="steer",
                expected_generation=1,
                input=input_text(text),
            ),
            current.version,
            f"ordered-{index}",
        )
        accepted_ids.append(item.body["id"])
    await app.state.events.prune(now + timedelta(seconds=1))
    applied = await inputs.boundary(run.id, 1)
    assert [item.id for item in applied.applied_inputs] == accepted_ids
    snapshot = await RunSnapshotService(app.state.connections.business).capture(run.id)
    assert [item.content_blocks[0].text for item in snapshot.messages[-2:]] == [
        "First instruction",
        "Second instruction",
    ]
