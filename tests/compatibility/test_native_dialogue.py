"""Dialogue routing and execution stay attached to the user's chosen goal."""

import json
import os
import time

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import MODEL, ROOT, install, plan, wait_for
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires built service."
)


def say(client, epoch, text, *, chat=None, goal=None, preferences=None):
    dest = ROOT + "/objectives"
    if goal:
        dest += f"/{goal}/inputs"
    elif chat:
        dest += "?conversation_id=" + chat
    else:
        dest += "?new_conversation=true"
    body = dict(database_epoch=epoch, text=text, interpretation="conversation")
    if preferences:
        body["new_task_settings"] = preferences
    started = post(client, dest, body, status=202)
    activity = ROOT + "/conversations/" + started["conversation_id"] + "/turns"

    def current(page):
        return next((t for t in page["items"] if t["id"] == started["turn_id"]), {})

    turns = wait_for(
        client, activity, lambda page: current(page).get("status") not in (None, "pending")
    )
    assert_design_schema("HyperConversationTurnPage", turns)
    return current(turns)


def resolved_order(client, turn):
    assert turn["status"] == "delegated", turn
    target = ROOT + "/objectives/" + turn["objective_id"]
    wait_for(client, target, lambda item: item["closure"] == "completed", seconds=14)
    tickets = resource(client, ROOT + "/tasks?objective_id=" + turn["objective_id"])
    assert len(tickets["items"]) == 1, [(v["state"], v["input_revision"]) for v in tickets["items"]]
    task = resource(client, ROOT + "/tasks/" + tickets["items"][0]["id"])
    assert_design_schema("HyperTaskDetail", task)
    return task


def dialogue(folder):
    issued = []

    def reply(data):
        system = str(data["messages"][0]["content"])
        last = data["messages"][-1]
        if "You are HyperAgent" in system:
            content = last["content"]
            current = json.loads(content if isinstance(content, str) else content[0]["text"])[
                "message"
            ]
            if current == "Hello":
                return response(
                    json.dumps({"decision": {"kind": "reply", "text": "Hello, how can I help?"}})
                )
            if current == "Continue":
                return response(
                    json.dumps({"decision": {"kind": "clarify", "text": "Which task do you mean?"}})
                )
            new = "separate" in current or not issued
            issued.append(current)
            return response(
                json.dumps(
                    {
                        "decision": {
                            "kind": "delegate",
                            "authorization": current,
                            "destination": "new" if new else "current",
                            "plan": plan(current, folder),
                        }
                    }
                )
            )
        if reviewer(data):
            if last["role"] != "tool":
                return response(tool="read_file", name="inspect", path="guide.txt")
            checks = assignment(data)["assigned"]
            return response(
                tool="submit_verification",
                name="verify",
                observations=[
                    dict(
                        criterion_id=r["criterion_id"],
                        finding="Inventory is public.",
                        citations=[{"path": "guide.txt", "quote": "Inventory is public."}],
                    )
                    for r in checks
                ],
            )
        if last["role"] != "tool":
            offered = {entry["function"]["name"] for entry in data["tools"]}
            return response(
                tool="read_file" if "read_file" in offered else "read",
                name="guide",
                path="guide.txt",
            )
        return response("The inventory rules are public.")

    return reply, issued


@pytest.mark.parametrize("mode", ["standard", "sim"])
def test_five_turn_dialogue_preserves_the_existing_task_until_explicit_separation(tmp_path, mode):
    folder = tmp_path / "Stock"
    folder.mkdir()
    (folder / "guide.txt").write_text("Inventory is public.", encoding="utf-8")
    handler, issued = dialogue(folder)
    defaults = dict(
        model_ref=MODEL,
        permission_level="workspace_full",
        verification_strategy="standard",
        harness_mode=mode,
    )
    other = dict(defaults, permission_level="workspace_readonly", verification_strategy="goal")
    with (
        local_model(route(handler)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = install(client, endpoint, dispatch=True)
        post(client, "/workspaces", {"root_path": str(folder)})
        hello = say(client, epoch, "Hello")
        assert hello["status"] == "reply", hello
        chat = hello["conversation_id"]
        first = say(
            client,
            epoch,
            f'Inspect guide.txt in "{folder}" and summarize it.',
            chat=chat,
            preferences=defaults,
        )
        base = resolved_order(client, first)
        goal = first["objective_id"]
        follow = say(
            client,
            epoch,
            "Follow up on the current task and check the inventory wording.",
            goal=goal,
            preferences=other,
        )
        assert follow["objective_id"] == goal
        updated = resolved_order(client, follow)
        for key in ("id", "session_id", "development_id", "run_permission", "requested_settings"):
            assert base[key] == updated[key], (key, base.get(key), updated.get(key))
        assert updated["run_id"] != base["run_id"]
        accepted = resource(client, ROOT + "/objectives/" + goal + "/requirements")
        assert len(accepted["items"]) == 2
        assert updated["execution"]["harness_mode"] == mode
        if mode == "standard":
            assert {row["evidence"]["run_id"] for row in accepted["items"]} == {updated["run_id"]}
        else:
            assert all(not row.get("evidence") for row in accepted["items"])
            assert updated["execution"]["delivery"]["verification_status"] == "not_applicable"
        assert updated["execution"]["verification_strategy"] == "standard"
        assert updated["run_permission"] == "workspace_full"
        path = ROOT + "/tasks/" + updated["id"]
        instructions = resource(client, path + "/instructions?include_replies=true")
        assert {i["source_input_id"] for i in instructions["items"]} == {
            first["input_id"],
            follow["input_id"],
        }
        clarify = say(client, epoch, "Continue", goal=goal, preferences=other)
        assert clarify["status"] == "clarify"
        assert len(resource(client, ROOT + "/objectives")["items"]) == 1
        new = say(
            client,
            epoch,
            f'Start a separate task to check guide.txt in "{folder}".',
            goal=goal,
            preferences=other,
        )
        assert new["objective_id"] != goal
        fresh = resolved_order(client, new)
        assert fresh["execution"]["verification_strategy"] == "goal"
        assert fresh["execution"]["harness_mode"] == "standard"
        assert fresh["execution"]["delivery"]["verification_status"] == "completed"
        assert fresh["run_permission"] == "workspace_readonly"
        assert resource(client, path)["run_id"] == updated["run_id"]
        assert len(resource(client, ROOT + "/objectives")["items"]) == 2
        assert len(resource(client, ROOT + "/tasks")["items"]) == 2
        assert len(issued) == 3
        before = len(calls)
        time.sleep(0.1)
        assert len(calls) == before
