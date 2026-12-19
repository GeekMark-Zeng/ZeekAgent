"""Close audited old probes without suppressing new failures or nonlocal effects."""

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_primary_review_reuse import root_receipt
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.primary_probe_resolution import (
    corrected_selector,
    resolve_primary_probes,
)
from zeekagent.adapters.engines.langgraph.verification.primary_review_history import (
    primary_review_history,
)
from zeekagent.adapters.engines.langgraph.verification.primary_verification import primary_evidence
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes


async def failed_probe(execution, tmp_path, monkeypatch, defect=None):
    parent, snapshot, own, repository, task, report = await reviewed_task(
        execution, tmp_path, monkeypatch
    )
    failed = await root_receipt(parent, snapshot, own)
    review_started = datetime.now(UTC)
    async with parent.journal.database.transaction() as transaction:
        review = deepcopy(
            await transaction.connection.scalar(
                select(invocations.c.snapshot_json).where(invocations.c.id == task.invocation_id)
            )
        )
        review["created_at"] = review_started.isoformat()
        await transaction.connection.execute(
            update(invocations)
            .where(invocations.c.id == task.invocation_id)
            .values(created_at=review_started.isoformat(), snapshot_json=review)
        )
        value = deepcopy(
            await transaction.connection.scalar(
                select(processes.c.snapshot_json).where(processes.c.id == failed)
            )
        )
        operation = deepcopy(
            await transaction.connection.scalar(
                select(operations.c.snapshot_json).where(operations.c.id == value["operation_id"])
            )
        )
        value.update(exit_code=1, termination_reason="error")
        operation["result"].update(exit_code=1, termination_reason="error")
        operation["normalized_action"]["closed_input_paths"] = ["file.txt"]
        if defect == "newer":
            value["finished_at"] = (review_started + timedelta(seconds=1)).isoformat()
        elif defect == "scope":
            operation["normalized_action"]["closed_input_paths"] = ["unrelated.txt"]
        elif defect == "unknown":
            operation["status"] = "unknown"
        elif defect == "foreign":
            operation["invocation_id"] = "another-invocation"
        await transaction.connection.execute(
            update(processes).where(processes.c.id == failed).values(snapshot_json=value)
        )
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation["id"])
            .values(snapshot_json=operation, status=operation["status"])
        )
    if defect == "unaccepted":
        await repository.change(task.id, task.revision, status="succeeded")
    owner = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "invocation_id": parent.observer.invocation_id,
        "tool": "run_validation",
    }
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "probe",
                    "name": "run_validation",
                    "args": {"command": "old failing probe"},
                }
            ],
        ),
        ToolMessage(
            content=json.dumps(
                {"process_id": failed, "exit_code": 1, "termination_reason": "error"}
            ),
            name="run_validation",
            tool_call_id="probe",
            status="error",
            additional_kwargs={"zeek_tool_observation": owner},
        ),
    ]
    return parent, snapshot, own, failed, task, report, messages


@pytest.mark.parametrize("nonlocal_effect", [False, True])
async def test_current_primary_evidence_can_close_a_previously_independently_reviewed_probe(
    execution, tmp_path, monkeypatch, nonlocal_effect
):
    parent, snapshot, own, failed, task, report, messages = await failed_probe(
        execution, tmp_path, monkeypatch
    )
    history = await primary_review_history(parent, snapshot)
    assert history
    envelope = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "config_digest": parent.run.config_digest,
        "invocation_id": parent.observer.invocation_id,
        "acceptance_revision": await acceptance_revision(parent),
        "snapshot": snapshot,
        "submission": {
            "executor": "main",
            "change_scope": "documentation",
            "reason": "The current scoped receipt supports the independently reviewed result.",
            "report": {
                **report.model_dump(mode="json"),
                "acceptance_items": [
                    {
                        "requirement": "The current file matches its independently "
                        "inspected content.",
                        "status": "passed",
                        "evidence": "Read the immutable file and its command receipt.",
                        "dependency_paths": ["file.txt"],
                        "process_ids": [own],
                    }
                ],
            },
        },
    }
    if nonlocal_effect:
        owner = {**messages[-1].additional_kwargs["zeek_tool_observation"], "tool": "run_shell"}
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "external",
                            "name": "run_shell",
                            "args": {"write_paths": ["file.txt"]},
                        }
                    ],
                ),
                ToolMessage(
                    content="Completed",
                    name="run_shell",
                    tool_call_id="external",
                    additional_kwargs={"zeek_tool_observation": owner},
                ),
            ]
        )
    _, before, after = await PipelineSnapshots(parent).difference(snapshot, snapshot)
    intent = decision("question")
    intent.pop("task_constraint", None)
    admission = await primary_evidence(
        parent,
        {"messages": messages, "intent": intent},
        snapshot,
        [],
        (before, after),
        reviewed_snapshot=snapshot,
        prior_reports=history,
        submission_envelope=envelope,
    )
    evidence, reasons = admission.evidence, admission.reasons
    if nonlocal_effect:
        assert evidence is None
        assert "nonlocal_execution_effects" in reasons
        return
    assert reasons == []
    assert evidence["report"]["status"] == "passed"
    assert evidence["resolved_validation_probes"][failed] == {
        "kind": "independently_reviewed_history",
        "invocation_id": task.invocation_id,
    }
    assert messages[-1].status == "error"


@pytest.mark.parametrize("defect", ["newer", "scope", "unknown", "foreign", "unaccepted"])
async def test_unreviewed_or_unowned_failures_cannot_be_retired(
    execution, tmp_path, monkeypatch, defect
):
    parent, snapshot, _, _, _, _, messages = await failed_probe(
        execution, tmp_path, monkeypatch, defect
    )
    assert await resolve_primary_probes(parent, messages, snapshot, {"file.txt"}) == {}


@pytest.mark.parametrize(
    "change", ["selector", "value", "assertion", "remove", "tool", "entry", "failed_assertion"]
)
def test_corrected_selector_keeps_the_entire_original_behavior_check(change):
    original = {
        "entry_path": "index.html",
        "calls": [
            {
                "tool": "browser_fill_form",
                "arguments": {"fields": [{"target": ".wrong", "value": "2"}]},
            },
            {"tool": "browser_verify_expression", "arguments": {"expression": "stock === 2"}},
        ],
    }
    corrected = deepcopy(original)
    corrected["calls"][0]["arguments"]["fields"][0]["target"] = ".quantity"
    index = 0
    if change == "value":
        corrected["calls"][0]["arguments"]["fields"][0]["value"] = "0"
    elif change == "assertion":
        corrected["calls"][1]["arguments"]["expression"] = "true"
    elif change == "remove":
        corrected["calls"].pop()
    elif change == "tool":
        corrected["calls"][0]["tool"] = "browser_run_code"
    elif change == "entry":
        corrected["entry_path"] = "other.html"
    elif change == "failed_assertion":
        index = 1
    assert corrected_selector(original, corrected, index) is (change == "selector")
