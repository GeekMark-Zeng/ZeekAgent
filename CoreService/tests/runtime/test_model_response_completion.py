"""A reasoning-only response cannot end execution or dispatch incomplete work."""

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.integrations.test_models import binding
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_budget import reasoning_only_stream
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.modules.execution.internal.runtime.output_budget import OutputBudgetMiddleware
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads


@pytest.mark.parametrize(
    "incomplete",
    [
        AIMessage(content=[{"type": "reasoning", "reasoning": "Private unfinished plan."}]),
        AIMessage(content="", additional_kwargs={"reasoning_content": "Private unfinished plan."}),
        AIMessage(content="   "),
    ],
)
async def test_missing_answer_recovers_without_replaying_completed_operations(incomplete):
    selected = binding("openai_chat")
    selected.profile.reasoning = True
    selected.profile.reasoning_effort = "high"
    model = FakeMessagesListChatModel(responses=[], metadata={"zeek_model_ref": selected.model_ref})
    saved = ToolMessage(content="Saved write receipt", tool_call_id="completed", name="write_file")
    request = ModelRequest(model=model, messages=[saved], tools=[{"name": "write_file"}])
    observed = []
    next_step = AIMessage(
        content="",
        tool_calls=[{"id": "next", "name": "write_file", "args": {"path": "next.txt"}}],
    )

    async def handler(current):
        observed.append(current)
        return ModelResponse(result=[incomplete if len(observed) == 1 else next_step])

    response = await OutputBudgetMiddleware([selected], OutputBudgetPolicy()).awrap_model_call(
        request, handler
    )
    assert response.result == [next_step]
    assert len(observed) == 2
    assert observed[1].messages[0] == saved
    assert isinstance(observed[1].messages[-1], HumanMessage)
    assert "Private unfinished plan" not in observed[1].messages[-1].text
    assert observed[1].tools == request.tools
    assert request.messages == [saved]
    assert all(
        item.model_settings["max_completion_tokens"] == selected.profile.max_output_tokens
        for item in observed
    )
    assert selected.profile.reasoning_effort == "high"


async def test_repeated_missing_answers_retain_saved_files_and_do_not_start_delivery(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)

    async def respond(payload):
        if len(requests) == 1:
            return tool_stream([("write_file", {"path": "saved.txt", "content": "completed"})])
        return reasoning_only_stream(32)

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("incomplete-model-response"))
    run = await runs.get(accepted.id)
    assert run.status == "failed"
    assert len(requests) == 3
    assert (root / "saved.txt").read_text() == "completed"
    assert not any(item.phase == "response" for item in run.phases)
    attempts = await ExecutionReads(runs.database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    diagnostic = next(item["error"] for item in attempts.items if item["kind"] == "graph")
    assert diagnostic["details"]["reason"] == "model_response_incomplete"
    assert diagnostic["details"]["progress_retained"] is True
    assert "checkpoint" in diagnostic["message"]
    before = [item for item in requests[1]["messages"] if item["role"] == "tool"]
    after = [item for item in requests[2]["messages"] if item["role"] == "tool"]
    assert before == after


@pytest.mark.parametrize(
    "message",
    [
        AIMessage(content="A complete answer."),
        AIMessage(content="", tool_calls=[{"id": "read", "name": "read_file", "args": {}}]),
        AIMessage(
            content="",
            invalid_tool_calls=[{"id": "bad", "name": "read_file", "args": "{", "error": "bad"}],
        ),
        AIMessage(content=[{"type": "image", "url": "data:image/png;base64,AA=="}]),
        AIMessage(
            content=[{"type": "non_standard", "value": {"type": "refusal", "refusal": "No"}}]
        ),
    ],
)
async def test_usable_output_is_returned_without_an_extra_model_call(message):
    selected = binding("openai_chat")
    model = FakeMessagesListChatModel(responses=[], metadata={"zeek_model_ref": selected.model_ref})
    observed = []

    async def handler(request):
        observed.append(request)
        return ModelResponse(result=[message])

    response = await OutputBudgetMiddleware([selected], OutputBudgetPolicy()).awrap_model_call(
        ModelRequest(model=model, messages=[]), handler
    )
    assert response.result == [message]
    assert len(observed) == 1
