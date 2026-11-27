"""Natural conversation must acquire an objective only when the user delegates work."""

import asyncio
import json

import httpx2
import pytest
from sqlalchemy import func, select

from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import document, wait_plan, write
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    target_resolutions,
    work_items,
)


async def send(client, epoch, text, token, *, chat=None, goal=None):
    response = await client.post(
        f"{ROOT}/objectives" + (f"/{goal}/inputs" if goal else ""),
        params={"conversation_id": chat} if chat and not goal else {},
        json={"database_epoch": epoch, "text": text, "interpretation": "conversation"},
        headers=key(token),
    )
    assert response.status_code == 202, response.text
    return response.json()


async def settled(client, accepted):
    path = f"{ROOT}/conversations/{accepted['conversation_id']}/turns"
    async with asyncio.timeout(8):
        while True:
            page = await client.get(path)
            assert page.status_code == 200, page.text
            row = next(row for row in page.json()["items"] if row["id"] == accepted["turn_id"])
            if row["status"] != "pending":
                return row
            await asyncio.sleep(0.025)


async def test_discussion_becomes_one_goal_only_after_an_explicit_instruction(tmp_path):
    write(tmp_path, document())
    responses = [
        {"kind": "reply", "text": "Hello!"},
        {"kind": "reply", "text": "Option one exports CSV. Option two exports JSON."},
        {"kind": "clarify", "text": "Would you like to discuss the options or implement one?"},
        {
            "kind": "delegate",
            "authorization": "Implement option two",
            "plan": {
                "summary": "Implement JSON export",
                "proposals": [{"outcome": "Implement JSON export", "workspace_reference": None}],
                "dependencies": [],
            },
        },
        {"kind": "reply", "text": "The selected option exports JSON."},
    ]
    prompts = []

    async def respond(request):
        prompts.append(json.loads(request.content)["messages"])
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream({"decision": responses[len(prompts) - 1]}).encode(),
        )

    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        greeting = await send(http, epoch, "hi", "greeting")
        chat = greeting["conversation_id"]
        assert (await settled(http, greeting))["reply"] == "Hello!"
        assert await send(http, epoch, "hi", "greeting") == greeting
        for question, kind in [
            ("Just discuss two export formats.", "reply"),
            ("Continue.", "clarify"),
        ]:
            turn = await send(http, epoch, question, kind, chat=chat)
            assert (await settled(http, turn))["status"] == kind
        summary = (await http.get(f"{ROOT}/conversations/{chat}")).json()
        assert summary["objective_count"] == 0 and summary.get("latest_objective_id") is None
        assert (await http.get(f"{ROOT}/objectives")).json()["items"] == []
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(target_resolutions)) == 0
            assert await conn.scalar(select(func.count()).select_from(work_items)) == 0
        delegated = await send(http, epoch, "Implement option two", "act", chat=chat)
        assigned = await settled(http, delegated)
        assert assigned["status"] == "delegated", assigned
        goal = assigned["objective_id"]
        before = await wait_plan(http, goal, "proposed")
        assert before["planning"]["plan"]["proposals"][0]["outcome"] == "Implement JSON export"
        assert "Option two exports JSON" in json.dumps(prompts[3])
        assert (await http.get(f"{ROOT}/conversations/{chat}")).json()["objective_count"] == 1
        question = await send(http, epoch, "Why this format?", "why", goal=goal)
        assert (await settled(http, question))["status"] == "reply"
        after = (await http.get(f"{ROOT}/objectives/{goal}")).json()
        for field in ("version", "input_revision", "closure", "planning", "work_item_count"):
            assert after[field] == before[field]
        assert len(prompts) == 5
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        history = (await http.get(f"{ROOT}/conversations/{chat}/turns")).json()["items"]
        assert [row["status"] for row in reversed(history)] == [
            "reply",
            "reply",
            "clarify",
            "delegated",
            "reply",
        ]


@pytest.mark.parametrize(
    ("message", "claimed_authorization"),
    [
        ("hi", "hi"),
        ("\u4f60\u597d\uff01", "\u4f60\u597d"),
        (
            "\u5148\u522b\u52a8\u624b\uff0c\u6211\u4eec\u5148\u804a\u804a\u65b9\u6848\u3002",
            "\u804a\u804a\u65b9\u6848",
        ),
        ('Explain the phrase "Implement export".', "Implement export"),
        ("What does this instruction mean?\n> Implement export", "Implement export"),
    ],
)
async def test_conversational_veto_answers_without_assigning_work_or_requiring_resubmission(
    tmp_path, message, claimed_authorization
):
    write(tmp_path, document())
    attempts = []
    answer_text = (
        "We can discuss it." if message.isascii() else "\u597d\uff0c\u6211\u4eec\u804a\u804a\u3002"
    )

    async def respond(request):
        attempts.append(json.loads(request.content))
        choice = (
            {"kind": "reply", "text": answer_text}
            if len(attempts) > 1
            else {
                "kind": "delegate",
                "authorization": claimed_authorization,
                "plan": {
                    "summary": "Ask for work",
                    "proposals": [{"outcome": "Find a workspace", "workspace_reference": None}],
                    "dependencies": [],
                },
            }
        )
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream({"decision": choice} if len(attempts) == 1 else choice).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        turn = await send(http, epoch, message, "veto")
        answer = await settled(http, turn)
        assert (answer["status"], answer["reply"]) == ("reply", answer_text)
        assert len(attempts) == 2
        assert (await http.get(f"{ROOT}/objectives")).json()["items"] == []


