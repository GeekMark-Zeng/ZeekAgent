"""Only satisfied goals release their development reservations across run terminal paths."""

import pytest
from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.storage.internal.persistence.development_files import reserve_paths
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    abandon_development,
    get_development,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.domain.runs import PhaseSummary, RunCancel


def required_phase(name="tests", status="blocked", *, stale=False, digest="original"):
    return PhaseSummary(
        phase="verify",
        status="completed" if status in {"passed", "skipped"} else "failed",
        details={
            "required_checks": [] if status == "skipped" else [name],
            "reports": {
                name: {
                    "required": status != "skipped",
                    "stale": stale,
                    "check_digest": digest,
                    "report": {"status": status},
                }
            },
        },
    )


@pytest.mark.parametrize(
    "continuation",
    ["no_checks", "unrelated_pass", "same_pass", "stale_pass", "changed_contract", "optional_skip"],
)
async def test_continued_reply_cannot_erase_unmet_verification_or_release_files(
    execution, tmp_path, continuation
):
    runs, driver, session, *_ = execution
    await accept(
        runs,
        session,
    )
    original = await runs.claim("first-segment")
    async with runs.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection, original.development_id, tmp_path, ["app.py"], "main"
        )
    await driver.journal.phase(original.id, original.generation, required_phase())
    await runs.finish(original.id, original.generation, "succeeded")
    await accept(
        runs,
        session,
        "follow-up",
        development_action="continue",
        development_id=original.development_id,
    )
    current = await runs.claim("follow-up-segment")
    phase = (
        PhaseSummary(phase="verify", status="skipped")
        if continuation == "no_checks"
        else required_phase(
            "review" if continuation == "unrelated_pass" else "tests",
            "skipped" if continuation == "optional_skip" else "passed",
            stale=continuation == "stale_pass",
            digest="weaker-contract" if continuation == "changed_contract" else "original",
        )
    )
    await driver.journal.phase(current.id, current.generation, phase)
    await runs.finish(current.id, current.generation, "succeeded")
    async with runs.database.engine.connect() as connection:
        development = await get_development(connection, original.development_id)
        reserved = await connection.scalar(
            select(development_file_reservations.c.path_key).where(
                development_file_reservations.c.development_id == original.development_id
            )
        )
    completed = continuation in {"same_pass", "changed_contract"}
    assert development.status == ("completed" if completed else "paused")
    assert reserved == (None if completed else "app.py")
    assert execution[3] == [], "Settlement must not start model calls for an informational reply."
    if continuation == "no_checks":
        await accept(
            runs,
            session,
            "verify-later",
            development_action="continue",
            development_id=original.development_id,
        )
        verified = await runs.claim("verified-segment")
        await driver.journal.phase(
            verified.id, verified.generation, required_phase(status="passed")
        )
        await runs.finish(verified.id, verified.generation, "succeeded")
        async with runs.database.engine.connect() as connection:
            assert (
                await get_development(connection, original.development_id)
            ).status == "completed"


async def test_independent_goal_does_not_inherit_old_verification_obligations(execution):
    runs, driver, session, *_ = execution
    await accept(
        runs,
        session,
    )
    original = await runs.claim("first-segment")
    await driver.journal.phase(original.id, original.generation, required_phase())
    await runs.finish(original.id, original.generation, "succeeded")
    async with runs.database.transaction() as transaction:
        await abandon_development(transaction.connection, original.development_id)
    await accept(runs, session, "new-goal", development_action="new")
    current = await runs.claim("new-goal-segment")
    assert current.development_id != original.development_id
    await driver.journal.phase(
        current.id, current.generation, PhaseSummary(phase="verify", status="skipped")
    )
    await runs.finish(current.id, current.generation, "succeeded")
    async with runs.database.engine.connect() as connection:
        assert (await get_development(connection, current.development_id)).status == "completed"


@pytest.mark.parametrize("evidence", ["absent", "empty", "unfinished"])
async def test_interrupted_verification_without_report_requires_later_complete_evidence(
    execution, evidence
):
    runs, driver, session, *_ = execution
    await accept(
        runs,
        session,
    )
    original = await runs.claim("interrupted-segment")
    interrupted = (
        required_phase(status="passed").model_copy(update={"status": "failed"})
        if evidence == "unfinished"
        else PhaseSummary(
            phase="verify",
            status="failed",
            reason="Verifier interrupted.",
            details={"reports": {}} if evidence == "empty" else {},
        )
    )
    await driver.journal.phase(
        original.id,
        original.generation,
        interrupted,
    )
    await runs.finish(original.id, original.generation, "succeeded")
    for key, phase, expected in [
        ("informational", PhaseSummary(phase="verify", status="skipped"), "paused"),
        (
            "empty-check",
            PhaseSummary(phase="verify", status="completed", details={"reports": {}}),
            "paused",
        ),
        ("verified", required_phase(status="passed"), "completed"),
    ]:
        await accept(
            runs,
            session,
            key,
            development_action="continue",
            development_id=original.development_id,
        )
        current = await runs.claim(key)
        await driver.journal.phase(current.id, current.generation, phase)
        await runs.finish(current.id, current.generation, "succeeded")
        async with runs.database.engine.connect() as connection:
            assert (await get_development(connection, original.development_id)).status == expected


@pytest.mark.parametrize("repaired", [False, True])
async def test_latest_verification_outcome_controls_task_completion(execution, repaired):
    runs, driver, session, *_ = execution
    await accept(
        runs,
        session,
    )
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
    source = await accept(
        runs,
        session,
    )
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
