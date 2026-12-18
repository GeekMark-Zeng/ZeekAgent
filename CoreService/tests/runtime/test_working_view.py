"""Exercise the real dispatch/checkpoint graph with a deterministic model transport."""

import json
import re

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


async def test_repeated_large_source_can_be_released_below_capacity_without_an_inspection(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    source = "Confidential source line with a unique payroll rule.\n" * 165
    (tmp_path / "project/file.txt").write_text(source)
    hints = []
    requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        index = len(requests)
        tail = str(payload["messages"][-1]["content"])
        if "repeated groups" in tail:
            hints.append(index)
            assert "Confidential" not in tail
            group = re.search(r"(G[0-9a-f]+) sources", tail)
            revision = re.search(r"revision (W[0-9a-f]+)", tail)
            assert group and revision
            action = (
                "manage_context",
                {
                    "action": "archive",
                    "revision": revision[1],
                    "groups": [group[1]],
                },
            )
        elif index == 1:
            action = ("read", {"path": "file.txt"})
        elif index < 7:
            action = ("read", {"directory": ".", "limit": index})
        else:
            return chat_stream()
        return tool_stream([action]).replace('"call_0"', f'"action_{index}"')

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim",
            development_action="new",
        ),
        "repeated-input",
    )
    await driver.execute(await runs.claim("context-test"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded" and run.checkpoint_sync == "confirmed"
    assert len(requests) == 7 and hints == [5]
    assert "Confidential" in tool_contents(requests[4])[0]
    assert json.loads(tool_contents(requests[-1])[0])["kind"] == "archived"
    assert "repeated groups" not in str(requests[-1]["messages"])


async def test_sim_can_archive_a_large_result_immediately_then_restore_without_rereading(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    source = "Private payroll notes for an example.\n" * 180
    (tmp_path / "project/file.txt").write_text(source)
    requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        if len(requests) == 1:
            return tool_stream([("read", {"path": "file.txt"})])
        if len(requests) == 2:
            tail = payload["messages"][-1]
            if tail["role"] != "user":
                return chat_stream()
            directory = str(tail["content"])
            group = re.search(r"(G[0-9a-f]+) sources", directory)
            revision = re.search(r"revision (W[0-9a-f]+)", directory)
            assert group and revision and "payroll" not in directory
            args = {"action": "archive", "revision": revision[1], "groups": [group[1]]}
        elif len(requests) == 3:
            receipt = json.loads(tool_contents(payload)[-1])
            args = {
                "action": "restore",
                "revision": receipt["revision"],
                "groups": receipt["groups"],
            }
        else:
            return chat_stream()
        return tool_stream([("manage_context", args)]).replace(
            '"call_0"', f'"edit_{len(requests)}"'
        )

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim",
            development_action="new",
        ),
        "early-context",
    )
    await driver.execute(await runs.claim("early-context"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert len(requests) == 4
    original = tool_contents(requests[1])[0]
    assert "Private payroll" in original
    assert json.loads(tool_contents(requests[2])[0])["kind"] == "archived"
    assert tool_contents(requests[3])[0] == original
    assert "manage_context revision" not in str(requests[3]["messages"])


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
            actions = [("write", {"path": "rates.txt", "content": source})]
        elif len(requests) in {2, 5}:
            actions = [("read", {"path": "rates.txt"})]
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
            return tool_stream(
                [("read" if action == "archive" else "read_file", {"path": "file.txt"})]
            )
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
    assert ("manage_context" in names(requests[0])) == (action != "archive")
    assert "manage_context" in names(requests[1])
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


async def test_resource_directory_is_actionable_without_inspection_and_disappears_after_use(
    execution, tmp_path
):
    runs, driver, *_ = execution
    driver.settings.working_copies.include = ["file.txt", "notes.txt"]
    session = await workspace_session(execution, tmp_path / "project")
    requests = []
    source = "Long document describing the contract.\\n" * 95
    # Read a genuinely reclaimable source. A verbatim reread of a visible write is
    # already a short pointer and must not inflate the estimated cleanup opportunity.
    (tmp_path / "project/file.txt").write_text(source)

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        index = len(requests)
        if index == 1:
            action = ("write", {"path": "notes.txt", "content": "See file.txt."})
        elif index == 2:
            action = ("read", {"path": "file.txt"})
        elif index <= 8:
            action = ("read", {"directory": ".", "limit": index})
        elif index == 9:
            directory = str(payload["messages"][-1]["content"])
            selected = re.search(r"(G[0-9a-f]+) sources", directory)
            revision = re.search(r"revision (W[0-9a-f]+)", directory)
            if not selected or not revision:
                return chat_stream()
            action = (
                "manage_context",
                {
                    "action": "archive",
                    "revision": revision[1],
                    "groups": [selected[1]],
                },
            )
        else:
            return chat_stream()
        return tool_stream([action]).replace('"call_0"', f'"sample_{index}"')

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim",
            development_action="new",
        ),
        "directory",
    )
    await driver.execute(await runs.claim("directory"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded", run.reason
    assert len(requests) == 10
    assert "largest active groups" in str(requests[8]["messages"][-1])
    assert "Long document" not in str(requests[8]["messages"][-1])
    assert "largest active groups" not in str(requests[-1]["messages"])
    assert json.loads(tool_contents(requests[-1])[1])["kind"] == "archived"


async def test_a_finished_older_reply_can_be_restored_without_touching_the_saved_conversation(
    execution, tmp_path
):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_tools import messages

    runs, driver, _, _, path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    path.write_text(json.dumps(config))
    session = await workspace_session(execution, tmp_path / "project")
    requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        requests.append(payload)
        idx = len(requests)
        if idx < 3:
            return chat_stream().replace(
                "Hello", "Unrelated details" if idx == 1 else "Latest reply"
            )
        if idx == 3:
            args = {"action": "inspect"}
        elif idx in {4, 5}:
            result = json.loads(tool_contents(payload)[-1])
            if not result.get("groups"):
                return chat_stream()
            args = {
                "action": "archive" if idx == 4 else "restore",
                "revision": result["revision"],
                "groups": [result["groups"][0]["id"]] if idx == 4 else result["groups"],
            }
        else:
            return chat_stream()
        return tool_stream([("manage_context", args)]).replace('"call_0"', f'"sample_{idx}"')

    transport(execution, respond)
    for key in ("one", "two"):
        accepted = await accept(runs, session, key)
        await driver.execute(await runs.claim(key))
        assert (await runs.get(accepted.id)).status == "succeeded"
    saved = await messages(runs, session)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": OBJECTIVE}]},
            harness_mode="sim",
            development_action="continue",
            development_id=accepted.development_id,
        ),
        "three",
    )
    await driver.execute(await runs.claim("three"))
    result = await runs.get(accepted.body["run_id"])
    assert result.status == "succeeded", result.reason
    assert len(requests) == 6, [str(tool_contents(item))[:160] for item in requests]
    assert "Unrelated details" in str(requests[2]["messages"])
    assert "Unrelated details" not in str(requests[4]["messages"])
    assert "Unrelated details" in str(requests[5]["messages"])
    assert all("Latest reply" in str(req["messages"]) for req in requests[2:])
    assert (await messages(runs, session))[: len(saved)] == saved
