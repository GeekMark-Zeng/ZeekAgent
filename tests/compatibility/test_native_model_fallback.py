"""Offline parity probes for explicitly configured model fallback."""

import json
import os
import threading
import time

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.test_native_provider_edit import patch
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)


def profile(name, **fields):
    return {
        "name": name,
        "context_window_tokens": 1_050_000,
        "max_output_tokens": 128_000,
        "vision": False,
        "tool_calling": False,
        "structured_output": False,
        **fields,
    }


def configure(
    client, endpoint, profiles=None, fallbacks=None, name="controlled", owner=None, **vendor
):
    return post(
        client,
        "/providers",
        {
            "definition": {
                "name": name,
                "protocol": "openai_chat",
                "base_url": endpoint,
                "model_profiles": profiles or [profile("fixture"), profile("reserve")],
                "fallback_model_refs": fallbacks
                if fallbacks is not None
                else ["controlled/reserve"],
                **vendor,
            },
            "enabled": True,
            "write_scope": {"scope": "workspace", "workspace_id": owner}
            if owner
            else {"scope": "user"},
        },
    )


def limited(delay="0"):
    return 429, b"{}", "application/json", {"Retry-After": delay}


def test_rate_limit_uses_configured_fallback_before_repeating_the_same_model(tmp_path):
    attempted = []

    def answer(body):
        attempted.append(body["model"])
        if body["model"] == "fixture":
            return limited()
        return response("Ready.")

    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "native") as client:
        configure(client, endpoint)
        first = begin(client, "Hello")
        result = resource(client, run_path(first), FINAL)
        session = "/sessions/" + first["session"]["id"]
        assert resource(client, session)["model_ref"] == "controlled/fixture"
        context = resource(client, session + "/context")
        metrics = resource(client, run_path(first) + "/metrics")
        attempts = resource(client, run_path(first) + "/attempts")["items"]
    assert attempted == ["fixture", "reserve"]
    assert result["status"] == "succeeded"
    assert context["model_ref"] == "controlled/reserve"
    assert result["usage"]["total_tokens"] is None
    assert metrics["partial_usage"]["total_tokens"] == {"known_sum": 25, "reported_requests": 1}
    assert {
        (item["model_ref"], item["status"]) for item in attempts if item["kind"] == "model"
    } == {("controlled/fixture", "failed"), ("controlled/reserve", "succeeded")}


def test_fallback_keeps_explicit_effort_and_the_exact_approved_tool_input(tmp_path):
    attempted = []

    def answer(body):
        attempted.append(body)
        return limited() if len(attempted) == 1 else response("Ready.")

    def model(name, **fields):
        return profile(
            name,
            **{
                "tool_calling": True,
                "reasoning": True,
                "reasoning_effort_levels": ["low", "high"],
                "reasoning_effort": "low",
                **fields,
            },
        )

    models = [
        model("fixture"),
        model("tool-free", tool_calling=False),
        model("small", context_window_tokens=128_001),
        model("short", max_output_tokens=127_999),
        model("limited", reasoning_effort_levels=["low"]),
        model("reserve"),
    ]
    with local_model(route(answer)) as (endpoint, _), native_client(tmp_path / "native") as client:
        primary = configure(client, endpoint, models, ["controlled/" + m["name"] for m in models])
        first = begin(
            client,
            "Hello",
            model_ref=primary["id"] + "/fixture",
            reasoning_effort="high",
            harness_mode="standard",
        )
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
    assert [m["model"] for m in attempted] == ["fixture", "reserve"]
    assert attempted[0]["tools"] and attempted[0]["reasoning_effort"] == "high"
    assert attempted[1] == {**attempted[0], "model": "reserve"}


@pytest.mark.parametrize(
    "status,expected", [(401, "failed"), (408, "recovery_required"), (503, "recovery_required")]
)
def test_fallback_is_never_used_for_unauthorized_or_uncertain_outcomes(tmp_path, status, expected):
    def reject(_):
        return status, b"{}", "application/json", {"Retry-After": "0"}

    with (
        local_model(route(reject)) as (endpoint, _),
        local_model(route(lambda _: response("Unexpected"))) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, other, name="second", fallbacks=[])
        configure(client, endpoint, fallbacks=["second/reserve"])
        first = begin(client, "Hello")
        assert resource(client, run_path(first), FINAL)["status"] == expected
        assert not seen


