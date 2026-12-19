"""Exercise verification ordering, evidence invalidation, and bounded repairs in LangGraph."""

import asyncio

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.verification_graph import (
    build_verification_graph,
)


def report(status="passed", dependencies=None):
    return VerificationReport(
        status=status,
        summary="Observed check result.",
        findings=["The observed assertion failed."] if status == "failed" else [],
        affected_paths=["app.py"] if status == "failed" else [],
        dependency_paths=dependencies or ["app.py"],
        process_ids=[],
    ).model_dump(mode="json")


def document_report(status="passed", dependencies=None):
    value = report(status, dependencies)
    value["acceptance_items"] = [
        {
            "requirement": "Review the requested document.",
            "status": status,
            "evidence_kind": "inspection",
            "evidence": "The requested document was inspected against its stated instructions.",
            "dependency_paths": value["dependency_paths"],
            "process_ids": [],
        }
    ]
    return value


class Backend:
    max_repairs = 3

    def __init__(self, check):
        self.version = 0
        self.tree = {"app.py": "initial", "other.py": "unchanged"}
        self.snapshots = {0: self.tree.copy()}
        self.check_callback = check
        self.calls = []
        self.repairs = 0
        self.limitations = []
        self.publications = []

    def write(self, path, value):
        self.version += 1
        self.tree[path] = value
        self.snapshots[self.version] = self.tree.copy()

    async def capture(self):
        return {
            "snapshot_id": self.version,
            "digest": str(self.version),
            "capture_config_digest": "c",
        }

    async def changed(self, before, after):
        old, new = self.snapshots[before["snapshot_id"]], self.snapshots[after["snapshot_id"]]
        return sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))

    async def check(self, check, state):
        self.calls.append(check.name)
        result = await self.check_callback(self, check, state)
        return {"name": check.name, "report": result, "snapshot": state["snapshot"].copy()}

    async def repair(self, state):
        self.repairs += 1
        self.write("app.py", str(self.repairs))
        return []

    async def publish(self, state):
        self.publications.append(state["status"])
        if state.get("completion_reason"):
            self.limitations.append(state["completion_reason"])


async def execute(backend, checks, *, original_paths=None):
    baseline = await backend.capture()
    backend.write("app.py", "implemented")
    return await build_verification_graph(backend).ainvoke(
        {
            "baseline": baseline,
            "snapshot": await backend.capture(),
            "original_paths": ["app.py"] if original_paths is None else original_paths,
            "changed_paths": ["app.py"],
            "checks": [
                VerificationCheck(
                    name=name, stage=stage, instructions="Verify the assignment."
                ).model_dump(mode="json")
                for name, stage in checks
            ],
            "reports": {},
            "pending": [],
            "collected": [],
            "repairs": 0,
            "stabilization": 0,
            "status": "started",
            "messages": [],
        },
        {"recursion_limit": 100},
    )


async def test_test_writes_precede_parallel_review_and_invalidate_the_old_test_report():
    ready = asyncio.Event()
    reached = set()

    async def check(backend, selected, state):
        if selected.name == "tests":
            if "test_app.py" not in backend.tree:
                backend.write("test_app.py", "new tests")
            return report(dependencies=["app.py", "test_app.py"])
        assert backend.tree["test_app.py"] == "new tests"
        reached.add(selected.name)
        if len(reached) == 2:
            ready.set()
        await asyncio.wait_for(ready.wait(), 3)
        return report()

    backend = Backend(check)
    result = await execute(backend, [("tests", "test"), ("review", "review"), ("lint", "lint")])
    assert backend.calls[0] == "tests"
    assert backend.calls.count("tests") == 2
    assert backend.calls.count("review") == backend.calls.count("lint") == 1
    assert result["status"] == "completed"
    assert not backend.limitations and not backend.repairs


