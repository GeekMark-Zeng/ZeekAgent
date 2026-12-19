"""Steering keeps the run's original change scope without carrying prior verification results."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import SteeringBoundary
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, save_scope
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunInputCreate


@pytest.mark.parametrize("pending", [True, False], ids=["pending-guidance", "outdated-contract"])
async def test_verification_barrier_routes_pending_guidance_but_rejects_outdated_contracts(
    pipeline, pending
):
    parent = pipeline.parent
    task = await pipeline.repository.create(
        "retained-review",
        AgentTaskContract(
            title="Retained source review",
            purpose="analysis",
            task="Inspect the supplied source and return supported observations.",
            acceptance_criteria=["Return the evidence and limits."],
        ),
        parent.run.id,
        parent.run.generation,
    )
    task = await pipeline.repository.change(
        task.id, task.revision, status="accepted", result={"summary": "Retained evidence."}
    )
    current = await pipeline.driver.runs.get(parent.run.id)
    await RunInputService(parent.journal.database).submit(
        current.id,
        RunInputCreate(
            kind="steer",
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "Summarize existing evidence."}]},
        ),
        current.version,
        "guidance-at-verification-boundary",
    )
    if not pending:
        async with parent.journal.database.transaction() as transaction:
            scope = await read_scope(transaction.connection, task.development_id)
            assert scope is not None
            await save_scope(
                transaction.connection,
                scope.model_copy(
                    update={
                        "processed": scope.sequence,
                        "steering_tasks": {task.id: task.guidance_revision + 1},
                    }
                ),
            )
    tools = AgentTaskTools(
        SimpleNamespace(
            parent=parent,
            configuration=parent.configuration,
            driver=pipeline.driver,
            capacity=asyncio.Semaphore(0),
            event=AsyncMock(),
        )
    )
    try:
        with pytest.raises(SteeringBoundary if pending else ServiceError) as failure:
            await tools.barrier(include_verification=False)
        if not pending:
            assert not isinstance(failure.value, SteeringBoundary)
            assert failure.value.details["reason"] == "steering_assignment_outdated"
        assert await pipeline.repository.get(task.id) == task
        assert (parent.files.root / "a.py").read_bytes() == b"a = 0\n"
    finally:
        await tools.coordinator.close(cancelled=True)


@pytest.mark.parametrize("revert", [False, True], ids=["retained-change", "reverted-change"])
async def test_verification_after_steering_compares_against_the_original_run_tree(
    execution, tmp_path, revert
):
    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the changed files."}],
    )
    copy, *_ = await services(execution, session)
    target = Path(copy.root_path) / "app.py"
    target.write_bytes(b"original\n")
    accepted = await accept(runs, session)
    main_calls = 0
    review_prompts = []

    async def respond(payload):
        nonlocal main_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(with_steering(payload, decision("question")))
        if schema_name(payload) == "VerificationReport":
            review_prompts.append(json.dumps(payload["messages"]))
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "app.py"})])
            return json_stream(report(dependencies=["app.py"]))
        main_calls += 1
        if main_calls == 1:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "app.py",
                            "content": "changed\n",
                            "expected_digest": content_digest(b"original\n"),
                        },
                    )
                ]
            )
        if main_calls == 2:
            current = await runs.get(accepted.id)
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={"content_blocks": [{"type": "text", "text": "Finish this task."}]},
                ),
                current.version,
                "finish-task",
            )
        if main_calls == 3 and revert:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "app.py",
                            "content": "original\n",
                            "expected_digest": content_digest(b"changed\n"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await driver.execute(await runs.claim("steered-verification"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final
    # Scoped task steering preserves the execution generation and existing ownership leases.
    assert final.generation == accepted.generation
    assert target.read_bytes() == (b"original\n" if revert else b"changed\n")
    phase = next(
        phase
        for phase in final.phases
        if phase.phase == "verify" and phase.generation == final.generation
    )
    if revert:
        assert phase.status == "skipped"
        assert not review_prompts
    else:
        assert phase.status == "completed"
        assert phase.details["original_paths"] == ["app.py"]
        assert any('Changed paths: [\\"app.py\\"]' in prompt for prompt in review_prompts)
        assert any("admitted_run_objective" in prompt for prompt in review_prompts)

    review_prompts.clear()
    next_run = await accept(runs, session, "fresh-run")
    await driver.execute(await runs.claim("fresh-verification"))
    finished = await runs.get(next_run.id)
    assert finished.status == "succeeded", finished
    assert next(phase for phase in finished.phases if phase.phase == "verify").status == "skipped"
    assert not review_prompts
