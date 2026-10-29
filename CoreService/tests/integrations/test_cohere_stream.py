"""Native Cohere streams expose tool arguments before completion and reject broken endings."""

import asyncio
import json

import httpx2
import pytest
from langchain_core.exceptions import ModelAPIError

from tests.integrations.cohere_responses import cohere_response
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatcohere"], indirect=True)


async def authorize(*args):
    pass


def frames(response):
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


async def test_parallel_tool_arguments_arrive_before_the_terminal_event(common_sdk, credentials):
    root, identifier, reference = common_sdk
    release = asyncio.Event()
    terminal_sent = False

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            nonlocal terminal_sent
            base = frames(cohere_response(tool=True))
            yield event(base[0]).encode()
            yield event(
                {"type": "tool-plan-delta", "delta": {"message": {"tool_plan": "Use two tools."}}}
            ).encode()
            for index in range(2):
                value = json.loads(json.dumps(base[1]))
                value["index"] = index
                value["delta"]["message"]["tool_calls"]["id"] = f"tool-{index}"
                yield event(value).encode()
                yield event(
                    {
                        "type": "tool-call-delta",
                        "index": index,
                        "delta": {
                            "message": {"tool_calls": {"function": {"arguments": '{"value":'}}}
                        },
                    }
                ).encode()
            await asyncio.wait_for(release.wait(), 8)
            for index in range(2):
                yield event(
                    {
                        "type": "tool-call-delta",
                        "index": index,
                        "delta": {
                            "message": {
                                "tool_calls": {"function": {"arguments": str(index + 2) + "}"}}
                            }
                        },
                    }
                ).encode()
                yield event({"type": "tool-call-end", "index": index}).encode()
            terminal_sent = True
            yield event(base[-1]).encode()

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
    total = None
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=20) as model:
        async for chunk in model.astream("Use two tools."):
            if any(call.get("args") for call in chunk.tool_call_chunks) and not release.is_set():
                assert not terminal_sent
                release.set()
            total = chunk if total is None else total + chunk
    assert release.is_set() and terminal_sent
    assert [(call["id"], call["args"]) for call in total.tool_calls] == [
        ("tool-0", {"value": 2}),
        ("tool-1", {"value": 3}),
    ]
    assert total.additional_kwargs["tool_plan"] == "Use two tools."
    assert "Use two tools." in json.dumps(total.content)
    assert total.usage_metadata["total_tokens"] == 5


@pytest.mark.parametrize(
    "case", ["missing_end", "open_tool", "orphan_delta", "duplicate_end", "provider_error"]
)
async def test_invalid_stream_cannot_finish_successfully(common_sdk, credentials, case):
    root, identifier, reference = common_sdk
    body = frames(cohere_response())
    if case == "missing_end":
        body.pop()
    elif case == "open_tool":
        body = [
            value
            for value in frames(cohere_response(tool=True))
            if value["type"] != "tool-call-end"
        ]
    elif case == "orphan_delta":
        body = [
            value
            for value in frames(cohere_response(tool=True))
            if value["type"] != "tool-call-start"
        ]
    elif case == "duplicate_end":
        body.append(body[-1])
    else:
        body[-1]["delta"].update(finish_reason="ERROR", error="Generation failed.")

    def respond(request):
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text="".join(map(event, body))
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        with pytest.raises(ModelAPIError if case == "provider_error" else ServiceError):
            await model.ainvoke("Hello")


async def test_public_citations_are_retained_in_message_metadata(common_sdk, credentials):
    root, identifier, reference = common_sdk
    body = frames(cohere_response())
    body.insert(
        1,
        {
            "type": "citation-start",
            "index": 0,
            "delta": {
                "message": {
                    "citations": {
                        "start": 0,
                        "end": 5,
                        "text": "Hello",
                        "sources": [{"type": "document", "id": "public-doc"}],
                    }
                }
            },
        },
    )

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text="".join(map(event, body))
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    assert "public-doc" in json.dumps(answer.additional_kwargs["cohere_citations"])
