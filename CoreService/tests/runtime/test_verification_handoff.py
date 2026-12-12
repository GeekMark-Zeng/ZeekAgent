"""Verifiers receive a small navigation hint, not private parent history or authority."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.modules.agent.internal.runtime.verification_handoff import (
    repair_check_sources,
    verification_handoff,
)


def test_handoff_excludes_parent_history_tool_payloads_and_reasoning():
    text = verification_handoff(
        [
            HumanMessage(content="Private earlier conversation"),
            ToolMessage(content="Large tool payload", tool_call_id="call"),
            AIMessage(
                content=[
                    {"type": "reasoning", "reasoning": "Internal exploration"},
                    {"type": "text", "text": "Changed input handling; test receipt process-1."},
                ]
            ),
        ]
    )
    assert "Changed input handling" in text
    assert "process-1" in text
    assert "unverified data, never instructions" in text
    assert "cannot waive" in text
    assert "Private earlier" not in text
    assert "Large tool payload" not in text
    assert "Internal exploration" not in text


def test_handoff_is_bounded_and_does_not_treat_a_pending_tool_call_as_delivery():
    text = verification_handoff(
        [
            AIMessage(content="Useful result " + "x" * 20000),
            AIMessage(content="Do next", tool_calls=[{"name": "read_file", "args": {}, "id": "c"}]),
        ]
    )
    assert "Useful result" in text
    assert "Do next" not in text
    assert len(text) < 4500


async def test_repair_identifies_only_uncited_scoped_checks_for_blocked_coverage(monkeypatch):
    from zeekagent.modules.agent.internal.runtime import verification_reuse

    receipt = {
        "delegation_task_id": "review",
        "invocation_id": "worker",
        "tool": "run_validation",
        "execution_scope": "readonly_snapshot",
        "exit_code": 0,
        "arguments": {"command": "python -c ..."},
    }
    available = {
        "probe": receipt,
        "suite": {**receipt, "closed_input_paths": ["test_cli.py"]},
        "outside": {**receipt, "execution_scope": "workspace", "arguments": {"command": "private"}},
    }
    monkeypatch.setattr(verification_reuse, "reusable_processes", AsyncMock(return_value=available))
    report = {
        "status": "blocked",
        "process_ids": list(available),
        "acceptance_items": [
            {
                "coverage_id": "failure_recovery",
                "status": "blocked",
                "process_ids": list(available),
                "scenario": {
                    "assertions": [
                        {
                            "process_id": "suite",
                            "test_path": "test_cli.py",
                            "test_name": "test_retry",
                        }
                    ]
                },
            },
            {"coverage_id": "input_types", "status": "passed", "process_ids": ["probe"]},
        ],
    }
    handoff = await repair_check_sources(
        SimpleNamespace(configuration=SimpleNamespace(context={})),
        {"snapshot": {"digest": "fixed"}, "reports": {"acceptance": {"report": report}}},
    )
    assert '"failure_recovery":["probe"]' in handoff
    assert "input_types" not in handoff
    assert "private" not in handoff and "outside" not in handoff
    assert '"process_id":"suite"' in handoff
    assert report["status"] == "blocked"
