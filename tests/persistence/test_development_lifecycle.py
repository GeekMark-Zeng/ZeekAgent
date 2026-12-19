"""Development boundaries are independent of conversations and execution segments."""

import pytest

from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    finish_development,
    get_development,
    require_execution,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    claim_files,
    records,
    require_write,
)
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.verification_policy import VerificationPolicyTarget


async def session(database):
    result = await ResourceService(database).create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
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
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        second = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-b",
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


async def test_next_execution_fences_the_prior_owner_without_changing_the_goal(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        first = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, first.development_id, "run-a", first.execution_epoch
        )
        await finish_development(
            transaction.connection, first.development_id, "run-a", succeeded=False
        )
        next_execution = await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-b",
            action="continue",
            requested_id=first.development_id,
        )
        assert next_execution.development_id == first.development_id
        await activate_development_execution(
            transaction.connection, first.development_id, "run-b", next_execution.execution_epoch
        )
        with pytest.raises(ServiceError):
            await require_execution(
                transaction.connection, first.development_id, "run-a", first.execution_epoch
            )
        await require_execution(
            transaction.connection, first.development_id, "run-b", next_execution.execution_epoch
        )


async def test_new_action_does_not_bypass_an_unfinished_task(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        await admit_development(
            transaction.connection,
            session_id=identifier,
            run_id="run-a",
            text="Implement the game",
        )
        with pytest.raises(ServiceError, match="unfinished"):
            await admit_development(
                transaction.connection,
                session_id=identifier,
                run_id="run-b",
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


async def test_queued_execution_does_not_revoke_the_current_owner(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        active = await admit_development(
            connection,
            session_id=identifier,
            run_id="active",
            text="Implement game",
        )
        await activate_development_execution(
            connection, active.development_id, "active", active.execution_epoch
        )
        queued = await admit_development(
            connection, session_id=identifier, run_id="queued", text="Follow up"
        )
        await require_execution(connection, active.development_id, "active", active.execution_epoch)
        with pytest.raises(ServiceError):
            await require_execution(
                connection, active.development_id, "queued", queued.execution_epoch
            )


async def test_ambiguous_completed_goal_requires_a_visible_choice(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        first = await admit_development(
            connection,
            session_id=identifier,
            run_id="first",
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
                text="Change the page",
                routing=DevelopmentRouting(relation="new", confidence=0.1),
            )
        assert error.value.details["development_choice_required"] is True


@pytest.mark.parametrize("relation", ["new", "continue"])
async def test_moderate_confidence_admits_a_goal_without_a_manual_choice(database, relation):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        first = await admit_development(
            connection, session_id=identifier, run_id="first", text="Implement game"
        )
        await activate_development_execution(
            connection, first.development_id, "first", first.execution_epoch
        )
        await finish_development(connection, first.development_id, "first", succeeded=True)
        decision = DevelopmentRouting(
            relation=relation,
            development_id=first.development_id if relation == "continue" else None,
            confidence=0.2,
            reason="The best supported task relationship",
        )
        admitted = await admit_development(
            connection, session_id=identifier, run_id="next", routing=decision
        )
        assert admitted.relation == relation
        assert (admitted.development_id == first.development_id) is (relation == "continue")
        assert await admit_development(
            connection, session_id=identifier, run_id="next", routing=decision
        ) == admitted.model_copy(
            update={"relation": "continue", "reason": "Previously admitted execution"}
        )


async def test_absent_routing_is_a_retryable_service_error_not_a_choice(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        connection = transaction.connection
        first = await admit_development(connection, session_id=identifier, run_id="first")
        await activate_development_execution(
            connection, first.development_id, "first", first.execution_epoch
        )
        await finish_development(connection, first.development_id, "first", succeeded=True)
        with pytest.raises(ServiceError) as caught:
            await admit_development(connection, session_id=identifier, run_id="missing")
        assert caught.value.status_code == 503 and caught.value.retryable
        assert "development_choice_required" not in caught.value.details


async def test_missing_continuation_target_never_creates_an_independent_task(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        decision = DevelopmentRouting(relation="continue", development_id="previous", confidence=1)
        with pytest.raises(ServiceError) as caught:
            await admit_development(
                transaction.connection, session_id=identifier, run_id="next", routing=decision
            )
        assert caught.value.status_code == 409


async def test_new_task_cannot_consume_a_goal_choice_for_a_different_development(database):
    identifier = await session(database)
    async with database.transaction() as transaction:
        with pytest.raises(ServiceError) as caught:
            await admit_development(
                transaction.connection,
                session_id=identifier,
                run_id="new",
                action="new",
                verification_strategy="goal",
                verification_policy_target=VerificationPolicyTarget(
                    development_id="previous",
                    expected_revision=1,
                ),
            )
        assert caught.value.status_code == 409
