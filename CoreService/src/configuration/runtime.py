"""Prepare immutable run configuration from one bounded read of each source."""

from collections.abc import Awaitable, Callable

from pydantic import BaseModel, JsonValue, TypeAdapter, ValidationError
from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.configuration.agent_catalog import AgentCatalog, resolve_reference
from zeekagent.configuration.agent_mentions import requested_delegates
from zeekagent.configuration.agent_selection import bind_definition, select_main
from zeekagent.configuration.files import document_digest, load_document
from zeekagent.configuration.mcp_bindings import freeze_tools
from zeekagent.configuration.mcp_catalog import McpCatalog
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.reasoning import with_reasoning_effort
from zeekagent.configuration.skill_catalog import SkillCatalog
from zeekagent.configuration.skill_selection import validate_skill_selection
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.configuration.workflow_tools import freeze_workflows
from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.authorizations import OAuthSettings
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.exports import ExportSettings
from zeekagent.domain.forks import ForkSettings
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.models import Limits, MemorySettings, SearchSettings
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.processes import ProcessSettings
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.resources import Session
from zeekagent.domain.runs import RunConfiguration, SubagentBinding, TurnCreate
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.domain.web_tools import WebSettings
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.persistence.summary_tables import context_summaries
from zeekagent.persistence.transactions import Database


def overlay(base: BaseModel, *patches: JsonValue) -> dict[str, JsonValue]:
    value = base.model_dump(mode="json")
    for patch in patches:
        if not isinstance(patch, dict):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Configuration sections must be objects.", 422
            )
        value.update(patch)
    return value


async def apply_startup_limits(settings: AppSettings) -> None:
    document = await load_document(settings.data_dir, workspace=False)
    try:
        settings.allowed_origins = AppSettings.local_origins_only(
            TypeAdapter(list[str]).validate_python(
                document.settings.get("allowed_origins", settings.allowed_origins)
            )
        )
        settings.limits = Limits.model_validate(
            overlay(settings.limits, document.settings.get("limits", {}))
        )
        settings.exports = ExportSettings.model_validate(
            overlay(settings.exports, document.settings.get("exports", {}))
        )
        settings.working_copies = WorkingCopySettings.model_validate(
            overlay(settings.working_copies, document.settings.get("working_copies", {}))
        )
        settings.processes = ProcessSettings.model_validate(
            overlay(settings.processes, document.settings.get("processes", {}))
        )
        settings.web = WebSettings.model_validate(
            overlay(settings.web, document.settings.get("web", {}))
        )
        settings.sandbox = SandboxSettings.model_validate(
            overlay(settings.sandbox, document.settings.get("sandbox", {}))
        )
        settings.forks = ForkSettings.model_validate(
            overlay(settings.forks, document.settings.get("forks", {}))
        )
        settings.oauth = OAuthSettings.model_validate(
            overlay(settings.oauth, document.settings.get("oauth", {}))
        )
        settings.installations = InstallationSettings.model_validate(
            overlay(settings.installations, document.settings.get("installations", {}))
        )
    except (ValidationError, ValueError):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The service runtime limits are invalid.", 422
        ) from None


