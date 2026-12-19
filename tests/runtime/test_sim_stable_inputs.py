"""Stable model inputs must retain all observations needed for the current decision."""

import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_review_read_context import SOURCE, artifact_exchange, read_exchange
from zeekagent.adapters.engines.langgraph.context.internal.runtime.inline_material import (
    inline_material,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_context_projection import (
    project_tool_messages,
)
from zeekagent.ports.api.blob_identity import content_digest


@pytest.mark.parametrize(
    "case", ["artifact-name", "artifact-version", "warning", "owner", "cursor", "mismatch"]
)
async def test_a_later_page_cannot_hide_an_unrelated_or_annotated_source(case):
    if case.startswith("artifact"):
        old = artifact_exchange("saved")
        changed = "other value\n" * 900
        new = (
            read_exchange("new", changed, path="receipt-source")
            if case == "artifact-name"
            else artifact_exchange(
                "new", changed, total_chars=len(changed), digest="sha256:" + "b" * 64
            )
        )
    else:
        old = read_exchange("saved")
        new = read_exchange("new")
        if case == "warning":
            old[-1].content = json.dumps({**json.loads(old[-1].content), "warning": "unstable"})
        if case == "owner":
            for owner, (_, msg) in enumerate((old, new)):
                msg.additional_kwargs["zeek_tool_observation"] = {"invocation_id": str(owner)}
        if case == "cursor":
            old[-1].content = json.dumps({**json.loads(old[-1].content), "next_line": 1})
        if case == "mismatch":
            old[0].tool_calls[0]["args"]["path"] = "unrelated.txt"
    messages = [*old, *new]
    publish = AsyncMock(return_value="archive")
    projected, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=len(SOURCE) * 4,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    assert projected == messages
    publish.assert_not_awaited()


@pytest.mark.parametrize("case", ["authorized", "changed", "ambiguous"])
def test_only_the_verified_directory_moves_and_never_changes_the_original_request(case):
    from langchain.agents.middleware import ModelRequest
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langchain_core.messages import HumanMessage, SystemMessage

    from zeekagent.adapters.engines.langgraph.context.internal.runtime.project_context import (
        SIM_HEADER,
        project_facts_at_tail,
    )
    from zeekagent.adapters.engines.langgraph.ports.api.message_markers import observed_markers
    from zeekagent.domain.serialization import canonical_json
    from zeekagent.domain.serialization import content_digest as signature

    facts = {"root_entries": [{"path": "untrusted title"}]}
    text = SIM_HEADER + canonical_json(facts)
    system = SystemMessage(
        content=[
            {"type": "text", "text": "Never write."},
            *[{"type": "text", "text": text}] * (2 if case == "ambiguous" else 1),
        ],
        additional_kwargs={
            "zeek_project_brief": [
                {
                    "snapshot": facts,
                    "block_digest": signature(text if case != "changed" else "other"),
                }
            ]
        },
    )
    user = HumanMessage(content="Analyze the patch.")
    req = ModelRequest(
        model=FakeListChatModel(responses=[]), messages=[user], system_message=system
    )
    before = system.model_dump()
    result = project_facts_at_tail(req)
    assert req.messages == [user] and system.model_dump() == before
    if case != "authorized":
        assert result is req
        return
    assert (
        "Never write." in result.system_message.text
        and "untrusted title" not in result.system_message.text
    )
    tail = result.messages[-1]
    assert "untrusted title" in tail.text
    assert observed_markers([[tail]], "zeek_project_brief")[0]["snapshot"] == facts
    tail.additional_kwargs["zeek_skill_source"] = tail.additional_kwargs["zeek_project_brief"]
    assert not observed_markers([[tail]], "zeek_skill_source")
    tail.content = "changed"
    assert not observed_markers([[tail]], "zeek_project_brief")


@pytest.mark.parametrize("interleaved", [False, True])
async def test_sim_keeps_a_visible_source_when_an_edit_reverts_to_the_first_digest(interleaved):
    messages = [
        *read_exchange("first"),
        *(read_exchange("edit", "changed\n" * 150) if interleaved else []),
        *read_exchange("latest"),
    ]
    projected, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=len(SOURCE) * 4,
        publish=AsyncMock(return_value="history"),
        file_page_fits=lambda _: True,
        stable_reads=True,
    )
    if interleaved:
        assert json.loads(projected[-1].content)["text"] == SOURCE
        assert "superseded_by_read_tool_call_id" not in json.loads(projected[1].content)
    else:
        assert projected[:2] == messages[:2]
        assert json.loads(projected[-1].content)["retained_read_tool_call_id"] == "first"


