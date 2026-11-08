"""Recipe edits retain every step and cannot borrow another execution's browser authority."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from zeekagent.domain.browser_revisions import BrowserScenarioInput
from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.agent.internal.runtime.browser_scenario_revisions import (
    resolve_browser_scenario,
)


@pytest.fixture
def recipe():
    scenario = BrowserScenario(
        entry_path="app/index.html",
        input_paths=["app/index.html"],
        calls=[
            {"tool": "browser_snapshot", "arguments": {}},
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": "() => document.title", "expected": "Wrong title"},
                "requirement": "The requested title is visible",
            },
        ],
    )
    source = scenario.model_dump(mode="json")
    request = BrowserScenarioInput(
        entry_path=scenario.entry_path,
        input_paths=scenario.input_paths,
        reuse={
            "process_id": "source-process",
            "digest": content_digest(source),
            "replacements": [
                {
                    "index": 1,
                    "arguments": {"function": "() => document.title", "expected": "Required title"},
                }
            ],
        },
    )
    owner = {"run_id": "run", "generation": 1, "invocation_id": "owner"}
    process = SimpleNamespace(
        **owner, operation_id="source-operation", status="exited", termination_reason="error"
    )
    operation = SimpleNamespace(
        **owner,
        status="succeeded",
        normalized_action={"validation_backend": "playwright_sdk", "browser_scenario": source},
    )
    service = SimpleNamespace(
        get=AsyncMock(return_value=process),
        operations=SimpleNamespace(
            get=AsyncMock(return_value=operation),
            find_run_operation=AsyncMock(return_value=None),
        ),
    )
    tools = SimpleNamespace(
        processes=service,
        run=SimpleNamespace(id="run", generation=1),
        observer=SimpleNamespace(invocation_id="owner"),
        active_call=SimpleNamespace(get=lambda: SimpleNamespace(logical_key="new-call")),
    )
    return tools, request, source, process, operation


async def test_revision_changes_only_selected_arguments_and_preserves_source_recipe(recipe):
    tools, request, source, *_ = recipe
    before = deepcopy(source)
    result = await resolve_browser_scenario(tools, request)
    expected = deepcopy(source)
    expected["calls"][1]["arguments"]["expected"] = "Required title"
    assert result.model_dump(mode="json") == expected
    assert source == before


@pytest.mark.parametrize("field", ["run_id", "generation", "invocation_id"])
async def test_revision_rejects_a_process_from_another_owner(recipe, field):
    tools, request, _, process, _ = recipe
    setattr(process, field, 2 if field == "generation" else "another-owner")
    with pytest.raises(ServiceError) as failure:
        await resolve_browser_scenario(tools, request)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED


@pytest.mark.parametrize("state", ["running", "unknown", "failed"])
async def test_revision_requires_a_settled_operation(recipe, state):
    tools, request, _, _, operation = recipe
    operation.status = state
    with pytest.raises(ServiceError) as failure:
        await resolve_browser_scenario(tools, request)
    assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT


@pytest.mark.parametrize("change", ["digest", "index", "inputs", "entry_mode", "mixed"])
async def test_revision_rejects_stale_identity_and_ambiguous_or_expanded_inputs(recipe, change):
    tools, request, *_ = recipe
    value = request.model_dump(mode="json")
    if change == "digest":
        value["reuse"]["digest"] = "sha256:" + "a" * 64
    elif change == "index":
        value["reuse"]["replacements"][0]["index"] = 2
    elif change == "inputs":
        value["input_paths"] = ["app"]
    elif change == "entry_mode":
        value["entry_mode"] = "file"
    else:
        value["calls"] = [{"tool": "browser_snapshot", "arguments": {}}]
    with pytest.raises((ServiceError, ValidationError)):
        await resolve_browser_scenario(tools, BrowserScenarioInput.model_validate(value))


async def test_checkpoint_uses_frozen_revision_without_requiring_or_reexecuting_source(recipe):
    tools, request, _, _, operation = recipe
    resolved = await resolve_browser_scenario(tools, request)
    operation.normalized_action = {
        "browser_scenario": resolved.model_dump(mode="json"),
        "browser_request_digest": content_digest(request.model_dump(mode="json")),
    }
    tools.processes.operations.find_run_operation.return_value = operation
    tools.processes.get.side_effect = AssertionError("The retired source must not be accessed")
    assert await resolve_browser_scenario(tools, request) == resolved
    changed = request.model_dump(mode="json")
    changed["reuse"]["replacements"][0]["arguments"]["expected"] = "Changed after checkpoint"
    with pytest.raises(ServiceError) as failure:
        await resolve_browser_scenario(tools, BrowserScenarioInput.model_validate(changed))
    assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
