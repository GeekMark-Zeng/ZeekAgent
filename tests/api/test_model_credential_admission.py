"""Reject missing model credentials before persisting a conversation or run."""

import json
from copy import deepcopy

import pytest

from tests.api.test_run_execution import wait_status
from tests.api.test_session_starts import body, counts
from tests.api.test_session_starts import start_service as start_service


@pytest.mark.parametrize("purpose", ["main", "intent"])
async def test_missing_model_credential_preserves_atomic_first_message_admission(
    start_service, purpose
):
    app, client, controls, path, document = start_service
    selected = document["providers"]["test"]
    if purpose == "intent":
        selected = deepcopy(selected)
        selected["definition"]["name"] = "intent"
        document["providers"]["intent"] = selected
        document["settings"]["pipeline"] = {
            "intent": "always",
            "intent_model_ref": "intent/test-model",
        }
    selected["definition"]["credential_ref"] = "missing-credential"
    path.write_text(json.dumps(document), encoding="utf-8")

    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "missing-credential"}
    )

    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "credential_unavailable"
    assert error["details"]["configuration_required"] == "credential_ref"
    assert error["details"]["reason"] == "credential_missing"
    assert await counts(app) == [0, 0, 0, 0]
    assert controls["calls"] == []


async def test_existing_model_credential_allows_the_original_admission(start_service, monkeypatch):
    app, client, controls, path, document = start_service
    monkeypatch.setenv("ZEEK_ADMISSION_KEY", "test-only-secret")
    saved = await client.post(
        "/api/v1/credentials",
        json={
            "source": "env",
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_ADMISSION_KEY",
        },
        headers={"Idempotency-Key": "valid-credential"},
    )
    assert saved.status_code == 201, saved.text
    document["providers"]["test"]["definition"]["credential_ref"] = saved.json()["id"]
    path.write_text(json.dumps(document), encoding="utf-8")

    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "valid-first-message"}
    )
    assert response.status_code == 201, response.text
    final = await wait_status(client, response.json()["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert "test-only-secret" not in response.text


@pytest.mark.parametrize("state", ["revoked", "wrong_kind"])
async def test_unusable_model_credential_does_not_admit_work(start_service, state):
    app, client, controls, path, document = start_service
    saved = await client.post(
        "/api/v1/credentials",
        json={
            "source": "env",
            "kind": "mcp_token" if state == "wrong_kind" else "provider_api_key",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_UNUSED_ADMISSION_KEY",
        },
        headers={"Idempotency-Key": state},
    )
    assert saved.status_code == 201, saved.text
    if state == "revoked":
        removed = await client.delete(saved.headers["Location"], headers={"If-Match": '"1"'})
        assert removed.status_code == 204, removed.text
    document["providers"]["test"]["definition"]["credential_ref"] = saved.json()["id"]
    path.write_text(json.dumps(document), encoding="utf-8")
    response = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "unusable-" + state}
    )
    assert response.status_code == (503 if state == "revoked" else 403), response.text
    assert response.json()["error"]["details"]["configuration_required"] == "credential_ref"
    assert await counts(app) == [0, 0, 0, 0]
    assert controls["calls"] == []
