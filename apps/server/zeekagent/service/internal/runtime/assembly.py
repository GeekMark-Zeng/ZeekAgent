"""Bind domain services in dependency order for one runtime generation."""

import asyncio
from contextlib import AsyncExitStack, suppress
from functools import partial

from zeekagent.adapters.engines.langgraph.agent.api.driver import RunDriver
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.engines.langgraph.agent.api.session_activity import SessionActivityService
from zeekagent.adapters.engines.langgraph.agent.api.workflow_debug import WorkflowDebugService
from zeekagent.adapters.engines.langgraph.agent.api.workflow_runs import WorkflowRunService
from zeekagent.adapters.engines.langgraph.agent.api.workflow_state_edits import WorkflowStateEdits
from zeekagent.adapters.engines.langgraph.agent.api.workflow_versions import WorkflowVersionService
from zeekagent.adapters.engines.langgraph.context.api.manual_compression import (
    ManualCompressionService,
)
from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.authorizations import AuthorizationService
from zeekagent.adapters.engines.langgraph.execution.api.changesets import ChangeSetService
from zeekagent.adapters.engines.langgraph.execution.api.embedding_tests import EmbeddingTests
from zeekagent.adapters.engines.langgraph.execution.api.git_operations import GitOperationService
from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
from zeekagent.adapters.engines.langgraph.execution.api.job_approvals import JobApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.job_models import StructuredJobModel
from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import McpConnectionService
from zeekagent.adapters.engines.langgraph.execution.api.model_discovery import ModelDiscovery
from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.langgraph.execution.api.policy import ModelTargetPolicy
from zeekagent.adapters.engines.langgraph.execution.api.processes import ProcessService
from zeekagent.adapters.engines.langgraph.execution.api.provider_tests import ProviderTests
from zeekagent.adapters.engines.langgraph.execution.api.workspace_files import (
    WorkspaceFileService,
    verify_workspace_identity,
)
from zeekagent.adapters.engines.langgraph.memory.api.memories import MemoryService
from zeekagent.adapters.engines.langgraph.memory.api.memory_extraction import (
    MemoryExtractionService,
)
from zeekagent.adapters.engines.langgraph.memory.api.semantic_memory import SemanticMemoryIndex
from zeekagent.adapters.engines.runtime.agent.api.agents import AgentService
from zeekagent.adapters.engines.runtime.agent.api.workflows import WorkflowService
from zeekagent.adapters.engines.runtime.execution.api.container_runtime import ContainerRuntime
from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
from zeekagent.adapters.engines.runtime.execution.api.mcp_servers import McpServerService
from zeekagent.adapters.engines.runtime.execution.api.model_selection import (
    ModelResolver,
    UserCoordinatorModels,
)
from zeekagent.adapters.engines.runtime.execution.api.plugins import PluginService
from zeekagent.adapters.engines.runtime.execution.api.providers import ProviderService
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.engines.runtime.execution.api.runtime import RunConfigurationResolver
from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
from zeekagent.adapters.engines.runtime.execution.api.workflow_conversion import (
    WorkflowConversionService,
)
from zeekagent.adapters.models.api.embeddings import EmbeddingFactory
from zeekagent.adapters.models.api.models import ModelFactory, NativeAdapterImports
from zeekagent.adapters.network.api.gists import GistClient
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.change_documents import ChangeDocuments
from zeekagent.adapters.storage.api.event_log import EventLog
from zeekagent.adapters.storage.api.hyper_chat import ConversationTurnJournal
from zeekagent.adapters.storage.api.hyperagent import (
    NotificationJournal,
    ObjectiveJournal,
    PlanningJournal,
    TargetJournal,
    WorkItemQueue,
    WorkspaceDirectory,
    maintain_profiles,
    publish_notifications,
)
from zeekagent.adapters.storage.api.jobs import JobService
from zeekagent.adapters.storage.api.lifecycle_records import Rows
from zeekagent.adapters.storage.api.semantic_index import SemanticIndexBackend
from zeekagent.adapters.storage.api.startup_recovery import StartupReviewQueue
from zeekagent.config import AppSettings
from zeekagent.coordination.api.directory import HyperAgent
from zeekagent.coordination.api.targets import WorkspaceTargetSelection
from zeekagent.service.internal.application.blob_retention import BlobRetention
from zeekagent.service.internal.application.checkpoint_retention import CheckpointRetention
from zeekagent.service.internal.application.commands import CommandService
from zeekagent.service.internal.application.exports import ExportService
from zeekagent.service.internal.application.fork_previews import ForkPreviewService
from zeekagent.service.internal.application.forks import ForkService
from zeekagent.service.internal.application.hyper_dispatch import WorkspaceDispatch
from zeekagent.service.internal.application.hyper_execution_settings import (
    WorkItemSettingsService,
)
from zeekagent.service.internal.application.hyper_planning import (
    CoordinatorWorker,
)
from zeekagent.service.internal.application.hyper_workspace_registration import (
    WorkspaceRegistrationService,
)
from zeekagent.service.internal.application.index_rebuild import IndexRebuildService
from zeekagent.service.internal.application.installation_plans import (
    InstallationPlanService,
)
from zeekagent.service.internal.application.installations import InstallationWorker
from zeekagent.service.internal.application.maintenance import retain_events
from zeekagent.service.internal.application.resource_lifecycle import ResourceLifecycle
from zeekagent.service.internal.application.session_starts import SessionStartService
from zeekagent.service.internal.application.settings import SettingsService
from zeekagent.service.internal.application.share_previews import SharePreviewService
from zeekagent.service.internal.application.shares import SharePublisher
from zeekagent.service.internal.application.task_cache_retention import TaskCacheRetention
from zeekagent.service.internal.application.workflow_drafting import WorkflowDraftingService
from zeekagent.service.internal.application.workspace_export import WorkspaceExportService
from zeekagent.service.internal.application.workspace_import import WorkspaceImportService
from zeekagent.service.internal.runtime.dispatcher import RunDispatcher
from zeekagent.service.internal.runtime.job_bindings import job_handlers
from zeekagent.service.internal.runtime.job_dispatcher import JobDispatcher
from zeekagent.service.internal.runtime.services import RuntimeServices, RuntimeTransports


