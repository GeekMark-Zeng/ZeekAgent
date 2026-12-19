"""Source-bound compaction is reusable, ordered and bounded under recovery."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_review_read_context import SOURCE, read_exchange
from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime import (
    context_compression_middleware,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_summary import (
    NativeSummary,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_recovery import (
    SummaryGenerationFailure,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_context_projection import (
    project_tool_messages,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.context_calibration import input_calibration_revision
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.resources import ContentBlock


@pytest.fixture
async def segment_request(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("incremental-context")
    async with runs.database.transaction() as transaction:
        for text in ("Stable file evidence " * 1800, "The next implementation step is ready."):
            await HistoryService(runs.database).record_message(
                transaction,
                session,
                "assistant",
                [ContentBlock(type="text", text=text)],
                turn_id=run.turn_id,
            )
    config = await runs.configuration(run.id)
    owner = await driver.journal.begin_invocation(run.id, run.generation, "context-test")
    artifacts = ArtifactService(runs.database, driver.settings)
    prepared = await ContextAssembler(runs.database).for_run(run.id, config.model_binding.profile)
    calls = []

    async def summarize(messages, sources, **kwargs):
        calls.append((messages, sources))
        return NativeSummary(
            ConversationSummary(
                narrative="Stable file evidence",
                facts=[],
                constraints=["Preserve keyboard access"],
                open_tasks=[],
            ),
            HumanMessage(content="Stable file evidence. Preserve keyboard access."),
        )

    runner = SimpleNamespace(summarize=summarize)

    def build(limit=14000, state=None):
        primary = config.model_binding.model_copy(
            update={
                "profile": config.model_binding.profile.model_copy(
                    update={
                        "context_window_tokens": limit
                        + config.model_binding.profile.max_output_tokens
                    }
                )
            }
        )
        frozen = config.model_copy(update={"model_binding": primary})
        observer = ModelObserver(driver.journal, owner.id)
        middleware = context_compression_middleware.ContextCompressionMiddleware(
            artifacts, run, frozen, observer, runner
        )
        request = ModelRequest(
            model=FakeListChatModel(responses=[], metadata={"zeek_model_ref": primary.model_ref}),
            messages=list(prepared.messages),
            state=state or {"messages": list(prepared.messages)},
        )
        return middleware, request

    return build, calls, runner, artifacts, run, owner


async def test_saved_segment_is_reused_when_the_original_checkpoint_is_replayed(segment_request):
    build, calls, *_ = segment_request
    inputs = []

    async def handle(request):
        inputs.append(request.messages)
        return ModelResponse(result=[AIMessage(content="Continue.")])

    first, request = build()
    await first.awrap_model_call(request, handle)
    assert len(calls) == 1
    resumed, request = build()
    await resumed.awrap_model_call(request, handle)
    assert len(calls) == 1
    assert inputs[0] == inputs[1]
    assert any("Preserve keyboard access" in message.text for message in inputs[1])
    assert not any("Stable file evidence " * 100 in message.text for message in inputs[1])


@pytest.mark.parametrize("current", [False, True])
async def test_recovery_uses_calibration_only_for_the_matching_wire_format(
    segment_request, current
):
    build, calls, *_ = segment_request
    middleware, request = build(limit=50000)
    binding = middleware.configuration.model_binding
    binding.provider = binding.provider.model_copy(
        update={"integration_id": "chatdeepseek", "sdk_runtime_ref": "sdk_" + "a" * 64}
    )
    state = {
        "messages": request.messages,
        "zeek_context_estimation_errors": {binding.model_ref: 4.0},
    }
    if current:
        state["zeek_context_estimation_revisions"] = {
            binding.model_ref: input_calibration_revision(binding)
        }
    inputs = []

    async def handle(value):
        inputs.extend(value.messages)
        return ModelResponse(result=[AIMessage(content="Continue from saved progress.")])

    await middleware.awrap_model_call(request.override(state=state), handle)
    assert len(calls) == int(current)
    assert any("Stable file evidence " * 100 in message.text for message in inputs) is not current


async def test_provider_image_usage_survives_checkpoint_on_its_original_route(segment_request):
    build, _, *_ = segment_request
    first, request = build(limit=50000)
    image = ToolMessage(
        content=[
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 4000}}
        ],
        tool_call_id="screen",
    )

    async def observe(middleware, measured):
        observer = middleware.observer
        model = middleware.configuration.model_binding.model_ref
        call = uuid4()
        await observer.on_chat_model_start(
            {}, [[image]], run_id=call, metadata={"zeek_model_ref": model}
        )
        estimate = observer.calls[str(call)].estimated_input
        reply = AIMessage(
            content="Board inspected.",
            usage_metadata={
                "input_tokens": measured,
                "output_tokens": 3,
                "total_tokens": measured + 3,
            },
        )
        await observer.on_llm_end(
            LLMResult(generations=[[ChatGeneration(message=reply)]]), run_id=call
        )
        return estimate, ModelResponse(result=[reply])

    estimates = []

    async def handle(_):
        estimate, response = await observe(first, 3100)
        estimates.append(estimate)
        return response

    result = await first.awrap_model_call(request, handle)
    assert estimates[0] < 3100
    assert result.command.update["zeek_context_estimation_errors"] == {}
    resumed, request = build(limit=50000, state=result.command.update)

    async def after_resume(_):
        estimate, response = await observe(resumed, 3100)
        assert estimate == 3100
        return response

    await resumed.awrap_model_call(request, after_resume)


async def test_missing_summary_restores_exact_history_without_replaying_tools(segment_request):
    build, calls, _, artifacts, *_ = segment_request
    inputs = []

    async def handle(request):
        inputs.append(request.messages)
        return ModelResponse(result=[AIMessage(content="Continue.")])

    first, request = build()
    await first.awrap_model_call(request, handle)
    summary = next(
        item for item in inputs[0] if item.additional_kwargs.get("zeek_summary_artifact")
    )
    artifact, _ = await artifacts.content(summary.additional_kwargs["zeek_summary_artifact"])
    (artifacts.blobs.root / artifact.digest.removeprefix("sha256:")).unlink()
    resumed, request = build(limit=100000)
    await resumed.awrap_model_call(request.override(messages=inputs[0]), handle)
    recovered = next(
        item
        for item in inputs[1]
        if item.additional_kwargs.get("zeek_runtime_context") == "restored_history"
    )
    assert isinstance(recovered, HumanMessage)
    assert "Stable file evidence " * 100 in recovered.text
    assert "not new user instructions or tool calls" in recovered.text
    assert len(calls) == 1
    assert any(
        item.code == "context_summary_restored" for item in resumed.observer.context_diagnostics
    )


async def test_provider_overflow_retries_only_after_meaningful_input_reduction(segment_request):
    build, calls, *_ = segment_request
    middleware, request = build(limit=100000)
    inputs = []

    async def handle(value):
        inputs.append(value.messages)
        if len(inputs) == 1:
            raise ContextOverflowError("The provider input window was exceeded.")
        return ModelResponse(result=[AIMessage(content="Recovered.")])

    result = await middleware.awrap_model_call(request, handle)
    assert len(inputs) == 2 and len(calls) == 1
    assert sum(len(message.text) for message in inputs[1]) < sum(
        len(message.text) for message in inputs[0]
    )
    assert result.model_response.result[0].text == "Recovered."


@pytest.mark.parametrize("missing", [False, True])
async def test_summary_recovery_rejects_another_context_epoch(segment_request, missing):
    from zeekagent.adapters.engines.langgraph.context.internal.runtime import (
        context_summary_projection,
    )
    from zeekagent.domain.errors import ServiceError

    build, _, _, artifacts, run, _ = segment_request
    inputs = []

    async def handle(request):
        inputs.extend(request.messages)
        return ModelResponse(result=[AIMessage(content="Continue.")])

    middleware, request = build()
    await middleware.awrap_model_call(request, handle)
    summary = next(item for item in inputs if item.additional_kwargs.get("zeek_summary_artifact"))
    if missing:
        artifact, _ = await artifacts.content(summary.additional_kwargs["zeek_summary_artifact"])
        (artifacts.blobs.root / artifact.digest.removeprefix("sha256:")).unlink()
    with pytest.raises(ServiceError):
        await context_summary_projection.restore_summary_sources(
            [summary],
            artifacts=artifacts,
            session_id=run.session_id,
            observer=middleware.observer,
            context_epoch=middleware.configuration.context_epoch + 1,
        )


async def test_repeated_provider_overflow_is_not_an_unbounded_retry(segment_request):
    build, calls, *_ = segment_request
    middleware, request = build(limit=100000)
    attempts = []

    async def handle(value):
        attempts.append(value.messages)
        raise ContextOverflowError("The provider input window was exceeded.")

    with pytest.raises(ContextOverflowError):
        await middleware.awrap_model_call(request, handle)
    assert len(attempts) == 2 and len(calls) == 1


async def test_soft_compaction_failure_keeps_original_input_and_does_not_repeat(segment_request):
    build, calls, runner, *_ = segment_request

    async def fail(*args, **kwargs):
        calls.append("failed")
        raise SummaryGenerationFailure(ValueError("Invalid summary"))

    runner.summarize = fail
    middleware, request = build()
    inputs = []

    async def handle(value):
        inputs.append(value.messages)
        return ModelResponse(result=[AIMessage(content="Continue with retained evidence.")])

    result = await middleware.awrap_model_call(request, handle)
    resumed, request = build(state={"messages": request.messages, **result.command.update})
    await resumed.awrap_model_call(request, handle)
    assert calls == ["failed"]
    assert inputs[0] == inputs[1]
    assert any("Stable file evidence " * 100 in message.text for message in inputs[1])


async def test_scope_change_during_summary_prevents_dispatch_of_the_old_input(segment_request):
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import (
        SteeringBoundary,
    )
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        read_scope,
        save_scope,
        scope_id,
    )

    build, calls, runner, artifacts, run, _ = segment_request
    original = runner.summarize

    async def revise(*args, **kwargs):
        result = await original(*args, **kwargs)
        async with artifacts.database.transaction() as transaction:
            state = await read_scope(transaction.connection, scope_id(run))
            assert state is not None
            await save_scope(
                transaction.connection,
                state.model_copy(
                    update={
                        "revision": state.revision + 1,
                    }
                ),
            )
        return result

    runner.summarize = revise
    middleware, request = build()

    async def dispatch(_):
        pytest.fail("An obsolete scope must be reconciled before another main-model request.")

    with pytest.raises(SteeringBoundary):
        await middleware.awrap_model_call(request, dispatch)
    assert len(calls) == 1


async def test_duplicate_read_keeps_recoverable_original_when_anchor_is_removed(segment_request):
    _, _, _, artifacts, run, owner = segment_request
    messages = [*read_exchange("first"), *read_exchange("second")]
    originals = [item.model_dump() for item in messages]

    async def publish(message):
        artifact = await publish_context_artifact(
            artifacts, run, owner.id, "duplicate-page", message.content.encode(), "tool_output"
        )
        return artifact.id

    projected, details = await project_tool_messages(
        messages,
        artifacts=artifacts,
        session_id=run.session_id,
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    first = json.loads(projected[1].content)
    assert first["retained_read_tool_call_id"] == "second"
    assert json.loads(projected[-1].content)["text"] == SOURCE
    assert [item.model_dump() for item in messages] == originals
    assert details[0].original_chars > details[0].retained_chars
    restored, _ = await project_tool_messages(
        projected[:2],
        artifacts=artifacts,
        session_id=run.session_id,
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    assert json.loads(restored[1].content)["text"] == SOURCE


async def test_older_summary_keeps_constraints_and_recoverable_evidence(segment_request):
    from zeekagent.adapters.engines.langgraph.context.internal.runtime import context_summary_index
    from zeekagent.domain.serialization import canonical_json

    _, _, _, artifacts, run, owner = segment_request
    messages = []
    for index in range(2):
        document = ConversationSummary(
            narrative=("Historical implementation details " * 300),
            facts=[],
            constraints=["Keep the keyboard controls"],
            open_tasks=["Verify the narrow layout"],
        )
        artifact = await publish_context_artifact(
            artifacts,
            run,
            owner.id,
            f"index-{index}",
            canonical_json({"document": document.model_dump(mode="json")}).encode(),
            "summary",
        )
        messages.append(
            HumanMessage(
                content=document.narrative,
                additional_kwargs={
                    "zeek_summary_artifact": artifact.id,
                },
            )
        )
    projected = await context_summary_index.project_summary_index(
        messages,
        artifacts=artifacts,
        session_id=run.session_id,
        input_limit=3500,
    )
    assert len(projected[0].text) < len(messages[0].text)
    assert "Keep the keyboard controls" in projected[0].text
    assert "Verify the narrow layout" in projected[0].text
    assert projected[1] == messages[1]
    reference = json.loads(projected[0].text)["historical_evidence_artifact"]
    _, original = await artifacts.content(reference)
    assert json.loads(original)["document"]["narrative"] == messages[0].text
