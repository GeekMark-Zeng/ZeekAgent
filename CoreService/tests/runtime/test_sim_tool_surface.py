"""The compact model interface must never widen the native execution view."""

import json

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, names, replies


async def test_sim_first_view_combines_development_tools_without_loading_specialists(
    execution, tmp_path
):
    session = await workspace_session(execution, tmp_path / "project")
    (first,) = await execute(execution, session, mode="sim")
    assert names(first) == {"read", "write", "edit", "run", "search_tools"}
    schemas = {t["function"]["name"]: t["function"]["parameters"] for t in first["tools"]}
    assert {"directory", "path"} <= schemas["read"]["properties"].keys()
    assert (
        not {"write_paths", "sandbox_permissions", "network_targets"}
        & schemas["run"]["properties"].keys()
    )


async def test_compact_roundtrip_keeps_exact_native_edit_and_result_pairing(execution, tmp_path):
    from zeekagent.modules.storage.internal.persistence.blobs import content_digest

    session = await workspace_session(execution, tmp_path / "project")
    path = "note.md"
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [("read", {"directory": "."})],
            [("write", {"path": path, "content": "red"})],
            [
                (
                    "edit",
                    {
                        "path": path,
                        "expected_digest": content_digest(b"red"),
                        "edits": [{"old_text": "red", "new_text": "blue"}],
                    },
                )
            ],
            [("read", {"path": path})],
        ],
    )
    listing, created, edited, content = replies(calls[-1])
    assert "file.txt" in str(listing)
    assert created["status"] == edited["status"] == "succeeded"
    assert content["text"] == "blue"
    history = [c["function"] for m in calls[-1]["messages"] for c in m.get("tool_calls", [])]
    assert [f["name"] for f in history] == ["read", "write", "edit", "read"]
    assert json.loads(history[0]["arguments"]) == {"directory": "."}


@pytest.mark.parametrize(
    "name,args",
    [
        ("run", {"target": "workspace", "program": "python", "argv": ["-c", "print(1)"]}),
        ("run", {"target": "invalid", "program": "python", "argv": ["-c", "print(1)"]}),
        ("read", {"path": "file.txt", "directory": "."}),
        ("read", {"artifact_id": "unoffered"}),
        ("run_shell", {"program": "python", "argv": ["-c", "print(1)"]}),
        ("write_file", {"path": "hidden", "content": "no"}),
    ],
)
async def test_unoffered_routes_cannot_be_guessed(execution, tmp_path, name, args):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(execution, session, mode="sim", actions=[[(name, args)]])
    assert replies(calls[-1])[-1]["executed"] is False


async def test_run_validation_produces_an_owned_receipt_readable_by_alias(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    args = {"program": "python", "argv": ["-c", "print(93)"], "input_paths": ["file.txt"]}

    def read_stdout(payload):
        receipt = replies(payload)[-1]
        return [("read", {"artifact_id": receipt["stdout_artifact_id"]})]

    calls = await execute(execution, session, mode="sim", actions=[[("run", args)], read_stdout])
    receipt, content = replies(calls[-1])
    assert receipt["execution_scope"] == "readonly_snapshot" and receipt["exit_code"] == 0
    assert (
        content["artifact_id"] == receipt["stdout_artifact_id"] and content["text"].strip() == "93"
    )


async def test_compact_tool_help_is_limited_to_the_advertised_run_routes(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    query = ("search_tools", {"query": "run", "include_schema": True})

    def open_preview(payload):
        preview = replies(payload)[-1]
        if "artifact_id" in preview:
            return [("read", {"artifact_id": preview["artifact_id"]})]
        return [("read", {"path": "file.txt"})]

    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [query],
            [("search_tools", {"query": "run_shell", "load": True})],
            [query],
            open_preview,
        ],
    )
    before, loaded, after, detail = replies(calls[-1])
    assert len(before["matches"]) == 1
    assert before["matches"][0]["name"] == "run"
    assert "write_paths" not in before["matches"][0]["parameters"]["properties"]
    assert loaded["loaded"] == ["run_shell"] and "workspace" in loaded["message"]
    if "artifact_id" in after:
        assert detail["artifact_id"] == after["artifact_id"]
        after = json.loads(detail["text"])
    assert after["matches"][0]["parameters"]["properties"]["target"]["enum"] == [
        "validation",
        "workspace",
    ]


async def test_validation_never_falls_back_to_a_loaded_shell(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    args = {"program": "python", "argv": ["-c", "print(12)"], "input_paths": ["file.txt"]}
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [
                ("search_tools", {"query": "run_shell", "load": True}),
                ("run", {**args, "target": "workspace", "write_paths": []}),
            ],
            [("run", args)],
            [("run", {**args, "target": "workspace", "write_paths": []})],
        ],
    )
    _, denied, checked, scoped = replies(calls[-1])
    assert denied["executed"] is False
    assert checked["execution_scope"] == "readonly_snapshot"
    assert scoped["exit_code"] == 0 and scoped["execution_scope"] != "readonly_snapshot"


async def test_bad_selector_suggests_only_the_available_read_entry(execution, tmp_path):
    session = await workspace_session(execution, tmp_path / "project")
    calls = await execute(
        execution, session, mode="sim", actions=[[("read", {"directory": ".", "path": "file.txt"})]]
    )
    error = replies(calls[-1])[-1]
    assert (
        error["executed"] is False
        and "directory" in error["message"]
        and "path" in error["message"]
    )
    assert "artifact_id" not in error["message"]


@pytest.mark.parametrize("kind", ["tool_use", "tool_call", "function_call", "chat"])
def test_native_envelopes_round_trip_without_rewriting_evidence(kind):
    from langchain_core.messages import AIMessage

    from zeekagent.modules.agent.internal.harnesses.sim_interface import (
        native_message,
        public_history,
    )

    args = {"directory": "run_shell"}
    call = {"name": "read", "args": args, "id": "visible"}
    message = AIMessage(content="", tool_calls=[call])
    if kind == "chat":
        message.additional_kwargs["tool_calls"] = [
            {"id": "visible", "function": {"name": "read", "arguments": json.dumps(args)}}
        ]
    elif kind == "function_call":
        message.content = [
            {"type": kind, "call_id": "visible", "name": "read", "arguments": json.dumps(args)}
        ]
    else:
        message.content = [
            {
                "type": kind,
                "id": "visible",
                "name": "read",
                "input" if kind == "tool_use" else "args": args,
            }
        ]
    original = message.model_dump()
    native = native_message(message, {"read": ("list_directory", "read_file")})
    for row, name, data in [
        (native, "list_directory", {"path": "run_shell"}),
        (public_history([native])[0], "read", args),
    ]:
        assert row.tool_calls[0]["name"] == name and row.tool_calls[0]["args"] == data
        envelope = (
            row.additional_kwargs["tool_calls"][0]["function"] if kind == "chat" else row.content[0]
        )
        assert envelope["name"] == name
        if kind in ("chat", "function_call"):
            assert json.loads(envelope["arguments"]) == data
        else:
            assert envelope["input" if kind == "tool_use" else "args"] == data
    assert message.model_dump() == original