class RunConfigurationResolver:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        bind_agent: Callable[[str, str | None], Awaitable[AgentBinding]] | None = None,
    ) -> None:
        self.models = ModelResolver(database, settings)
        self.database = database
        self.settings = settings
        self.agent_catalog = AgentCatalog(database, settings)
        self.skill_catalog = SkillCatalog(database, settings, settings.user_home)
        self.mcp_catalog = McpCatalog(database, settings)
        self.bind_agent = bind_agent

    async def prepare(
        self,
        session: Session,
        request: TurnCreate,
        *,
        require_model: bool = True,
        conversation: bool = True,
    ) -> RunConfiguration:
        user, workspace = await self.models.documents(session.workspace_id)
        mode = request.mode or session.mode
        if not mode and conversation:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Choose a development mode before starting a conversation task.",
                422,
                details={"configuration_required": "mode"},
            )
        if not mode:
            mode = "deepbuild"
        agent = (
            await self.bind_agent(mode, session.workspace_id)
            if self.bind_agent
            else await select_main(self.agent_catalog, mode, session.workspace_id)
        )
        binding: ModelBinding | None = None
        try:
            binding = self.models.resolve_documents(
                user,
                workspace,
                workspace_id=session.workspace_id,
                turn_model=request.model_ref,
                turn_model_present="model_ref" in request.model_fields_set,
                session_model=session.model_ref,
                agent_model=agent.definition.model_ref,
            )
        except ServiceError as error:
            if require_model or error.details.get("configuration_required") != "model_ref":
                raise
        if binding is not None:
            binding = with_reasoning_effort(binding, session.reasoning_effort)
        fallback_bindings = []
        seen = {(binding.provider_resource_id, binding.profile.name)} if binding else set()
        for reference in binding.provider.fallback_model_refs if binding else []:
            candidate = self.models.resolve_documents(
                user,
                workspace,
                workspace_id=session.workspace_id,
                turn_model=reference,
                turn_model_present=True,
                session_model=None,
            )
            identity = (candidate.provider_resource_id, candidate.profile.name)
            if identity in seen:
                continue
            seen.add(identity)
            fallback_bindings.append(candidate)
        try:
            project_memory = workspace.settings.get("memory", {})
            if isinstance(project_memory, dict) and "embedding_provider_ref" in project_memory:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "The memory embedding provider is a service-level setting.",
                    422,
                )
            limits = Limits.model_validate(
                overlay(self.settings.limits, user.settings.get("limits", {}))
            )
            search = SearchSettings.model_validate(
                overlay(
                    self.settings.search,
                    user.settings.get("search", {}),
                    workspace.settings.get("search", {}),
                )
            )
            memory = MemorySettings.model_validate(
                overlay(
                    self.settings.memory,
                    user.settings.get("memory", {}),
                    workspace.settings.get("memory", {}),
                )
            )
            pipeline = PipelineSettings.model_validate(
                overlay(
                    self.settings.pipeline,
                    user.settings.get("pipeline", {}),
                    workspace.settings.get("pipeline", {}),
                )
            )
            context = ContextSettings.model_validate(
                overlay(
                    self.settings.context,
                    user.settings.get("context", {}),
                    workspace.settings.get("context", {}),
                )
            )
        except ValidationError:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The effective run settings are invalid.", 422
            ) from None
        permissions = tool_permissions(session.permission_level)
        permissions.agent = AgentToolLimit(
            permission=agent.definition.permission,
            allowed_tools=agent.definition.tools,
            plan_write_exception=agent.policy_mode == "plan",
        )
        children: list[SubagentBinding] = []
        candidates = await self.agent_catalog.available(session.workspace_id)
        for reference in agent.definition.sub_agents if conversation else []:
            child = resolve_reference(candidates, reference)
            if child is None or not child.enabled or child.definition.type != "sub":
                continue
            selected = bind_definition(child, candidates)
            if (
                agent.policy_mode == "plan"
                and selected.definition.permission != "workspace_readonly"
            ):
                continue
            model = (
                self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=None,
                    turn_model_present=False,
                    session_model=None,
                    agent_model=selected.definition.model_ref,
                )
                if selected.definition.model_ref
                else binding
            )
            child_fallbacks: list[ModelBinding] = []
            if model is None:
                continue
            for model_ref in model.provider.fallback_model_refs:
                candidate = self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=model_ref,
                    turn_model_present=True,
                    session_model=None,
                )
                if candidate.model_ref != model.model_ref and all(
                    item.model_ref != candidate.model_ref for item in child_fallbacks
                ):
                    child_fallbacks.append(candidate)
            if all(item.agent.id != selected.id for item in children):
                children.append(
                    SubagentBinding(agent=selected, model=model, fallbacks=child_fallbacks)
                )
        known = {
            name
            for item in candidates
            for name in (item.id, item.definition.name, item.source.qualified_name)
        }
        forced = requested_delegates(request.input, children, known) if conversation else []
        if forced and any(
            limit.allowed_tools is not None and "delegate_task" not in limit.allowed_tools
            for limit in permissions.limits("frozen")
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected mode does not permit delegation.", 403
            )
        intent_binding: ModelBinding | None = None
        intent_fallbacks: list[ModelBinding] = []
        if conversation and pipeline.enabled and pipeline.intent != "off":
            intent_binding = (
                self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=pipeline.intent_model_ref,
                    turn_model_present=True,
                    session_model=None,
                )
                if pipeline.intent_model_ref
                else binding
            )
            for reference in intent_binding.provider.fallback_model_refs if intent_binding else []:
                candidate = self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=reference,
                    turn_model_present=True,
                    session_model=None,
                )
                if (
                    intent_binding is not None
                    and candidate.model_ref != intent_binding.model_ref
                    and all(item.model_ref != candidate.model_ref for item in intent_fallbacks)
                ):
                    intent_fallbacks.append(candidate)
        summary_binding: ModelBinding | None = None
        summary_fallbacks: list[ModelBinding] = []
        if context.summary_model_ref:
            summary_binding = self.models.resolve_documents(
                user,
                workspace,
                workspace_id=session.workspace_id,
                turn_model=context.summary_model_ref,
                turn_model_present=True,
                session_model=None,
            )
            for reference in summary_binding.provider.fallback_model_refs:
                candidate = self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=reference,
                    turn_model_present=True,
                    session_model=None,
                )
                if candidate.model_ref != summary_binding.model_ref and all(
                    item.model_ref != candidate.model_ref for item in summary_fallbacks
                ):
                    summary_fallbacks.append(candidate)
        extraction_binding: ModelBinding | None = None
        extraction_fallbacks: list[ModelBinding] = []
        if memory.automatic_extraction:
            extraction_binding = (
                self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=memory.extraction_model_ref,
                    turn_model_present=True,
                    session_model=None,
                )
                if memory.extraction_model_ref
                else binding
            )
            for reference in (
                extraction_binding.provider.fallback_model_refs if extraction_binding else []
            ):
                candidate = self.models.resolve_documents(
                    user,
                    workspace,
                    workspace_id=session.workspace_id,
                    turn_model=reference,
                    turn_model_present=True,
                    session_model=None,
                )
                if (
                    extraction_binding is not None
                    and candidate.model_ref != extraction_binding.model_ref
                    and all(item.model_ref != candidate.model_ref for item in extraction_fallbacks)
                ):
                    extraction_fallbacks.append(candidate)
        async with self.database.engine.connect() as connection:
            manual_summaries = list(
                await connection.scalars(
                    select(context_summaries.c.artifact_id)
                    .where(
                        context_summaries.c.session_id == session.id,
                        context_summaries.c.context_epoch == session.context_epoch,
                        context_summaries.c.kind == "manual",
                        context_summaries.c.active.is_(True),
                    )
                    .order_by(context_summaries.c.created_at, context_summaries.c.artifact_id)
                )
            )
        skills = (
            await self.skill_catalog.available(session.workspace_id)
            if request.input.selected_skill_ids
            or not conversation
            or any(item.definition.skills for item in [agent, *(child.agent for child in children)])
            else []
        )
        validate_skill_selection(request.input.selected_skill_ids, skills, agent)
        # Standalone workflows retain their declared node/agent permission intersection;
        # coordinated build ownership belongs only to conversation task orchestration.
        collaboration_mode = agent.definition.collaboration_mode if conversation else "none"
        return RunConfiguration(
            manual_summary_ids=manual_summaries,
            mode=request.mode or session.mode,
            collaboration_mode=collaboration_mode,
            development_id=None,
            model_ref=binding.model_ref if binding else None,
            model_binding=binding,
            agent_binding=agent,
            subagent_bindings=children,
            forced_agent_ids=forced,
            pipeline=pipeline.model_dump(mode="json"),
            context=context.model_dump(mode="json"),
            summary_binding=summary_binding,
            summary_fallback_bindings=summary_fallbacks,
            extraction_binding=extraction_binding,
            extraction_fallback_bindings=extraction_fallbacks,
            intent_binding=intent_binding,
            intent_fallback_bindings=intent_fallbacks,
            fallback_bindings=fallback_bindings,
            workspace_id=session.workspace_id,
            execution_mode=session.execution_mode,
            context_epoch=session.context_epoch,
            limits=limits.model_dump(mode="json"),
            search=search.model_dump(mode="json"),
            web=self.settings.web.model_dump(mode="json"),
            sandbox=self.settings.sandbox.model_dump(mode="json"),
            memory=memory.model_dump(mode="json"),
            tool_permissions=permissions.model_dump(mode="json"),
            skills=[skill.model_dump(mode="json") for skill in skills],
            mcp_tools=await freeze_tools(self.mcp_catalog, session.workspace_id),
            workflow_tools=await freeze_workflows(
                self.database, self.settings, session.workspace_id
            )
            if conversation and "run_workflow" in agent.definition.tools
            else [],
            source_digests={"user": document_digest(user), "workspace": document_digest(workspace)},
        )
