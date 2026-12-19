"""Compression prepares space for observed growth without imposing a task quota."""

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
    ContextGroup,
    partition_context,
)
from zeekagent.domain.context_compression import ContextSettings


def test_growth_triggers_compaction_before_the_input_limit():
    groups = tuple(ContextGroup(str(i), ("old",), 1000) for i in range(8)) + (
        ContextGroup("assignment", ("current",), 100, user_input=True),
        ContextGroup("latest", ("current",), 1000),
    )
    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=10000,
        overhead_tokens=100,
        settings=ContextSettings(),
    )
    assert result.summarized
    assert groups[-2:] == result.retained[-2:]
    assert result.blocked is None


def test_planning_keeps_recent_work_instead_of_reserving_maximum_summary_output():
    groups = tuple(ContextGroup(str(i), ("old",), 1000) for i in range(9)) + (
        ContextGroup("assignment", ("current",), 100, user_input=True),
        ContextGroup("latest", ("current",), 1000),
    )
    options = dict(
        current_turn_id="current",
        input_limit=10000,
        overhead_tokens=100,
        settings=ContextSettings(),
    )
    result = partition_context(groups, **options)
    assert result.summarized
    assert len(result.retained) > 2
    assert result.estimated_summary_tokens < 1000


def test_incomplete_tools_and_unresolved_errors_are_not_selected_for_summary():
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
        identify_groups,
    )
    from zeekagent.adapters.storage.api.context_records import ContextRecord

    messages = [
        HumanMessage(content="Preserve the keyboard controls.", id="user"),
        AIMessage(content="Older implementation evidence " * 2000, id="old"),
        AIMessage(
            content="",
            id="failed",
            tool_calls=[
                {
                    "id": "read",
                    "name": "read_file",
                    "args": {"path": "controls.js"},
                }
            ],
        ),
        ToolMessage(content="Read failed", id="result", tool_call_id="read", status="error"),
        AIMessage(
            content="",
            id="pending",
            tool_calls=[
                {
                    "id": "write",
                    "name": "write_file",
                    "args": {"path": "pending.js"},
                }
            ],
        ),
        HumanMessage(content="Keep the original visual style too.", id="steer"),
    ]
    records = {
        message.id: ContextRecord(message.id, 1, "sha256:" + "0" * 64, "current", [])
        for message in messages
    }
    _, groups, _ = identify_groups(messages, records, {}, {}, "current")
    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=6000,
        overhead_tokens=100,
        settings=ContextSettings(),
    )
    assert result.summarized == (groups[1],)
    assert groups[2:] == result.retained[1:]


def test_predictive_target_does_not_evict_only_current_file_evidence():
    groups = (
        ContextGroup("user", ("current",), 100, user_input=True),
        ContextGroup("active-file", ("current",), 8000, relevance=2),
        ContextGroup("latest", ("current",), 500),
    )
    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=10000,
        overhead_tokens=100,
        settings=ContextSettings(),
    )
    assert result.pressure.needs_compaction
    assert result.retained == groups
    assert result.summarized == () and result.blocked is None


def test_calibrated_target_recalculates_uncertainty_for_the_projected_input():
    from zeekagent.context.internal.runtime.context_plan import context_pressure

    pressure = context_pressure(80000, 616000, (1000,), estimate_error_ratio=7.6)

    assert pressure.needs_compaction
    target = pressure.target
    assert 71000 < target < 72000
    projected = context_pressure(target, 616000, (1000,), estimate_error_ratio=7.6)
    assert projected.input_tokens + projected.error_margin + 2000 <= 616000


def test_compaction_prefers_one_large_source_over_many_separated_small_sources():
    groups = (
        ContextGroup("user", ("current",), 100, user_input=True),
        *(
            group
            for index in range(8)
            for group in (
                ContextGroup(f"small-{index}", ("current",), 300),
                ContextGroup(f"protected-{index}", ("current",), 1, protected=True),
            )
        ),
        ContextGroup("large", ("current",), 8000),
        ContextGroup("latest", ("current",), 100),
    )

    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=10000,
        overhead_tokens=100,
        settings=ContextSettings(),
    )

    assert [group.key for group in result.summarized] == ["large"]
    assert result.retained == tuple(group for group in groups if group.key != "large")