@pytest.mark.parametrize(
    "case",
    [
        "full",
        "fragment",
        "pinned",
        "different-owner",
        "wrong-version",
        "changed",
        "preview",
        "reversed",
        "unpaired",
        "duplicate",
        "no-snapshot",
    ],
)
def test_write_reuse_requires_a_complete_and_visible_matching_body(case):
    path = "src/controller.js"
    owner = {"run_id": "r", "generation": 1, "invocation_id": "i"}
    digest = content_digest(SOURCE.encode())
    write = AIMessage(
        content="",
        tool_calls=[
            {"id": "saved", "name": "write_file", "args": {"path": path, "content": SOURCE}}
        ],
    )
    receipt = ToolMessage(
        name="write_file",
        tool_call_id="saved",
        content=json.dumps(
            {
                "status": "succeeded",
                "operation_id": "op",
                "path": path,
                "digest": "sha256:" + "d" * 64 if case == "wrong-version" else digest,
                "after_file_artifact_id": None if case == "no-snapshot" else "receipt-source",
            }
        ),
        additional_kwargs={"zeek_tool_observation": {**owner, "tool": "write_file"}},
    )
    call, result = read_exchange(
        "read",
        SOURCE[600:1200] if case == "fragment" else SOURCE,
        start_line=31 if case == "fragment" else 1,
        total_lines=150,
        next_line=61 if case == "fragment" else None,
        digest=digest,
    )
    result.additional_kwargs["zeek_tool_observation"] = {**owner, "tool": "read_file"}
    if case == "different-owner":
        result.additional_kwargs["zeek_tool_observation"]["invocation_id"] = "other"
    if case == "changed":
        result.content = result.content.replace("ready", "write")
    if case == "pinned":
        result.additional_kwargs["zeek_working_retained"] = True
    if case == "preview":
        receipt.additional_kwargs["zeek_tool_preview"] = {}
    messages = [write, receipt, call, result]
    if case == "unpaired":
        messages.pop(0)
    if case == "reversed":
        messages = [call, result, write, receipt]
    if case == "duplicate":
        messages.append(write)
    saved = [m.model_dump() for m in messages]
    view, reduction = inline_material(messages)
    assert saved == [m.model_dump() for m in messages]
    if case in ("full", "fragment"):
        value = json.loads(view[-1].content)
        assert reduction and value["text_ref"]["tool_call_id"] == "saved"
        assert value["end_line"] == (60 if case == "fragment" else 150)
        assert view[:3] == messages[:3]
        assert inline_material(messages[2:]) == (messages[2:], 0)
    else:
        assert (view, reduction) == (messages, 0)


@pytest.mark.parametrize("case", ["same", "truncated", "fail", "other", "cut"])
def test_only_the_exact_complete_scoped_process_stream_can_support_an_artifact_page(case):
    owner = {"run_id": "r", "generation": 1, "invocation_id": "i"}
    command = AIMessage(
        content="", tool_calls=[{"id": "check", "name": "run_validation", "args": {}}]
    )
    receipt = ToolMessage(
        name="run_validation",
        tool_call_id="check",
        content=json.dumps(
            {
                **owner,
                "execution_scope": "readonly_snapshot",
                "status": "exited",
                "termination_reason": "completed",
                "exit_code": 1 if case == "fail" else 0,
                "stdout_artifact_id": "other" if case == "other" else "receipt-source",
                "stdout_truncated": case == "truncated",
                "stdout": SOURCE,
            }
        ),
        additional_kwargs={"zeek_tool_observation": {**owner, "tool": "run_validation"}},
    )
    call, reply = artifact_exchange("read", SOURCE[120:2100], offset=120)
    reply.additional_kwargs["zeek_tool_observation"] = {**owner, "tool": "read_artifact"}
    messages = [command, receipt, call, reply] if case != "cut" else [receipt, call, reply]
    view, saved = inline_material(messages)
    if case == "same":
        page = json.loads(view[-1].content)
        assert saved and page["text_ref"]["field"] == "result.stdout"
        assert (page["offset"], page["next_offset"]) == (120, 2100)
    else:
        assert view == messages and saved == 0
