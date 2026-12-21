"""Coordination context lifetime through the public API."""

import hashlib
import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import install, objective, plan, wait_plan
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
