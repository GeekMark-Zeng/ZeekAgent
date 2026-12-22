"""Only a currently owned observation can change a workspace description."""

import json
import os

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import ROOT, launch, plan
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires built service."
)


def observation(client, folder):
    folder.mkdir()
    (folder / "guide.txt").write_text("Inventory counts", encoding="utf-8")
    text = f'Check the inventory guide in "{folder}".'
    actions = iter(["read", "report", "answer"])

    def reply(data):
        tools = {v["function"]["name"] for v in data.get("tools", [])}
        if "Propose the outcomes" in str(data["messages"]):
            return response(json.dumps(plan(text, folder)))
        if "resolve_task_scope" in tools:
            return response(
                tool="resolve_task_scope",
                name="decide",
                action="keep",
                evidence="",
                write_scope=None,
                release_ids=[],
                question="",
            )
        step = next(actions, None)
        if step == "read":
            return response(tool="read_file", name=step, path="guide.txt")
        if step == "report":
            return response(
                tool="report_to_coordinator",
                name=step,
                kind="result",
                summary="Inventory counts were documented.",
                workspace_purpose="Inventory tracker",
            )
        return response("The inventory guide lists counts.")

    with local_model(route(reply)) as (endpoint, _):
        _, _, task = launch(
            client,
            endpoint,
            folder,
            text,
            harness_mode="standard",
            verification_strategy="standard",
        )
        resource(client, "/runs/" + task["run_id"], FINAL)
    return ROOT + "/workspaces/" + task["workspace_id"] + "/profile"


def suggestion(client, path):
    got = client.get(API + path).raise_for_status()
    review = got.json()
    assert_design_schema("HyperWorkspaceProfileReview", review)
    assert review["state"] == "review_needed", review
    (item,) = review["suggestions"]
    evidence = item["source"]
    body = dict(
        database_epoch=review["database_epoch"],
        decision="accept",
        source_id=evidence["id"],
        source_version=evidence["version"],
        source_digest=evidence["digest"],
    )
    return path + "/suggestions/" + item["id"] + "/decide", body, {"If-Match": got.headers["etag"]}


def test_only_the_user_can_apply_an_observed_workspace_description(tmp_path):
    profile = tmp_path / "profile"
    with native_client(profile) as client:
        path = observation(client, tmp_path / "Stock")
        decision, body, headers = suggestion(client, path)
        assert not resource(client, path)["description"]
        accepted = post(client, decision, body, status=200, headers=headers)
        assert_design_schema("HyperPurposeDecisionReceipt", accepted)
    with native_client(profile) as client:
        result = resource(client, path)
        assert_design_schema("HyperWorkspaceProfileReview", result)
        assert result["state"] == "verified" and result["description"] == "Inventory tracker"
        assert result["verified_source"]["id"] == body["source_id"]
        assert not result["suggestions"]


def test_a_changed_source_is_not_a_workspace_attestation(tmp_path):
    with native_client(tmp_path / "profile") as client:
        path = observation(client, tmp_path / "Stock")
        decision, body, headers = suggestion(client, path)
        post(
            client,
            decision,
            dict(body, source_digest="sha256:" + "0" * 64),
            status=409,
            headers=headers,
        )
        assert not resource(client, path)["description"]


def test_ignore_records_no_new_workspace_revision(tmp_path):
    with native_client(tmp_path / "profile") as client:
        path = observation(client, tmp_path / "Stock")
        decision, body, headers = suggestion(client, path)
        ignored = post(client, decision, dict(body, decision="ignore"), status=200, headers=headers)
        current = resource(client, path)
        assert current["state"] == "unverified" and not current["suggestions"]
        assert ignored["version"] == current["version"] == int(headers["If-Match"].strip('"'))
