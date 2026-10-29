"""Synchronous native clients retain structured input, live tool streams, and raw usage."""

import asyncio
import json

import httpx2
import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize(
    "common_sdk",
    [
        "chatai21",
        "chatpipeshift",
        "chatcloudflareworkersai",
        "chatgradient",
        "chatparallel",
        "chatkserve",
        "chatpredictionguard",
        "chatxinference",
        "chatdiffbot",
        "chatseekrflow",
        "azureaichatcompletionsmodel",
        "chatdatabricks",
    ],
    indirect=True,
)


async def authorize(*args):
    pass


@pytest.mark.parametrize("with_choices", [False, True])
async def test_streamed_error_cannot_become_a_successful_empty_answer(
    common_sdk, credentials, with_choices
):
    root, identifier, reference = common_sdk
    value = {"error": {"message": "private upstream detail"}}
    if with_choices:
        value.update(id="error_stream", choices=[])
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=event(value) + "data: [DONE]\n\n",
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        with pytest.raises((ServiceError, ModelAPIError)) as failure:
            await model.ainvoke("Hello")
    assert "private upstream detail" not in str(failure.value)


@pytest.mark.parametrize("effort", [None, "none", "high"])
async def test_effort_setting_preserves_omission_and_exact_native_value(
    common_sdk, credentials, effort
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = effort
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        assert (await model.ainvoke("Hello")).text == "Hello"
    if effort is None:
        assert "reasoning_effort" not in sent[0]
    else:
        assert sent[0]["reasoning_effort"] == effort


async def test_image_tool_history_and_nested_schema_remain_structured(common_sdk, credentials):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.name = "custom/new-model"
    sent = []
    schema = {
        "type": "object",
        "properties": {
            "item": {
                "type": "object",
                "properties": {"tag": {"type": ["string", "null"], "default": None}},
                "required": ["tag"],
                "additionalProperties": False,
            }
        },
        "required": ["item"],
        "additionalProperties": False,
    }

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    history = [
        HumanMessage(
            content=[
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AA==", "detail": "high"},
                }
            ]
        ),
        AIMessage(
            content="",
            tool_calls=[{"name": "lookup", "args": {"item": {"tag": None}}, "id": "original_call"}],
        ),
        ToolMessage(content="Found", tool_call_id="original_call"),
    ]
    before = [message.model_dump() for message in history]
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        answer = await model.bind_tools(
            [{"type": "function", "function": {"name": "lookup", "parameters": schema}}]
        ).ainvoke(history, stop=["END"])
    assert answer.text == "Hello"
    assert sent[0]["model"] == "custom/new-model"
    assert sent[0]["messages"][0]["content"][0]["image_url"]["detail"] == "high"
    assert sent[0]["messages"][1]["tool_calls"][0]["id"] == "original_call"
    assert sent[0]["messages"][2]["tool_call_id"] == "original_call"
    assert sent[0]["tools"][0]["function"]["parameters"] == schema
    assert sent[0]["stop"] == ["END"]
    limit_field = (
        "max_completion_tokens"
        if identifier in {"chatpredictionguard", "azureaichatcompletionsmodel"}
        else "max_tokens"
    )
    assert sent[0][limit_field] == 128
    if identifier == "chatai21":
        assert "stream_options" not in sent[0]
    assert [message.model_dump() for message in history] == before


@pytest.mark.parametrize(
    "case", ["missing", "partial", "boolean", "fractional", "conflict", "duplicate"]
)
async def test_only_complete_consistent_actual_usage_is_reported(common_sdk, credentials, case):
    root, identifier, reference = common_sdk
    usage = {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}
    if case == "partial":
        usage.pop("total_tokens")
    elif case == "boolean":
        usage["completion_tokens"] = True
    elif case == "fractional":
        usage["completion_tokens"] = 1.5

    def respond(request):
        chunk = {"id": "same", "choices": [{"index": 0, "delta": {"content": "Hello"}}]}
        content = event(chunk)
        if case != "missing":
            content += event({"id": "same", "choices": [], "usage": usage})
        if case in {"conflict", "duplicate"}:
            content += event(
                {
                    "id": "same",
                    "choices": [],
                    "usage": usage if case == "duplicate" else {**usage, "total_tokens": 8},
                }
            )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=content + "data: [DONE]\n\n"
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    if case == "duplicate":
        assert answer.usage_metadata["total_tokens"] == 5
    else:
        assert answer.usage_metadata is None


async def test_parallel_tool_fragments_arrive_before_the_response_finishes(common_sdk, credentials):
    root, identifier, reference = common_sdk
    release = asyncio.Event()

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            def call(index, args, *, start=False):
                tool = {"index": index, "function": {"arguments": args}}
                if start:
                    tool.update(id=f"call_{index}", type="function")
                    tool["function"]["name"] = "double"
                return event(
                    {
                        "id": "same",
                        "choices": [
                            {"index": 0, "delta": {"tool_calls": [tool]}, "finish_reason": None}
                        ],
                    }
                ).encode()

            yield call(0, '{"value":', start=True)
            await release.wait()
            yield call(1, '{"value":', start=True)
            yield call(0, "6}")
            yield call(1, "9}")
            yield b"data: [DONE]\n\n"

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=Stream()
            )
        ),
    )
    try:
        async with factory.open(selected_sdk(identifier, reference), timeout_seconds=10) as model:
            stream = model.astream("Use tools")
            first = await asyncio.wait_for(anext(stream), 5)
            assert first.tool_call_chunks[0]["args"] == '{"value":'
            assert not release.is_set()
            release.set()
            total = first
            async for chunk in stream:
                total += chunk
            assert [(call["id"], call["args"]) for call in total.tool_calls] == [
                ("call_0", {"value": 6}),
                ("call_1", {"value": 9}),
            ]
    finally:
        release.set()


async def test_changed_stream_identity_is_rejected(common_sdk, credentials):
    root, identifier, reference = common_sdk

    def respond(request):
        content = "".join(
            event({"id": identity, "choices": [{"index": 0, "delta": {"content": "text"}}]})
            for identity in ["first", "second"]
        )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=content + "data: [DONE]\n\n"
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        with pytest.raises(ServiceError):
            await model.ainvoke("Hello")
