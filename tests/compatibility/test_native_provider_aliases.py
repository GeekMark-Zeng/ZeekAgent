"""Legacy service references stay bound to exactly one visible provider and raw model name."""

import os
import secrets

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)
MODEL = "family/model%2fplain"


def install(client, endpoint, name, *, workspace=None, enabled=True):
    return post(
        client,
        "/providers",
        {
            "definition": {
                "name": name,
                "protocol": "openai_chat",
                "base_url": endpoint,
                "model_profiles": [
                    {
                        "name": MODEL,
                        "context_window_tokens": 1050000,
                        "max_output_tokens": 128000,
                        "vision": False,
                        "tool_calling": False,
                        "structured_output": False,
                    }
                ],
            },
            "enabled": enabled,
            "write_scope": {"scope": "workspace", "workspace_id": workspace}
            if workspace
            else {"scope": "user"},
        },
    )


@pytest.mark.parametrize("name", ["North lab", "North%20lab"])
def test_alias_preserves_original_reference_and_raw_model_id(tmp_path, name):
    reference = f"{name}/{MODEL}"
    with (
        local_model(route(lambda _: response("Ready."))) as (endpoint, seen),
        native_client(tmp_path / "native") as client,
    ):
        install(client, endpoint, "North lab")
        first = begin(client, "Hello", model_ref=reference)
        path = run_path(first)
        assert resource(client, path, FINAL)["status"] == "succeeded"
        session = "/sessions/" + first["session"]["id"]
        assert resource(client, session)["model_ref"] == reference
        assert resource(client, session + "/context")["model_ref"] == reference
        assert seen and all(body["model"] == MODEL for _, _, body in seen)


def submit(client, name, workspace=None):
    return client.post(
        API + "/sessions",
        headers={"Idempotency-Key": secrets.token_hex(16)},
        json={
            "input": {"content_blocks": [{"type": "text", "text": "Hello"}]},
            "model_ref": f"{name}/{MODEL}",
            "workspace_id": workspace,
            "permission_level": "workspace_readonly",
            "execution_mode": "trusted_local",
        },
    )


@pytest.mark.parametrize("key", ["North%2520lab", "North%2Flab", "North%XXlab", "North%20lab"])
def test_ambiguous_or_malformed_alias_never_selects_another_target(tmp_path, key):
    with (
        local_model(route(lambda _: response("Unexpected"))) as (endpoint, first),
        local_model(route(lambda _: response("Unexpected"))) as (other, second),
        native_client(tmp_path / "native") as client,
    ):
        install(client, endpoint, "North lab")
        install(client, other, "North%20lab")
        denied = submit(client, key)
        assert denied.status_code == (409 if key == "North%20lab" else 422)
        assert not resource(client, "/sessions")["items"]
        assert not first and not second


@pytest.mark.parametrize("enabled", [True, False])
def test_encoded_workspace_alias_keeps_local_precedence_even_when_disabled(tmp_path, enabled):
    folder = tmp_path / "workspace"
    folder.mkdir()
    with (
        local_model(route(lambda _: response("Unexpected"))) as (endpoint, personal),
        local_model(route(lambda _: response("Ready."))) as (other, local),
        native_client(tmp_path / "native") as client,
    ):
        owner = post(client, "/workspaces", {"root_path": str(folder)})["id"]
        install(client, endpoint, "North lab")
        install(client, other, "North lab", workspace=owner, enabled=enabled)
        reply = submit(client, "North%20lab", owner)
        if enabled:
            assert reply.status_code == 201, reply.json()
            assert resource(client, run_path(reply.json()), FINAL)["status"] == "succeeded"
            assert local
        else:
            assert reply.status_code == 503
            assert not local
        assert not personal
