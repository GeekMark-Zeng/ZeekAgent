"""Typed handles published together only after startup recovery and worker admission."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
import httpx2

if TYPE_CHECKING:
    from zeekagent.adapters.browser.api.desktop_host import DesktopBrowserHost
    from zeekagent.adapters.engines.langgraph.agent.api.driver import AgentTaskScheduler
    from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
    from zeekagent.adapters.engines.langgraph.agent.api.session_activity import (
        SessionActivityService,
    )
    from zeekagent.adapters.engines.langgraph.agent.api.workflow_runs import WorkflowRunService
    from zeekagent.adapters.engines.langgraph.agent.api.workflow_state_edits import (
        WorkflowStateEdits,
    )
    from zeekagent.adapters.engines.langgraph.agent.api.workflow_versions import (
        WorkflowVersionService,
    )
    from zeekagent.adapters.engines.langgraph.context.api.manual_compression import (
        ManualCompressionService,
    )
    from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
    from zeekagent.adapters.engines.langgraph.execution.api.authorizations import (
        AuthorizationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.api.changesets import ChangeSetService
    from zeekagent.adapters.engines.langgraph.execution.api.git_operations import (
        GitOperationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
    from zeekagent.adapters.engines.langgraph.execution.api.job_approvals import JobApprovalService
    from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import (
        McpConnectionService,
    )
    from zeekagent.adapters.engines.langgraph.execution.api.model_discovery import ModelDiscovery
    from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
    from zeekagent.adapters.engines.langgraph.execution.api.processes import ProcessService
    from zeekagent.adapters.engines.langgraph.execution.api.provider_tests import ProviderTests
    from zeekagent.adapters.engines.langgraph.execution.api.workspace_files import (
        WorkspaceFileService,
    )
    from zeekagent.adapters.engines.langgraph.memory.api.memories import MemoryService
    from zeekagent.adapters.engines.langgraph.memory.api.memory_extraction import (
        MemoryExtractionService,
    )
    from zeekagent.adapters.engines.runtime.agent.api.agents import AgentService
    from zeekagent.adapters.engines.runtime.agent.api.workflows import WorkflowService
    from zeekagent.adapters.engines.runtime.execution.api.container_runtime import ContainerRuntime
    from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
    from zeekagent.adapters.engines.runtime.execution.api.mcp_servers import McpServerService
    from zeekagent.adapters.engines.runtime.execution.api.plugins import PluginService
    from zeekagent.adapters.engines.runtime.execution.api.providers import ProviderService
    from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
    from zeekagent.adapters.engines.runtime.execution.api.workflow_conversion import (
        WorkflowConversionService,
    )
    from zeekagent.adapters.storage.api.artifacts import ArtifactService
    from zeekagent.adapters.storage.api.change_documents import ChangeDocuments
    from zeekagent.adapters.storage.api.connections import Connections
    from zeekagent.adapters.storage.api.event_log import EventLog
    from zeekagent.adapters.storage.api.hyper_chat import ConversationTurnJournal
    from zeekagent.adapters.storage.api.jobs import JobService
    from zeekagent.config import AppSettings
    from zeekagent.coordination.api.directory import HyperAgent
    from zeekagent.service.internal.application.commands import CommandService
    from zeekagent.service.internal.application.exports import ExportService
    from zeekagent.service.internal.application.fork_previews import ForkPreviewService
    from zeekagent.service.internal.application.forks import ForkService
    from zeekagent.service.internal.application.hyper_execution_settings import (
        WorkItemSettingsService,
    )
    from zeekagent.service.internal.application.hyper_workspace_registration import (
        WorkspaceRegistrationService,
    )
    from zeekagent.service.internal.application.index_rebuild import IndexRebuildService
    from zeekagent.service.internal.application.installation_plans import (
        InstallationPlanService,
    )
    from zeekagent.service.internal.application.installations import InstallationWorker
    from zeekagent.service.internal.application.resource_lifecycle import ResourceLifecycle
    from zeekagent.service.internal.application.session_starts import SessionStartService
    from zeekagent.service.internal.application.settings import SettingsService
    from zeekagent.service.internal.application.share_previews import SharePreviewService
    from zeekagent.service.internal.application.shares import SharePublisher
    from zeekagent.service.internal.application.workflow_drafting import (
        WorkflowDraftingService,
    )
    from zeekagent.service.internal.application.workspace_export import (
        WorkspaceExportService,
    )
    from zeekagent.service.internal.application.workspace_import import (
        WorkspaceImportService,
    )
    from zeekagent.service.internal.runtime.dispatcher import RunDispatcher
    from zeekagent.service.internal.runtime.job_dispatcher import JobDispatcher


@dataclass(frozen=True, slots=True)
class RuntimeTransports:
    model: httpx2.AsyncBaseTransport | None = None
    gist: httpx.AsyncBaseTransport | None = None
    web: httpx.AsyncBaseTransport | None = None
    mcp: httpx2.AsyncBaseTransport | None = None
    oauth: httpx2.AsyncBaseTransport | None = None


class RuntimeServices:
    """A single generation of application services, shared by the API and workers."""

    def __init__(
        self,
        settings: AppSettings,
        connections: Connections,
        browser_host: DesktopBrowserHost,
        executor_enabled: bool,
    ) -> None:
        self.settings = settings
        self.connections = connections
        self.browser_host = browser_host
        self.executor_enabled = executor_enabled
        self.accepting_requests = False
        self.dispatcher: RunDispatcher | None = None
        self.task_scheduler: AgentTaskScheduler | None = None
        self.job_dispatcher: JobDispatcher | None = None
        self.model_discovery: ModelDiscovery | None = None
        self.provider_tests: ProviderTests | None = None

    settings_service: SettingsService
    artifacts: ArtifactService
    change_documents: ChangeDocuments
    memories: MemoryService
    credentials: CredentialService
    agents: AgentService
    skills: SkillService
    mcp_servers: McpServerService
    providers: ProviderService
    jobs: JobService
    operations: OperationService
    workspace_registrations: WorkspaceRegistrationService
    hyper_chat: ConversationTurnJournal
    hyperagent: HyperAgent
    lifecycle: ResourceLifecycle
    plugins: PluginService
    installation_plans: InstallationPlanService
    installations: InstallationWorker
    working_copies: WorkspaceFileService
    fork_previews: ForkPreviewService
    forks: ForkService
    exports: ExportService
    container_runtime: ContainerRuntime
    processes: ProcessService
    changesets: ChangeSetService
    share_previews: SharePreviewService
    share_publisher: SharePublisher
    approvals: ApprovalService
    grants: GrantService
    workflow_conversion: WorkflowConversionService
    workflows: WorkflowService
    workspace_exports: WorkspaceExportService
    workspace_imports: WorkspaceImportService
    workflow_versions: WorkflowVersionService
    runs: RunService
    workflow_runs: WorkflowRunService
    workflow_state_edits: WorkflowStateEdits
    events: EventLog
    memory_extraction: MemoryExtractionService
    session_starts: SessionStartService
    work_item_settings: WorkItemSettingsService
    index_rebuild: IndexRebuildService
    commands: CommandService
    manual_compression: ManualCompressionService
    workflow_drafting: WorkflowDraftingService
    git_operations: GitOperationService
    mcp_connections: McpConnectionService
    authorizations: AuthorizationService
    session_activity: SessionActivityService
    job_approvals: JobApprovalService