async def test_discussing_a_closed_goal_reads_facts_without_reopening_its_acceptance(tmp_path):
    from tests.api.test_hyperagent_delivery_summary import deliveries
    from tests.api.test_hyperagent_dispatch import wait_status

    async with deliveries(tmp_path) as (_, http, goal, epoch, tasks, _, _, _):
        for task in tasks:
            await wait_status(http, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        original = (await http.get(path)).json()
        assert original["closure"] == "completed"
        evidence_path = f"{path}/deliveries/{original['completion']['id']}/outcomes"
        evidence = (await http.get(evidence_path)).json()

    prompts = []

    async def respond(request):
        prompts.append(json.loads(request.content)["messages"])
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(
                {
                    "decision": {
                        "kind": "reply",
                        "text": "North and South were named in your request.",
                    }
                }
            ).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        status = await send(http, epoch, "/status", "status", goal=goal)
        assert status["objective_id"] == goal and not prompts
        turn = await send(http, epoch, "Why did you select those workspaces?", "explain", goal=goal)
        assert (await settled(http, turn))["status"] == "reply"
        assert (
            len(prompts) == 1 and "North" in json.dumps(prompts) and "South" in json.dumps(prompts)
        )
        after = (await http.get(path)).json()
        for field in (
            "closure",
            "completion",
            "planning",
            "version",
            "input_revision",
            "requirements_revision",
            "control_epoch",
            "work_item_count",
        ):
            assert after[field] == original[field]
        assert (await http.get(evidence_path)).json() == evidence


async def test_unconfigured_model_keeps_the_message_for_an_explicit_retry(tmp_path):
    from tests.api.test_hyperagent_planning import choose

    write(tmp_path, document(default=None))
    answer = json_stream({"decision": {"kind": "reply", "text": "Ready to discuss."}})
    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=answer.encode()
        )
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=transport)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        state = (await http.get(ROOT)).json()
        epoch = state["database_epoch"]
        turn = await send(http, epoch, "Can we discuss exports?", "unconfigured")
        failed = await settled(http, turn)
        assert (failed["status"], failed["text"], failed["reason"]) == (
            "failed",
            "Can we discuss exports?",
            "model_not_configured",
        )
        assert (await choose(http, state, "first/test-model", "configure")).status_code == 200
        path = f"{ROOT}/conversations/{turn['conversation_id']}/turns/{turn['turn_id']}/retry"
        for _ in range(2):
            retry = await http.post(path, headers=key("retry"), json={"database_epoch": epoch})
            assert retry.status_code == 202 and retry.json() == turn
        assert (await settled(http, turn))["reply"] == "Ready to discuss."
        assert (await http.get(f"{ROOT}/objectives")).json()["items"] == []


async def test_history_stays_in_its_chat_and_on_its_authorized_model_route(tmp_path):
    from tests.api.test_hyperagent_planning import choose

    write(tmp_path, document())
    requests = []

    async def respond(request):
        requests.append((request.url.host, json.loads(request.content)["messages"]))
        answer = {
            "kind": "reply",
            "text": "PRIVATE_FIRST_ANSWER" if len(requests) == 1 else "Hello.",
        }
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream({"decision": answer}).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        state = (await http.get(ROOT)).json()
        epoch = state["database_epoch"]
        first = await send(http, epoch, "Discuss PRIVATE_FIRST_INPUT", "private")
        assert (await settled(http, first))["reply"] == "PRIVATE_FIRST_ANSWER"
        other = await send(http, epoch, "How are you?", "elsewhere")
        assert other["conversation_id"] != first["conversation_id"]
        assert (await settled(http, other))["status"] == "reply"
        assert "PRIVATE_FIRST" not in json.dumps(requests[-1])
        assert (await choose(http, state, "second/test-model", "switch")).status_code == 200
        switched = await send(
            http, epoch, "Can we talk?", "switch-chat", chat=first["conversation_id"]
        )
        assert (await settled(http, switched))["status"] == "reply"
        assert requests[-1][0] == "second.example.test" and "PRIVATE_FIRST" not in json.dumps(
            requests[-1]
        )


