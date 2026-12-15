"""Public service behavior, transport restrictions, and documented response contracts."""

import gc
import weakref

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


def test_status_routes_release_the_service_instance_after_shutdown(tmp_path):
    def run_once():
        service = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
        with TestClient(
            service, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
        ) as client:
            assert client.get("/api/v1/health").json()["storage"] == "ready"
        return weakref.ref(service), weakref.ref(service.state.connections)

    app, connections = run_once()
    gc.collect()
    assert app() is None and connections() is None


def test_health_checks_initialized_storage_and_matches_the_design(client: TestClient, settings):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["storage"] == "ready"
    assert response.headers["x-request-id"].startswith("req_")
    assert (settings.data_dir / "zeek.db").is_file()
    assert_design_schema("Health", response.json())
    assert client.get("/readyz").json() == {"status": "ready"}


def test_capabilities_and_runtime_openapi_report_only_implemented_routes(client: TestClient):
    response = client.get("/api/v1/capabilities")
    assert response.status_code == 200
    capabilities = response.json()
    assert capabilities["execution_backends"] == ["trusted_local"]
    assert capabilities["workflow_node_types"] == [
        "agent",
        "branch",
        "approval",
        "mcp_tool",
        "subgraph",
    ]
    assert capabilities["client_authentication"] == "none"
    assert capabilities["pty"] is False
    assert_design_schema("Capabilities", capabilities)
    spec = client.get("/openapi.json").json()
    assert spec["openapi"] == capabilities["openapi_version"]
    operations = {
        operation["operationId"] for item in spec["paths"].values() for operation in item.values()
    }
    assert operations == set(capabilities["implemented_operations"])
    assert "securitySchemes" not in spec["components"]
    assert client.get("/docs").status_code == 404


def test_disabled_executor_does_not_advertise_a_command_backend(settings):
    with TestClient(
        create_app(settings, start_executor=False),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
    ) as client:
        assert client.get("/api/v1/capabilities").json()["execution_backends"] == []
        assert client.get("/api/v1/capabilities").json()["workflow_node_types"] == []


def test_service_limits_accept_only_execution_and_retention_controls():
    schema = AppSettings.model_json_schema(mode="validation")
    limits = schema["$defs"]["Limits"]
    assert limits["additionalProperties"] is False
    assert set(limits["properties"]) == {
        "concurrent_runs",
        "subagents_per_run",
        "concurrent_model_requests",
        "tool_timeout_seconds",
        "event_retention_days",
        "checkpoints_per_thread",
        "database_backups",
    }


@pytest.mark.parametrize("field", ["unknown", "concurrent_run"])
def test_configuration_rejects_unsupported_limits(field):
    with pytest.raises(ValidationError) as error:
        AppSettings(limits={field: 100})
    assert error.value.errors()[0]["type"] == "extra_forbidden"
    assert error.value.errors()[0]["loc"] == ("limits", field)


@pytest.mark.parametrize(
    "host", ["attacker.example:8765", "127.0.0.1.attacker.example", "127.0.0.1:7"]
)
def test_untrusted_host_is_rejected(client: TestClient, host: str):
    response = client.get("/api/v1/health", headers={"Host": host})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "host_rejected"
    assert_design_schema("ErrorResponse", response.json())


def test_forwarded_headers_cannot_turn_a_remote_peer_into_a_local_client(settings):
    with TestClient(
        create_app(settings),
        base_url="http://127.0.0.1:8765",
        client=("192.0.2.3", 50000),
    ) as remote:
        response = remote.get("/api/v1/health", headers={"X-Forwarded-For": "127.0.0.1"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_access_required"


@pytest.mark.parametrize("origin", ["https://attacker.example", "null", "http://localhost:3001"])
def test_unapproved_browser_origin_is_rejected(client: TestClient, origin: str):
    response = client.get("/api/v1/health", headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_rejected"
    assert "access-control-allow-origin" not in response.headers


def test_approved_local_origin_receives_exact_cors_and_preflight_headers(client: TestClient):
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type, If-Match",
        },
    )
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "Origin" in response.headers["vary"]
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize("body", ['{"key":1,"key":2}', '{"key":NaN}', '{"key":1e999}', "{"])
def test_invalid_json_is_rejected_without_echoing_the_payload(client: TestClient, body: str):
    response = client.post(
        "/api/v1/sessions", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["message"] == "The request body is not valid JSON."
    assert response.json()["error"]["details"] == {}


def test_mutations_reject_form_content_to_enforce_explicit_json(client: TestClient):
    response = client.post("/api/v1/sessions", data={"title": "Untrusted form"})
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_chunked_json_is_bounded_before_routing(settings: AppSettings):
    settings.max_request_bytes = 12
    with TestClient(
        create_app(settings), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    ) as client:
        response = client.post(
            "/api/v1/sessions",
            content=iter([b'{"title":"', b"x" * 20, b'"}']),
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_unknown_resources_use_the_error_envelope(client: TestClient):
    response = client.get("/api/v1/sessions/missing")
    assert response.status_code == 404
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert response.json()["error"]["code"] == "resource_not_found"


def test_unexpected_errors_hide_exception_contents_and_keep_request_id(settings: AppSettings):
    app = create_app(settings)

    @app.get("/raise-error", include_in_schema=False)
    async def raise_error():
        raise RuntimeError("sensitive exception contents")

    with TestClient(
        app,
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as client:
        response = client.get("/raise-error", headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert "sensitive exception contents" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.0.2.1", "example.com"])
def test_nonlocal_bind_addresses_are_not_accepted(host: str):
    with pytest.raises(ValidationError):
        AppSettings(host=host)


@pytest.mark.parametrize(
    "origin", ["*", "null", "https://example.com", "http://localhost:3000/path"]
)
def test_startup_does_not_accept_nonlocal_or_wildcard_origins(origin: str):
    with pytest.raises(ValidationError):
        AppSettings(allowed_origins=[origin])
