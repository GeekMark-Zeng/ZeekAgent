"""Receipt availability never exposes another session's process identities."""

from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.resources import SessionCreate


async def test_claimed_receipts_are_available_only_in_their_session(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    database = parent.journal.database
    offered = await reusable_processes(parent, snapshot)
    identifier = next(iter(offered))
    claimed = frozenset({identifier, "missing-receipt"})
    assert await ReportReceiptQueries(database, parent.run.id).known_ids(claimed) == {identifier}
    assert await ReportReceiptQueries(database, parent.run.id).known_ids(claimed, True) == {
        identifier
    }
    next_run = await accept(execution[0], parent.run.session_id, "next-receipt-run")
    assert await ReportReceiptQueries(database, next_run.id).known_ids(claimed) == {identifier}

    sibling = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), "foreign-receipt-session"
    )
    foreign = await accept(execution[0], sibling.body["id"], "foreign-receipt-run")
    assert await ReportReceiptQueries(database, foreign.id).known_ids(claimed) == frozenset()
    assert await ReportReceiptQueries(database, "missing-run").known_ids(claimed) == frozenset()
    assert await ReportReceiptQueries(database, parent.run.id).known_ids(frozenset()) == frozenset()


async def test_failed_execution_remains_citable_as_a_failure_only(execution, tmp_path, monkeypatch):
    parent, _ = await validation_run(execution, tmp_path, monkeypatch, exit_code=1)
    database = parent.journal.database
    async with database.engine.connect() as connection:
        identifier = await connection.scalar(
            select(processes.c.id).where(processes.c.run_id == parent.run.id)
        )
    assert identifier
    query = ReportReceiptQueries(database, parent.run.id)
    claimed = frozenset({identifier})
    assert await query.known_ids(claimed) == claimed
    assert await query.known_ids(claimed, True) == frozenset()
