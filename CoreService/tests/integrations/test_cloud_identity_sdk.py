"""Installed cloud identity SDKs acquire credentials without live user accounts."""

import base64
import json
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    worker_environment,
)


@pytest.mark.parametrize(
    "common_sdk,mode",
    [
        ("azureaichatcompletionsmodel", "azure_client_secret"),
        ("azureaichatcompletionsmodel", "azure_managed_identity"),
        ("azureaichatcompletionsmodel", "azure_workload"),
        ("azureaichatcompletionsmodel", "azure_cli"),
        ("chatvertexai", "google_service_account"),
        ("chatvertexai", "google_adc"),
        ("chatbedrock", "aws_keys"),
        ("chatbedrock", "aws_profile"),
        ("chatdatabricks", "databricks_oauth"),
        ("chatdatabricks", "databricks_profile"),
    ],
    indirect=["common_sdk"],
)
def test_cloud_sdk_authentication_uses_explicit_sources_and_refreshes_tokens(
    common_sdk, tmp_path, mode
):
    root, identifier, reference = common_sdk
    options = {"mode": "azure_managed_identity" if mode == "azure_workload" else mode}
    parameters = {
        "cloud": options,
        "home": str(tmp_path),
        "environment": {},
        "target_base_url": "https://workspace.example.test/serving-endpoints",
        "credential": None,
    }
    if mode.startswith("azure_"):
        if mode not in {"azure_managed_identity", "azure_workload"}:
            options["tenant_id"] = "test-tenant"
        if mode == "azure_client_secret":
            options["client_id"] = "test-client"
            parameters["credential"] = "test-secret"
        elif mode == "azure_managed_identity":
            parameters["environment"] = {
                "IDENTITY_ENDPOINT": "https://managed.identity.test/token",
                "IDENTITY_HEADER": "test-header",
            }
        elif mode == "azure_workload":
            path = tmp_path / "federated-token"
            path.write_text("test-federated-assertion", encoding="utf-8")
            parameters["environment"] = {
                "AZURE_AUTHORITY_HOST": "https://login.microsoftonline.com",
                "AZURE_TENANT_ID": "test-tenant",
                "AZURE_CLIENT_ID": "test-client",
                "AZURE_FEDERATED_TOKEN_FILE": str(path),
            }
    elif mode.startswith("google_"):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        info = {
            "type": "service_account",
            "project_id": "test-project",
            "private_key_id": "test-key",
            "private_key": key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
            "client_email": "test@test-project.iam.gserviceaccount.com",
            "client_id": "123456",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
        if mode == "google_service_account":
            parameters["credential"] = json.dumps(info)
        else:
            path = tmp_path / "adc.json"
            path.write_text(json.dumps(info), encoding="utf-8")
            options["config_path"] = str(path)
    elif mode.startswith("aws_"):
        parameters.update(
            region="us-east-1",
            method="POST",
            url="https://bedrock-runtime.us-east-1.amazonaws.com/model/test/converse-stream",
            body=base64.b64encode(b'{"messages":[]}').decode(),
            headers={"Content-Type": "application/json"},
        )
        if mode == "aws_keys":
            parameters["credential"] = json.dumps(
                {
                    "access_key_id": "TESTKEY",
                    "secret_access_key": "test-secret",
                    "session_token": "session-token",
                }
            )
        else:
            path = tmp_path / "credentials"
            path.write_text(
                "[selected]\naws_access_key_id=TESTKEY\naws_secret_access_key=test-secret\naws_session_token=session-token\n",
                encoding="utf-8",
            )
            options.update(profile="selected", credentials_path=str(path))
    elif mode == "databricks_oauth":
        options["client_id"] = "test-client"
        parameters["credential"] = "test-secret"
    else:
        path = tmp_path / "databrickscfg"
        path.write_text(
            "[selected]\nhost=https://workspace.example.test\ntoken=profile-token\n",
            encoding="utf-8",
        )
        options.update(profile="selected", config_path=str(path))
    executable = SDKEnvironments(root).resolve(reference, identifier)
    probe = Path(__file__).parents[1] / "support/cloud_identity_probe.py"
    result = subprocess.run(
        [str(executable), str(probe)],
        input=json.dumps(parameters),
        capture_output=True,
        text=True,
        timeout=45,
        env=worker_environment(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    first = {k.lower(): v for k, v in data["first"].items()}
    second = {k.lower(): v for k, v in data["second"].items()}
    if mode.startswith("aws_"):
        assert (
            "Credential=TESTKEY/" in first["authorization"]
            and "/us-east-1/bedrock/" in first["authorization"]
        )
        assert first["x-amz-security-token"] == "session-token" and not data["requests"]
    elif mode in {"azure_cli", "databricks_profile"}:
        assert first["authorization"] == "Bearer " + (
            "cli-token" if mode == "azure_cli" else "profile-token"
        )
        assert not data["requests"]
    else:
        assert first["authorization"] == "Bearer native-token-1"
        assert second["authorization"] == "Bearer native-token-2"
        assert sum(r["path"].endswith("/token") for r in data["requests"]) == 2


@pytest.mark.parametrize("common_sdk", ["chatdatabricks"], indirect=True)
def test_databricks_oauth_accepts_the_same_origin_with_an_implicit_default_port(
    common_sdk, tmp_path
):
    root, identifier, reference = common_sdk
    parameters = {
        "cloud": {"mode": "databricks_oauth", "client_id": "test-client"},
        "home": str(tmp_path),
        "environment": {},
        "credential": "test-secret",
        "target_base_url": "https://workspace.example.test:443/serving-endpoints",
        "canonicalize_issuer_port": True,
    }
    executable = SDKEnvironments(root).resolve(reference, identifier)
    probe = Path(__file__).parents[1] / "support/cloud_identity_probe.py"
    result = subprocess.run(
        [str(executable), str(probe)],
        input=json.dumps(parameters),
        capture_output=True,
        text=True,
        timeout=30,
        env=worker_environment(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["first"]["Authorization"] == "Bearer native-token-1"
