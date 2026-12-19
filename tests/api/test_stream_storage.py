"""Streaming storage stays bounded without losing durable output or captured pages."""

from sqlalchemy import text

from tests.api.test_events import seed_run
from tests.api.test_execution import app as app
from tests.api.test_execution import execution as execution
from tests.api.test_execution import fragment
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.message_streams import MessageStreams
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app
from zeekagent.service.internal.application.execution_recovery import ExecutionRecovery


async def test_streaming_prefix_storage_is_bounded_by_the_final_message(execution):
    _, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "bounded-stream", kind="model")
    message = await streams.open(attempt.id)
    content = ("Storage observation for streamed output. " * 2000)[:51200]
    for index in range(200):
        await streams.append(
            attempt.id, [fragment(str(index), content[index * 256 : (index + 1) * 256])]
        )
    await journal.finish_attempt(attempt.id, "succeeded")
    final = await streams.seal(attempt.id)
    assert final.content_blocks[0].text == content
    assert final.version == 202
    async with journal.database.engine.connect() as connection:
        stored = await connection.scalar(
            text(
                "SELECT SUM(LENGTH(CAST(snapshot_json AS BLOB))) "
                "FROM zeek_message_versions WHERE message_id = :message"
            ),
            {"message": message.id},
        )
    assert stored < len(content.encode()) * 3


async def test_captured_page_preserves_a_partial_message_after_the_stream_advances(app, execution):
    run, journal, invocation, streams = execution
    attempt = await journal.begin_attempt(invocation.id, "captured-stream", kind="model")
    message = await streams.open(attempt.id)
    partial = await streams.append(attempt.id, [fragment("first", "Captured prefix")])
    history = HistoryService(journal.database)
    page = await history.list_messages(run.session_id, limit=50, cursor=None, snapshot_cursor=None)
    captured = await RunSnapshotService(journal.database).capture(run.id)
    saved = next(item for item in captured.messages if item.id == message.id)
    await streams.append(attempt.id, [fragment("second", " with a later suffix")])
    assert saved == partial
    restored = await history.list_messages(
        run.session_id, limit=50, cursor=None, snapshot_cursor=page.snapshot_cursor
    )
    assert restored.items == page.items
    retained = next(item for item in restored.items if item["id"] == message.id)
    assert retained == partial.model_dump(mode="json")
    current = await history.get_message(message.id)
    assert current.content_blocks[0].text == "Captured prefix with a later suffix"
    assert current.version > saved.version


async def test_restart_recovers_the_latest_partial_and_keeps_fragment_replay_idempotent(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data", user_home=tmp_path / "home")
    original = create_app(settings, start_executor=False)
    async with original.router.lifespan_context(original):
        run = await seed_run(original)
        await original.state.runs.claim("stream-worker")
        database = original.state.connections.business
        journal = ExecutionJournal(database)
        invocation = await journal.begin_invocation(
            run.id, 1, "main:1", agent_ref="builtin:zeekagent", model_ref="test/model"
        )
        attempt = await journal.begin_attempt(invocation.id, "interrupted", kind="model")
        streams = MessageStreams(database)
        message = await streams.open(attempt.id)
        for index in range(20):
            partial = await streams.append(attempt.id, [fragment(str(index), f"Part {index}. ")])
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened):
        await reopened.state.runs.recover_interrupted()
        await ExecutionRecovery(reopened.state.runs, reopened.state.connections.saver).reconcile()
        history = HistoryService(reopened.state.connections.business)
        recovered = await history.get_message(message.id)
        assert recovered.content_blocks == partial.content_blocks
        assert recovered.status == "failed"
        replayed = await MessageStreams(reopened.state.connections.business).append(
            attempt.id, [fragment("19", "Part 19. ")]
        )
        assert replayed == recovered
