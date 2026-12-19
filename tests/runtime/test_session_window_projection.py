"""A small final call and child-private inputs do not replace the retained main window."""

from langchain_core.messages import HumanMessage, SystemMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.context.internal.application.context_window import (
    SessionContextWindowService,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import content_digest


async def test_final_request_and_child_history_do_not_shrink_or_inflate_window(execution):
    runs, driver, session, _, _, _ = execution
    run = await accept(runs, session)
    await runs.claim("window")
    configuration = await runs.configuration(run.id)
    journal = ExecutionJournal(runs.database)
    main = await journal.begin_invocation(run.id, 1, "main-window")
    child = await journal.begin_invocation(
        run.id, 1, "child-window", kind="subagent", parent_id=main.id
    )
    for key, tokens, tool_args in (
        ("execution", 1000, {"tools": [{"name": "read_file", "description": "Read a file"}]}),
        ("delivery", 1, {}),
    ):
        attempt = await journal.begin_attempt(main.id, key, kind="model")
        estimate = estimate_input(
            [[SystemMessage(content="Execute safely. " * tokens), HumanMessage(content="Work")]],
            tool_args,
        )
        await ContextService(runs.database).capture(
            attempt.id,
            model_ref=configuration.model_ref,
            message_sources=[],
            memory_sources=[],
            input_digest=content_digest(key),
            estimated_tokens=estimate.total,
            diagnostics=[estimate.diagnostic()],
            model_profile=configuration.model_binding.profile,
        )
        await journal.finish_attempt(attempt.id, "succeeded")
    window = SessionContextWindowService(runs.database, driver.settings)
    before = await window.get(session)
    assert before.system_tokens > 1000 and before.tool_tokens > 0
    async with runs.database.transaction() as transaction:
        await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="Child private content. " * 2000)],
            turn_id=run.turn_id,
            invocation_id=child.id,
        )
    assert (await window.get(session)).estimated_input_tokens == before.estimated_input_tokens
    async with runs.database.transaction() as transaction:
        await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="Retained main output. " * 500)],
            turn_id=run.turn_id,
            invocation_id=main.id,
        )
    assert (await window.get(session)).estimated_input_tokens > before.estimated_input_tokens + 1000
