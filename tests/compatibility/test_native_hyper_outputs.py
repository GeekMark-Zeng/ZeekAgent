"""Real coordinator transport against local models with disjoint output contracts."""

import json
import os

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    dispatch_case,
    launch,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_handoffs import submit
from tests.compatibility.test_native_responses import responses, wire
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)


def select(client, url, mode, *, protocol="openai_chat"):
    definition = {
        "name": "controlled",
        "protocol": protocol,
        "base_url": url,
        "model_profiles": [
            {
                "name": "fixture",
                "context_window_tokens": 1_050_000,
                "max_output_tokens": 128_000,
                "vision": False,
                "tool_calling": mode != "text",
                "structured_output": mode == "schema",
            }
        ],
    }
    if mode == "forced":
        definition["integration_id"] = "chatopenai"
    post(
        client,
        "/providers",
        {"enabled": True, "write_scope": {"scope": "user"}, "definition": definition},
    )
    return configure(client, enabled=True, coordinator_model_ref=MODEL)


def send(client, epoch, text):
    data = {"database_epoch": epoch, "text": text, "interpretation": "conversation"}
    return post(client, ROOT + "/objectives?new_conversation=true", data, status=202)


def settled(client, sent):
    path = ROOT + "/conversations/" + sent["conversation_id"] + "/turns"
    page = wait_for(client, path, lambda item: item["items"][0]["status"] != "pending")
    (turn,) = page["items"]
    assert turn["id"] == sent["turn_id"]
    return turn


def only_result(body, name, *, flat=False):
    (entry,) = body["tools"]
    assert entry["type"] == "function"
    function = entry if flat else entry["function"]
    assert function["name"] == name
    assert function["parameters"]["type"] == "object"
    assert function["parameters"]["additionalProperties"] is False
    assert not function.get("strict")
    assert not body.get("response_format")
    return function["parameters"]


