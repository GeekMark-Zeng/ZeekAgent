"""Workflow state, not model prose, owns delivery authority."""

from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_stage import (
    WorkflowStageMiddleware,
    authorize_delivery,
    current_model_stage,
    require_delivery,
)
from zeekagent.domain.errors import ServiceError


def active_run():
    return SimpleNamespace(id="run", generation=3, config_digest="configuration")


@pytest.mark.parametrize(
    "state,tasks_required",
    [
        ({}, False),
        ({"execution_finished": True}, True),
        ({"execution_finished": True, "verification_performed": True}, False),
        (
            {
                "execution_finished": True,
                "verification_performed": True,
                "verification_status": "started",
            },
            False,
        ),
    ],
)
def test_unsettled_execution_or_verification_cannot_authorize_delivery(state, tasks_required):
    with pytest.raises(ServiceError, match="Progress is saved") as caught:
        authorize_delivery(state, active_run(), tasks_required=tasks_required)
    assert caught.value.details["reason"] == "delivery_not_authorized"


@pytest.mark.parametrize("status", ["completed", "incomplete"])
def test_settled_quality_result_is_preserved_in_delivery_authority(status):
    state = {
        "execution_finished": True,
        "task_boundary_passed": True,
        "verification_performed": True,
        "verification_status": status,
    }
    authority = authorize_delivery(state, active_run(), tasks_required=True)
    assert authority["verification_status"] == status
    assert authority["generation"] == 3
    assert not authority["user_ended"]


@pytest.mark.parametrize(
    "field,value", [("run_id", "another"), ("generation", 2), ("config_digest", "old")]
)
async def test_stale_delivery_authority_is_rejected_before_any_model_call(field, value):
    run = active_run()
    authority = authorize_delivery({"execution_finished": True}, run, tasks_required=False)
    authority[field] = value
    state = {"zeek_workflow_stage": "delivery", "zeek_delivery": authority}

    async def handler(request):
        pytest.fail("A stale delivery must not invoke the model.")

    with pytest.raises(ServiceError, match="another execution generation"):
        await WorkflowStageMiddleware(run, "delivery").awrap_model_call(
            ModelRequest(model=FakeListChatModel(responses=[]), messages=[], state=state), handler
        )
    assert current_model_stage.get() is None


def test_delivery_phase_alone_cannot_bypass_the_authority_gate():
    with pytest.raises(ServiceError, match="has not been authorized"):
        require_delivery({"zeek_workflow_stage": "delivery"}, active_run())


async def test_stage_scope_is_cleared_when_the_provider_fails():
    user = HumanMessage(content="Implement this change and keep the reply language.")

    async def handler(request):
        assert request.messages == [user]
        assert current_model_stage.get().stage == "repair"
        raise TimeoutError("The provider timed out.")

    with pytest.raises(TimeoutError):
        await WorkflowStageMiddleware(active_run(), "repair").awrap_model_call(
            ModelRequest(model=FakeListChatModel(responses=[]), messages=[user]), handler
        )
    assert current_model_stage.get() is None


async def test_authorized_final_call_preserves_user_language_source_and_disables_handoff():
    run = active_run()
    authority = authorize_delivery({"execution_finished": True}, run, tasks_required=False)
    user = HumanMessage(content="Keep replying in my language.")

    async def handler(request):
        assert request.messages == [user]
        assert current_model_stage.get().delivery_allowed is True
        return ModelResponse(result=[AIMessage(content="The recorded result is ready.")])

    result = await WorkflowStageMiddleware(run, "delivery").awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[user],
            state={"zeek_workflow_stage": "delivery", "zeek_delivery": authority},
        ),
        handler,
    )
    assert result.result[0].text == "The recorded result is ready."
    assert current_model_stage.get() is None
