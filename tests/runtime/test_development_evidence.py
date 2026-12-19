"""A continued development can inspect completed evidence without acquiring old controls."""

from types import SimpleNamespace

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_tool
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.verification import VerificationCheck, VerificationReport


@pytest.mark.parametrize("relation", ["continue", "new"])
async def test_prior_process_receipts_follow_development_identity_not_session(
    execution, tmp_path, monkeypatch, relation
):
    original, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    offered = await reusable_processes(original, snapshot)
    (process_id,) = offered
    runs = execution[0]
    next_run = await accept(
        runs,
        original.run.session_id,
        key="follow-up",
        development_action=relation,
        development_id=original.configuration.development_id if relation == "continue" else None,
    )
    parent = SimpleNamespace(
        configuration=await runs.configuration(next_run.id),
        run=next_run,
        copy=original.copy,
        journal=original.journal,
        processes=original.processes,
        observer=SimpleNamespace(invocation_id="new-main-invocation"),
    )
    reused = await reusable_processes(parent, snapshot)
    if relation == "continue":
        assert process_id in reused
        summary = await process_tool(
            original.processes, next_run.id, "get_process", process_id, "inspect-completed"
        )
        assert summary["stdout"] == "copy content" and summary["exit_code"] == 0
        report = VerificationReport(
            status="passed",
            summary="Verified the current controls",
            findings=[],
            affected_paths=[],
            dependency_paths=["file.txt"],
            process_ids=[process_id],
        )
        check = VerificationCheck(
            name="controls",
            stage="test",
            instructions="Check keyboard movement",
            requires_process=True,
        )
        for digest, status in [(snapshot["digest"], "passed"), ("sha256:" + "0" * 64, "blocked")]:
            verified, evidence = await validate_receipts(
                runs.database,
                report,
                check,
                run_id=next_run.id,
                generation=next_run.generation,
                invocation_id="verifier",
                reusable_process_ids=frozenset(reused),
                expected_snapshot_digest=digest,
            )
            assert verified.status == status
            assert bool(evidence) == (status == "passed")
        assert await reusable_processes(parent, {**snapshot, "digest": "sha256:" + "0" * 64}) == {}
    else:
        assert reused == {}
        with pytest.raises(ServiceError, match="another run"):
            await process_tool(
                original.processes, next_run.id, "get_process", process_id, "inspect-other-goal"
            )
    with pytest.raises(ServiceError, match="another run"):
        await process_tool(original.processes, next_run.id, "stop_process", process_id, "stop-old")