@pytest.mark.parametrize("mode", ["text", "schema", "forced", "tool"])
def test_a_complete_plan_is_bound_once_in_the_offered_format(tmp_path, mode):
    folder = tmp_path / "Project"
    folder.mkdir()
    text = f'Read policy.md in "{folder}".'
    document = plan(text, folder)

    def decide(_):
        if mode in {"text", "schema"}:
            return response(json.dumps(document))
        return response(tool="CurrentPlan", **document)

    with local_model(route(decide)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = select(client, url, mode)
        post(client, "/workspaces", {"root_path": str(folder)})
        path = objective(client, epoch, text)
        current = wait_plan(client, path)
        ((_, _, payload),) = calls
        if mode == "schema":
            assert payload["response_format"]["json_schema"]["name"] == "CurrentPlan"
            assert not payload.get("tools")
        elif mode == "text":
            assert not payload.get("tools") and not payload.get("response_format")
        else:
            spec = only_result(payload, "CurrentPlan")
            assert "input_revision" not in json.dumps(spec)
            if mode == "forced":
                assert payload["tool_choice"]["function"]["name"] == "CurrentPlan"
        assert current["planning"]["status"] == "proposed"
        assert current["work_item_count"] == 1
        assert resource(client, "/sessions")["items"] == []
        job = resource(client, "/jobs/" + current["planning"]["job_id"])
        assert job["result"]["usage"]["total_tokens"] == 25


def test_only_a_follow_up_with_authorized_visible_history_gets_a_history_schema(tmp_path):
    folder = tmp_path / "Team"
    folder.mkdir()
    first = f'Read policy.md in "{folder}".'
    second = "Follow up on this task and check its version."
    decisions = iter([("CurrentPlan", first), ("HistoryPlan", second)])

    def decide(_):
        name, text = next(decisions)
        return response(tool=name, **plan(text, folder))

    with local_model(route(decide)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = select(client, url, "tool")
        post(client, "/workspaces", {"root_path": str(folder)})
        path = objective(client, epoch, first)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        submit(client, path, epoch, second)
        later = wait_plan(client, path)
        assert len(calls) == 2
        assert "input_revision" in json.dumps(only_result(calls[1][2], "HistoryPlan"))
        assert later["planning"]["input_revision"] == 2
        assert later["planning"]["status"] == "proposed"


def test_a_missing_plan_uses_the_actual_responses_call_once_and_counts_both_receipts(tmp_path):
    instruction = "Assign a read-only review of ledger.md."

    def answer(n, _):
        decision = {"kind": "delegate", "authorization": instruction}
        if n > 1:
            decision["plan"] = plan(instruction, "Ledger")
        return wire(n, tool="ConversationDecision", arguments={"decision": decision})

    with (
        local_model(responses(answer)) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = select(client, url, "tool", protocol="openai_responses")
        sent = send(client, epoch, instruction)
        turn = settled(client, sent)
        assert turn["status"] == "delegated"
        assert len(calls) == 2
        for _, _, payload in calls:
            assert "input_revision" not in json.dumps(
                only_result(payload, "ConversationDecision", flat=True)
            )
        nested = [row for row in calls[1][2]["input"] if "call_id" in row]
        assert [(row["type"], row["call_id"]) for row in nested] == [
            ("function_call", "call_1"),
            ("function_call_output", "call_1"),
        ]
        original = json.loads(nested[0]["arguments"])["decision"]
        assert original == {"kind": "delegate", "authorization": instruction}
        assert "plan" in nested[1]["output"].lower()
        (goal,) = resource(client, ROOT + "/objectives")["items"]
        assert goal["id"] == turn["objective_id"]
        detail = wait_plan(client, ROOT + "/objectives/" + goal["id"])
        job = resource(client, "/jobs/" + detail["planning"]["job_id"])
        assert job["result"]["usage"]["total_tokens"] == 2114
        assert resource(client, "/sessions")["items"] == []


@pytest.mark.parametrize(
    "fault", ["changed_quote", "repeated_id", "extra_tool", "second_omission", "switched_format"]
)
def test_a_correction_cannot_change_authority_or_request_another_turn(tmp_path, fault):
    text = "Assign a read-only review of ledger.md."
    count = 0

    def answer(_):
        nonlocal count
        count += 1
        decision = {"kind": "delegate", "authorization": text}
        if count == 1:
            return response(tool="ConversationDecision", decision=decision)
        if fault != "second_omission":
            decision["plan"] = plan(text, "Ledger")
        if fault == "changed_quote":
            decision["authorization"] = "review of ledger.md"
        if fault == "switched_format":
            return response(json.dumps({"decision": decision}))
        name = "call_1" if fault == "repeated_id" else "call_2"
        reply = response(tool="ConversationDecision", name=name, decision=decision)
        if fault == "extra_tool":
            extra = response(tool="read_file", name="call_3", path="ledger.md")
            reply["choices"][0]["message"]["tool_calls"].extend(
                extra["choices"][0]["message"]["tool_calls"]
            )
        return reply

    with local_model(route(answer)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = select(client, url, "tool")
        turn = settled(client, send(client, epoch, text))
        assert len(calls) == 2
        assert turn["status"] in {"failed", "clarify"}
        assert not resource(client, ROOT + "/objectives")["items"]
        assert not resource(client, "/sessions")["items"]


def test_an_unknown_format_correction_is_not_reissued_after_restart(tmp_path):
    text = "Assign a read-only review of ledger.md."

    def answer(n, _):
        if n == 1:
            decision = {"kind": "delegate", "authorization": text}
            return wire(n, tool="ConversationDecision", arguments={"decision": decision})
        return None

    with local_model(responses(answer)) as (url, calls):
        with native_client(tmp_path / "profile") as client:
            epoch = select(client, url, "tool", protocol="openai_responses")
            sent = send(client, epoch, text)
            turn = settled(client, sent)
            assert len(calls) == 2
            assert turn["status"] == "failed" and turn["reason"] == "operation_result_unknown"
        with native_client(tmp_path / "profile") as reopened:
            path = ROOT + f"/conversations/{sent['conversation_id']}/turns/{sent['turn_id']}/retry"
            post(reopened, path, {"database_epoch": epoch}, status=409)
            assert len(calls) == 2
            assert not resource(reopened, ROOT + "/objectives")["items"]


@pytest.mark.parametrize("when", ["initial", "correction"])
def test_removing_the_coordinator_fences_an_in_flight_format_exchange(tmp_path, when):
    text = "Assign a read-only review of ledger.md."

    def answer(n, _):
        if n == (1 if when == "initial" else 2):
            configure(client, coordinator_model_ref=None)
        decision = {"kind": "delegate", "authorization": text}
        if n == 2:
            decision["plan"] = plan(text, "Ledger")
        return wire(n, tool="ConversationDecision", arguments={"decision": decision})

    with (
        local_model(responses(answer)) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = select(client, url, "tool", protocol="openai_responses")
        turn = settled(client, send(client, epoch, text))
        assert resource(client, ROOT)["effective_model_ref"] is None
        assert len(calls) == (1 if when == "initial" else 2)
        assert turn["status"] == "failed"
        assert not resource(client, ROOT + "/objectives")["items"]


@pytest.mark.parametrize(
    "fault", ["another_tool", "mixed", "duplicate", "unrequested", "invented", "forced_text"]
)
def test_nothing_else_confers_permission_to_correct_or_create_a_task(tmp_path, fault):
    text = "Only discuss the ledger." if fault == "unrequested" else "Assign a review of ledger.md."

    def reply(_):
        decision = {
            "kind": "delegate",
            "authorization": "unrelated" if fault == "invented" else text,
        }
        body = response(tool="ConversationDecision", decision=decision)
        message = body["choices"][0]["message"]
        if fault == "another_tool":
            return response(tool="write_file", path="ledger.md", content="Unapproved")
        if fault in {"mixed", "duplicate"}:
            name = "ConversationDecision" if fault == "duplicate" else "write_file"
            second = response(tool=name, name="other", decision=decision)
            message["tool_calls"].extend(second["choices"][0]["message"]["tool_calls"])
        if fault == "forced_text":
            decision["plan"] = plan(text, "Ledger")
            return response(json.dumps({"decision": decision}))
        return body

    with local_model(route(reply)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = select(client, url, "forced" if fault == "forced_text" else "tool")
        turn = settled(client, send(client, epoch, text))
        assert turn["status"] in {"failed", "clarify"}
        assert len(calls) == 1
        assert not resource(client, ROOT + "/objectives")["items"]
        assert not resource(client, "/sessions")["items"]


def test_a_user_requested_review_receives_only_the_structured_advice_channel(tmp_path):
    folder = tmp_path / "Policy"
    folder.mkdir()
    text, _, workspace = dispatch_case(folder)

    def answer(data):
        if "available workspace reports" in str(data["messages"][0]):
            return response(
                tool="HyperReviewAdvice", summary="Signed.", source_numbers=[1], next_steps=[]
            )
        return workspace(data)

    with local_model(route(answer)) as (url, calls), native_client(tmp_path / "profile") as client:
        path, _, task = launch(client, url, folder, text)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        count = len(calls)
        epoch = resource(client, ROOT)["database_epoch"]
        review = submit(client, path, epoch, "/review Check the release.")
        result = wait_for(
            client,
            path + "/reviews/" + review["input_id"],
            lambda i: i["status"] not in ("queued", "running"),
        )
        assert len(calls) == count + 1
        only_result(calls[-1][2], "HyperReviewAdvice")
        assert result["status"] == "answered"
        assert result["analysis"]["source_numbers"] == [1]
