"""Coordination context lifetime through the public API."""

import hashlib
import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    install,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_handoffs import submit
from tests.compatibility.test_native_provider_edit import patch
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native service."
)


def test_clear_rotates_context_and_rebuilds_one_live_planning_decision(tmp_path):
    original = "Review both inventory snapshots and find conflicts."
    entered, release = Event(), Event()
    seen = []

    def exchange(data):
        seen.append(data["messages"])
        if len(seen) == 1:
            entered.set()
            assert release.wait(8)
        return response(json.dumps(plan(original, "Inventory")))

    with local_model(route(exchange)) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint)
            path = objective(client, epoch, original)
            try:
                assert entered.wait(5)
                before = resource(client, path)
                url = path + "/context"
                view = client.get(API + url).raise_for_status()
                assert_design_schema("HyperObjectiveContext", view.json())
                (first,) = view.json()["items"]
                assert first["job_id"] == before["planning"]["job_id"]
                key = url + "/" + first["id"]
                sources = resource(client, key + "/sources")
                assert_design_schema("HyperContextSources", sources)
                (source,) = sources["items"]
                digest = "sha256:" + hashlib.sha256(json.dumps(original).encode()).hexdigest()
                assert source["digest"] == digest and source["included"] and source["available"]
                assert original not in str(sources)
                passages = key + "/inputs/" + source["resource_id"] + "/passages"
                parts = resource(client, passages)
                assert_design_schema("HyperContextInputPassages", parts)
                assert parts["items"] == [{"text": original, "start": 0, "end": len(original)}]
                headers = {"If-Match": view.headers["ETag"]}

                def clear(name, status):
                    return post(
                        client,
                        url + "/clear",
                        {"database_epoch": epoch},
                        key=name,
                        status=status,
                        headers=headers,
                    )

                receipt = clear("clear", 200)
                assert_design_schema("HyperContextClearReceipt", receipt)
                assert receipt["context_epoch"] == 2 and receipt["restarted_decisions"] == 1
                assert clear("clear", 200) == receipt
                clear("again", 412)
            finally:
                release.set()
            after = wait_plan(client, path)
            assert after["planning"]["status"] == "proposed", after
            assert after["control_epoch"] == before["control_epoch"]
            assert after["input_revision"] == before["input_revision"] == 1
            current = resource(client, url)
            assert [r["context_epoch"] for r in current["items"]] == [2, 1]
            assert resource(client, passages) == parts and len(seen) == 2
            assert all(original in str(messages) for messages in seen)
        with native_client(tmp_path / "profile") as client:
            assert resource(client, url) == current
            assert resource(client, passages) == parts


def test_clear_excludes_a_later_non_planning_question_from_the_next_request(tmp_path):
    first = "Prepare the inventory plan."
    question = "/review Check the private record from the earlier discussion."
    later = "Review the updated inventory."

    def decide(data):
        message = json.loads(data["messages"][-1]["content"])["message"]
        return response(json.dumps(plan(message, "Inventory")))

    with local_model(route(decide)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        path = objective(client, epoch, first)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        data = submit(client, path, epoch, question)
        assert data["input_revision"] == 2 and resource(client, path)["input_revision"] == 1
        current = client.get(API + path + "/context").raise_for_status()
        post(
            client,
            path + "/context/clear",
            {"database_epoch": epoch},
            headers={"If-Match": current.headers["etag"]},
            status=200,
        )
        submit(client, path, epoch, later)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        assert len(calls) == 2
        assert question not in str(calls[-1][2]) and first not in str(calls[-1][2])
        latest = resource(client, path + "/context")["items"][0]
        assert latest["source_count"] == 1
        assert resource(client, path + "/inputs")["items"][1]["text"] == question


def test_old_context_is_not_attached_to_a_new_objective(tmp_path):
    first = "Inspect the first manifest."
    second = "Inspect the second manifest."
    with local_model(
        route(
            lambda data: response(
                json.dumps(plan(first if first in str(data) else second, "Inventory"))
            )
        )
    ) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint)
            one = objective(client, epoch, first)
            wait_plan(client, one)
            other = objective(client, epoch, second)
            wait_plan(client, other)
            receipt = resource(client, one + "/context")["items"][0]["id"]
            assert client.get(API + other + "/context/" + receipt + "/sources").status_code == 404


def replace_route(client, model, endpoint):
    definition = {**model["definition"], "base_url": endpoint}
    patch(client, model, definition=definition).raise_for_status()
    configure(client, coordinator_model_ref=MODEL)


