"""Resolve workflow dependencies from the existing authoritative resource catalogs."""

from collections.abc import Awaitable, Callable

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.workflow_bindings import WorkflowBindings
from zeekagent.application.workflow_schemas import SchemaProfile, invalid
from zeekagent.application.workflow_skills import freeze_skill
from zeekagent.configuration.agent_catalog import AgentCatalog, resolve_reference
from zeekagent.configuration.agent_selection import bind_definition
from zeekagent.configuration.mcp_bindings import freeze_tools, permits
from zeekagent.configuration.mcp_catalog import McpCatalog
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.skill_catalog import SkillCatalog
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.workflow_identity import dependency_digests
from zeekagent.domain.workflow_resources import (
    WorkflowDelegateBinding,
    WorkflowDependencies,
    WorkflowVersion,
)

SubgraphLookup = Callable[[str, str, str | None], Awaitable[WorkflowVersion]]


class WorkflowDependencyResolver:
    def __init__(
        self,
        agents: AgentCatalog,
        models: ModelResolver,
        mcp: McpCatalog,
        subgraph: SubgraphLookup,
        max_depth: int,
        max_items: int,
    ) -> None:
        self.agents, self.models, self.mcp, self.subgraph = agents, models, mcp, subgraph
        self.max_depth, self.max_items = max_depth, max_items

    async def resolve(
        self, bindings: WorkflowBindings, workspace_id: str | None
    ) -> WorkflowDependencies:
        result = WorkflowDependencies()
        document = bindings.document
        agent_nodes = any(node.type == "agent" for node in document.nodes.values())
        candidates = await self.agents.available(workspace_id) if agent_nodes else []
        mcp_nodes = any(
            node.type == "mcp_tool"
            or (node.type == "agent" and any(tool.startswith("mcp") for tool in node.tools))
            for node in document.nodes.values()
        )
        catalog = await freeze_tools(self.mcp, workspace_id) if mcp_nodes else []
        for name, node in document.nodes.items():
            path = "/nodes/" + name
            if node.type == "agent":
                agent = resolve_reference(candidates, node.agent_ref)
                if agent is None:
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND,
                        "The workflow Agent is unavailable.",
                        404,
                        details={"path": path + "/agent_ref"},
                    )
                if not agent.enabled:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "The workflow Agent is disabled.",
                        403,
                        details={"path": path + "/agent_ref"},
                    )
                binding = bind_definition(agent, candidates)
                for tool in node.tools:
                    native = tool in agent.effective_tools and not tool.startswith("mcp")
                    selected = [
                        item for item in catalog if tool in {item.tool.id, item.tool.qualified_name}
                    ]
                    allowed_mcp = (
                        binding.definition.type == "main"
                        and selected
                        and permits(binding.definition.tools, selected[0].tool)
                    )
                    if not native and not allowed_mcp:
                        raise invalid(
                            "The workflow tool is unavailable "
                            "or exceeds the Agent's declared tool set.",
                            path + "/tools",
                        )
                    if allowed_mcp:
                        result.agent_mcp.setdefault(name, []).append(selected[0])
                result.agents[name] = binding
                if "delegate_task" in node.tools:
                    children: list[WorkflowDelegateBinding] = []
                    for reference in binding.definition.sub_agents:
                        child = resolve_reference(candidates, reference)
                        if child is None or not child.enabled or child.definition.type != "sub":
                            continue
                        delegate_agent = bind_definition(child, candidates)
                        if (
                            binding.policy_mode == "plan"
                            and delegate_agent.definition.permission != "workspace_readonly"
                        ):
                            continue
                        if any(item.agent.id == delegate_agent.id for item in children):
                            continue
                        model = None
                        fallbacks = []
                        if delegate_agent.definition.model_ref:
                            model = await self.models.resolve(
                                workspace_id=workspace_id,
                                turn_model=delegate_agent.definition.model_ref,
                                turn_model_present=True,
                                session_model=None,
                            )
                            seen = {model.model_ref}
                            for reference in model.provider.fallback_model_refs:
                                if reference in seen:
                                    continue
                                fallback = await self.models.resolve(
                                    workspace_id=workspace_id,
                                    turn_model=reference,
                                    turn_model_present=True,
                                    session_model=None,
                                )
                                seen.add(fallback.model_ref)
                                fallbacks.append(fallback)
                        children.append(
                            WorkflowDelegateBinding(
                                agent=delegate_agent, model=model, fallbacks=fallbacks
                            )
                        )
                    result.delegates[name] = children
                if node.model_ref is not None:
                    model = await self.models.resolve(
                        workspace_id=workspace_id,
                        turn_model=node.model_ref,
                        turn_model_present=True,
                        session_model=None,
                    )
                    if not (model.profile.structured_output or model.profile.tool_calling):
                        raise ServiceError(
                            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                            "Workflow Agents require structured output or tool calling.",
                            422,
                            details={"path": path + "/model_ref"},
                        )
                    if node.tools and not model.profile.tool_calling:
                        raise ServiceError(
                            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                            "The workflow model does not support tools.",
                            422,
                            details={"path": path + "/tools"},
                        )
                    result.models[name] = model
                    fallbacks = []
                    seen = {model.model_ref}
                    for reference in model.provider.fallback_model_refs:
                        if reference in seen:
                            continue
                        candidate = await self.models.resolve(
                            workspace_id=workspace_id,
                            turn_model=reference,
                            turn_model_present=True,
                            session_model=None,
                        )
                        if not (
                            candidate.profile.structured_output or candidate.profile.tool_calling
                        ) or (node.tools and not candidate.profile.tool_calling):
                            raise ServiceError(
                                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                                "A workflow fallback model lacks required capabilities.",
                                422,
                                details={"path": path + "/model_ref"},
                            )
                        seen.add(candidate.model_ref)
                        fallbacks.append(candidate)
                    if fallbacks:
                        result.fallbacks[name] = fallbacks
            elif node.type == "mcp_tool":
                selected = [
                    item
                    for item in catalog
                    if node.server_ref
                    in {item.server.id, item.server.name, item.server.source.qualified_name}
                    and node.tool_name in {item.tool.name, item.tool.id, item.tool.qualified_name}
                ]
                if len(selected) != 1:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "Select one enabled MCP tool from an approved catalog.",
                        503,
                        details={"path": path},
                    )
                mcp_tool = selected[0]
                profile = SchemaProfile({}, self.max_depth, self.max_items)
                inputs = profile.resolve(mcp_tool.tool.input_schema, path + "/mcp/input_schema")
                bindings.require_type(bindings.inputs[name], inputs, path + "/input_schema")
                if mcp_tool.tool.output_schema is not None:
                    outputs = profile.resolve(
                        mcp_tool.tool.output_schema, path + "/mcp/output_schema"
                    )
                    bindings.require_type(outputs, bindings.outputs[name], path + "/output_schema")
                result.mcp[name] = mcp_tool
            elif node.type == "subgraph":
                version = await self.subgraph(node.workflow_ref, node.workflow_digest, workspace_id)
                if node.workflow_digest not in {
                    version.document_digest,
                    version.compiled_graph_digest,
                }:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The subgraph digest does not match the requested immutable version.",
                        409,
                        details={"path": path + "/workflow_digest"},
                    )
                profile = SchemaProfile(
                    version.document.definitions, self.max_depth, self.max_items
                )
                inputs = profile.resolve(
                    version.document.input_schema, path + "/subgraph/input_schema"
                )
                outputs = profile.resolve(
                    version.document.output_schema, path + "/subgraph/output_schema"
                )
                bindings.require_type(bindings.inputs[name], inputs, path + "/input_schema")
                bindings.require_type(outputs, bindings.outputs[name], path + "/output_schema")
                result.subgraphs[name] = version
        selected_skills = None
        captured = {}
        captured_bytes = captured_files = 0
        for name, frozen_agent in result.agents.items():
            references = {
                reference
                for item in [
                    frozen_agent,
                    *(child.agent for child in result.delegates.get(name, [])),
                ]
                for reference in item.definition.skills
            }
            result.skills[name] = []
            if not references:
                continue
            settings = self.agents.settings
            if selected_skills is None:
                selected_skills = await SkillCatalog(
                    self.agents.database, settings, settings.user_home
                ).available(workspace_id)
            for skill in selected_skills:
                if not skill.enabled or not references.intersection(
                    {"*", skill.id, skill.definition.name, skill.source.qualified_name}
                ):
                    continue
                if skill.id not in captured:
                    captured[skill.id] = await freeze_skill(
                        skill, ArtifactService(self.agents.database, settings), settings
                    )
                    frozen = captured[skill.id]
                    captured_bytes += sum(item.byte_length for item in frozen.resources.values())
                    captured_files += 1 + len(frozen.resources)
                captured_bytes += len(
                    canonical_json(captured[skill.id].model_dump(mode="json")).encode("utf-8")
                )
                if (
                    captured_bytes > settings.installations.max_package_bytes
                    or captured_files > settings.installations.max_files
                ):
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE,
                        "The workflow's combined skill content exceeds the package limits.",
                        413,
                    )
                result.skills[name].append(captured[skill.id])
        return result.model_copy(update={"digests": dependency_digests(result)}, deep=True)
