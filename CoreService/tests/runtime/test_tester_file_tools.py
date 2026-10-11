"""Testing specialists use native file mutations with ordinary scope and digest checks."""

import json
from pathlib import Path

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.persistence.blobs import content_digest


@pytest.mark.parametrize("tool", ["edit_file", "delete_file"])
@pytest.mark.parametrize("boundary", ["allowed", "outside_assignment", "stale_digest"])
async def test_tester_native_mutation_obeys_assignment_and_current_digest(
    execution, tmp_path, tool, boundary
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    child_requests = []

    async def respond(payload):
        is_child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        results = [message for message in payload["messages"] if message["role"] == "tool"]
        if is_child:
            child_requests.append(payload)
            if not results:
                return tool_stream([("read_file", {"path": "file.txt"})])
            if len(results) == 1:
                digest = json.loads(results[0]["content"])["digest"]
                arguments = {
                    "path": "file.txt",
                    "expected_digest": content_digest(b"stale")
                    if boundary == "stale_digest"
                    else digest,
                }
                if tool == "edit_file":
                    arguments["edits"] = [{"old_text": "copy", "new_text": "checked"}]
                return tool_stream([(tool, arguments)])
        elif not results:
            return tool_stream(
                [
                    (
                        "delegate_task",
                        {
                            "agent": "tester",
                            "task": "Update the assigned test fixture using native file tools.",
                            "writable_paths": ["other.txt"]
                            if boundary == "outside_assignment"
                            else ["file.txt"],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("tester-native-file"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    assert tool in {item["function"]["name"] for item in child_requests[0]["tools"]}
    copy, *_ = await services(execution, session)
    target = Path(copy.root_path) / "file.txt"
    if boundary == "allowed":
        if tool == "edit_file":
            assert target.read_text() == "checked content"
        else:
            assert not target.exists()
        result = json.loads(child_requests[-1]["messages"][-1]["content"])
        assert result["before_snapshot_id"] and result["after_snapshot_id"]
    else:
        assert target.read_text() == "copy content"
        error = child_requests[-1]["messages"][-1]["content"]
        assert (
            "expected_digest" in error
            if boundary == "stale_digest"
            else "write scope" in error.lower()
        )
    assert (tmp_path / "project" / "file.txt").read_text() == "original changed"
