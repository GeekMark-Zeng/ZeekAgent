"""Native summaries use managed model attempts without publishing phantom chat messages."""

import pytest

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.internal.runtime.memory_context import (
    MemoryInjection,
    current_memory,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_runner import (
    SummaryRunner,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.failure_diagnostics import (
    StructuredStageFailure,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.contexts import ContextSource


@pytest.mark.parametrize("native", ["native", "tool", "text", "window", "reasoning"])
async def test_summary_calls_native_provider_and_records_only_actual_quoted_sources(
    execution, native
):
    runs, driver, session, requests, path, configuration = execution
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = (
        native in {"native", "window", "reasoning"}
    )
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["tool_calling"] = (
        native != "text"
    )
    import json

    if native == "window":
        profile = configuration["providers"]["test"]["definition"]["model_profiles"][0]
        profile.update(context_window_tokens=8192, max_output_tokens=2048)
    if native == "reasoning":
        profile = configuration["providers"]["test"]["definition"]["model_profiles"][0]
        profile.update(
            context_window_tokens=1000000,
            max_output_tokens=384000,
            reasoning=True,
            reasoning_effort="high",
        )
    path.write_text(json.dumps(configuration), encoding="utf-8")
    value = {
        "narrative": "Retained original goal",
        "facts": [{"action": "Investigated", "result": "Verified"}],
        "constraints": ["Keep the original constraint"],
        "open_tasks": [],
    }

    async def respond(payload):
        if native == "tool":
            # A tool-capable model without native schemas receives a local JSON contract.
            assert not payload.get("tools")
            assert "ConversationSummary" in str(payload["messages"])
        return json_stream(value)

    transport(execution, respond)
    accepted = await accept(runs, session)
    run = await runs.claim("summary")
    config = await runs.configuration(run.id)
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "summary-parent")
    attempt = await driver.journal.begin_attempt(invocation.id, "summary-graph", kind="graph")
    observer = ModelObserver(driver.journal, invocation.id, parent_attempt_id=attempt.id)
    scope = ModelCallScope()
    prepared = await ContextAssembler(runs.database).for_run(run.id, config.model_binding.profile)
    before = await messages(runs, session)
    token = current_memory.set(
        MemoryInjection(
            sources=[ContextSource(id="unrelated-memory", version=1, digest="sha256:" + "0" * 64)]
        )
    )
    try:
        result = await SummaryRunner(
            driver.summary_environment(), run, config, observer, scope
        ).summarize(
            prepared.messages,
            prepared.message_sources,
            binding=config.model_binding,
            fallbacks=config.fallback_bindings,
        )
    finally:
        current_memory.reset(token)
        await scope.cancel()
    assert result.document.narrative == value["narrative"]
    assert len(requests) == 1
    assert "Hello" in json.dumps(requests[0])
    assert (await messages(runs, session)) == before
    context = await ContextService(runs.database).get(invocation_id=invocation.id)
    assert context.message_sources == prepared.message_sources
    assert context.memory_ids == []
    if native == "window":
        assert context.context_window_tokens == 8192
        assert context.max_output_tokens == 2048
        assert context.max_input_tokens == 6144
    if native == "reasoning":
        assert context.max_output_tokens == 384000
        assert context.max_input_tokens == 616000
        assert config.model_binding.profile.max_output_tokens == 384000
    assert any(item.code == "summary_input_projection" for item in context.diagnostics)
    await driver.journal.finish_attempt(attempt.id, "succeeded")
    await driver.journal.finish_invocation(invocation.id, "succeeded")
    await runs.finish(accepted.id, accepted.generation, "succeeded")


@pytest.mark.parametrize("recovers", [True, False])
async def test_summary_format_recovery_is_bounded_and_preserves_source_constraints(
    execution, recovers
):
    from tests.integration.test_models import chat_stream

    runs, driver, session, requests, *_ = execution
    await accept(runs, session)
    run = await runs.claim("summary-repair")
    config = await runs.configuration(run.id)
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "summary-parent")
    observer = ModelObserver(driver.journal, invocation.id)
    scope = ModelCallScope()
    prepared = await ContextAssembler(runs.database).for_run(run.id, config.model_binding.profile)
    before = await messages(runs, session)

    async def respond(payload):
        if recovers and len(requests) == 2:
            assert not payload.get("tools")
            assert "ConversationSummary" in str(payload["messages"])
            return json_stream(
                {
                    "narrative": "Retain Hello",
                    "constraints": ["Keep the original request"],
                    "facts": [],
                    "open_tasks": [],
                }
            )
        return chat_stream().replace('"finish_reason": "stop"', '"finish_reason": "length"')

    transport(execution, respond)
    try:
        invocation_call = SummaryRunner(
            driver.summary_environment(), run, config, observer, scope
        ).summarize(
            prepared.messages,
            prepared.message_sources,
            binding=config.model_binding,
            fallbacks=[],
        )
        if recovers:
            result = await invocation_call
            assert result.document.constraints == ["Keep the original request"]
        else:
            with pytest.raises(StructuredStageFailure) as error:
                await invocation_call
            assert error.value.diagnostic.details["stage"] == "context_summary"
            assert error.value.diagnostic.details["reason"] == "response_truncated"
        assert len(requests) == 2
        assert "Hello" in str(requests[1]["messages"])
        assert "concise" in str(requests[1]["messages"]).lower()
        assert requests[1].get("tools", []) == []
        assert "ConversationSummary" in str(requests[1]["messages"])
        assert all(
            request.get("max_completion_tokens", request.get("max_tokens")) == 128
            for request in requests
        )
        assert await messages(runs, session) == before
    finally:
        await scope.cancel()
