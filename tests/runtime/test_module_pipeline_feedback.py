"""Expose a usable module contract and correctable feedback without admitting invalid work."""

import json
import re
from pathlib import Path
from unittest.mock import AsyncMock

from langchain_core.utils.function_calling import convert_to_openai_tool

from tests.domain.test_module_pipeline_contracts import plan_payload
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline_tools import (
    ConfigureModulePipeline,
    register_module_tools,
)
from zeekagent.resources.workflows import module_pipeline_example


def test_exported_module_tool_explains_exact_inputs_and_contains_a_valid_example():
    schema = convert_to_openai_tool(ConfigureModulePipeline)["function"]["parameters"]
    plan_schema = schema["properties"]["plan"]
    scope_fields = plan_schema["properties"]["scopes"]["items"]["properties"]
    assert "module_ids" in scope_fields["input_paths"]["description"]
    assert "[]" in scope_fields["input_paths"]["description"]
    assert "run_shell" in scope_fields["input_paths"]["description"]
    assert "required" in scope_fields["requirement_ids"]["description"]
    assert "group" in scope_fields["relationship_ids"]["description"]
    plan = ConfigureModulePipeline.model_validate({"plan": plan_schema["examples"][0]}).plan
    assert len(plan.modules) == 2
    assert len({module.owner_key for module in plan.modules}) == 2
    assert len(plan.relationships) == 1
    assert {scope.level for scope in plan.scopes} == {"module", "overall"}
    assert all(scope.input_paths == [] for scope in plan.scopes)
    assert sum(scope.check.executor == "worker" for scope in plan.scopes) == 1
    assert all(any(path.endswith(".test.cjs") for path in module.files) for module in plan.modules)


def test_documented_module_configuration_matches_the_valid_tool_example():
    guide = Path(__file__).parents[2] / "docs/implementation/core-service/tool-contracts.md"
    links = re.findall(
        r"\[[^]]+\]\(([^)]+module_pipeline_example\.py)\)", guide.read_text(encoding="utf-8")
    )
    assert len(links) == 1, "The guide must link to the current complete tool-call example."
    assert (guide.parent / links[0]).resolve() == Path(module_pipeline_example.__file__).resolve()
    documented = {"plan": module_pipeline_example.MODULE_PIPELINE_EXAMPLE}
    exported = ConfigureModulePipeline.model_json_schema()["properties"]["plan"]["examples"][0]
    assert documented == {"plan": exported}
    assert ConfigureModulePipeline.model_validate(documented).expected_revision is None


async def test_registered_module_tool_keeps_a_complete_example_in_model_visible_description(
    pipeline,
):
    register_module_tools(pipeline.parent, pipeline.pipeline)
    tool = next(tool for tool in pipeline.parent.tools if tool.name == "configure_module_pipeline")
    exported = convert_to_openai_tool(tool)["function"]
    samples = re.findall(r"```json\n(.*?)\n```", exported["description"], re.S)
    assert samples, "The real bound tool must expose a complete example to the model."
    value = ConfigureModulePipeline.model_validate(json.loads(samples[0]))
    assert len(value.plan.modules) == 2
    assert all(scope.input_paths == [] for scope in value.plan.scopes)


async def test_invalid_module_configuration_returns_concise_error_without_admission(
    pipeline, monkeypatch
):
    register_module_tools(pipeline.parent, pipeline.pipeline)
    tool = next(tool for tool in pipeline.parent.tools if tool.name == "configure_module_pipeline")
    configure = AsyncMock(wraps=pipeline.pipeline.configure)
    monkeypatch.setattr(pipeline.pipeline, "configure", configure)
    payload = plan_payload()
    payload["design_summary"] = "private-plan-text-that-must-not-be-echoed"
    payload["scopes"][-1]["input_paths"] = ["."]
    before = {path.name: path.read_bytes() for path in pipeline.parent.files.root.glob("*.py")}

    result = await tool.ainvoke(
        {
            "type": "tool_call",
            "id": "bad-module-input",
            "name": tool.name,
            "args": {"plan": payload},
        }
    )

    assert result.status == "error"
    assert "plan.scopes.2.input_paths.0" in result.content
    assert "input_paths=[]" in result.content
    assert "private-plan-text-that-must-not-be-echoed" not in result.content
    assert len(result.content) < 1200
    configure.assert_not_awaited()
    assert await pipeline.pipeline.load() is None
    assert await pipeline.repository.list() == []
    assert {
        path.name: path.read_bytes() for path in pipeline.parent.files.root.glob("*.py")
    } == before
