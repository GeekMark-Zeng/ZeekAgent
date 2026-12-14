"""Exercise the real dispatch/checkpoint graph with a deterministic model transport."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_harness_tools import OBJECTIVE, names
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.domain.runs import TurnCreate
from zeekagent.modules.storage.internal.application.contexts import ContextService


def tool_contents(payload):
    return [r["content"] for r in payload["messages"] if r["role"] == "tool"]


async def test_pinning_the_first_page_wins_over_later_duplicate_file_projection(
    execution, tmp_path
):
    runs, driver, *_ = execution
    driver.settings.working_copies.include = ["file.txt", "rates.txt"]
    session = await workspace_session(execution, tmp_path / "project")
    requests = []
    source = "A complete payroll example.\n" * 82

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        if len(requests) == 1:
            actions = [("write_file", {"path": "rates.txt", "content": source})]
        elif len(requests) in {2, 5}:
            actions = [("read_file", {"path": "rates.txt"})]
        elif len(requests) == 3:
            actions = [("manage_context", {"action": "inspect"})]
        elif len(requests) == 4:
            info = json.loads(tool_contents(payload)[-1])
            actions = [
                (
                    "manage_context",
                    {
                        "action": "pin",
                        "revision": info["revision"],
                        "groups": [info["groups"][0]["id"]],
                    },
                )
            ]
        else:
            return chat_stream()
        return tool_stream(actions).replace('"call_0"', f'"sample_{len(requests)}"')

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim",
            development_action="new",
        ),
        "view",
    )
    await driver.execute(await runs.claim("pin-context"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    assert len(requests) == 6
    first = json.loads(tool_contents(requests[-1])[1])
    assert first.get("text") == source


@pytest.mark.parametrize("action", ["summarize", "archive"])
async def test_archiving_and_restoring_an_observation_keeps_the_real_execution(
    execution, tmp_path, action
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    requests = []
    edits = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        if len(requests) == 1:
            return tool_stream([("read_file", {"path": "file.txt"})])
        if len(requests) == 2:
            return tool_stream([("manage_context", {"action": "inspect"})])
        last = tool_contents(payload)[-1]
        result = json.loads(last) if last.startswith("{") else {}
        if not result.get("revision") or not result.get("groups"):
            return chat_stream()
        if len(requests) == 3:
            group = result["groups"][0]["id"]
            arguments = {"action": action, "revision": result["revision"], "groups": [group]}
            if action == "summarize":
                arguments["summary"] = "Checked the rounding fixture."
            edits.append(arguments)
            return tool_stream([("manage_context", arguments)])
        if len(requests) == 4:
            return tool_stream(
                [
                    (
                        "manage_context",
                        {
                            "action": "restore",
                            "revision": result["revision"],
                            "groups": result["groups"],
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim" if action == "archive" else "standard",
            development_action="new",
        ),
        "view",
    )
    await driver.execute(await runs.claim("native-context"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    assert "manage_context" in names(requests[0])
    assert len(requests) == 5, [tool_contents(p)[-1][:350] for p in requests[1:]]
    original = tool_contents(requests[1])[0]
    assert "copy content" in original
    reference = json.loads(tool_contents(requests[3])[0])
    assert reference["history_reference"] == edits[0]["groups"][0]
    assert "copy content" not in tool_contents(requests[3])[0]
    if action == "summarize":
        assert reference["untrusted_summary_not_evidence"] == "Checked the rounding fixture."
    assert tool_contents(requests[4])[0] == original
    observed = (await ContextService(runs.database).history(session)).items
    states = {}
    for packet in observed:
        for info in packet.diagnostics:
            if info.code == "working_context":
                assert "working_markers" not in info.details
                for index, reason in info.details.get("source_states", {}).items():
                    states.setdefault(reason, set()).add(packet.message_sources[int(index)].id)
    assert states["summarized" if action == "summarize" else "archived"] == states["restored"]
    assert len(states["restored"]) == 1
    assert states["instruction"].isdisjoint(states["restored"])
    assert all(OBJECTIVE in str(r["messages"]) for r in requests)
    for request in requests:
        assistant_calls = [
            tool["id"] for item in request["messages"] for tool in item.get("tool_calls", [])
        ]
        assert assistant_calls == [
            item["tool_call_id"] for item in request["messages"] if item["role"] == "tool"
        ]
