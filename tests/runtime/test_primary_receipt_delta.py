"""Expose exactly which named observations were lost on changed closure inputs."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage

from tests.runtime.test_evidence_index import NAME, PATH, PID, SNAPSHOT, command
from tests.runtime.test_verifier_selection import manifest
from zeekagent.adapters.engines.langgraph.verification import primary_collection as collection
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex

COSTLY = "test_ledger.Persistence.test_benchmark_seeded_workload"


async def collect(monkeypatch, mismatch=None):
    parent = SimpleNamespace(
        run=SimpleNamespace(id="run-one", generation=2),
        observer=SimpleNamespace(invocation_id="main"),
        configuration=SimpleNamespace(harness=None),
    )
    rows = {"earlier": command("earlier")}
    old = rows["earlier"]["assertion_support"]["observed_candidates"]
    old.append({**old[0], "test_name": COSTLY})
    previous = EvidenceIndex.from_receipts(rows, SNAPSHOT)
    scope = {
        "tool": "run_validation",
        "run_id": "run-one",
        "generation": 2,
        "invocation_id": "main",
    }
    if mismatch in scope:
        scope[mismatch] = "outside"
    prior = ToolMessage(
        name="run_validation",
        content="{}",
        tool_call_id="validation",
        status="error" if mismatch == "failure" else "success",
        additional_kwargs={
            "zeek_tool_observation": scope,
            "zeek_assertions": {
                "owner": "other" if mismatch == "owner" else "main",
                "references": previous.metadata(),
            },
        },
    )
    receipt = command()
    if mismatch == "remeasured":
        receipt["assertion_support"]["observed_candidates"].append({**old[-1], "process_id": PID})
    snapshot = {"digest": SNAPSHOT}
    paths = ["ledger.py", "README.md"]
    if mismatch != "removed":
        paths.append(PATH)
    after = manifest(**{k: "edited" for k in paths})
    snapshots = SimpleNamespace(
        capture=AsyncMock(return_value=snapshot),
        difference=AsyncMock(return_value=(paths, manifest(), after)),
        task_changes=AsyncMock(return_value=paths),
    )
    monkeypatch.setattr(collection, "PipelineSnapshots", lambda _: snapshots)
    monkeypatch.setattr(collection, "reusable_processes", AsyncMock(return_value={PID: receipt}))
    monkeypatch.setattr(
        collection, "collection_scope", AsyncMock(return_value={"missing_inputs": ["README.md"]})
    )
    return await collection.PrimaryEvidenceCollector(parent, object(), [])(
        {"baseline": {}}, [prior]
    )


async def test_preflight_distinguishes_still_observed_tests_from_expired_measurements(monkeypatch):
    collected = await collect(monkeypatch)
    assert collected.execution_gap["test_observations"] == {
        PATH: {"previous_only": [COSTLY], "current": [NAME]}
    }
    assert collected.report.status == "blocked" and collected.envelope is None


@pytest.mark.parametrize(
    "case",
    ["generation", "invocation_id", "run_id", "tool", "owner", "failure", "removed", "remeasured"],
)
async def test_preflight_omits_unrelated_or_already_restored_tests(monkeypatch, case):
    collected = await collect(monkeypatch, case)
    assert "test_observations" not in collected.execution_gap
