"""A real tool dispatch expands one recipe edit and journals a fresh read-only execution."""

import json
import sys

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools import browser_tools
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.processes.api.native_process import ProcessResult


async def test_browser_revision_runs_all_steps_once_and_keeps_the_failed_receipt(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    driver.settings.working_copies.include = ["file.txt"]
    session = await workspace_session(execution, tmp_path / "project")
    executed = []
    receipts = []
    owners = []
    calls = 0
    reference = None

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            assert kwargs["read_only"] is True
            assert tmp_path / "project" in kwargs["denied_paths"]

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            scenario = json.loads(argv[-1])
            executed.append(scenario)
            passed = scenario["calls"][1]["arguments"]["expected"] == "Required title"
            data = json.dumps(
                {
                    "error": None if passed else "The observed title did not match.",
                    "steps": [{"tool": "browser_navigate", "status": "success"}]
                    + [
                        {
                            "tool": item["tool"],
                            "status": "error" if index == 1 and not passed else "success",
                        }
                        for index, item in enumerate(scenario["calls"])
                    ],
                }
            ).encode()
            await sink("stdout", data)
            return ProcessResult(0 if passed else 1, "completed", data, b"")

    monkeypatch.setattr(browser_tools, "BrowserSdkExecutor", Executor)
    monkeypatch.setattr(
        browser_tools, "browser_arguments", lambda scenario: [sys.executable, __file__, scenario]
    )
    original = browser_tools.BrowserValidation.execute

    async def replay(self, *args, **kwargs):
        owners.append(self.tools)
        result = await original(self, *args, **kwargs)
        assert await original(self, *args, **kwargs) == result
        return result

    monkeypatch.setattr(browser_tools.BrowserValidation, "execute", replay)

    async def respond(payload):
        nonlocal calls, reference
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    (
                        "run_browser",
                        {
                            "engine": "webkit",
                            "entry_path": "file.txt",
                            "input_paths": ["file.txt"],
                            "calls": [
                                {"tool": "browser_snapshot", "arguments": {}},
                                {
                                    "tool": "browser_verify_expression",
                                    "arguments": {
                                        "function": "() => document.title",
                                        "expected": "Wrong title",
                                    },
                                    "requirement": "The requested title is visible",
                                },
                            ],
                        },
                    )
                ]
            )
        if calls == 2:
            result = json.loads(
                next(
                    item["content"]
                    for item in reversed(payload["messages"])
                    if item["role"] == "tool"
                )
            )
            assert result["exit_code"] == 1
            assert result["failed_call_index"] == 1
            assert result["scenario_call_count"] == 2
            receipts.append(result)
            reference = result["scenario_reference"]
            return tool_stream(
                [
                    (
                        "run_browser",
                        {
                            "engine": "webkit",
                            "entry_path": "file.txt",
                            "input_paths": ["file.txt"],
                            "reuse": {
                                **reference,
                                "replacements": [
                                    {
                                        "index": 1,
                                        "arguments": {
                                            "function": "() => document.title",
                                            "expected": "Required title",
                                        },
                                    }
                                ],
                            },
                        },
                    )
                ]
            )
        result = json.loads(
            next(
                item["content"] for item in reversed(payload["messages"]) if item["role"] == "tool"
            )
        )
        receipts.append(result)
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("browser-revision"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(receipts) == 2
    for receipt, status in zip(receipts, ["error", "success"], strict=True):
        assert receipt["assertion_references"] == [
            {
                "reference": {"process_id": receipt["process_id"], "browser_step": 1},
                "requirement": "The requested title is visible",
                "status": status,
            }
        ]
    assert len(executed) == 2
    assert len(executed[0]["calls"]) == len(executed[1]["calls"]) == 2
    assert executed[0]["calls"][0] == executed[1]["calls"][0]
    assert executed[1]["calls"][1]["requirement"] == executed[0]["calls"][1]["requirement"]
    operations = await effect_rows(runs, run.id)
    assert sorted(item["result"]["exit_code"] for item in operations) == [0, 1]
    revised = next(item for item in operations if item["result"]["exit_code"] == 0)
    assert revised["normalized_action"]["browser_revision"]["process_id"] == reference["process_id"]
    assert revised["normalized_action"]["browser_revision"]["digest"] == reference["digest"]
    parent = owners[-1]
    snapshot = await PipelineSnapshots(parent).capture()
    offered = await reusable_processes(parent, snapshot)
    assert set(offered) == {receipts[-1]["process_id"]}
    reused = offered[receipts[-1]["process_id"]]
    assert reused["assertion_references"] == receipts[-1]["assertion_references"]
    assert "assertion_viewports" not in receipts[0]
    assert receipts[-1]["assertion_viewports"] == {"no_browser_resize": [1]}
    assert reused["assertion_viewports"] == receipts[-1]["assertion_viewports"]
    assert len(executed) == 2
