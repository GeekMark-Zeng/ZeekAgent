"""Natural conversation must acquire an objective only when the user delegates work."""

import asyncio
import json

import httpx2
import pytest
from sqlalchemy import func, select

from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import document, wait_plan, write
from tests.integrations.test_models import responses_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.tool_call_protocols import tool_frames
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


def submitted_conversation_schema(payload):
    instructions = next(row["content"] for row in payload["messages"] if row["role"] == "system")
    return json.loads(instructions.rsplit("```", 2)[1])


def offers_only_a_conversation_answer(payload):
    return set(submitted_conversation_schema(payload)["properties"]) == {"kind", "text"}


async def test_message_reply_persists_a_scoped_quote_and_preserves_the_latest_instruction(tmp_path):
    write(tmp_path, document())
    excerpt = "The first option is local storage."
    question = "What is its disadvantage?"
    calls = []

    async def respond(request):
        payload = json.loads(request.content)
        calls.append(payload["messages"])
        answer = {"kind": "reply", "text": excerpt}
        return httpx2.Response(
            200,
            content=json_stream(
                answer if offers_only_a_conversation_answer(payload) else {"decision": answer}
            ).encode(),
            headers={"Content-Type": "text/event-stream"},
        )

    settings = AppSettings(data_dir=tmp_path)
    transport = httpx2.MockTransport(respond)
    app = create_app(settings, model_transport=transport)
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        first = await send(client, epoch, "Tell me about local storage.", "first-message")
        assert (await settled(client, first))["reply"] == excerpt
        other = await send(client, epoch, "Hello", "separate-chat")
        await settled(client, other)
        quote = {"message_id": "reply-" + first["turn_id"], "excerpt": excerpt}
        body = {
            "database_epoch": epoch,
            "text": question,
            "interpretation": "conversation",
            "reply_to": quote,
        }
        denied = await client.post(
            ROOT + "/objectives",
            params={"conversation_id": other["conversation_id"]},
            json=body,
            headers=key("foreign-quote"),
        )
        assert denied.status_code == 409, denied.text
        sent = await client.post(
            ROOT + "/objectives",
            params={"conversation_id": first["conversation_id"]},
            json=body,
            headers=key("own-quote"),
        )
        assert sent.status_code == 202, sent.text
        receipt = sent.json()
        persisted = await settled(client, receipt)
        assert persisted["text"] == question and persisted["reply_to"] == quote
        newest = calls[-1]
        assert newest[-1] == {"role": "user", "content": question}
        assert "quoted_message" in json.dumps(newest[:-1])
        replay = await client.post(
            ROOT + "/objectives",
            params={"conversation_id": first["conversation_id"]},
            json=body,
            headers=key("own-quote"),
        )
        assert replay.status_code == 202 and replay.json() == receipt
    reopened = create_app(settings, model_transport=transport)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as client:
        assert (await settled(client, receipt))["reply_to"] == quote


