"""Exercise what the Sim reviewer can see without changing a single stored receipt."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_evidence_index import FULL, PATH, PID, command
from zeekagent.adapters.engines.langgraph.context.api.report_context import report_context
from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
    receipt_catalog_context,
)
from zeekagent.domain.serialization import canonical_json, content_digest


@pytest.mark.parametrize("kind", ["write_file", "edit_file"])
@pytest.mark.parametrize(
    "case", ["committed", "foreign", "duplicate", "failed", "no-reader", "standard", "partial"]
)
def test_primary_view_skips_obsolete_writes_only_when_recoverable(kind, case):
    body = "unchanged-recorded-line\n" * 800
    args = {
        "path": PATH,
        **({"content": body} if kind == "write_file" else {"edits": [{"old": body, "new": "new"}]}),
    }
    recorded = {
        "operation_id": "operation_one",
        "path": "other.py" if case == "foreign" else PATH,
        "status": "succeeded",
        "after_file_artifact_id": None if case == "partial" else "artifact_after",
        "before_file_artifact_id": "artifact_before",
        "digest": content_digest(body),
    }
    messages = [
        AIMessage(content="", tool_calls=[{"id": "once", "name": kind, "args": args}]),
        ToolMessage(
            name=kind,
            content=canonical_json(recorded),
            tool_call_id="once",
            status="error" if case == "failed" else "success",
        ),
    ]
    if case == "duplicate":
        messages += deepcopy(messages)
    initial = deepcopy(messages)
    view = report_context(
        messages, receipt_readback=case != "no-reader", compact_writes=case != "standard"
    )
    item = json.loads(view[-1].text.split("\n", 1)[1])["tool_evidence"][0]
    if case == "committed":
        assert len(view[-1].text) < len(body) // 5
        assert item["arguments"] == {"path": PATH, "omitted_body_digest": content_digest(args)}
    else:
        assert item["arguments"] == args
    assert json.loads(item["result"]) == recorded
    assert messages == initial


@pytest.mark.parametrize("case", ["compact", "standard", "extra", "foreign", "unlisted"])
async def test_catalog_shares_only_unchanged_named_test_prefixes(case):
    candidate = command()
    refs = [{**FULL, "test_name": f"Suite.test_{i}"} for i in range(57)]
    candidate["assertion_support"]["observed_candidates"] = refs
    candidate.update(
        arguments={"program": "python", "argv": ["-m", "unittest"]}, stderr="Complete test output."
    )
    if case == "extra":
        refs[-1]["note"] = "unusual result"
    if case == "foreign":
        refs[-1]["process_id"] = "other"
    if case == "unlisted":
        refs[-1]["test_path"] = "different.py"
    saved = deepcopy(candidate)
    settings = SimpleNamespace(harness=SimpleNamespace(compact_sim=case != "standard"))
    raw = await receipt_catalog_context(SimpleNamespace(configuration=settings), {PID: candidate})
    (row,) = json.loads(raw)
    support = row.pop("assertion_support")
    if case == "compact":
        assert len(raw) < len(canonical_json(candidate)) // 2
        assert support["observed_test_names_by_path"] == {PATH: [ref["test_name"] for ref in refs]}
        assert "observed_candidates" not in support
    else:
        assert support == saved["assertion_support"]
    assert row == {k: v for k, v in saved.items() if k != "assertion_support"}
    assert candidate == saved
