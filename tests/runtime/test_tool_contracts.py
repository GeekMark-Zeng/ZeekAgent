"""Probe exported native and dynamic tool contracts without invoking external effects."""

import json
import re
from pathlib import PurePosixPath, PureWindowsPath
from unittest.mock import AsyncMock

import pytest
from langchain_core.tools import StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from zeekagent.adapters.engines.langgraph.agent.internal.planning.skill_context import UseSkillInput
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    TaskBlockedInput,
    TaskCancelInput,
    TaskListInput,
    TaskMessageInput,
    TaskReplyInput,
    TaskReviewInput,
    TaskWaitInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline_tools import (
    AcceptModuleDelivery,
    ConfigureModulePipeline,
    GetModulePipeline,
    PublishModuleDelivery,
    RepairModuleDeliveries,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
    ListDirectoryInput,
    ScopedSearchFilesInput,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.human_tools import AskUserInput
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.tool_contracts import (
    advertised_schema,
    create_runtime_tool,
    schema_examples,
)
from zeekagent.adapters.engines.langgraph.verification.validation_tools import ValidationInput
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.encoded_files import (
    ContentWriteFileInput,
    EncodedReadFileInput,
    EncodedWriteFileInput,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_tools import BatchedEditFileInput, DeleteDirectoryInput, DeleteFileInput
from zeekagent.domain.git_tools import (
    GitCommitInput,
    GitDiffInput,
    GitLogInput,
    GitPullInput,
    GitPushInput,
    GitStatusInput,
)
from zeekagent.domain.hyper_handoffs import ListHandoffsInput, ReadHandoffInput
from zeekagent.domain.hyper_inquiries import HyperWorkspaceReportInput
from zeekagent.domain.memory_tools import RememberMemoryInput
from zeekagent.domain.processes import GetProcessInput, ScopedShellInput, StopProcessInput
from zeekagent.domain.tool_discovery import SearchToolsInput
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.domain.web_tools import ReadArtifactInput, WebFetchInput, WebSearchInput
from zeekagent.resources.prompts.tool_examples import BUILTIN_TOOL_EXAMPLES
from zeekagent.workflows.workflow_schemas import validate_value

NATIVE = {
    "search_tools": SearchToolsInput,
    "run_browser": BrowserScenario,
    "read_file": EncodedReadFileInput,
    "write_file": EncodedWriteFileInput,
    "edit_file": BatchedEditFileInput,
    "delete_file": DeleteFileInput,
    "delete_directory": DeleteDirectoryInput,
    "list_directory": ListDirectoryInput,
    "search_files": ScopedSearchFilesInput,
    "search_content": ContentSearchInput,
    "git_status": GitStatusInput,
    "git_diff": GitDiffInput,
    "git_log": GitLogInput,
    "git_commit": GitCommitInput,
    "git_push": GitPushInput,
    "git_pull": GitPullInput,
    "run_shell": ScopedShellInput,
    "run_validation": ValidationInput,
    "submit_verification": VerificationSubmission,
    "get_process": GetProcessInput,
    "stop_process": StopProcessInput,
    "read_artifact": ReadArtifactInput,
    "list_handoffs": ListHandoffsInput,
    "report_to_coordinator": HyperWorkspaceReportInput,
    "read_handoff": ReadHandoffInput,
    "web_fetch": WebFetchInput,
    "web_search": WebSearchInput,
    "ask_user": AskUserInput,
    "use_skill": UseSkillInput,
    "start_agent_task": AgentTaskContract,
    "get_agent_tasks": TaskListInput,
    "wait_agent_tasks": TaskWaitInput,
    "reply_agent_task": TaskReplyInput,
    "cancel_agent_task": TaskCancelInput,
    "send_agent_task_message": TaskMessageInput,
    "report_agent_blocked": TaskBlockedInput,
    "remember_memory": RememberMemoryInput,
    "configure_module_pipeline": ConfigureModulePipeline,
    "get_module_pipeline": GetModulePipeline,
    "publish_module_delivery": PublishModuleDelivery,
    "accept_module_delivery": AcceptModuleDelivery,
    "repair_module_deliveries": RepairModuleDeliveries,
}
VARIANTS = [
    *NATIVE.items(),
    ("reply_agent_task", TaskReviewInput),
]


def examples(tool):
    exported = convert_to_openai_tool(tool)["function"]
    return [
        json.loads(value)
        for value in re.findall(r"```json\n(.*?)\n```", exported["description"], re.S)
    ]


@pytest.mark.parametrize(
    "name,model", VARIANTS, ids=[f"{name}-{model.__name__}" for name, model in VARIANTS]
)
async def test_native_examples_survive_binding_and_invalid_inputs_never_execute(name, model):
    assert set(NATIVE) == set(BUILTIN_TOOL_EXAMPLES)
    executor = AsyncMock(return_value="executed")
    tool = create_runtime_tool(
        name=name, description="Tool contract under test.", args_schema=model, coroutine=executor
    )
    reference = StructuredTool(name=name, description=tool.description, args_schema=model)
    assert convert_to_openai_tool(tool) == convert_to_openai_tool(reference)
    advertised = examples(tool)
    assert advertised
    for sample in advertised:
        model.model_validate(sample)
    reply = await tool.ainvoke(
        {
            "type": "tool_call",
            "name": name,
            "id": "invalid",
            "args": {"__unexpected__": "private-marker-must-not-be-echoed"},
        }
    )
    assert reply.status == "error"
    assert "Invalid tool arguments" in reply.content
    assert "private-marker-must-not-be-echoed" not in reply.content
    assert len(reply.content) < 6000
    executor.assert_not_awaited()


@pytest.mark.parametrize(
    "name",
    [
        "read_file",
        "list_directory",
        "search_files",
        "search_content",
        "write_file",
        "edit_file",
        "delete_file",
    ],
)
def test_external_path_examples_are_absolute_without_granting_access(name):
    schema = ContentWriteFileInput if name == "write_file" else NATIVE[name]
    tool = create_runtime_tool(
        name=name,
        description="Explicit external path.",
        args_schema=schema,
        coroutine=AsyncMock(),
        external_paths=True,
    )
    for sample in examples(tool):
        assert (
            PureWindowsPath(sample["path"]).is_absolute()
            or PurePosixPath(sample["path"]).is_absolute()
        )
        schema.model_validate(sample)
    assert "not permission" in tool.description


def test_shell_examples_use_explicit_effect_scopes_and_stay_offline():
    tool = create_runtime_tool(
        name="run_shell",
        description="Execute.",
        args_schema=ScopedShellInput,
        coroutine=AsyncMock(),
    )
    for sample in examples(tool):
        value = ScopedShellInput.model_validate(sample)
        assert value.write_paths is not None
        assert not value.background and not value.network_targets
        assert value.sandbox_permissions == "use_default"


async def test_valid_arguments_reach_the_original_executor_once():
    executor = AsyncMock(return_value="observed")
    tool = create_runtime_tool(
        name="read_artifact", description="Read.", args_schema=ReadArtifactInput, coroutine=executor
    )
    response = await tool.ainvoke(
        {
            "type": "tool_call",
            "name": tool.name,
            "id": "valid",
            "args": {"artifact_id": "actual-artifact", "offset": 7},
        }
    )
    assert response.status == "success" and response.content == "observed"
    executor.assert_awaited_once_with(artifact_id="actual-artifact", offset=7, max_chars=None)


async def test_shared_input_type_keeps_each_workspaces_examples_and_executor_private():
    def reader(path):
        return create_runtime_tool(
            name="read_file",
            args_schema=EncodedReadFileInput,
            description="Read a permitted file.",
            examples=[{"path": path}],
            coroutine=AsyncMock(return_value=path),
        )

    first, second = reader("alpha.txt"), reader("beta.txt")
    advertised = convert_to_openai_tool(first)["function"]
    advertised["parameters"]["properties"]["path"]["description"] = "First workspace only"
    assert examples(second) == [{"path": "beta.txt"}]
    assert "First workspace only" not in json.dumps(convert_to_openai_tool(second))
    assert examples(first) == [{"path": "alpha.txt"}]
    assert await first.ainvoke({"path": "alpha.txt"}) == "alpha.txt"
    assert await second.ainvoke({"path": "beta.txt"}) == "beta.txt"


def dynamic_schema():
    return {
        "type": "object",
        "properties": {"count": {"type": "integer", "minimum": 1}},
        "required": ["count"],
        "additionalProperties": False,
    }


async def test_dynamic_tool_validates_before_dispatch_and_preserves_mcp_metadata():
    schema = dynamic_schema()
    schema["examples"] = [{"count": "wrong"}, {"count": 2}]
    executor = AsyncMock(return_value="done")
    tool = create_runtime_tool(
        name="mcp_example",
        description="Counter.",
        args_schema=schema,
        coroutine=executor,
        metadata={"mcp": {"server_id": "server"}},
    )
    assert examples(tool) == [{"count": 2}]
    assert "examples" not in convert_to_openai_tool(tool)["function"]["parameters"]
    assert tool.metadata["mcp"]["server_id"] == "server"
    reply = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "id": "bad", "args": {"count": "private-marker"}}
    )
    assert reply.status == "error"
    assert "arguments.count" in reply.content and "integer" in reply.content
    assert "private-marker" not in reply.content
    executor.assert_not_awaited()
    reply = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "id": "good", "args": {"count": 3}}
    )
    assert reply.status == "success"
    executor.assert_awaited_once_with(count=3)


