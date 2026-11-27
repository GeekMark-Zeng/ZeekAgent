"""FastAPI application factory and process-owned resource lifecycle."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from functools import partial

import httpx
import httpx2
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from zeekagent import __version__
from zeekagent.config import AppSettings
from zeekagent.domain.approvals import Approval
from zeekagent.domain.errors import ErrorCode, ErrorResponse, ServiceError
from zeekagent.modules.agent.api.agents import AgentService
from zeekagent.modules.agent.api.driver import RunDriver
from zeekagent.modules.agent.api.run_continuations import RunContinuationService, prepare_review
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.api.workflow_debug import WorkflowDebugService
from zeekagent.modules.agent.api.workflow_runs import WorkflowRunService
from zeekagent.modules.agent.api.workflow_state_edits import WorkflowStateEdits
from zeekagent.modules.agent.api.workflow_versions import WorkflowVersionService
from zeekagent.modules.agent.api.workflows import WorkflowService
from zeekagent.modules.capabilities.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.modules.capabilities.models.api.embeddings import EmbeddingFactory
from zeekagent.modules.capabilities.models.api.models import ModelFactory, NativeAdapterImports
from zeekagent.modules.capabilities.web.api.gists import GistClient
from zeekagent.modules.context.api.manual_compression import ManualCompressionService
from zeekagent.modules.execution.api.approvals import ApprovalService
from zeekagent.modules.execution.api.authorizations import AuthorizationService
from zeekagent.modules.execution.api.changesets import ChangeSetService
from zeekagent.modules.execution.api.container_runtime import ContainerRuntime
from zeekagent.modules.execution.api.credentials import CredentialService
from zeekagent.modules.execution.api.embedding_tests import EmbeddingTests
from zeekagent.modules.execution.api.git_operations import GitOperationService
from zeekagent.modules.execution.api.grants import GrantService
from zeekagent.modules.execution.api.job_approvals import JobApprovalService
from zeekagent.modules.execution.api.job_models import StructuredJobModel
from zeekagent.modules.execution.api.mcp_connections import McpConnectionService
from zeekagent.modules.execution.api.mcp_servers import McpServerService
from zeekagent.modules.execution.api.model_discovery import ModelDiscovery
from zeekagent.modules.execution.api.model_selection import ModelResolver, UserCoordinatorModels
from zeekagent.modules.execution.api.operations import OperationService
from zeekagent.modules.execution.api.plugins import PluginService
from zeekagent.modules.execution.api.policy import ModelTargetPolicy
from zeekagent.modules.execution.api.processes import ProcessService
from zeekagent.modules.execution.api.provider_tests import ProviderTests
from zeekagent.modules.execution.api.providers import ProviderService
from zeekagent.modules.execution.api.resources import ResourceService
from zeekagent.modules.execution.api.runtime import RunConfigurationResolver, apply_startup_limits
from zeekagent.modules.execution.api.skills import SkillService
from zeekagent.modules.execution.api.workflow_conversion import WorkflowConversionService
from zeekagent.modules.execution.api.workspace_files import (
    WorkspaceFileService,
    verify_workspace_identity,
)
from zeekagent.modules.hyperagent.api.directory import HyperAgent
from zeekagent.modules.hyperagent.api.targets import WorkspaceTargetSelection
from zeekagent.modules.memory.api.memories import MemoryService
from zeekagent.modules.memory.api.memory_extraction import MemoryExtractionService
from zeekagent.modules.memory.api.semantic_memory import SemanticMemoryIndex
from zeekagent.modules.service.internal.api.agent_task_routes import router as agent_tasks_router
from zeekagent.modules.service.internal.api.agents import router as agents_router
from zeekagent.modules.service.internal.api.approvals import router as approvals_router
from zeekagent.modules.service.internal.api.artifacts import router as artifacts_router
from zeekagent.modules.service.internal.api.authorizations import router as authorizations_router
from zeekagent.modules.service.internal.api.browser_hosts import router as browser_hosts_router
from zeekagent.modules.service.internal.api.change_views import router as change_views_router
from zeekagent.modules.service.internal.api.changesets import router as changesets_router
from zeekagent.modules.service.internal.api.commands import router as commands_router
from zeekagent.modules.service.internal.api.contexts import router as contexts_router
from zeekagent.modules.service.internal.api.conversations import router as conversations_router
from zeekagent.modules.service.internal.api.credentials import router as credentials_router
from zeekagent.modules.service.internal.api.development_routes import router as developments_router
from zeekagent.modules.service.internal.api.events import router as events_router
from zeekagent.modules.service.internal.api.execution import router as execution_router
from zeekagent.modules.service.internal.api.exports import router as exports_router
from zeekagent.modules.service.internal.api.forks import router as forks_router
from zeekagent.modules.service.internal.api.git_operations import router as git_operations_router
from zeekagent.modules.service.internal.api.hyperagent import router as hyperagent_router
from zeekagent.modules.service.internal.api.hyperagent import workspace_policy_router
from zeekagent.modules.service.internal.api.installations import router as installations_router
from zeekagent.modules.service.internal.api.jobs import router as jobs_router
from zeekagent.modules.service.internal.api.lifecycle import (
    LifecycleGateMiddleware,
    visible_resources,
)
from zeekagent.modules.service.internal.api.mcp_connections import router as mcp_connections_router
from zeekagent.modules.service.internal.api.mcp_servers import router as mcp_servers_router
from zeekagent.modules.service.internal.api.memories import router as memories_router
from zeekagent.modules.service.internal.api.memory_indexes import router as memory_indexes_router
from zeekagent.modules.service.internal.api.middleware import (
    JSONBodyMiddleware,
    LocalAccessMiddleware,
    apply_transport_headers,
)
from zeekagent.modules.service.internal.api.operations import router as operations_router
from zeekagent.modules.service.internal.api.processes import router as processes_router
from zeekagent.modules.service.internal.api.providers import router as providers_router
from zeekagent.modules.service.internal.api.runs import router as runs_router
from zeekagent.modules.service.internal.api.settings import router as settings_router
from zeekagent.modules.service.internal.api.skills import router as skills_router
from zeekagent.modules.service.internal.api.status import capabilities, health, ready
from zeekagent.modules.service.internal.api.workflow_conversion import (
    router as workflow_conversion_router,
)
from zeekagent.modules.service.internal.api.workflow_debug import router as workflow_debug_router
from zeekagent.modules.service.internal.api.workflows import router as workflows_router
from zeekagent.modules.service.internal.api.working_copies import router as working_copies_router
from zeekagent.modules.service.internal.api.workspace_file_events import (
    router as workspace_file_events_router,
)
from zeekagent.modules.service.internal.api.workspace_locations import (
    router as workspace_locations_router,
)
from zeekagent.modules.service.internal.api.workspace_transfer import (
    router as workspace_transfer_router,
)
from zeekagent.modules.service.internal.application.blob_retention import BlobRetention
from zeekagent.modules.service.internal.application.checkpoint_retention import CheckpointRetention
from zeekagent.modules.service.internal.application.commands import CommandService
from zeekagent.modules.service.internal.application.exports import ExportService
from zeekagent.modules.service.internal.application.fork_previews import ForkPreviewService
from zeekagent.modules.service.internal.application.forks import ForkService
from zeekagent.modules.service.internal.application.hyper_conversation import interpret_turn
from zeekagent.modules.service.internal.application.hyper_execution_settings import (
    WorkItemSettingsService,
)
from zeekagent.modules.service.internal.application.hyper_experience import extract_experience
from zeekagent.modules.service.internal.application.hyper_planning import (
    CoordinatorWorker,
)
from zeekagent.modules.service.internal.application.hyper_workspace_registration import (
    WorkspaceRegistrationService,
)
from zeekagent.modules.service.internal.application.index_rebuild import IndexRebuildService
from zeekagent.modules.service.internal.application.installation_plans import (
    InstallationPlanService,
)
from zeekagent.modules.service.internal.application.installations import InstallationWorker
from zeekagent.modules.service.internal.application.maintenance import retain_events
from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle
from zeekagent.modules.service.internal.application.session_starts import SessionStartService
from zeekagent.modules.service.internal.application.session_titles import SessionTitleService
from zeekagent.modules.service.internal.application.settings import SettingsService
from zeekagent.modules.service.internal.application.share_previews import SharePreviewService
from zeekagent.modules.service.internal.application.shares import SharePublisher
from zeekagent.modules.service.internal.application.task_cache_retention import TaskCacheRetention
from zeekagent.modules.service.internal.application.workflow_drafting import WorkflowDraftingService
from zeekagent.modules.service.internal.application.workspace_export import WorkspaceExportService
from zeekagent.modules.service.internal.application.workspace_import import WorkspaceImportService
from zeekagent.modules.service.internal.runtime.dispatcher import RunDispatcher
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.change_documents import ChangeDocuments
from zeekagent.modules.storage.api.connections import Connections
from zeekagent.modules.storage.api.event_log import EventLog
from zeekagent.modules.storage.api.hyper_chat import ConversationTurnJournal
from zeekagent.modules.storage.api.hyperagent import (
    NotificationJournal,
    ObjectiveJournal,
    PlanningJournal,
    TargetJournal,
    WorkItemQueue,
    WorkspaceDirectory,
    maintain_profiles,
    publish_notifications,
    publish_review,
)
from zeekagent.modules.storage.api.jobs import JobService
from zeekagent.modules.storage.api.semantic_index import SemanticIndexBackend
from zeekagent.modules.storage.api.startup_recovery import StartupReviewQueue
from zeekagent.modules.storage.api.transactions import Transaction


def create_app(
    settings: AppSettings | None = None,
    *,
    start_executor: bool = True,
    browser_host_secret: str | None = None,
    model_transport: httpx2.AsyncBaseTransport | None = None,
    gist_transport: httpx.AsyncBaseTransport | None = None,
    web_transport: httpx.AsyncBaseTransport | None = None,
    mcp_transport: httpx2.AsyncBaseTransport | None = None,
    oauth_transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or AppSettings.from_environment()
    baseline_settings = settings.model_copy(deep=True)
    connections = Connections(settings)
    browser_host = DesktopBrowserHost(browser_host_secret)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await apply_startup_limits(settings)
        await connections.open()
        maintenance: asyncio.Task[None] | None = None
        notice_worker: asyncio.Task[None] | None = None
        profile_worker: asyncio.Task[None] | None = None
        reference_worker: asyncio.Task[None] | None = None
        dispatcher: RunDispatcher | None = None
        job_dispatcher: JobDispatcher | None = None
        driver: RunDriver | None = None
        native_imports = NativeAdapterImports()
        try:
            assert connections.business is not None
            if start_executor:
                for binding in await StartupReviewQueue(connections.business).interrupted_models():
                    native_imports.prepare(binding)
            app.state.settings_service = SettingsService(
                connections.business, baseline_settings, settings
            )
            await app.state.settings_service.recover()
            app.state.artifacts = ArtifactService(connections.business, settings)
            app.state.change_documents = ChangeDocuments()
            assert connections.store is not None
            user_models = UserCoordinatorModels(ModelResolver(connections.business, settings))
            app.state.memories = MemoryService(
                connections.business, connections.store, coordination_models=user_models.load
            )
            await app.state.memories.initialize()
            app.state.credentials = CredentialService(connections.business)
            app.state.agents = AgentService(connections.business, settings)
            await app.state.agents.recover()
            app.state.skills = SkillService(connections.business, settings, settings.user_home)
            await app.state.skills.recover()
            app.state.mcp_servers = McpServerService(connections.business, settings)
            await app.state.mcp_servers.recover()
            app.state.providers = ProviderService(
                connections.business, settings, app.state.credentials
            )
            await app.state.providers.recover()
            app.state.jobs = JobService(connections.business)
            app.state.operations = OperationService(connections.business, app.state.artifacts)
            targets = TargetJournal(connections.business, WorkspaceTargetSelection())
            app.state.workspace_registrations = WorkspaceRegistrationService(
                app.state.jobs,
                app.state.operations,
                settings.data_dir,
                targets.bind_registered_directory,
            )
            planning = PlanningJournal(
                connections.business,
                app.state.jobs,
                user_models.load,
                targets,
                settings.limits.concurrent_runs,
                app.state.workspace_registrations.records,
            )
            task_queue = WorkItemQueue(connections.business, settings.limits.concurrent_runs)
            objective_journal = ObjectiveJournal(
                connections.business,
                targets.policy,
                task_queue,
                planning if start_executor else None,
                app.state.memories.coordination,
                verify_workspace_identity,
                registrations=app.state.workspace_registrations.records,
            )
            app.state.hyper_chat = ConversationTurnJournal(connections.business, user_models.load)
            app.state.hyperagent = HyperAgent(
                WorkspaceDirectory(connections.business),
                objective_journal,
                planning,
                targets,
                task_queue,
                NotificationJournal(connections.business),
            )
            assert connections.saver is not None
            app.state.lifecycle = ResourceLifecycle(
                connections.business,
                app.state.jobs,
                app.state.artifacts,
                connections.saver,
                settings,
            )
            app.state.plugins = PluginService(connections.business, settings)
            app.state.installation_plans = InstallationPlanService(
                app.state.artifacts, app.state.jobs, settings
            )
            app.state.installations = InstallationWorker(app.state.installation_plans)
            app.state.working_copies = WorkspaceFileService(
                connections.business, settings, app.state.jobs, app.state.artifacts
            )
            app.state.fork_previews = ForkPreviewService(
                connections.business, app.state.artifacts, settings.forks
            )
            app.state.forks = ForkService(
                connections.business, app.state.jobs, app.state.working_copies, app.state.agents
            )
            app.state.exports = ExportService(
                connections.business, app.state.jobs, app.state.artifacts, settings.exports
            )
            await app.state.operations.recover()
            app.state.container_runtime = ContainerRuntime(connections.business, settings)
            await app.state.container_runtime.initialize()
            app.state.processes = ProcessService(
                connections.business,
                app.state.artifacts,
                settings.processes,
                browser_host=browser_host,
            )
            await app.state.processes.recover()
            app.state.changesets = ChangeSetService(
                connections.business, app.state.working_copies, app.state.jobs
            )
            app.state.share_previews = SharePreviewService(
                connections.business, app.state.jobs, app.state.artifacts, settings.exports
            )
            app.state.share_publisher = SharePublisher(
                app.state.credentials,
                app.state.operations,
                GistClient(settings.exports.gist_total_bytes * 6 + 65536, transport=gist_transport),
            )
            app.state.approvals = ApprovalService(connections.business)
            app.state.grants = GrantService(connections.business)
            await app.state.approvals.expire()
            app.state.workflow_conversion = WorkflowConversionService(
                connections.business,
                settings.max_request_bytes,
                settings.max_document_depth,
                settings.max_document_items,
            )
            app.state.workflows = WorkflowService(
                connections.business,
                settings,
                settings.max_request_bytes,
                settings.max_document_depth,
                settings.max_document_items,
            )
            await app.state.workflows.recover()
            app.state.workspace_exports = WorkspaceExportService(
                app.state.jobs,
                app.state.artifacts,
                app.state.memories,
                app.state.agents,
                app.state.skills,
                app.state.workflows,
                settings,
            )
            app.state.workspace_imports = WorkspaceImportService(
                app.state.workspace_exports, app.state.working_copies
            )
            app.state.workflow_versions = WorkflowVersionService(
                app.state.workflows,
                app.state.agents.catalog,
                app.state.mcp_servers.catalog,
                ModelResolver(connections.business, settings),
            )
            app.state.workflows.compile_initial = app.state.workflow_versions.prepare
            capacity = asyncio.Semaphore(settings.limits.concurrent_model_requests)
            app.state.memories.semantic = SemanticMemoryIndex(
                app.state.providers,
                settings,
                EmbeddingFactory(
                    app.state.credentials,
                    ModelTargetPolicy(connections.business, settings).authorize_embedding,
                    max_response_bytes=settings.max_request_bytes,
                    transport=model_transport,
                ),
                capacity,
                storage=SemanticIndexBackend(connections.business, settings.data_dir / "zeek.db"),
                read_model_documents=partial(
                    ModelResolver(connections.business, settings).documents, None
                ),
                read_workspace_settings=app.state.settings_service.get,
            )
            app.state.runs = RunService(
                connections.business,
                settings,
                prepare_configuration=RunConfigurationResolver(
                    connections.business, settings, bind_agent=app.state.agents.bind_main
                ).prepare
                if start_executor
                else None,
                prepare_workspace=app.state.working_copies.prepare_session,
                prepare_model_import=native_imports.prepare if start_executor else None,
            )
            app.state.workflow_runs = WorkflowRunService(
                app.state.runs, app.state.workflow_versions
            )
            app.state.workflow_state_edits = WorkflowStateEdits(
                WorkflowDebugService(app.state.runs, app.state.workflow_versions, connections.saver)
            )
            await app.state.workflow_state_edits.recover()
            app.state.events = EventLog(connections.business, batch_size=settings.events.batch_size)
            app.state.memory_extraction = MemoryExtractionService(
                app.state.jobs,
                app.state.memories,
                StructuredJobModel(
                    ModelFactory(
                        app.state.credentials,
                        ModelTargetPolicy(connections.business, settings).authorize,
                        transport=model_transport,
                        data_dir=settings.data_dir,
                    ),
                    capacity,
                ),
            )
            app.state.runs.on_success = app.state.memory_extraction.accept_finished
            app.state.runs.development_router_model = app.state.memory_extraction.model
            app.state.session_starts = SessionStartService(
                ResourceService(
                    connections.business,
                    app.state.working_copies.allocate,
                    verify_agent=app.state.agents.validate_main,
                ),
                app.state.runs,
                RunConfigurationResolver(
                    connections.business,
                    settings,
                    bind_agent=app.state.agents.bind_main,
                ),
                app.state.memory_extraction.model,
            )
            app.state.work_item_settings = WorkItemSettingsService(
                app.state.session_starts, app.state.settings_service
            )
            app.state.hyperagent.objectives.settings_control = app.state.work_item_settings.control
            app.state.index_rebuild = IndexRebuildService(app.state.jobs, app.state.memories)
            app.state.commands = CommandService(
                connections.business,
                settings,
                ResourceService(
                    connections.business,
                    app.state.working_copies.allocate,
                    verify_agent=app.state.agents.validate_main,
                ),
                app.state.fork_previews,
                app.state.exports,
            )
            app.state.manual_compression = ManualCompressionService(
                ArtifactService(connections.business, settings),
                RunConfigurationResolver(connections.business, settings),
                app.state.memory_extraction.model,
            )
            app.state.workflow_drafting = WorkflowDraftingService(
                app.state.workflow_conversion,
                app.state.jobs,
                RunConfigurationResolver(connections.business, settings),
                app.state.memory_extraction.model,
            )
            assert connections.saver is not None
            run_continuations = RunContinuationService(app.state.runs, connections.saver)
            job_approvals = JobApprovalService(app.state.jobs, app.state.approvals)
            app.state.job_approvals = job_approvals
            app.state.git_operations = GitOperationService(
                app.state.jobs,
                app.state.working_copies,
                app.state.operations,
                job_approvals,
                settings,
            )
            app.state.mcp_connections = McpConnectionService(
                app.state.mcp_servers,
                app.state.jobs,
                app.state.credentials,
                job_approvals,
                app.state.operations,
                mcp_transport,
            )
            await app.state.mcp_connections.recover()
            app.state.authorizations = AuthorizationService(
                app.state.mcp_servers, app.state.credentials, oauth_transport
            )
            await app.state.authorizations.recover()
            app.state.mcp_connections.oauth_factory = app.state.authorizations.client_auth
            app.state.mcp_servers.decorate = app.state.authorizations.server_status

            async def mcp_source_changed(server_id: str) -> None:
                await app.state.authorizations.source_changed(server_id)
                await app.state.mcp_connections.source_changed(server_id)

            app.state.mcp_servers.on_change = mcp_source_changed
            app.state.plugins.on_mcp_change = mcp_source_changed

            async def queue_approval(transaction: Transaction, approval: Approval) -> str | bool:
                if approval.job_id is not None:
                    return await job_approvals.queue_decision(transaction, approval)
                return await run_continuations.queue_approval(transaction, approval)

            app.state.approvals.on_resolution = queue_approval
            maintenance = asyncio.create_task(
                retain_events(
                    app.state.events,
                    settings,
                    app.state.memories,
                    CheckpointRetention(
                        connections.business,
                        connections.saver,
                        settings.limits.checkpoints_per_thread,
                    ),
                    TaskCacheRetention(connections.business, settings),
                    BlobRetention(connections.business, settings, app.state.artifacts.blobs),
                )
            )
            if start_executor:
                app.state.model_discovery = ModelDiscovery(
                    app.state.providers, app.state.jobs, settings, transport=model_transport
                )
                app.state.provider_tests = ProviderTests(
                    app.state.providers,
                    app.state.jobs,
                    settings,
                    lambda authorize: ModelFactory(
                        app.state.credentials,
                        authorize,
                        transport=model_transport,
                        data_dir=settings.data_dir,
                    ),
                    capacity,
                    EmbeddingTests(
                        app.state.jobs,
                        EmbeddingFactory(
                            app.state.credentials,
                            ModelTargetPolicy(connections.business, settings).authorize_embedding,
                            max_response_bytes=settings.max_request_bytes,
                            transport=model_transport,
                        ),
                        capacity,
                    ),
                )
                titles = SessionTitleService(app.state.session_starts)
                coordinator_worker = CoordinatorWorker(
                    planning,
                    settings,
                    app.state.credentials,
                    capacity,
                    model_transport,
                    app.state.memories.coordination,
                    app.state.settings_service.coordination_memory_settings,
                    app.state.memories.semantic,
                )
                job_dispatcher = JobDispatcher(
                    app.state.jobs,
                    {
                        "approval_continuation": JobHandler(
                            partial(prepare_review, run_continuations)
                        ),
                        "hyper_coordination": JobHandler(
                            coordinator_worker.execute,
                            settings.limits.tool_timeout_seconds,
                            planning.publish,
                        ),
                        "hyper_conversation": JobHandler(
                            partial(
                                interpret_turn,
                                worker=coordinator_worker,
                                journal=app.state.hyper_chat,
                                objectives=objective_journal,
                            ),
                            settings.limits.tool_timeout_seconds,
                            app.state.hyper_chat.publish,
                        ),
                        "hyper_review": JobHandler(
                            coordinator_worker.review,
                            settings.limits.tool_timeout_seconds,
                            partial(publish_review, jobs=app.state.jobs),
                        ),
                        "hyper_experience": JobHandler(
                            partial(
                                extract_experience, coordinator_worker, app.state.settings_service
                            ),
                            settings.limits.tool_timeout_seconds,
                            max_attempts=3,
                        ),
                        "session_title": JobHandler(titles.execute, 60, titles.publish),
                        "session_delete": JobHandler(
                            app.state.lifecycle.execute, 900, app.state.lifecycle.publish
                        ),
                        "model_discovery": JobHandler(
                            app.state.model_discovery.execute,
                            settings.limits.tool_timeout_seconds,
                            app.state.model_discovery.publish,
                        ),
                        "provider_test": JobHandler(
                            app.state.provider_tests.execute,
                            app.state.provider_tests.timeout_seconds,
                            deadline_result=app.state.provider_tests.timeout_result,
                        ),
                        "memory_extraction": JobHandler(
                            app.state.memory_extraction.execute,
                            settings.limits.tool_timeout_seconds,
                            max_attempts=3,
                        ),
                        "index_rebuild": JobHandler(
                            app.state.index_rebuild.execute,
                            # This maintenance job has its own deadline, not an Agent run budget.
                            3600,
                            max_attempts=3,
                        ),
                        "workflow_conversion": JobHandler(
                            app.state.workflow_drafting.execute,
                            settings.limits.tool_timeout_seconds,
                        ),
                        "installation": JobHandler(
                            app.state.installations.execute,
                            settings.installations.install_timeout_seconds
                            + settings.installations.source_timeout_seconds,
                            app.state.installations.publish,
                        ),
                        "git": JobHandler(
                            app.state.git_operations.execute,
                            settings.working_copies.prepare_timeout_seconds
                            + settings.limits.tool_timeout_seconds * 3,
                        ),
                        "export": JobHandler(
                            app.state.exports.execute, settings.limits.tool_timeout_seconds
                        ),
                        "workspace_export": JobHandler(
                            app.state.workspace_exports.execute,
                            settings.limits.tool_timeout_seconds,
                        ),
                        "workspace_import": JobHandler(
                            app.state.workspace_imports.execute,
                            settings.installations.install_timeout_seconds,
                            app.state.workspace_imports.publish,
                        ),
                        "workspace_registration": JobHandler(
                            app.state.workspace_registrations.execute,
                            settings.limits.tool_timeout_seconds,
                            app.state.workspace_registrations.records.publish,
                        ),
                        "share": JobHandler(
                            app.state.share_publisher.execute, settings.limits.tool_timeout_seconds
                        ),
                        "working_copy": JobHandler(
                            app.state.working_copies.execute,
                            settings.working_copies.prepare_timeout_seconds,
                        ),
                        "fork": JobHandler(
                            app.state.forks.execute, settings.working_copies.prepare_timeout_seconds
                        ),
                        "changeset": JobHandler(
                            app.state.changesets.execute,
                            settings.working_copies.prepare_timeout_seconds,
                        ),
                        "mcp_connection": JobHandler(
                            app.state.mcp_connections.execute, settings.limits.tool_timeout_seconds
                        ),
                    },
                )
                app.state.index_rebuild.cancel_running = job_dispatcher.cancel_index
                driver = RunDriver(
                    app.state.runs,
                    connections,
                    settings,
                    app.state.credentials,
                    capacity=capacity,
                    memories=app.state.memories,
                    processes=app.state.processes,
                    web_transport=web_transport,
                    mcp_connections=app.state.mcp_connections,
                    workflow_versions=app.state.workflow_versions,
                    factory_builder=lambda authorize: ModelFactory(
                        app.state.credentials,
                        authorize,
                        transport=model_transport,
                        data_dir=settings.data_dir,
                    ),
                )
                from zeekagent.modules.service.internal.application.hyper_dispatch import (
                    WorkspaceDispatch,
                )

                shared_limit = settings.limits.concurrent_runs
                dispatcher = RunDispatcher(
                    app.state.runs,
                    driver,
                    max_workers=shared_limit,
                    managed=WorkspaceDispatch(
                        app.state.session_starts,
                        app.state.settings_service,
                        shared_limit,
                        run_continuations,
                    ),
                )
                await dispatcher.start()
                await job_dispatcher.start()
            app.state.dispatcher = dispatcher
            app.state.task_scheduler = driver.task_scheduler if driver is not None else None
            app.state.job_dispatcher = job_dispatcher
            from zeekagent.modules.agent.api.session_activity import SessionActivityService
            from zeekagent.modules.storage.api.lifecycle_records import Rows

            app.state.session_activity = SessionActivityService(
                connections.business, app.state.runs, app.state.jobs
            )

            async def signal_session_stop(records: Rows) -> None:
                for row in records.get("zeek_runs", []):
                    app.state.processes.request_stop_run(row["id"])
                for row in records.get("zeek_processes", []):
                    active = app.state.processes.active.get(row["id"])
                    if active is not None:
                        active.stop.set()
                if dispatcher is not None:
                    dispatcher.notify()
                if job_dispatcher is not None:
                    job_dispatcher.notify()
                for row in records.get("zeek_mcp_connections", []):
                    await app.state.mcp_connections.close(
                        row["server_id"], row["session_id"], row["version"]
                    )

            app.state.session_activity.signal = signal_session_stop
            if start_executor:
                notice_worker = asyncio.create_task(publish_notifications(connections.business))
                profile_worker = asyncio.create_task(maintain_profiles(connections.business))
            inventory = app.state.hyperagent.objectives.reference_inventory
            if await inventory.pending():
                reference_worker = asyncio.create_task(inventory.run())
            yield
        finally:
            if reference_worker is not None:
                reference_worker.cancel()
                with suppress(asyncio.CancelledError):
                    await reference_worker
            if profile_worker is not None:
                profile_worker.cancel()
                with suppress(asyncio.CancelledError):
                    await profile_worker
            if notice_worker is not None:
                notice_worker.cancel()
                with suppress(asyncio.CancelledError):
                    await notice_worker
            if hasattr(app.state, "change_documents"):
                await asyncio.to_thread(app.state.change_documents.close)
            try:
                if dispatcher is not None:
                    await dispatcher.stop()
                if hasattr(app.state, "processes"):
                    await app.state.processes.stop_run()
            finally:
                try:
                    if job_dispatcher is not None:
                        await job_dispatcher.stop()
                finally:
                    try:
                        if hasattr(app.state, "mcp_connections"):
                            try:
                                if hasattr(app.state, "authorizations"):
                                    await app.state.authorizations.shutdown()
                            finally:
                                await app.state.mcp_connections.shutdown()
                    finally:
                        try:
                            if maintenance is not None:
                                maintenance.cancel()
                                with suppress(asyncio.CancelledError):
                                    await maintenance
                        finally:
                            try:
                                await native_imports.close()
                            finally:
                                await connections.close()

    from zeekagent.modules.service.internal.api.openapi import CoreServiceAPI

    app = CoreServiceAPI(
        title="ZeekAgent CoreService",
        version=__version__,
        description="Implemented core service endpoints. See the design documents for V1 scope.",
        lifespan=lifespan,
        dependencies=[Depends(visible_resources)],
        docs_url=None,
        redoc_url=None,
        responses={
            code: {"model": ErrorResponse}
            for code in (400, 403, 404, 409, 410, 412, 413, 415, 422, 428, 429, 500, 503)
        },
    )
    app.state.browser_host = browser_host
    app.state.settings = settings
    app.state.executor_enabled = start_executor
    app.state.connections = connections
    app.add_middleware(LifecycleGateMiddleware)
    app.add_middleware(JSONBodyMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(LocalAccessMiddleware, settings=settings)

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(
            exc.response(request.state.request_id).model_dump(mode="json"),
            status_code=exc.status_code,
            headers={"X-Request-ID": request.state.request_id},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        error = ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Request validation failed.",
            422,
            details={
                "fields": [
                    {"location": [str(part) for part in item["loc"]], "type": item["type"]}
                    for item in exc.errors()
                ]
            },
        )
        return await service_error(request, error)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        response = await service_error(
            request,
            ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND
                if exc.status_code == 404
                else ErrorCode.INVALID_REQUEST,
                "Resource not found."
                if exc.status_code == 404
                else "The request is not supported.",
                exc.status_code,
            ),
        )
        if exc.status_code == 405:
            for name, value in (exc.headers or {}).items():
                if name.lower() == "allow":
                    response.headers["Allow"] = value
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        response = await service_error(
            request,
            ServiceError(ErrorCode.INTERNAL_ERROR, "An internal service error occurred.", 500),
        )
        apply_transport_headers(
            response.headers, request.headers, request.state.request_id, settings
        )
        return response

    app.add_api_route(
        "/api/v1/health", health, methods=["GET"], operation_id="getHealth", tags=["Service"]
    )
    app.add_api_route(
        "/api/v1/capabilities",
        capabilities,
        methods=["GET"],
        operation_id="getCapabilities",
        tags=["Service"],
    )
    app.add_api_route("/readyz", ready, methods=["GET"], include_in_schema=False)

    # Match liveness and job polling before lazily resolving unrelated feature routes.
    app.include_router(jobs_router)
    app.include_router(browser_hosts_router)
    app.include_router(conversations_router)
    app.include_router(hyperagent_router)
    app.include_router(workspace_policy_router)
    app.include_router(memory_indexes_router)
    app.include_router(commands_router)
    app.include_router(forks_router)
    app.include_router(git_operations_router)
    app.include_router(credentials_router)
    app.include_router(events_router)
    app.include_router(runs_router)
    app.include_router(developments_router)
    app.include_router(execution_router)
    app.include_router(providers_router)
    app.include_router(installations_router)
    app.include_router(artifacts_router)
    app.include_router(memories_router)
    app.include_router(operations_router)
    app.include_router(approvals_router)
    app.include_router(exports_router)
    app.include_router(workspace_transfer_router)
    app.include_router(workspace_locations_router)
    app.include_router(contexts_router)
    app.include_router(workflow_conversion_router)
    app.include_router(workflows_router)
    app.include_router(settings_router)
    app.include_router(workflow_debug_router)
    app.include_router(working_copies_router)
    app.include_router(changesets_router)
    app.include_router(change_views_router)
    app.include_router(workspace_file_events_router)
    app.include_router(processes_router)
    app.include_router(agents_router)
    app.include_router(agent_tasks_router)
    app.include_router(skills_router)
    app.include_router(mcp_servers_router)
    app.include_router(mcp_connections_router)
    app.include_router(authorizations_router)

    return app
