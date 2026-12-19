"""A clean current suite cannot silently erase coverage from the accepted baseline."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.verification.verification_stage import VerificationStage


async def test_deleting_a_regression_cannot_pass_without_accounting_for_its_coverage(
    execution,
    tmp_path,
    monkeypatch,
):
    parent, _ = await validation_run(execution, tmp_path, monkeypatch)
    root = parent.files.root
    (root / "tests").mkdir()
    source = root / "tests" / "game.test.js"
    source.write_text("test('all levels reach three stars', () => assert.equal(stars(), 3));\n")
    snapshots = PipelineSnapshots(parent)
    before = await snapshots.capture(include_paths=("tests/game.test.js",))
    source.unlink()
    after = await snapshots.capture(include_paths=("tests/game.test.js",))
    report = VerificationReport(
        status="passed",
        summary="The remaining source looks correct.",
        findings=[],
        affected_paths=[],
        dependency_paths=["tests/game.test.js"],
        process_ids=[],
    )
    execute = AsyncMock(
        return_value={
            "invocation_id": "independent-reviewer",
            "structured_result": report.model_dump(mode="json"),
        }
    )
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None, execute_report=execute),
        VerificationSettings(),
        AsyncMock(),
    )
    result = await stage.check(
        VerificationCheck(name="review", stage="review", instructions="Review this repair."),
        {
            "snapshot": after,
            "baseline": before,
            "reports": {},
            "original_paths": ["tests/game.test.js"],
            "changed_paths": ["tests/game.test.js"],
            "messages": [],
            "repairs": 0,
        },
    )
    assert result["report"]["status"] == "blocked"
    assert "regression" in result["report"]["summary"].lower()


@pytest.mark.parametrize(
    "fault", [None, "missing", "stale", "deleted_target", "wrong_inputs", "duplicate"]
)
def test_replacement_requires_current_tests_and_matching_executed_evidence(tmp_path, fault):
    from tests.runtime.test_verification_delta import trees
    from zeekagent.domain.verification import AcceptanceEvidence
    from zeekagent.modules.agent.internal.verification.regression_coverage import (
        enforce_regression_coverage,
        regression_obligations,
    )

    _, before, after = trees(
        tmp_path,
        {"tests/old.test.js": b"assert(allLevelsReachThreeStars());\n"},
        {"tests/game.test.js": b"assert(levels.every(level => play(level).stars === 3));\n"},
    )
    obligations = regression_obligations(before, after)
    assert len(obligations) == 1
    item = AcceptanceEvidence(
        obligation_id=obligations[0]["id"] if fault != "stale" else "test-change:" + "f" * 64,
        requirement="Retain every level's three-star regression.",
        status="passed",
        evidence="The old case is replaced by a loop asserting three stars for each real level.",
        dependency_paths=["tests/game.test.js"],
        process_ids=["verified"],
    )
    report = VerificationReport(
        status="passed",
        summary="The replacement coverage was inspected and executed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["tests/game.test.js"],
        process_ids=["verified"],
        acceptance_items=[]
        if fault == "missing"
        else [item, item]
        if fault == "duplicate"
        else [item],
    )
    result = enforce_regression_coverage(
        report,
        obligations,
        set() if fault == "deleted_target" else {"tests/game.test.js"},
        {"verified": {"unrelated.js"} if fault == "wrong_inputs" else {"tests/game.test.js"}},
        requires_process=True,
    )
    assert result.status == ("passed" if fault is None else "blocked")


def test_new_or_unchanged_tests_do_not_create_duplicate_review_obligations(tmp_path):
    from tests.runtime.test_verification_delta import trees
    from zeekagent.modules.agent.internal.verification.regression_coverage import (
        regression_obligations,
    )

    _, before, after = trees(
        tmp_path,
        {"tests/kept.py": b"assert valid()\n", "app.py": b"old()\n"},
        {
            "tests/kept.py": b"assert valid()\n",
            "tests/new.py": b"assert new()\n",
            "app.py": b"new()\n",
        },
    )
    assert regression_obligations(before, after) == []
