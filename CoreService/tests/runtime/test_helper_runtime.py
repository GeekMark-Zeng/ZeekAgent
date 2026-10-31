"""Analysis tasks inspect fresh stable context without becoming extra source writers."""

import json
from pathlib import Path

from tests.integrations.test_models import chat_stream
from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import schema_name


def child_request(payload):
    return "Do not assume access to the parent conversation" in json.dumps(
        payload["messages"][0]["content"]
    )


async def test_zeekagent_helper_can_investigate_but_cannot_write_source(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    helper_messages = []

    async def respond(payload):
        tools = [message for message in payload["messages"] if message["role"] == "tool"]
        if child_request(payload):
            helper_messages.append(payload)
            if not tools:
                return tool_stream(
                    [
                        ("read_file", {"path": "file.txt"}),
                        ("write_file", {"path": "forbidden.txt", "content": "Not permitted."}),
                    ]
                )
            return await settle_tasks(execution, payload)
        if not payload.get("tools"):
            return chat_stream()
        if not tools:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect file.txt; return findings with evidence.",
                            "title": "tester",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("deep-helper"))
    assert (await runs.get(accepted.id)).status == "succeeded", requests
    copy, *_ = await services(execution, session)
    assert not (Path(copy.root_path) / "forbidden.txt").exists()
    assert (
        len(
            [
                item
                for item in await invocation_records(runs, accepted.id)
                if item["kind"] == "subagent"
            ]
        )
        == 1
    )
    results = [
        message["content"]
        for message in helper_messages[-1]["messages"]
        if message["role"] == "tool"
    ]
    assert any("copy content" in result for result in results)
    denied = next(json.loads(result) for result in results if "tool_unavailable" in result)
    assert denied["tool"] == "write_file"
    assert denied["error"] == "tool_unavailable"
    assert denied["executed"] is False
    exposed = {item["function"]["name"] for item in helper_messages[0].get("tools", [])}
    assert "read_file" in exposed
    assert "write_file" not in exposed
    assert "run_shell" not in exposed


async def test_zeekagent_later_helper_reads_new_main_changes_not_first_helper_baseline(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    root_calls = 0
    inspected = []

    async def respond(payload):
        nonlocal root_calls
        tools = [message for message in payload["messages"] if message["role"] == "tool"]
        if child_request(payload):
            if not tools:
                target = "new.txt" if "SECOND_INSPECTION" in json.dumps(payload) else "file.txt"
                return tool_stream([("read_file", {"path": target})])
            inspected.append(tools[-1]["content"])
            return await settle_tasks(execution, payload)
        root_calls += 1
        if root_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "FIRST_INSPECTION: read file.txt.",
                            "title": "code-reviewer",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        if root_calls == 2:
            return tool_stream(
                [("write_file", {"path": "new.txt", "content": "Fresh main change."})]
            )
        if root_calls == 3:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "SECOND_INSPECTION: read new.txt.",
                            "title": "code-reviewer",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("deep-fresh-view"))
    assert (await runs.get(accepted.id)).status == "succeeded", requests
    assert len(inspected) == 2
    assert "copy content" in inspected[0]
    assert "Fresh main change." in inspected[1]


async def test_zeekagent_main_repairs_coverage_gap_without_giving_reviewer_write_access(
    execution, tmp_path
):
    runs, driver, _, requests, config_path, document = execution
    session = await workspace_session(
        execution,
        tmp_path / "project",
    )
    document["settings"]["pipeline"] = {
        "intent": "off",
        "verification": {
            "enabled": True,
            "checks": [
                {
                    "name": "coverage",
                    "stage": "review",
                    "instructions": "Check the implementation and regression test file.",
                }
            ],
        },
    }
    config_path.write_text(json.dumps(document), encoding="utf-8")
    reviews = 0
    primary_repair = False

    async def respond(payload):
        nonlocal reviews, primary_repair
        tools = [message for message in payload["messages"] if message["role"] == "tool"]
        if schema_name(payload) == "VerificationReport":
            if not tools:
                reviews += 1
                return tool_stream(
                    [
                        (
                            "read_file",
                            {
                                "path": "test_app.py" if primary_repair else "app.py",
                            },
                        )
                    ]
                )
            value = report(
                "passed" if primary_repair else "failed",
                dependencies=["app.py", "test_app.py"] if primary_repair else ["app.py"],
            )
            if not primary_repair:
                value["findings"] = ["Add a regression test for the exposed answer function."]
            return json_stream(value)
        if "Continue the existing implementation as the main agent" in json.dumps(
            payload["messages"][0]["content"]
        ):
            if not primary_repair:
                primary_repair = True
                return tool_stream(
                    [
                        (
                            "write_file",
                            {
                                "path": "test_app.py",
                                "content": (
                                    "from app import answer\n\ndef test_answer():\n"
                                    "    assert answer() == 42\n"
                                ),
                            },
                        )
                    ]
                )
            return await settle_tasks(execution, payload)
        if not payload.get("tools"):
            return chat_stream()
        if not tools:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "app.py",
                            "content": "def answer():\n    return 42\n",
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("deep-coverage-repair"))
    run = await runs.get(accepted.id)
    assert run.status == "succeeded", run
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "test_app.py").read_text().endswith("assert answer() == 42\n")
    assert reviews == 2
    assert any(phase.phase == "fix" and phase.status == "completed" for phase in run.phases)
    children = [
        item for item in await invocation_records(runs, run.id) if item["kind"] == "subagent"
    ]
    assert len(children) == 2
    assert all(item["agent_ref"].startswith("task:") for item in children)
