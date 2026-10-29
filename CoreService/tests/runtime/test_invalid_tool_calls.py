"""Malformed model tool calls remain recoverable through the public conversation history."""

import json

import httpx2

from tests.integrations.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads


async def test_invalid_tool_arguments_produce_a_durable_error_and_allow_the_next_turn(execution):
    runs, driver, session, requests, _, _ = execution
    malformed = tool_stream(
        [("read_artifact", {}), ("read_artifact", {"artifact_id": "missing-artifact"})]
    ).replace('"arguments": "{}"', '"arguments": "not-json"')

    def handle(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=malformed if len(requests) == 1 else chat_stream(),
        )

    credentials = driver.factory_builder(driver.policy.authorize).credentials
    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(handle)
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    history = await messages(runs, session)
    errors = [item for item in history if item["role"] == "tool"]
    assert len(errors) == 2
    repaired = next(
        item for item in errors if item["content_blocks"][0]["tool_call_id"] == "call_0"
    )
    assert repaired["content_blocks"][0]["data"]["status"] == "error"
    assert repaired["content_blocks"][0]["text"]
    attempts = await ExecutionReads(runs.database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert sum(item["kind"] == "tool" for item in attempts.items) == 1

    followup = await accept(runs, session, "followup")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(followup.id)).status == "succeeded"
    results = [item for item in requests[-1]["messages"] if item["role"] == "tool"]
    assert {item["tool_call_id"] for item in results} == {"call_0", "call_1"}
    assert results[0]["content"]
    assert (
        sum(
            item["role"] == "tool" and item["content_blocks"][0]["tool_call_id"] == "call_0"
            for item in await messages(runs, session)
        )
        == 1
    )
