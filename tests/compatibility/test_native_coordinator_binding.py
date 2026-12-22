"""Explicit coordination remembers provider identity through edits and restarts."""

import os

import pytest

from tests.compatibility.native_service import API, local_model, native_client, provider, resource
from tests.compatibility.test_native_coordination import ROOT, configure
from tests.compatibility.test_native_provider_edit import patch

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)
MODEL = "controlled/fixture"


def test_an_unconfigured_coordinator_explains_why_no_model_is_selected(tmp_path):
    with native_client(tmp_path) as client:
        status = resource(client, ROOT)
        assert status.get("model_reason") == "model_not_configured"
        assert status["effective_model_ref"] is None


def test_disable_keeps_the_explicit_selection_but_clears_the_effective_model(tmp_path):
    with native_client(tmp_path) as client:
        current = provider(client, "http://127.0.0.1:47842/v1")
        configure(client, enabled=True, coordinator_model_ref=MODEL)
        patch(client, current, enabled=False).raise_for_status()
        status = resource(client, ROOT)
        assert status["coordinator_model_ref"] == MODEL
        assert status["effective_model_ref"] is None
        assert status["model_status"] == "unavailable" and status.get("model_reason")


def test_replacement_at_the_same_name_needs_a_deliberate_reselection(tmp_path):
    with native_client(tmp_path) as client:
        current = provider(client, "http://127.0.0.1:47842/v1")
        configure(client, enabled=True, coordinator_model_ref=MODEL)
        client.delete(
            f"{API}/providers/{current['id']}",
            headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "remove"},
        ).raise_for_status()
        second = provider(client, "http://127.0.0.1:47843/v1")
        assert current["id"] != second["id"]
    with native_client(tmp_path) as client:
        status = resource(client, ROOT)
        assert status["effective_model_ref"] is None
        assert status["model_reason"] == "coordinator_binding_changed"
        configure(client, enabled=True)
        assert resource(client, ROOT)["model_status"] == "unavailable"
        configure(client, coordinator_model_ref=MODEL)
        assert resource(client, ROOT)["effective_model_ref"] == MODEL


def test_an_alias_replacement_cannot_receive_the_next_coordination_request(tmp_path):
    from tests.compatibility.test_native_runtime import response, route

    with (
        local_model(route(lambda _: response("hello"))) as (endpoint, calls),
        native_client(tmp_path) as client,
    ):
        selected = provider(client, "http://127.0.0.1:47842/v1")
        epoch = configure(client, enabled=True, coordinator_model_ref=MODEL)
        client.delete(
            f"{API}/providers/{selected['id']}",
            headers={"If-Match": f'"{selected["version"]}"', "Idempotency-Key": "replace"},
        ).raise_for_status()
        provider(client, endpoint)
        reply = client.post(
            API + ROOT + "/objectives?new_conversation=true",
            headers={"Idempotency-Key": "message"},
            json={
                "database_epoch": epoch,
                "interpretation": "conversation",
                "text": "Summarize the current plan.",
            },
        )
        assert reply.status_code == 503, reply.status_code
        assert reply.json()["error"]["details"]["reason"] == "coordinator_binding_changed"
    assert not calls