async def _stop_worker(worker: asyncio.Task[None]) -> None:
    worker.cancel()
    with suppress(asyncio.CancelledError):
        await worker


class RuntimeAssembly:
    def __init__(
        self,
        state: RuntimeServices,
        baseline: AppSettings,
        transports: RuntimeTransports,
        imports: NativeAdapterImports,
        cleanup: AsyncExitStack,
    ) -> None:
        connections = state.connections
        assert connections.business is not None
        assert connections.saver is not None
        assert connections.store is not None
        self.state = state
        self.database = connections.business
        self.saver = connections.saver
        self.store = connections.store
        self.baseline = baseline
        self.transports = transports
        self.imports = imports

        # Jobs can depend on adapters. Runs can own processes and enqueue jobs on completion.
        # Stop producers first even if construction failed before the next phase began.
        self.resources = AsyncExitStack()
        self.execution = AsyncExitStack()
        self.workers = AsyncExitStack()
        for scope in (self.resources, self.execution, self.workers):
            cleanup.push_async_callback(scope.aclose)

    async def start(self) -> None:
        await self._catalogs()
        self._coordination()
        await self._workspaces()
        await self._workflows()
        await self._sessions()
        await self._effects()
        self._session_activity()
        if self.state.executor_enabled:
            await self._executors()
        await self._background_workers()

    async def _catalogs(self) -> None:
        state, settings = self.state, self.state.settings
        if state.executor_enabled:
            for binding in await StartupReviewQueue(self.database).interrupted_models():
                self.imports.prepare(binding)
        state.settings_service = SettingsService(self.database, self.baseline, settings)
        await state.settings_service.recover()
        state.artifacts = ArtifactService(self.database, settings)
        state.change_documents = ChangeDocuments()
        self.workers.push_async_callback(asyncio.to_thread, state.change_documents.close)
        self.resolver = ModelResolver(self.database, settings)
        self.coordinator_models = UserCoordinatorModels(self.resolver)
        state.memories = MemoryService(
            self.database, self.store, coordination_models=self.coordinator_models.load
        )
        await state.memories.initialize()
        state.credentials = CredentialService(self.database)
        state.agents = AgentService(self.database, settings)
        await state.agents.recover()
        state.skills = SkillService(self.database, settings, settings.user_home)
        await state.skills.recover()
        state.mcp_servers = McpServerService(self.database, settings)
        await state.mcp_servers.recover()
        state.providers = ProviderService(self.database, settings, state.credentials)
        await state.providers.recover()

    def _coordination(self) -> None:
        state, settings = self.state, self.state.settings
        state.jobs = JobService(self.database)
        state.operations = OperationService(self.database, state.artifacts)
        targets = TargetJournal(self.database, WorkspaceTargetSelection())
        state.workspace_registrations = WorkspaceRegistrationService(
            state.jobs,
            state.operations,
            settings.data_dir,
            targets.bind_registered_directory,
        )
        self.planning = PlanningJournal(
            self.database,
            state.jobs,
            self.coordinator_models.load,
            targets,
            settings.limits.concurrent_runs,
            state.workspace_registrations.records,
        )
        task_queue = WorkItemQueue(self.database, settings.limits.concurrent_runs)
        self.objectives = ObjectiveJournal(
            self.database,
            targets.policy,
            task_queue,
            self.planning if state.executor_enabled else None,
            state.memories.coordination,
            verify_workspace_identity,
            registrations=state.workspace_registrations.records,
        )
        state.hyper_chat = ConversationTurnJournal(self.database, self.coordinator_models.load)
        state.hyperagent = HyperAgent(
            WorkspaceDirectory(self.database),
            self.objectives,
            self.planning,
            targets,
            task_queue,
            NotificationJournal(self.database),
        )

    async def _workspaces(self) -> None:
        state, settings = self.state, self.state.settings
        state.lifecycle = ResourceLifecycle(
            self.database,
            state.jobs,
            state.artifacts,
            self.saver,
            settings,
        )
        state.plugins = PluginService(self.database, settings)
        state.installation_plans = InstallationPlanService(state.artifacts, state.jobs, settings)
        state.installations = InstallationWorker(state.installation_plans)
        state.working_copies = WorkspaceFileService(
            self.database, settings, state.jobs, state.artifacts
        )
        state.fork_previews = ForkPreviewService(self.database, state.artifacts, settings.forks)
        state.forks = ForkService(self.database, state.jobs, state.working_copies, state.agents)
        state.exports = ExportService(self.database, state.jobs, state.artifacts, settings.exports)
        await state.operations.recover()
        state.container_runtime = ContainerRuntime(self.database, settings)
        await state.container_runtime.initialize()
        state.processes = ProcessService(
            self.database,
            state.artifacts,
            settings.processes,
            browser_host=state.browser_host,
        )
        self.execution.push_async_callback(state.processes.stop_run)
        await state.processes.recover()
        state.changesets = ChangeSetService(self.database, state.working_copies, state.jobs)
        state.share_previews = SharePreviewService(
            self.database, state.jobs, state.artifacts, settings.exports
        )
        state.share_publisher = SharePublisher(
            state.credentials,
            state.operations,
            GistClient(
                settings.exports.gist_total_bytes * 6 + 65536, transport=self.transports.gist
            ),
        )
        state.approvals = ApprovalService(self.database)
        state.grants = GrantService(self.database)
        await state.approvals.expire()

    async def _workflows(self) -> None:
        state, settings = self.state, self.state.settings
        state.workflow_conversion = WorkflowConversionService(
            self.database,
            settings.max_request_bytes,
            settings.max_document_depth,
            settings.max_document_items,
        )
        state.workflows = WorkflowService(
            self.database,
            settings,
            settings.max_request_bytes,
            settings.max_document_depth,
            settings.max_document_items,
        )
        await state.workflows.recover()
        state.workspace_exports = WorkspaceExportService(
            state.jobs,
            state.artifacts,
            state.memories,
            state.agents,
            state.skills,
            state.workflows,
            settings,
        )
        state.workspace_imports = WorkspaceImportService(
            state.workspace_exports, state.working_copies
        )
        state.workflow_versions = WorkflowVersionService(
            state.workflows,
            state.agents.catalog,
            state.mcp_servers.catalog,
            self.resolver,
        )
        state.workflows.compile_initial = state.workflow_versions.prepare

    async def _sessions(self) -> None:
        state, settings = self.state, self.state.settings
        self.capacity = asyncio.Semaphore(settings.limits.concurrent_model_requests)
        policy = ModelTargetPolicy(self.database, settings)
        self.embeddings = EmbeddingFactory(
            state.credentials,
            policy.authorize_embedding,
            max_response_bytes=settings.max_request_bytes,
            transport=self.transports.model,
        )
        self.models = partial(
            ModelFactory,
            state.credentials,
            transport=self.transports.model,
            data_dir=settings.data_dir,
        )
        self.semantic = SemanticMemoryIndex(
            state.providers,
            settings,
            self.embeddings,
            self.capacity,
            storage=SemanticIndexBackend(self.database, state.connections.database),
            read_model_documents=partial(self.resolver.documents, None),
            read_workspace_settings=state.settings_service.get,
        )
        state.memories.semantic = self.semantic
        bound = RunConfigurationResolver(self.database, settings, bind_agent=state.agents.bind_main)
        state.runs = RunService(
            self.database,
            settings,
            prepare_configuration=bound.prepare if state.executor_enabled else None,
            prepare_workspace=state.working_copies.prepare_session,
            prepare_model_import=self.imports.prepare if state.executor_enabled else None,
        )
        state.workflow_runs = WorkflowRunService(state.runs, state.workflow_versions)
        state.workflow_state_edits = WorkflowStateEdits(
            WorkflowDebugService(state.runs, state.workflow_versions, self.saver)
        )
        await state.workflow_state_edits.recover()
        state.events = EventLog(self.database, batch_size=settings.events.batch_size)
        state.memory_extraction = MemoryExtractionService(
            state.jobs,
            state.memories,
            StructuredJobModel(self.models(policy.authorize), self.capacity),
        )
        state.runs.on_success = state.memory_extraction.accept_finished
        state.runs.development_router_model = state.memory_extraction.model
        resources = ResourceService(
            self.database, state.working_copies.allocate, verify_agent=state.agents.validate_main
        )
        state.session_starts = SessionStartService(
            resources, state.runs, bound, state.memory_extraction.model
        )
        state.work_item_settings = WorkItemSettingsService(
            state.session_starts, state.settings_service
        )
        self.objectives.settings_control = state.work_item_settings.control
        state.index_rebuild = IndexRebuildService(state.jobs, state.memories)
        state.commands = CommandService(
            self.database,
            settings,
            resources,
            state.fork_previews,
            state.exports,
        )
        standalone = RunConfigurationResolver(self.database, settings)
        state.manual_compression = ManualCompressionService(
            state.artifacts,
            standalone,
            state.memory_extraction.model,
        )
        state.workflow_drafting = WorkflowDraftingService(
            state.workflow_conversion,
            state.jobs,
            standalone,
            state.memory_extraction.model,
        )

    async def _effects(self) -> None:
        state, settings = self.state, self.state.settings
        self.continuations = RunContinuationService(state.runs, self.saver)
        job_approvals = JobApprovalService(state.jobs, state.approvals)
        state.job_approvals = job_approvals
        state.git_operations = GitOperationService(
            state.jobs,
            state.working_copies,
            state.operations,
            job_approvals,
            settings,
        )
        state.mcp_connections = McpConnectionService(
            state.mcp_servers,
            state.jobs,
            state.credentials,
            job_approvals,
            state.operations,
            self.transports.mcp,
        )
        self.resources.push_async_callback(state.mcp_connections.shutdown)
        await state.mcp_connections.recover()
        state.authorizations = AuthorizationService(
            state.mcp_servers, state.credentials, self.transports.oauth
        )
        self.resources.push_async_callback(state.authorizations.shutdown)
        await state.authorizations.recover()
        state.mcp_connections.oauth_factory = state.authorizations.client_auth
        state.mcp_servers.decorate = state.authorizations.server_status

        async def mcp_source_changed(server_id: str) -> None:
            await state.authorizations.source_changed(server_id)
            await state.mcp_connections.source_changed(server_id)

        state.mcp_servers.on_change = mcp_source_changed
        state.plugins.on_mcp_change = mcp_source_changed

        state.approvals.route_decisions(
            runs=self.continuations.queue_approval, jobs=job_approvals.queue_decision
        )

    def _session_activity(self) -> None:
        state = self.state
        state.session_activity = SessionActivityService(self.database, state.runs, state.jobs)

        async def signal_session_stop(records: Rows) -> None:
            for row in records.get("zeek_runs", []):
                state.processes.request_stop_run(row["id"])
            for row in records.get("zeek_processes", []):
                active = state.processes.active.get(row["id"])
                if active is not None:
                    active.stop.set()
            if state.dispatcher is not None:
                state.dispatcher.notify()
            if state.job_dispatcher is not None:
                state.job_dispatcher.notify()
            for row in records.get("zeek_mcp_connections", []):
                await state.mcp_connections.close(
                    row["server_id"], row["session_id"], row["version"]
                )

        state.session_activity.signal = signal_session_stop

    async def _executors(self) -> None:
        state, settings = self.state, self.state.settings
        state.model_discovery = ModelDiscovery(
            state.providers, state.jobs, settings, transport=self.transports.model
        )
        state.provider_tests = ProviderTests(
            state.providers,
            state.jobs,
            settings,
            self.models,
            self.capacity,
            EmbeddingTests(state.jobs, self.embeddings, self.capacity),
        )
        coordinator_worker = CoordinatorWorker(
            self.planning,
            settings,
            state.credentials,
            self.capacity,
            self.transports.model,
            state.memories.coordination,
            state.settings_service.coordination_memory_settings,
            self.semantic,
        )
        handlers = job_handlers(
            state, self.continuations, coordinator_worker, self.planning, self.objectives
        )
        job_dispatcher = JobDispatcher(state.jobs, handlers)
        self.resources.push_async_callback(job_dispatcher.stop)
        state.index_rebuild.cancel_running = job_dispatcher.cancel_index
        driver = RunDriver(
            state.runs,
            state.connections,
            settings,
            state.credentials,
            capacity=self.capacity,
            memories=state.memories,
            processes=state.processes,
            web_transport=self.transports.web,
            mcp_connections=state.mcp_connections,
            workflow_versions=state.workflow_versions,
            factory_builder=self.models,
        )
        shared_limit = settings.limits.concurrent_runs
        dispatcher = RunDispatcher(
            state.runs,
            driver,
            max_workers=shared_limit,
            managed=WorkspaceDispatch(
                state.session_starts,
                state.settings_service,
                shared_limit,
                self.continuations,
            ),
        )
        self.execution.push_async_callback(dispatcher.stop)
        state.dispatcher = dispatcher
        state.task_scheduler = driver.task_scheduler
        state.job_dispatcher = job_dispatcher
        await dispatcher.start()
        await job_dispatcher.start()

    def _start_worker(self, task: asyncio.Task[None]) -> None:
        self.workers.push_async_callback(_stop_worker, task)

    async def _background_workers(self) -> None:
        state, settings = self.state, self.state.settings
        self._start_worker(
            asyncio.create_task(
                retain_events(
                    state.events,
                    settings,
                    state.memories,
                    CheckpointRetention(
                        self.database,
                        self.saver,
                        settings.limits.checkpoints_per_thread,
                    ),
                    TaskCacheRetention(self.database, settings),
                    BlobRetention(self.database, settings, state.artifacts.blobs),
                ),
                name="retention",
            )
        )
        if state.executor_enabled:
            self._start_worker(
                asyncio.create_task(publish_notifications(self.database), name="notifications")
            )
            self._start_worker(
                asyncio.create_task(maintain_profiles(self.database), name="profiles")
            )
        inventory = self.objectives.reference_inventory
        if await inventory.pending():
            self._start_worker(asyncio.create_task(inventory.run(), name="reference-inventory"))
