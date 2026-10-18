"""Formal reviewers receive repair evidence without inheriting tester obligations."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests.integrations.test_models import chat_stream
from tests.runtime.test_agent_task_coordinator import repository as repository
from tests.runtime.test_agent_task_coordinator import verification_contract
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.verification import VerificationReport
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.blobs import content_digest
from zeekagent.runtime.task_executor import TaskExecutor


async def test_formal_reviewer_receives_real_repair_delta_and_static_evidence_obligations(
    execution, tmp_path
):
    session = await configure(execution, tmp_path, mode="ultrabuild", max_repairs=1)
    reviews = 0
    repaired = False
    main_calls = 0

    async def respond(payload):
        nonlocal reviews, repaired, main_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            # The service supplied exact source patches; no duplicate read is necessary.
            reviews += 1
            value = report("failed" if reviews == 1 else "passed", dependencies=["guide.md"])
            value["findings"] = ["The guard permits invalid state."] if reviews == 1 else []
            return json_stream(value)
        main_calls += 1
        if main_calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "old guard\n"})])
        if reviews == 1 and not repaired:
            repaired = True
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guide.md",
                            "content": "new guard\n",
                            "expected_digest": content_digest(b"old guard\n"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == 2
    first, second = sorted(tasks, key=lambda task: "new guard" in task.contract.context)
    context = json.loads(second.contract.context)
    assert context["review_mode"] == "follow_up"
    assert context["previous_report"]["findings"] == ["The guard permits invalid state."]
    assert context["previous_report_is_current_pass"] is False
    assert context["delta"]["files"][0]["patch"].endswith("-old guard\n+new guard\n")
    assert context["before"]["snapshot_id"] == first.baseline_snapshot_id
    assert context["after"]["snapshot_id"] == second.baseline_snapshot_id
    assert "does not require running commands" in second.contract.task
    assert "process_ids=[]" in second.contract.task
    assert "handoff" in second.contract.task
    assert all(task.managed_by == "verification" for task in tasks)


async def test_existing_formal_check_keeps_its_admitted_contract_after_upgrade(
    repository, monkeypatch
):
    contract = verification_contract("review")
    saved = await repository.create(
        "verify:existing",
        contract,
        "run-1",
        1,
        baseline_snapshot_id="old-snapshot",
        managed_by="verification",
    )

    async def start(call, arguments, *, baseline_snapshot_id, managed_by, command_check=None):
        assert arguments == saved.contract.model_dump(mode="json")
        assert baseline_snapshot_id == saved.baseline_snapshot_id
        assert managed_by == "verification"
        return {"task_id": saved.id}

    delegation = SimpleNamespace(
        tasks=SimpleNamespace(
            repository=repository,
            start=start,
            wait_result=AsyncMock(
                return_value={"task_id": saved.id, "structured_result": report()}
            ),
        ),
        parent=SimpleNamespace(run=SimpleNamespace(id="run-1", generation=1)),
        response_schema=VerificationReport,
    )
    result = await TaskExecutor.execute_report(
        delegation,
        FileMutationCall("verify:existing"),
        {"title": "New instructions", "task": "New instructions", "context": "New delta"},
    )
    assert result["task_id"] == saved.id
    assert await repository.get(saved.id) == saved
