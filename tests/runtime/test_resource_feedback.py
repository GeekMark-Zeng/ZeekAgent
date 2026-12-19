"""Lightweight request-local facts must never consume another model attempt."""

from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import HumanMessage, ToolMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute
from zeekagent.adapters.engines.langgraph.context.internal.runtime.resource_feedback import (
    ResourceReading,
    due,
    resource_note,
)
from zeekagent.domain.runs import Usage


@pytest.mark.parametrize("disabled", [False, True])
async def test_status_uses_the_last_tool_boundary_without_extra_calls_or_history(
    execution,
    tmp_path,
    disabled,
):
    if disabled:
        execution[1].settings.harness_disabled = ("resource_feedback",)
    session = await workspace_session(execution, tmp_path / "data")
    reqs = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("read", {"directory": "."})] for _ in range(9)],
    )
    assert len(reqs) == 10
    visible = [
        i
        for i, req in enumerate(reqs)
        if any("[Runtime data only:" in str(msg) for msg in req["messages"])
    ]
    assert visible == ([] if disabled else [8])
    if not disabled:
        assert "Run usage through" in str(reqs[8]["messages"][-1])
        assert "context ~" in str(reqs[8]["messages"][-1])
    assert len({r.get("max_completion_tokens", r.get("max_tokens")) for r in reqs}) == 1


def test_a_note_does_not_consume_the_remaining_safety_margin():
    tool = ToolMessage(content="Done", tool_call_id="call")
    assert due([tool], 8, 200, 4096)
    assert due([tool], 3, 3300, 4096)
    assert not due([tool], 3, 100, 4096)
    assert not due([tool], 8, 3950, 4096)
    assert not due([HumanMessage(content="Continue")], 8, 1500, 4096)


def test_missing_provider_data_and_unreliable_charges_are_not_fabricated():
    now = datetime.now(UTC)
    note = resource_note(
        ResourceReading(
            "Agent",
            4,
            Usage(input_tokens=1206, estimated=True, cost_amount=4.1, currency="USD"),
            None,
            now - timedelta(seconds=15),
        ),
        now,
        3000,
        8192,
        [],
    )
    assert "input 1206" in note.text and "15s" in note.text
    assert not any(label in note.text for label in ("cost", "USD", "cached", "output", "agents"))