async def test_isolated_read_only_checks_overlap_and_keep_every_required_result():
    started = set()
    all_started = asyncio.Event()
    snapshots = []

    async def check(backend, selected, state):
        started.add(selected.name)
        snapshots.append(state["snapshot"]["digest"])
        if len(started) == 3:
            all_started.set()
        await asyncio.wait_for(all_started.wait(), 2)
        return report("blocked" if selected.name == "tests" else "passed")

    backend = Backend(check)
    backend.parallel_checks = True
    result = await execute(backend, [("tests", "test"), ("review", "review"), ("lint", "lint")])
    assert started == {"tests", "review", "lint"}
    assert len(set(snapshots)) == 1
    assert set(result["reports"]) == started
    assert result["reports"]["tests"]["report"]["status"] == "blocked"
    assert result["status"] == "incomplete"
    assert len(backend.limitations) == 1


async def test_repair_reruns_only_failed_or_affected_checks():
    async def check(backend, selected, state):
        if selected.name == "tests":
            return report("failed" if not backend.repairs else "passed")
        return report(dependencies=["other.py"])

    backend = Backend(check)
    result = await execute(backend, [("tests", "test"), ("review", "review")])
    assert result["status"] == "completed"
    assert backend.repairs == 1
    assert backend.calls == ["tests", "review", "tests"]


