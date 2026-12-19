"""Durable outcome recovery is scoped to this run's main execution, not child history."""

from langchain_core.messages import AIMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.context.internal.runtime.run_delivery_context import (
    RunDeliveryContext,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest


async def test_outcome_context_recovers_main_handoff_without_private_reasoning_or_child_data(
    execution,
):
    runs, _, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("outcome-context")
    journal = ExecutionJournal(runs.database)
    main = await journal.begin_invocation(run.id, 1, "main-outcome")
    child = await journal.begin_invocation(
        run.id, 1, "child-outcome", kind="subagent", parent_id=main.id
    )
    handoffs = (
        (main, "Created the complete requested game."),
        (child, "PRIVATE_CHILD"),
        (main, "<tool_call>RAW_PROTOCOL_PAYLOAD</tool_call>"),
        (main, "<\uff5cDSML\uff5c calls>RAW_PROTOCOL_PAYLOAD</\uff5cDSML\uff5c calls>"),
    )
    for index, (owner, text) in enumerate(handoffs):
        attempt = await journal.begin_attempt(owner.id, "handoff-" + str(index), kind="model")
        message = AIMessage(
            content=[
                {"type": "reasoning", "reasoning": "PRIVATE_REASONING"},
                {"type": "text", "text": text},
            ]
        )
        await ContextService(runs.database).capture(
            attempt.id,
            model_ref=None,
            message_sources=[],
            memory_sources=[],
            input_digest=content_digest(text),
            estimated_tokens=10,
            diagnostics=[
                Diagnostic(
                    code="workflow_handoff",
                    message="Saved handoff",
                    severity="info",
                    details={
                        "stage": "implementation",
                        "native_message": message.model_dump(mode="json"),
                    },
                )
            ],
        )
        await journal.finish_attempt(attempt.id, "succeeded")
    context = await RunDeliveryContext(runs.database, run).read()
    assert '"admitted_run_objective":"Hello"' in context
    assert "Created the complete requested game." in context
    assert "PRIVATE_CHILD" not in context
    assert "PRIVATE_REASONING" not in context
    assert "RAW_PROTOCOL_PAYLOAD" not in context
    objective = await RunDeliveryContext(runs.database, run).read(include_history=False)
    assert '"admitted_run_objective":"Hello"' in objective
    assert "Created the complete requested game." not in objective
    verification_context = await RunDeliveryContext(runs.database, run).read(
        check_name="acceptance"
    )
    assert '"admitted_run_objective":"Hello"' in verification_context
    assert "Created the complete requested game." not in verification_context
    assert '"source_copy_operations":0' in verification_context
    assert "PRIVATE_CHILD" not in verification_context
    assert "PRIVATE_REASONING" not in verification_context
    assert await RunDeliveryContext(runs.database, run, scope_id="workflow-node").read() == ""
    other = await accept(runs, session, "different-run")
    assert (
        "Created the complete requested game."
        not in await RunDeliveryContext(runs.database, other).read()
    )
