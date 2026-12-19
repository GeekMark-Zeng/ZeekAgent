"""Context uses only applicable, complete history and reports incompatible projections."""

import pytest

from tests.api.test_events import app as app
from tests.api.test_events import seed_run
from tests.integration.test_models import binding
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import TurnCreate


@pytest.fixture
async def conversation(app):
    run = await seed_run(app)
    return run, HistoryService(app.state.connections.business), binding("openai_chat").profile


async def record(app, run, role, blocks, **kwargs):
    async with app.state.connections.business.transaction() as transaction:
        return await HistoryService(app.state.connections.business).record_message(
            transaction, run.session_id, role, blocks, turn_id=run.turn_id, **kwargs
        )


async def test_current_run_cannot_read_later_queued_turns(app, conversation):
    run, _, profile = conversation
    later = await app.state.runs.create_turn(
        run.session_id,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Future instruction"}]}),
        "future",
    )
    assembler = ContextAssembler(app.state.connections.business)
    current = await assembler.for_run(run.id, profile)
    future = await assembler.for_run(later.body["run_id"], profile)
    assert [message.text for message in current.messages] == ["Explain this."]
    assert [message.text for message in future.messages] == ["Explain this.", "Future instruction"]


async def test_main_context_excludes_child_details_and_keeps_the_main_summary(app, conversation):
    run, _, profile = conversation
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    main = await journal.begin_invocation(run.id, 1, "main")
    child = await journal.begin_invocation(run.id, 1, "child", kind="subagent", parent_id=main.id)
    detail = await record(
        app,
        run,
        "assistant",
        [ContentBlock(type="text", text="Child details")],
        invocation_id=child.id,
    )
    summary = await record(
        app,
        run,
        "assistant",
        [ContentBlock(type="text", text="Main summary")],
        invocation_id=main.id,
    )
    context = await ContextAssembler(app.state.connections.business).for_run(run.id, profile)
    assert [message.text for message in context.messages] == ["Explain this.", "Main summary"]
    assert detail.id not in context.source_ids
    assert summary.id in context.source_ids


@pytest.mark.parametrize("status", ["streaming", "failed", "superseded"])
async def test_inactive_assistant_output_is_not_reused_as_a_completed_answer(
    app, conversation, status
):
    run, history, profile = conversation
    message = await record(
        app, run, "assistant", [ContentBlock(type="text", text="Incomplete answer")], status=status
    )
    context = await ContextAssembler(app.state.connections.business).for_run(run.id, profile)
    assert [item.text for item in context.messages] == ["Explain this."]
    assert context.omitted_message_ids == [message.id]
    assert (await history.get_message(message.id)).status == status


async def test_incomplete_tool_group_is_omitted_without_synthesizing_a_result(app, conversation):
    run, _, profile = conversation
    assistant = await record(
        app,
        run,
        "assistant",
        [
            ContentBlock(
                type="tool_call",
                tool_call_id="one",
                tool_name="read_file",
                data={"path": "one.txt"},
            ),
            ContentBlock(
                type="tool_call",
                tool_call_id="two",
                tool_name="read_file",
                data={"path": "two.txt"},
            ),
        ],
    )
    result = await record(
        app, run, "tool", [ContentBlock(type="tool_result", tool_call_id="one", text="One result")]
    )
    context = await ContextAssembler(app.state.connections.business).for_run(run.id, profile)
    assert [item.type for item in context.messages] == ["human"]
    assert context.omitted_message_ids == [assistant.id, result.id]
    assert context.diagnostics[0].code == "incomplete_tool_group"


