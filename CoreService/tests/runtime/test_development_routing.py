"""Admission classifies only ambiguous completed-goal follow-ups under a bounded budget."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from zeekagent.application.development_routing import route_development
from zeekagent.application.resources import ResourceService
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.runs import TurnCreate, Usage
from zeekagent.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    finish_development,
)


async def inputs(execution):
    runs, _, identifier, *_ = execution
    session = await ResourceService(runs.database).get_session(identifier)
    request = TurnCreate(
        input={"content_blocks": [{"type": "text", "text": "Repair the game keys"}]},
        mode="deepbuild",
    )
    configuration = await runs.prepare_configuration(session, request)
    return runs, session, request, configuration


async def completed(runs, session):
    async with runs.database.transaction() as transaction:
        task = await admit_development(
            transaction.connection,
            session_id=session.id,
            run_id="old",
            mode="ultrabuild",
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
    assert (
        model.generate.call_args.kwargs["output_policy"].tokens(prepared.model_binding.profile)
        == prepared.model_binding.profile.max_output_tokens
    )
    assert "Implement the game" in prompt and "Repair the game keys" in prompt


@pytest.mark.parametrize("failure", ["timeout", "foreign", "low_confidence"])
async def test_uncertain_relation_never_silently_starts_a_new_development(
    execution, monkeypatch, failure
):
    runs, session, request, configuration = await inputs(execution)
    await completed(runs, session)
    if failure == "timeout":

        async def generate(*args, **kwargs):
            await asyncio.sleep(1)

        model = SimpleNamespace(generate=generate)
        monkeypatch.setattr(
            "zeekagent.application.development_routing.ROUTING_TIMEOUT_SECONDS", 0.01
        )
    else:
        model = SimpleNamespace(
            generate=AsyncMock(
                return_value=(
                    DevelopmentRouting(
                        relation="continue" if failure == "foreign" else "new",
                        development_id="foreign" if failure == "foreign" else None,
                        confidence=1 if failure == "foreign" else 0.2,
                    ),
                    Usage(),
                )
            )
        )
    runs.development_router_model = model
    decision = await route_development(runs, session, request, configuration)
    assert decision.relation == "ambiguous"
