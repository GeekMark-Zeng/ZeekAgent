"""Startup seals partial journals without claiming unknown effects or inventing usage."""

from tests.api.test_execution import app as app
from tests.api.test_execution import events, fragment
from tests.api.test_execution import execution as execution
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.runs import Usage
from zeekagent.modules.service.internal.application.execution_recovery import ExecutionRecovery
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.modules.storage.internal.application.history import HistoryService


async def test_unreadable_native_checkpoint_is_quarantined_without_breaking_startup(app, execution):
    run, _, _, _ = execution
    await app.state.runs.recover_interrupted()

    class UnreadableSaver:
        async def aget_tuple(self, config):
            raise ValueError("Private checkpoint decoding detail")

    await ExecutionRecovery(app.state.runs, UnreadableSaver()).reconcile()
    current = await app.state.runs.get(run.id)
    assert current.status == "recovery_required"
    assert current.checkpoint_sync == "mismatch"
    assert "Private checkpoint" not in str(await events(app, run.id))


async def test_startup_seals_orphans_once_and_keeps_known_messages_and_unknown_effects(
    app, execution
):
    run, journal, invocation, streams = execution
    complete = await journal.begin_attempt(invocation.id, "known", kind="model")
    await streams.open(complete.id)
    await streams.append(complete.id, [fragment("complete", "Known response")])
    await journal.finish_attempt(
        complete.id,
        "succeeded",
        usage=Usage(input_tokens=2, output_tokens=1, total_tokens=3, source="provider"),
    )
    original = await streams.seal(complete.id)
    interrupted = await journal.begin_attempt(invocation.id, "lost", kind="model")
    partial = await streams.open(interrupted.id)
    await streams.append(interrupted.id, [fragment("partial", "Partial response")])
    operation = await app.state.operations.register(
        "unknown-effect",
        {"tool": "run_shell"},
        {"path": "workspace"},
        ExecutionContext(mode="trusted_local"),
        run_id=run.id,
        generation=run.generation,
        invocation_id=invocation.id,
    )
    await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.recover()
    await app.state.runs.recover_interrupted()
    recovery = ExecutionRecovery(app.state.runs, app.state.connections.saver)
    await recovery.reconcile()
    assert (await app.state.operations.get(operation.id)).status == "unknown"
    current = await app.state.runs.get(run.id)
    assert current.status == "recovery_required"
    assert current.usage.total_tokens is None
    assert await HistoryService(journal.database).get_message(original.id) == original
    retained = await HistoryService(journal.database).get_message(partial.id)
    assert retained.status == "failed"
    assert retained.content_blocks[0].text == "Partial response"
    reads = ExecutionReads(journal.database)
    attempts = await reads.page(run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None)
    assert [(item["id"], item["status"]) for item in attempts.items] == [
        (complete.id, "succeeded"),
        (interrupted.id, "failed"),
    ]
    assert (await reads.invocation(invocation.id)).status == "failed"
    before = await events(app, run.id)
    await recovery.reconcile()
    assert await events(app, run.id) == before
