"""Interfaze's own public side channels remain distinct from visible answer text."""

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chatinterfaze"], indirect=True)
@pytest.mark.parametrize("side_channel", ["fields", "tags"])
async def test_public_side_channels_are_preserved_once_without_leaking_tags(
    common_sdk, credentials, side_channel
):
    root, identifier, reference = common_sdk
    base = {
        "id": "native-stream",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
    }
    pieces = (
        ["He", "llo"] if side_channel == "fields" else ["<think>Public", " reasoning</think>Hello"]
    )
    frames = []
    for index, text in enumerate(pieces):
        frames.append(
            {
                **base,
                "precontext": "Provider context",
                **({"reasoning": "Public reasoning"} if side_channel == "fields" else {}),
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": text},
                        "finish_reason": "stop" if index else None,
                    }
                ],
            }
        )
    frames.append(
        {
            **base,
            "choices": [],
            "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
        }
    )

    def respond(request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(event(f) for f in frames) + "data: [DONE]\n\n",
        )

    async def authorize(binding):
        pass

    async with ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    ).open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    assert [b["reasoning"] for b in answer.content_blocks if b["type"] == "reasoning"] == [
        "Public reasoning"
    ]
    assert answer.additional_kwargs["precontext"] == "Provider context"
    assert answer.usage_metadata["total_tokens"] == 5
