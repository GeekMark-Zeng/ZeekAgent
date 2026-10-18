"""Scope revisions follow tasks, not queued turns or individual execution attempts."""

import asyncio

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.domain.runs import RunInputCreate, TurnCreate
from zeekagent.domain.task_constraints import TaskConstraintProposal
from zeekagent.persistence.task_constraints import apply_proposal, read_scope, scope_id
from zeekagent.persistence.task_scope_admission import file_admission


async def resolve_initial(runs, run):
    async with runs.database.transaction() as transaction:
        state = await read_scope(transaction.connection, scope_id(run))
        return await apply_proposal(
            transaction.connection,
            state,
            TaskConstraintProposal(
                action="keep",
                evidence="",
                write_scope=None,
                release_ids=[],
                question="",
            ),
        )


async def test_scope_without_development_survives_multiple_retry_identities(execution):
    runs, _, session, *_ = execution
    run = (await accept(runs, session)).model_copy(update={"development_id": None})
    first = run.model_copy(update={"id": "retry-one", "retry_of_run_id": run.id})
    second = first.model_copy(update={"id": "retry-two", "retry_of_run_id": first.id})
    assert scope_id(run) == scope_id(first) == scope_id(second)


async def steer(runs, run, text, key):
    current = await runs.get(run.id)
    return await RunInputService(runs.database).submit(
        current.id,
        RunInputCreate(
            kind="steer",
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": text}]},
        ),
        current.version,
        key,
    )


async def test_queued_followup_does_not_change_active_task_scope(execution):
    runs, _, session, *_ = execution
    source = await accept(runs, session)
    await runs.claim("scope-owner")
    before = await resolve_initial(runs, source)
    queued = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Do not edit in the next turn."}]},
            development_action="continue",
            development_id=source.development_id,
        ),
        "queued-scope",
    )
    async with runs.database.engine.connect() as connection:
        assert await read_scope(connection, scope_id(source)) == before
    await runs.finish(source.id, source.generation, "succeeded")
    next_run = await runs.claim("next-scope")
    assert next_run.id == queued.body["run_id"]
    async with runs.database.engine.connect() as connection:
        after = await read_scope(connection, scope_id(next_run))
    assert after.pending and after.sequence == before.sequence + 1


async def test_stale_scope_decision_cannot_release_a_new_input_barrier(execution):
    runs, _, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("scope-owner")
    async with runs.database.engine.connect() as connection:
        old = await read_scope(connection, scope_id(run))
    await steer(runs, run, "Do not modify files.", "new-limit")
    with pytest.raises(ServiceError, match="superseded"):
        async with runs.database.transaction() as transaction:
            await apply_proposal(
                transaction.connection,
                old,
                TaskConstraintProposal(
                    action="keep",
                    evidence="",
                    write_scope=None,
                    release_ids=[],
                    question="",
                ),
            )
    async with runs.database.engine.connect() as connection:
        current = await read_scope(connection, scope_id(run))
    assert current.pending and current.sequence == old.sequence + 1


async def test_input_acceptance_waits_for_short_file_commit_then_closes_new_writes(
    execution, tmp_path
):
    runs, _, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("scope-owner")
    await resolve_initial(runs, run)
    async with file_admission(runs.database, run, tmp_path, [("file.txt", "create", False)]):
        pending = asyncio.create_task(steer(runs, run, "Stop modifying files.", "stop"))
        await asyncio.sleep(0)
        assert not pending.done()
        (tmp_path / "file.txt").write_text("completed before acceptance")
    await asyncio.wait_for(pending, 5)
    with pytest.raises(ServiceError, match="New user input"):
        async with file_admission(runs.database, run, tmp_path, [("file.txt", "write", False)]):
            (tmp_path / "file.txt").write_text("wrong")
    assert (tmp_path / "file.txt").read_text() == "completed before acceptance"


async def test_scope_survives_safe_mode_handoff(execution):
    runs, driver, session, *_ = execution
    source = await accept(runs, session, mode="ultrabuild")
    await runs.claim("scope-owner")
    await resolve_initial(runs, source)
    await steer(runs, source, "Do not modify files.", "restrict")
    async with runs.database.transaction() as transaction:
        current = await read_scope(transaction.connection, scope_id(source))
        before = await apply_proposal(
            transaction.connection,
            current,
            TaskConstraintProposal(
                action="restrict",
                evidence="Do not modify files.",
                write_scope={"allow": [], "deny": []},
                release_ids=[],
                question="",
            ),
        )
    await runs.set_waiting(source.id, source.generation, "paused", "Saved boundary.")
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    current = await runs.get(source.id)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=current.version,
            expected_generation=current.generation,
            target_mode="deepbuild",
        ),
        current.version,
        "scope-mode",
    )
    await service.advance(source.id)
    handoff = await service.get(source.id)
    assert handoff.status == "completed"
    target = await runs.get(handoff.target_run_id)
    async with runs.database.engine.connect() as connection:
        after = await read_scope(connection, scope_id(target))
    assert after == before and not after.permits("any.txt", "create")


async def test_saved_scope_survives_database_restart(tmp_path):
    from zeekagent.application.resources import ResourceService
    from zeekagent.application.runs import RunService
    from zeekagent.config import AppSettings
    from zeekagent.domain.resources import SessionCreate
    from zeekagent.persistence.connections import Connections

    settings = AppSettings(data_dir=tmp_path / "data")
    first = Connections(settings)
    await first.open()
    try:
        session = await ResourceService(first.business).create_session(
            SessionCreate(workspace_id=None, mode="deepbuild", execution_mode="trusted_local"),
            "session",
        )
        runs = RunService(first.business, settings)
        accepted = await runs.create_turn(
            session.body["id"],
            TurnCreate(
                input={"content_blocks": [{"type": "text", "text": "Do not modify files."}]}
            ),
            "scope",
        )
        run = await runs.claim("scope-owner")
        async with first.business.transaction() as transaction:
            state = await read_scope(transaction.connection, scope_id(run))
            saved = await apply_proposal(
                transaction.connection,
                state,
                TaskConstraintProposal(
                    action="restrict",
                    evidence="Do not modify files.",
                    write_scope={"allow": [], "deny": []},
                    release_ids=[],
                    question="",
                ),
            )
        assert run.id == accepted.body["run_id"]
    finally:
        await first.close()
    second = Connections(settings)
    await second.open()
    try:
        async with second.business.engine.connect() as connection:
            restored = await read_scope(connection, saved.scope_id)
        assert restored == saved and not restored.permits("file.txt", "create")
    finally:
        await second.close()
