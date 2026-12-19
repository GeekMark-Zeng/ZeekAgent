"""Unrelated edits cannot replenish recovery for an unchanged scoped evidence gap."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_verification_delta import trees
from tests.runtime.test_verification_graph import Backend, execute, report
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.domain.serialization import content_digest


class RecoveryBackend(Backend):
    def __init__(self, *, change_dependency=False):
        async def blocked(backend, selected, state):
            if backend.calls == ["review"]:
                backend.write("other.py", "external edit")
            return report("blocked", dependencies=["app.py"])

        super().__init__(blocked)
        self.recoveries = 0
        self.change_dependency = change_dependency

    async def check(self, check, state):
        value = await super().check(check, state)
        value["dependency_digest"] = content_digest(
            {"app.py": self.snapshots[state["snapshot"]["snapshot_id"]]["app.py"]}
        )
        return value

    async def recover(self, state):
        self.recoveries += 1
        if self.change_dependency and self.recoveries == 1:
            self.write("app.py", "redesigned relevant input")
        return state["messages"]


async def test_unrelated_edit_cannot_restart_recovery_for_the_same_scoped_blocker():
    backend = RecoveryBackend()
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert backend.recoveries == 1
    assert backend.calls == ["review", "review"]
    assert result["reports"]["review"]["report"]["status"] == "blocked"


async def test_changed_dependency_keeps_the_bounded_opportunity_to_adjust_strategy():
    backend = RecoveryBackend(change_dependency=True)
    result = await execute(backend, [("review", "review")])
    assert result["status"] == "incomplete"
    assert backend.recoveries == 2
    assert backend.calls == ["review", "review", "review"]
    assert result["reports"]["review"]["report"]["status"] == "blocked"


@pytest.mark.parametrize("case", ["unrelated", "dependency", "missing", "broad"])
async def test_recovery_identity_uses_only_proven_exact_dependencies(tmp_path, monkeypatch, case):
    _, before, after = trees(
        tmp_path,
        {"app.py": b"original"},
        {"app.py": b"changed" if case == "dependency" else b"original", "external.js": b"new"},
    )
    monkeypatch.setattr(PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after]))
    snapshots = PipelineSnapshots(SimpleNamespace())
    paths = [] if case == "broad" else ["missing.py" if case == "missing" else "app.py"]
    identities = [
        await snapshots.dependency_digest({"digest": digest}, paths)
        for digest in ("before", "after")
    ]
    assert (identities[0] == identities[1]) is (case == "unrelated")
    if case in {"missing", "broad"}:
        assert identities == ["before", "after"]


@pytest.mark.parametrize("change", ["external", "member", "empty_directory"])
async def test_directory_recovery_identity_tracks_complete_subtree_membership(
    tmp_path, monkeypatch, change
):
    _, before, after = trees(
        tmp_path,
        {"owned/app.py": b"stable"},
        {
            "owned/app.py": b"stable",
            "owned/new.py" if change == "member" else "other.py": b"new",
        },
    )
    if change == "empty_directory":
        after = after.model_copy(update={"directories": ("owned", "owned/empty")})
    monkeypatch.setattr(PipelineSnapshots, "manifest", AsyncMock(side_effect=[before, after]))
    snapshots = PipelineSnapshots(SimpleNamespace())
    identities = [
        await snapshots.dependency_digest({"digest": digest}, ["owned"])
        for digest in ("before", "after")
    ]
    assert (identities[0] == identities[1]) is (change == "external")
