"""Provider acceptance checks the same structured and tool-continuation behavior as tasks."""

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from zeekagent.adapters.engines.langgraph.execution.internal.application import (
    provider_capability_probe,
)
from zeekagent.adapters.models.internal.integrations.model_capabilities import (
    provider_capabilities,
)
from zeekagent.domain.errors import ServiceError


class ProbeModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=tools, **kwargs)


def model(responses):
    profile = {"tool_calling": True, "structured_output": False}
    return ProbeModel(
        responses=responses,
        profile=profile,
        metadata=provider_capabilities("chatdeepseek", "openai_chat").model_metadata(profile),
    )


async def test_probe_checks_tool_continuation_and_schema_in_addition_to_chat():
    selected = model(
        [
            AIMessage(content="OK"),
            AIMessage(
                content="",
                tool_calls=[{"name": "provider_capability_probe", "args": {}, "id": "probe-1"}],
            ),
            AIMessage(content="OK"),
            AIMessage(content='{"status":"ok"}'),
        ]
    )
    result = await provider_capability_probe.probe_capabilities(selected)
    assert {item.code for item in result.diagnostics} == {
        "provider_chat_verified",
        "provider_tool_continuation_verified",
        "provider_structure_verified",
    }


async def test_successful_chat_cannot_hide_a_missing_tool_call():
    with pytest.raises(ServiceError) as failure:
        await provider_capability_probe.probe_capabilities(
            model([AIMessage(content="OK"), AIMessage(content="No tool call.")])
        )
    assert failure.value.details["stage"] == "tool_call"


async def test_invalid_structured_output_cannot_mark_the_provider_valid():
    selected = model([AIMessage(content="OK"), AIMessage(content='{"status":"wrong"}')])
    selected.profile = {"tool_calling": False, "structured_output": False}
    with pytest.raises(ServiceError) as failure:
        await provider_capability_probe.probe_capabilities(selected)
    assert failure.value.details["reason"] == "structured_validation_failed"
