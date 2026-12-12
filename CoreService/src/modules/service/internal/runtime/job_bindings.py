"""Exhaustive background job handlers and their publication and timeout policies."""

from functools import partial

from zeekagent.domain.jobs import JobKind
from zeekagent.modules.agent.api.run_continuations import RunContinuationService, prepare_review
from zeekagent.modules.service.internal.application.hyper_conversation import interpret_turn
from zeekagent.modules.service.internal.application.hyper_experience import extract_experience
from zeekagent.modules.service.internal.application.hyper_planning import (
    CoordinatorWorker,
)
from zeekagent.modules.service.internal.application.session_titles import SessionTitleService
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobHandler
from zeekagent.modules.service.internal.runtime.services import RuntimeServices
from zeekagent.modules.storage.api.hyperagent import (
    ObjectiveJournal,
    PlanningJournal,
    publish_review,
)


def job_handlers(
    state: RuntimeServices,
    run_continuations: RunContinuationService,
    coordinator_worker: CoordinatorWorker,
    planning: PlanningJournal,
    objective_journal: ObjectiveJournal,
) -> dict[JobKind, JobHandler]:
    settings = state.settings
    titles = SessionTitleService(state.session_starts)
    assert state.model_discovery is not None and state.provider_tests is not None
    return {
        "approval_continuation": JobHandler(partial(prepare_review, run_continuations)),
        "hyper_coordination": JobHandler(
            coordinator_worker.execute,
            settings.limits.tool_timeout_seconds,
            planning.publish,
        ),
        "hyper_conversation": JobHandler(
            partial(
                interpret_turn,
                worker=coordinator_worker,
                journal=state.hyper_chat,
                objectives=objective_journal,
            ),
            settings.limits.tool_timeout_seconds,
            state.hyper_chat.publish,
        ),
        "hyper_review": JobHandler(
            coordinator_worker.review,
            settings.limits.tool_timeout_seconds,
            partial(publish_review, jobs=state.jobs),
        ),
        "hyper_experience": JobHandler(
            partial(extract_experience, coordinator_worker, state.settings_service),
            settings.limits.tool_timeout_seconds,
            max_attempts=3,
        ),
        "session_title": JobHandler(titles.execute, 60, titles.publish),
        "session_delete": JobHandler(state.lifecycle.execute, 900, state.lifecycle.publish),
        "model_discovery": JobHandler(
            state.model_discovery.execute,
            settings.limits.tool_timeout_seconds,
            state.model_discovery.publish,
        ),
        "provider_test": JobHandler(
            state.provider_tests.execute,
            state.provider_tests.timeout_seconds,
            deadline_result=state.provider_tests.timeout_result,
        ),
        "memory_extraction": JobHandler(
            state.memory_extraction.execute,
            settings.limits.tool_timeout_seconds,
            max_attempts=3,
        ),
        "index_rebuild": JobHandler(
            state.index_rebuild.execute,
            # This maintenance job has its own deadline, not an Agent run budget.
            3600,
            max_attempts=3,
        ),
        "workflow_conversion": JobHandler(
            state.workflow_drafting.execute,
            settings.limits.tool_timeout_seconds,
        ),
        "installation": JobHandler(
            state.installations.execute,
            settings.installations.install_timeout_seconds
            + settings.installations.source_timeout_seconds,
            state.installations.publish,
        ),
        "git": JobHandler(
            state.git_operations.execute,
            settings.working_copies.prepare_timeout_seconds
            + settings.limits.tool_timeout_seconds * 3,
        ),
        "export": JobHandler(state.exports.execute, settings.limits.tool_timeout_seconds),
        "workspace_export": JobHandler(
            state.workspace_exports.execute,
            settings.limits.tool_timeout_seconds,
        ),
        "workspace_import": JobHandler(
            state.workspace_imports.execute,
            settings.installations.install_timeout_seconds,
            state.workspace_imports.publish,
        ),
        "workspace_registration": JobHandler(
            state.workspace_registrations.execute,
            settings.limits.tool_timeout_seconds,
            state.workspace_registrations.records.publish,
        ),
        "share": JobHandler(state.share_publisher.execute, settings.limits.tool_timeout_seconds),
        "working_copy": JobHandler(
            state.working_copies.execute,
            settings.working_copies.prepare_timeout_seconds,
        ),
        "fork": JobHandler(state.forks.execute, settings.working_copies.prepare_timeout_seconds),
        "changeset": JobHandler(
            state.changesets.execute,
            settings.working_copies.prepare_timeout_seconds,
        ),
        "mcp_connection": JobHandler(
            state.mcp_connections.execute, settings.limits.tool_timeout_seconds
        ),
    }
