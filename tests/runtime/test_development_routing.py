"""Task routing asks only for extremely uncertain intent, never for technical failures."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelTimeoutError

from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.application.development_routing import (
    route_development,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    finish_development,
    list_developments,
)
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import TurnCreate, Usage


async def inputs(execution):
    runs, _, identifier, *_ = execution
    session = await ResourceService(runs.database).get_session(identifier)
    request = TurnCreate(
        input={"content_blocks": [{"type": "text", "text": "Repair the game keys"}]},
    )
    configuration = await runs.prepare_configuration(session, request)
    return runs, session, request, configuration


async def completed(runs, session):
    async with runs.database.transaction() as transaction:
        task = await admit_development(
            transaction.connection,
            session_id=session.id,
            run_id="old",
            text="Implement the game",
        )
        await activate_development_execution(
            transaction.connection, task.development_id, "old", task.execution_epoch
        )
        await finish_development(transaction.connection, task.development_id, "old", succeeded=True)
    return task


async def test_first_and_explicit_requests_do_not_call_a_relationship_model(execution):
    runs, session, request, configuration = await inputs(execution)
    runs.development_router_model = SimpleNamespace(generate=AsyncMock())
    assert await route_development(runs, session, request, configuration) is None
    await completed(runs, session)
    request = request.model_copy(update={"development_action": "new"})
    assert await route_development(runs, session, request, configuration) is None
    runs.development_router_model.generate.assert_not_awaited()


async def test_completed_followup_reuses_bounded_structured_relation_for_retries(execution):
    runs, session, request, configuration = await inputs(execution)
    task = await completed(runs, session)
    decision = DevelopmentRouting(
        relation="continue",
        development_id=task.development_id,
        confidence=0.99,
        reason="Repairs the original keyboard behavior",
    )
    model = SimpleNamespace(generate=AsyncMock(return_value=(decision, Usage())))
    runs.development_router_model = model
    first = await route_development(runs, session, request, configuration)
    again = await route_development(runs, session, request, configuration)
    assert first == again == decision
    model.generate.assert_awaited_once()
    schema, prepared, prompt = model.generate.call_args.args
    assert schema is DevelopmentRouting and prepared.fallback_bindings == []
    assert prepared.model_binding.profile == configuration.model_binding.profile
    assert model.generate.call_args.kwargs == {"purpose": "intent"}
    assert (
        prepared.model_binding.profile.max_output_tokens
        == configuration.model_binding.profile.max_output_tokens
    )
    assert "Implement the game" in prompt and "Repair the game keys" in prompt


@pytest.mark.parametrize("relation", ["new", "continue"])
@pytest.mark.parametrize("confidence", [0.20, 0.6, 0.84])
async def test_supported_relationships_are_resolved_internally(execution, relation, confidence):
    runs, session, request, configuration = await inputs(execution)
    task = await completed(runs, session)
    decision = DevelopmentRouting(
        relation=relation,
        development_id=task.development_id if relation == "continue" else None,
        confidence=confidence,
        reason="The request identifies its intended goal.",
    )
    runs.development_router_model = SimpleNamespace(
        generate=AsyncMock(return_value=(decision, Usage()))
    )
    assert await route_development(runs, session, request, configuration) == decision


async def test_normal_model_latency_is_not_misclassified_as_ambiguity(execution):
    runs, session, request, configuration = await inputs(execution)
    task = await completed(runs, session)
    decision = DevelopmentRouting(
        relation="continue", development_id=task.development_id, confidence=0.95
    )

    async def generate(*args, **kwargs):
        await asyncio.sleep(2.05)
        return decision, Usage()

    runs.development_router_model = SimpleNamespace(generate=generate)
    assert await route_development(runs, session, request, configuration) == decision


async def test_timeout_preserves_the_request_and_a_retry_can_reclassify(execution, monkeypatch):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    decision = DevelopmentRouting(relation="new", confidence=0.9)
    calls = 0

    async def generate(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(1)
        return decision, Usage()

    runs.development_router_model = SimpleNamespace(generate=generate)
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.application.development_routing.ROUTING_TIMEOUT_SECONDS",
        0.01,
    )
    with pytest.raises(ServiceError) as failure:
        await route_development(runs, session, request, configuration)
    error = failure.value
    assert error.code == ErrorCode.DEPENDENCY_UNAVAILABLE and error.status_code == 503
    assert error.retryable is True
    assert error.details["phase"] == "task_routing"
    assert error.details["reason"] == "model_timeout"
    assert "development_choice_required" not in error.details
    assert await route_development(runs, session, request, configuration) == decision
    assert calls == 2
    history = await HistoryService(runs.database).list_messages(
        session.id, limit=20, cursor=None, snapshot_cursor=None
    )
    assert history.items == []


@pytest.mark.parametrize("failure", ["foreign", "new_with_id", "exception", "unavailable"])
async def test_invalid_or_unavailable_routing_does_not_ask_the_user_to_classify(execution, failure):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    if failure != "unavailable":
        model = AsyncMock(
            side_effect=RuntimeError("private provider payload")
            if failure == "exception"
            else None,
            return_value=(
                DevelopmentRouting(
                    relation="new" if failure == "new_with_id" else "continue",
                    development_id="foreign",
                    confidence=1,
                ),
                Usage(),
            ),
        )
        runs.development_router_model = SimpleNamespace(generate=model)
    with pytest.raises(ServiceError) as caught:
        await route_development(runs, session, request, configuration)
    assert caught.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert "development_choice_required" not in caught.value.details
    assert "private provider payload" not in caught.value.message


async def test_routing_uses_only_recent_completed_conversation_text(execution):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    history = HistoryService(runs.database)
    async with runs.database.transaction() as transaction:
        await history.record_message(
            transaction, session.id, "user", [ContentBlock(type="text", text="Keep the game keys")]
        )
        await history.record_message(
            transaction,
            session.id,
            "assistant",
            [
                ContentBlock(type="reasoning", text="Private reasoning"),
                ContentBlock(type="tool_result", text="Private tool output"),
                ContentBlock(type="text", text="Keyboard controls are implemented"),
            ],
        )
        await history.record_message(
            transaction,
            session.id,
            "assistant",
            [ContentBlock(type="text", text="Unfinished answer")],
            status="streaming",
        )
    model = AsyncMock(return_value=(DevelopmentRouting(relation="new", confidence=0.6), Usage()))
    runs.development_router_model = SimpleNamespace(generate=model)
    await route_development(runs, session, request, configuration)
    prompt = model.call_args.args[2]
    assert "Keep the game keys" in prompt and "Keyboard controls are implemented" in prompt
    assert "Private reasoning" not in prompt and "Private tool output" not in prompt
    assert "Unfinished answer" not in prompt
    await route_development(
        runs, session.model_copy(update={"context_epoch": 1}), request, configuration
    )
    assert "Keep the game keys" not in model.call_args.args[2]


async def test_automatic_followup_admission_and_retries_keep_one_turn_and_original_goal(execution):
    runs, session, request, configuration = await inputs(execution)
    task = await completed(runs, session)
    model = AsyncMock(
        return_value=(
            DevelopmentRouting(
                relation="continue", development_id=task.development_id, confidence=0.6
            ),
            Usage(),
        )
    )
    runs.development_router_model = SimpleNamespace(generate=model)
    first = await runs.create_turn(session.id, request, "same-request")
    again = await runs.create_turn(session.id, request, "same-request")
    assert first == again
    model.assert_awaited_once()
    async with runs.database.engine.connect() as connection:
        goals = await list_developments(connection, session.id)
    assert [goal.id for goal in goals] == [task.development_id]
    assert goals[0].execution_epoch == task.execution_epoch + 1
    history = await HistoryService(runs.database).list_messages(
        session.id, limit=20, cursor=None, snapshot_cursor=None
    )
    assert len(history.items) == 1
    assert history.items[0]["content_blocks"][0]["text"] == "Repair the game keys"


@pytest.mark.parametrize("confidence", [0, 0.199])
async def test_only_extremely_low_confidence_asks_before_creating_a_turn(execution, confidence):
    runs, session, request, configuration = await inputs(execution)
    task = await completed(runs, session)
    model = AsyncMock(
        return_value=(DevelopmentRouting(relation="new", confidence=confidence), Usage())
    )
    runs.development_router_model = SimpleNamespace(generate=model)
    with pytest.raises(ServiceError) as caught:
        await runs.create_turn(session.id, request, "uncertain")
    assert caught.value.details["development_choice_required"] is True
    assert caught.value.details["routing_confidence"] == confidence
    history = await HistoryService(runs.database).list_messages(
        session.id, limit=20, cursor=None, snapshot_cursor=None
    )
    assert history.items == []
    accepted = await runs.create_turn(
        session.id,
        request.model_copy(
            update={"development_action": "continue", "development_id": task.development_id}
        ),
        "confirmed",
    )
    assert accepted.status_code == 202
    model.assert_awaited_once()


@pytest.mark.parametrize(
    "kind,reason,retryable",
    [
        (ModelTimeoutError, "model_timeout", True),
        (ModelAuthenticationError, "model_authentication_failed", False),
    ],
)
async def test_provider_diagnostics_remain_actionable_without_a_task_choice(
    execution, kind, reason, retryable
):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    runs.development_router_model = SimpleNamespace(
        generate=AsyncMock(side_effect=kind("private provider request"))
    )
    with pytest.raises(ServiceError) as caught:
        await route_development(runs, session, request, configuration)
    assert caught.value.details["phase"] == "task_routing"
    assert caught.value.details["reason"] == reason
    assert caught.value.retryable is retryable
    assert "development_choice_required" not in caught.value.details
    assert "private provider request" not in caught.value.message


async def test_authorization_failure_is_preserved_instead_of_requesting_a_choice(execution):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    denied = ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "The selected model is not authorized.",
        403,
        details={"reason": "model_authorization_denied"},
    )
    runs.development_router_model = SimpleNamespace(generate=AsyncMock(side_effect=denied))
    with pytest.raises(ServiceError) as caught:
        await route_development(runs, session, request, configuration)
    assert caught.value is denied
    assert "development_choice_required" not in caught.value.details


async def test_cancelled_send_waiter_does_not_restart_a_shared_classification(execution):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    started, release = asyncio.Event(), asyncio.Event()
    decision = DevelopmentRouting(relation="new", confidence=0.9)

    async def generate(*args, **kwargs):
        started.set()
        await release.wait()
        return decision, Usage()

    model = AsyncMock(side_effect=generate)
    runs.development_router_model = SimpleNamespace(generate=model)
    waiter = asyncio.create_task(route_development(runs, session, request, configuration))
    await started.wait()
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    release.set()
    assert await route_development(runs, session, request, configuration) == decision
    model.assert_awaited_once()


async def test_child_task_details_cannot_change_the_main_task_relationship(execution):
    runs, session, request, configuration = await inputs(execution)
    await runs.create_turn(session.id, request, "original")
    run = await runs.claim("routing-history")
    journal = ExecutionJournal(runs.database)
    main = await journal.begin_invocation(run.id, 1, "main")
    child = await journal.begin_invocation(run.id, 1, "child", kind="subagent", parent_id=main.id)
    history = HistoryService(runs.database)
    async with runs.database.transaction() as transaction:
        for invocation, text in [(child, "Private child instructions"), (main, "Main game result")]:
            await history.record_message(
                transaction,
                session.id,
                "assistant",
                [ContentBlock(type="text", text=text)],
                invocation_id=invocation.id,
            )
    await journal.finish_invocation(child.id, "succeeded")
    await journal.finish_invocation(main.id, "succeeded")
    async with runs.database.transaction() as transaction:
        await finish_development(transaction.connection, run.development_id, run.id, succeeded=True)
    model = AsyncMock(return_value=(DevelopmentRouting(relation="new", confidence=0.6), Usage()))
    runs.development_router_model = SimpleNamespace(generate=model)
    await route_development(runs, session, request, configuration)
    prompt = model.call_args.args[2]
    assert "Main game result" in prompt
    assert "Private child instructions" not in prompt
