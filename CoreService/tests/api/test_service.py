"""Public service behavior, transport restrictions, and documented response contracts."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from zeekagent.api.app import create_app
from zeekagent.config import AppSettings


@pytest.fixture
def settings(tmp_path: Path) -> AppSettings:
    return AppSettings(data_dir=tmp_path / "data", allowed_origins=["http://localhost:3000"])


@pytest.fixture
def client(settings: AppSettings) -> Iterator[TestClient]:
    with TestClient(
        create_app(settings),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as instance:
        yield instance


def assert_design_schema(name: str, value: object) -> None:
    spec = json.loads(
        (Path(__file__).parents[2] / "docs/api/openapi/openapi.json").read_text(encoding="utf-8")
    )
    resource = Resource.from_contents(spec, default_specification=DRAFT202012)
    registry = Registry().with_resource("urn:zeek:design", resource)
    Draft202012Validator(
        {"$ref": f"urn:zeek:design#/components/schemas/{name}"}, registry=registry
    ).validate(value)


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
    assert capabilities["execution_backends"] == []
    assert capabilities["workflow_node_types"] == []
    assert capabilities["client_authentication"] == "none"
    assert capabilities["pty"] is False
    assert_design_schema("Capabilities", capabilities)
    spec = client.get("/openapi.json").json()
    operations = {
        operation["operationId"] for item in spec["paths"].values() for operation in item.values()
    }
    assert operations == set(capabilities["implemented_operations"])
    assert "securitySchemes" not in spec["components"]
    assert client.get("/docs").status_code == 404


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
