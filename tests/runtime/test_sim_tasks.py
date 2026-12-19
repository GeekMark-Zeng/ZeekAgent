"""Exercise Sim task bindings through the native child graphs and receipt gates."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import document_decision, json_stream
from tests.runtime.test_verification_graph import document_report
from tests.runtime.test_verification_pipeline import configure, schema_name
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.resources.prompts.coding_prompts import task_prompt


async def run_task(execution, session, text, respond):
    runs, driver, *_ = execution
    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": text}]},
            harness_mode="sim",
            development_action="new",
        ),
        "sim-assignment",
    )
    run_id = accepted.body["run_id"]
    await driver.execute(await runs.claim("coordinator"))
    await finish_background_run(runs, driver, run_id)
    run = await runs.get(run_id)
    assert run.status == "succeeded", run.reason
    (task,) = await AgentTaskRepository(runs.database, run.development_id).list()
    return run, task, TaskExecutionBinding.model_validate(task.execution_binding)


async def test_guessed_dispatch_does_not_start_a_worker_or_reserve_a_file(execution, tmp_path):
    from tests.runtime.test_harness_tools import execute, replies

    session = await workspace_session(execution, tmp_path / "project")
    contract = {
        "title": "Net balance",
        "task": "Set net to nine in net.py.",
        "purpose": "implementation",
        "acceptance_criteria": ["Create net.py"],
        "writable_paths": ["net.py"],
    }
    calls = await execute(
        execution,
        session,
        mode="sim",
        request="Set net to nine in net.py.",
        actions=[
            [("start_agent_task", contract)],
            [("write", {"path": "net.py", "content": "net = 9\n"})],
        ],
    )
    assert replies(calls[1])[0]["executed"] is False
    assert (tmp_path / "project/net.py").read_text() == "net = 9\n"


@pytest.mark.parametrize("compact", [True, False])
async def test_sim_short_review_still_requires_an_independent_snapshot_read(
    execution, tmp_path, compact
):
    if not compact:
        execution[1].settings.harness_disabled = ("compact_prompts",)
    session = await configure(execution, tmp_path)
    reviewers = []
    written = False

    async def respond(payload):
        nonlocal written
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            reviewers.append(payload)
            if len(reviewers) == 1:
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(document_report(dependencies=["guide.md"]))
        if not written:
            written = True
            return tool_stream(
                [
                    (
                        "write" if compact else "write_file",
                        {"path": "guide.md", "content": "New guide."},
                    )
                ]
            )
        return chat_stream()

    run, task, binding = await run_task(execution, session, "Update and review guide.md.", respond)
    assert binding.permission == "workspace_readonly"
    assert not {"write_file", "edit_file", "run_shell"} & set(binding.tools)
    assert len(reviewers) == 2 and any(
        message["role"] == "tool" and "New guide." in json.dumps(message["content"])
        for message in reviewers[-1]["messages"]
    )
    review = next(p for p in run.phases if p.phase == "verify").details["reports"]["review"]
    assert review["invocation_id"] == task.invocation_id and review["report"]["status"] == "passed"
    if compact:
        assert len(binding.system_prompt) < len(task_prompt(verification=True)) // 4
    else:
        assert binding.system_prompt == task_prompt(verification=True)


async def test_sim_review_of_one_guide_can_still_discover_a_deferred_browser(execution, tmp_path):
    session = await configure(execution, tmp_path)
    reviewers = []
    written = False

    async def respond(payload):
        nonlocal written
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            reviewers.append({t["function"]["name"] for t in payload.get("tools", [])})
            if len(reviewers) == 1:
                return tool_stream([("search_tools", {"query": "run_browser", "load": True})])
            if len(reviewers) == 2:
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(document_report(dependencies=["guide.md"]))
        if not written:
            written = True
            return tool_stream([("write", {"path": "guide.md", "content": "New guide."})])
        return chat_stream()

    _, _, binding = await run_task(execution, session, "Update and review guide.md.", respond)
    assert "run_browser" in binding.tools and "run_browser" not in reviewers[0]
    assert "run_browser" in reviewers[1] and "write_file" not in reviewers[1]
