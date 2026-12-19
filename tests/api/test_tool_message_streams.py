"""Argument snapshots, replay identity, and final output remain transactional."""

import json

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_execution import events, fragment
from tests.api.test_execution import execution as execution
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.tool_streams import ToolCallFragment
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock


def tool_part(key, text, *, index=0, call_id="call_one", name="read_file", mode="snapshot"):
    return ToolCallFragment(
        event_key=key, block_index=index, text=text, tool_call_id=call_id, tool_name=name, mode=mode
    )


async def opened(execution):
    _, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "model", kind="model")
    message = await streams.open(attempt.id)
    return attempt, message


async def test_replayed_tool_snapshots_are_idempotent_and_changed_reuse_rolls_back(app, execution):
    run, _, _, streams = execution
    attempt, message = await opened(execution)
    parts = [tool_part("one", '{"path":'), tool_part("two", '{"path":"a"}')]
    saved = await streams.append(attempt.id, parts)
    assert await streams.append(attempt.id, parts) == saved
    before = await events(app, run.id)
    with pytest.raises(ServiceError) as error:
        await streams.append(attempt.id, [tool_part("new", "{}"), tool_part("two", '{"x":1}')])
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert await HistoryService(streams.database).get_message(message.id) == saved
    assert await events(app, run.id) == before
    changes = [event.payload for event in before if event.type == "tool_call.delta"]
    assert [item["arguments_delta"] for item in changes] == ['{"path":', '"a"}']


async def test_late_tool_identity_publishes_the_whole_saved_prefix_once(app, execution):
    run, _, _, streams = execution
    attempt, _ = await opened(execution)
    first = await streams.append(attempt.id, [tool_part("one", '{"x":', call_id=None, name=None)])
    assert first.content_blocks[0].text == '{"x":'
    assert not [event for event in await events(app, run.id) if event.type == "tool_call.delta"]
    second = await streams.append(attempt.id, [tool_part("two", '{"x":1}')])
    changes = [
        event.payload for event in await events(app, run.id) if event.type == "tool_call.delta"
    ]
    assert len(changes) == 1
    assert changes[0]["arguments_delta"] == '{"x":1}'
    assert changes[0]["delta_index"] == 0
    assert changes[0]["block_id"] == first.content_blocks[0].block_id
    assert second.content_blocks[0].tool_call_id == "call_one"


async def test_replaced_native_snapshot_resets_only_its_tool_block(app, execution):
    run, _, _, streams = execution
    attempt, _ = await opened(execution)
    await streams.append(
        attempt.id,
        [tool_part("one", '{"x":1}'), tool_part("other", '{"y":2}', index=1, call_id="call_two")],
    )
    updated = await streams.append(attempt.id, [tool_part("replace", '{"z":3}')])
    changes = [
        event.payload for event in await events(app, run.id) if event.type == "tool_call.delta"
    ]
    assert changes[-1]["arguments_reset"] is True
    assert changes[-1]["arguments_delta"] == '{"z":3}'
    assert changes[-1]["delta_index"] == 1
    assert [block.text for block in updated.content_blocks] == ['{"z":3}', '{"y":2}']
    with pytest.raises(ServiceError, match="call identity"):
        await streams.append(attempt.id, [tool_part("bad-id", "{}", call_id="reused")])
    assert (await events(app, run.id))[-1].payload == changes[-1]


async def test_final_tool_blocks_follow_call_identity_even_when_provider_reorders_them(
    app, execution
):
    run, journal, _, streams = execution
    attempt, _ = await opened(execution)
    pending = await streams.append(
        attempt.id,
        [
            fragment("text", "Checking", index=0),
            tool_part("one", '{"path": "a"}', index=1),
            tool_part("two", '{"path":', index=2, call_id="call_two"),
            tool_part("tail", '"b"}', index=2, call_id="call_two", mode="append"),
        ],
    )
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(
        attempt.id,
        [
            ContentBlock(type="text", text="Checking"),
            ContentBlock(
                type="tool_call", tool_call_id="call_two", tool_name="read_file", data={"path": "b"}
            ),
            ContentBlock(
                type="tool_call", tool_call_id="call_one", tool_name="read_file", data={"path": "a"}
            ),
        ],
    )
    assert [block.block_id for block in final.content_blocks] == [
        block.block_id for block in pending.content_blocks
    ]
    changes = [event for event in await events(app, run.id) if event.type == "tool_call.delta"]
    assert len(changes) == 3
    assert all(event.payload["source"] == "stream" for event in changes)
    assert all(block.text is None for block in final.content_blocks[1:])
    for event in changes:
        assert_design_schema("ServerEvent", event.model_dump(mode="json"))


async def test_final_only_prose_appends_after_the_tool_already_published(execution):
    _, journal, _, streams = execution
    attempt, _ = await opened(execution)
    pending = await streams.append(attempt.id, [tool_part("first", '{"path":"a"}')])
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(
        attempt.id,
        [
            ContentBlock(type="text", text="Inspecting the result."),
            ContentBlock(
                type="tool_call", tool_call_id="call_one", tool_name="read_file", data={"path": "a"}
            ),
        ],
    )
    assert [block.type for block in final.content_blocks] == ["tool_call", "text"]
    assert final.content_blocks[0].block_id == pending.content_blocks[0].block_id
    assert final.content_blocks[1].text == "Inspecting the result."


async def test_sealing_backfills_unobserved_final_arguments_once(app, execution):
    run, journal, _, streams = execution
    attempt, _ = await opened(execution)
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(
        attempt.id,
        [
            ContentBlock(
                type="tool_call", tool_call_id="call_one", tool_name="read_file", data={"path": "a"}
            )
        ],
    )
    assert await streams.seal(attempt.id, final.content_blocks) == final
    changes = [
        event.payload for event in await events(app, run.id) if event.type == "tool_call.delta"
    ]
    assert len(changes) == 1
    assert changes[0]["source"] == "final"
    assert changes[0]["block_id"] == final.content_blocks[0].block_id
    assert json.loads(changes[0]["arguments_delta"]) == {"path": "a"}
    assert changes[0]["operation_id"] is None


@pytest.mark.parametrize("status", ["failed", "cancelled"])
async def test_incomplete_tool_json_is_preserved_without_executable_arguments(execution, status):
    _, journal, _, streams = execution
    attempt, _ = await opened(execution)
    pending = await streams.append(attempt.id, [tool_part("part", '{"path":')])
    await journal.finish_attempt(attempt.id, status)
    final = await streams.seal(attempt.id)
    assert final.status == "failed"
    assert final.content_blocks == pending.content_blocks
    assert final.content_blocks[0].text == '{"path":'
    assert final.content_blocks[0].data is None
