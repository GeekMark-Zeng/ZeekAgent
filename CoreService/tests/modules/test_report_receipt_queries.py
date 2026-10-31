"""Receipt availability never exposes another session's process identities."""

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.domain.resources import SessionCreate
from zeekagent.modules.agent.internal.runtime.verification_reuse import reusable_processes
from zeekagent.modules.execution.api.resources import ResourceService
from zeekagent.modules.storage.api.report_receipts import ReportReceiptQueries


async def test_claimed_receipts_are_available_only_in_their_session(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    database = parent.journal.database
    offered = await reusable_processes(parent, snapshot)
    identifier = next(iter(offered))
    claimed = frozenset({identifier, "missing-receipt"})
    assert await ReportReceiptQueries(database, parent.run.id).known_ids(claimed) == {identifier}
    next_run = await accept(execution[0], parent.run.session_id, "next-receipt-run")
    assert await ReportReceiptQueries(database, next_run.id).known_ids(claimed) == {identifier}

    sibling = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), "foreign-receipt-session"
    )
    foreign = await accept(execution[0], sibling.body["id"], "foreign-receipt-run")
    assert await ReportReceiptQueries(database, foreign.id).known_ids(claimed) == frozenset()
    assert await ReportReceiptQueries(database, "missing-run").known_ids(claimed) == frozenset()
    assert await ReportReceiptQueries(database, parent.run.id).known_ids(frozenset()) == frozenset()