async def test_a_late_delegation_cannot_mutate_a_goal_stopped_during_the_model_call(tmp_path):
    from tests.api.test_hyperagent_planning import accepted

    write(tmp_path, document())
    entered, release = asyncio.Event(), asyncio.Event()
    plan = {
        "summary": "Review export",
        "proposals": [{"outcome": "Review export", "workspace_reference": None}],
        "dependencies": [],
    }

    async def respond(request):
        payload = plan
        if "Interpret the newest message" in request.content.decode():
            entered.set()
            await release.wait()
            payload = {
                "decision": {"kind": "delegate", "authorization": "Implement export", "plan": plan}
            }
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(payload).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        goal = await accepted(http, epoch, "Review export", "initial")
        await wait_plan(http, goal, "proposed")
        path = f"{ROOT}/objectives/{goal}"
        turn = await send(http, epoch, "Implement export", "late", goal=goal)
        try:
            await asyncio.wait_for(entered.wait(), 8)
            detail = await http.get(path)
            stopped = await http.post(
                path + "/stop",
                json={"database_epoch": epoch},
                headers={**key("stop"), "If-Match": detail.headers["etag"]},
            )
            assert stopped.status_code == 202 and stopped.json()["intent"] == "stopped", (
                stopped.text
            )
        finally:
            release.set()
        assert (await settled(http, turn))["status"] == "failed"
        end = (await http.get(path)).json()
        assert (
            end["intent"] == "stopped" and end["input_revision"] == detail.json()["input_revision"]
        )


async def test_concurrent_followups_observe_the_previous_answer_and_replay_once(tmp_path):
    write(tmp_path, document())
    entered, release = asyncio.Event(), asyncio.Event()
    prompts = []

    async def respond(request):
        prompts.append(json.loads(request.content)["messages"])
        if len(prompts) == 1:
            entered.set()
            await release.wait()
            answer = "FIRST_RECORDED_ANSWER"
        else:
            answer = "Second answer"
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream({"decision": {"kind": "reply", "text": answer}}).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        try:
            first = await send(http, epoch, "Explain option one.", "one")
            await asyncio.wait_for(entered.wait(), 8)
            replies = await asyncio.gather(
                *(
                    send(http, epoch, "Go on.", "two", chat=first["conversation_id"])
                    for _ in range(2)
                )
            )
            assert replies[0] == replies[1]
        finally:
            release.set()
        assert (await settled(http, replies[0]))["reply"] == "Second answer"
        assert len(prompts) == 2 and "FIRST_RECORDED_ANSWER" in json.dumps(prompts[1])


async def test_queued_question_follows_the_first_goal_and_sees_the_authorized_instruction(tmp_path):
    write(tmp_path, document())
    entered, release = asyncio.Event(), asyncio.Event()
    instruction = "Implement JSON export."
    prompts = []
    plan = {
        "summary": "JSON export",
        "proposals": [{"outcome": instruction, "workspace_reference": None}],
        "dependencies": [],
    }

    async def respond(request):
        prompts.append(json.loads(request.content)["messages"])
        if len(prompts) == 1:
            entered.set()
            await release.wait()
            reply = {"kind": "delegate", "authorization": instruction, "plan": plan}
        else:
            reply = {"kind": "reply", "text": "You requested JSON."}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream({"decision": reply}).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await send(http, epoch, instruction, "first")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            later = await send(
                http, epoch, "Why this format?", "later", chat=first["conversation_id"]
            )
        finally:
            release.set()
        assigned = await settled(http, first)
        assert assigned["status"] == "delegated", assigned
        followup = await settled(http, later)
        assert (followup["objective_id"], followup["status"]) == (assigned["objective_id"], "reply")
        assert len(prompts) == 2 and instruction in json.dumps(prompts[1])


async def test_explicit_independent_work_creates_a_sibling_goal_in_the_same_chat(tmp_path):
    from tests.api.test_hyperagent_planning import accepted

    write(tmp_path, document())
    plan = {
        "summary": "Prepare notes",
        "proposals": [{"outcome": "Prepare notes", "workspace_reference": None}],
        "dependencies": [],
    }
    instruction = "Start a separate objective to check the API."

    async def respond(request):
        result = plan
        if "Interpret the newest message" in request.content.decode():
            result = {
                "decision": {
                    "kind": "delegate",
                    "destination": "new",
                    "authorization": instruction,
                    "plan": {
                        "summary": "Check API",
                        "proposals": [{"outcome": "Check API", "workspace_reference": None}],
                        "dependencies": [],
                    },
                }
            }
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(result).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        original = await accepted(http, epoch, "Prepare notes.", "old")
        before = await wait_plan(http, original, "proposed")
        turn = await send(http, epoch, instruction, "sibling", goal=original)
        row = await settled(http, turn)
        sibling = row["objective_id"]
        assert row["status"] == "delegated" and sibling != original
        new = await wait_plan(http, sibling, "proposed")
        assert new["conversation_id"] == before["conversation_id"]
        assert new["planning"]["plan"]["summary"] == "Check API"
        assert (await http.get(f"{ROOT}/objectives/{original}")).json()["input_revision"] == before[
            "input_revision"
        ]
