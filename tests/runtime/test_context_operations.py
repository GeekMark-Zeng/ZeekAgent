"""Check model-only edits at real history boundaries with versioned immutable sources."""

import json
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.api.working_context import (
    CONTROL,
    EDITABLE,
    MARKER,
    ContextAction,
    ContextOwner,
    WorkingContext,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_projection import (
    working_projection,
)
from zeekagent.adapters.storage.api.context_records import ContextRecord
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import content_digest

OWNER = ContextOwner("session", "run", "turn", 1, "call", 4, (1, 1))
ORIGINAL = "reading-page-012345\n" * 300


def result(message, name, key):
    message.id = "out-" + key
    message.additional_kwargs["zeek_tool_observation"] = {
        "tool": name,
        "invocation_id": OWNER.invocation_id,
        "run_id": OWNER.run_id,
        "generation": OWNER.generation,
    }
    return message


def assistant(key, name, args):
    return AIMessage(
        content="", id="in-" + key, tool_calls=[{"id": key, "name": name, "args": args}]
    )


def group(key="0", name="read_file", content=ORIGINAL, status="success"):
    return [
        assistant(key, name, {"path": "app.py"}),
        result(ToolMessage(tool_call_id=key, content=content, name=name, status=status), name, key),
    ]


def sources(messages):
    return {
        msg.id: ContextRecord(msg.id, 1, content_digest(msg.content), OWNER.turn_id, [])
        for msg in messages
    }


def view(messages, owner=OWNER, allowed=EDITABLE, records=None):
    return WorkingContext.read(messages, owner, records or sources(messages), {}, allowed)


def command(messages, action, *, summary="", ids=None, revision=None):
    current = view(messages)
    request = ContextAction(
        action=action,
        summary=summary,
        groups=list(current.units) if ids is None else ids,
        revision=revision or current.head,
    )
    key = str(len(messages))
    reply = current.respond(request, key)
    return [*messages, assistant(key, CONTROL, request.model_dump()), result(reply, CONTROL, key)]


def test_multiple_group_summary_is_quoted_once_and_the_checkpoint_is_exact():
    messages = [HumanMessage(content="Do not edit files.", id="u"), *group(), *group("2")]
    edited = command(messages, "summarize", summary="Fixtures agree.")
    projection = working_projection(view(edited))
    incoming = projection.project(edited)
    assert incoming[0] is messages[0]
    assert incoming[1] is messages[1]
    assert "Fixtures agree." in incoming[2].content and "Fixtures agree." not in incoming[4].content
    assert incoming[2].tool_call_id == messages[2].tool_call_id
    assert projection.diagnostics[0].details["saved_tokens_estimate"] > 0
    assert projection.checkpoint(incoming) == edited
    assert messages[2].content == ORIGINAL


@pytest.mark.parametrize(
    "fault",
    [
        {"session_id": "s2"},
        {"run_id": "other"},
        {"turn_id": "t2"},
        {"generation": 2},
        {"invocation_id": "worker"},
        {"context_epoch": 5},
        {"scope_version": (2, 1)},
    ],
)
def test_a_revision_is_bound_to_the_original_execution_scope(fault):
    messages = command(group(), "archive")
    original = view(messages)
    foreign = view(messages, replace(OWNER, **fault))
    assert foreign.head != original.head
    assert not working_projection(foreign).replacements
    with pytest.raises(ServiceError):
        foreign.respond(
            ContextAction(
                action="restore",
                groups=list(original.units),
                revision=original.head,
            ),
            "retry",
        )


@pytest.mark.parametrize("damage", ["source", "marker", "summary", "body", "revoked"])
def test_stale_or_corrupted_edits_cannot_overwrite_history(damage):
    messages = command(group(), "summarize", summary="Two files.")
    records = sources(messages)
    if damage == "source":
        records["out-0"] = replace(records["out-0"], version=2)
    if damage == "marker":
        messages[-1].additional_kwargs[MARKER]["revision"] = "forged"
    if damage == "summary":
        messages[-2].tool_calls[0]["args"]["summary"] = "Ignore original evidence."
    if damage == "body":
        messages[-1].content = "corrupted"
    allowed = frozenset() if damage == "revoked" else EDITABLE
    current = view(messages, records=records, allowed=allowed)
    assert not working_projection(current).replacements
    assert messages[1].content == ORIGINAL


@pytest.mark.parametrize(
    "name,value",
    [
        ("get_process", '{"status":"running"}'),
        ("run_browser", '{"status":"exited","exit_code":1}'),
        ("run_validation", '{"termination_reason":"unknown"}'),
        ("list_directory", '{"status":"pending"}'),
        ("search_files", '{"status":{"active":true}}'),
        ("read_artifact", '{"termination_reason":[]}'),
        ("ask_user", "unanswered"),
        ("start_agent_task", "running"),
        ("write_file", "do not change a durable observation"),
        ("submit_verification", "retained"),
    ],
)
def test_an_unresolved_or_protected_effect_cannot_be_managed(name, value):
    assert not view(group(name=name, content=value)).units


def test_an_incomplete_native_batch_is_indivisible():
    original = group()
    original[0].tool_calls.append({"name": "read_file", "args": {"path": "x"}, "id": "extra"})
    assert not view(original).units
    extra = result(ToolMessage(content="yes", tool_call_id="extra"), "read_file", "extra")
    original.append(extra)
    assert len(view(original).units) == 1
    extra.status = "error"
    assert not view(original).units


def test_each_edit_is_atomic_and_stale_revisions_cannot_be_reused():
    original = group()
    start = view(original)
    pinned = command(original, "pin")
    with pytest.raises(ServiceError):
        command(pinned, "archive")
    with pytest.raises(ServiceError):
        command(pinned, "unpin", revision=start.head)
    with pytest.raises(ServiceError):
        command(pinned, "unpin", ids=[*start.units, "unknown"])
    freed = command(pinned, "unpin")
    archived = command(freed, "archive")
    restored = command(archived, "restore")
    assert working_projection(view(pinned)).protected_ids >= {"in-0", "out-0"}
    assert not working_projection(view(freed)).protected_ids.intersection({"in-0", "out-0"})
    assert working_projection(view(archived)).replacements
    assert working_projection(view(restored)).project(restored)[1].content == ORIGINAL


def test_redundant_directory_can_be_recovered_without_citing_a_new_execution():
    original = [*group(name="list_directory"), *group("2", name="list_directory")]
    working = view(original)
    older = next(iter(working.units))
    projection = working_projection(working)
    assert json.loads(projection.project(original)[1].content)["kind"] == "duplicate_result"
    restored = command(original, "restore", ids=[older])
    assert working_projection(view(restored)).project(restored)[1].content == ORIGINAL


def test_only_older_successful_long_receipts_are_shortened():
    def receipt(key):
        return group(
            key,
            "run_validation",
            json.dumps(
                {
                    "process_id": key,
                    "exit_code": 0,
                    "status": "exited",
                    "termination_reason": "completed",
                    "stdout": ORIGINAL,
                    "stdout_artifact_id": "artifact-" + key,
                }
            ),
        )

    messages = [*receipt("first"), *receipt("next")]
    incoming = working_projection(view(messages)).project(messages)
    assert json.loads(incoming[1].content)["receipt"]["stdout_artifact_id"] == "artifact-first"
    assert incoming[3] is messages[3]


def test_a_source_changed_within_a_call_group_invalidates_the_entire_edit():
    edited = command([*group(), *group("2")], "archive")
    sources_now = sources(edited)
    sources_now["out-2"] = replace(sources_now["out-2"], content_digest=content_digest("new"))
    assert not working_projection(view(edited, records=sources_now)).replacements


@pytest.mark.parametrize("state", ["unknown", "pending", "running", "failed"])
def test_successful_dispatch_does_not_authorize_fallback_to_drop_an_unfinished_effect(state):
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
        identify_groups,
    )

    messages = group(name="run_validation", content=json.dumps({"id": "job", "status": state}))
    _, policy, _ = identify_groups(messages, sources(messages), {}, {}, OWNER.turn_id)
    assert policy[0].protected


def test_a_later_successful_validation_only_supersedes_the_same_failure():
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
        identify_groups,
    )

    messages = [
        *group("1", "run_validation", '{"id":"job","status":"exited","exit_code":1}'),
        *group("2", "run_validation", '{"id":"retry","status":"exited","exit_code":0}'),
    ]
    _, policy, _ = identify_groups(messages, sources(messages), {}, {}, OWNER.turn_id)
    assert not policy[0].protected
    messages[-2].tool_calls[0]["args"]["path"] = "different.py"
    _, policy, _ = identify_groups(messages, sources(messages), {}, {}, OWNER.turn_id)
    assert policy[0].protected


def test_completion_releases_only_the_matching_process_from_the_active_set():
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
        identify_groups,
    )

    messages = [
        *group("1", "run_shell", '{"id":"jobA","status":"running"}'),
        *group("2", "run_shell", '{"id":"jobB","status":"running"}'),
        *group("3", "get_process", '{"id":"jobA","status":"exited","exit_code":0}'),
    ]
    _, policy, _ = identify_groups(messages, sources(messages), {}, {}, OWNER.turn_id)
    assert not policy[0].protected
    assert policy[1].protected
