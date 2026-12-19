"""Older browser trees remain recoverable without crowding current observations."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_browser_evidence_projection import report
from tests.runtime.test_review_read_context import read_exchange
from zeekagent.adapters.engines.langgraph.context.api.report_context import report_context
from zeekagent.adapters.engines.langgraph.context.internal.runtime.browser_history import (
    project_browser_inputs,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_context_projection import (
    project_tool_messages,
)
from zeekagent.domain.serialization import content_digest
from zeekagent.security.browser_evidence import project_browser_report


def exchange(identifier, *, failed=False):
    browser = project_browser_report({**report(), "backend": "playwright_sdk"})
    value = {
        "process_id": "process_" + identifier,
        "status": "exited",
        "exit_code": 1 if failed else 0,
        "termination_reason": "completed",
        "stdout_artifact_id": "report_" + identifier,
        "browser": browser,
    }
    return [
        AIMessage("", tool_calls=[{"id": identifier, "name": "run_browser", "args": {}}]),
        ToolMessage(
            content=[
                {"type": "text", "text": json.dumps(value)},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,pixels"}},
            ],
            tool_call_id=identifier,
            status="error" if failed else "success",
        ),
    ]


@pytest.mark.parametrize("failed", [False, True])
async def test_snapshot_index_preserves_assertions_failure_and_originals_in_both_handoffs(failed):
    messages = [*exchange("old", failed=failed), *exchange("latest")]
    old = messages[1]
    value = json.loads(old.content[0]["text"])
    if failed:
        value["browser"]["error"] = "The persisted balance was empty."
        value["browser"]["steps"][-1].update(status="error", text=value["browser"]["error"])
    screenshot = {"artifact_id": "image", "digest": "image-digest", "media_type": "image/png"}
    download = {
        "artifact_id": "backup",
        "digest": "backup-digest",
        "media_type": "application/json",
    }
    for step in value["browser"]["steps"]:
        tree = step["snapshots"][0]["artifact_id"]
        step["artifacts"] = [
            {
                "artifact_id": tree,
                "filename": "tree.txt",
                "digest": "a" * 64,
                "media_type": "text/plain",
            },
            screenshot,
            download,
        ]
    value["assertion_references"] = [
        {"reference": {"process_id": "process_old", "browser_step": 1}}
    ]
    old.content[0]["text"] = json.dumps(value)
    old.artifact = {
        "native_tool_result": True,
        "artifact_id": "native-original",
        "preview": json.dumps({"process_id": "process_old", "stdout_artifact_id": "report_old"}),
    }
    original = deepcopy(messages)
    projected, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        file_page_fits=lambda _: True,
        receipt_readback=True,
    )
    formatted = json.loads(
        report_context(messages[:2], receipt_readback=True)[-1].text.split("\n", 1)[1]
    )
    indexed = json.loads(projected[1].content[0]["text"])
    assert json.loads(formatted["tool_evidence"][0]["result"]) == indexed
    assert formatted["tool_evidence"][0]["result_digest"] == content_digest(old.text)
    assert formatted["tool_evidence"][0]["result_indexed"] is True
    assert indexed["stdout_artifact_id"] == "report_old"
    assert indexed["assertion_references"] == value["assertion_references"]
    assert indexed["browser"].get("error") == value["browser"].get("error")
    for index, step in enumerate(indexed["browser"]["steps"]):
        assert step["snapshot_artifact_ids"] == [f"tree-{index}"]
        assert step["artifacts"] == [screenshot, download]
        assert step["text"] == value["browser"]["steps"][index]["text"]
        assert step.get("status") == value["browser"]["steps"][index].get("status")
    assert projected[1].status == old.status
    assert projected[1].content[1:] == old.content[1:]
    assert projected[2:] == original[2:]
    assert messages == original
    assert "snapshot_artifact_ids" not in report_context(messages[:2])[-1].text


@pytest.mark.parametrize(
    "case", ["unreadable", "different_stdout", "unfinished", "partial_tree", "additional_finding"]
)
def test_collection_keeps_unindexed_browser_facts_without_a_readable_terminal_receipt(case):
    messages = exchange("receipt")
    message = messages[-1]
    value = json.loads(message.content[0]["text"])
    if case == "unfinished":
        value["status"] = "running"
    elif case == "partial_tree":
        for step in value["browser"]["steps"]:
            step["snapshots"][0]["complete"] = False
    elif case == "additional_finding":
        for step in value["browser"]["steps"]:
            step["snapshots"][0]["diagnostic"] = "The subtree was unavailable."
    if case in {"unfinished", "partial_tree", "additional_finding"}:
        message.content[0]["text"] = json.dumps(value)
    message.artifact = {
        "native_tool_result": True,
        "artifact_id": "original",
        "preview": json.dumps(
            {
                "process_id": value["process_id"],
                "stdout_artifact_id": "different"
                if case == "different_stdout"
                else value["stdout_artifact_id"],
            }
        ),
    }
    context = report_context(messages, receipt_readback=case != "unreadable")
    entry = json.loads(context[-1].text.split("\n", 1)[1])["tool_evidence"][0]
    assert json.loads(entry["result"]) == value


async def test_older_browser_trees_use_existing_artifacts_while_images_and_latest_stay_complete():
    messages = [*exchange("old"), *exchange("latest")]
    original = deepcopy(messages)
    publish = AsyncMock()
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    previous = json.loads(result[1].content[0]["text"])
    assert len(result[1].content[0]["text"]) < len(original[1].content[0]["text"]) / 2
    assert previous["process_id"] == "process_old"
    assert previous["browser"]["assertions"] == 1
    for index, step in enumerate(previous["browser"]["steps"]):
        assert step["snapshots"] == [
            {
                "artifact_id": f"tree-{index}",
                "complete": True,
                "text_in_artifact": True,
            }
        ]
        assert step["text"] == "Observed page"
    assert result[1].content[1] == original[1].content[1]
    assert result[2:] == original[2:]
    assert messages == original
    publish.assert_not_awaited()


async def test_failed_browser_observations_remain_complete_after_a_later_success():
    messages = [*exchange("failed", failed=True), *exchange("latest")]
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        file_page_fits=lambda _: True,
    )
    assert result == messages


async def test_old_failure_preserves_diagnostics_and_images_with_recoverable_trees():
    messages = [*exchange("failed", failed=True), *exchange("latest")]
    failure = json.loads(messages[1].content[0]["text"])
    failure["termination_reason"] = "error"
    failure["browser"]["error"] = "Expected saved state; observed an empty board"
    failure["browser"]["steps"][-1].update(status="error", text="The saved state assertion failed")
    messages[1].content[0]["text"] = json.dumps(failure)
    original = deepcopy(messages)
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        file_page_fits=lambda _: True,
    )
    value = json.loads(result[1].content[0]["text"])
    assert value["exit_code"] == 1 and value["termination_reason"] == "error"
    assert value["browser"]["error"] == failure["browser"]["error"]
    assert [step["text"] for step in value["browser"]["steps"]] == [
        step["text"] for step in failure["browser"]["steps"]
    ]
    assert value["browser"]["steps"][-1]["status"] == "error"
    assert value["browser"]["assertions"] == failure["browser"]["assertions"]
    assert all(
        snapshot.get("text_in_artifact") is True and snapshot["artifact_id"] == f"tree-{index}"
        for index, step in enumerate(value["browser"]["steps"])
        for snapshot in step["snapshots"]
    )
    assert len(result[1].text) < len(original[1].text) / 2
    assert result[1].status == "error" and result[1].content[1:] == original[1].content[1:]
    assert result[2:] == original[2:] and messages == original


async def test_old_successful_browser_arguments_are_recoverable_without_repeating_scenarios():
    messages = [*exchange("old"), *exchange("latest")]
    scenario = {"entry_path": "target/index.html", "calls": [{"function": "observe();" * 1000}]}
    messages[0].tool_calls[0]["args"] = scenario
    original = deepcopy(messages)
    publish_input = AsyncMock(return_value="saved-browser-input")
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        publish_input=publish_input,
        file_page_fits=lambda _: True,
    )
    publish_input.assert_awaited_once_with(original[0].tool_calls[0])
    archived = result[0].tool_calls[0]["args"]
    assert archived["entry_path"] == scenario["entry_path"]
    assert "saved-browser-input" in result[1].text
    assert "context placeholder" in result[1].text
    assert "observe();" not in json.dumps(archived)
    assert result[2:] == original[2:]
    assert messages == original
    assert result[1].status == "success"
    assert "process_old" in result[1].text


@pytest.mark.parametrize("reason", ["completed", "error"])
async def test_completed_failed_browser_arguments_are_archived_without_hiding_failure(reason):
    messages = [*exchange("failed", failed=True), *exchange("latest")]
    messages[0].tool_calls[0]["args"] = {"calls": [{"function": "observe();" * 1000}]}
    failure = json.loads(messages[1].content[0]["text"])
    failure["termination_reason"] = reason
    failure["browser"]["error"] = "Expected saved state; observed an empty board"
    failure["browser"]["steps"][-1].update(status="error", text="The saved state assertion failed")
    messages[1].content[0]["text"] = json.dumps(failure)
    original = deepcopy(messages)
    publish_input = AsyncMock(return_value="failed-scenario-input")
    result = await project_browser_inputs(messages, publish_input)
    publish_input.assert_awaited_once_with(original[0].tool_calls[0])
    assert result[0].tool_calls[0]["args"]["calls"] == []
    projected = json.loads(result[1].content[0]["text"])
    assert projected.pop("archived_scenario")["artifact_id"] == "failed-scenario-input"
    assert projected == failure
    assert result[1].status == "error" and result[1].content[1:] == original[1].content[1:]
    assert result[2:] == original[2:] and messages == original


@pytest.mark.parametrize(
    "kind",
    [
        "latest_failure",
        "unresolved",
        "unknown",
        "timeout",
        "inconsistent",
        "invalid_exit",
        "duplicate",
    ],
)
async def test_failed_or_unresolved_browser_arguments_stay_available_for_recovery(kind):
    messages = [*exchange("failed", failed=kind == "latest_failure"), *exchange("latest")]
    messages[0].tool_calls[0]["args"] = {"calls": [{"function": "observe();" * 1000}]}
    if kind == "unresolved":
        messages.pop(1)
    elif kind == "latest_failure":
        messages = messages[:2]
        value = json.loads(messages[1].content[0]["text"])
        value["browser"]["error"] = "The latest assertion failed"
        value["browser"]["steps"][-1].update(status="error", text="Current failure state")
        messages[1].content[0]["text"] = json.dumps(value)
    elif kind == "unknown":
        value = json.loads(messages[1].content[0]["text"])
        value.update(status="unknown", exit_code=None)
        messages[1].content[0]["text"] = json.dumps(value)
    elif kind == "timeout":
        value = json.loads(messages[1].content[0]["text"])
        value["termination_reason"] = "timeout"
        messages[1].content[0]["text"] = json.dumps(value)
    elif kind in {"inconsistent", "invalid_exit"}:
        value = json.loads(messages[1].content[0]["text"])
        value["exit_code"] = 0 if kind == "inconsistent" else True
        messages[1].status = "error"
        messages[1].content[0]["text"] = json.dumps(value)
    elif kind == "duplicate":
        messages[2].tool_calls[0]["id"] = "failed"
        messages[3].tool_call_id = "failed"
    publish_input = AsyncMock()
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=AsyncMock(),
        publish_input=publish_input,
        file_page_fits=lambda _: True,
    )
    assert result == messages
    publish_input.assert_not_awaited()


async def test_superseded_file_read_keeps_exact_history_in_an_artifact_and_current_source_inline():
    messages = [*read_exchange("old"), *read_exchange("current", "const ready = false;\n" * 150)]
    original = deepcopy(messages)
    publish = AsyncMock(return_value="old-source-artifact")
    result, previews = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    old = json.loads(result[1].content)
    assert old["artifact_id"] == "old-source-artifact"
    assert old["superseded_by_read_tool_call_id"] == "current"
    assert old["digest"] != old["current_digest"]
    assert "not current source" in old["notice"]
    assert "text" not in old
    assert result[2:] == original[2:]
    assert messages == original
    publish.assert_awaited_once_with(original[1])
    assert len(previews) == 1
