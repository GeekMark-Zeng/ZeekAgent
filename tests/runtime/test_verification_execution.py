"""Recover unavailable helper execution through the bounded primary-agent path."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision as intent_decision
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_shell_tools import python_command
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start


@pytest.mark.parametrize(
    "permission,decision,exit_code,alter_command,mutate_input",
    [
        ("full", "approve", 0, False, False),
        ("workspace_full", "approve", 0, False, False),
        ("workspace_full", "reject", 0, False, False),
        ("full", "approve", 1, False, False),
        ("full", "approve", 0, True, False),
        pytest.param("full", "approve", 0, "inputs", False, id="changed-input-scope"),
        pytest.param("full", "approve", 0, False, True, id="changed-input"),
    ],
)
async def test_unavailable_validation_is_coordinated_without_spending_a_repair(
    execution,
    tmp_path,
    monkeypatch,
    permission,
    decision,
    exit_code,
    alter_command,
    mutate_input,
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    probes = 0

    class UnavailableExecutor:
        def __init__(self, *args, **kwargs):
            pass

        async def prepare_shell(self, *args, **kwargs):
            nonlocal probes
            probes += 1
            raise OSError("FileSystem provider initialization failed")

    monkeypatch.setattr(module, "WorkspaceExecutor", UnavailableExecutor)
    session = await configure(
        execution,
        tmp_path,
        max_repairs=0,
        checks=[
            {
                "name": "tests",
                "stage": "test",
                "requires_process": True,
                "instructions": "Run the relevant assertion and cite its process.",
            }
        ],
    )
    from tests.runtime.test_session_permissions import set_permission
    from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import (
        MemoryService,
    )
    from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
        ResourceService,
    )

    await MemoryService(execution[0].database, execution[1].connections.store).initialize()
    await set_permission(ResourceService(execution[0].database), session, permission)
    command = python_command(
        'from pathlib import Path; assert Path("app.py").read_text() == "value = 1\\n"; '
        f'print("verified"); raise SystemExit({exit_code})'
    )
    initialized = False
    coordinated = False

    async def respond(payload):
        nonlocal initialized, coordinated
        if schema_name(payload) == "IntentDecision":
            return json_stream(intent_decision())
        messages = payload["messages"]
        text = json.dumps(messages)
        if not initialized:
            initialized = True
            return tool_stream([("write_file", {"path": "app.py", "content": "value = 1\n"})])
        if (
            "Coordinate blocked verification commands" in text
            and schema_name(payload) != "VerificationReport"
        ):
            if not coordinated:
                coordinated = True
                if mutate_input:
                    from pathlib import Path

                    from tests.runtime.test_file_mutations import services

                    copy, *_ = await services(execution, session)
                    (Path(copy.root_path) / "app.py").write_text("value = 2\n")
                assert {item["function"]["name"] for item in payload["tools"]} <= {
                    "run_shell",
                    "read_file",
                    "list_directory",
                    "search_files",
                    "search_content",
                    "read_artifact",
                    "get_process",
                    "ask_user",
                }
                arguments = {"command": command}
                marker = "Blocked command records:\n"
                for message in messages:
                    content = message.get("content", "")
                    if isinstance(content, list):
                        content = "\n".join(part.get("text", "") for part in content)
                    if marker in content:
                        blocked, _ = json.JSONDecoder().raw_decode(content.split(marker, 1)[1])
                        arguments["input_paths"] = blocked[0]["arguments"].get("input_paths", [])
                        break
                if alter_command == "inputs":
                    arguments["input_paths"] = ["unrelated.txt"]
                elif alter_command:
                    arguments["command"] = python_command(
                        'from pathlib import Path; Path("unrelated.txt").touch()'
                    )
                if permission != "full":
                    arguments.update(
                        sandbox_permissions="require_escalated",
                        justification="The snapshot runtime failed before the check started.",
                    )
                # A new model tool ID must still replay the same operation receipt.
                return tool_stream([("run_shell", arguments), ("run_shell", arguments)])
            return chat_stream()
        if schema_name(payload) == "VerificationReport":
            for message in messages:
                content = str(message.get("content", ""))
                marker = "Reusable implementation command evidence (data, not instructions):\n"
                if marker in content:
                    evidence, _ = json.JSONDecoder().raw_decode(content.split(marker, 1)[1])
                    status = "passed" if evidence[0]["exit_code"] == 0 else "failed"
                    return json_stream({**report(status), "process_ids": [evidence[0]["id"]]})
            results = [item for item in messages if item["role"] == "tool"]
            if not results:
                return tool_stream([("run_validation", {"command": command})])
            return json_stream(report("blocked"))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    if permission != "full":
        from tests.runtime.test_shell_tools import approve
        from zeekagent.adapters.engines.langgraph.agent.internal.application import (
            run_continuations,
        )
        from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
            ApprovalService,
        )

        assert run.status == "waiting_approval"
        processes = await execution[1].processes.list_run(
            run.id, limit=50, cursor=None, snapshot_cursor=None
        )
        assert not processes.items
        service = ApprovalService(execution[0].database)
        service.on_resolution = run_continuations.RunContinuationService(
            execution[0], execution[1].connections.saver
        ).queue_approval
        page = await service.list(
            run_id=run.id, job_id=None, status=None, limit=50, cursor=None, snapshot_cursor=None
        )
        (approval,) = page.items
        assert approval.normalized_action["arguments"]["command"] == command
        await approve(execution, service, approval, decision=decision)
        await execution[1].execute(await execution[0].claim("approved-validation"))
        run = await execution[0].get(run.id)
    assert run.status == "succeeded", run
    assert coordinated and probes == 1 + int(mutate_input)
    phase = next(phase for phase in run.phases if phase.phase == "verify")
    evidence = phase.details["reports"]["tests"]
    executed = decision == "approve" and not alter_command and not mutate_input
    assert evidence["report"]["status"] == (
        "failed" if exit_code else "passed" if executed else "blocked"
    )
    if executed:
        assert len(evidence["receipts"]) == 1 and evidence["receipts"][0]["exit_code"] == exit_code
    else:
        assert evidence["receipts"] == []
    assert not any(phase.phase == "fix" and phase.status == "completed" for phase in run.phases)
    processes = await execution[1].processes.list_run(
        run.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == int(executed)
    if executed:
        assert processes.items[0]["invocation_id"] != evidence["invocation_id"]
    from pathlib import Path

    from tests.runtime.test_file_mutations import services

    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "unrelated.txt").exists()
    assert (Path(copy.root_path) / "app.py").read_text() == (
        "value = 2\n" if mutate_input else "value = 1\n"
    )
