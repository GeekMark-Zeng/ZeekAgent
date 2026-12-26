"""The operator's model route must be used without ambient SDK settings or bypassing local scope."""

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
    wait_job,
)
from tests.compatibility.test_native_model_jobs import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

ROOT = "http://fixture.invalid/v1"


def configure(monkeypatch, proxy):
    for key in ["http_proxy", "HTTP_PROXY", "NO_PROXY", "no_proxy", "REQUEST_METHOD"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ALL_PROXY", proxy.removesuffix("/v1"))
    monkeypatch.setenv("OPENAI_BASE_URL", "http://ignored.invalid/v1")
    monkeypatch.setenv("SSL_CERT_FILE", "not-a-certificate")


def discover(client, endpoint):
    model = provider(client, endpoint)
    path = f"/providers/{model['id']}/models/discover"
    return wait_job(client, post(client, path, {}, status=202))


def test_discovery_uses_the_operator_route_for_the_frozen_provider_only(tmp_path, monkeypatch):
    with local_model(lambda *_: {"data": [{"id": "listed"}]}) as (proxy, calls):
        configure(monkeypatch, proxy)
        with native_client(tmp_path / "service") as client:
            job = discover(client, ROOT)
            assert job["status"] == "succeeded", job["diagnostics"]
        assert calls == [("GET", ROOT + "/models", None)]


def test_execution_and_session_title_follow_the_same_operator_route(tmp_path, monkeypatch):
    origin = route(lambda _: response("Done."))

    def relay(verb, target, body):
        return origin(verb, target.removeprefix("http://fixture.invalid"), body)

    with local_model(relay) as (proxy, calls):
        configure(monkeypatch, proxy)
        with native_client(tmp_path / "service") as client:
            provider(client, ROOT)
            session = begin(client, "Hi")
            run = resource(client, run_path(session), FINAL)
            assert run["status"] == "succeeded", run.get("reason")
            title = resource(client, "/jobs/" + session["title_job_id"], FINAL)
            assert title["status"] == "succeeded"
        assert [(verb, url) for verb, url, _ in calls] == [("POST", ROOT + "/chat/completions")] * 2


def test_loopback_providers_stay_direct_even_with_a_selected_proxy(tmp_path, monkeypatch):
    with (
        local_model(lambda *_: {"data": [{"id": "unexpected"}]}) as (proxy, accidental),
        local_model(lambda *_: {"data": [{"id": "direct"}]}) as (origin, calls),
    ):
        configure(monkeypatch, proxy)
        with native_client(tmp_path / "service") as client:
            assert discover(client, origin)["status"] == "succeeded"
        assert calls == [("GET", "/v1/models", None)] and not accidental
