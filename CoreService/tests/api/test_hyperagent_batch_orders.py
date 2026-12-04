"""An explicitly issued group of work orders must reach the normal planning and authority gates."""

import json

import httpx2
import pytest

from tests.api.test_hyperagent_conversation_turns import (
    send,
    settled,
    submitted_conversation_schema,
)
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import document, wait_plan, write
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.hyperagent.api.targets import WorkspaceTargetSelection
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application import hyper_conversation, hyper_planning
from zeekagent.modules.storage.internal.persistence.hyperagent import objectives

HEADER = "Assign one work order per workspace and start development in parallel."
SECTIONS = ["River: Implement an offline scheduler.", "Harbor: Build an inventory journal."]
TAIL = "Finally, report the tested deliveries and remaining limitations."
ORDER = "\n\n".join([HEADER, *SECTIONS, TAIL])
CHAT_REPLY = "There are no delivered files to review yet."


def test_named_workspace_heading_does_not_need_a_space_after_a_fullwidth_colon():
    policy = WorkspaceTargetSelection()
    title = "River-2\uff1a\u5b9e\u73b0 scheduler.py"
    assert policy.mentioned("River-2", title, identity=True, alias=True)
    assert not policy.mentioned("River", title, identity=True, alias=True)
    assert not policy.mentioned(
        "River-2", "other/River-2\uff1a\u5b9e\u73b0", identity=True, alias=True
    )


def test_workspace_heading_inside_a_multiline_example_does_not_authorize_an_alias():
    message = "Examples:\n\n~~~text\n\nRiver-2\uff1a\u5b9e\u73b0 scheduler.py\n\n~~~"
    assert not WorkspaceTargetSelection().mentioned("River-2", message, identity=True, alias=True)


def response(payload):
    fields = submitted_conversation_schema(payload)["properties"]
    if "proposals" in fields:
        data = {
            "summary": "Build the scheduler and journal",
            "proposals": [
                {"outcome": section, "workspace_reference": section.split(":")[0]}
                for section in SECTIONS
            ],
            "dependencies": [],
            "source_assignments": [
                {"input_revision": 2, "quote": section, "owner_index": i, "participant_indices": []}
                for i, section in enumerate(SECTIONS)
            ],
        }
    else:
        answer = {"kind": "reply", "text": CHAT_REPLY}
        data = {"decision": answer} if "decision" in fields else answer
    return httpx2.Response(
        200, headers={"Content-Type": "text/event-stream"}, content=json_stream(data).encode()
    )


async def test_batch_order_creates_one_goal_instead_of_reporting_no_files(tmp_path):
    write(tmp_path, document())
    calls = []

    async def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        return response(body)

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        turn = await settled(http, await send(http, epoch, ORDER, "batch-order"))
        assert turn["status"] == "delegated", turn
        plan = (await wait_plan(http, turn["objective_id"], "proposed"))["planning"]["plan"]
        assert {p["workspace_reference"] for p in plan["proposals"]} == {"River", "Harbor"}
        assert calls[0]["messages"][-1]["content"] == ORDER
        assert len((await http.get(ROOT + "/objectives")).json()["items"]) == 1


