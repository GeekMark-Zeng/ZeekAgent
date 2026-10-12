"""Workflow dependency resolution uses authoritative catalogs without launching execution."""

import pytest

from tests.api.test_events import app as app
from tests.api.test_workflow_conversion import document as document
from zeekagent.application.workflow_dependencies import WorkflowDependencyResolver
from zeekagent.application.workflow_validation import validate_local
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workflows import WorkflowDocument


@pytest.fixture
def agent_document(document):
    node = document["nodes"]["draft"]
    node["model_ref"] = None
    document.update(
        nodes={"draft": node},
        loops=[],
        reducers={},
        edges=[{"from": "draft", "to": "END"}],
        output_bindings={"text": {"from": "/nodes/draft/output/text"}},
    )
    return document


@pytest.fixture
def resolver(app):
    async def lookup(reference, digest, workspace_id):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Unknown subgraph.", 404)

    return WorkflowDependencyResolver(
        app.state.agents.catalog,
        ModelResolver(app.state.connections.business, app.state.agents.catalog.settings),
        app.state.mcp_servers.catalog,
        lookup,
        64,
        100_000,
    )


async def resolve(resolver, document):
    return await resolver.resolve(
        validate_local(WorkflowDocument.model_validate(document), 64, 100_000), None
    )


async def test_builtin_agent_is_frozen_with_inherited_model_left_for_run(resolver, agent_document):
    result = await resolve(resolver, agent_document)
    assert result.agents["draft"].definition.name == "deepbuild"
    assert result.models == {}
    assert result.digests["draft"].startswith("sha256:")
    assert (await resolve(resolver, agent_document)).digests == result.digests


async def test_workflow_delegates_freeze_child_identity_and_retain_resource_references(
    resolver, agent_document
):
    from zeekagent.domain.workflow_identity import dependency_digests
    from zeekagent.persistence.workflow_versions import references

    agent_document["nodes"]["draft"]["tools"] = ["delegate_task", "read_file"]
    result = await resolve(resolver, agent_document)
    delegates = result.delegates["draft"]
    assert "researcher" in {item.agent.definition.name for item in delegates}
    assert all(item.model is None for item in delegates)
    assert all(("agent", item.agent.id) in references(result) for item in delegates)
    original = result.digests["draft"]
    delegates[0].agent.definition = delegates[0].agent.definition.model_copy(
        update={"system_prompt": "Changed after freezing"}
    )
    assert dependency_digests(result)["draft"] != original


async def test_workflow_delegate_explicit_model_and_fallback_are_frozen(
    app, resolver, agent_document
):
    from tests.integrations.test_models import binding
    from zeekagent.domain.providers import ProviderCreate
    from zeekagent.persistence.workflow_versions import references

    primary = binding("openai_chat").provider.model_dump(mode="json")
    primary["fallback_model_refs"] = ["secondary/test-model"]
    secondary = binding("openai_chat").provider.model_dump(mode="json")
    secondary["name"] = "secondary"
    for name, definition in (("primary", primary), ("secondary", secondary)):
        await app.state.providers.create(
            ProviderCreate(definition=definition, write_scope={"scope": "user"}, enabled=True), name
        )
    await app.state.agents.create(
        AgentCreate.model_validate(
            {
                "definition": {
                    "name": "researcher",
                    "type": "sub",
                    "extends": "builtin",
                    "model_ref": "test/test-model",
                },
                "write_scope": {"scope": "user"},
                "enabled": True,
            }
        ),
        "configured-researcher",
    )
    agent_document["nodes"]["draft"]["tools"] = ["delegate_task"]
    result = await resolve(resolver, agent_document)
    researcher = next(
        item for item in result.delegates["draft"] if item.agent.definition.name == "researcher"
    )
    assert researcher.model.model_ref == "test/test-model"
    assert [item.model_ref for item in researcher.fallbacks] == ["secondary/test-model"]
    retained = references(result)
    assert ("provider", researcher.model.provider_resource_id) in retained
    assert ("provider", researcher.fallbacks[0].provider_resource_id) in retained


async def test_unknown_agent_is_not_replaced_by_build(resolver, agent_document):
    agent_document["nodes"]["draft"]["agent_ref"] = "missing"
    with pytest.raises(ServiceError) as error:
        await resolve(resolver, agent_document)
    assert error.value.code == ErrorCode.RESOURCE_NOT_FOUND


async def test_workflow_cannot_widen_a_reviewers_tool_permissions(resolver, agent_document):
    agent_document["nodes"]["draft"].update(agent_ref="builtin:code-reviewer", tools=["write_file"])
    with pytest.raises(ServiceError) as error:
        await resolve(resolver, agent_document)
    assert error.value.details["path"] == "/nodes/draft/tools"


async def test_disabled_custom_agent_is_rejected(app, resolver, agent_document):
    created = await app.state.agents.create(
        AgentCreate.model_validate(
            {
                "definition": {
                    "name": "disabled",
                    "type": "main",
                    "description": "Disabled",
                    "system_prompt": "Read",
                },
                "write_scope": {"scope": "user"},
                "enabled": False,
            }
        ),
        "disabled-agent",
    )
    agent_document["nodes"]["draft"]["agent_ref"] = created.body["id"]
    with pytest.raises(ServiceError) as error:
        await resolve(resolver, agent_document)
    assert error.value.code == ErrorCode.PERMISSION_DENIED


