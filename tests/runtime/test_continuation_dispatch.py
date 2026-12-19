"""A stale recovery entry cannot monopolize service dispatch or bypass copy readiness."""

import pytest
from sqlalchemy import update

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_run_continuation import continuation, fail_then_resume
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.resources import SessionCreate


async def test_claim_excludes_live_worker_ids_from_regular_queue(execution):
    runs, _, session, *_ = execution
    excluded = await accept(runs, session, "still-owned")
    other = await ResourceService(runs.database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), "next-session"
    )
    available = await accept(runs, other.body["id"], "available")

    claimed = await runs.claim("second-worker", excluded_run_ids=(excluded.id,))
    assert claimed.id == available.id
    assert (await runs.get(excluded.id)).status == "queued"
    assert (await runs.claim("first-worker")).id == excluded.id


@pytest.mark.parametrize("condition", ["unknown_effect", "copy_not_ready"])
async def test_unavailable_continuation_does_not_block_other_sessions(
    execution, tmp_path, monkeypatch, condition
):
    runs, driver, session, *_ = execution
    if condition == "copy_not_ready":
        session = await workspace_session(execution, tmp_path / "project")
    fail_then_resume(execution, monkeypatch)
    run = await accept(runs, session)
    claimed = await runs.claim("first")
    operation = await driver.processes.operations.register(
        "late-effect",
        {"tool": "test"},
        {},
        ExecutionContext(mode="trusted_local"),
        run_id=run.id,
        generation=run.generation,
    )
    await driver.execute(claimed)
    current = await runs.get(run.id)
    service = RunContinuationService(runs, driver.connections.saver)
    await service.resume(run.id, continuation(current), current.version, "continue")
    # Seed a late recovery/copy projection after admission, before another worker claims it.
    async with runs.database.transaction() as transaction:
        if condition == "unknown_effect":
            await transaction.connection.execute(
                update(operations)
                .where(operations.c.id == operation.id)
                .values(
                    status="unknown",
                    snapshot_json=operation.model_copy(update={"status": "unknown"}).model_dump(
                        mode="json"
                    ),
                )
            )
        else:
            copy, *_ = await services(execution, session)
            await transaction.connection.execute(
                update(working_copies)
                .where(working_copies.c.id == copy.id)
                .values(
                    status="preparing",
                    snapshot_json=copy.model_copy(update={"status": "preparing"}).model_dump(
                        mode="json"
                    ),
                )
            )
    other = await ResourceService(runs.database).create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
        "other",
    )
    next_run = await accept(runs, other.body["id"], "other-turn")
    assert (await runs.claim("second")).id == next_run.id
    if condition == "unknown_effect":
        assert (await runs.get(run.id)).status == "recovery_required"
        async with runs.database.transaction() as transaction:
            await transaction.connection.execute(
                update(operations)
                .where(operations.c.id == operation.id)
                .values(
                    status="not_started",
                    snapshot_json=operation.model_dump(mode="json"),
                )
            )
        assert await runs.claim("third") is None
    else:
        async with runs.database.transaction() as transaction:
            await transaction.connection.execute(
                update(working_copies)
                .where(working_copies.c.id == copy.id)
                .values(
                    status="ready",
                    snapshot_json=copy.model_dump(mode="json"),
                )
            )
        assert (await runs.claim("third")).id == run.id
