"""Final delivery uses recorded conclusions without reopening the investigation."""

from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from zeekagent.runtime.final_response_context import FinalResponseContext


async def test_final_response_preserves_user_constraints_and_conclusions_without_raw_tools():
    original = [
        SystemMessage(content="Retained project constraints."),
        HumanMessage(content="Implement the requested behavior; preserve other files."),
        HumanMessage(
            content="Durable earlier facts.", additional_kwargs={"zeek_summary_artifact": "s"}
        ),
        AIMessage(content="An obsolete hypothesis."),
        AIMessage(content="", tool_calls=[{"name": "read_file", "args": {}, "id": "c"}]),
        ToolMessage(content="A large exploration result.", tool_call_id="c"),
        HumanMessage(content="Finish this version and list the browser limitation."),
        AIMessage(content="Delivered the module; process-1 passed.", id="delivery"),
        AIMessage(content="Verification incomplete: browser blocked.", id="verification"),
        HumanMessage(content="Summarize the recorded outcome."),
    ]

    async def handler(request):
        contents = [message.text for message in request.messages]
        assert "Implement the requested behavior; preserve other files." in contents
        assert "Finish this version and list the browser limitation." in contents
        assert "Durable earlier facts." in contents
        assert "Delivered the module; process-1 passed." in contents
        assert "Verification incomplete: browser blocked." in contents
        assert "An obsolete hypothesis." not in contents
        assert not any(isinstance(message, ToolMessage) for message in request.messages)
        assert request.tools == []
        return ModelResponse(
            result=[AIMessage(content="Delivered, with browser verification blocked.")]
        )

    response = await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=original, tools=[{"name": "run_shell"}]
        ),
        handler,
    )
    assert "blocked" in response.result[0].text
    assert len(original) == 10
    assert isinstance(original[5], ToolMessage)


async def test_final_response_keeps_compressed_memory_and_does_not_invent_a_delivery():
    memory = AIMessage(
        content="Earlier verified facts.", additional_kwargs={"zeek_summary_artifact": "s"}
    )

    async def handler(request):
        assert memory in request.messages
        assert [message.id for message in request.messages if message.id] == ["check"]
        return ModelResponse(result=[AIMessage(content="The required check remains blocked.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[
                memory,
                HumanMessage(content="Check only."),
                AIMessage(content="Blocked.", id="check"),
            ],
        ),
        handler,
    )


async def test_final_delivery_drops_consumed_repair_but_preserves_user_and_verdict():
    user = HumanMessage(content="Finish the requested game and reply in Spanish.")
    repair = HumanMessage(
        content="Repair instructions, obsolete findings and a large check implementation.",
        additional_kwargs={"zeek_runtime_context": "verification_repair"},
    )
    delivered = AIMessage(content="The changed behavior and focused checks are complete.")
    verdict = AIMessage(content="Verification passed; real-device input remains unverified.")
    original = [user, repair, delivered, verdict]

    async def handler(request):
        assert request.messages == [user, delivered, verdict]
        assert original == [user, repair, delivered, verdict]
        return ModelResponse(result=[AIMessage(content="Recorded delivery.")])

    await FinalResponseContext().awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=original), handler
    )
