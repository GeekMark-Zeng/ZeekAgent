"""Testing specialists cannot mutate source even after reading its current digest."""

import json
import tempfile
from pathlib import Path

import pytest

from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session


@pytest.mark.parametrize("tool", ["edit_file", "delete_file"])
async def test_tester_cannot_mutate_source_even_with_current_digest(
    execution, tmp_path, tool, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    runs, driver, _, requests, *_ = execution
    # The repository's ignored test directory must not hide this fixture from fixed snapshots.
    monkeypatch.setattr(
        driver.settings,
        "working_copies",
        driver.settings.working_copies.model_copy(update={"include": ["file.txt"]}),
    )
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
                    "expected_digest": digest,
                }
                if tool == "edit_file":
                    arguments["edits"] = [{"old_text": "copy", "new_text": "checked"}]
                return tool_stream([(tool, arguments)])
        elif not results:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Update the assigned test fixture using native file tools.",
                            "title": "tester",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("tester-native-file"))
    assert (await runs.get(run.id)).status == "succeeded", requests
    assert tool not in {item["function"]["name"] for item in child_requests[0]["tools"]}
    copy, *_ = await services(execution, session)
    target = Path(copy.root_path) / "file.txt"
    assert target.read_text() == "copy content"
    error = child_requests[-1]["messages"][-1]["content"]
    denied = json.loads(error)
    assert denied["tool"] == tool
    assert denied["error"] == "tool_unavailable"
    assert denied["executed"] is False
