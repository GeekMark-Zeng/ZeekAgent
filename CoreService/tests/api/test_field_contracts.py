"""Exported field boundaries and protocol headers match observable public behavior."""

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from tests.api.contracts import assert_design_schema
from tests.persistence.test_credentials import MemoryVault
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture(scope="module")
def specification():
    return create_app(start_executor=False).openapi()


@pytest.mark.parametrize(
    "model,field",
    [
        ("CatalogItem", "qualified_name"),
        ("CatalogItem", "source"),
        ("CommandExecute", "expected_version"),
        ("ContextCompression", "preview_id"),
        ("DebugUpdate", "values"),
        ("DebugUpdate", "node_id"),
        ("GitOperationCreate", "remote"),
        ("GitOperationCreate", "message"),
        ("OAuthTokenValue", "expires_at"),
        ("OAuthTokenValue", "refresh_token"),
        ("SkillValidation", "directory_name"),
        ("Workflow", "template_document"),
    ],
)
def test_omittable_nonnullable_fields_do_not_advertise_null(specification, model, field):
    registry = Registry().with_resource(
        "urn:zeek:runtime", Resource.from_contents(specification, default_specification=DRAFT202012)
    )
    validator = Draft202012Validator(
        {"$ref": f"urn:zeek:runtime#/components/schemas/{model}/properties/{field}"},
        registry=registry,
    )
    assert not validator.is_valid(None), f"{model}.{field} incorrectly accepts null"


def test_exported_responses_document_the_request_id_transport_header(specification):
    missing = []
    for path, item in specification["paths"].items():
        for method, operation in item.items():
            for status, response in operation["responses"].items():
                headers = {key.lower() for key in response.get("headers", {})}
                if "x-request-id" not in headers:
                    missing.append((method, path, status))
    assert not missing, missing


@pytest.mark.parametrize(
    "field,value",
    [
        ("refresh_token", None),
        ("expires_at", None),
        ("expires_at", "2026-09-10T12:00:00"),
        ("expires_at", 1800000000),
    ],
)
def test_invalid_oauth_fields_are_rejected_before_credential_storage(client, field, value):
    vault = MemoryVault()
    client.app.state.credentials.vault = vault
    response = client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "invalid-oauth"},
        json={
            "source": "system_keyring",
            "kind": "mcp_oauth",
            "write_scope": {"scope": "user"},
            "secret": {"access_token": "private-access-token", field: value},
        },
    )
    assert response.status_code == 422, response.text
    assert_design_schema("ErrorResponse", response.json())
    assert "private-access-token" not in response.text
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert vault.creations == 0


def test_oauth_optional_fields_can_be_omitted(client):
    client.app.state.credentials.vault = MemoryVault()
    response = client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "minimal-oauth"},
        json={
            "source": "system_keyring",
            "kind": "mcp_oauth",
            "write_scope": {"scope": "user"},
            "secret": {"access_token": "private-access-token"},
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "available"
    assert "private-access-token" not in response.text


def test_skill_directory_name_distinguishes_omission_from_null(client):
    body = {
        "definition": {
            "name": "example",
            "description": "An example skill.",
            "body": "Read the guide.",
        }
    }
    assert client.post("/api/v1/skills/validations", json=body).json()["valid"] is True
    response = client.post("/api/v1/skills/validations", json={**body, "directory_name": None})
    assert response.status_code == 422
    assert_design_schema("ErrorResponse", response.json())


def test_method_not_allowed_keeps_the_allow_header_and_error_envelope(client):
    response = client.delete("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 405
    assert response.headers["Allow"] == "GET"
    assert_design_schema("ErrorResponse", response.json())
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "allow" in response.headers["Access-Control-Expose-Headers"].lower().split(", ")


def test_browser_download_exposes_range_and_filename_headers(client):
    uploaded = client.post(
        "/api/v1/artifacts",
        headers={"Idempotency-Key": "download"},
        files={"file": ("report.txt", b"abcdef", "text/plain")},
    )
    assert uploaded.status_code == 201, uploaded.text
    response = client.get(
        uploaded.json()["content_url"],
        headers={"Range": "bytes=1-3", "Origin": "http://localhost:3000"},
    )
    assert response.status_code == 206
    assert response.content == b"bcd"
    assert response.headers["Content-Range"] == "bytes 1-3/6"
    assert "report.txt" in response.headers["Content-Disposition"]
    exposed = set(response.headers["Access-Control-Expose-Headers"].lower().split(", "))
    assert {"content-disposition", "content-range", "accept-ranges"} <= exposed
