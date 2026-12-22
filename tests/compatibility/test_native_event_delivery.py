"""Durable Studio events must identify the committed versions they invalidate."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    provider,
    resource,
)
from tests.compatibility.test_native_coordination import (
    configure,
    install,
    objective,
    plan,
    wait_plan,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)


def receive(stream, stop):
    stream.raise_for_status()
    values = []
    token = None
    for line in stream.iter_lines():
        if line.startswith("id: "):
            token = line[4:]
        if line.startswith("data: "):
            item = json.loads(line[6:])
            assert token and (not values or item["sequence"] > values[-1][1]["sequence"])
            values.append((token, item))
            token = None
            if stop(item):
                return values
    raise AssertionError("The event stream closed before the expected transaction.")


def history(client, run, last=None):
    headers = {"Last-Event-ID": last} if last else {}
    with client.stream(
        "GET", API + "/events?run_id=" + run + "&exclude_deltas=true", headers=headers
    ) as stream:
        result = receive(stream, lambda item: item["type"] == "run.finished")
    assert all(row["run_id"] == run and not row["type"].endswith(".delta") for _, row in result)
    return result


def test_usage_updates_the_same_observation_and_notifies_incremental_history(tmp_path):
    started, release = Event(), Event()

    def answer(_):
        started.set()
        assert release.wait(8)
        return response("Summary")

    with local_model(route(answer)) as (url, _), native_client(tmp_path / "native") as client:
        provider(client, url)
        task = begin(client, "Review the note.")
        path = "/sessions/" + task["session"]["id"]
        try:
            assert started.wait(8)
            before = resource(client, path + "/context")
            assert before["usage"]["source"] == "local_estimate"
        finally:
            release.set()
        assert resource(client, run_path(task), FINAL)["status"] == "succeeded"
        after = resource(client, path + "/context")
        assert after["usage"]["source"] == "provider" and after["usage"]["input_tokens"] == 20
        assert after["version"] > before["version"] and after["id"] == before["id"]
        assert after["input_digest"] == before["input_digest"]
        changes = resource(client, path + "/contexts?after_version=" + str(before["version"]))
        assert changes["items"] == [after]
        assert resource(client, path + "/contexts")["items"] == [after]


def test_context_events_replay_by_cursor_across_restart_without_copying_private_text(tmp_path):
    profile = tmp_path / "native"
    with (
        local_model(route(lambda _: response("Ready."))) as (url, _),
        native_client(profile) as client,
    ):
        provider(client, url)
        task = begin(client, "Prepare private note GULL_53.")
        path = "/sessions/" + task["session"]["id"]
        run = resource(client, run_path(task), FINAL)
        assert run["status"] == "succeeded"
        observed = resource(client, path + "/context")
        events = history(client, run["id"])
        captures = [(token, row) for token, row in events if row["type"] == "context.changed"]
        assert [row["payload"]["reason"] for _, row in captures] == [
            "model_input_observed",
            "usage_observed",
        ]
        for _, row in captures:
            assert_design_schema("ContextEvent", row)
            assert (
                row["session_id"] == task["session"]["id"]
                and row["generation"] == run["generation"]
            )
            assert (
                row["invocation_id"] == observed["invocation_id"]
                and row["attempt_id"] == observed["attempt_id"]
            )
            assert row["payload"]["context_id"] == observed["id"] and "GULL_53" not in str(row)
        assert captures[0][1]["payload"]["source_message_ids"] == observed["message_ids"]
        assert captures[1][1]["payload"]["tokens_after"] == 20
        assert captures[1][1]["payload"]["version"] == observed["version"]
    with native_client(profile) as restored:
        remaining = history(restored, run["id"], captures[0][0])
        assert [row for _, row in remaining] == [
            row for _, row in events[events.index(captures[0]) + 1 :]
        ]


def test_live_coordinator_receipt_announces_its_actual_decision_once(tmp_path):
    text = "Read the inventory policy."
    with (
        local_model(route(lambda _: response(json.dumps(plan(text, "Assets"))))) as (url, _),
        native_client(tmp_path / "native") as client,
    ):
        epoch = install(client, url)
        with client.stream("GET", API + "/events") as stream:
            path = objective(client, epoch, text, key="original")
            goal = wait_plan(client, path)
            assert objective(client, epoch, text, key="original") == path
            (decision,) = resource(client, path + "/context")["items"]
            configure(client, enabled=False)
            seen = receive(stream, lambda item: item["type"] == "hyper.dispatch.changed")
        selected = [row for _, row in seen if row["type"] == "hyper.context.recorded"]
        assert len(selected) == 1
        event = selected[0]
        assert_design_schema("HyperContextEvent", event)
        assert event["job_id"] == decision["job_id"] == goal["planning"]["job_id"]
        assert event["payload"] == dict(
            objective_id=goal["id"],
            decision_id=decision["decision_id"],
            context_epoch=decision["context_epoch"],
        )
        assert text not in str(event)
