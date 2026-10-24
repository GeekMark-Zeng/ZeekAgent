"""Large valid receipts remain available without enlarging the task contract."""

import json

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.runtime.verification_reuse import reusable_processes


@pytest.mark.parametrize("large", [False, True])
async def test_receipt_catalog_retains_the_complete_result_without_another_execution(
    execution, tmp_path, monkeypatch, large
):
    command = "check " + ("valid_argument " * 2000 if large else "small")
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch, command=command)
    candidates = await reusable_processes(parent, snapshot)
    assert len(candidates) == 1
    ((identifier, candidate),) = candidates.items()
    assert candidate["arguments"]["command"] == command

    from zeekagent.runtime.verification_handoff import receipt_catalog_context

    context = await receipt_catalog_context(parent, candidates)
    catalog = json.loads(context)
    assert len(context) < 12000
    if large:
        entry = catalog["receipts"][0]
        assert entry["id"] == identifier
        assert entry["exit_code"] == 0
        artifact, content = await parent.processes.artifacts.content(entry["evidence_artifact_id"])
        assert artifact.origin["run_id"] == parent.run.id
        assert json.loads(content) == candidate
    else:
        assert catalog == [candidate]
    assert await receipt_catalog_context(parent, candidates) == context
    processes = await parent.processes.list_run(
        parent.run.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1


async def test_more_than_eight_matching_receipts_remain_available_to_the_verifier(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, commands=[f"check {index}" for index in range(9)]
    )
    candidates = await reusable_processes(parent, snapshot)
    assert {item["arguments"]["command"] for item in candidates.values()} == {
        f"check {index}" for index in range(9)
    }
