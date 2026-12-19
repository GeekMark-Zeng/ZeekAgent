"""Reuse only owned, unchanged command evidence while retaining verifier judgment."""

import json
from pathlib import Path

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_shell_tools import approve, python_command
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.domain.agents import AgentCreate


async def test_static_verifier_receives_existing_valid_receipts_without_requiring_new_execution(
    execution, tmp_path
):
    await test_verifier_can_cite_parent_test_only_while_its_workspace_snapshot_is_current(
        execution, tmp_path, "never", "aggregate", requires_process=False
    )


@pytest.mark.parametrize("change_at", ["never", "before_check", "during_check"])
@pytest.mark.parametrize("citation", ["aggregate", "item", "unknown_item"])
async def test_verifier_can_cite_parent_test_only_while_its_workspace_snapshot_is_current(
    execution, tmp_path, change_at, citation, requires_process=True
):
    runs, driver, _, requests, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "requires_process": requires_process,
                "instructions": "Verify the current app.py assertion and cite its process.",
            }
        ],
    )
    await MemoryService(runs.database, driver.connections.store).initialize()
    for name, role in [("zeekagent", "main")]:
        await AgentService(runs.database, driver.settings).create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": name,
                        "type": role,
                        "extends": "builtin",
                        "permission": "full",
                    },
                }
            ),
            "native-" + name,
        )
    command = python_command(
        'from pathlib import Path; assert Path("app.py").read_text() == "value = 1\\n"; '
        'print("verified")'
    )
    parent_process_id = None
    implementation_calls = 0
    offered = False

    async def respond(payload):
        nonlocal implementation_calls, parent_process_id, offered
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "ReceiptCitationPatch":
            return json_stream(
                {
                    "replacements": [
                        {"unavailable_id": "process-missing", "process_ids": ["process-missing"]}
                    ]
                }
            )
        if schema_name(payload) == "VerificationReport":
            offered = offered or "Reusable implementation command evidence" in json.dumps(
                payload["messages"]
            )
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "app.py"})])
            if change_at == "during_check":
                copy, *_ = await services(execution, session)
                (Path(copy.root_path) / "app.py").write_text("value = 3\n")
            if citation == "aggregate":
                return json_stream({**report(), "process_ids": [parent_process_id]})
            return json_stream(
                {
                    **report(),
                    "acceptance_items": [
                        {
                            "requirement": "The current entry assertion passes.",
                            "status": "passed",
                            "evidence": "The referenced managed process ran the assertion.",
                            "dependency_paths": ["app.py"],
                            "process_ids": [
                                "process-missing"
                                if citation == "unknown_item"
                                else parent_process_id
                            ],
                        }
                    ],
                }
            )
        if "Produce the final response" in str(payload["messages"][0]):
            return chat_stream()
        implementation_calls += 1
        if implementation_calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if implementation_calls == 2:
            return tool_stream(
                [
                    (
                        "run_shell",
                        {
                            "command": command,
                            "sandbox_permissions": "require_escalated",
                            "justification": "Use the test interpreter outside this workspace.",
                        },
                    )
                ]
            )
        result = next(
            json.loads(message["content"])
            for message in reversed(payload["messages"])
            if message["role"] == "tool"
        )
        parent_process_id = result["process_id"]
        if change_at == "before_check":
            copy, *_ = await services(execution, session)
            (Path(copy.root_path) / "app.py").write_text("value = 2\n")
        return chat_stream()

    transport(execution, respond)
    current = await start(execution, session)
    if current.status == "waiting_approval":
        approvals = ApprovalService(runs.database)
        approvals.on_resolution = RunContinuationService(
            runs, driver.connections.saver
        ).queue_approval
        pending = await approvals.list(
            run_id=current.id,
            job_id=None,
            status="pending",
            limit=50,
            cursor=None,
            snapshot_cursor=None,
        )
        await approve(execution, approvals, pending.items[0])
        await driver.execute(await runs.claim("approved-parent-test"))
    final = await runs.get(current.id)
    assert final.status == "succeeded", (
        final,
        requests,
    )
    assert offered is (change_at != "before_check")
    evidence = next(phase for phase in final.phases if phase.phase == "verify").details["reports"][
        "tests"
    ]
    assert evidence["report"]["status"] == (
        "passed" if change_at == "never" and citation != "unknown_item" else "blocked"
    )
    if citation == "unknown_item":
        assert evidence["receipts"] == []
        assert "unavailable or unowned" in evidence["report"]["summary"]
    processes = await driver.processes.list_run(
        final.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1
    if change_at == "never" and citation != "unknown_item":
        assert evidence["receipts"][0]["process_id"] == parent_process_id
        assert evidence["receipts"][0]["execution_origin"] == "reused"
        assert processes.items[0]["invocation_id"] != evidence["invocation_id"]
