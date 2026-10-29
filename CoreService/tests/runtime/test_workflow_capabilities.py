"""Coordinated workflows require enforced capabilities rather than a mode-wide ban."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workflow_resources import WorkflowDependencies, WorkflowVersion
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.runtime.workflow_capabilities import (
    validate_workflow_capabilities,
)


async def test_deterministic_workflow_keeps_its_user_decision_boundary(approval_document):
    await validate_workflow_capabilities(
        WorkflowDocument.model_validate(approval_document),
        WorkflowDependencies(),
        None,
        max_depth=10,
        max_items=100,
    )


@pytest.mark.parametrize(
    "tool", ["write_file", "run_shell", "run_workflow", "publish_module_delivery"]
)
async def test_nested_agent_cannot_introduce_an_unmanaged_writer(approval_document, tool):
    approval_document["nodes"]["approve"] = {
        "type": "agent",
        "agent_ref": "builtin:zeekagent",
        "model_ref": None,
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "bindings": {},
        "tools": [tool],
    }
    with pytest.raises(ServiceError) as error:
        await validate_workflow_capabilities(
            WorkflowDocument.model_validate(approval_document),
            WorkflowDependencies(),
            None,
            max_depth=10,
            max_items=100,
        )
    assert error.value.details["node_id"] == "approve"
    assert error.value.details["unsupported_tools"] == [tool]


async def test_native_read_only_agent_is_supported(approval_document):
    approval_document["nodes"]["approve"] = {
        "type": "agent",
        "agent_ref": "builtin:zeekagent",
        "model_ref": None,
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "bindings": {},
        "tools": ["read_file", "search_content", "start_agent_task"],
    }
    await validate_workflow_capabilities(
        WorkflowDocument.model_validate(approval_document),
        WorkflowDependencies(),
        None,
        max_depth=10,
        max_items=100,
    )


async def test_mcp_node_is_not_trusted_from_a_read_only_declaration(approval_document):
    approval_document["nodes"]["approve"] = {
        "type": "mcp_tool",
        "server_ref": "server",
        "tool_name": "claimed_read_only",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "bindings": {},
        "permission": "workspace_readonly",
    }
    with pytest.raises(ServiceError) as error:
        await validate_workflow_capabilities(
            WorkflowDocument.model_validate(approval_document),
            WorkflowDependencies(),
            None,
            max_depth=10,
            max_items=100,
        )
    assert error.value.details["node_id"] == "approve"
    assert error.value.details["required_capability"] == "controlled_external_effects"


async def test_frozen_subgraph_cannot_hide_a_writer(approval_document):
    child = deepcopy(approval_document)
    child["nodes"]["approve"] = {
        "type": "agent",
        "agent_ref": "builtin:zeekagent",
        "model_ref": None,
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "bindings": {},
        "tools": ["write_file"],
    }
    digest = "sha256:" + "a" * 64
    now = utc_now()
    version = WorkflowVersion(
        id="nested-version",
        workflow_id="nested-workflow",
        created_at=now,
        updated_at=now,
        document=WorkflowDocument.model_validate(child),
        document_digest=digest,
        compiled_graph_digest=digest,
        resource_digests={},
        compiler_version="test",
    )
    approval_document["nodes"]["approve"] = {
        "type": "subgraph",
        "workflow_ref": version.workflow_id,
        "workflow_digest": digest,
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "bindings": {},
    }
    repository = AsyncMock()
    repository.get.return_value = (version, WorkflowDependencies())
    with pytest.raises(ServiceError) as error:
        await validate_workflow_capabilities(
            WorkflowDocument.model_validate(approval_document),
            WorkflowDependencies(subgraphs={"approve": version}),
            repository,
            max_depth=10,
            max_items=100,
        )
    assert error.value.details["graph_path"] == ["approve"]
    assert error.value.details["unsupported_tools"] == ["write_file"]
