"""Receipt eligibility survives a main handoff without trusting unrelated invocations."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import insert, select

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)


@pytest.mark.parametrize(
    "kind,generation_offset", [("main_agent", 0), ("subagent", 0), ("main_agent", 1)]
)
async def test_main_continuation_reuses_only_earlier_main_receipts_in_its_execution_scope(
    execution, tmp_path, monkeypatch, kind, generation_offset
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    original = await reusable_processes(parent, snapshot)
    assert len(original) == 1
    async with parent.journal.database.transaction() as transaction:
        source = (await transaction.connection.execute(select(invocations))).mappings().one()
        await transaction.connection.execute(
            insert(invocations).values(
                **{
                    **dict(source),
                    "id": "continued-main",
                    "ordinal": source["ordinal"] + 1,
                    "generation": source["generation"] + generation_offset,
                    "execution_key": "continued-main",
                    "snapshot_json": {
                        **source["snapshot_json"],
                        "id": "continued-main",
                        "kind": kind,
                        "generation": source["generation"] + generation_offset,
                    },
                }
            )
        )
    parent.observer.invocation_id = "continued-main"
    offered = await reusable_processes(parent, snapshot)
    assert offered == (original if kind == "main_agent" and generation_offset == 0 else {})


async def test_returned_report_rechecks_its_cited_receipts_without_candidate_list_limits(
    execution, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import zeekagent.adapters.engines.langgraph.verification.verification_stage as module

    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    offered = await reusable_processes(parent, snapshot)
    assert len(offered) == 1
    identifiers = frozenset(offered)
    checked = VerificationReport(
        status="passed",
        summary="The real file check passed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["file.txt"],
        process_ids=list(identifiers),
    )
    selections = []

    async def available(parent, snapshot, *, identifiers=None):
        selections.append(identifiers)
        # Newer parallel checks can crowd a previously offered receipt out of the prompt list.
        return offered if len(selections) == 1 or identifiers == frozenset(offered) else {}

    monkeypatch.setattr(module, "reusable_processes", available)
    monkeypatch.setattr(module, "review_context", AsyncMock(return_value=""))
    monkeypatch.setattr(module, "review_evidence", lambda *args: ([], None))
    monkeypatch.setattr(module, "observed_dependencies", AsyncMock(return_value=(False, [])))
    monkeypatch.setattr(module, "current_blocked_commands", AsyncMock(return_value=[]))
    delegation = SimpleNamespace(
        parent=parent,
        tasks=None,
        execute_report=AsyncMock(
            return_value={
                "invocation_id": "verifier",
                "structured_result": checked.model_dump(mode="json"),
            }
        ),
    )
    stage = VerificationStage(delegation, VerificationSettings(), AsyncMock())
    stage.capture = AsyncMock(return_value=snapshot)
    result = await stage.check(
        VerificationCheck(name="test", stage="test", requires_process=True, instructions="Check."),
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "reports": {},
            "original_paths": ["file.txt"],
            "changed_paths": [],
            "messages": [],
            "repairs": 0,
        },
    )
    assert result["report"]["status"] == "passed", result["report"]
    assert selections == [None, identifiers]
    assert [item["process_id"] for item in result["receipts"]] == list(identifiers)
