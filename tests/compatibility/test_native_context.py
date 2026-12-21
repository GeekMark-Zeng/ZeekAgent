"""Observed requests and future projections have distinct lifetimes."""

import os
import threading

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native build."
)


def test_clearing_while_waiting_for_the_provider_excludes_the_late_answer(tmp_path):
    entered, release = threading.Event(), threading.Event()
    requests = []

    def exchange(data):
        requests.append(data["messages"])
        if len(requests) == 1:
            entered.set()
            assert release.wait(7)
            return response("Old protected answer")
        return response("Second answer")

    with local_model(route(exchange)) as (endpoint, _):
        with native_client(tmp_path / "service") as client:
            provider(client, endpoint)
            first = begin(client, "Old protected question")
            session = "/sessions/" + first["session"]["id"]
            try:
                assert entered.wait(6)
                current = resource(client, session + "/context")
                assert_design_schema("Context", current)
                assert current["kind"] == "observed" and len(current["message_ids"]) == 1
                result = post(
                    client,
                    session + "/context/clear",
                    {"expected_context_version": current["version"]},
                    headers={"If-Match": f'"{current["version"]}"'},
                    status=200,
                )
                assert_design_schema("ContextClearResult", result)
                assert result["effective_at"] == "next_turn"
            finally:
                release.set()
            assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
            assert client.get(API + session + "/context").status_code == 404
            second = post(
                client,
                session + "/turns",
                {
                    "input": {"content_blocks": [{"type": "text", "text": "Second turn"}]},
                    "development_action": "new",
                },
                status=202,
            )
            assert resource(client, "/runs/" + second["run_id"], FINAL)["status"] == "succeeded"
            assert "Old protected" not in str(requests[-1])
            assert "Second turn" in str(requests[-1])
            history = resource(client, session + "/contexts")
            assert_design_schema("ContextHistoryPage", history)
            assert [n["context_epoch"] for n in history["items"]] == [0, 1]
            assert (
                resource(client, "/invocations/" + current["invocation_id"] + "/context") == current
            )


def test_deleted_memory_during_generation_blocks_the_old_reply(tmp_path):
    entered, release = threading.Event(), threading.Event()
    material = []

    def exchange(data):
        material.append(str(data["messages"]))
        entered.set()
        assert release.wait(7)
        return response("Retired answer")

    with local_model(route(exchange)) as (endpoint, _):
        with native_client(tmp_path / "service") as client:
            provider(client, endpoint)
            item = post(
                client,
                "/memories",
                {"content": "Zephyr uses the night schedule.", "category": "preference"},
            )
            first = begin(client, "What is the Zephyr schedule?")
            try:
                assert entered.wait(6)
                assert "night schedule" in material[0]
                ctx = resource(client, "/sessions/" + first["session"]["id"] + "/context")
                assert ctx["memory_ids"] == [item["id"]]
                assert "night schedule" not in str(ctx)
                result = client.delete(
                    API + "/memories/" + item["id"],
                    headers={"If-Match": '"1"', "Idempotency-Key": "retire-memory"},
                )
                assert result.status_code == 204, result.text
            finally:
                release.set()
            run = resource(client, run_path(first), FINAL)
            assert run["status"] == "failed", run
            messages = resource(client, "/sessions/" + first["session"]["id"] + "/messages")
            assert "Retired answer" not in str(messages)
