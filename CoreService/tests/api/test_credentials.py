"""Credential API returns metadata, respects versions, and never echoes secret input."""

from tests.api.contracts import assert_design_schema


def test_environment_credential_create_read_and_revoke(client, monkeypatch):
    monkeypatch.setenv("ZEEK_TEST_HTTP_KEY", "private-test-value")
    created = client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "env"},
        json={
            "source": "env",
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_TEST_HTTP_KEY",
        },
    )
    assert created.status_code == 201
    assert_design_schema("Credential", created.json())
    assert "private-test-value" not in created.text
    resource = client.get(created.headers["Location"])
    assert resource.status_code == 200
    assert resource.headers["ETag"] == '"1"'
    assert client.delete(created.headers["Location"]).status_code == 428
    assert (
        client.delete(created.headers["Location"], headers={"If-Match": '"2"'}).status_code == 412
    )
    assert (
        client.delete(created.headers["Location"], headers={"If-Match": '"1"'}).status_code == 204
    )
    assert client.get(created.headers["Location"]).json()["status"] == "revoked"


def test_malformed_secret_payload_is_not_returned_in_validation_errors(client):
    response = client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "secret"},
        json={
            "source": "system_keyring",
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
            "secret": {"unexpected": "do-not-echo-this-value"},
        },
    )
    assert response.status_code == 422
    assert "do-not-echo-this-value" not in response.text


def test_credential_operations_are_reported_in_runtime_openapi(client):
    schema = client.get("/openapi.json").json()
    request = schema["paths"]["/api/v1/credentials"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    assert request["discriminator"]["propertyName"] == "source"
    secret = schema["components"]["schemas"]["KeyringCredentialCreate"]["properties"]["secret"]
    assert "anyOf" in secret
    assert (
        schema["components"]["schemas"]["OAuthTokenValue"]["properties"]["access_token"][
            "writeOnly"
        ]
        is True
    )
