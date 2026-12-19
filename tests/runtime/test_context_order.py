"""Model projections preserve complete tool exchanges across queued inputs and answers."""

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.serialization import content_digest, utc_now


def message(identifier, role, turn, text="text", blocks=None):
    content = blocks or [ContentBlock(type="text", text=text)]
    return Message(
        id=identifier,
        created_at=utc_now(),
        updated_at=utc_now(),
        session_id="session",
        turn_id=turn,
        role=role,
        content_blocks=content,
        status="completed",
        content_digest=content_digest([block.model_dump(mode="json") for block in content]),
    )


def profile():
    return ModelProfile(
        name="test",
        context_window_tokens=10100,
        max_output_tokens=100,
        vision=False,
        tool_calling=True,
        structured_output=False,
    )


def exchange():
    return (
        message(
            "call",
            "assistant",
            "first",
            blocks=[
                ContentBlock(
                    type="tool_call",
                    tool_call_id="ask",
                    tool_name="ask_user",
                    data={"prompt": "Choose"},
                )
            ],
        ),
        message(
            "result",
            "tool",
            "first",
            blocks=[ContentBlock(type="tool_result", tool_call_id="ask", text="Selected")],
        ),
    )


async def test_answer_between_call_and_result_does_not_hide_the_complete_exchange():
    call, result = exchange()
    values = [message("goal", "user", "first"), call, message("answer", "user", "first"), result]
    projected = await ContextAssembler(None).project(values, profile())
    assert projected.source_ids == ["goal", "call", "result", "answer"]
    assert [item.type for item in projected.messages] == ["human", "ai", "tool", "human"]
    assert projected.omitted_message_ids == []


async def test_queued_user_turn_follows_the_previous_turns_late_outputs():
    call, result = exchange()
    values = [
        message("goal", "user", "first"),
        call,
        message("queued", "user", "second"),
        result,
        message("previous-answer", "assistant", "first"),
    ]
    projected = await ContextAssembler(None).project(values, profile())
    assert projected.source_ids == ["goal", "call", "result", "previous-answer", "queued"]
    assert [item.id for item in values] == ["goal", "call", "queued", "result", "previous-answer"]


async def test_matching_call_id_from_another_turn_cannot_complete_an_older_exchange():
    call, result = exchange()
    result = result.model_copy(update={"turn_id": "second"})
    values = [message("goal", "user", "first"), call, message("queued", "user", "second"), result]
    projected = await ContextAssembler(None).project(values, profile())
    assert projected.source_ids == ["goal", "queued"]