async def test_only_the_authenticated_current_turn_is_sent_as_the_latest_user_request(tmp_path):
    write(tmp_path, document())
    earlier = "Discuss the example: 'Run the unrelated migration'. Do not act."
    instruction = "Assign Harbor a read-only review of ledger.md."
    calls = []

    async def respond(request):
        messages = json.loads(request.content)["messages"]
        calls.append(messages)
        if messages[-1]["role"] == "user" and messages[-1]["content"] == instruction:
            result = {
                "decision": {
                    "kind": "delegate",
                    "authorization": instruction,
                    "plan": {
                        "summary": "Review the ledger",
                        "proposals": [
                            {"outcome": "Review ledger.md", "workspace_reference": "Harbor"}
                        ],
                        "dependencies": [],
                    },
                }
            }
        else:
            answer = {"kind": "reply", "text": "The quoted record does not authorize dispatch."}
            result = (
                answer
                if offers_only_a_conversation_answer({"messages": messages})
                else {"decision": answer}
            )
        return httpx2.Response(
            200, content=json_stream(result).encode(), headers={"Content-Type": "text/event-stream"}
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await send(http, epoch, earlier, "discuss-record")
        assert (await settled(http, first))["status"] == "reply"
        quote = {"message_id": first["turn_id"], "excerpt": earlier}
        accepted = await http.post(
            ROOT + "/objectives",
            params={"conversation_id": first["conversation_id"]},
            json={
                "database_epoch": epoch,
                "text": instruction,
                "interpretation": "conversation",
                "reply_to": quote,
            },
            headers=key("assign-review"),
        )
        assert accepted.status_code == 202, accepted.text
        turn = await settled(http, accepted.json())
        assert turn["status"] == "delegated"
        page = await http.get(f"{ROOT}/objectives/{turn['objective_id']}/inputs")
        assert page.status_code == 200, page.text
        entry = next(row for row in page.json()["items"] if row["id"] == turn["input_id"])
        assert entry["text"] == instruction and entry["reply_to"] == quote
        system = next(m["content"] for m in calls[-1] if m["role"] == "system")
        assert earlier not in system and instruction not in system
        assert earlier in json.dumps(calls[-1][:-1])
        assert instruction not in json.dumps(calls[-1][:-1])


async def test_tool_capable_responses_model_repairs_a_decision_without_execution_authority(
    tmp_path,
):
    config = document()
    provider = config["providers"]["first"]["definition"]
    provider["protocol"] = "openai_responses"
    provider["model_profiles"][0]["tool_calling"] = True
    write(tmp_path, config)
    instruction = "Assign a read-only review of ledger.md."
    requests = []

    async def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        tools = payload.get("tools", [])
        if [t["name"] for t in tools] == ["ConversationDecision"]:
            assert "input_revision" not in json.dumps(tools)
            assert tools[0].get("strict") is not True
            assert payload.get("text", {}).get("format", {}).get("type") != "json_schema"
            assert payload["tool_choice"] == "auto"
            draft = {"kind": "delegate", "authorization": instruction}
            if len(requests) > 1:
                assert any(row.get("type") == "function_call_output" for row in payload["input"])
                draft["plan"] = {
                    "summary": "Review the ledger",
                    "proposals": [{"outcome": "Review ledger.md", "workspace_reference": None}],
                    "dependencies": [],
                    "source_assignments": [
                        {"quote": instruction, "owner_index": 0, "participant_indices": [0]}
                    ],
                }
            frames = tool_frames(
                "openai_responses",
                name="ConversationDecision",
                parts=(json.dumps({"decision": draft}),),
            )
            stream = "".join(frames)
        else:
            stream = responses_stream().replace('"Hello"', '"I can review the ledger."')
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=stream.encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        accepted = await send(http, epoch, instruction, "review-ledger")
        turn = await settled(http, accepted)
        assert turn["status"] == "delegated", turn
        detail = await wait_plan(http, turn["objective_id"], "proposed")
        (source,) = detail["planning"]["plan"]["source_assignments"]
        assert (source["quote"], source["input_revision"]) == (instruction, 1)
        assert len(requests) == 2
        assert len((await http.get(ROOT + "/objectives")).json()["items"]) == 1


async def test_chat_activity_distinguishes_the_claimed_turn_from_the_queued_followup(tmp_path):
    write(tmp_path, document())
    entered, release = asyncio.Event(), asyncio.Event()

    async def respond(request):
        entered.set()
        await release.wait()
        answer = {"kind": "reply", "text": "Hello!"}
        if "decision" in submitted_conversation_schema(json.loads(request.content))["properties"]:
            answer = {"decision": answer}
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(answer).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await send(http, epoch, "hi", "first")
        chat = first["conversation_id"]
        try:
            async with asyncio.timeout(8):
                await entered.wait()
            second = await send(http, epoch, "Hello again", "next", chat=chat)
            response = await http.get(f"{ROOT}/conversations/{chat}/turns")
            response.raise_for_status()
            states = {row["id"]: row["activity"] for row in response.json()["items"]}
            assert states == {first["turn_id"]: "running", second["turn_id"]: "queued"}
        finally:
            release.set()
        for turn in (first, second):
            answered = await settled(http, turn)
            assert answered["status"] == "reply" and answered.get("activity") is None


@pytest.mark.parametrize(
    "continue_discussion",
    [False, True],
    ids=["suggest-two-formats", "continue-without-delegating"],
)
async def test_discussion_can_progress_without_a_delegation_option(tmp_path, continue_discussion):
    write(tmp_path, document())
    requests = []
    starter = "Compare CSV and JSON."
    discussion = "\u53ea\u8ba8\u8bba\u4e24\u79cd\u5bfc\u51fa\u683c\u5f0f\u3002"
    continuation = "\u7ee7\u7eed"
    formats = "1. CSV is convenient in spreadsheets.\n2. JSON preserves nested data."

    async def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if starter in json.dumps(payload["messages"]) and len(requests) == 1:
            output = {"decision": {"kind": "reply", "text": formats}}
        elif set(submitted_conversation_schema(payload)["properties"]) == {"first", "second"}:
            output = {
                "first": "CSV is convenient in spreadsheets.",
                "second": "JSON preserves nested data.",
            }
        elif offers_only_a_conversation_answer(payload):
            output = (
                {"kind": "reply", "text": formats}
                if continue_discussion
                else {"kind": "clarify", "text": "Which two formats and what data?"}
            )
        elif continue_discussion:
            output = {
                "decision": {
                    "kind": "delegate",
                    "authorization": continuation,
                    "plan": {
                        "summary": "Implement export",
                        "proposals": [{"outcome": "Implement export", "workspace_reference": None}],
                        "dependencies": [],
                    },
                }
            }
        else:
            output = {"decision": {"kind": "clarify", "text": "Which two formats?"}}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(output).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        chat = None
        if continue_discussion:
            first = await send(http, epoch, starter, "first")
            assert (await settled(http, first))["reply"] == formats
            chat = first["conversation_id"]
        turn = await send(
            http, epoch, continuation if continue_discussion else discussion, "talk", chat=chat
        )
        answer = await settled(http, turn)
        assert (answer["status"], answer["reply"]) == ("reply", formats)
        assert len(requests) == 1 + int(continue_discussion)
        if continue_discussion:
            assert "JSON preserves nested data." in json.dumps(requests[-1]["messages"])
        assert (await http.get(f"{ROOT}/objectives")).json()["items"] == []


async def test_discussion_becomes_one_goal_only_after_an_explicit_instruction(tmp_path):
    write(tmp_path, document())
    responses = [
        {"kind": "reply", "text": "Hello!"},
        {"kind": "reply", "text": "Option one exports CSV. Option two exports JSON."},
        {"kind": "clarify", "text": "Would you like to discuss the options or implement one?"},
        {"option_quote": "Option two exports JSON", "text": "Implement JSON export"},
        {"kind": "reply", "text": "The selected option exports JSON."},
    ]
    prompts = []

    async def respond(request):
        payload = json.loads(request.content)
        prompts.append(payload["messages"])
        choice = responses[len(prompts) - 1]
        fields = submitted_conversation_schema(payload)["properties"]
        if "decision" in fields:
            choice = {"decision": choice}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(choice).encode(),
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
            ("Discussion only. Compare CSV and JSON.", "reply"),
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
        assert before["planning"]["plan"]["proposals"][0]["outcome"] == "Option two exports JSON"
        assert "planning" not in assigned
        transcript = await http.get(
            f"{ROOT}/conversations/{chat}/turns", params={"include_receipts": True}
        )
        assert transcript.status_code == 200, transcript.text
        rows = transcript.json()["items"]
        assert [row["id"] for row in rows if "planning" in row] == [assigned["id"]]
        receipt = rows[0]["planning"]
        assert receipt["summary"] == before["planning"]["plan"]["summary"]
        assert receipt.get("plan") is None
        assert receipt["input_revision"] == before["input_revision"]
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
    "source",
    ["list", "paragraphs", "inline", "missing"],
    ids=["numbered-list", "multi-paragraph-option", "numbered-inline", "missing-option-responses"],
)
async def test_confirmed_export_option_can_wait_for_workspace_in_one_goal(tmp_path, source):
    config = document()
    if source == "missing":
        provider = config["providers"]["first"]["definition"]
        provider["protocol"] = "openai_responses"
        provider["model_profiles"][0]["tool_calling"] = True
    write(tmp_path, config)
    instruction = "\u5b9e\u65bd\u7b2c\u4e8c\u79cd\u65b9\u6848"
    comparison = "1. CSV for spreadsheets.\n2. JSON for nested data."
    document_request = "Compare two export formats."
    continuation = "Both formats could also be offered when both audiences need exports."
    outcome = "JSON for nested data."
    if source == "paragraphs":
        outcome = (
            "Export JSON for the release.\n   \n"
            "   Have the dashboard workspace reopen it and verify the invoice IDs."
        )
        comparison = "1. Export CSV.\n2. " + outcome + "\n\nWhich format do you prefer?"
    if source == "inline":
        comparison = "What data do you need to export?"
        outcome = "JSON for nested data\u3002"
        continuation = (
            "Two common formats\uff1a1. CSV for spreadsheets\uff1b2. "
            f"{outcome}What data do you need to export\uff1f"
        )
    response_kind = "clarify" if source == "inline" else "reply"
    requests = []

    async def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if source == "missing":
            assert request.url.path.endswith("/responses")
            output = {"option_quote": None, "text": "What is option two?"}
            stream = responses_stream().replace('"Hello"', json.dumps(json.dumps(output)))
        elif len(requests) == 1:
            output = {"decision": {"kind": response_kind, "text": comparison}}
            stream = json_stream(output)
        elif len(requests) == 2:
            output = {"kind": response_kind, "text": continuation}
            stream = json_stream(output)
        else:
            output = {"option_quote": None, "text": "Did you mean JSON?"}
            stream = json_stream(output)
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=stream.encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        chat = None
        if source != "missing":
            first = await send(http, epoch, document_request, "options")
            assert (await settled(http, first))["reply"] == comparison
            chat = first["conversation_id"]
            followup = await send(http, epoch, "Continue.", "continue", chat=chat)
            assert (await settled(http, followup))["reply"] == continuation
            assert (await http.get(f"{ROOT}/conversations/{chat}")).json()["objective_count"] == 0
        turn = await send(http, epoch, instruction, "implement", chat=chat)
        answer = await settled(http, turn)
        summary = (await http.get(f"{ROOT}/conversations/{turn['conversation_id']}")).json()
        if source != "missing":
            assert answer["status"] == "delegated", answer
            assert summary["objective_count"] == 1
            goal = await wait_plan(http, answer["objective_id"], "proposed")
            assert goal["planning"]["plan"]["proposals"] == [
                {"outcome": outcome, "workspace_reference": None}
            ]
            assert goal["work_item_count"] == 0
            assert len(requests) == 2
        else:
            assert (answer["status"], answer["reply"]) == ("clarify", "What is option two?")
            assert summary["objective_count"] == 0
            assert len(requests) == 1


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
        payload = json.loads(request.content)
        attempts.append(payload)
        conversation_only = offers_only_a_conversation_answer(payload)
        choice = (
            {"kind": "reply", "text": answer_text}
            if conversation_only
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
            content=json_stream(choice if conversation_only else {"decision": choice}).encode(),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        turn = await send(http, epoch, message, "veto")
        answer = await settled(http, turn)
        assert (answer["status"], answer["reply"]) == ("reply", answer_text)
        assert len(attempts) == (1 if message.startswith("\u5148\u522b\u52a8\u624b") else 2)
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


async def test_explicit_follow_up_is_appended_to_the_completed_objective(tmp_path):
    from tests.api.test_hyperagent_delivery_summary import deliveries
    from tests.api.test_hyperagent_dispatch import wait_status

    async with deliveries(tmp_path, names=("North",)) as (_, http, goal, epoch, tasks, _, _, _):
        (task,) = tasks
        await wait_status(http, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        original = (await http.get(path)).json()
        assert original["closure"] == "completed"

    instruction = "Also check the import notes for this task."
    question = {
        "kind": "clarify",
        "text": "Should this follow the completed task or start a new one?",
    }

    async def respond(request):
        payload = json.loads(request.content)
        instructions = next(
            row["content"] for row in payload["messages"] if row["role"] == "system"
        )
        if "Interpret the newest message" in instructions:
            output = {"decision": question}
        else:
            output = {
                "summary": "Check import notes",
                "proposals": [{"outcome": "Check import notes", "workspace_reference": "North"}],
                "dependencies": [],
            }
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(output).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        response = await http.post(
            f"{path}/inputs",
            json={
                "database_epoch": epoch,
                "text": instruction,
                "interpretation": "conversation",
                "new_task_settings": {"permission_level": "full", "verification_strategy": "goal"},
            },
            headers=key("closed-follow-up"),
        )
        assert response.status_code == 202, response.text
        row = await settled(http, response.json())
        assert (row["status"], row["objective_id"], row["reply"]) == ("delegated", goal, None), row
        inputs = (await http.get(f"{path}/inputs")).json()["items"]
        appended = next(item for item in inputs if item["id"] == row["input_id"])
        assert (appended["text"], appended["input_revision"], appended["execution_settings"]) == (
            instruction,
            original["input_revision"] + 1,
            None,
        )
        recipients = [delivery["work_item_id"] for delivery in appended.get("deliveries", [])]
        assert recipients == [task["id"]]
        planning = (await http.get(path)).json()["planning"]
        assert planning["input_revision"] == original["input_revision"]
        objectives = (await http.get(f"{ROOT}/objectives")).json()["items"]
        assert [item["id"] for item in objectives] == [goal]


async def test_rejected_retry_identifies_a_changed_route_without_sending_history(tmp_path):
    from tests.api.test_hyperagent_planning import choose

    write(tmp_path, document())
    origins = []

    def reject(request):
        origins.append(request.url.host)
        return httpx2.Response(401, json={"error": {"message": "Authentication failed"}})

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(reject))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        state = (await http.get(ROOT)).json()
        epoch = state["database_epoch"]
        turn = await send(http, epoch, "Review my project notes.", "initial")
        failed = await settled(http, turn)
        assert failed["reason"] == "model_authentication_failed"
        assert (await choose(http, state, "second/test-model", "change")).status_code == 200
        path = f"{ROOT}/conversations/{turn['conversation_id']}/turns/{turn['turn_id']}/retry"
        retry = await http.post(path, headers=key("retry"), json={"database_epoch": epoch})
        assert retry.status_code == 403
        assert (await settled(http, turn)) == failed
        assert origins == ["first.example.test"]
        assert retry.json()["error"]["details"]["reason"] == "conversation_retry_route_changed"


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
        payload = json.loads(request.content)
        prompts.append(payload["messages"])
        if len(prompts) == 1:
            entered.set()
            await release.wait()
            answer = "FIRST_RECORDED_ANSWER"
        else:
            answer = "Second answer"
        choice = {"kind": "reply", "text": answer}
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(
                choice if offers_only_a_conversation_answer(payload) else {"decision": choice}
            ).encode(),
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


async def test_continue_expands_the_recent_discussion_during_workspace_execution(tmp_path):
    from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register
    from tests.api.test_hyperagent_planning import accepted
    from tests.integrations.test_models import chat_stream

    path = tmp_path / "release" / "project"
    workspace_running, release_workspace = asyncio.Event(), asyncio.Event()
    instruction = f'Inspect the release receipt called AUDIT_SCOPE in "{path}".'
    proposals = [{"outcome": "Inspect the release receipt", "workspace_reference": str(path)}]
    question = "Just discuss how the impact of a defect differs from its urgency."
    first_answer = "Impact and urgency describe different things."
    continuation = "A cosmetic error can be urgent immediately before a public launch."

    async def respond(body):
        prompt = json.dumps(body["messages"])
        if "You are HyperAgent" not in prompt:
            workspace_running.set()
            await release_workspace.wait()
            return chat_stream()
        if first_answer not in prompt:
            answer = {"kind": "reply", "text": first_answer}
        elif "AUDIT_SCOPE" in prompt:
            answer = {"kind": "clarify", "text": "Should I continue the release audit?"}
        else:
            answer = {"kind": "reply", "text": continuation}
        return json_stream(answer)

    async with dispatch_service(tmp_path, proposals, main_reply=respond) as (_, http, *_):
        await register(http, path)
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, instruction, "audit")
        try:
            await asyncio.wait_for(workspace_running.wait(), 8)
            first = await send(http, epoch, question, "discussion", goal=goal)
            assert (await settled(http, first))["reply"] == first_answer
            followup = await send(http, epoch, "\u7ee7\u7eed\u3002", "continue", goal=goal)
            answer = await settled(http, followup)
            assert (answer["status"], answer["reply"]) == ("reply", continuation)
            state = (await http.get(f"{ROOT}/objectives/{goal}")).json()
            assert state["input_revision"] == state["work_item_count"] == 1
        finally:
            release_workspace.set()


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
        selected_settings = {"permission_level": "workspace_full", "verification_strategy": "goal"}
        response = await http.post(
            f"{ROOT}/objectives/{original}/inputs",
            json={
                "database_epoch": epoch,
                "text": instruction,
                "interpretation": "conversation",
                "new_task_settings": selected_settings,
            },
            headers=key("sibling"),
        )
        assert response.status_code == 202, response.text
        turn = response.json()
        row = await settled(http, turn)
        sibling = row["objective_id"]
        assert row["status"] == "delegated" and sibling != original
        new = await wait_plan(http, sibling, "proposed")
        assert new["conversation_id"] == before["conversation_id"]
        assert new["planning"]["plan"]["summary"] == "Check API"
        inputs = await http.get(f"{ROOT}/objectives/{sibling}/inputs")
        settings = inputs.json()["items"][0]["execution_settings"]
        assert {name: settings[name] for name in selected_settings} == selected_settings
        assert (await http.get(f"{ROOT}/objectives/{original}")).json()["input_revision"] == before[
            "input_revision"
        ]