async def test_mcp_requires_an_enabled_approved_catalog_before_version_creation(
    resolver, agent_document
):
    node = agent_document["nodes"]["draft"]
    agent_document["nodes"]["draft"] = {
        "type": "mcp_tool",
        "server_ref": "missing",
        "tool_name": "generate",
        "input_schema": node["input_schema"],
        "output_schema": node["output_schema"],
        "bindings": node["bindings"],
    }
    with pytest.raises(ServiceError) as error:
        await resolve(resolver, agent_document)
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


async def test_subgraph_lookup_uses_the_explicit_reference_and_digest(resolver, agent_document):
    node = agent_document["nodes"]["draft"]
    agent_document["nodes"]["draft"] = {
        "type": "subgraph",
        "workflow_ref": "child@1",
        "workflow_digest": "sha256:" + "a" * 64,
        "input_schema": node["input_schema"],
        "output_schema": node["output_schema"],
        "bindings": node["bindings"],
    }
    seen = []

    async def lookup(*args):
        seen.append(args)
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Missing child.", 404)

    resolver.subgraph = lookup
    with pytest.raises(ServiceError):
        await resolve(resolver, agent_document)
    assert seen == [("child@1", "sha256:" + "a" * 64, None)]


@pytest.fixture
def mcp_binding(monkeypatch, agent_document):
    now = utc_now()
    binding = McpToolBinding.model_validate(
        {
            "server": {
                "id": "server",
                "name": "formatter",
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "connection": {
                    "transport": "streamable_http",
                    "url": "https://mcp.example/mcp",
                    "auth": {"type": "none"},
                },
                "source": {
                    "scope": "user_zeek",
                    "qualified_name": "user:formatter",
                    "writable": True,
                    "digest": "sha256:" + "a" * 64,
                },
                "enabled": True,
                "authorization_status": "not_required",
            },
            "tool": {
                "id": "mcp_tool_format",
                "name": "format",
                "qualified_name": "mcp:server/format",
                "server_id": "server",
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "input_schema": agent_document["$defs"]["Topic"],
                "output_schema": agent_document["$defs"]["Draft"],
                "enabled": True,
                "catalog_approved": True,
                "catalog_digest": "sha256:" + "b" * 64,
            },
        }
    )

    async def frozen(catalog, workspace_id):
        return [binding]

    monkeypatch.setattr("zeekagent.application.workflow_dependencies.freeze_tools", frozen)
    return binding


async def test_mcp_schema_and_identity_are_frozen_from_selected_catalog(
    resolver, agent_document, mcp_binding
):
    node = agent_document["nodes"]["draft"]
    agent_document["nodes"]["draft"] = {
        "type": "mcp_tool",
        "server_ref": "formatter",
        "tool_name": "format",
        "input_schema": node["input_schema"],
        "output_schema": node["output_schema"],
        "bindings": node["bindings"],
    }
    result = await resolve(resolver, agent_document)
    assert result.mcp["draft"] == mcp_binding
    assert set(result.digests) == {"draft"}
    mcp_binding.tool.output_schema["properties"]["text"] = {"type": "number"}
    assert result.mcp["draft"].tool.output_schema["properties"]["text"] == {"type": "string"}
    with pytest.raises(ServiceError) as error:
        await resolve(resolver, agent_document)
    assert error.value.details["path"] == "/nodes/draft/output_schema"


async def test_agent_mcp_dependencies_have_separate_node_scopes(
    resolver, agent_document, mcp_binding
):
    agent_document["nodes"]["draft"]["tools"] = [mcp_binding.tool.qualified_name]
    result = await resolve(resolver, agent_document)
    assert result.agent_mcp == {"draft": [mcp_binding]}
    assert result.mcp == {}


@pytest.mark.parametrize("compatible", [True, False])
async def test_explicit_workflow_model_freezes_and_validates_fallbacks(
    app, resolver, agent_document, compatible
):
    from tests.integrations.test_models import binding
    from zeekagent.domain.providers import ProviderCreate
    from zeekagent.persistence.workflow_versions import references

    primary = binding("openai_chat").provider.model_dump(mode="json")
    primary["fallback_model_refs"] = ["secondary/test-model"]
    secondary = binding("openai_chat").provider.model_dump(mode="json")
    secondary["name"] = "secondary"
    secondary["model_profiles"][0].update(structured_output=compatible, tool_calling=compatible)
    for name, definition in (("primary", primary), ("secondary", secondary)):
        await app.state.providers.create(
            ProviderCreate(definition=definition, write_scope={"scope": "user"}, enabled=True), name
        )
    agent_document["nodes"]["draft"]["model_ref"] = "test/test-model"
    if not compatible:
        with pytest.raises(ServiceError) as error:
            await resolve(resolver, agent_document)
        assert error.value.code == ErrorCode.MODEL_CAPABILITY_UNSUPPORTED
        return
    result = await resolve(resolver, agent_document)
    assert [model.model_ref for model in result.fallbacks["draft"]] == ["secondary/test-model"]
    referenced = references(result)
    assert ("provider", result.models["draft"].provider_resource_id) in referenced
    assert ("provider", result.fallbacks["draft"][0].provider_resource_id) in referenced
