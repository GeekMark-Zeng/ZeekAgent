"""Exercise digest transcription, stale observations and path boundaries on native workspaces."""

import json
from itertools import count

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies


@pytest.fixture(autouse=True)
def distinct_call_ids(monkeypatch):
    from tests.runtime import test_harness_tools

    turn = count()
    generate = test_harness_tools.tool_stream

    def unique(actions):
        return generate(actions).replace('"call_', f'"call_{next(turn)}_')

    monkeypatch.setattr(test_harness_tools, "tool_stream", unique)


@pytest.mark.parametrize("source", ["write", "read", "edit"])
async def test_sim_version_from_a_real_receipt_binds_to_the_exact_native_digest(
    execution, tmp_path, source
):
    from jsonschema import Draft202012Validator

    session = await workspace_session(execution, tmp_path / "project")
    path = "README.md"
    arguments = []

    def use_reference(payload):
        row = replies(payload)[-1]
        assert row["path"] == path and row["digest"].startswith("sha256:")
        short = row.get("revision_ref")
        args = {"path": path, "expected_digest": short or row["digest"][:-3]}
        if source == "edit":
            name = "write"
            args.update(content="green")
        else:
            name = "edit"
            args.update(edits=[{"old_text": "red", "new_text": "blue"}])
        tool = next(t["function"] for t in payload["tools"] if t["function"]["name"] == name)
        arguments.append((row["digest"], tool["parameters"], args))
        return [(name, args)]

    actions = [[("write", {"path": path, "content": "red"})]]
    if source == "read":
        actions.append([("read", {"path": path})])
    if source == "edit":

        def prepare(payload):
            return [
                (
                    "edit",
                    {
                        "path": path,
                        "expected_digest": replies(payload)[-1]["digest"],
                        "edits": [{"old_text": "red", "new_text": "orange"}],
                    },
                )
            ]

        actions.append(prepare)
    calls = await execute(
        execution,
        session,
        mode="sim",
        actions=[*actions, use_reference, [("read", {"path": path})]],
    )
    digest, schema, args = arguments[0]
    assert len(args["expected_digest"]) < 24, "No compact reference on an observed local revision"
    Draft202012Validator(schema).validate(args)
    saved = [c["function"] for m in calls[-1]["messages"] for c in m.get("tool_calls", [])]
    assert json.loads(saved[-2]["arguments"])["expected_digest"] == digest
    assert replies(calls[-1])[-1]["text"] == ("green" if source == "edit" else "blue")


async def test_sim_refreshes_the_directory_after_tools_without_changing_earlier_instructions(
    execution, tmp_path
):
    from tests.runtime.test_skills import system_text
    from zeekagent.adapters.storage.internal.application.contexts import ContextService

    session = await workspace_session(execution, tmp_path / "project")
    _, first, second = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [("write", {"path": "one.md", "content": "A"})],
            [("write", {"path": "two.md", "content": "B"})],
        ],
    )
    assert system_text(first) == system_text(second)
    assert "two.md" not in str(first["messages"])
    assert "two.md" in str(second["messages"][-1]["content"])
    assert str(second["messages"]).count("Observed project facts") == 1
    assert first["messages"][:-1] == second["messages"][: len(first["messages"]) - 1]
    context = await ContextService(execution[0].database).get(session_id=session)
    brief = next(item for item in context.diagnostics if item.code == "project_brief")
    assert {"one.md", "two.md"} <= {r["path"] for r in brief.details["snapshot"]["root_entries"]}