def test_dynamic_examples_are_not_invented_when_required_values_are_unknown():
    tool = create_runtime_tool(
        name="mcp_example",
        description="Counter.",
        args_schema=dynamic_schema(),
        coroutine=AsyncMock(),
    )
    assert examples(tool) == []
    assert tool.metadata["input_contract"]["examples_status"] == "unavailable"
    assert "do not guess" in tool.description
    assert schema_examples({"type": "object", "additionalProperties": False}) == [{}]


async def test_foreign_schema_references_are_never_fetched_or_dispatched():
    executor = AsyncMock()
    tool = create_runtime_tool(
        name="mcp_example",
        description="External schema.",
        args_schema={"$ref": "https://example.invalid/schema"},
        coroutine=executor,
    )
    reply = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "id": "bad-ref", "args": {}}
    )
    assert reply.status == "error" and "resolved locally" in reply.content
    executor.assert_not_awaited()


def test_workflow_input_feedback_names_the_field_without_echoing_its_value():
    with pytest.raises(ServiceError) as caught:
        validate_value(dynamic_schema(), {"count": "private-value"}, "/input")
    assert caught.value.status_code == 422
    assert caught.value.details["path"] == "/input"
    assert "/input.count" in caught.value.message and "integer" in caught.value.message
    assert "private-value" not in caught.value.message


