"""OCI native workers use verified signatures and preserve Agent wire semantics."""

import base64
import hashlib
import json
import re

import httpx2
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event, key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize(
    "common_sdk", ["chatocigenerativeai", "chatocimodeldeployment"], indirect=True
)


@pytest.fixture
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def key_json(key):
    return json.dumps(
        {
            "tenancy": "ocid1.tenancy.test",
            "user": "ocid1.user.test",
            "fingerprint": "aa:bb",
            "private_key": key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
        }
    )


def check_signature(request, key):
    signature = request.headers["authorization"]
    fields = dict(re.findall(r'(\w+)="([^"]+)"', signature))
    lines = []
    for name in fields["headers"].split():
        value = (
            request.method.lower() + " " + request.url.raw_path.decode()
            if name == "(request-target)"
            else request.headers[name]
        )
        lines.append(name + ": " + value)
    key.public_key().verify(
        base64.b64decode(fields["signature"]),
        "\n".join(lines).encode(),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    assert (
        request.headers["x-content-sha256"]
        == base64.b64encode(hashlib.sha256(request.content).digest()).decode()
    )


def oci_response(identifier, tool=False):
    if identifier == "chatocimodeldeployment":
        return native_response(identifier, tool=tool)
    message = {"role": "ASSISTANT", "content": [{"type": "TEXT", "text": "Hello"}]}
    if tool:
        message = {
            "role": "ASSISTANT",
            "content": [],
            "toolCalls": [
                {
                    "id": "call_native",
                    "type": "FUNCTION",
                    "name": "double",
                    "arguments": '{"value":6}',
                }
            ],
        }
    text = event({"message": message}) + event(
        {
            "finishReason": "TOOL_CALLS" if tool else "STOP",
            "usage": {"promptTokens": 4, "completionTokens": 1, "totalTokens": 5},
        }
    )
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=text)


async def authorize(binding):
    pass


async def test_oci_native_agent_roundtrip_is_signed_without_losing_images_or_effort(
    common_sdk, credentials, monkeypatch, signing_key
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key_json(signing_key))
    selected = selected_sdk(identifier, runtime, key)
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        check_signature(request, signing_key)
        sent.append(request)
        return oci_response(identifier, tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Double six"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content=content)]}
        )
    assert answer["messages"][-1].text == "Hello" and len(sent) == 2
    body = json.loads(sent[0].content)
    if identifier == "chatocigenerativeai":
        assert body["compartmentId"] == "ocid1.compartment.test"
        assert body["chatRequest"]["reasoningEffort"] == "high"
        assert body["chatRequest"]["maxTokens"] == 128
        assert "data:image/png;base64,AA==" in json.dumps(body)
        assert sent[0].url.path == "/20231130/actions/chat"
    else:
        assert body["messages"][0]["content"] == content and body["reasoning_effort"] == "high"
        assert body["max_tokens"] == 128
        assert sent[0].headers["route"] == "/v1/chat/completions" and sent[0].url.path == "/predict"
    assert answer["messages"][-1].usage_metadata["total_tokens"] == 5
    assert "12" in json.dumps(json.loads(sent[1].content))


async def test_oci_profile_signing_uses_the_explicit_file(
    common_sdk, credentials, tmp_path, signing_key
):
    root, identifier, runtime = common_sdk
    key_file = tmp_path / "signer.pem"
    key_file.write_text(json.loads(key_json(signing_key))["private_key"], encoding="utf-8")
    config_file = tmp_path / "config"
    config_file.write_text(
        "[SELECTED]\ntenancy=ocid1.tenancy.test\nuser=ocid1.user.test\nfingerprint=aa:bb\n"
        f"key_file={key_file}\nregion=us-chicago-1\n",
        encoding="utf-8",
    )
    selected = selected_sdk(identifier, runtime)
    value = selected.provider.oci.model_dump(mode="json")
    value.update(auth_mode="profile", config_file=str(config_file), profile="SELECTED")
    selected.provider.oci = type(selected.provider.oci).model_validate(value)
    sent = []

    def respond(request):
        check_signature(request, signing_key)
        sent.append(request)
        return oci_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        result = await model.ainvoke("Hello")
    assert result.text == "Hello" and len(sent) == 1


async def test_oci_invalid_signing_credential_never_reaches_inference(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    selected = selected_sdk(identifier, runtime, await key_reference(credentials, monkeypatch))
    sent = []
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: sent.append(request)),
    )
    async with factory.open(selected) as model:
        with pytest.raises(ServiceError) as error:
            await model.ainvoke("Hello")
    assert error.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE and not sent


async def test_oci_truncated_stream_is_not_a_success(
    common_sdk, credentials, monkeypatch, signing_key
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key_json(signing_key))
    raw = oci_response(identifier).text.split("\n\n", 1)[0] + "\n\n"
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=raw
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime, key)) as model:
        with pytest.raises(ServiceError) as error:
            await model.ainvoke("Hello")
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


async def test_oci_security_token_signs_with_its_session_key(
    common_sdk, credentials, monkeypatch, signing_key
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    value = json.loads(key_json(signing_key))
    value["token"] = "selected-session-token"
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", json.dumps(value))
    selected = selected_sdk(identifier, runtime, reference)
    selected.provider.oci.auth_mode = "security_token"
    sent = []

    def respond(request):
        check_signature(request, signing_key)
        assert 'keyId="ST$selected-session-token"' in request.headers["authorization"]
        sent.append(request)
        return oci_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        assert (await model.ainvoke("Hello")).text == "Hello"
    assert len(sent) == 1


@pytest.mark.parametrize("status", [401, 422, 500])
async def test_oci_http_errors_keep_their_meaning(
    common_sdk, credentials, monkeypatch, signing_key, status
):
    from langchain_core import exceptions

    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key_json(signing_key))
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(status, json={"message": "private detail"})
        ),
    )
    expected = {
        401: exceptions.ModelAuthenticationError,
        422: exceptions.ModelInvalidRequestError,
        500: exceptions.ModelAPIError,
    }[status]
    async with factory.open(selected_sdk(identifier, runtime, reference)) as model:
        with pytest.raises(expected):
            await model.ainvoke("Hello")


async def test_oci_json_schema_keeps_user_property_names(
    common_sdk, credentials, monkeypatch, signing_key
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key_json(signing_key))
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        raw = oci_response(identifier)
        return httpx2.Response(
            200, headers=raw.headers, text=raw.text.replace("Hello", '{\\"snake_field\\":1}')
        )

    schema = {
        "type": "object",
        "properties": {"snake_field": {"type": "integer"}},
        "required": ["snake_field"],
        "additionalProperties": False,
    }
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime, reference)) as model:
        result = await model.bind(
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "Result", "schema": schema},
            }
        ).ainvoke("Return JSON")
    assert json.loads(result.text) == {"snake_field": 1}
    target = (
        sent[0]["chatRequest"]["responseFormat"]["jsonSchema"]["schema"]
        if identifier == "chatocigenerativeai"
        else sent[0]["response_format"]["json_schema"]["schema"]
    )
    assert target == schema
