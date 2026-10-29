"""Cloud authentication headers are applied by the core, with live credential checks."""

import json
import os
import time

import httpx2
import pytest
from langchain.agents import create_agent

from tests.integrations.test_bedrock_sdk import bedrock_response
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import binding, chat_stream, key_reference
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


async def authorize(binding):
    pass


@pytest.mark.parametrize("common_sdk", ["chatbedrock"], indirect=True)
async def test_bedrock_sigv4_identity_rotates_between_tool_rounds(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    first = {
        "access_key_id": "FIRSTKEY",
        "secret_access_key": "first-secret",
        "session_token": "first-session",
    }
    second = {
        "access_key_id": "SECONDKEY",
        "secret_access_key": "second-secret",
        "session_token": "second-session",
    }
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", json.dumps(first))
    selected = selected_sdk(identifier, runtime, reference)
    value = selected.provider.model_dump(mode="json")
    value["cloud_identity"] = {"mode": "aws_keys"}
    selected.provider = ProviderDefinition.model_validate(value)
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(request)
        expected = first if len(sent) == 1 else second
        assert f"Credential={expected['access_key_id']}/" in request.headers["authorization"]
        assert "/us-east-1/bedrock/" in request.headers["authorization"]
        assert request.headers["x-amz-security-token"] == expected["session_token"]
        monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", json.dumps(second))
        return bedrock_response(tool=len(sent) == 1)

    async with ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    ).open(selected) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [("user", "Double six")]}
        )
    assert result["messages"][-1].text == "Hello" and len(sent) == 2
    assert result["messages"][-1].usage_metadata["total_tokens"] == 5


@pytest.mark.parametrize("common_sdk", ["azureaichatcompletionsmodel"], indirect=True)
async def test_azure_openai_uses_a_separate_identity_runtime_and_bearer_auth(
    common_sdk, credentials, tmp_path, monkeypatch
):
    root, identifier, runtime = common_sdk
    output = json.dumps(
        {
            "accessToken": "cli-token",
            "expires_on": int(time.time()) + 3600,
            "expiresOn": "2099-01-01 00:00:00.000000",
            "tokenType": "Bearer",
        }
    )
    executable = tmp_path / ("az.cmd" if os.name == "nt" else "az")
    executable.write_text(
        "@echo " + output + "\n"
        if os.name == "nt"
        else "#!/bin/sh\nprintf '%s\\n' '" + output + "'\n",
        encoding="utf-8",
    )
    if os.name != "nt":
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(tmp_path))
    selected = binding("openai_chat")
    value = selected.provider.model_dump(mode="json")
    value.update(
        integration_id="azurechatopenai",
        base_url="https://azure.example.test",
        azure_openai={"api_version": "2025-04-01-preview"},
        cloud_identity={
            "mode": "azure_cli",
            "tenant_id": "test-tenant",
            "sdk_runtime_ref": runtime,
        },
    )
    selected.provider = ProviderDefinition.model_validate(value)
    sent = []

    def respond(request):
        sent.append(request)
        assert (
            request.headers["authorization"] == "Bearer cli-token"
            and "api-key" not in request.headers
        )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    async with ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    ).open(selected) as model:
        result = await model.ainvoke("Hello")
    assert result.text == "Hello" and len(sent) == 1


@pytest.mark.parametrize("common_sdk", ["chatbedrock"], indirect=True)
async def test_cloud_credential_change_during_acquisition_prevents_model_dispatch(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, reference)
    value = selected.provider.model_dump(mode="json")
    value["cloud_identity"] = {"mode": "aws_keys"}
    selected.provider = ProviderDefinition.model_validate(value)
    sent = []

    async def acquire(*args, **kwargs):
        monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", "changed-credential")
        return {"Authorization": "Bearer expired-snapshot"}

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.models.internal.integrations.cloud_identity.cloud_headers",
        acquire,
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: sent.append(request)),
    )
    async with factory.open(selected) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE and not sent
