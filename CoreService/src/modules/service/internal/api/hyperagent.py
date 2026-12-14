"""Native coordination API; a workspace filter narrows discovery, not user identity."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.coordination_memories import (
    CoordinationMemory,
    CoordinationMemoryPage,
    CoordinationMemoryReceipt,
    CoordinationMemoryRevision,
    explicit_preference,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.hyper_context import (
    HyperContextClearReceipt,
    HyperContextInputPassages,
    HyperContextSources,
    HyperObjectiveContext,
)
from zeekagent.domain.hyper_conversation import (
    HyperConversationInputPage,
    HyperConversationReceipt,
    HyperConversationTurnPage,
)
from zeekagent.domain.hyper_execution_settings import (
    HyperTaskSettingsPatch,
    HyperTaskSettingsReceipt,
)
from zeekagent.domain.hyper_handoffs import HyperFileHandoffState, HyperHandoffFileSource
from zeekagent.domain.hyper_inquiries import (
    HyperInquiryReceipt,
    HyperLatestProgressReport,
    HyperProgressSnapshot,
    HyperWorkspaceReportPage,
    inquiry_kind,
)
from zeekagent.domain.hyper_joint import HyperJointAttemptPage
from zeekagent.domain.hyper_notifications import (
    HyperNotificationPage,
    HyperNotificationPreferences,
    HyperNotificationPreferencesPatch,
    HyperNotificationRead,
    HyperNotificationReadReceipt,
    HyperNotificationSources,
)
from zeekagent.domain.hyper_objectives import (
    HyperConversation,
    HyperConversationPage,
    HyperConversationRead,
    HyperDeliveryOutcomePage,
    HyperEpochRequest,
    HyperInputPage,
    HyperInputReceipt,
    HyperInputSubmit,
    HyperModelPatch,
    HyperObjectiveDetail,
    HyperObjectivePage,
    HyperState,
)
from zeekagent.domain.hyper_planning import PlanView
from zeekagent.domain.hyper_profile_commands import alias_command
from zeekagent.domain.hyper_purpose import (
    HyperPurposeDecision,
    HyperPurposeDecisionReceipt,
    HyperWorkspaceProfileReview,
)
from zeekagent.domain.hyper_reporting import project_text, report_passages
from zeekagent.domain.hyper_requirements import HyperRequirementPage
from zeekagent.domain.hyper_restore import (
    HyperRestoreFilePage,
    HyperRestoreReview,
    HyperResumeRequest,
)
from zeekagent.domain.hyper_targets import (
    HyperAdoptionPage,
    HyperTargetAnswer,
    HyperTargetLookup,
    HyperTargetPage,
    HyperTargetResolution,
    HyperTaskAdoption,
)
from zeekagent.domain.hyper_tasks import (
    HyperInstructionPage,
    HyperInstructionSource,
    HyperPrerequisitePage,
    HyperTaskActivity,
    HyperTaskControlReceipt,
    HyperTaskControlRequest,
    HyperTaskDetail,
    HyperTaskPage,
    HyperTaskPriorityPatch,
    HyperTaskPriorityReceipt,
    HyperTaskState,
)
from zeekagent.domain.hyper_workspace_policy import HyperWorkspacePolicy, HyperWorkspacePolicyPatch
from zeekagent.domain.hyper_workspace_registration import (
    HyperWorkspaceRegistration,
    directory_instruction,
)
from zeekagent.domain.hyperagent import (
    HyperAgentPage,
    HyperWorkspaceActivityPage,
    HyperWorkspacePage,
)
from zeekagent.domain.jobs import JobAccepted
from zeekagent.modules.hyperagent.api.directory import HyperAgent
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    database,
    mutation_response,
)
from zeekagent.modules.service.internal.api.memories import Memories
from zeekagent.modules.service.internal.application.hyper_execution_settings import (
    WorkItemSettingsService,
)
from zeekagent.modules.service.internal.application.workspace_change_views import restore_files
from zeekagent.modules.storage.api.hyper_chat import (
    ConversationTurnJournal,
    mark_conversation_read,
    require_visible_objective,
    retire_conversation,
)


async def visible_objective(request: Request) -> None:
    identity = request.path_params.get("objective_id")
    if identity:
        async with database(request).engine.connect() as connection:
            await require_visible_objective(connection, identity)


router = APIRouter(
    prefix="/api/v1/hyperagent", tags=["HyperAgent"], dependencies=[Depends(visible_objective)]
)
workspace_policy_router = APIRouter(prefix="/api/v1/workspaces", tags=["HyperAgent"])
PageSize = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(min_length=1, max_length=256)]


def global_coordinator(request: Request) -> HyperAgent:
    coordinator: HyperAgent = request.app.state.hyperagent
    return coordinator


Coordinator = Annotated[HyperAgent, Depends(global_coordinator)]


def chat_journal(request: Request) -> ConversationTurnJournal:
    journal: ConversationTurnJournal = request.app.state.hyper_chat
    return journal


ChatTurns = Annotated[ConversationTurnJournal, Depends(chat_journal)]


def check_new_task_mode(request: Request, body: HyperInputSubmit, *, existing: bool) -> None:
    preferences = body.new_task_settings or (None if existing else body.execution_settings)
    if preferences and preferences.harness_mode:
        HarnessPolicy.select(
            preferences.harness_mode, {}, {}, request.app.state.settings.harness_disabled
        ).require_available()


def interpret_message(body: HyperInputSubmit, *, existing: bool) -> bool:
    if not body.interpretation:
        return False
    if body.file_handoffs or body.continue_from or body.reply_to:
        return True
    if existing and inquiry_kind(body.text) and body.execution_settings is None:
        return False
    reporting = report_passages(body.text)
    if reporting and not project_text(body.text, [(p.start, p.end) for p in reporting]).strip():
        return False
    return not (
        directory_instruction(body.text, standalone=True)
        or alias_command(body.text)
        or explicit_preference(body.text)
    )


@router.get(
    "/conversations/{conversation_id}/turns",
    operation_id="listHyperConversationTurns",
    summary="Read conversation replies and links to delegated work",
)
async def list_chat_turns(
    conversation_id: str,
    chat: ChatTurns,
    limit: PageSize = 50,
    cursor: Cursor = None,
    objective_id: str | None = None,
    include_receipts: bool = False,
) -> HyperConversationTurnPage:
    return await chat.page(
        conversation_id, objective_id, limit, cursor, include_receipts=include_receipts
    )


@router.get(
    "/conversations/{conversation_id}/inputs",
    operation_id="listHyperConversationInputs",
    summary="Read standalone user instructions from all objectives in one conversation",
)
async def list_chat_inputs(
    conversation_id: str,
    chat: ChatTurns,
    limit: PageSize = 50,
    cursor: Cursor = None,
    include_receipts: bool = False,
) -> HyperConversationInputPage:
    return await chat.inputs_page(conversation_id, limit, cursor, include_receipts=include_receipts)


@router.post(
    "/conversations/{conversation_id}/turns/{turn_id}/retry",
    operation_id="retryHyperConversationTurn",
    summary="Retry an unanswered conversation turn",
    response_model=HyperConversationReceipt,
    status_code=202,
    openapi_extra=IDEMPOTENT,
)
async def retry_chat_turn(
    conversation_id: str,
    turn_id: str,
    body: HyperEpochRequest,
    key: IdempotencyKey,
    chat: ChatTurns,
) -> JSONResponse:
    return mutation_response(await chat.retry(conversation_id, turn_id, body.database_epoch, key))


@router.post(
    "/workspace-registrations",
    operation_id="ensureHyperWorkspace",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
    summary="Register or reuse a user-designated workspace directory",
)
async def register_workspace(
    body: HyperWorkspaceRegistration, request: Request, key: IdempotencyKey
) -> JSONResponse:
    receipt = await request.app.state.workspace_registrations.accept(body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(receipt)


@workspace_policy_router.get(
    "/{workspace_id}/hyperagent-policy",
    operation_id="getHyperWorkspacePolicy",
    summary="Read workspace intake for new coordinator assignments",
)
async def get_workspace_policy(
    workspace_id: str, coordinator: Coordinator, response: Response
) -> HyperWorkspacePolicy:
    policy = await coordinator.settings.workspace_policy(workspace_id)
    response.headers["ETag"] = f'"{policy.version}"'
    return policy


@workspace_policy_router.patch(
    "/{workspace_id}/hyperagent-policy",
    operation_id="updateHyperWorkspacePolicy",
    summary="Pause new assignments or restore inherited dispatch for a workspace",
    response_model=HyperWorkspacePolicy,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def update_workspace_policy(
    workspace_id: str,
    body: HyperWorkspacePolicyPatch,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.settings.update_workspace_policy(workspace_id, body, key, version)
    )


@router.get(
    "/workspaces/{workspace_id}/profile",
    operation_id="getHyperWorkspaceProfile",
    summary="Review current workspace purpose evidence and proposed changes",
)
async def workspace_profile(
    workspace_id: str, coordinator: Coordinator, limit: PageSize = 50, cursor: Cursor = None
) -> HyperWorkspaceProfileReview:
    return await coordinator.workspace_profile(workspace_id, limit, cursor)


@router.post(
    "/workspaces/{workspace_id}/profile/suggestions/{suggestion_id}/decide",
    operation_id="decideHyperWorkspacePurpose",
    summary="Accept or ignore a source-linked workspace purpose",
    openapi_extra=VERSIONED_IDEMPOTENT,
    response_model=HyperPurposeDecisionReceipt,
)
async def decide_purpose(
    workspace_id: str,
    suggestion_id: str,
    coordinator: Coordinator,
    body: HyperPurposeDecision,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.decide_purpose(workspace_id, suggestion_id, body, key, version)
    )


@router.get(
    "/workspaces/{workspace_id}/activity",
    operation_id="listHyperWorkspaceActivity",
    summary="Browse recent work with a current workspace result or delivery reference",
)
async def list_workspace_activity(
    workspace_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
    task_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> HyperWorkspaceActivityPage:
    return await coordinator.workspace_activity(workspace_id, limit, cursor, task_id)


@router.get(
    "/notification-preferences",
    operation_id="getHyperNotificationPreferences",
    summary="Read the local user's coordination reminder preferences",
)
async def get_notification_preferences(
    coordinator: Coordinator, response: Response
) -> HyperNotificationPreferences:
    result = await coordinator.notifications.preferences()
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.patch(
    "/notification-preferences",
    operation_id="updateHyperNotificationPreferences",
    summary="Change the local user's coordination reminder preferences",
    response_model=HyperNotificationPreferences,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def update_notification_preferences(
    body: HyperNotificationPreferencesPatch,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.notifications.configure(body, key, version))


@router.get(
    "/objectives/{objective_id}/latest-progress-report",
    operation_id="getHyperLatestProgressReport",
    summary="Read the latest progress excerpt from an active workspace assignment",
)
async def get_latest_progress_report(
    objective_id: str, coordinator: Coordinator
) -> HyperLatestProgressReport:
    return await coordinator.tasks.latest_progress(objective_id)


@router.get(
    "/notifications",
    operation_id="listHyperNotifications",
    summary="Browse published coordination notifications",
)
async def list_notifications(
    coordinator: Coordinator,
    objective_id: str | None = None,
    conversation_id: str | None = None,
    unread_only: bool = False,
    include_reminder_count: bool = False,
    pending_only: bool = False,
    include_stage_previews: bool = False,
    include_execution_summaries: bool = False,
    include_event_position: bool = False,
    limit: Annotated[int, Query(ge=0, le=200)] = 50,
    cursor: Cursor = None,
) -> HyperNotificationPage:
    return await coordinator.notifications.page(
        objective_id,
        unread_only,
        limit,
        cursor,
        include_reminder_count,
        pending_only,
        include_stage_previews,
        include_execution_summaries,
        conversation_id,
        include_event_position=include_event_position,
    )


@router.get(
    "/notifications/{notification_id}/sources",
    operation_id="listHyperNotificationSources",
    summary="Browse the original workspace results included in a stage or final report",
)
async def list_notification_sources(
    notification_id: str, coordinator: Coordinator, limit: PageSize = 50, cursor: Cursor = None
) -> HyperNotificationSources:
    return await coordinator.notifications.sources(notification_id, limit, cursor)


@router.post(
    "/notifications/{notification_id}/read",
    operation_id="markHyperNotificationRead",
    summary="Acknowledge the displayed revision of one notification",
    openapi_extra=IDEMPOTENT,
    response_model=HyperNotificationReadReceipt,
)
async def mark_notification_read(
    notification_id: str, coordinator: Coordinator, body: HyperNotificationRead, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await coordinator.notifications.read(notification_id, body, key))


@router.get(
    "/tasks/{task_id}/reports",
    operation_id="listHyperTaskReports",
    summary="Browse reports published by the bound workspace invocation",
)
async def list_task_reports(
    task_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
    objective_id: str | None = None,
    report_id: str | None = None,
) -> HyperWorkspaceReportPage:
    return await coordinator.tasks.reports(task_id, limit, cursor, objective_id, report_id)


MEMORY_VERSION_HEADERS = {
    "ETag": {
        "description": "Revision recorded for this coordination preference.",
        "schema": {"type": "string"},
    }
}


@router.get(
    "/memories",
    operation_id="listHyperMemories",
    summary="Browse the user's coordination preferences",
)
async def list_preferences(
    memories: Memories, limit: PageSize = 50, cursor: Cursor = None
) -> CoordinationMemoryPage:
    return await memories.coordination.page(limit, cursor)


@router.get(
    "/memories/{memory_id}",
    operation_id="getHyperMemory",
    responses={200: {"headers": MEMORY_VERSION_HEADERS}},
    summary="Read the original source of a coordination preference",
)
async def get_preference(
    memory_id: str, memories: Memories, response: Response
) -> CoordinationMemory:
    result = await memories.coordination.get(memory_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.post(
    "/memories/{memory_id}/revise",
    operation_id="reviseHyperMemory",
    responses={200: {"headers": MEMORY_VERSION_HEADERS}},
    summary="Replace a coordination preference",
    openapi_extra=VERSIONED_IDEMPOTENT,
    response_model=CoordinationMemoryReceipt,
)
async def revise_preference(
    memory_id: str,
    body: CoordinationMemoryRevision,
    memories: Memories,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await memories.coordination.change(
            memory_id, version, body.database_epoch, key, body.content
        )
    )


@router.post(
    "/memories/{memory_id}/confirm",
    operation_id="confirmHyperMemory",
    responses={200: {"headers": MEMORY_VERSION_HEADERS}},
    summary="Confirm a proposed workspace experience for future coordination",
    openapi_extra=VERSIONED_IDEMPOTENT,
    response_model=CoordinationMemoryReceipt,
)
async def confirm_experience(
    memory_id: str,
    body: HyperEpochRequest,
    memories: Memories,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await memories.coordination.change(
            memory_id, version, body.database_epoch, key, None, confirm=True
        )
    )


@router.post(
    "/memories/{memory_id}/forget",
    operation_id="forgetHyperMemory",
    responses={200: {"headers": MEMORY_VERSION_HEADERS}},
    summary="Forget a coordination preference",
    openapi_extra=VERSIONED_IDEMPOTENT,
    response_model=CoordinationMemoryReceipt,
)
async def forget_preference(
    memory_id: str,
    body: HyperEpochRequest,
    memories: Memories,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await memories.coordination.change(memory_id, version, body.database_epoch, key, None)
    )


CONTEXT_VERSION_HEADERS = {
    "ETag": {"description": "Current coordination context epoch.", "schema": {"type": "string"}}
}


@router.get(
    "/objectives/{objective_id}/context",
    responses={200: {"headers": CONTEXT_VERSION_HEADERS}},
    operation_id="getHyperObjectiveContext",
    summary="Inspect recorded coordination decisions in their original context",
)
async def get_objective_context(
    objective_id: str,
    coordinator: Coordinator,
    response: Response,
    limit: PageSize = 50,
    cursor: Cursor = None,
    decision_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> HyperObjectiveContext:
    result = await coordinator.objectives.context(objective_id, decision_id, limit, cursor)
    response.headers["ETag"] = f'"{result.context_epoch}"'
    return result


@router.get(
    "/objectives/{objective_id}/context/{receipt_id}/sources",
    operation_id="listHyperContextSources",
    summary="Read the versioned sources of one coordination decision",
)
async def context_sources(
    objective_id: str,
    receipt_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperContextSources:
    return await coordinator.objectives.context_sources(objective_id, receipt_id, limit, cursor)


@router.get(
    "/objectives/{objective_id}/context/{receipt_id}/inputs/{input_id}/passages",
    operation_id="listHyperContextInputPassages",
    summary="Read the exact passages of one original used in the final planning request",
)
async def context_input_passages(
    objective_id: str,
    receipt_id: str,
    input_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperContextInputPassages:
    return await coordinator.objectives.context_input_passages(
        objective_id, receipt_id, input_id, limit, cursor
    )


@router.post(
    "/objectives/{objective_id}/context/clear",
    operation_id="clearHyperObjectiveContext",
    summary="Rebuild coordination context from the objective's saved facts",
    responses={200: {"headers": CONTEXT_VERSION_HEADERS}},
    openapi_extra=VERSIONED_IDEMPOTENT,
    response_model=HyperContextClearReceipt,
)
async def clear_objective_context(
    objective_id: str,
    coordinator: Coordinator,
    body: HyperEpochRequest,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.objectives.clear_context(objective_id, body, key, version)
    )


@router.get(
    "/objectives/{objective_id}/reviews/{review_id}",
    operation_id="getHyperReportReview",
    summary="Read a coordination analysis and its current workspace references",
)
async def get_report_review(
    objective_id: str, review_id: str, coordinator: Coordinator
) -> HyperInquiryReceipt:
    return await coordinator.objectives.review(objective_id, review_id)


@router.get("/tasks", operation_id="listHyperTasks", summary="Browse coordination work items")
async def list_tasks(
    coordinator: Coordinator,
    objective_id: str | None = None,
    conversation_id: str | None = None,
    workspace_id: str | None = None,
    state: HyperTaskState | None = None,
    activity: HyperTaskActivity | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
    task_id: Annotated[list[str] | None, Query(max_length=50)] = None,
    needs_input: bool = False,
) -> HyperTaskPage:
    return await coordinator.tasks.page(
        objective_id,
        workspace_id,
        state,
        limit,
        cursor,
        activity,
        task_id,
        conversation_id,
        needs_input=needs_input,
    )


@router.get(
    "/tasks/{task_id}", operation_id="getHyperTask", summary="Read one coordination work item"
)
async def get_task(
    task_id: str,
    coordinator: Coordinator,
    response: Response,
    request: Request,
    objective_id: str | None = None,
) -> HyperTaskDetail:
    detail = await coordinator.tasks.get(task_id, objective_id)
    if detail.activity == "checking_startup" and detail.run_id and request.app.state.dispatcher:
        request.app.state.dispatcher.recovery.prioritize(detail.run_id)
    response.headers["ETag"] = f'"{detail.version}"'
    return detail


@router.patch(
    "/tasks/{task_id}/priority",
    operation_id="setHyperTaskPriority",
    summary="Set the queue priority of a pending work item",
    response_model=HyperTaskPriorityReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def set_task_priority(
    task_id: str,
    body: HyperTaskPriorityPatch,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.tasks.set_priority(task_id, body, key, version))


@router.patch(
    "/tasks/{task_id}/execution-settings",
    operation_id="updateHyperTaskExecutionSettings",
    summary="Update the model or permissions of one work item",
    response_model=HyperTaskSettingsReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def update_task_settings(
    task_id: str,
    body: HyperTaskSettingsPatch,
    request: Request,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    service: WorkItemSettingsService = request.app.state.work_item_settings
    return mutation_response(await service.patch(task_id, body, key, version))


@router.post(
    "/tasks/{task_id}/pause",
    operation_id="pauseHyperTask",
    summary="Pause new coordination for one work item",
    status_code=202,
    response_model=HyperTaskControlReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def pause_task(
    task_id: str,
    body: HyperTaskControlRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.tasks.control(task_id, "pause", body, key, version))


@router.post(
    "/tasks/{task_id}/resume",
    operation_id="resumeHyperTask",
    summary="Resume coordination for one work item",
    status_code=202,
    response_model=HyperTaskControlReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resume_task(
    task_id: str,
    body: HyperTaskControlRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.tasks.control(task_id, "resume", body, key, version))


@router.post(
    "/tasks/{task_id}/stop",
    operation_id="stopHyperTask",
    summary="Stop one managed work item",
    status_code=202,
    response_model=HyperTaskControlReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def stop_task(
    task_id: str,
    body: HyperTaskControlRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.tasks.control(task_id, "stop", body, key, version))


@router.post(
    "/tasks/{task_id}/detach",
    operation_id="detachHyperTask",
    summary="Release a work item from coordination",
    status_code=202,
    response_model=HyperTaskControlReceipt,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def detach_task(
    task_id: str,
    body: HyperTaskControlRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(await coordinator.tasks.control(task_id, "detach", body, key, version))


@router.get(
    "/sessions/{session_id}/instructions/{message_id}/source",
    operation_id="getHyperInstructionSource",
    summary="Locate the original request for a received workspace instruction",
)
async def received_instruction_source(
    session_id: str,
    message_id: str,
    message_version: Annotated[int, Query(ge=1)],
    message_digest: Annotated[str, Query(pattern=r"^sha256:[0-9a-f]{64}$")],
    coordinator: Coordinator,
) -> HyperInstructionSource:
    return await coordinator.tasks.instruction_source(
        session_id, message_id, message_version, message_digest
    )


@router.get(
    "/tasks/{task_id}/instructions",
    operation_id="listHyperTaskInstructions",
    summary="Read instructions received by the workspace",
)
async def task_instructions(
    task_id: str,
    coordinator: Coordinator,
    objective_id: str | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
    include_replies: bool = False,
) -> HyperInstructionPage:
    return await coordinator.tasks.instructions(
        task_id, objective_id, limit, cursor, include_replies=include_replies
    )


@router.get(
    "/tasks/{task_id}/dependencies",
    operation_id="listHyperTaskDependencies",
    summary="Read the required upstream deliveries",
)
async def task_dependencies(
    task_id: str,
    coordinator: Coordinator,
    objective_id: str | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperPrerequisitePage:
    return await coordinator.tasks.prerequisites(task_id, objective_id, limit, cursor)


@router.get(
    "/tasks/{task_id}/handoffs/{handoff_id}/source",
    operation_id="getHyperHandoffFileSource",
    summary="Locate the producing workspace's original delivered file",
)
async def handoff_file_source(
    task_id: str, handoff_id: str, objective_id: str, coordinator: Coordinator, response: Response
) -> HyperHandoffFileSource:
    response.headers["Cache-Control"] = "no-store"
    return await coordinator.tasks.handoff_source(task_id, objective_id, handoff_id)


@router.get(
    "/tasks/{task_id}/joint-attempts",
    operation_id="listHyperJointAttempts",
    summary="Read observed joint verification attempts",
)
async def joint_attempts(
    task_id: str,
    coordinator: Coordinator,
    objective_id: str | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperJointAttemptPage:
    return await coordinator.tasks.joint_attempts(task_id, objective_id, limit, cursor)


@router.get("", operation_id="getHyperAgent", summary="Read the local coordination state")
async def state(coordinator: Coordinator, response: Response) -> HyperState:
    current = await coordinator.state()
    response.headers["ETag"] = f'"{current.config_revision}"'
    return current


@router.patch(
    "",
    operation_id="updateHyperAgent",
    summary="Set the global coordinator model",
    response_model=HyperState,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def configure(
    body: HyperModelPatch, coordinator: Coordinator, key: IdempotencyKey, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await coordinator.settings.configure(body, key, version))


@router.post(
    "/objectives/{objective_id}/file-handoffs/{rule_id}/withdraw",
    operation_id="withdrawHyperFileHandoff",
    summary="Withdraw a directed file designation",
    response_model=HyperFileHandoffState,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def withdraw_file(
    objective_id: str,
    rule_id: str,
    body: HyperEpochRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.objectives.withdraw_file(objective_id, rule_id, body, key, version)
    )


@router.get(
    "/conversations",
    operation_id="listHyperConversations",
    summary="Browse coordination conversations",
)
async def list_conversations(
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
    include_activity: bool = False,
) -> HyperConversationPage:
    return await coordinator.objectives.conversations(limit, cursor, include_activity)


@router.get(
    "/conversations/{conversation_id}",
    operation_id="getHyperConversation",
    summary="Read a coordination conversation",
)
async def get_conversation(
    conversation_id: str,
    coordinator: Coordinator,
    include_activity: bool = False,
) -> HyperConversation:
    return await coordinator.objectives.conversation(conversation_id, include_activity)


@router.post(
    "/conversations/{conversation_id}/read",
    operation_id="markHyperConversationRead",
    summary="Mark the displayed conversation messages as read",
    status_code=204,
    response_class=Response,
    openapi_extra=IDEMPOTENT,
)
async def read_conversation_messages(
    conversation_id: str,
    body: HyperConversationRead,
    request: Request,
    key: IdempotencyKey,
) -> Response:
    result = await mark_conversation_read(database(request), conversation_id, body, key)
    return Response(status_code=result.status_code, headers=result.headers)


@router.delete(
    "/conversations/{conversation_id}",
    operation_id="deleteHyperConversation",
    summary="Delete a coordination conversation and retire its goals",
    status_code=204,
    response_class=Response,
    openapi_extra=IDEMPOTENT,
)
async def delete_conversation(
    conversation_id: str,
    database_epoch: Annotated[str, Query(min_length=1, max_length=256)],
    updated_at: Annotated[datetime, Query()],
    request: Request,
    key: IdempotencyKey,
) -> Response:
    result = await retire_conversation(
        database(request), conversation_id, database_epoch, updated_at, key
    )
    return Response(status_code=result.status_code, headers=result.headers)


@router.get("/objectives", operation_id="listHyperObjectives", summary="Browse global objectives")
async def list_objectives(
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
    conversation_id: Annotated[str | None, Query(min_length=1)] = None,
) -> HyperObjectivePage:
    return await coordinator.objectives.list(limit, cursor, conversation_id)


@router.get(
    "/objectives/{objective_id}/restore-review",
    operation_id="getHyperRestoreReview",
    summary="Compare restored work with its last known controls and execution receipts",
)
async def get_restore_review(
    objective_id: str, coordinator: Coordinator, limit: PageSize = 50, cursor: Cursor = None
) -> HyperRestoreReview:
    return await coordinator.objectives.restore_review(objective_id, limit, cursor)


@router.get(
    "/objectives/{objective_id}/restore-review/tasks/{task_id}/files",
    operation_id="listHyperRestoreFiles",
    summary="Browse recorded file versions or check one file in its original workspace",
)
async def list_restore_files(
    objective_id: str,
    task_id: str,
    request: Request,
    limit: PageSize = 50,
    cursor: Cursor = None,
    file_id: Annotated[str | None, Query(pattern=r"^hfile_[0-9a-f]{64}$")] = None,
) -> HyperRestoreFilePage:
    return await restore_files(database(request), objective_id, task_id, limit, cursor, file_id)


@router.get(
    "/objectives/{objective_id}/progress",
    operation_id="getHyperObjectiveProgress",
    summary="Count work items in each activity for one objective",
)
async def objective_progress(objective_id: str, coordinator: Coordinator) -> HyperProgressSnapshot:
    return await coordinator.objectives.progress(objective_id)


@router.get(
    "/objectives/{objective_id}/deliveries/{delivery_id}/outcomes",
    operation_id="listHyperDeliveryOutcomes",
    summary="Read the verified outcomes and source versions of one published delivery",
)
async def list_delivery_outcomes(
    objective_id: str,
    delivery_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperDeliveryOutcomePage:
    return await coordinator.objectives.delivery_outcomes(objective_id, delivery_id, limit, cursor)


@router.get(
    "/objectives/{objective_id}/requirements",
    operation_id="listHyperRequirements",
    summary="Read original user outcomes and their current acceptance owners",
)
async def list_requirements(
    objective_id: str, coordinator: Coordinator, limit: PageSize = 50, cursor: Cursor = None
) -> HyperRequirementPage:
    return await coordinator.objectives.source_requirements(objective_id, limit, cursor)


@router.get(
    "/objectives/{objective_id}",
    operation_id="getHyperObjective",
    summary="Read the objective and outstanding work",
)
async def get_objective(
    objective_id: str, coordinator: Coordinator, response: Response, plan_view: PlanView = "full"
) -> HyperObjectiveDetail:
    detail = await coordinator.objectives.get(objective_id, plan_view)
    response.headers["ETag"] = f'"{detail.version}"'
    return detail


@router.post(
    "/objectives",
    operation_id="createHyperObjective",
    summary=(
        "Accept a global objective or continue explicitly referenced work in its original objective"
    ),
    status_code=202,
    response_model=HyperInputReceipt | HyperConversationReceipt,
    openapi_extra=IDEMPOTENT,
)
async def create_objective(
    request: Request,
    body: HyperInputSubmit,
    coordinator: Coordinator,
    key: IdempotencyKey,
    chat: ChatTurns,
    conversation_id: Annotated[str | None, Query(min_length=1)] = None,
    new_conversation: bool = False,
) -> JSONResponse:
    check_new_task_mode(request, body, existing=False)
    if interpret_message(body, existing=False):
        if conversation_id and new_conversation:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Choose one conversation.", 422)
        return mutation_response(
            await chat.submit(
                body, key, chat=conversation_id, goal=None, new_conversation=new_conversation
            )
        )
    return mutation_response(
        await coordinator.objectives.submit(
            None, body, key, conversation=conversation_id, new_conversation=new_conversation
        )
    )


@router.get(
    "/objectives/{objective_id}/inputs",
    operation_id="listHyperObjectiveInputs",
    summary="Read original user messages",
)
async def list_inputs(
    objective_id: str,
    coordinator: Coordinator,
    limit: PageSize = 50,
    cursor: Cursor = None,
    input_revision: Annotated[int | None, Query(ge=1)] = None,
    plan_view: PlanView = "full",
) -> HyperInputPage:
    return await coordinator.objectives.history(
        objective_id, limit, cursor, input_revision, plan_view
    )


@router.post(
    "/objectives/{objective_id}/inputs",
    operation_id="submitHyperObjectiveInput",
    summary="Accept a follow-up for this objective",
    status_code=202,
    response_model=HyperInputReceipt | HyperConversationReceipt,
    openapi_extra=IDEMPOTENT,
)
async def submit_input(
    request: Request,
    objective_id: str,
    body: HyperInputSubmit,
    coordinator: Coordinator,
    key: IdempotencyKey,
    chat: ChatTurns,
) -> JSONResponse:
    check_new_task_mode(request, body, existing=True)
    if interpret_message(body, existing=True):
        return mutation_response(await chat.submit(body, key, chat=None, goal=objective_id))
    return mutation_response(await coordinator.objectives.submit(objective_id, body, key))


@router.post(
    "/objectives/{objective_id}/target-resolutions",
    operation_id="resolveHyperTarget",
    summary="Look up a workspace for a planned outcome",
    response_model=HyperTargetResolution,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resolve_target(
    objective_id: str,
    body: HyperTargetLookup,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.targets.change(objective_id, body.resolution_id, body, key, version)
    )


@router.get(
    "/adoption-candidates",
    operation_id="listHyperAdoptionCandidates",
    summary="Browse native tasks eligible for handover or continuation",
)
async def adoption_candidates(
    coordinator: Coordinator,
    workspace_id: Annotated[str | None, Query(min_length=1, max_length=256)] = None,
    resolution_id: str | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperAdoptionPage:
    """Return active and successfully completed native tasks within the selected workspace scope."""
    return await coordinator.targets.adoption_candidates(workspace_id, limit, cursor, resolution_id)


@router.post(
    "/objectives/{objective_id}/adoptions",
    operation_id="adoptHyperTask",
    summary="Continue a planned outcome in an explicitly selected native development",
    response_model=HyperTargetResolution,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def adopt_task(
    objective_id: str,
    body: HyperTaskAdoption,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.targets.change(objective_id, body.resolution_id, body, key, version)
    )


@router.get(
    "/objectives/{objective_id}/target-resolutions",
    operation_id="listHyperTargetResolutions",
    summary="Browse workspace choices and registered work",
)
async def list_targets(
    objective_id: str,
    coordinator: Coordinator,
    input_revision: Annotated[int | None, Query(ge=1)] = None,
    resolution_id: str | None = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperTargetPage:
    return await coordinator.targets.page(
        objective_id, input_revision, limit, cursor, resolution_id
    )


@router.post(
    "/objectives/{objective_id}/target-resolutions/{resolution_id}/answer",
    operation_id="answerHyperTargetResolution",
    summary="Record the user's answer to a frozen workspace choice",
    response_model=HyperTargetResolution,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def answer_target(
    objective_id: str,
    resolution_id: str,
    body: HyperTargetAnswer,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    return mutation_response(
        await coordinator.targets.change(objective_id, resolution_id, body, key, version)
    )


@router.post(
    "/objectives/{objective_id}/pause",
    operation_id="pauseHyperObjective",
    summary="Pause pending coordination",
    status_code=202,
    response_model=HyperObjectiveDetail,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def pause(
    objective_id: str,
    body: HyperEpochRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
    plan_view: PlanView = "full",
) -> JSONResponse:
    return mutation_response(
        await coordinator.objectives.control(objective_id, "pause", body, key, version, plan_view)
    )


@router.post(
    "/objectives/{objective_id}/resume",
    operation_id="resumeHyperObjective",
    summary="Resume paused coordination",
    status_code=202,
    response_model=HyperObjectiveDetail,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resume(
    objective_id: str,
    body: HyperResumeRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
    plan_view: PlanView = "full",
) -> JSONResponse:
    return mutation_response(
        await coordinator.objectives.control(objective_id, "resume", body, key, version, plan_view)
    )


@router.post(
    "/objectives/{objective_id}/stop",
    operation_id="stopHyperObjective",
    summary="Stop pending coordination",
    status_code=202,
    response_model=HyperObjectiveDetail,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def stop(
    objective_id: str,
    body: HyperEpochRequest,
    coordinator: Coordinator,
    key: IdempotencyKey,
    version: ResourceVersion,
    plan_view: PlanView = "full",
) -> JSONResponse:
    return mutation_response(
        await coordinator.objectives.control(objective_id, "stop", body, key, version, plan_view)
    )


@router.get(
    "/workspaces", operation_id="listHyperWorkspaces", summary="Browse coordination workspaces"
)
async def list_workspaces(
    request: Request,
    query: Annotated[str, Query(max_length=512)] = "",
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperWorkspacePage:
    """Read active registered workspace identities. Search only the directory, not project files."""
    coordinator: HyperAgent = request.app.state.hyperagent
    return await coordinator.workspaces(query=query, limit=limit, cursor=cursor)


@router.get("/agents", operation_id="listHyperAgents", summary="Browse workspace agents")
async def list_agents(
    request: Request,
    workspace_id: Annotated[str | None, Query(min_length=1, max_length=256)] = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperAgentPage:
    """Read active workspace sessions and their current Run status without adopting them."""
    coordinator: HyperAgent = request.app.state.hyperagent
    return await coordinator.agents(workspace_id=workspace_id, limit=limit, cursor=cursor)
