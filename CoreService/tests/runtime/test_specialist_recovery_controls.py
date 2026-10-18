"""Recovery cannot consume execution-control signals or loop beyond its budget."""

import asyncio

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.errors import GraphInterrupt

from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.runtime.mode_handoff_guard import ModeHandoffBoundary
from zeekagent.runtime.task_failures import TaskFailureBoundary


@pytest.mark.parametrize(
    "signal",
    [
        asyncio.CancelledError(),
        GraphInterrupt(()),
        ModeHandoffBoundary(),
        ServiceError(ErrorCode.OPERATION_RESULT_UNKNOWN, "Reconcile the operation first.", 409),
        ServiceError(ErrorCode.PERMISSION_DENIED, "The model target changed.", 403),
    ],
)
@pytest.mark.parametrize("wrapped", [False, True])
async def test_control_boundaries_are_not_converted_to_child_results(signal, wrapped):
    request = ModelRequest(model=FakeListChatModel(responses=["unused"]), messages=[])

    async def handler(request):
        if wrapped:
            try:
                raise signal
            except BaseException as error:
                raise ValueError("Wrapped control signal") from error
        raise signal

    with pytest.raises(type(signal)) as observed:
        await TaskFailureBoundary().awrap_model_call(request, handler)
    assert observed.value is signal


async def test_changed_failures_cannot_start_unbounded_parent_strategy_adjustments():
    class RecoveringBackend(Backend):
        max_repairs = 0

        def __init__(self):
            super().__init__(lambda *args: None)
            self.recoveries = 0

        async def check(self, selected, state):
            self.calls.append(selected.name)
            return {
                "name": selected.name,
                "report": report("blocked"),
                "snapshot": state["snapshot"].copy(),
                "failure": {"error": {"code": "specialist_model_failed"}},
            }

        async def recover(self, state):
            self.recoveries += 1
            self.write("app.py", str(self.recoveries))
            return state["messages"]

    backend = RecoveringBackend()
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert backend.recoveries == 3
    assert len(backend.calls) == 4
    assert backend.repairs == 0
    assert len(backend.pauses) == 1