@pytest.mark.parametrize("with_findings", [True, False])
async def test_failed_items_are_repaired_before_recovering_a_mixed_environment_blocker(
    with_findings,
):
    async def check(backend, selected, state):
        return {
            **report("blocked"),
            "findings": ["The rendered order differs from the drop marker."]
            if not backend.repairs and with_findings
            else [],
            "acceptance_items": [
                {
                    "requirement": "The drop position matches its marker.",
                    "status": "failed" if not backend.repairs else "passed",
                    "evidence": "Observed actual order on the current snapshot.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                },
                {
                    "requirement": "Review visual composition from rendered pixels.",
                    "status": "blocked",
                    "evidence": "The current model cannot inspect images.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                },
            ],
        }

    backend = Backend(check)
    recovered = []

    async def recover(state):
        recovered.append(state["snapshot"]["digest"])
        return []

    backend.recover = recover
    result = await execute(backend, [("acceptance", "review")])
    assert backend.repairs == 1
    assert len(recovered) == 1
    assert backend.calls == ["acceptance"] * 3
    assert result["status"] == "incomplete"
    items = result["reports"]["acceptance"]["report"]["acceptance_items"]
    assert [item["status"] for item in items] == ["passed", "blocked"]


async def test_failed_check_is_repaired_before_a_separate_environment_only_check():
    async def check(backend, selected, state):
        if selected.name == "code":
            return report("failed" if not backend.repairs else "passed")
        return report("blocked", dependencies=["other.py"])

    backend = Backend(check)
    recovered = []

    async def recover(state):
        recovered.append(state["snapshot"]["digest"])
        return []

    backend.recover = recover
    result = await execute(backend, [("code", "review"), ("visual", "review")])
    assert backend.repairs == 1
    assert len(recovered) == 1
    assert result["status"] == "incomplete"
    assert result["reports"]["code"]["report"]["status"] == "passed"
    assert result["reports"]["visual"]["report"]["status"] == "blocked"


async def test_fourth_failed_verification_returns_limits_without_a_fourth_automatic_repair():
    async def check(backend, selected, state):
        return report("failed")

    backend = Backend(check)
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert backend.repairs == 3
    assert backend.calls == ["tests"] * 4
    assert len(backend.limitations) == 1


async def test_unchanged_failure_after_a_noop_repair_returns_the_blocker_once():
    async def check(backend, selected, state):
        return report("failed")

    backend = Backend(check)

    async def unchanged_repair(state):
        backend.repairs += 1
        return state["messages"]

    backend.repair = unchanged_repair
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert backend.repairs == 1
    assert backend.calls == ["tests", "tests"]
    assert len(backend.limitations) == 1
    assert "unchanged" in backend.limitations[0]
    assert result["reports"]["tests"]["report"]["status"] == "failed"


@pytest.mark.parametrize("behavior", ["blocked", "unstable"])
async def test_missing_evidence_or_continuous_file_changes_cannot_start_an_unbounded_loop(behavior):
    async def check(backend, selected, state):
        if behavior == "unstable":
            backend.write("app.py", str(backend.version))
        return report("blocked" if behavior == "blocked" else "passed")

    backend = Backend(check)
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert len(backend.calls) <= 3
    assert not backend.repairs and len(backend.limitations) == 1


async def test_failure_without_an_original_write_set_returns_a_limited_result():
    async def check(backend, selected, state):
        return report("failed")

    backend = Backend(check)
    result = await execute(backend, [("review", "review")], original_paths=[])
    assert result["status"] == "incomplete"
    assert backend.repairs == 0 and len(backend.limitations) == 1


def repairable_evidence_gap(status):
    return {
        **report(status),
        **(
            {
                "findings": ["Add the missing entry-point assertion in app.py."],
                "affected_paths": ["app.py"],
            }
            if status == "blocked"
            else {}
        ),
    }


async def test_modern_missing_evidence_gets_one_primary_recovery_before_completion():
    async def check(backend, selected, state):
        return repairable_evidence_gap("blocked" if not backend.repairs else "passed")

    backend = Backend(check)
    backend.recover = backend.repair
    result = await execute(backend, [("tests", "test")], original_paths=[])
    assert result["status"] == "completed"
    assert backend.repairs == 1
    assert backend.calls == ["tests", "tests"]
    assert not backend.limitations


async def test_modern_persistent_evidence_gap_does_not_repeat_primary_recovery():
    async def check(backend, selected, state):
        return repairable_evidence_gap("blocked")

    backend = Backend(check)
    backend.recover = backend.repair

    async def no_progress(state):
        backend.repairs += 1
        return []

    backend.repair = no_progress
    backend.recover = no_progress
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert backend.repairs == 1
    assert backend.calls == ["tests", "tests"]
    assert len(backend.limitations) == 1


async def test_changed_evidence_can_use_the_configured_repair_budget():
    async def check(backend, selected, state):
        return repairable_evidence_gap("blocked" if backend.repairs < 2 else "passed")

    backend = Backend(check)
    backend.recover = backend.repair
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "completed"
    assert backend.repairs == 2
    assert not backend.limitations


async def test_rewording_a_blocker_does_not_reset_environment_recovery():
    async def check(backend, selected, state):
        return {
            **report("blocked"),
            "findings": [f"Browser unavailable, attempt {len(backend.calls)}."],
        }

    backend = Backend(check)
    recoveries = []

    async def recover(state):
        recoveries.append(state["snapshot"])
        return state["messages"]

    backend.recover = recover
    result = await execute(backend, [("browser", "review")])
    assert result["status"] == "incomplete"
    assert len(recoveries) == 1
    assert backend.calls == ["browser", "browser"]
    assert backend.repairs == 0


async def test_new_receipts_do_not_reopen_an_unchanged_environment_blocker():
    async def check(backend, selected, state):
        return {**report("blocked"), "findings": ["A real browser is still unavailable."]}

    class ReceiptBackend(Backend):
        async def check(self, selected, state):
            item = await super().check(selected, state)
            return {
                **item,
                "receipts": [{"process_id": f"static-probe-{len(self.calls)}"}],
            }

    backend = ReceiptBackend(check)
    recoveries = []

    async def recover(state):
        recoveries.append(state["snapshot"])
        return []

    backend.recover = recover
    result = await execute(backend, [("browser", "review")])
    assert result["status"] == "incomplete"
    assert len(recoveries) == 1
    assert backend.calls == ["browser", "browser"]
    assert result["reports"]["browser"]["report"]["status"] == "blocked"
    assert result["reports"]["browser"]["receipts"] == [{"process_id": "static-probe-2"}]


def test_explicit_project_selectors_are_respected_even_when_intent_requests_verification():
    from zeekagent.domain.verification import VerificationSettings
    from zeekagent.modules.agent.internal.verification.verification_evidence import select_checks

    settings = VerificationSettings(
        checks=[
            VerificationCheck(
                name="tests", stage="test", instructions="Run the affected tests.", paths=["src/**"]
            )
        ]
    )
    assert select_checks(settings, ["guide.md"], requested=True) == []
    assert [check.name for check in select_checks(settings, ["src/app.py"], requested=False)] == [
        "tests"
    ]
