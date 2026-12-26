"""Web limits are chosen by the user and frozen when a turn is admitted."""

import json
import time

import pytest
import yaml

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_runtime import pytestmark as pytestmark


def configure(directory, limits):
    directory.mkdir(exist_ok=True, parents=True)
    path = directory / "config.yaml"
    document = yaml.safe_load(path.read_text("utf-8")) if path.is_file() else {}
    document.setdefault("settings", {})["web"] = limits
    path.write_text(json.dumps(document), encoding="utf-8")


def fetch(tmp_path, limits, *, project=None, redirect=False, update=None, oversized=False):
    turns = []

    def model(body):
        if scope := _scope_request(body):
            return scope
        turns.append(body)
        if len(turns) == 1:
            return response(tool="search_tools", query="web_fetch", load=True, name="discover")
        if len(turns) == 2:
            return response(tool="web_fetch", url=endpoint, allow_private=True, name="inspect")
        return response("Done.")

    chat = route(model)

    def serve(method, path, data):
        if method == "GET":
            if redirect:
                return 302, b"", "text/plain", {"Location": "/other"}
            return 200, b"sample text", "text/plain"
        return chat(method, path, data)

    root = tmp_path / "profile"
    with local_model(serve) as (endpoint, observed), native_client(root) as client:
        provider(client, endpoint, tools=True)
        configure(root, limits)
        started = begin(client, "Read the reviewed page.", project, harness_mode="standard")
        path = run_path(started)
        waiting = resource(client, path, FINAL)
        if oversized:
            assert waiting["status"] == "succeeded"
            assert not any(method == "GET" for method, _, _ in observed)
            assert not any(
                op["normalized_action"].get("adapter") == "web_fetch"
                for op in resource(client, path + "/operations")["items"]
            )
            return turns[-1]["messages"]
        assert waiting["status"] == "waiting_approval", waiting.get("reason")
        assert not any(method == "GET" for method, _, _ in observed)
        (approval,) = waiting["pending_approval_ids"]
        ticket = resource(client, "/approvals/" + approval)
        if update is not None:
            configure(root, update)
            resource(client, "/service/settings")
        post(
            client,
            "/approvals/" + approval + "/decisions",
            {
                "decision": "approve",
                "grant_scope": "none",
                "expected_version": ticket["version"],
                "action_digest": ticket["action_digest"],
            },
            status=200,
            headers={"If-Match": f'"{ticket["version"]}"'},
        )
        deadline = time.monotonic() + 8
        while True:
            result = resource(client, path, FINAL)
            if result["status"] != "waiting_approval" or set(result["pending_approval_ids"]) - {
                approval
            }:
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert result["status"] == "succeeded", result["status"]
        assert [url for method, url, _ in observed if method == "GET"] == ["/v1"]
        (op,) = [
            op
            for op in resource(client, path + "/operations")["items"]
            if op["normalized_action"].get("adapter") == "web_fetch"
        ]
        return op


@pytest.mark.parametrize("workspace", [False, True])
def test_user_preview_length_is_frozen_before_approval(tmp_path, workspace):
    project = None
    if workspace:
        project = tmp_path / "project"
        configure(project / ".zeek", {"preview_chars": 64})
    op = fetch(tmp_path, {"preview_chars": 6}, project=project, update={"preview_chars": 80})
    assert op["status"] == "succeeded"
    assert op["result"]["text"] == "sample" and op["result"]["truncated"] is True
    assert op["result"]["artifact_id"]


def test_a_short_response_budget_rejects_an_oversized_page_without_publishing_an_artifact(tmp_path):
    op = fetch(tmp_path, {"max_response_bytes": 4})
    assert op["status"] == "failed"
    assert "size limit" in op["result"]["error"] and "artifact_id" not in op["result"]


def test_zero_redirects_cannot_request_approval_for_a_second_hop(tmp_path):
    op = fetch(tmp_path, {"max_redirects": 0}, redirect=True)
    assert op["result"]["status_code"] == 302


def test_a_large_historical_budget_blocks_only_web_reads_and_explains_the_limit(tmp_path):
    messages = fetch(tmp_path, {"max_response_bytes": 17 * 1024 * 1024}, oversized=True)
    assert any(
        "16 MiB" in str(message["content"]) for message in messages if message["role"] == "tool"
    )


@pytest.mark.parametrize(
    "bad", [{"preview_chars": 0}, {"max_redirects": 11}, {"max_response_bytes": False}]
)
def test_a_malformed_user_web_limit_cannot_be_silently_ignored(tmp_path, bad):
    with native_client(tmp_path / "profile") as client:
        configure(tmp_path / "profile", bad)
        assert client.get(API + "/service/settings").status_code == 422
