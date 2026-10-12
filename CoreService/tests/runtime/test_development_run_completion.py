"""Only satisfied goals release their development reservations across run terminal paths."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.domain.runs import PhaseSummary, RunCancel
from zeekagent.persistence.development_repository import abandon_development, get_development


@pytest.mark.parametrize("repaired", [False, True])
async def test_latest_verification_outcome_controls_task_completion(execution, repaired):
    runs, driver, session, *_ = execution
    await accept(runs, session, mode="ultrabuild")
    source = await runs.claim("source")
    await driver.journal.phase(
        source.id,
        source.generation,
        PhaseSummary(
            phase="verify",
            status="failed",
            details={"reports": {"test": {"report": {"status": "blocked"}}}},
        ),
    )
    if repaired:
        await driver.journal.phase(
            source.id,
            source.generation,
            PhaseSummary(
                phase="verify",
                iteration=1,
                status="completed",
                details={"reports": {"test": {"report": {"status": "passed"}}}},
            ),
        )
    await runs.finish(source.id, source.generation, "succeeded")
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, source.development_id)
    assert development.status == ("completed" if repaired else "paused")


async def test_restart_settles_queued_cancellation_so_task_can_be_explicitly_abandoned(execution):
    runs, _, session, *_ = execution
    source = await accept(runs, session, mode="ultrabuild")
    await runs.cancel(
        source.id,
        RunCancel(expected_version=source.version, expected_generation=source.generation),
        source.version,
        "cancel",
    )
    await runs.recover_interrupted()
    assert (await runs.get(source.id)).status == "cancelled"
    async with runs.database.transaction() as transaction:
        abandoned = await abandon_development(transaction.connection, source.development_id)
    assert abandoned.status == "cancelled"
