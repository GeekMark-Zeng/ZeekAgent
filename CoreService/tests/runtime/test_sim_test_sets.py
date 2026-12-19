"""Test selection is an explicit Sim shortcut, never credit for tests that did not run."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from tests.runtime.test_sim_revisions import distinct_call_ids as distinct_call_ids
from zeekagent.modules.agent.internal.harnesses.sim_interface import native_message, public_history
from zeekagent.modules.agent.internal.verification.sim_revisions import project_revisions
from zeekagent.modules.agent.internal.verification.sim_test_sets import SuiteOffers
from zeekagent.modules.contracts.api.blob_identity import content_digest

PATH = "ledger/test_ledger.py"
SOURCE = """import unittest

class Ledger(unittest.TestCase):
    def test_booking(self):
        self.assertEqual(1 + 1, 2)

    def test_benchmark_seeded_load(self):
        self.assertEqual(sum(range(100)), 4950)
        print("benchmark_count=100")
"""


async def test_sim_can_run_only_correctness_and_then_the_measurement(execution, tmp_path):
    execution[1].settings.working_copies.include = ["file.txt", PATH]
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    (project / "ledger").mkdir()
    offered = {}

    def quick(payload):
        offered.update(replies(payload)[-1].get("test_sets", {}))
        return [("run", {"test_set": offered.get("quick", "missing")})]

    def measure(payload):
        return [("run", {"test_set": offered.get("benchmark", "missing"), "input_paths": [PATH]})]

    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[[("write", {"path": PATH, "content": SOURCE})], quick, measure],
        request="Implement the CLI and check benchmark throughput.",
    )
    assert offered.get("quick") and offered.get("benchmark")
    _, first, second = replies(calls[-1])
    assert first["exit_code"] == second["exit_code"] == 0
    assert "test_booking" in first["stderr"] and "test_benchmark" not in first["stderr"]
    assert "test_benchmark" in second["stderr"] and "test_booking" not in second["stderr"]
    assert "benchmark_count=100" in second["stdout"] and "benchmark_count" not in first["stdout"]
    assert first["execution_scope"] == second["execution_scope"] == "readonly_snapshot"
    saved = [
        json.loads(c["function"]["arguments"])
        for m in calls[-1]["messages"]
        for c in m.get("tool_calls", [])
        if c["function"]["name"] == "run"
    ]
    assert [s["input_paths"] for s in saved] == [["ledger"], [PATH]]
    assert [s["argv"][-1] for s in saved] == [
        "test_ledger.Ledger.test_booking",
        "test_ledger.Ledger.test_benchmark_seeded_load",
    ]
    assert all("test_set" not in s and s["cwd"] == "ledger" for s in saved)


def file_exchange(
    source=SOURCE, *, name="write_file", path=PATH, token="a", owner="one", args=None
):
    call = AIMessage(
        content="",
        tool_calls=[
            {"name": name, "id": token, "args": {"path": path, **(args or {"content": source})}}
        ],
    )
    reply = ToolMessage(
        name=name,
        tool_call_id=token,
        content=json.dumps(
            {
                "status": "succeeded",
                "operation_id": "op-" + token,
                "path": path,
                "digest": content_digest(source.encode()),
            }
        ),
        additional_kwargs={
            "zeek_tool_observation": {
                "tool": name,
                "run_id": "run",
                "generation": 1,
                "invocation_id": owner,
            }
        },
    )
    return [call, reply]


def projected(messages):
    offers = SuiteOffers()
    view, _ = project_revisions(messages, "run", 1, "one", suites=offers)
    return list(view), offers.commands()


def test_edit_replaces_the_shortcut_and_saved_command_needs_no_planner_on_restore():
    messages = file_exchange()
    first, old = projected(messages)
    original = json.loads(first[1].text)["test_sets"]["quick"]
    messages.extend(
        file_exchange(
            SOURCE.replace("test_booking", "test_relaunch"),
            name="edit_file",
            token="b",
            args={
                "edits": [{"old_text": "test_booking", "new_text": "test_relaunch"}],
                "expected_digest": content_digest(SOURCE.encode()),
            },
        )
    )
    current, issued = projected(messages)
    assert current[1] == first[1] and original in old and original not in issued
    updated = json.loads(current[-1].text)["test_sets"]["quick"]
    routes = {"run": ("run_validation",)}
    call = AIMessage(
        content="", tool_calls=[{"name": "run", "args": {"test_set": updated}, "id": "quick"}]
    )
    saved = native_message(call, routes, suites=issued)
    assert saved.tool_calls[0]["args"]["argv"][-1].endswith("test_relaunch")
    assert native_message(public_history([saved])[0], routes).tool_calls == saved.tool_calls
    assert all("test_sets" not in m.text for m in messages)


@pytest.mark.parametrize(
    "case",
    [
        "wrong_owner",
        "preview",
        "mismatch",
        "duplicate",
        "root",
        "dynamic",
        "invalid",
        "ordinary",
        "only_bench",
    ],
)
def test_unobserved_or_ambiguous_tests_never_offer_a_split(case):
    source = SOURCE
    if case == "dynamic":
        source += "\ndef load_tests(loader, tests, pattern): return tests\n"
    if case == "invalid":
        source += "\ndef broken("
    if case == "ordinary":
        source = source.replace("test_benchmark_seeded_load", "test_sequential")
    if case == "only_bench":
        source = source.replace("test_booking", "test_other_throughput")
    messages = file_exchange(
        source,
        owner="two" if case == "wrong_owner" else "one",
        path="test_ledger.py" if case == "root" else PATH,
    )
    if case == "preview":
        messages[1].additional_kwargs["zeek_tool_preview"] = True
    if case == "mismatch":
        messages[0].tool_calls[0]["args"]["content"] += "\n"
    if case == "duplicate":
        messages.append(messages[0])
    _, issued = projected(messages)
    assert not issued


@pytest.mark.parametrize(
    "changes",
    [
        {"target": "workspace"},
        {"program": "node"},
        {"cwd": "other"},
        {"argv": ["-c", "pass"]},
        {"command": "cmd"},
        {"write_paths": ["other"]},
        {"test_set": "made-up"},
    ],
)
def test_test_selection_rejects_other_modes_and_extra_execution_arguments(changes):
    view, issued = projected(file_exchange())
    code = json.loads(view[-1].text)["test_sets"]["benchmark"]
    proposed = AIMessage(
        content="",
        tool_calls=[{"name": "run", "args": {"test_set": code, **changes}, "id": "case"}],
    )
    native = native_message(proposed, {"run": ("run_validation", "run_shell")}, suites=issued)
    assert native.tool_calls[0]["name"] not in ("run_validation", "run_shell")


@pytest.mark.parametrize("paths, warn", [(["ledger"], True), ([PATH], False)])
def test_a_readme_write_flags_only_an_overlapping_successful_input(paths, warn):
    source = file_exchange()
    marker = {"tool": "run_validation", "run_id": "run", "generation": 1, "invocation_id": "one"}
    call = AIMessage(
        content="",
        tool_calls=[{"id": "test", "name": "run_validation", "args": {"input_paths": paths}}],
    )
    reply = ToolMessage(
        content="{}",
        name="run_validation",
        tool_call_id="test",
        additional_kwargs={
            "zeek_tool_observation": marker,
            "zeek_assertions": {
                "owner": "one",
                "references": {
                    "E1234567890ab": {
                        "process_id": "p",
                        "test_path": PATH,
                        "test_name": "test_booking",
                    }
                },
            },
        },
    )
    written = file_exchange("docs", path="ledger/README.md", token="docs")
    view, _ = projected([*source, call, reply, *written])
    row = json.loads(view[-1].text)
    assert row.get("check_changed_inputs", []) == (["p"] if warn else [])
    assert "check_changed_inputs" not in written[-1].text


@pytest.mark.parametrize(
    "tool,arguments,kept",
    [
        ("delete_file", {"path": PATH}, False),
        ("delete_directory", {"path": "ledger"}, False),
        ("delete_directory", {"path": "ledger-archive"}, True),
        ("write_file", {"path": PATH}, False),
        ("edit_file", {"path": PATH}, False),
        ("run_shell", {}, False),
        ("run_shell", {"write_paths": [PATH]}, False),
        ("run_shell", {"write_paths": []}, True),
        ("run_shell", {"write_paths": ["ledger/notes.md"]}, True),
    ],
)
def test_a_later_effect_cannot_reuse_selectors_after_losing_the_test_body(tool, arguments, kept):
    initial = file_exchange()
    first, issued = projected(initial)
    call = AIMessage(content="", tool_calls=[{"id": "next", "name": tool, "args": arguments}])
    receipt = ToolMessage(
        name=tool,
        tool_call_id="next",
        content="{}",
        additional_kwargs={
            "zeek_tool_observation": {
                "tool": tool,
                "run_id": "run",
                "generation": 1,
                "invocation_id": "one",
            },
            "zeek_tool_preview": {"truncated": True},
        },
    )
    current, available = projected([*initial, call, receipt])
    assert current[:2] == first
    assert available == (issued if kept else {})


def test_only_a_verified_replacement_can_issue_selectors_after_an_unknown_write():
    initial = file_exchange()
    old = projected(initial)[1]
    removed = file_exchange(name="delete_file", token="b")
    edit = file_exchange(
        SOURCE.replace("test_booking", "test_update"),
        name="edit_file",
        token="c",
        args={
            "edits": [{"old_text": "test_booking", "new_text": "test_update"}],
            "expected_digest": content_digest(SOURCE.encode()),
        },
    )
    hidden = [*initial, *removed, *edit]
    assert not projected(hidden)[1]
    read = file_exchange(SOURCE.replace("test_booking", "test_update"), name="read_file", token="d")
    row = json.loads(read[-1].content)
    read[-1].content = json.dumps(
        {**row, "start_line": 1, "text": SOURCE.replace("test_booking", "test_update")}
    )
    _, current = projected([*hidden, *read])
    assert current and current.keys().isdisjoint(old)
