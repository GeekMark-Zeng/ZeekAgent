"""Parallel's public source metadata survives native worker projection."""

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chatparallel"], indirect=True)
async def test_parallel_public_sources_are_returned_with_the_answer(common_sdk, credentials):
    root, identifier, reference = common_sdk
    basis = [{"url": "https://source.example.test/article", "citations": ["Source excerpt"]}]

    async def authorize(binding):
        pass

    stream = (
        event(
            {
                "id": "parallel_response",
                "choices": [{"index": 0, "delta": {"content": "Answer"}, "finish_reason": "stop"}],
                "basis": basis,
                "interaction_id": "interaction_example",
            }
        )
        + "data: [DONE]\n\n"
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        result = await model.ainvoke("Find a source")
    assert result.text == "Answer"
    assert result.response_metadata["basis"] == basis
    assert result.response_metadata["interaction_id"] == "interaction_example"
