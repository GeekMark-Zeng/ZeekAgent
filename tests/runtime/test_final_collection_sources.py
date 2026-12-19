"""Source reuse in the final read-only collection must survive a real snapshot check."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_retained_review_handoff import reviewed_task
from tests.runtime.test_review_read_context import read_exchange
from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
    PrimaryEvidenceCollector,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.verification import VerificationReport


@pytest.mark.parametrize(
    "case",
    ["current", "stale", "forged", "partial", "other-owner", "denied", "standard", "foreign-write"],
)
async def test_only_reauthorized_current_complete_reads_reach_final_collection(
    execution, tmp_path, monkeypatch, case
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots as snapshots
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module

    parent, snapshot, *_ = await reviewed_task(execution, tmp_path, monkeypatch)
    mode = "standard" if case == "standard" else "sim"
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select(mode, {}, {}, ())}
    )
    path = "file.txt"
    monkeypatch.setattr(
        snapshots,
        "mutated_paths",
        AsyncMock(return_value=[] if case == "foreign-write" else [path]),
    )
    body = "first\n" * 300 + "current interior\n" + "last\n" * 300
    (parent.files.root / path).write_bytes(body.encode() + (b"update" if case == "stale" else b""))
    history = read_exchange("earlier", body, path=path) + read_exchange("last", body, path=path)
    original_owner = parent.observer.invocation_id
    for entry in history[1::2]:
        entry.additional_kwargs["zeek_tool_observation"] = {
            "tool": "read_file",
            "run_id": parent.run.id,
            "generation": parent.run.generation,
            "invocation_id": "another" if case == "other-owner" else original_owner,
        }
        data = json.loads(entry.content)
        if case == "forged":
            data["text"] = body.replace("current interior", "injected interior")
        if case == "partial":
            data.update(text=body[:-5], next_line=data["total_lines"])
        entry.content = json.dumps(data)
    original = deepcopy(history)
    observed = []
    authorized = []

    async def authorize(self, name, arguments, **kwargs):
        assert name == "read_file" and arguments["path"] == path
        authorized.append(path)
        if case == "denied":
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Access revoked.", 403)

    async def invoke(graph, state):
        observed.extend(state["messages"])
        return {
            "messages": state["messages"],
            "structured_response": VerificationReport.model_validate(outcome("blocked")),
        }

    monkeypatch.setattr(module.CollectionTools, "authorize", authorize)
    monkeypatch.setattr(module, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(module, "invoke_agent", invoke)
    collected = await PrimaryEvidenceCollector(parent, object(), [])(
        {"baseline": snapshot, "checks": [], "reports": {}, "intent": {}}, history
    )
    selected = json.loads(observed[0].text.split("\n", 1)[1])["tool_evidence"]
    current = [item for item in selected if item.get("current_file")]
    if case == "current":
        assert len(current) == 1
        assert current[0]["tool_call_id"] == "last"
        assert not current[0]["result_truncated"]
        assert json.loads(current[0]["result"])["text"] == body
    else:
        assert not current
        assert "interior" not in observed[0].text
    assert authorized == ([path] if case in {"current", "denied"} else [])
    assert history == original and collected.messages == original
    assert collected.envelope is None


@pytest.mark.parametrize("oversize", [False, True])
async def test_current_read_projection_stays_bounded_even_with_many_files(oversize):
    from zeekagent.adapters.engines.langgraph.context.api.report_context import current_file_reads

    history = []
    changed = {}
    owner = ("run", 1, "main")
    for i in range(24):
        path = f"src/{i}.py"
        body = ("x" * 32769) if oversize else "one\n" * 300
        pair = read_exchange(f"read-{i}", body, path=path)
        pair[1].additional_kwargs["zeek_tool_observation"] = {
            "tool": "read_file",
            "run_id": "run",
            "generation": 1,
            "invocation_id": "main",
        }
        changed[path] = json.loads(pair[1].content)["digest"]
        history.extend(pair)
    allowed = AsyncMock(return_value=True)
    retained = await current_file_reads(history, owner, changed, allowed)
    expected = [] if oversize else [f"read-{i}" for i in range(23, 11, -1)]
    assert list(retained) == expected
    assert allowed.await_count == len(expected)