def test_exactly_one_retry_slot_across_providers(tmp_path):
    attempted = []

    def reject(body):
        attempted.append(body["model"])
        return limited()

    with (
        local_model(route(reject)) as (endpoint, _),
        local_model(route(reject)) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, other, name="second", fallbacks=["controlled/fixture"])
        configure(client, endpoint, fallbacks=["second/reserve", "controlled/reserve"])
        first = begin(client, "Hello")
        assert resource(client, run_path(first), FINAL)["status"] == "failed"
        assert attempted == ["fixture", "reserve"]
        assert len(seen) == 1 and seen[0][2]["model"] == "reserve"


def test_changing_primary_route_during_backoff_cannot_release_configured_fallback(tmp_path):
    with (
        local_model(route(lambda _: limited("1"))) as (endpoint, _),
        local_model(route(lambda _: response("Unexpected"))) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, other, name="second", fallbacks=[])
        primary = configure(client, endpoint, fallbacks=["second/reserve"])
        path = run_path(begin(client, "Hello"))
        until = time.monotonic() + 5
        while not any(
            op["status"] == "failed" for op in resource(client, path + "/operations")["items"]
        ):
            assert time.monotonic() < until
            time.sleep(0.025)
        patch(client, primary, enabled=False).raise_for_status()
        assert resource(client, path, FINAL)["status"] != "succeeded"
        assert not seen
        assert resource(client, path + "/operations")["items"][0]["status"] == "failed"


def test_workspace_override_cannot_redirect_a_user_fallback(tmp_path):
    attempted = []

    def respond(body):
        attempted.append(body["model"])
        return limited() if len(attempted) == 1 else response("Ready.")

    with (
        local_model(route(respond)) as (endpoint, _),
        local_model(route(lambda _: response("Unexpected"))) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        folder = tmp_path / "workspace"
        folder.mkdir()
        owner = post(client, "/workspaces", {"root_path": str(folder)})["id"]
        configure(client, other, name="second", fallbacks=[], owner=owner)
        configure(client, endpoint, fallbacks=["second/reserve", "controlled/reserve"])
        first = begin(client, "Hello", workspace_id=owner)
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        assert not seen
        assert attempted == ["fixture", "reserve"]


def test_alternate_tool_signature_survives_restart_without_crossing_routes(tmp_path, monkeypatch):
    variable = "ZEEK_OFFLINE_FALLBACK_TOKEN"
    monkeypatch.setenv(variable, "synthetic-local-test-only")
    directory = tmp_path / "native"
    secret = "private-signature-only-for-local-alternate"
    main = []

    def primary(body):
        main.append(body)
        return limited()

    def secondary(method, path, body):
        assert method == "POST" and path.endswith(
            "/v1beta/models/reserve:streamGenerateContent?alt=sse"
        )
        content = (
            {
                "functionCall": {
                    "id": "call_region",
                    "name": "ask_user",
                    "args": {"prompt": "What region?"},
                },
                "thoughtSignature": secret,
            }
            if len(main) == 1
            else {"text": "Ready."}
        )
        event = {
            "candidates": [
                {"content": {"role": "model", "parts": [content]}, "finishReason": "STOP"}
            ]
        }
        return 200, ("data: " + json.dumps(event) + "\n\n").encode(), "text/event-stream"

    with local_model(route(primary)) as (endpoint, _), local_model(secondary) as (other, seen):
        with native_client(directory) as client:
            credential = post(
                client,
                "/credentials",
                {
                    "source": "env",
                    "env_var": variable,
                    "kind": "provider_api_key",
                    "write_scope": {"scope": "user"},
                },
            )
            configure(
                client,
                other,
                profiles=[profile("reserve", tool_calling=True)],
                fallbacks=[],
                name="second",
                protocol="google_genai",
                integration_id="chatgooglegenerativeai",
                credential_ref=credential["id"],
            )
            configure(
                client,
                endpoint,
                profiles=[profile("fixture", tool_calling=True)],
                fallbacks=["second/reserve"],
            )
            first = begin(client, "Ask for a region.", harness_mode="standard")
            path = run_path(first)
            current = resource(client, path, FINAL)
            assert current["status"] == "waiting_input", current.get("reason")
            (question,) = resource(client, path + "/questions")["items"]
            resource(client, "/jobs/" + first["title_job_id"], FINAL)
        with native_client(directory) as client:
            post(
                client,
                path + "/inputs",
                {
                    "kind": "answer",
                    "question_id": question["id"],
                    "expected_generation": current["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": "West"}]},
                },
                status=202,
                headers={"If-Match": f'"{current["version"]}"'},
            )
            done = resource(client, path, ("succeeded", "failed", "recovery_required"))
            assert done["status"] == "succeeded", done.get("reason")
            assert secret not in str(
                resource(client, "/sessions/" + first["session"]["id"] + "/messages")
            )
    assert len(main) == len(seen) == 2 and secret not in str(main)
    assert secret not in str(seen[0][2]) and secret in str(seen[1][2]["contents"])