def test_prior_instructions_match_the_recorded_passages_and_ignore_local_questions(tmp_path):
    first = "Inspect the first inventory. " + "Inventory " * 210 + "Private appendix."
    question = "/review Compare the confidential ledger entries."
    later = "Check the revised inventory."

    def decide(data):
        message = json.loads(data["messages"][-1]["content"])["message"]
        return response(json.dumps(plan(message, "Inventory")))

    with local_model(route(decide)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        path = objective(client, epoch, first)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        submit(client, path, epoch, question)
        submit(client, path, epoch, later)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        payload = calls[-1][2]
        request = json.loads(payload["messages"][-1]["content"])
        assert request["recent_instructions"] == [first[:2048]]
        assert "Private appendix" not in str(payload)
        receipt = resource(client, path + "/context")["items"][0]
        assert receipt["source_count"] == 2
        base = path + "/context/" + receipt["id"]
        old = next(
            row for row in resource(client, base + "/sources")["items"] if row["version"] == 1
        )
        parts = resource(client, base + "/inputs/" + old["input_id"] + "/passages")
        assert [part["text"] for part in parts["items"]] == request["recent_instructions"]


def test_an_updated_endpoint_cannot_read_prior_instructions_or_the_original_title(tmp_path):
    first = "Analyze the private inventory figures for the East region."
    later = "Check the totals in the updated report."

    def decide(data):
        message = json.loads(data["messages"][-1]["content"])["message"]
        return response(json.dumps(plan(message, "Inventory")))

    with (
        local_model(route(decide)) as (old, _),
        local_model(route(decide)) as (new, calls),
        native_client(tmp_path / "profile") as client,
    ):
        model = provider(client, old, tools=True)
        epoch = configure(client, enabled=True, coordinator_model_ref=MODEL)
        path = objective(client, epoch, first)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        replace_route(client, model, new)
        submit(client, path, epoch, later)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        ((_, _, payload),) = calls
        assert first not in str(payload) and later in str(payload)
        assert payload["tools"][0]["function"]["name"] == "CurrentPlan"
        assert resource(client, path + "/context")["items"][0]["source_count"] == 1


def chat(client, epoch, where, text):
    data = {"database_epoch": epoch, "text": text, "interpretation": "conversation"}
    sent = post(client, where, data, status=202)
    path = ROOT + "/conversations/" + sent["conversation_id"] + "/turns"
    turns = wait_for(
        client, path, lambda page: all(row["status"] != "pending" for row in page["items"])
    )
    current = next(row for row in turns["items"] if row["id"] == sent["turn_id"])
    assert current["status"] == "reply"
    return sent["conversation_id"]


def test_restarted_chat_shares_its_transcript_only_with_the_original_route(tmp_path):
    first = "Remember our discussion of the original inventory figures."
    reply = "Those figures were private."
    profile = tmp_path / "profile"

    def answer(_):
        return response(json.dumps({"decision": {"kind": "reply", "text": reply}}))

    with local_model(route(answer)) as (old, sent), local_model(route(answer)) as (new, received):
        with native_client(profile) as client:
            model = provider(client, old)
            epoch = configure(client, enabled=True, coordinator_model_ref=MODEL)
            cid = chat(client, epoch, ROOT + "/objectives?new_conversation=true", first)
        with native_client(profile) as client:
            target = ROOT + "/objectives?conversation_id=" + cid
            chat(client, epoch, target, "What did we discuss?")
            assert first in str(sent[1][2]) and reply in str(sent[1][2])
            replace_route(client, model, new)
            chat(client, epoch, target, "What can we do today?")
            ((_, _, payload),) = received
            assert first not in str(payload) and reply not in str(payload)
            page = resource(client, ROOT + "/conversations/" + cid + "/turns")
            assert len(page["items"]) == 3


def test_chat_without_a_selected_objective_does_not_receive_its_private_discussion(tmp_path):
    first = "Prepare the inventory plan."
    detail = "Explain the discrepancy for the East region."
    reply = "Some inventory was returned."

    def answer(data):
        if first == json.loads(data["messages"][-1]["content"])["message"]:
            return response(json.dumps(plan(first, "Inventory")))
        return response(json.dumps({"decision": {"kind": "reply", "text": reply}}))

    with local_model(route(answer)) as (url, calls), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        path = objective(client, epoch, first)
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        cid = chat(client, epoch, path + "/inputs", detail)
        chat(client, epoch, ROOT + "/objectives?conversation_id=" + cid, "Any other ideas?")
        assert detail not in str(calls[-1][2]) and reply not in str(calls[-1][2])
