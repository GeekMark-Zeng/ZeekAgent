"""All modes use the same explicit per-run child concurrency limit."""

import json

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.domain.models import Limits


def test_child_concurrency_has_one_public_setting():
    assert Limits().subagents_per_run == 5
    assert "build_subagents_per_run" not in Limits.model_fields


@pytest.mark.parametrize("mode", ["ultrabuild", "deepbuild"])
async def test_run_freezes_the_requested_child_capacity_without_a_hidden_cap(execution, mode):
    runs, _, session_id, _, path, config = execution
    config["settings"]["limits"] = {"subagents_per_run": 7}
    path.write_text(json.dumps(config), encoding="utf-8")
    run = await accept(runs, session_id, mode=mode)
    frozen = await runs.configuration(run.id)
    assert frozen.limits["subagents_per_run"] == 7
    assert "build_subagents_per_run" not in frozen.limits
