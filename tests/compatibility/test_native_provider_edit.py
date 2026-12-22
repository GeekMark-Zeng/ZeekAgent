"""Studio provider lifecycle through the shipped native HTTP endpoints, without real accounts."""

import copy
import os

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
    wait_job,
)
from tests.compatibility.test_native_runtime import FINAL, messages, response, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def patch(client, model, **fields):
    return client.patch(
        f"{API}/providers/{model['id']}", headers={"If-Match": f'"{model["version"]}"'}, json=fields
    )


def test_discover_edit_restart_and_send_using_the_studio_provider_id(tmp_path):
    """The model editor persists a profile and probes by provider id, not by position or label."""
    name = "example/large-model"
    directory = tmp_path / "profile"

    def serve(method, path, body):
        if method == "GET":
            assert path == "/v1/models"
            return {"data": [{"id": name, "object": "model"}]}
        assert path == "/v1/chat/completions"
        assert body["model"] == name
        assert body["max_completion_tokens"] == 8192
        if "conversation title" in str(body["messages"][0]["content"]):
            return response("Title")
        if "JSON" in str(body["messages"][0]["content"]):
            return response('{"status":"ok"}')
        return response("OK")

    with local_model(serve) as (endpoint, calls):
        with native_client(directory) as client:
            first = provider(client, endpoint)
            path = f"/providers/{first['id']}"
            done = wait_job(client, post(client, path + "/models/discover", {}, status=202))
            assert done["status"] == "succeeded", done
            models = resource(client, path + "/models")
            advertised = [
                item["name"] for item in models["items"] if item.get("kind") == "discovered"
            ]
            assert name in advertised
            definition = copy.deepcopy(first["definition"])
            profile = definition["model_profiles"][0].copy()
            profile.update(name=name, context_window_tokens=65536, max_output_tokens=8192)
            definition["model_profiles"].append(profile)
            changed = patch(client, first, definition=definition).raise_for_status().json()
            assert_design_schema("Provider", changed)
            assert changed["version"] == first["version"] + 1
            assert patch(client, first, enabled=False).status_code == 412
        with native_client(directory) as client:
            stored = resource(client, path)
            assert stored["id"] == first["id"]
            assert stored["version"] == changed["version"]
            names = {item["name"] for item in stored["definition"]["model_profiles"]}
            assert names == {"fixture", name}
            ref = f"{stored['id']}/{name}"
            job = post(client, path + "/tests", {"test_kind": "chat", "model_ref": ref}, status=202)
            result = wait_job(client, job)
            assert result["status"] == "succeeded" and result["result"]["valid"], result
            session = begin(client, "Hello", model_ref=ref)
            assert resource(client, run_path(session), FINAL)["status"] == "succeeded"
            assert messages(client, session)[-1]["content_blocks"][0]["text"] == "OK"
            assert all(req["model"] == name for method, _, req in calls if method == "POST")


def test_cross_provider_probe_does_not_route_to_another_account(tmp_path):
    with (
        local_model(lambda *_: response("NO")) as (first_url, first_calls),
        local_model(lambda *_: response("NO")) as (other_url, other_calls),
        native_client(tmp_path / "profile") as client,
    ):
        first = provider(client, first_url)
        definition = copy.deepcopy(first["definition"])
        definition.update(name="other", base_url=other_url)
        other = post(
            client,
            "/providers",
            {"definition": definition, "enabled": True, "write_scope": {"scope": "user"}},
        )
        payload = {"test_kind": "chat", "model_ref": f"{other['id']}/fixture"}
        reply = client.post(
            f"{API}/providers/{first['id']}/tests",
            headers={"Idempotency-Key": "conflict"},
            json=payload,
        )
        assert reply.status_code in (400, 403, 422)
        assert not first_calls and not other_calls


def test_native_provider_can_be_saved_without_fabricating_an_installed_sdk(tmp_path):
    definition = {
        "name": "offline-bedrock",
        "protocol": "bedrock_converse",
        "integration_id": "chatbedrock",
        "base_url": "http://127.0.0.1:1",
        "bedrock": {"region": "us-west-2"},
        "model_profiles": [],
    }
    with native_client(tmp_path / "profile") as client:
        saved = post(
            client,
            "/providers",
            {"definition": definition, "enabled": False, "write_scope": {"scope": "user"}},
        )
        assert_design_schema("Provider", saved)
        assert saved["definition"].get("sdk_runtime_ref") is None
        assert saved["enabled"] is False


def test_existing_legacy_provider_references_remain_bound_after_an_edit(tmp_path):
    source = "sdk_" + "b" * 64
    definition = {
        "name": "legacy-bedrock",
        "protocol": "bedrock_converse",
        "integration_id": "chatbedrock",
        "base_url": "http://127.0.0.1:1",
        "bedrock": {"region": "us-west-2"},
        "sdk_runtime_ref": source,
        "model_profiles": [],
    }
    profile = tmp_path / "profile"
    with native_client(profile) as client:
        saved = post(
            client,
            "/providers",
            {"definition": definition, "enabled": False, "write_scope": {"scope": "user"}},
        )
    with native_client(profile) as client:
        actual = resource(client, f"/providers/{saved['id']}")
        assert actual["definition"]["sdk_runtime_ref"] == source
        assert patch(
            client, actual, definition={**definition, "sdk_runtime_ref": "untrusted"}
        ).status_code in (400, 422)
        changed = (
            patch(client, actual, definition={**definition, "bedrock": {"region": "eu-west-1"}})
            .raise_for_status()
            .json()
        )
        assert changed["definition"]["sdk_runtime_ref"] == source
        assert changed["enabled"] is False
