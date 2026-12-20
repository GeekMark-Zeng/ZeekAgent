"""Formal reviewers receive repair evidence without inheriting tester obligations."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_agent_task_coordinator import repository as repository
from tests.runtime.test_agent_task_coordinator import verification_contract
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, document_decision, json_stream
from tests.runtime.test_verification_graph import document_report, report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.verification import VerificationReport
from zeekagent.verification.outcome_coverage import outcome_requirements


async def test_unfinished_static_entry_is_returned_to_its_owner_before_review(execution, tmp_path):
    session = await configure(execution, tmp_path)
    main_calls = 0
    reviews = []

    async def respond(payload):
        nonlocal main_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            reviews.append((tmp_path / "project" / "styles.css").is_file())
            return json_stream(report("blocked", dependencies=["index.html"]))
        main_calls += 1
        if main_calls == 1:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "index.html",
                            "content": '<link rel="stylesheet" href="styles.css"><h1>Play</h1>',
                        },
                    )
                ]
            )
        if "styles.css" in str(payload) and "not present in the fixed snapshot" in str(payload):
            if not (tmp_path / "project" / "styles.css").is_file():
                return tool_stream(
                    [("write_file", {"path": "styles.css", "content": "h1 { color: navy; }"})]
                )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.reason
    assert reviews == [True]


@pytest.mark.parametrize("large_history", [False, True], ids=["compact", "large"])
async def test_formal_reviewer_receives_real_repair_delta_and_static_evidence_obligations(
    execution, tmp_path, large_history
):
    session = await configure(execution, tmp_path, max_repairs=1)
    reviews = 0
    repaired = False
    main_calls = 0
    followup_read = False
    historical_summary = "Historical evidence. " * 1400 + "The guard permits invalid state."

    async def respond(payload):
        nonlocal reviews, repaired, main_calls, followup_read
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            if large_history and repaired and not followup_read:
                followup_read = True
                return tool_stream([("read_file", {"path": "guide.md"})])
            # The service supplied exact source patches; no duplicate read is necessary.
            reviews += 1
            value = document_report(
                "failed" if reviews == 1 else "passed", dependencies=["guide.md"]
            )
            value["findings"] = ["The guard permits invalid state."] if reviews == 1 else []
            if large_history and reviews == 1:
                value["summary"] = historical_summary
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
    first, second = sorted(
        tasks, key=lambda task: task.result["structured_result"]["status"] != "failed"
    )
    context = json.loads(second.contract.context)
    assert first.contract.acceptance_criteria == [
        "Complete the change.",
        *(item.id + "\n" + item.requirement for item in outcome_requirements(document_decision())),
    ]
    assert second.contract.acceptance_criteria == first.contract.acceptance_criteria
    if large_history:
        assert len(second.contract.task) <= 32768
        assert historical_summary not in second.contract.task
        assert context["previous_report_available"] is True
        from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService

        _, data = await ArtifactService(execution[0].database, execution[1].settings).content(
            context["details_artifact_id"]
        )
        context = json.loads(data)
        assert context["previous_report"]["summary"] == historical_summary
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


@pytest.mark.parametrize("initial_tree", ["empty", "occupied", "absent"])
async def test_repair_review_knows_which_assigned_tree_started_empty(
    execution, tmp_path, initial_tree
):
    session = await configure(execution, tmp_path, max_repairs=1)
    project = tmp_path / "project"
    if initial_tree != "absent":
        (project / "delivery").mkdir()
    (project / "unassigned").mkdir()
    if initial_tree == "occupied":
        (project / "delivery" / "existing.md").write_text("pre-existing")
    path = "delivery/guide.md"
    revisions = iter(
        [
            {"path": path, "content": "draft\n"},
            {
                "path": path,
                "content": "corrected\n",
                "expected_digest": content_digest(b"draft\n"),
            },
        ]
    )
    reviews = 0
    submitted = set()

    async def respond(payload):
        nonlocal reviews
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            reviews += 1
            value = document_report("failed" if reviews == 1 else "passed", dependencies=[path])
            if reviews == 1:
                value["findings"] = ["Fix the draft."]
            return json_stream(value)
        if reviews in (0, 1) and reviews not in submitted:
            submitted.add(reviews)
            return tool_stream([("write_file", next(revisions))])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    contexts = {c["review_mode"]: c for c in (json.loads(t.contract.context) for t in tasks)}
    initial, followup = contexts["initial"], contexts["follow_up"]
    assert followup["before"] == initial["after"]
    for context in (initial, followup):
        assert "unassigned" not in json.dumps(context)
        if initial_tree == "occupied":
            assert "task_start" not in context
        elif initial_tree == "absent":
            observation = context["task_start"]
            assert observation["snapshot"] == initial["before"]
            assert observation["absent_from_capture"] == ["delivery"]
            assert "created_and_traced_files" not in observation["recorded_operations"]
            assert "empty_captured_subtrees" not in observation
            assert observation["recorded_operations"]["file_edits"] == (
                1 if context is initial else 2
            )
        else:
            assert context["task_start"]["snapshot"] == initial["before"]
            assert context["task_start"]["empty_captured_subtrees"] == ["delivery"]
            recorded = context["task_start"]["recorded_operations"]
            assert recorded["file_edits"] == (1 if context is initial else 2)
            assert recorded["snapshot_validations"] == 0
            assert recorded["created_and_traced_files"] == 1
            assert "directly" in recorded["scope"]
            assert "all reads" in recorded["scope"]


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


async def test_invalid_generated_assignment_returns_safe_cause_without_starting_worker(repository):
    started = []

    async def start(call, contract, **kwargs):
        started.append(contract)
        AgentTaskContract.model_validate(contract)
        return {"task_id": "unexpected"}

    executor = SimpleNamespace(
        tasks=SimpleNamespace(repository=repository, start=start, wait_result=AsyncMock()),
        parent=SimpleNamespace(run=SimpleNamespace(id="run-1", generation=1)),
        response_schema=VerificationReport,
    )
    private_payload = "NOT_DIAGNOSTIC_DATA" + "x" * 32768
    with pytest.raises(ServiceError) as failure:
        await TaskExecutor.execute_report(
            executor, FileMutationCall("verify:oversized"), {"task": private_payload}
        )
    assert failure.value.status_code == 422
    assert failure.value.details["reason"] == "verification_contract_invalid"
    assert "task" in failure.value.message
    assert "32768" in failure.value.message
    assert "NOT_DIAGNOSTIC_DATA" not in str(failure.value.details)
    assert started == []
    executor.tasks.wait_result.assert_not_awaited()
