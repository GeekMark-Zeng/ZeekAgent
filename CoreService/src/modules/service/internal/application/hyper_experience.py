"""Infer optional lessons from a published report through its permitted routes."""

from functools import partial
from math import ceil

from zeekagent.domain.coordination_memories import PreparedReportLessons, ReportLessons
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import HyperExperienceJobResult
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import Usage
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.contracts.api.context_limits import ContextInputLimit
from zeekagent.modules.contracts.api.coordinator_models import freeze_model, freeze_route
from zeekagent.modules.execution.api.job_models import StructuredJobModel
from zeekagent.modules.service.internal.application.hyper_model_routes import (
    CoordinationAttempt,
    WithdrawnFallback,
    may_try_next_route,
)
from zeekagent.modules.service.internal.application.hyper_planning import CoordinatorWorker
from zeekagent.modules.service.internal.application.settings import SettingsService
from zeekagent.modules.storage.api.coordination_memories import (
    extraction_settings_current,
    extraction_source,
    prepared_lessons,
    save_lessons,
)
from zeekagent.modules.storage.api.jobs import JobLease
from zeekagent.modules.storage.api.usage import aggregate_usage


async def extract_experience(
    worker: CoordinatorWorker, settings: SettingsService, lease: JobLease
) -> HyperExperienceJobResult:
    journal = worker.preferences
    result = HyperExperienceJobResult(report_id=str(lease.payload["report_id"]))
    saved = await journal.extracted_result(lease)
    if saved is not None:
        await journal.settle()
        return saved
    try:
        async with journal.db.engine.connect() as conn:
            source = await extraction_source(conn, lease)
            prior = await prepared_lessons(conn, lease)
        choice = await worker.memory_settings()
        if not choice.automatic_extraction:
            result.reason = "automatic_extraction_disabled"
            return result
        lookup = await worker.journal.load_models()
        selected = choice.extraction_model_ref
        accepted = (
            freeze_model(lookup(selected), source.origin_model.config_revision, "explicit", lookup)
            if selected
            else source.origin_model
        )
        candidates: list[tuple[CoordinationAttempt, ModelBinding]] = []
        for route in (accepted, *accepted.fallbacks):
            if route.routes.items() <= source.routes.items():
                attempt = CoordinationAttempt(accepted, route, worker.journal.load_models)
                try:
                    candidates.append((attempt, attempt.resolve(lookup)))
                except WithdrawnFallback:
                    continue
        if not candidates:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "No accepted extraction route can receive this report.",
                403,
            )
        used: dict[str, str] = {}
        checked: dict[tuple[str, str, str], tuple[CoordinationAttempt, ModelBinding]] = {}

        async def authorize(attempt: CoordinationAttempt, actual: ModelBinding) -> None:
            await worker.policy.authorize_coordinator(actual)
            await worker.memory_settings()
            await settings.get(source.report.workspace_id)
            async with journal.db.engine.connect() as conn:
                await conn.exec_driver_sql("BEGIN")
                current = await extraction_source(conn, lease)
                routes = freeze_route(actual).routes
                if (
                    current != source
                    or not routes.items() <= attempt.route.routes.items()
                    or not routes.items() <= current.routes.items()
                    or not await extraction_settings_current(
                        conn, source.report.workspace_id, selected
                    )
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The report extraction route changed.", 403
                    )
            await attempt.recheck_fallback()
            used.update(routes)
            checked[
                (attempt.route.model_ref, actual.provider_resource_id or "", actual.profile.name)
            ] = (attempt, actual)

        instructions = (
            "Infer reusable coordination lessons from this published workspace report. Include "
            "the content and an exact, unique supporting quote for each lesson. Omit transient "
            "status, user preferences, project identities, permissions and assignments. Return "
            "an empty lessons array when appropriate. Use the report's language.\n"
        )
        model_key = content_digest(
            {
                "models": [attempt.route.binding_digest for attempt, _ in candidates],
                "report": source.report.model_dump(mode="json"),
                "summary_digest": content_digest(source.summary),
                "source_routes": dict(source.routes),
                "selected": selected,
            }
        )
        draft = prior or PreparedReportLessons(source_key=model_key, offset=0, lessons=[])
        if draft.source_key != model_key or not draft.routes.items() <= source.routes.items():
            result.reason = "experience_source_changed"
            return result
        used.update(draft.routes)
        position = 0

        async def read_part(part: str) -> tuple[ReportLessons, Usage]:
            nonlocal position
            while True:
                attempt, binding = candidates[position]
                try:
                    await attempt.recheck_fallback()
                    native = StructuredJobModel(
                        ModelFactory(
                            worker.credentials,
                            partial(authorize, attempt),
                            transport=worker.transport,
                            data_dir=worker.settings.data_dir,
                        ),
                        worker.capacity,
                    )
                    return await native.generate(
                        ReportLessons,
                        worker.configuration(binding, int(str(lease.payload["context_epoch"]))),
                        instructions + canonical_json({"report": part}),
                    )
                except Exception as error:
                    if position + 1 >= len(candidates) or not may_try_next_route(error):
                        raise
                    position += 1

        remaining = [source.summary[draft.offset :]]
        while remaining:
            part = remaining.pop()
            try:
                output, usage = await read_part(part)
            except ContextInputLimit as error:
                # The native observer rejected this input before the provider received it.
                if len(part) <= 1:
                    raise
                expected = int(str(error.details["estimated_input_tokens"]))
                capacity = int(str(error.details["max_input_tokens"]))
                width = ceil(len(part) / max(2, ceil(expected / max(1, capacity))))
                remaining.extend(
                    reversed([part[i : i + width] for i in range(0, len(part), width)])
                )
                continue
            if any(lesson.quote not in part for lesson in output.lessons):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "A lesson cited a different report passage.", 422
                )
            draft.usage = aggregate_usage([draft.usage, usage]) if draft.offset else usage
            result.usage = draft.usage
            draft.offset += len(part)
            draft.routes = dict(used)
            draft.lessons.extend(output.lessons)
            if remaining:
                async with journal.db.transaction() as tx:
                    await save_lessons(tx, lease, source, draft, selected)
        for attempt, actual in tuple(checked.values()):
            await authorize(attempt, actual)
        await journal.suggest(lease, source, draft.lessons, used, selected, result)
    except ServiceError as error:
        if error.status_code >= 500:
            raise
        result.reason = str(error.details.get("reason") or error.code.value)
    return result