def stream_text(text):
    data = [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": text}}]},
        {
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": response()["usage"],
        },
    ]
    body = "".join("data: " + json.dumps(item) + "\n\n" for item in data) + "data: [DONE]\n\n"
    return 200, body.encode(), "text/event-stream"


def test_revoked_primary_credential_blocks_streaming_preview_before_settlement(
    tmp_path, monkeypatch
):
    variable = "ZEEK_OFFLINE_STREAM_TOKEN"
    monkeypatch.setenv(variable, "synthetic-local-test-only")

    def primary(_):
        client.delete(
            API + "/credentials/" + cred["id"], headers={"If-Match": f'"{cred["version"]}"'}
        ).raise_for_status()
        return stream_text("Do not deliver.")

    with local_model(route(primary)) as (endpoint, _), native_client(tmp_path / "native") as client:
        cred = post(
            client,
            "/credentials",
            {
                "source": "env",
                "env_var": variable,
                "kind": "provider_api_key",
                "write_scope": {"scope": "user"},
            },
        )
        configure(client, endpoint, fallbacks=[], credential_ref=cred["id"])
        first = begin(client, "Hello")
        path = run_path(first)
        assert resource(client, path, FINAL)["status"] == "failed"
        public = resource(client, "/sessions/" + first["session"]["id"] + "/messages")
        assert "Do not deliver." not in str(public)
        assert resource(client, path + "/metrics")["usage"]["total_tokens"] == 25


@pytest.mark.parametrize("stream", [False, True], ids=["json", "sse"])
def test_late_alternate_response_is_not_delivered_after_its_route_is_revoked(tmp_path, stream):
    def second(_):
        patch(client, alternate, enabled=False).raise_for_status()
        if stream:
            return stream_text("Do not deliver.")
        return response("Do not deliver.")

    with (
        local_model(route(lambda _: limited())) as (endpoint, _),
        local_model(route(second)) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        alternate = configure(client, other, name="second", fallbacks=[])
        configure(client, endpoint, fallbacks=["second/reserve"])
        first = begin(client, "Hello")
        path = run_path(first)
        result = resource(client, path, FINAL)
        assert len(seen) == 1 and result["status"] != "succeeded"
        attempts = resource(client, path + "/attempts")["items"]
        assert any(
            a.get("model_ref") == "second/reserve" and a["error"]["code"] == "permission_denied"
            for a in attempts
        )
        public = resource(client, "/sessions/" + first["session"]["id"] + "/messages")
        assert "Do not deliver." not in str(public)
        assert (
            resource(client, path + "/metrics")["partial_usage"]["total_tokens"]["known_sum"] == 25
        )


def test_successful_primary_never_forwards_context_to_a_configured_alternate(tmp_path):
    with (
        local_model(route(lambda _: response("Done"))) as (endpoint, _),
        local_model(route(lambda _: response("Unexpected"))) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, other, name="second", fallbacks=[])
        configure(client, endpoint, fallbacks=["second/reserve"])
        first = begin(client, "Use the selected model.")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        assert not seen


def test_revoked_primary_stops_in_flight_alternate_and_preserves_unknown(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def second(_):
        started.set()
        release.wait(10)
        return response("Do not deliver.")

    with (
        local_model(route(lambda _: limited())) as (endpoint, _),
        local_model(route(second)) as (other, seen),
        native_client(tmp_path / "native") as client,
    ):
        configure(client, other, name="second", fallbacks=[])
        primary = configure(client, endpoint, fallbacks=["second/reserve"])
        first = begin(client, "Hello")
        path = run_path(first)
        try:
            assert started.wait(5)
            patch(client, primary, enabled=False).raise_for_status()
            assert resource(client, path, FINAL)["status"] == "recovery_required"
        finally:
            release.set()
        assert len(seen) == 1
        operations = resource(client, path + "/operations")["items"]
        assert {(op["normalized_action"]["model_ref"], op["status"]) for op in operations} == {
            ("controlled/fixture", "failed"),
            ("second/reserve", "unknown"),
        }
        attempts = resource(client, path + "/attempts")["items"]
        assert any(
            a.get("model_ref") == "second/reserve"
            and a["error"]["code"] == "operation_result_unknown"
            for a in attempts
        )
        public = resource(client, "/sessions/" + first["session"]["id"] + "/messages")
        assert "Do not deliver." not in str(public)