async def test_complete_tool_group_preserves_arguments_structured_output_and_error_status(
    app, conversation
):
    run, _, profile = conversation
    await record(
        app,
        run,
        "assistant",
        [
            ContentBlock(
                type="tool_call",
                tool_call_id="call",
                tool_name="read_file",
                data={"path": "missing.txt"},
            )
        ],
    )
    await record(
        app,
        run,
        "tool",
        [
            ContentBlock(
                type="tool_result",
                tool_call_id="call",
                data={"status": "error", "code": "not_found"},
            )
        ],
    )
    context = await ContextAssembler(app.state.connections.business).for_run(run.id, profile)
    assert [item.type for item in context.messages] == ["human", "ai", "tool"]
    assert context.messages[1].tool_calls[0]["args"] == {"path": "missing.txt"}
    assert context.messages[2].status == "error"
    assert context.messages[2].tool_call_id == "call"
    assert '"code":"not_found"' in context.messages[2].content


async def test_provider_specific_reasoning_remains_in_history_and_is_reported_as_omitted(
    app, conversation
):
    run, history, profile = conversation
    reasoning = ContentBlock(type="reasoning", text="Public rationale")
    message = await record(
        app, run, "assistant", [reasoning, ContentBlock(type="text", text="Answer")]
    )
    context = await ContextAssembler(app.state.connections.business).for_run(run.id, profile)
    assert context.messages[-1].content == [{"type": "text", "text": "Answer"}]
    assert context.diagnostics[0].details["block_ids"] == [reasoning.block_id]
    assert (await history.get_message(message.id)).content_blocks[0] == reasoning


async def test_image_projection_uses_the_declared_artifact_resolver_and_preserves_detail(
    app, conversation
):
    run, _, profile = conversation
    message = await record(
        app, run, "user", [ContentBlock(type="image", artifact_id="image", data={"detail": "high"})]
    )
    seen = []

    async def load(artifact_id, detail):
        seen.append((artifact_id, detail))
        return {
            "type": "image",
            "source_type": "base64",
            "mime_type": "image/png",
            "data": "test-data",
        }

    context = await ContextAssembler(app.state.connections.business, image_loader=load).for_run(
        run.id, profile
    )
    assert seen == [("image", "high")]
    assert context.messages[-1].content[0]["data"] == "test-data"
    assert context.source_ids[-1] == message.id


async def test_incompatible_image_is_reported_before_resolving_artifact_content(app, conversation):
    run, _, profile = conversation
    await record(app, run, "user", [ContentBlock(type="image", artifact_id="image")])

    async def unavailable(artifact_id, detail):
        pytest.fail("An unsupported image must not be loaded.")

    with pytest.raises(ServiceError) as error:
        await ContextAssembler(app.state.connections.business, image_loader=unavailable).for_run(
            run.id, profile.model_copy(update={"vision": False})
        )
    assert error.value.code == ErrorCode.MODEL_CAPABILITY_UNSUPPORTED


async def test_context_projection_stops_at_its_configured_memory_bound(app, conversation):
    run, _, profile = conversation
    with pytest.raises(ServiceError) as error:
        await ContextAssembler(app.state.connections.business, max_projection_bytes=1).for_run(
            run.id, profile
        )
    assert error.value.code == ErrorCode.PAYLOAD_TOO_LARGE
    assert error.value.details["limit_bytes"] == 1


@pytest.mark.parametrize("separate_messages", [False, True])
async def test_resolved_images_also_obey_the_total_projection_byte_limit(
    app, conversation, separate_messages
):
    run, _, profile = conversation
    blocks = [ContentBlock(type="image", artifact_id=f"image-{index}") for index in range(2)]
    if separate_messages:
        for block in blocks:
            await record(app, run, "user", [block])
    else:
        await record(app, run, "user", blocks)
    loaded = []

    async def load(artifact_id, detail):
        loaded.append(artifact_id)
        return {
            "type": "image",
            "source_type": "base64",
            "mime_type": "image/png",
            "data": "a" * 3000,
        }

    with pytest.raises(ServiceError) as error:
        await ContextAssembler(
            app.state.connections.business, image_loader=load, max_projection_bytes=4096
        ).for_run(run.id, profile)
    assert error.value.code == ErrorCode.PAYLOAD_TOO_LARGE
    assert loaded == ["image-0", "image-1"]
