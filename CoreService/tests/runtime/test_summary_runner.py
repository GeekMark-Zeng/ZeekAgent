"""Native summaries use managed model attempts without publishing phantom chat messages."""

import pytest

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.application.contexts import ContextService
from zeekagent.domain.contexts import ContextSource
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.memory_context import MemoryInjection, current_memory
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.summary_runner import SummaryRunner


@pytest.mark.parametrize("native", ["native", "tool", "text", "window"])
async def test_summary_calls_native_provider_and_records_only_actual_quoted_sources(
    execution, native
):
    runs, driver, session, requests, path, configuration = execution
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["structured_output"] = (
        native in {"native", "window"}
    )
    configuration["providers"]["test"]["definition"]["model_profiles"][0]["tool_calling"] = (
        native != "text"
    )
    import json

    if native == "window":
        profile = configuration["providers"]["test"]["definition"]["model_profiles"][0]
        del profile["max_input_tokens"]
        profile.update(context_window_tokens=8192, max_output_tokens=2048)
    path.write_text(json.dumps(configuration), encoding="utf-8")
    value = {
        "narrative": "Retained original goal",
        "facts": [{"action": "Investigated", "result": "Verified"}],
        "constraints": ["Keep the original constraint"],
        "open_tasks": [],
    }

    async def respond(payload):
        return (
            json_stream(value)
            if native != "tool"
            else tool_stream([("ConversationSummary", value)])
        )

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
        result = await SummaryRunner(driver, run, config, observer, scope).summarize(
            prepared.messages,
            prepared.message_sources,
            binding=config.model_binding,
            fallbacks=config.fallback_bindings,
            max_output_tokens=128,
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
        assert context.max_output_tokens == 128
        assert context.max_input_tokens == 8064
    assert any(item.code == "summary_input_projection" for item in context.diagnostics)
    await driver.journal.finish_attempt(attempt.id, "succeeded")
    await driver.journal.finish_invocation(invocation.id, "succeeded")
    await runs.finish(accepted.id, accepted.generation, "succeeded")
