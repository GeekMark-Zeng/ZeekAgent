"""A passing process does not turn aliases of one unittest into independent observations."""

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from tests.runtime.test_verification_coverage import contract, covered_report
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
    process_input_digests,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.domain.verification import VerificationReport

BOOK = "test_room.Rooms.test_book"
MOVE = "test_room.Rooms.test_move"
LOG = (
    b"test_book (test_room.Rooms.test_book)\r\r\nBook one room. ... ok\r\r\n"
    b"test_move (test_room.Rooms.test_move) ... ok\n"
    b"test_move (test_room.Other.test_move) ... ok\n"
    b"test_book (test_room.Other.test_book) ... skipped 'fixture'\n"
    b"----------------------------------------------------------------------\n"
    b"Ran 4 tests in 0.004s\n\nOK (skipped=1)\n"
)


async def test_long_receipt_indexes_passing_methods_even_in_the_omitted_middle(
    execution, tmp_path, monkeypatch
):
    log = b"setup diagnostics\n" * 122 + LOG + b"cleanup diagnostics\n" * 116
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, input_paths=["file.txt", "test_room.py"], unittest_log=log
    )
    candidates = await reusable_processes(parent, snapshot)
    (receipt,) = candidates.values()
    assert receipt["stderr_truncated"] and BOOK not in receipt["stderr"]
    methods = receipt["assertion_support"].get("observed_candidates", [])
    assert [r["test_name"] for r in methods] == [BOOK, MOVE, "test_room.Other.test_move"]
    assert {r["process_id"] for r in methods} == {receipt["id"]}


@pytest.mark.parametrize("padding", [0, 465])
async def test_agent_receives_the_same_scoped_assertion_ids_as_review(
    execution, tmp_path, monkeypatch, padding
):
    import json

    from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex

    log = b"setup diagnostics\n" * padding + LOG + b"cleanup diagnostics\n" * padding
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, input_paths=["file.txt", "test_room.py"], unittest_log=log
    )
    candidates = await reusable_processes(parent, snapshot)
    index = EvidenceIndex.from_receipts(candidates, snapshot["digest"])
    assert len(index.references) == 3
    requests = execution[3]
    result = next(msg for msg in requests[-1]["messages"] if msg["role"] == "tool")
    receipt = json.loads(result["content"])
    assert receipt.get("assertion_ids") == {
        key: {"test_path": "test_room.py", "test_name": ref["test_name"]}
        for key, ref in index.references.items()
    }


async def checked_receipt(execution, tmp_path, monkeypatch, names, *, log=LOG):
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, input_paths=["file.txt", "test_room.py"], unittest_log=log
    )
    candidates = await reusable_processes(parent, snapshot)
    (pid,) = candidates
    check = contract(rendered=False)
    check.coverage_requirements = check.coverage_requirements[: len(names)]
    report, _ = covered_report(check)
    body = report.model_dump(mode="json")
    body.update(process_ids=[pid], dependency_paths=["test_room.py"])
    for item, name in zip(body["acceptance_items"], names, strict=True):
        item.update(process_ids=[pid], dependency_paths=["test_room.py"])
        item["scenario"]["assertions"] = [
            {"process_id": pid, "test_path": "test_room.py", "test_name": name}
        ]
    original = VerificationReport.model_validate(body)
    before = original.model_dump()
    checked, receipts = await validate_receipts(
        parent.journal.database,
        original,
        check,
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id="verifier",
        reusable_process_ids=frozenset(candidates),
        reusable_process_snapshots=await process_input_digests(parent, snapshot, [pid]),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
        snapshot_store=parent.mutations.writes.store,
    )
    assert original.model_dump() == before
    assert [receipt["process_id"] for receipt in receipts] == [pid]
    return checked


async def test_one_method_cannot_satisfy_two_obligations_by_omitting_the_class(
    execution, tmp_path, monkeypatch
):
    report = await checked_receipt(execution, tmp_path, monkeypatch, [BOOK, "test_room.test_book"])
    assert report.status == "blocked"
    assert [item.status for item in report.acceptance_items] == ["passed", "blocked"]
    assert "already covers" in report.acceptance_items[1].evidence


async def test_unique_aliases_bind_to_distinct_executed_methods(execution, tmp_path, monkeypatch):
    report = await checked_receipt(
        execution, tmp_path, monkeypatch, ["test_room.test_book", "Rooms.test_move"]
    )
    assert report.status == "passed"
    assert [item.scenario.assertions[0].test_name for item in report.acceptance_items] == [
        BOOK,
        MOVE,
    ]


@pytest.mark.parametrize(
    "name", ["test_room.test_move", "test_room.Other.test_book", "test_room.Rooms.test_absent"]
)
async def test_ambiguous_skipped_or_missing_method_cannot_pass(
    execution, tmp_path, monkeypatch, name
):
    report = await checked_receipt(execution, tmp_path, monkeypatch, [name])
    assert report.status == "blocked"
    assert report.acceptance_items[0].status == "blocked"


@pytest.mark.parametrize("last", ["ok", "skipped 'environment'", "FAIL"])
async def test_duplicate_result_cannot_authorize_a_named_assertion(
    execution, tmp_path, monkeypatch, last
):
    log = LOG + f"test_book (test_room.Rooms) ... {last}\n".encode()
    report = await checked_receipt(execution, tmp_path, monkeypatch, [BOOK], log=log)
    assert report.status == "blocked"
    assert report.acceptance_items[0].status == "blocked"


def test_executed_method_suggestions_omit_conflicts_before_applying_the_display_limit():
    from zeekagent.verification.cli_transaction_evidence import observed_unittests

    results = observed_unittests(
        {
            "tool": "run_validation",
            "execution_scope": "readonly_snapshot",
            "argv": ["python", "-m", "unittest", "-v"],
        },
        {
            "id": "receipt",
            "exit_code": 0,
            "stderr": "test_save (orders.test_store.Store.test_save) ... ok\n"
            + "".join(f"test_{number} (orders.test_store.Store) ... ok\n" for number in range(18))
            + "test_save (orders.test_store.Store) ... skipped 'offline'\n",
        },
        ["orders/test_store.py"],
    )
    assert [value["test_name"] for value in results] == [
        f"orders.test_store.Store.test_{i}" for i in range(16)
    ]
