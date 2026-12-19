"""Accepted delegated reads supply exact inputs without creating a second audit by default."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.verification_inputs import observed_verification_files


@pytest.mark.parametrize("additional_review", [False, True])
async def test_readonly_delegation_only_runs_requested_additional_review_with_exact_inputs(
    execution, tmp_path, additional_review
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Check the startup claim."}]
        if additional_review
        else [],
        max_repairs=0,
    )
    configuration = json.loads(execution[4].read_text())
    configuration["settings"]["pipeline"]["intent"] = "always"
    execution[4].write_text(json.dumps(configuration))
    root = tmp_path / "project"
    (root / "target").mkdir()
    (root / "target/README.md").write_text("Start index.html.\n", encoding="utf-8")
    (root / "target/index.html").write_text("<title>Ready</title>\n", encoding="utf-8")
    (root / "target/private.txt").write_text("UNREAD_NEIGHBOR\n", encoding="utf-8")
    initial = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    parent_started = False
    unaccepted_checked = False
    reviewer_payloads = []

    async def respond(payload):
        nonlocal parent_started, unaccepted_checked
        schema = schema_name(payload)
        if schema == "IntentDecision":
            return json_stream(
                {
                    **decision("research"),
                    "needs_verification": additional_review,
                    "independent_verification": additional_review,
                }
            )
        if schema == "VerificationReport":
            reviewer_payloads.append(payload)
            if len(reviewer_payloads) == 1:
                return tool_stream(
                    [
                        ("read_file", {"path": "target/README.md"}),
                        ("read_file", {"path": "target/index.html"}),
                        ("read_file", {"path": "target/private.txt"}),
                    ]
                )
            return json_stream(report(dependencies=["target/README.md", "target/index.html"]))
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream(
                    [
                        ("read_file", {"path": "target/README.md"}),
                        ("read_file", {"path": "target/index.html"}),
                    ]
                )
            return chat_stream()
        if not parent_started:
            parent_started = True
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Startup analysis",
                            "purpose": "analysis",
                            "task": (
                                "Compare target/README.md with target/index.html without edits."
                            ),
                            "read_paths": [{"kind": "subtree", "path": "target"}],
                            "acceptance_criteria": ["Report the supported startup conclusion."],
                        },
                    )
                ]
            )
        response = await settle_tasks(execution, payload)
        entry = list(driver.task_scheduler.entries.values())[-1]
        tasks = await entry.coordinator.repository.list()
        child = tasks[0]
        if child.status == "succeeded":
            assert not await observed_verification_files(
                runs.database, session, child.run_id, child.generation
            )
            unaccepted_checked = True
        return response

    transport(execution, respond)
    runs, driver, *_ = execution
    try:
        run = await start(execution, session)
        await finish_background_run(runs, driver, run.id)
        tasks = await AgentTaskRepository(runs.database, run.development_id).list()
        assert len(tasks) == 1 + int(additional_review)
        assert tasks[0].status == "accepted"
        assert unaccepted_checked
        assert await observed_verification_files(
            runs.database, session, run.id, run.generation
        ) == {
            "target/README.md",
            "target/index.html",
        }
        assert not await observed_verification_files(
            runs.database, session, run.id, run.generation + 1
        )
        assert not await observed_verification_files(
            runs.database, "another-session", run.id, run.generation
        )
        assert not await observed_verification_files(
            runs.database, session, run.id, run.generation, scope_id="another-workflow-step"
        )
        if additional_review:
            assert {(target.kind, target.path) for target in tasks[1].contract.read_paths} == {
                ("file", "target/README.md"),
                ("file", "target/index.html"),
            }
            observed = json.dumps(reviewer_payloads)
            assert "Start index.html." in observed
            assert "<title>Ready</title>" in observed
            assert "UNREAD_NEIGHBOR" not in observed
            assert "outside this task's admitted read scope" in observed
        else:
            assert not reviewer_payloads
        assert (await runs.get(run.id)).status == "succeeded"
        assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == initial
    finally:
        if hasattr(driver, "task_scheduler"):
            await driver.task_scheduler.close()
