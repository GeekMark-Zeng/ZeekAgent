"""Follow-up reviewers can distinguish observed unchanged inputs from fresh source evidence."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import document_decision, json_stream
from tests.runtime.test_verification_delta import trees
from tests.runtime.test_verification_graph import document_report, report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.adapters.engines.langgraph.verification.verification_delta import review_context
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest


async def test_large_delta_preview_keeps_the_file_inventory_and_untruncated_findings(
    execution, tmp_path, monkeypatch
):
    store, before, after = trees(tmp_path / "blobs", {}, {"big.js": b"value\n" * 8000})
    from zeekagent.adapters.engines.langgraph.verification import (
        verification_delta as verification_delta,
    )

    monkeypatch.setattr(
        verification_delta.PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after])
    )
    publish = AsyncMock(return_value=SimpleNamespace(id="full-delta", digest="artifact-digest"))
    monkeypatch.setattr(verification_delta, "publish_context_artifact", publish)
    parent = SimpleNamespace(
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        journal=execution[1].journal,
        settings=execution[1].settings,
        run=SimpleNamespace(),
        observer=SimpleNamespace(invocation_id="review-owner"),
    )
    previous = {**report("failed"), "findings": ["The guard permits an invalid state."]}
    value = json.loads(
        await review_context(
            parent,
            {"snapshot_id": "before", "digest": "a", "capture_config_digest": "policy"},
            {"snapshot_id": "after", "digest": "b", "capture_config_digest": "policy"},
            previous_report=previous,
            max_inline_chars=6000,
        )
    )
    assert value["preview_only"] is True
    assert value["delta"]["files"][0]["path"] == "big.js"
    assert value["delta"]["files"][0]["omitted_reason"] == "artifact_patch"
    assert "patch" not in value["delta"]["files"][0]
    assert value["previous_report"]["findings"] == previous["findings"]
    assert value["previous_report_is_current_pass"] is False
    assert value["delta"]["complete"] is False
    assert value["review_plan"]["full_source_paths"] == []
    full = json.loads(publish.call_args.args[4].decode())
    assert full["delta"]["files"][0]["patch"].count("+value") == 8000
    assert full["previous_report"] == previous
    assert full["review_plan"]["full_source_paths"] == ["big.js"]


async def test_review_plan_distinguishes_full_additions_from_modified_and_omitted_inputs(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.verification import (
        verification_delta as verification_delta,
    )

    store, before, after = trees(
        tmp_path / "blobs",
        {"changed.js": b"old\n"},
        {"changed.js": b"new\n", "added.js": b"complete\n", "asset.bin": b"\x00binary"},
    )
    monkeypatch.setattr(
        verification_delta.PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after])
    )
    parent = SimpleNamespace(mutations=SimpleNamespace(writes=SimpleNamespace(store=store)))
    current = {"snapshot_id": "after", "digest": "b", "capture_config_digest": "policy"}
    value = json.loads(
        await review_context(
            parent,
            {"snapshot_id": "before", "digest": "a", "capture_config_digest": "policy"},
            current,
        )
    )
    assert value["review_plan"]["full_source_paths"] == ["added.js"]
    assert value["delta"]["complete"] is False
    assert verification_delta.review_evidence(value, current) == ([], None)


async def test_followup_indexes_only_complete_observed_byte_matched_sources(execution, tmp_path):
    execution[1].settings.working_copies.include = [
        "file.txt",
        "guide.md",
        "stable.md",
        "changed.md",
        "partial.md",
    ]
    session = await configure(execution, tmp_path, max_repairs=1)
    review_calls = 0
    implemented = repaired = False

    async def respond(payload):
        nonlocal implemented, repaired, review_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            review_calls += 1
            if review_calls == 1:
                return tool_stream(
                    [
                        ("list_directory", {"path": "."}),
                        ("read_file", {"path": "file.txt"}),
                        ("read_file", {"path": "stable.md"}),
                        ("read_file", {"path": "changed.md"}),
                        ("read_file", {"path": "partial.md", "max_lines": 1}),
                    ]
                )
            value = document_report(
                "failed" if review_calls == 2 else "passed", dependencies=["guide.md"]
            )
            value["findings"] = ["The guard needs repair."] if review_calls == 2 else []
            return json_stream(value)
        if not implemented:
            implemented = True
            return tool_stream(
                [
                    # An unchanged shared input is admitted by its owner's actual read.
                    ("read_file", {"path": "file.txt"}),
                    *[
                        ("write_file", {"path": path, "content": body})
                        for path, body in [
                            ("guide.md", "old guard\n"),
                            ("stable.md", "stable\n"),
                            ("changed.md", "old\n"),
                            ("partial.md", "first\nsecond\n"),
                        ]
                    ],
                ]
            )
        if review_calls == 2 and not repaired:
            repaired = True
            return tool_stream(
                [
                    ("write_file", {"path": path, "content": body, "expected_digest": old})
                    for path, body, old in [
                        ("guide.md", "new guard\n", content_digest(b"old guard\n")),
                        ("changed.md", "new\n", content_digest(b"old\n")),
                    ]
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    contexts = [json.loads(task.contract.context) for task in tasks]
    followup = next(value for value in contexts if value["review_mode"] == "follow_up")
    sources = followup["unchanged_prior_sources"]
    assert {value["path"] for value in sources} == {"file.txt", "stable.md"}
    assert all(value["complete"] is True for value in sources)
    assert {value["path"]: value["line_count"] for value in sources} == {
        "file.txt": 1,
        "stable.md": 1,
    }
    assert {value["digest"] for value in sources} == {
        content_digest(b"copy content"),
        content_digest(b"stable\n"),
    }
    assert followup["previous_report_is_current_pass"] is False
    assert followup["review_plan"]["focus_paths"] == ["changed.md", "guide.md"]


async def test_followup_combines_observed_pages_but_rejects_gaps(execution, tmp_path):
    execution[1].settings.working_copies.include = ["file.txt", "guard.md", "paged.md", "gap.md"]
    session = await configure(execution, tmp_path, max_repairs=1)
    calls = 0
    implemented = repaired = False

    async def respond(payload):
        nonlocal calls, implemented, repaired
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            calls += 1
            if calls <= 2:
                return (
                    tool_stream(
                        [
                            (
                                "read_file",
                                {
                                    "path": "paged.md",
                                    "start_line": 1 if calls == 1 else 150,
                                    "max_lines": 200,
                                },
                            ),
                            (
                                "read_file",
                                {
                                    "path": "gap.md",
                                    "start_line": 1 if calls == 1 else 202,
                                    "max_lines": 200,
                                },
                            ),
                        ]
                    )
                    .replace("call_0", f"paged_{calls}")
                    .replace("call_1", f"gap_{calls}")
                )
            result = document_report(
                "failed" if calls == 3 else "passed", dependencies=["guard.md"]
            )
            result["findings"] = ["The guard needs repair."] if calls == 3 else []
            return json_stream(result)
        if not implemented:
            implemented = True
            return tool_stream(
                [
                    ("write_file", {"path": name, "content": body})
                    for name, body in [
                        ("guard.md", "old\n"),
                        ("paged.md", "stable source\n" * 300),
                        ("gap.md", "stable source\n" * 300),
                    ]
                ]
            )
        if calls == 3 and not repaired:
            repaired = True
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "guard.md",
                            "content": "fixed\n",
                            "expected_digest": content_digest(b"old\n"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    followup = next(
        json.loads(task.contract.context)
        for task in tasks
        if json.loads(task.contract.context)["review_mode"] == "follow_up"
    )
    assert followup["unchanged_prior_sources"] == [
        {
            "path": "paged.md",
            "digest": content_digest(b"stable source\n" * 300),
            "complete": True,
            "line_count": 300,
        }
    ]
    assert followup["previous_report_is_current_pass"] is False


@pytest.mark.parametrize("changed", ["requirements", "capture_policy"])
async def test_changed_requirements_or_capture_policy_require_fresh_scope(
    tmp_path, monkeypatch, changed
):
    from zeekagent.adapters.engines.langgraph.verification import (
        verification_delta as verification_delta,
    )

    store, before, after = trees(tmp_path / "blobs", {"a.md": b"old"}, {"a.md": b"new"})
    monkeypatch.setattr(
        verification_delta.PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after])
    )
    parent = SimpleNamespace(mutations=SimpleNamespace(writes=SimpleNamespace(store=store)))
    value = json.loads(
        await review_context(
            parent,
            {"snapshot_id": "before", "digest": "a", "capture_config_digest": "policy"},
            {
                "snapshot_id": "after",
                "digest": "b",
                "capture_config_digest": "new-policy" if changed == "capture_policy" else "policy",
            },
            previous_report=report(),
            previous_invocation_id="previous-review",
            same_requirements=changed != "requirements",
        )
    )
    assert value["unchanged_prior_sources"] == []
    assert value["review_plan"]["coverage_mode"] == "fresh_assigned_scope"
    assert value["previous_report_is_current_pass"] is False


async def test_model_read_projection_keeps_original_tool_history(execution, tmp_path):
    execution[1].settings.working_copies.include = ["file.txt", "guide.md"]
    session = await configure(
        execution,
        tmp_path,
    )
    source = "Reviewed guard and requirements.\n" * 100
    calls = 0
    implemented = False

    async def respond(payload):
        nonlocal calls, implemented
        if schema_name(payload) == "IntentDecision":
            return json_stream(document_decision())
        if schema_name(payload) == "VerificationReport":
            calls += 1
            if calls < 3:
                # Distinct provider IDs make a retained tool result unambiguous.
                return tool_stream([("read_file", {"path": "guide.md"})]).replace(
                    "call_0", f"read_{calls}"
                )
            results = [json.loads(m["content"]) for m in payload["messages"] if m["role"] == "tool"]
            assert len(results) == 2
            assert sum(value.get("text") == source for value in results) == 1
            assert "retained_read_tool_call_id" in results[0]
            return json_stream(document_report(dependencies=["guide.md"]))
        if not implemented:
            implemented = True
            return tool_stream([("write_file", {"path": "guide.md", "content": source})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    verify = next(phase for phase in run.phases if phase.phase == "verify")
    assert verify.details["reports"]["review"]["report"]["status"] == "passed"
    records = await HistoryService(execution[0].database).list_messages(
        session,
        invocation_id=verify.details["reports"]["review"]["invocation_id"],
        role="tool",
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    reads = [
        json.loads(block["text"])
        for message in records.items
        for block in message["content_blocks"]
        if block.get("tool_name") == "read_file"
    ]
    assert len(reads) == 2
    assert all(value["text"] == source for value in reads)
