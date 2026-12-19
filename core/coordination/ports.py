"""Consumer-owned capabilities. A directory supplies summaries, never a project executor."""

from typing import Literal, Protocol

from zeekagent.domain.hyper_context import (
    HyperContextInputPassages,
    HyperContextSources,
    HyperObjectiveContext,
)
from zeekagent.domain.hyper_handoffs import HyperHandoffFileSource
from zeekagent.domain.hyper_inquiries import (
    HyperInquiryReceipt,
    HyperLatestProgressReport,
    HyperProgressSnapshot,
    HyperWorkspaceReportPage,
)
from zeekagent.domain.hyper_joint import HyperJointAttemptPage
from zeekagent.domain.hyper_notifications import (
    HyperNotificationPage,
    HyperNotificationPreferences,
    HyperNotificationPreferencesPatch,
    HyperNotificationRead,
    HyperNotificationSources,
)
from zeekagent.domain.hyper_objectives import (
    HyperConversation,
    HyperConversationPage,
    HyperDeliveryOutcomePage,
    HyperEpochRequest,
    HyperInputPage,
    HyperInputSubmit,
    HyperModelPatch,
    HyperObjectiveDetail,
    HyperObjectivePage,
    HyperState,
)
from zeekagent.domain.hyper_planning import PlanView
from zeekagent.domain.hyper_purpose import HyperPurposeDecision, HyperWorkspaceProfileReview
from zeekagent.domain.hyper_requirements import HyperRequirementPage
from zeekagent.domain.hyper_restore import HyperRestoreReview
from zeekagent.domain.hyper_targets import (
    HyperAdoptionPage,
    HyperTargetAnswer,
    HyperTargetLookup,
    HyperTargetPage,
    HyperTaskAdoption,
)
from zeekagent.domain.hyper_tasks import (
    HyperInstructionPage,
    HyperInstructionSource,
    HyperPrerequisitePage,
    HyperTaskActivity,
    HyperTaskControlRequest,
    HyperTaskDetail,
    HyperTaskPage,
    HyperTaskPriorityPatch,
    HyperTaskState,
    TaskControl,
)
from zeekagent.domain.hyper_workspace_policy import HyperWorkspacePolicy, HyperWorkspacePolicyPatch
from zeekagent.domain.hyperagent import (
    HyperAgentPage,
    HyperWorkspaceActivityPage,
    HyperWorkspacePage,
)
from zeekagent.domain.mutations import MutationResult


class WorkspaceDirectoryPort(Protocol):
    async def profile(
        self, workspace: str, limit: int, cursor: str | None
    ) -> HyperWorkspaceProfileReview: ...
    async def decide_purpose(
        self, workspace: str, suggestion: str, body: HyperPurposeDecision, key: str, version: int
    ) -> MutationResult: ...
    async def activity(
        self, workspace_id: str, limit: int, cursor: str | None, task_id: str | None
    ) -> HyperWorkspaceActivityPage: ...
    async def workspaces(
        self, *, query: str, limit: int, cursor: str | None
    ) -> HyperWorkspacePage: ...

    async def agents(
        self, *, workspace_id: str | None, limit: int, cursor: str | None
    ) -> HyperAgentPage: ...


class CoordinatorSettingsPort(Protocol):
    async def workspace_policy(self, workspace: str) -> HyperWorkspacePolicy: ...
    async def update_workspace_policy(
        self, workspace: str, body: HyperWorkspacePolicyPatch, key: str, version: int
    ) -> MutationResult: ...
    async def state(self) -> HyperState: ...
    async def configure(self, body: HyperModelPatch, key: str, version: int) -> MutationResult: ...


