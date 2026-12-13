"""User-declared effort reaches native request formats without fabricating capability."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from tests.integrations.test_models import STREAMS, binding
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.providers import ModelProfile
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("protocol", list(STREAMS))
@pytest.mark.parametrize("effort", [None, "high"])
async def test_configured_effort_uses_each_native_protocol(credentials, protocol, effort):
    selected = binding(protocol)
    profile = selected.profile.model_dump(mode="json")
    if effort is not None:
        profile.update(
            reasoning=True,
            reasoning_effort=effort,
            reasoning_effort_levels=["low", "medium", "high"],
        )
    selected.profile = ModelProfile.model_validate(profile)
    sent = []

    async def authorize(model):
        assert model.model_ref == selected.model_ref

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS[protocol]()
        )

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond))
    async with factory.open(selected) as model:
        chunks = [chunk async for chunk in model.astream([HumanMessage(content="Hello")])]
    assert chunks and len(sent) == 1
    request = sent[0]
    if protocol == "openai_chat":
        assert request.get("reasoning_effort") == effort
    elif protocol == "openai_responses":
        assert request.get("reasoning", {}).get("effort") == effort
        assert "reasoning_effort" not in request
    else:
        assert request.get("output_config", {}).get("effort") == effort
        assert "reasoning_effort" not in request


@pytest.mark.parametrize("invalid", ["unsupported-level", "duplicate", "no-reasoning", "empty"])
def test_effort_must_match_the_declared_model_capability(invalid):
    value = binding("openai_chat").profile.model_dump(mode="json")
    value.update(reasoning=True, reasoning_effort="high", reasoning_effort_levels=["low", "high"])
    if invalid == "unsupported-level":
        value["reasoning_effort"] = "max"
    elif invalid == "duplicate":
        value["reasoning_effort_levels"] = ["high", "high"]
    elif invalid == "no-reasoning":
        value["reasoning"] = False
    else:
        value["reasoning_effort"] = ""
    with pytest.raises(ValidationError):
        ModelProfile.model_validate(value)


def test_missing_effort_settings_do_not_change_old_profile_serialization():
    value = binding("openai_chat").profile.model_dump(mode="json")
    profile = ModelProfile.model_validate(value)
    assert "reasoning_effort" not in profile.model_dump(mode="json")
    assert "reasoning_effort_levels" not in profile.model_dump(mode="json")


async def test_declared_images_override_static_model_metadata_in_native_agent(
    credentials, monkeypatch
):
    # The live SDK catalog can retire models. Supply a stale entry to the real chat adapter.
    from langchain_openai.data._profiles import _PROFILES

    stale_name = "test-stale-vision"
    monkeypatch.setitem(_PROFILES, stale_name, {"image_inputs": False})
    baseline = ChatOpenAI(model=stale_name, api_key="unused")
    assert baseline.profile["image_inputs"] is False
    selected = binding("openai_chat")
    selected.profile.name = stale_name
    selected.profile.vision = True
    selected.profile.image_media_types = ["image/png"]
    sent = []

    async def authorize(model):
        assert model.profile.vision is True

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS["openai_chat"]()
        )

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond))
    async with factory.open(selected) as model:
        assert model.profile["image_inputs"] is True
        agent = create_agent(model)
        result = await agent.ainvoke(
            {
                "messages": [
                    HumanMessage(
                        content=[{"type": "image", "base64": "AA==", "mime_type": "image/png"}]
                    )
                ]
            }
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 1
    assert sent[0]["model"] == stale_name
    assert sent[0]["messages"][0]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    ]
