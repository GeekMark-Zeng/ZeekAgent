"""Development boundaries are independent of conversations and execution segments."""

import pytest

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.application.resources import ResourceService
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    finish_development,
    get_development,
    handoff_execution,
    require_execution,
)
from zeekagent.persistence.file_ownership import claim_files, records, require_write


async def session(database):
    result = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local", mode="deepbuild"),
        "session",
    )
    return result.body["id"]


async def test_new_run_continues_the_unfinished_development(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        first = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            mode="ultrabuild",
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        second = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-b",
            mode="ultrabuild",
            text="Fix the keyboard controls",
        )
        assert second.development_id == first.development_id
        assert second.execution_epoch > first.execution_epoch
        await require_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        with pytest.raises(ServiceError):
            await require_execution(
                transaction.connection, first.development_id, "run-b", second.execution_epoch
            )


async def test_completed_task_can_start_independent_work_and_later_resume(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        first = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            mode="deepbuild",
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        await finish_development(
            transaction.connection, first.development_id, "run-a", succeeded=True
        )
        assert (
            await get_development(transaction.connection, first.development_id)
        ).status == "completed"
        second = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-b",
            mode="ultrabuild",
            text="Implement an account page",
            action="new",
        )
        assert second.development_id != first.development_id
        await activate_development_execution(
            transaction.connection, second.development_id, "run-b", second.execution_epoch
        )
        await finish_development(
            transaction.connection, second.development_id, "run-b", succeeded=True
        )
        repair = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-c",
            mode="ultrabuild",
            text="Fix the game keyboard controls",
            routing=DevelopmentRouting(
                relation="continue",
                development_id=first.development_id,
                confidence=0.99,
                reason="Repairs the original game acceptance goal",
            ),
        )
        assert repair.development_id == first.development_id
        assert repair.relation == "continue"


async def test_handoff_fences_source_without_changing_the_task(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        first = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            mode="ultrabuild",
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        epoch = await handoff_execution(
            transaction.connection,
            first.development_id,
            "run-a",
            "run-b",
            first.execution_epoch,
            "deepbuild",
        )
        with pytest.raises(ServiceError):
            await require_execution(
                transaction.connection, first.development_id, "run-a", first.execution_epoch
            )
        await require_execution(transaction.connection, first.development_id, "run-b", epoch)


async def test_new_action_does_not_bypass_an_unfinished_task(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            mode="ultrabuild",
            text="Implement the game",
        )
        with pytest.raises(ServiceError, match="unfinished"):
            await admit_development(
                transaction.connection,
                session_id=identifier,
                run_id="run-b",
                mode="ultrabuild",
                text="Rename the task",
                action="new",
            )


async def test_completed_goal_releases_occupancy_but_preserves_its_original_owner(
    database, tmp_path
):
    identifier = await session(database)
    root = tmp_path / "source"
    root.mkdir()
    (root / "game.js").write_bytes(b"original")
    async with database.transaction() as transaction:
        connection = transaction.connection
        first = await admit_development(
            connection,
            session_id=identifier,
            run_id="first",
            mode="ultrabuild",
            text="Implement game",
        )
        await activate_development_execution(
            connection, first.development_id, "first", first.execution_epoch
        )
        await claim_files(connection, first.development_id, "first-owner", root, ["game.js"])
        with pytest.raises(ServiceError, match="another development"):
            await require_write(connection, "other", root, "game.js")
        await finish_development(connection, first.development_id, "first", succeeded=True)
        second = await admit_development(
            connection,
            session_id=identifier,
            run_id="second",
            mode="ultrabuild",
            action="new",
            text="Add touch controls",
        )
        await claim_files(connection, second.development_id, "second-owner", root, ["game.js"])
        assert (await records(connection, first.development_id, root))[0][
            "task_id"
        ] == "first-owner"
        assert (await records(connection, second.development_id, root))[0][
            "task_id"
        ] == "second-owner"


async def test_queued_handoff_does_not_revoke_the_current_execution(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        active = await admit_development(
            connection,
            session_id=identifier,
            run_id="active",
            mode="ultrabuild",
            text="Implement game",
        )
        await activate_development_execution(
            connection, active.development_id, "active", active.execution_epoch
        )
        queued = await admit_development(
            connection, session_id=identifier, run_id="queued", mode="ultrabuild", text="Follow up"
        )
        replacement = await handoff_execution(
            connection,
            active.development_id,
            "queued",
            "replacement",
            queued.execution_epoch,
            "deepbuild",
        )
        await require_execution(connection, active.development_id, "active", active.execution_epoch)
        with pytest.raises(ServiceError):
            await require_execution(connection, active.development_id, "replacement", replacement)


async def test_ambiguous_completed_goal_requires_a_visible_choice(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        first = await admit_development(
            connection,
            session_id=identifier,
            run_id="first",
            mode="deepbuild",
            text="Implement game",
        )
        await activate_development_execution(
            connection, first.development_id, "first", first.execution_epoch
        )
        await finish_development(connection, first.development_id, "first", succeeded=True)
        with pytest.raises(ServiceError) as error:
            await admit_development(
                connection,
                session_id=identifier,
                run_id="ambiguous",
                mode="deepbuild",
                text="Change the page",
            )
        assert error.value.details["development_choice_required"] is True