async def test_dynamic_missing_fields_are_reported_before_calling_the_executor():
    executor = AsyncMock()
    tool = create_runtime_tool(
        name="mcp_example", description="Counter.", args_schema=dynamic_schema(), coroutine=executor
    )
    reply = await tool.ainvoke(
        {"type": "tool_call", "name": tool.name, "id": "missing", "args": {}}
    )
    assert reply.status == "error" and "Missing required fields: count" in reply.content
    executor.assert_not_awaited()


def test_nonfinite_or_oversized_dynamic_examples_are_not_advertised():
    schema = {"type": "object", "examples": [{"value": float("nan")}, {"value": "x" * 9000}]}
    assert schema_examples(schema) == []


def test_example_filtering_preserves_fields_named_examples_and_actual_value_constraints():
    original = {
        "type": "object",
        "properties": {"examples": {"type": "string", "examples": [False]}},
        "required": ["examples"],
        "additionalProperties": False,
        "enum": [{"examples": "allowed"}],
        "default": {"examples": "allowed"},
        "examples": [{"examples": "wrong"}],
    }
    displayed = advertised_schema(original)
    assert displayed["properties"] == {"examples": {"type": "string"}}
    assert displayed["enum"] == original["enum"] and displayed["default"] == original["default"]
    assert displayed["required"] == ["examples"] and displayed["additionalProperties"] is False
    assert "examples" not in displayed
    assert original["properties"]["examples"]["examples"] == [False]