@pytest.mark.parametrize("destination", ["current", None])
async def test_scoped_chat_keeps_new_task_settings_out_of_the_current_objective(
    tmp_path, destination
):
    from tests.api.test_hyperagent_planning import accepted

    write(tmp_path, document())
    instruction = "Add an API check."
    plan = {
        "summary": "Check API",
        "proposals": [{"outcome": "Check API", "workspace_reference": None}],
        "dependencies": [],
    }
    question = "Should I add this to the current task or start a separate one?"

    async def respond(request):
        payload = json.loads(request.content)
        schema = submitted_conversation_schema(payload)
        if "decision" in schema["properties"]:
            choice = {"kind": "delegate", "authorization": instruction, "plan": plan}
            if destination is not None:
                choice["destination"] = destination
            output = {"decision": choice}
        elif offers_only_a_conversation_answer(payload):
            output = {"kind": "clarify", "text": question}
        else:
            output = plan
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(output).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        original = await accepted(http, epoch, "Prepare release notes.", "original")
        await wait_plan(http, original, "proposed")
        response = await http.post(
            f"{ROOT}/objectives/{original}/inputs",
            json={
                "database_epoch": epoch,
                "text": instruction,
                "interpretation": "conversation",
                "new_task_settings": {"permission_level": "full", "verification_strategy": "goal"},
            },
            headers=key("follow-up"),
        )
        assert response.status_code == 202, response.text
        row = await settled(http, response.json())
        inputs = (await http.get(f"{ROOT}/objectives/{original}/inputs")).json()["items"]
        if destination is None:
            assert (row["status"], row["reply"]) == ("clarify", question)
            assert [item["text"] for item in inputs] == ["Prepare release notes."]
        else:
            assert (row["status"], row["objective_id"]) == ("delegated", original)
            current = next(item for item in inputs if item["text"] == instruction)
            assert current["execution_settings"] is None