class NotificationPort(Protocol):
    async def preferences(self) -> HyperNotificationPreferences: ...
    async def configure(
        self, body: HyperNotificationPreferencesPatch, key: str, version: int
    ) -> MutationResult: ...
    async def page(
        self,
        objective: str | None,
        unread: bool,
        limit: int,
        cursor: str | None,
        include_reminder_count: bool = False,
        pending_only: bool = False,
        include_stage_previews: bool = False,
        include_execution_summaries: bool = False,
        conversation_id: str | None = None,
        include_event_position: bool = False,
    ) -> HyperNotificationPage: ...
    async def sources(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperNotificationSources: ...
    async def read(
        self, identity: str, body: HyperNotificationRead, key: str
    ) -> MutationResult: ...


class WorkItemQueuePort(Protocol):
    async def latest_progress(self, objective: str) -> HyperLatestProgressReport: ...
    async def handoff_source(
        self, task_id: str, objective_id: str, handoff_id: str
    ) -> HyperHandoffFileSource: ...

    async def set_priority(
        self, task_id: str, body: HyperTaskPriorityPatch, key: str, version: int
    ) -> MutationResult: ...
    async def reports(
        self,
        task_id: str,
        limit: int,
        cursor: str | None,
        objective_id: str | None,
        report_id: str | None,
    ) -> HyperWorkspaceReportPage: ...
    async def control(
        self,
        task_id: str,
        action: TaskControl,
        body: HyperTaskControlRequest,
        key: str,
        version: int,
    ) -> MutationResult: ...
    async def page(
        self,
        objective_id: str | None,
        workspace_id: str | None,
        state: HyperTaskState | None,
        limit: int,
        cursor: str | None,
        activity_filter: HyperTaskActivity | None = None,
        task_ids: list[str] | None = None,
        conversation_id: str | None = None,
        needs_input: bool = False,
    ) -> HyperTaskPage: ...
    async def get(self, task_id: str, objective_id: str | None) -> HyperTaskDetail: ...
    async def instructions(
        self,
        task_id: str,
        objective_id: str | None,
        limit: int,
        cursor: str | None,
        *,
        include_replies: bool = False,
    ) -> HyperInstructionPage: ...
    async def instruction_source(
        self, session: str, message: str, version: int, digest: str
    ) -> HyperInstructionSource: ...
    async def joint_attempts(
        self, task_id: str, objective_id: str | None, limit: int, cursor: str | None
    ) -> HyperJointAttemptPage: ...
    async def prerequisites(
        self, task_id: str, objective_id: str | None, limit: int, cursor: str | None
    ) -> HyperPrerequisitePage: ...


class TargetJournalPort(Protocol):
    async def adoption_candidates(
        self, workspace: str | None, limit: int, cursor: str | None, resolution: str | None = None
    ) -> HyperAdoptionPage: ...
    async def page(
        self,
        objective_id: str,
        revision: int | None,
        limit: int,
        cursor: str | None,
        resolution_id: str | None = None,
    ) -> HyperTargetPage: ...
    async def change(
        self,
        objective_id: str,
        resolution_id: str,
        body: HyperTargetLookup | HyperTargetAnswer | HyperTaskAdoption,
        key: str,
        version: int,
    ) -> MutationResult: ...


class ObjectiveJournalPort(Protocol):
    async def restore_review(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperRestoreReview: ...
    async def context(
        self, identity: str, decision: str | None, limit: int, cursor: str | None
    ) -> HyperObjectiveContext: ...
    async def context_sources(
        self, identity: str, receipt: str, limit: int, cursor: str | None
    ) -> HyperContextSources: ...
    async def context_input_passages(
        self, identity: str, receipt: str, source: str, limit: int, cursor: str | None
    ) -> HyperContextInputPassages: ...
    async def clear_context(
        self, identity: str, body: HyperEpochRequest, key: str, version: int
    ) -> MutationResult: ...
    async def review(self, identity: str, review_id: str) -> HyperInquiryReceipt: ...
    async def withdraw_file(
        self, identity: str, rule_id: str, body: HyperEpochRequest, key: str, version: int
    ) -> MutationResult: ...
    async def epoch(self) -> str: ...
    async def get(self, identity: str, plan_view: PlanView = "full") -> HyperObjectiveDetail: ...
    async def progress(self, identity: str) -> HyperProgressSnapshot: ...
    async def source_requirements(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperRequirementPage: ...
    async def delivery_outcomes(
        self, identity: str, delivery: str, limit: int, cursor: str | None
    ) -> HyperDeliveryOutcomePage: ...
    async def list(
        self, limit: int, cursor: str | None, conversation: str | None = None
    ) -> HyperObjectivePage: ...
    async def conversations(
        self, limit: int, cursor: str | None, include_activity: bool = False
    ) -> HyperConversationPage: ...
    async def conversation(
        self, identity: str, include_activity: bool = False
    ) -> HyperConversation: ...
    async def history(
        self,
        identity: str,
        limit: int,
        cursor: str | None,
        revision: int | None = None,
        plan_view: PlanView = "full",
    ) -> HyperInputPage: ...
    async def submit(
        self,
        identity: str | None,
        body: HyperInputSubmit,
        key: str,
        *,
        conversation: str | None = None,
        new_conversation: bool = False,
    ) -> MutationResult: ...
    async def control(
        self,
        identity: str,
        action: Literal["pause", "resume", "stop"],
        body: HyperEpochRequest,
        key: str,
        version: int,
        plan_view: PlanView = "full",
    ) -> MutationResult: ...
