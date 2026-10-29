"""Native provider tool arguments remain observable and resumable as committed message data."""

import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.integrations.test_models import binding
from tests.runtime.test_graph_stream import assistant_messages, graph
from tests.runtime.test_graph_stream import observed as observed
from tests.runtime.tool_call_protocols import ARGUMENTS, GatedToolStream
from zeekagent.modules.agent.internal.application.run_snapshots import RunSnapshotService
from zeekagent.modules.agent.internal.runtime.delivery_stage import WorkflowStageMiddleware
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.storage.internal.persistence.event_log import EventScope


@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses", "anthropic_messages"])
@pytest.mark.parametrize("workflow_gated", [False, True], ids=["direct", "gated"])
async def test_native_tool_argument_stream_and_snapshot_preserve_the_same_block(
    app, observed, protocol, workflow_gated
):
    run, observer, projection = observed
    scope = EventScope(run_id=run.id)
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    captured = None
    provider_stream = GatedToolStream(protocol)

    async def authorize(selected):
        assert selected.model_ref == "test/test-model"

    factory = ModelFactory(
        app.state.credentials,
        authorize,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=provider_stream,
            )
        ),
    )
    async with factory.open(binding(protocol), callbacks=[observer]) as model:
        compiled = graph(
            app,
            model,
            middleware=[WorkflowStageMiddleware(run, "implementation")] if workflow_gated else [],
        )
        try:
            async with await compiled.astream_events(
                {"messages": [HumanMessage(content="Read the file.")]},
                {"configurable": {"thread_id": run.thread_id}},
                version="v3",
            ) as stream:
                async for event in stream:
                    await projection.consume(event)
                    if event["method"] == "messages" and isinstance(
                        event["params"]["data"][0], dict
                    ):
                        payload = event["params"]["data"][0]
                        fields = payload.get("delta", {}).get("fields", {})
                        if captured is None and fields.get("args") == '{"path":':
                            await projection.flush()
                            captured = await RunSnapshotService(
                                app.state.connections.business
                            ).capture(run.id)
                            provider_stream.release.set()
                await stream.output()
        finally:
            provider_stream.release.set()
            await projection.finalize()
    assert captured is not None
    pending = [
        block
        for message in captured.messages
        for block in message.content_blocks
        if block.type == "tool_call"
    ]
    assert len(pending) == 1
    assert pending[0].text == '{"path":'
    assert pending[0].data is None
    events = (await app.state.events.read(scope, cursor)).events
    changes = [event for event in events if event.type == "tool_call.delta"]
    assert changes
    for event in changes:
        assert_design_schema("ServerEvent", event.model_dump(mode="json"))
        assert event.payload["tool_call_id"] == "call_one"
        assert event.payload["tool_name"] == "read_file"
        assert event.payload["operation_id"] is None
        assert event.payload["block_id"] == pending[0].block_id
    assert [event.payload["delta_index"] for event in changes] == list(range(len(changes)))
    assert "".join(event.payload["arguments_delta"] for event in changes) == ARGUMENTS
    messages = await assistant_messages(app, run)
    final = next(block for block in messages[0]["content_blocks"] if block["type"] == "tool_call")
    assert final["block_id"] == pending[0].block_id
    assert final["data"] == json.loads(ARGUMENTS)
    assert messages[0]["status"] == "completed"
    resumed = (await app.state.events.read(scope, captured.snapshot_cursor)).events
    tail = [event for event in resumed if event.type == "tool_call.delta"]
    assert (
        pending[0].text + "".join(event.payload["arguments_delta"] for event in tail) == ARGUMENTS
    )
