"""Mode handoff carries decisions without copying authority or replaying effects."""

import pytest
from langgraph.store.memory import InMemoryStore

from tests.persistence.test_runs import database as database
from zeekagent.application.approvals import ApprovalService
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.memories import MemoryService
from zeekagent.application.mode_handoff_inputs import pending_ready, transfer_pending
from zeekagent.application.operations import OperationService
from zeekagent.application.resources import ResourceService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.application.runs import RunService
from zeekagent.config import AppSettings
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import RunCancel, RunInputCreate, TurnCreate
from zeekagent.persistence.run_repository import save_run
from zeekagent.runtime.human_tools import review_operation


async def segments(database, tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    await MemoryService(database, InMemoryStore()).initialize()
    runs = RunService(database, settings)
    session = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local", mode="deepbuild"),
        "session",
    )
    request = TurnCreate(input={"content_blocks": [{"type": "text", "text": "Continue work"}]})
    await runs.create_turn(session.body["id"], request, "source")
    source = await runs.claim("source")
    accepted = await runs.create_turn(session.body["id"], request, "target")
    target = await runs.get(accepted.body["run_id"])
    operations = OperationService(database, ArtifactService(database, settings))
    return runs, source, target, operations


async def move(database, runs, source, target):
    async with database.transaction() as transaction:
        pending = await transfer_pending(transaction, await runs.get(source.id), target)
        await save_run(
            transaction,
            target.model_copy(
                update={
                    "pending_input_ids": pending["pending_input_ids"],
                    "pending_approval_ids": pending["pending_approval_ids"],
                }
            ),
        )
    current = await runs.get(source.id)
    await runs.cancel(
        current.id,
        RunCancel(expected_version=current.version, expected_generation=current.generation),
        current.version,
        "source-stop",
    )
    await runs.finish(source.id, source.generation, "cancelled")
    target = await runs.claim("target")
    return target, pending


async def test_pending_question_moves_with_its_identity_and_accepts_the_answer(database, tmp_path):
    runs, source, target, _ = await segments(database, tmp_path)
    inputs = RunInputService(database)
    question = await inputs.request_question(
        source.id, source.generation, "Which option?", {"type": "object"}, "user_choice"
    )
    target, pending = await move(database, runs, source, target)
    assert pending["pending_question_ids"] == [question]
    async with database.engine.connect() as connection:
        assert not await pending_ready(connection, target.id)
    await inputs.submit(
        target.id,
        RunInputCreate(
            kind="answer",
            question_id=question,
            expected_generation=target.generation,
            input={"content_blocks": [{"type": "text", "text": "Use the first option"}]},
        ),
        target.version,
        "answer",
    )
    async with database.engine.connect() as connection:
        assert await pending_ready(connection, target.id)
    boundary = await inputs.boundary(target.id, target.generation)
    assert boundary.applied_inputs[0].question_id == question
    assert boundary.applied_inputs[0].input.content_blocks[0].text == "Use the first option"


