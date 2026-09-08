"""Exercise verification ordering, evidence invalidation, and bounded repairs in LangGraph."""

import asyncio

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.runtime.verification_graph import build_verification_graph


def report(status="passed", dependencies=None):
    return VerificationReport(
        status=status,
        summary="Observed check result.",
        findings=["The observed assertion failed."] if status == "failed" else [],
        affected_paths=["app.py"] if status == "failed" else [],
        dependency_paths=dependencies or ["app.py"],
        process_ids=[],
    ).model_dump(mode="json")


class Backend:
    max_repairs = 3

    def __init__(self, check):
        self.version = 0
        self.tree = {"app.py": "initial", "other.py": "unchanged"}
        self.snapshots = {0: self.tree.copy()}
        self.check_callback = check
        self.calls = []
        self.repairs = 0
        self.pauses = []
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

    async def pause(self, state, reason):
        self.pauses.append(reason)
        return state["messages"]

    async def publish(self, state):
        self.publications.append(state["status"])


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
                    name=name, agent="tester", stage=stage, instructions="Verify the assignment."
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
    assert not backend.pauses and not backend.repairs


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


async def test_fourth_failed_verification_pauses_without_a_fourth_automatic_repair():
    async def check(backend, selected, state):
        return report("failed")

    backend = Backend(check)
    result = await execute(backend, [("tests", "test")])
    assert result["status"] == "incomplete"
    assert backend.repairs == 3
    assert backend.calls == ["tests"] * 4
    assert len(backend.pauses) == 1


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
    assert not backend.repairs and len(backend.pauses) == 1


async def test_failure_without_an_original_write_set_requires_a_new_user_decision():
    async def check(backend, selected, state):
        return report("failed")

    backend = Backend(check)
    result = await execute(backend, [("review", "review")], original_paths=[])
    assert result["status"] == "incomplete"
    assert backend.repairs == 0 and len(backend.pauses) == 1


def test_explicit_project_selectors_are_respected_even_when_intent_requests_verification():
    from zeekagent.domain.verification import VerificationSettings
    from zeekagent.runtime.verification_evidence import select_checks

    settings = VerificationSettings(
        checks=[
            VerificationCheck(
                name="tests",
                agent="tester",
                stage="test",
                instructions="Run the affected tests.",
                paths=["src/**"],
            )
        ]
    )
    assert select_checks(settings, ["guide.md"], requested=True) == []
    assert [check.name for check in select_checks(settings, ["src/app.py"], requested=False)] == [
        "tests"
    ]
