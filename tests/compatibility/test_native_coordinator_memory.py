"""A coordination decision only carries preference sources authorized for that request."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    ROOT,
    install,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_dialogue import say
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)

PREFERENCE = "Include the dock owner in cargo handoff reports."
CORRECTED = "Identify the receiving team in cargo handoff reports."


def remember(client, epoch):
    saved = post(
        client,
        ROOT + "/objectives",
        dict(database_epoch=epoch, text="Remember for future coordination: " + PREFERENCE),
        status=202,
    )
    (memory,) = resource(client, ROOT + "/memories")["items"]
    assert memory["basis"]["input_id"] == saved["input_id"]
    return memory


def correct(client, epoch, memory):
    return post(
        client,
        ROOT + "/memories/" + memory["id"] + "/revise",
        dict(database_epoch=epoch, content=CORRECTED),
        status=200,
        headers={"If-Match": f'"{memory["version"]}"'},
    )


def references(client, path, receipt):
    data = resource(client, path + "/context/" + receipt["id"] + "/sources")
    assert_design_schema("HyperContextSources", data)
    assert PREFERENCE not in str(data) and CORRECTED not in str(data)
    return [row for row in data["items"] if row["kind"] == "memory"]


@pytest.mark.parametrize("chat", [False, True], ids=["direct", "dialogue"])
def test_preference_receipt_cites_the_actual_revision_until_correction(tmp_path, chat):
    folder = tmp_path / "Cargo"
    folder.mkdir()
    text = f'Inspect cargo handoff reports in "{folder}" and summarize them.'
    seen = []

    def exchange(data):
        seen.append(data["messages"])
        output = plan(text, folder)
        if chat:
            output = {
                "decision": dict(
                    kind="delegate", authorization=text, destination="new", plan=output
                )
            }
        return response(json.dumps(output))

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        post(client, "/workspaces", {"root_path": str(folder)})
        config = resource(client, ROOT)["config_revision"]
        memory = remember(client, epoch)
        if chat:
            turn = say(client, epoch, text)
            assert turn["status"] == "delegated"
            path = ROOT + "/objectives/" + turn["objective_id"]
        else:
            path = objective(client, epoch, text)
            wait_plan(client, path)
        assert len(seen) == 1 and PREFERENCE in str(seen)
        (receipt,) = resource(client, path + "/context")["items"]
        (source,) = references(client, path, receipt)
        assert source["available"] and source["included"]
        assert source["resource_id"] == memory["id"] and source["version"] == memory["version"]
        assert source["policy_revision"] == config
        for field in ("input_id", "input_revision", "input_digest"):
            assert source[field] == memory["basis"][field]
        correct(client, epoch, memory)
        (obsolete,) = references(client, path, receipt)
        assert not obsolete["available"]
        assert obsolete["digest"] == source["digest"] and len(seen) == 1


def test_correction_before_delivery_replaces_only_the_obsolete_plan(tmp_path):
    entered, release = Event(), Event()
    text = "Prepare the cargo handoff report."
    seen = []

    def exchange(data):
        seen.append(str(data["messages"]))
        if len(seen) == 1:
            entered.set()
            assert release.wait(8)
        output = plan(text, "Cargo")
        output["summary"] = "Current" if CORRECTED in seen[-1] else "Obsolete"
        return response(json.dumps(output))

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        memory = remember(client, epoch)
        path = objective(client, epoch, text)
        try:
            assert entered.wait(8) and PREFERENCE in seen[0]
            (first,) = resource(client, path + "/context")["items"]
            replacement = correct(client, epoch, memory)
        finally:
            release.set()
        done = wait_plan(client, path)
        assert done["planning"]["status"] == "proposed", done["planning"].get("reason")
        assert done["planning"]["job_id"] != first["job_id"]
        assert done["planning"]["plan"]["summary"] == "Current"
        assert len(seen) == 2 and CORRECTED in seen[1] and PREFERENCE not in seen[1]
        old = resource(client, "/jobs/" + first["job_id"])
        assert old["result"]["reason"] == "coordination_memory_changed"
        assert old["result"]["usage"]["total_tokens"] == 25
        current, original = resource(client, path + "/context")["items"]
        assert first == original
        assert not references(client, path, first)[0]["available"]
        assert references(client, path, current)[0]["resource_id"] == replacement["id"]


@pytest.mark.parametrize("stop", ["unknown", "route", "superseded"])
def test_corrected_preferences_do_not_transfer_authority_to_a_different_plan(tmp_path, stop):
    from tests.compatibility.test_native_coordination import configure

    text = "Prepare the cargo handoff report."
    entered, release = Event(), Event()
    seen = []

    def exchange(data):
        seen.append(str(data["messages"]))
        entered.set()
        assert release.wait(8)
        if stop == "unknown":
            return None
        return response(json.dumps(plan(text, "Cargo")))

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = install(client, url)
        memory = remember(client, epoch)
        path = objective(client, epoch, text)
        try:
            assert entered.wait(8) and PREFERENCE in seen[0]
            (decision,) = resource(client, path + "/context")["items"]
            correct(client, epoch, memory)
            if stop == "route":
                configure(client, coordinator_model_ref=None)
            elif stop == "superseded":
                goal = resource(client, path)
                post(
                    client,
                    path + "/stop",
                    {"database_epoch": epoch},
                    status=202,
                    headers={"If-Match": f'"{goal["version"]}"'},
                )
        finally:
            release.set()
        old = wait_for(
            client,
            "/jobs/" + decision["job_id"],
            lambda j: j["status"] not in ("running", "queued"),
        )
        assert len(seen) == 1
        assert old["status"] == ("recovery_required" if stop == "unknown" else "failed")
        goal = resource(client, path)
        assert goal["work_item_count"] == 0
        assert goal["planning"]["job_id"] == decision["job_id"]
        assert len(resource(client, path + "/context")["items"]) == 1
