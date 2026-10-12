"""Service-managed async verifiers retain schema failures and inspect the final tree."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.application.resources import ResourceService
from zeekagent.domain.resources import SessionPatch
from zeekagent.persistence.agent_task_repository import AgentTaskRepository


@pytest.mark.parametrize("malformed", [False, True])
async def test_ultrabuild_verifier_has_a_durable_identity_without_weakening_report_validation(
    execution, tmp_path, malformed
):
    session = await configure(execution, tmp_path)
    resources = ResourceService(execution[0].database)
    current = await resources.get_session(session)
    await resources.update_session(session, SessionPatch(mode="ultrabuild"), current.version)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["verification"]["max_repairs"] = 0
    execution[4].write_text(json.dumps(document))
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Current guide"})])
        if schema_name(payload) == "VerificationReport":
            if malformed:
                return chat_stream().replace("Hello", "A Markdown report instead of valid data")
            if not any(item["role"] == "tool" for item in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            assert "Current guide" in str(payload["messages"])
            return json_stream(report(dependencies=["guide.md"]))
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == ("waiting_input" if malformed else "succeeded")
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == 1
    assert tasks[0].managed_by == "verification"
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    observed = verify.details["reports"]["review"]
    assert observed["report"]["status"] == ("blocked" if malformed else "passed")
    assert observed["invocation_id"] == tasks[0].invocation_id
    assert len(
        [payload for payload in execution[3] if schema_name(payload) == "VerificationReport"]
    ) == (3 if malformed else 2)
