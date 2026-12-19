"""A current catalog and old test transcripts must never look equally citable."""

import json
from copy import deepcopy

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_evidence_index import PID, SNAPSHOT, command
from zeekagent.adapters.engines.langgraph.context.api.report_context import report_context
from zeekagent.domain.serialization import canonical_json, content_digest


def pair():
    marker = {
        "tool": "run_validation",
        "run_id": "run-one",
        "generation": 1,
        "invocation_id": "main",
    }
    source = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "call",
                "name": "run_validation",
                "args": {
                    "program": "python",
                    "argv": ["-B", "-m", "unittest", "-v", "test_ledger"],
                    "input_paths": ["ledger.py", "test_ledger.py"],
                },
            }
        ],
    )
    row = command()
    row.pop("snapshot_digest")
    row.pop("closed_input_paths")
    row.pop("capture_config_digest")
    row.update(
        process_id=PID,
        generation=1,
        operation_id="operation",
        validation_snapshot_id="original",
        validation_snapshot_digest=SNAPSHOT,
        assertion_ids={"Eaaaaaaaaaaaa": {"test_path": "test_ledger.py", "test_name": "test_save"}},
        stderr="test_save ... ok\n" + "detailed result\n" * 200,
    )
    message = ToolMessage(
        name="run_validation",
        tool_call_id="call",
        content=canonical_json(row),
        additional_kwargs={"zeek_tool_observation": marker},
    )
    return source, message


def view(messages, *, current=True, readback=True, original=False):
    kw = (
        {}
        if original
        else dict(
            current_commands=frozenset({PID} if current else set()),
            command_owner=("run-one", 1, "main"),
        )
    )
    result = report_context(messages, receipt_readback=readback, **kw)
    return json.loads(result[-1].text.split("\n", 1)[1])["tool_evidence"][0]


@pytest.mark.parametrize("current", [True, False])
def test_main_collection_uses_a_single_current_assertion_catalog(current):
    messages = pair()
    saved = deepcopy(messages)
    entry = view(messages, current=current)
    summary = json.loads(entry["result"])
    assert summary["receipt_state"] == ("current_catalog" if current else "historical_only")
    assert "Eaaaaaaaaaaaa" not in entry["result"] and summary["stderr_artifact_id"] == "log-1"
    assert (PID in entry["result"]) == current
    assert entry["result_digest"] == content_digest(messages[1].text)
    assert messages == saved


@pytest.mark.parametrize(
    "case",
    [
        "failed_tool",
        "failed_test",
        "host",
        "unbound",
        "missing_output",
        "preview",
        "foreign",
        "warning",
        "partial",
        "ambiguous",
        "retained",
        "no_readback",
        "legacy",
    ],
)
def test_the_current_catalog_never_hides_unrecoverable_or_ambiguous_evidence(case):
    call, reply = pair()
    data = json.loads(reply.text)
    if case == "failed_tool":
        reply.status = "error"
    elif case == "failed_test":
        data["exit_code"] = 1
    elif case == "host":
        data["execution_scope"] = "workspace"
    elif case == "unbound":
        reply.additional_kwargs.clear()
    elif case == "missing_output":
        data["stdout"] = "Relevant defect"
    elif case == "preview":
        reply.additional_kwargs["zeek_tool_preview"] = True
    elif case == "foreign":
        data["invocation_id"] = "sibling"
    elif case == "warning":
        data["warning"] = "The tool reported a warning."
    elif case == "partial":
        data["stderr_artifact_id"] = None
    elif case == "retained":
        reply.additional_kwargs["zeek_working_retained"] = True
    reply.content = canonical_json(data)
    messages = [call, reply, call] if case == "ambiguous" else [call, reply]
    entry = view(messages, current=False, readback=case != "no_readback", original=case == "legacy")
    assert entry["result"] == reply.text and "result_indexed" not in entry
