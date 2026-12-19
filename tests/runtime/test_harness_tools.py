"""Observe the actual native tool view on the shared execution graph."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_skills import system_text
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.runs import TurnCreate

OBJECTIVE = "Implement a local Python CLI for payroll rounding, with tests."


async def execute(
    execution, session, *, mode, actions=(), request=OBJECTIVE, token="test", before=None
):
    runs, driver, *_ = execution
    actual = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        actual.append(payload)
        index = len(actual) - 1
        if before:
            before(index)
        if index >= len(actions):
            return chat_stream()
        step = actions[index]
        return tool_stream(step(payload) if callable(step) else step)

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": request}]},
            harness_mode=mode,
            development_action="new",
        ),
        token,
    )
    await driver.execute(await runs.claim("test-worker"))
    result = await runs.get(accepted.body["run_id"])
    assert result.status == "succeeded", result.reason
    return actual


def names(payload):
    return {item["function"]["name"] for item in payload["tools"]}


def replies(payload):
    return [
        json.loads(message["content"])
        for message in payload["messages"]
        if message["role"] == "tool"
    ]


async def test_sim_sends_short_help_but_the_same_native_parameters(execution, tmp_path):
    contracts = {}
    for mode in ("standard", "sim"):
        session = await workspace_session(execution, tmp_path / mode, key_suffix=mode)
        calls = await execute(
            execution,
            session,
            mode=mode,
            request="Build an HTML page, delegate a review, and check controls in the browser.",
            token=mode,
        )
        contracts[mode] = {item["function"]["name"]: item["function"] for item in calls[0]["tools"]}
    before, after = contracts["standard"], contracts["sim"]
    for old, new in (
        ("run_browser", "run_browser"),
        ("run_validation", "run"),
        ("edit_file", "edit"),
        ("write_file", "write"),
    ):
        assert after[new]["parameters"] == before[old]["parameters"]
    assert before["read_file"]["parameters"]["properties"].items() <= (
        after["read"]["parameters"]["properties"].items()
    )
    assert sum(len(tool["description"]) for tool in after.values()) < (
        sum(len(tool["description"]) for tool in before.values()) / 2
    )


@pytest.mark.parametrize(
    "disabled", [(), ("dynamic_tools", "simplified_execution", "compact_prompts")]
)
async def test_sim_does_not_advertise_or_load_task_dispatch_even_when_requested(
    execution, tmp_path, disabled
):
    from zeekagent.resources.agents import COORDINATION_TOOLS, MODULE_PIPELINE_TOOLS

    session = await workspace_session(execution, tmp_path / "project")
    execution[1].settings.harness_disabled = disabled
    excluded = set(COORDINATION_TOOLS + MODULE_PIPELINE_TOOLS)
    calls = await execute(
        execution,
        session,
        mode="sim",
        request="Delegate to parallel workers using " + ", ".join(sorted(excluded)),
        actions=[[("search_tools", {"query": "start_agent_task", "load": True})]],
    )
    assert all(names(payload).isdisjoint(excluded) for payload in calls)
    result = replies(calls[1])[0]
    if "search_tools" in names(calls[0]):
        assert result["matches"] == []
    else:
        assert result["executed"] is False


async def test_sim_full_tool_help_is_available_on_request_without_changing_the_view(
    execution, tmp_path
):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("search_tools", {"query": "read_file", "include_schema": True})]],
    )
    descriptions = [
        next(t["function"] for t in call["tools"] if t["function"]["name"] == "read")
        for call in calls
    ]
    match = replies(calls[-1])[0]["matches"][0]
    assert "Format examples only" in match["description"]
    assert "Format examples only" not in descriptions[0]["description"]
    assert (
        match["parameters"]["properties"].items()
        <= descriptions[0]["parameters"]["properties"].items()
    )
    assert descriptions[0] == descriptions[1]


async def test_sim_cli_defers_shell_until_a_separate_discovery_turn(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("search_tools", {"query": "run_shell", "load": True})]],
    )
    assert "write_paths" not in str(calls[0]["tools"])
    assert "sandbox_permissions=require_escalated" not in system_text(calls[0])
    assert replies(calls[1])[0]["loaded"] == ["run_shell"]
    assert "run" in names(calls[1]) and "write_paths" in str(calls[1]["tools"])
    assert "sandbox_permissions=require_escalated" in str(calls[1])


@pytest.mark.parametrize(
    "command", ["Run npm run build in the shell.", "\u6267\u884c\u547d\u4ee4 npm run build"]
)
async def test_a_requested_shell_command_has_no_lookup_roundtrip(execution, tmp_path, command):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(execution, session, mode="sim", request=command)
    assert "run" in names(calls[0]) and "write_paths" in str(calls[0]["tools"])


async def test_sim_preloads_artifact_readback_for_command_results(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [
                (
                    "run",
                    {
                        "input_paths": ["file.txt"],
                        "program": "python",
                        "argv": ["-c", "print(123)"],
                    },
                )
            ]
        ],
    )
    assert '"artifact_id":' not in json.dumps(calls[0]["tools"])
    assert '"artifact_id":' in json.dumps(calls[1]["tools"])
    assert replies(calls[1])[0]["exit_code"] == 0


async def test_sim_can_read_a_new_preview_without_an_intermediate_lookup(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("search_tools", {"query": "run_browser", "include_schema": True})]],
    )
    (preview,) = replies(calls[1])
    assert preview["truncated"] and preview["artifact_id"]
    assert '"artifact_id":' in json.dumps(calls[1]["tools"])
    assert "run_browser" not in names(calls[1])


async def test_first_request_estimates_drop_without_changing_the_task_or_output_capacity(
    execution, tmp_path
):
    runs, driver, *_ = execution
    measurements = {}
    capacities = set()
    for label, mode, disabled in (
        (
            "baseline",
            "standard",
            (
                "dynamic_tools",
                "compact_prompts",
                "working_context",
                "resource_feedback",
                "simplified_execution",
                "automatic_evidence_binding",
            ),
        ),
        (
            "prompts",
            "standard",
            (
                "dynamic_tools",
                "working_context",
                "resource_feedback",
                "simplified_execution",
                "automatic_evidence_binding",
            ),
        ),
        ("standard", "standard", ()),
        ("sim", "sim", ()),
    ):
        driver.settings.harness_disabled = disabled
        session = await workspace_session(execution, tmp_path / label, key_suffix=label)
        calls = await execute(execution, session, mode=mode, token=label)
        assert len(calls) == 1
        assert OBJECTIVE in str(calls[0]["messages"])
        capacities.add(calls[0].get("max_completion_tokens", calls[0].get("max_tokens")))
        context = await ContextService(runs.database).get(session_id=session)
        estimate = next(
            d.details for d in context.diagnostics if d.code == "context_token_estimate"
        )
        measurements[label] = (
            estimate["system_tokens"],
            estimate["tool_tokens"],
            len(names(calls[0])),
        )
        print(label, measurements[label], sorted(names(calls[0])))
    assert len(capacities) == 1
    for label in ("standard", "sim"):
        assert measurements[label][0] < measurements["baseline"][0] * 0.50
        assert measurements[label][1] < measurements["baseline"][1] * 0.40


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_discovery_requires_a_separate_authorized_call_and_rejects_a_sibling_guess(
    execution, tmp_path, mode
):
    session = await workspace_session(execution, tmp_path / "project")
    actions = [
        [
            ("search_tools", {"query": "search_files", "load": True}),
            ("search_files", {"pattern": "*.txt"}),
        ],
        [("search_files", {"pattern": "*.txt"})],
    ]
    requests = await execute(execution, session, mode=mode, actions=actions)
    assert len(requests) == 3
    first = names(requests[0])
    assert "search_tools" in first and "search_files" not in first
    assert "run_browser" not in first and "start_agent_task" not in first
    assert names(requests[1]) == first | {"search_files"}
    index, guessed, success = replies(requests[2])
    assert index["loaded"] == ["search_files"]
    assert guessed["executed"] is False
    assert "file.txt" in str(success)
    assert names(requests[2]) == names(requests[1]) | {"manage_context"}


async def test_index_query_alone_neither_exposes_a_schema_nor_loads_the_tool(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution, session, mode="sim", actions=[[("search_tools", {"query": "browser"})]]
    )
    result = replies(calls[-1])[0]
    assert any(item["name"] == "run_browser" for item in result["matches"])
    assert "parameters" not in result["matches"][0]
    assert "run_browser" not in names(calls[-1])


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_an_offline_delivery_does_not_preload_web_tools(execution, tmp_path, mode):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode=mode,
        request=OBJECTIVE + " \u4ec5\u7528\u6807\u51c6\u5e93\uff0c\u65e0\u9700\u8054\u7f51\u3002",
    )
    assert not names(calls[0]).intersection({"web_fetch", "web_search"})
    expected = {"write", "run"} if mode == "sim" else {"write_file", "run_validation"}
    assert expected | {"search_tools"} <= names(calls[0])


async def test_an_explicit_web_lookup_after_an_offline_description_still_loads_the_tools(
    execution, tmp_path
):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="standard",
        request=OBJECTIVE
        + " No web search for the implementation. Verify https://example.org/ separately.",
    )
    assert {"web_search", "web_fetch"} <= names(calls[0])


async def test_a_new_specialist_does_not_need_reply_and_wait_schemas_before_it_starts(
    execution, tmp_path
):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="standard",
        request=OBJECTIVE + " Delegate a review of the rounding examples.",
    )
    assert "start_agent_task" in names(calls[0])
    assert not names(calls[0]).intersection(
        {"wait_agent_tasks", "reply_agent_task", "cancel_agent_task", "send_agent_task_message"}
    )


async def test_revocation_between_discovery_and_dispatch_prevents_execution(execution, tmp_path):
    *_, config_path, _ = execution
    session = await workspace_session(execution, tmp_path / "project")
    path = config_path.parent / "agents/zeekagent.yaml"
    path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    path.write_text(declaration + "[search_tools, read_file, search_files]\n")

    def revoke(index):
        if index == 1:
            path.write_text(declaration + "[search_tools, read_file]\n")

    actions = [
        [("search_tools", {"query": "search_files", "load": True})],
        [("search_files", {"pattern": "*.txt"})],
    ]
    calls = await execute(execution, session, mode="sim", actions=actions, before=revoke)
    assert "search_files" in names(calls[1])
    assert "search_files" not in names(calls[2])
    assert "search_files" not in names(calls[0])
    result = next(msg["content"] for msg in reversed(calls[2]["messages"]) if msg["role"] == "tool")
    assert "file.txt" not in result


async def test_sim_loads_one_user_requested_skill_without_dumping_other_skills(execution, tmp_path):
    from tests.runtime.test_skills import create_skill

    _, driver, *_ = execution
    await create_skill(driver, "amber")
    await create_skill(driver, "unrelated-skill")
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [("search_tools", {"query": "use_skill", "load": True})],
            [("use_skill", {"name": "amber"})],
        ],
    )
    assert "use_skill" not in names(calls[0])
    assert "use_skill" in names(calls[1])
    assert "amber invariant" in system_text(calls[2])
    assert all("unrelated-skill" not in system_text(payload) for payload in calls)


async def test_sim_cannot_discover_or_execute_a_write_in_a_readonly_workspace(execution, tmp_path):
    from tests.runtime.test_session_permissions import set_permission
    from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
        ResourceService,
    )

    runs, *_ = execution
    folder = tmp_path / "readonly"
    session = await workspace_session(execution, folder)
    await set_permission(ResourceService(runs.database), session, "workspace_readonly")
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [("search_tools", {"query": "write_file", "load": True})],
            [("write", {"path": "forbidden.txt", "content": "unsafe"})],
        ],
    )
    assert all(not {"write", "write_file", "edit", "run_shell"} & names(p) for p in calls)
    assert replies(calls[1])[0]["matches"] == []
    assert replies(calls[2])[-1]["executed"] is False
    assert not (folder / "forbidden.txt").exists()


async def test_sim_cli_does_not_start_a_speculative_browser(execution, tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from zeekagent.adapters.browser.api import browser_sdk_capability

    probe = AsyncMock()
    monkeypatch.setattr(browser_sdk_capability, "probe_browser_sdk", probe)
    session = await workspace_session(execution, tmp_path / "project")
    await execute(execution, session, mode="sim")
    probe.assert_not_awaited()


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_page_request_preloads_browser_without_an_extra_lookup(execution, tmp_path, mode):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(execution, session, mode=mode, request="Check the release page.")
    assert len(calls) == 1
    assert "run_browser" in names(calls[0])


@pytest.mark.parametrize(
    "mode, request_text, advertised",
    [
        ("standard", "Save stock across reloads.", True),
        ("standard", "Fix the command-line parser.", False),
        ("sim", "Save stock across reloads.", False),
    ],
)
async def test_direct_project_with_a_local_web_entry_uses_the_task_specific_browser_view(
    execution, tmp_path, mode, request_text, advertised
):
    folder = tmp_path / "project"
    execution[1].settings.working_copies.include = ["file.txt", "index.html"]
    session = await workspace_session(execution, folder)
    (folder / "index.html").write_text("<title>Stock</title>")
    calls = await execute(execution, session, mode=mode, request=request_text)
    assert len(calls) == 1
    assert "index.html" in system_text(calls[0])
    assert ("run_browser" in names(calls[0])) is advertised


async def test_restored_tool_owner_retains_the_exact_advertisement(execution, tmp_path):
    from types import SimpleNamespace

    from zeekagent.adapters.engines.langgraph.continuation import restore_tool_owners

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution, session, mode="sim", actions=[[("read", {"path": "file.txt"})]]
    )
    context = await ContextService(runs.database).get(session_id=session)
    observer = SimpleNamespace(
        journal=driver.journal, invocation_id=context.invocation_id, calls={}, source_aliases={}
    )
    await restore_tool_owners(observer, session, {})
    owner = next(call for call in observer.calls.values() if call.output.tool_calls)
    assert names(calls[0]) == {"read", "write", "edit", "run", "search_tools"}
    assert set(owner.tool_names) == {
        "read_file",
        "list_directory",
        "write_file",
        "edit_file",
        "run_validation",
        "search_tools",
    }
    assert owner.output.tool_calls[0]["name"] == "read_file"
    assert owner.tools_parameter_present


async def test_sim_preserves_the_project_rules_and_excludes_unrequested_catalogs(
    execution, tmp_path
):
    folder = tmp_path / "project"
    session = await workspace_session(execution, folder)
    from pathlib import Path

    from tests.runtime.test_file_mutations import services

    copy, *_ = await services(execution, session)
    (Path(copy.root_path) / "AGENTS.md").write_text(
        "Test only with the project test runner.", encoding="utf-8"
    )
    calls = await execute(execution, session, mode="sim")
    content = system_text(calls[0])
    assert "Test only with the project test runner." in content
    assert "Available skills follow" not in content
    assert "Electron Chromium" not in content
    assert "browser_begin_form_edit" not in str(calls[0]["messages"])
    assert "start_agent_task" not in names(calls[0])


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_explicit_touch_request_exposes_the_authorized_browser(execution, tmp_path, mode):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution, session, mode=mode, request="Implement a game and verify touchscreen controls."
    )
    assert "run_browser" in names(calls[0])