@pytest.mark.parametrize("mode", ["standard", "sim"])
async def test_model_can_edit_after_reading_back_a_long_visible_write(execution, tmp_path, mode):
    session = await workspace_session(execution, tmp_path / "project")
    original = "intro\r\n" + "body\n" * 320
    write, read, edit = (
        ("write", "read", "edit") if mode == "sim" else ("write_file", "read_file", "edit_file")
    )
    observations = []

    def revise(payload):
        row = replies(payload)[-1]
        observations.append(row)
        return [
            (
                edit,
                {
                    "path": "note.md",
                    "expected_digest": row.get("revision_ref", row["digest"]),
                    "edits": [{"old_text": "intro", "new_text": "revised"}],
                },
            )
        ]

    calls = await execute(
        execution,
        session,
        mode=mode,
        actions=[
            [(write, {"path": "note.md", "content": original})],
            [(read, {"path": "note.md"})],
            revise,
            [(read, {"path": "note.md", "max_lines": 1})],
        ],
    )
    assert replies(calls[-1])[-1]["text"].startswith("revised")
    (row,) = observations
    if mode == "sim":
        assert "text" not in row and "revision_ref" in row
        anchor = row["text_ref"]["tool_call_id"]
        assert any(
            call["id"] == anchor
            and json.loads(call["function"]["arguments"])["content"] == original
            for msg in calls[2]["messages"]
            for call in msg.get("tool_calls", [])
        )
    else:
        assert row["text"] == original


@pytest.mark.parametrize("case", ["file", "stale", "damaged", "malformed-sha"])
async def test_revision_reference_cannot_overwrite_a_different_or_changed_file(
    execution, tmp_path, case
):
    session = await workspace_session(execution, tmp_path / "project")
    src = "one.txt"
    dst = "two.txt" if case == "file" else src
    initial = [[("write", {"path": src, "content": "red"})]]
    if case == "file":
        initial.append([("write", {"path": dst, "content": "red"})])
    if case == "stale":

        def overwrite(payload):
            return [
                (
                    "write",
                    {
                        "path": src,
                        "expected_digest": replies(payload)[0]["digest"],
                        "content": "updated",
                    },
                )
            ]

        initial.append(overwrite)

    def bad_request(payload):
        first = replies(payload)[0]
        version = first["revision_ref"]
        if case == "damaged":
            version += "0"
        if case == "malformed-sha":
            version = first["digest"][:-3]
        return [("write", {"path": dst, "expected_digest": version, "content": "overwritten"})]

    calls = await execute(
        execution, session, mode="sim", actions=[*initial, bad_request, [("read", {"path": dst})]]
    )
    last = [m for m in calls[-1]["messages"] if m["role"] == "tool"][-1]
    assert json.loads(last["content"])["text"] == ("updated" if case == "stale" else "red")


@pytest.mark.parametrize(
    "case",
    ["owner", "generation", "run", "ambiguous", "preview", "outside", "error", "forged", "missing"],
)
def test_only_a_paired_current_native_receipt_can_issue_a_model_reference(case):
    from langchain_core.messages import AIMessage, ToolMessage

    from zeekagent.adapters.engines.langgraph.verification.sim_revisions import project_revisions

    path = "../outside" if case == "outside" else "note.md"
    owner = {"run_id": "run", "generation": 1, "invocation_id": "one", "tool": "read_file"}
    if case == "owner":
        owner["invocation_id"] = "two"
    if case == "generation":
        owner["generation"] = 2
    if case == "run":
        owner["run_id"] = "other"
    data = {"path": path, "digest": "sha256:" + "f" * 64, "text": "ok"}
    if case == "forged":
        data["revision_ref"] = "rev:" + "a" * 16
    reply = ToolMessage(
        content=json.dumps(data),
        name="read_file",
        tool_call_id="id",
        status="error" if case == "error" else "success",
        additional_kwargs={"zeek_tool_observation": owner},
    )
    if case == "preview":
        reply.additional_kwargs["zeek_tool_preview"] = True
    call = AIMessage(
        content="", tool_calls=[{"id": "id", "name": "read_file", "args": {"path": path}}]
    )
    turns = [reply] if case == "missing" else [call, reply]
    if case == "ambiguous":
        turns.append(call)
    messages, refs = project_revisions(turns, "run", 1, "one")
    assert not refs and messages == turns