async def test_retry_of_unstarted_batch_rebinds_exact_sources_and_retains_reporting(
    tmp_path, monkeypatch
):
    write(tmp_path, document())
    app = create_app(
        AppSettings(data_dir=tmp_path),
        model_transport=httpx2.MockTransport(lambda req: response(json.loads(req.content))),
    )
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        with monkeypatch.context() as older:
            for name in ("River", "Harbor"):
                await profile(http, tmp_path / name / "project", name=name)
            older.setattr(
                hyper_planning, "bind_batch_sources", lambda plan, *_: plan, raising=False
            )
            older.setattr(objectives, "report_passages", lambda _: [])
            turn = await settled(http, await send(http, epoch, ORDER, "old-planner"))
            goal = turn["objective_id"]
            blocked = await wait_plan(http, goal, "blocked")
            assert blocked["planning"]["reason"] == "source_input_missing"
        paused = await http.post(
            f"{ROOT}/objectives/{goal}/pause",
            json={"database_epoch": epoch},
            headers={**key("pause-blocked"), "If-Match": f'"{blocked["version"]}"'},
        )
        assert paused.status_code == 202 and paused.json()["intent"] == "paused", paused.text
        version = (await http.get(f"{ROOT}/objectives/{goal}")).json()["version"]
        reply = await http.post(
            f"{ROOT}/objectives/{goal}/resume",
            json={"database_epoch": epoch},
            headers={**key("repair-source-binding"), "If-Match": f'"{version}"'},
        )
        assert reply.status_code == 202 and reply.json()["intent"] == "active", reply.text
        detail = await wait_plan(http, goal, "proposed")
        assert detail["input_revision"] == 1 and detail["synthesis"]["requirements"] == [TAIL]
        entries = (await http.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert {item["text"] for item in entries} == {HEADER, *SECTIONS}
        shared = next(item for item in entries if item["text"] == HEADER)
        assert shared["separate_acceptance"] and len(shared["participants"]) == 2
        for item in entries:
            if item["text"] in SECTIONS:
                assert len(item["participants"]) == 1


@pytest.mark.parametrize(
    "message",
    [
        "Discuss this example only.\n\n" + ORDER,
        "```text\n" + ORDER + "\n```\nWhat do you think?",
        ORDER + "\nDo not dispatch.",
        ORDER.replace("start development in parallel.", "start only after I approve."),
        ORDER + "\nOnly draft the plan for now.",
    ],
)
async def test_quoted_or_withheld_work_orders_remain_conversation(tmp_path, message):
    write(tmp_path, document())
    app = create_app(
        AppSettings(data_dir=tmp_path),
        model_transport=httpx2.MockTransport(lambda req: response(json.loads(req.content))),
    )
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        turn = await settled(http, await send(http, epoch, message, "discuss-orders"))
        assert turn["status"] == "reply" and turn["reply"] == CHAT_REPLY
        assert not (await http.get(ROOT + "/objectives")).json()["items"]


@pytest.mark.parametrize("newer_turn", [False, True], ids=["current-order", "superseded-order"])
async def test_retry_uses_the_original_batch_turn_only_while_it_is_current(
    tmp_path, monkeypatch, newer_turn
):
    write(tmp_path, document())
    app = create_app(
        AppSettings(data_dir=tmp_path),
        model_transport=httpx2.MockTransport(lambda req: response(json.loads(req.content))),
    )
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        with monkeypatch.context() as legacy:
            legacy.setattr(
                hyper_conversation, "explicit_batch_order", lambda _: None, raising=False
            )
            record = await send(http, epoch, ORDER, "original-order")
            first = await settled(http, record)
            assert first["status"] == "reply"
        if newer_turn:
            await settled(
                http, await send(http, epoch, "Thanks.", "later", chat=record["conversation_id"])
            )
        path = f"{ROOT}/conversations/{record['conversation_id']}/turns"
        previous = next(
            t for t in (await http.get(path)).json()["items"] if t["id"] == record["turn_id"]
        )
        assert (previous.get("reason") == "undispatched_work_order") is not newer_turn
        result = await http.post(
            path + "/" + record["turn_id"] + "/retry",
            headers=key("retry-original"),
            json={"database_epoch": epoch},
        )
        if newer_turn:
            assert result.status_code == 409
            assert not (await http.get(ROOT + "/objectives")).json()["items"]
        else:
            assert result.status_code == 202, result.text
            final = await settled(http, record)
            assert final["status"] == "delegated" and final["reply"] == CHAT_REPLY
            assert final["text"] == ORDER and final["id"] == record["turn_id"]
            assert len((await http.get(path)).json()["items"]) == 1
            assert len((await http.get(ROOT + "/objectives")).json()["items"]) == 1