async def test_pending_decision_cannot_be_moved_to_another_development(database, tmp_path):
    runs, source, target, _ = await segments(database, tmp_path)
    inputs = RunInputService(database)
    await inputs.request_question(
        source.id, source.generation, "Which option?", {"type": "object"}, "user_choice"
    )
    async with database.transaction() as transaction:
        with pytest.raises(ServiceError, match="same task"):
            await transfer_pending(
                transaction,
                source.model_copy(update={"development_id": "development-a"}),
                target.model_copy(update={"development_id": "development-b"}),
            )


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_transferred_approval_remains_exact_and_needs_a_real_decision(
    database, tmp_path, decision
):
    runs, source, target, operations = await segments(database, tmp_path)
    action, destination = {"command": "controlled-command"}, {"path": "project/output"}
    context = ExecutionContext(mode="trusted_local")
    original = await operations.register(
        "source-effect",
        action,
        destination,
        context,
        run_id=source.id,
        generation=source.generation,
    )
    reviews = ApprovalService(database)
    original_review = await reviews.request(original.id, high_risk=True)
    target, pending = await move(database, runs, source, target)
    transferred = await reviews.get(pending["pending_approval_ids"][0])
    assert transferred.action_digest == original_review.action_digest
    assert transferred.status == "pending"
    assert (await reviews.get(original_review.id)).status == "superseded"
    assert (await operations.get(original.id)).status == "not_started"
    async with database.engine.connect() as connection:
        assert not await pending_ready(connection, target.id)
    await reviews.decide(
        transferred.id,
        ApprovalDecision(
            expected_version=transferred.request_version,
            action_digest=transferred.action_digest,
            decision=decision,
        ),
        transferred.version,
        "review",
    )
    bound = await operations.register(
        "target-effect",
        action,
        destination,
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert bound.id == transferred.operation_id
    if decision == "approve":
        await review_operation(reviews, bound, high_risk=True)
    else:
        with pytest.raises(ServiceError, match="not approved"):
            await review_operation(reviews, bound, high_risk=True)
    repeated = await operations.register(
        "target-effect",
        action,
        destination,
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert repeated.id == bound.id
    other = await operations.register(
        "another-effect",
        action,
        destination,
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert other.id != bound.id
    assert not (await reviews.list(run_id=target.id)).items[0].allowed_grant_scopes[1:]


async def test_changed_arguments_cannot_consume_the_transferred_review(database, tmp_path):
    runs, source, target, operations = await segments(database, tmp_path)
    context = ExecutionContext(mode="trusted_local")
    original = await operations.register(
        "effect", {"value": "original"}, {}, context, run_id=source.id, generation=source.generation
    )
    reviews = ApprovalService(database)
    await reviews.request(original.id, high_risk=True)
    target, pending = await move(database, runs, source, target)
    review = await reviews.get(pending["pending_approval_ids"][0])
    changed = await operations.register(
        "new-effect",
        {"value": "changed"},
        {},
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert changed.id != review.operation_id
    assert changed.action_digest != review.action_digest


@pytest.mark.parametrize("change", ["arguments", "request_digest", "target", "context"])
async def test_shell_review_ignores_only_receipt_reservations(database, tmp_path, change):
    runs, source, target, operations = await segments(database, tmp_path)
    action = {
        "tool": "run_shell",
        "arguments": {"command": "test"},
        "request_digest": "fixed",
        "before_snapshot_id": "old-before",
        "after_snapshot_id": "old-after",
    }
    context = ExecutionContext(mode="trusted_local")
    destination = {"root_path": "workspace", "path": "."}
    original = await operations.register(
        "source", action, destination, context, run_id=source.id, generation=source.generation
    )
    reviews = ApprovalService(database)
    await reviews.request(original.id, high_risk=True)
    target, pending = await move(database, runs, source, target)
    review = await reviews.get(pending["pending_approval_ids"][0])
    candidate = {**action, "before_snapshot_id": "new-before", "after_snapshot_id": "new-after"}
    if change == "arguments":
        candidate["arguments"] = {"command": "a different command"}
    elif change == "request_digest":
        candidate["request_digest"] = "changed"
    elif change == "target":
        destination = {"root_path": "another-workspace", "path": "."}
    else:
        context = ExecutionContext(mode="isolated")
    changed = await operations.register(
        "candidate",
        candidate,
        destination,
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert changed.id != review.operation_id
    assert changed.action_digest != review.action_digest


async def test_an_effect_that_started_cannot_transfer_as_a_pending_intent(database, tmp_path):
    runs, source, target, operations = await segments(database, tmp_path)
    original = await operations.register(
        "effect",
        {"value": "original"},
        {},
        ExecutionContext(mode="trusted_local"),
        run_id=source.id,
        generation=source.generation,
    )
    await ApprovalService(database).request(original.id, high_risk=True)
    await operations.record_start(original.id, original.version)
    with pytest.raises(ServiceError, match="unstarted"):
        async with database.transaction() as transaction:
            await transfer_pending(transaction, source, target)


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_a_decision_received_during_handoff_is_not_lost(database, tmp_path, decision):
    runs, source, target, operations = await segments(database, tmp_path)
    context = ExecutionContext(mode="trusted_local")
    original = await operations.register(
        "effect", {"value": "original"}, {}, context, run_id=source.id, generation=source.generation
    )
    reviews = ApprovalService(database)
    review = await reviews.request(original.id, high_risk=True)
    await reviews.decide(
        review.id,
        ApprovalDecision(
            expected_version=review.request_version,
            action_digest=review.action_digest,
            decision=decision,
        ),
        review.version,
        "during-switch",
    )
    target, pending = await move(database, runs, source, target)
    assert len(pending["pending_intents"]) == 1
    assert not pending["pending_approval_ids"]
    current = await reviews.get(pending["pending_intents"][0]["approval_id"])
    assert current.status == ("approved" if decision == "approve" else "rejected")
    bound = await operations.register(
        "after-switch",
        original.normalized_action,
        original.target,
        context,
        run_id=target.id,
        generation=target.generation,
    )
    assert bound.id == current.operation_id
    if decision == "approve":
        await review_operation(reviews, bound, high_risk=True)
    else:
        with pytest.raises(ServiceError, match="not approved"):
            await review_operation(reviews, bound, high_risk=True)
    assert (await operations.get(original.id)).status == "not_started"
