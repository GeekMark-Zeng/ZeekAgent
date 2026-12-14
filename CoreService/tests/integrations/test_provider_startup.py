"""Cold model initialization must not block session acknowledgements or other HTTP work."""

import asyncio
import threading

import httpx2
import pytest

from tests.integrations.test_models import binding
from tests.integrations.test_models import credentials as credentials
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("stage", ["http", "model"])
async def test_cold_chat_adapter_initialization_leaves_the_event_loop_responsive(
    credentials, monkeypatch, stage
):
    import langchain_openai as models

    original = models.ChatOpenAI.__init__
    started = threading.Event()
    release = threading.Event()

    def slow_constructor(self, *args, **kwargs):
        started.set()
        release.wait(0.8)
        original(self, *args, **kwargs)

    if stage == "model":
        # The managed adapter subclasses ChatOpenAI and can already be imported.
        monkeypatch.setattr(models.ChatOpenAI, "__init__", slow_constructor)
    else:

        class SlowClient(httpx2.AsyncClient):
            def __init__(self, **kwargs):
                started.set()
                release.wait(0.8)
                super().__init__(**kwargs)

        monkeypatch.setattr(httpx2, "AsyncClient", SlowClient)

    async def authorize(_):
        pass

    async def open_model():
        async with ModelFactory(
            credentials, authorize, transport=httpx2.MockTransport(lambda request: None)
        ).open(binding("openai_chat")):
            pass

    task = asyncio.create_task(open_model())
    try:
        assert await asyncio.to_thread(started.wait, 2), "The real constructor was not reached"
        assert not task.done(), "Model initialization blocked all concurrent HTTP handling"
    finally:
        release.set()
        await task
