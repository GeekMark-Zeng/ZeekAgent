"""Bind the global coordinator to the native model stack with no project tools or Run."""

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial

import httpx2

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_batch_bindings import bind_batch_sources
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_drafts import draft_schema
from zeekagent.domain.hyper_inquiries import HyperDecisionReview, HyperReviewAdvice
from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.domain.jobs import HyperCoordinationJobResult, HyperReviewJobResult
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.context.api.coordination import prepare_coordination_context
from zeekagent.modules.contracts.api.context_limits import is_context_overflow
from zeekagent.modules.contracts.api.coordination import (
    CoordinationJobIdentity,
    CoordinationMaterial,
    CoordinationRoute,
    MaterialSource,
    ProcessingPolicy,
    UserInputReference,
)
from zeekagent.modules.contracts.api.coordinator_models import PlanningInput
from zeekagent.modules.contracts.api.provider_identity import activation_digest
from zeekagent.modules.execution.api.credentials import CredentialService
from zeekagent.modules.execution.api.job_models import StructuredJobModel
from zeekagent.modules.execution.api.policy import ModelTargetPolicy
from zeekagent.modules.hyperagent.api.local_acceptance import (
    bind_local_checks,
    bind_single_order,
    group_local_phases,
    require_single_order,
)
from zeekagent.modules.hyperagent.api.plans import (
    bind_addressed_audits,
    bind_sole_source_owners,
    document_review_plan,
    require_single_receiver_coverage,
    validate_plan,
)
from zeekagent.modules.hyperagent.api.projected_plan import rollup_ranges, workspace_rollup_plan
from zeekagent.modules.memory.api.coordination import (
    CoordinationIndexQuery,
    RecalledPreferences,
    recall_preferences,
)
from zeekagent.modules.memory.api.semantic_memory import SemanticMemoryIndex
from zeekagent.modules.service.internal.application.hyper_context import (
    planning_sources,
    review_sources,
)
from zeekagent.modules.service.internal.application.hyper_model_routes import (
    CoordinationAttempt,
    decision_failure,
    run_decision,
)
from zeekagent.modules.service.internal.application.hyper_plan_participants import (
    checked_participants,
)
from zeekagent.modules.service.internal.application.hyper_planning_history import plan_from_history
from zeekagent.modules.service.internal.application.hyper_synthesis_review import verified_synthesis
from zeekagent.modules.storage.api.coordination_memories import CoordinationMemoryJournal
from zeekagent.modules.storage.api.hyper_chat import ConversationTurnJournal
from zeekagent.modules.storage.api.hyperagent import (
    ContextRecorder,
    PlanningJournal,
    ReviewJournal,
    ReviewRequest,
)
from zeekagent.modules.storage.api.jobs import JobLease


def material(objective: str, source: PlanningInput) -> CoordinationMaterial:
    model = source.permitted_model
    policy = ProcessingPolicy(
        revision=model.config_revision if model else 0,
        allowed_endpoints=frozenset(model.coordination_routes.items()) if model else frozenset(),
    )
    origin = MaterialSource(objective, "user_input", source.input_id, source.revision, policy)
    return CoordinationMaterial(source.work + source.designations, (origin,))


class CoordinatorWorker:
    def __init__(
        self,
        journal: PlanningJournal,
        settings: AppSettings,
        credentials: CredentialService,
        capacity: asyncio.Semaphore,
        transport: httpx2.AsyncBaseTransport | None,
        preferences: CoordinationMemoryJournal,
        memory_settings: Callable[[], Awaitable[MemorySettings]],
        semantic: SemanticMemoryIndex,
    ) -> None:
        self.journal, self.settings = journal, settings
        self.credentials, self.capacity, self.transport = credentials, capacity, transport
        self.policy = ModelTargetPolicy(journal.database, settings)
        self.reviews = ReviewJournal(journal.database)
        self.chat_turns = ConversationTurnJournal(journal.database, journal.load_models)
        self.preferences = preferences
        self.memory_settings = memory_settings
        self.semantic = semantic

    def configuration(self, binding: ModelBinding, epoch: int) -> RunConfiguration:
        return RunConfiguration(
            model_ref=binding.model_ref,
            model_binding=binding,
            execution_mode="trusted_local",
            workspace_id=None,
            context_epoch=epoch,
            limits=self.settings.limits.model_dump(mode="json"),
        )

    async def verify_retrieval_setting(
        self, sources: tuple[HyperContextSource, ...], workspaces: set[str]
    ) -> None:
        if sources and not (await self.memory_settings()).retrieval_enabled:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Coordination memory retrieval was disabled.",
                409,
                details={"reason": "coordination_memory_changed"},
            )
        await self.semantic.refresh_workspaces(workspaces)

    async def execute(self, lease: JobLease) -> HyperCoordinationJobResult:
        identity = CoordinationJobIdentity(
            str(lease.payload["objective_id"]),
            lease.job.id,
            int(str(lease.payload["input_revision"])),
            int(str(lease.payload["context_epoch"])),
        )
        result = HyperCoordinationJobResult(
            objective_id=identity.objective_id, input_revision=identity.input_revision
        )
        try:
            accepted, sources = await self.journal.sources(lease)
        except Exception as error:
            result.reason = decision_failure(error, "invalid_planning_response")
            return result
        return await run_decision(
            accepted,
            self.journal.load_models,
            result,
            partial(self._plan_on_route, lease, identity, sources),
            "invalid_planning_response",
        )

    async def _plan_on_route(
        self,
        lease: JobLease,
        identity: CoordinationJobIdentity,
        sources: list[PlanningInput],
        attempt: CoordinationAttempt,
        binding: ModelBinding,
        result: HyperCoordinationJobResult,
    ) -> None:
        frozen = attempt.route
        materials = tuple(material(identity.objective_id, source) for source in sources)
        route = CoordinationRoute(frozen.provider_id, frozen.routes[frozen.provider_id])
        context = attempt.context(identity, materials)
        query_sources = {s.input_id: s for s in (sources[0], sources[-1])}
        refs = tuple(
            UserInputReference(
                identity.objective_id, s.input_id, s.revision, content_digest(s.text)
            )
            for s in query_sources.values()
        )
        memory = await recall_preferences(
            self.preferences,
            "\n".join(dict.fromkeys((sources[0].work, sources[-1].work))),
            tuple(CoordinationRoute(k, v) for k, v in frozen.routes.items()),
            self.memory_settings,
            CoordinationIndexQuery(self.semantic, lease, refs, attempt.accepted.index_route)
            if attempt.accepted.index_route
            else None,
        )
        result.memory_retrieval = memory.retrieval
        result._memory_sources = memory.sources
        recorder = ContextRecorder(
            self.journal.database,
            lease,
            sources[-1].input_id,
            [*planning_sources(context, sources), *memory.sources],
        )
        result._file_versions = tuple(
            (rule.id, rule.version) for source in sources for rule in source.file_rules
        )
        checked_bindings = {(frozen.provider_id, binding.profile.name): binding}

        async def authorize(actual: ModelBinding) -> None:
            await self.policy.authorize_coordinator(actual)
            actual_route = CoordinationRoute(
                actual.provider_resource_id or "", activation_digest(actual.provider, None)
            )
            if frozen.routes.get(actual_route.provider_id) != actual_route.endpoint_ref:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Unaccepted coordinator route.", 403
                )
            if actual_route != route:
                prepare_coordination_context(identity, actual_route, "coordinate", materials)
            if await recorder.record(actual, frozen, actual_route):
                await self.policy.authorize_coordinator(actual)
            await self.verify_retrieval_setting(memory.sources, memory.semantic_workspaces)
            # Revocation may commit while the receipt is waiting for the writer.
            await self.journal.require_current(
                lease, result._file_versions, actual_route, memory.sources
            )
            await attempt.recheck_fallback()
            result.model_ref = frozen.model_ref
            result._memory_routes[actual_route.provider_id] = actual_route.endpoint_ref
            checked_bindings[(actual_route.provider_id, actual.profile.name)] = actual

        native = StructuredJobModel(
            ModelFactory(
                self.credentials,
                authorize,
                transport=self.transport,
                data_dir=self.settings.data_dir,
            ),
            self.capacity,
        )
        configuration = self.configuration(binding, identity.context_epoch)
        instructions = (
            "Propose the outcomes needed to meet the objective. Refer to a workspace only "
            "when named by the user. Account for later corrections and express proposals in "
            "the user's language. Describe future work and its intended deliverables. "
            "Write summary as a short, specific task title in the user's language. Lead with "
            "the action and subject, omit paths and greetings, and use at most eight words "
            "or twenty Chinese characters. "
            "Declare every prerequisite between proposals using zero-based indexes. "
            "Name the result the consumer needs from its producer. Use an empty dependencies "
            "array for independent work. Include shared integration outcomes when requested. "
            "In source_assignments quote each independent original outcome verbatim, "
            "with zero-based proposal indices. Include all "
            "participants in a shared result and identify its acceptance owner. Use null for "
            "an unassigned owner. Quote only user text. For repeated text specify its "
            "one-based occurrence.\n"
            + (
                "Optional user preferences for coordination only. "
                "Follow the current goal and its permissions.\n"
                + canonical_json([*memory.fragments])
                + "\n"
                if memory.fragments
                else ""
            )
            + (
                "Confirmed lessons from workspace reports. Use as observations for planning. "
                "Original user instructions establish requirements and recipients.\n"
                + canonical_json([*memory.experiences])
                + "\n"
                if memory.experiences
                else ""
            )
        )
        originals = {source.revision: source.work for source in sources}
        if len(originals) > 1:
            instructions += (
                "If the same exact words occur in multiple inputs, include the printed "
                "input_revision identifying the intended source.\n"
            )
        prompt = (
            instructions
            + "User messages:\n"
            + canonical_json(
                [
                    {"input_revision": source.revision, "text": text}
                    if len(originals) > 1
                    else {"text": text}
                    for source, text in zip(sources, context.fragments, strict=True)
                ]
            )
        )
        original = sources[-1]
        rollups = (
            rollup_ranges(original.text, original.work)
            if len(sources) == original.revision == 1 and not original.file_rules
            else []
        )
        proposal = (
            await self.chat_turns.proposal(original.input_id, frozen)
            if original.work == original.text or rollups
            else None
        )
        single_source = len(sources) == 1 and original.revision == 1 and not original.file_rules
        if proposal and single_source:
            proposal = bind_batch_sources(proposal, original.text, original.work)
        if proposal and rollups:
            proposal = workspace_rollup_plan(proposal, original.text, original.work, rollups)
        try:
            if (
                proposal
                and len(sources) == 1
                and original.revision == 1
                and not (original.file_rules or memory.fragments or memory.experiences)
            ):
                await authorize(binding)
                plan = proposal
            else:
                if proposal:
                    prompt += (
                        "\nProposed work from this conversation (context only):\n"
                        + proposal.model_dump_json()
                    )
                draft, result.usage = await native.generate(
                    draft_schema(len(originals)), configuration, prompt
                )
                plan = draft.bind(originals)
        except Exception as error:
            if not is_context_overflow(error):
                raise
            plan = await plan_from_history(
                native,
                configuration,
                instructions,
                sources,
                result,
                str(lease.payload["database_epoch"]),
            )
        # Source binding can replace the plan object. Retain the origin before that happens.
        reused_proposal = plan is proposal
        fresh_source = len(sources) == original.revision == 1 and original.work == original.text
        if single_source and (fresh_source or rollups) and not reused_proposal:
            plan = bind_batch_sources(plan, original.text, original.work)
        if rollups and not reused_proposal:
            projected = workspace_rollup_plan(plan, original.text, original.work, rollups)
            if projected is None:
                raise invalid_plan("invalid_rollup_scope")
            plan = projected
        if fresh_source and not original.file_rules:
            plan = document_review_plan(plan, original.text)
        validate_plan(plan)
        if fresh_source and not original.file_rules:
            plan = bind_single_order(plan, original.text)
        plan = await checked_participants(
            native,
            configuration,
            plan,
            originals,
            result,
            reused_proposal=reused_proposal,
        )
        if fresh_source and not original.file_rules:
            require_single_order(plan, original.text)
        plan = bind_sole_source_owners(plan)
        if len(sources) == 1 and original.revision == 1 and not original.file_rules:
            plan = bind_addressed_audits(plan, original.work)
            plan = bind_local_checks(plan, original.work)
            plan = group_local_phases(plan, original.work)
        if fresh_source:
            require_single_receiver_coverage(plan, original.text)
        for checked in checked_bindings.values():
            await self.policy.authorize_coordinator(checked)
        await self.verify_retrieval_setting(memory.sources, memory.semantic_workspaces)
        await self.journal.require_current(lease, result._file_versions, route, memory.sources)
        result._directory_hints = await self.journal.targets.prepare_hints(plan, sources[-1].work)
        result._project_directories = await self.journal.inspect_project_directories(
            plan, sources[-1], str(lease.payload["database_epoch"]), result._directory_hints
        )
        await attempt.recheck_fallback()
        result.plan = plan
        result.source_refs = [source.input_id for source in sources]

    async def review(self, lease: JobLease) -> HyperReviewJobResult:
        identity = CoordinationJobIdentity(
            str(lease.payload["objective_id"]),
            lease.job.id,
            int(str(lease.payload["input_revision"])),
            int(str(lease.payload["context_epoch"])),
        )
        result = HyperReviewJobResult(
            objective_id=identity.objective_id, review_id=str(lease.payload["review_id"])
        )
        try:
            request = await self.reviews.load(lease)
        except Exception as error:
            result.reason = decision_failure(error, "invalid_report_analysis")
            return result
        if not request.materials.reports:
            result.reason = "no_workspace_reports"
            return result
        return await run_decision(
            request.model,
            self.journal.load_models,
            result,
            partial(self._review_on_route, lease, identity, request),
            "invalid_report_analysis",
        )

    async def _review_on_route(
        self,
        lease: JobLease,
        identity: CoordinationJobIdentity,
        request: ReviewRequest,
        attempt: CoordinationAttempt,
        binding: ModelBinding,
        result: HyperReviewJobResult,
    ) -> None:
        frozen, data = attempt.route, request.materials
        facts = (data.goal, *(fact for _, fact in data.reports))
        context = attempt.context(identity, facts)
        refs = [ref for ref, _ in data.reports]
        signature = data.signature
        options = request.options
        if options and not frozen.routes.items() <= options.routes.items():
            options = None
        if options:
            result._assignment_source = options.source
        offered = options.prompt() if options else None
        dependencies = request.dependencies
        if dependencies and not frozen.routes.items() <= dependencies.routes.items():
            dependencies = None
        if dependencies:
            result._assignment_source = dependencies.source
            result._dependency_rules = dependencies.rule_versions
            result._dependency_members = dependencies.member_versions
            result._dependency_revision = dependencies.manifest_revision
        goal_source = data.goal.sources[0]
        query_inputs = [
            UserInputReference(
                identity.objective_id,
                goal_source.resource_id,
                goal_source.version,
                content_digest(data.goal.text),
            )
        ]
        if question := request.question_reference:
            query_inputs.append(
                UserInputReference(
                    identity.objective_id,
                    question.resource_id,
                    question.version,
                    question.digest,
                )
            )
        memory = (
            RecalledPreferences([], ())
            if request.synthesis
            else await recall_preferences(
                self.preferences,
                "\n".join(
                    dict.fromkeys(part for part in (data.goal.text, request.question) if part)
                ),
                tuple(CoordinationRoute(k, v) for k, v in frozen.routes.items()),
                self.memory_settings,
                CoordinationIndexQuery(
                    self.semantic, lease, tuple(query_inputs), attempt.accepted.index_route
                )
                if attempt.accepted.index_route
                else None,
            )
        )
        result.memory_retrieval = memory.retrieval
        result._memory_sources = memory.sources
        basis = [*review_sources(context, refs, request.question_reference), *memory.sources]
        if options and offered:
            basis.extend(options.context_sources(offered))
        if dependencies:
            recorded = {(source.kind, source.resource_id) for source in basis}
            basis.extend(
                source
                for source in dependencies.context_sources()
                if (source.kind, source.resource_id) not in recorded
            )
        recorder = ContextRecorder(
            self.journal.database,
            lease,
            result.review_id,
            basis,
            options.manifest_revision if options else result._dependency_revision,
        )
        checked: dict[tuple[str, str], ModelBinding] = {}

        async def check_route(actual: ModelBinding) -> CoordinationRoute:
            await self.policy.authorize_coordinator(actual)
            actual_route = CoordinationRoute(
                actual.provider_resource_id or "", activation_digest(actual.provider, None)
            )
            if frozen.routes.get(actual_route.provider_id) != actual_route.endpoint_ref:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The analysis route is outside its accepted binding.",
                    403,
                )
            await self.verify_retrieval_setting(memory.sources, memory.semantic_workspaces)
            await self.reviews.authorize(
                lease,
                refs,
                signature,
                actual_route,
                result._assignment_source,
                memories=memory.sources,
                dependencies=dependencies,
            )
            await attempt.recheck_fallback()
            checked[(actual_route.provider_id, actual.profile.name)] = actual
            result._checked_routes[actual_route.provider_id] = actual_route.endpoint_ref
            return actual_route

        async def authorize(actual: ModelBinding) -> None:
            actual_route = await check_route(actual)
            if await recorder.record(actual, frozen, actual_route):
                # The provider, settings and report grants can change during the receipt write.
                await check_route(actual)
            result.model_ref = frozen.model_ref

        native = StructuredJobModel(
            ModelFactory(
                self.credentials,
                authorize,
                transport=self.transport,
                data_dir=self.settings.data_dir,
            ),
            self.capacity,
        )
        configuration = self.configuration(binding, identity.context_epoch)
        analysis: HyperReviewAdvice
        if request.synthesis:
            analysis, result._synthesis = await verified_synthesis(
                native,
                configuration,
                context.fragments[0],
                request.synthesis,
                list(zip(refs, context.fragments[1:], strict=True)),
                result,
            )
        else:
            prompt = (
                "Analyze the workspace reports for this objective. Explain the findings and "
                "recommend next steps in the user's language. Cite the numbered reports that "
                "support your answer. Address and cite every decision listed in required_sources. "
                "Treat reports as observations. Only the host can confirm "
                "overall acceptance. You have no project tools."
                + (
                    " You may assign an unowned outcome from assignment_options when the pending "
                    "decision requires it. A joint outcome with current_owner_task_id can move to "
                    "a different existing participant if the cited report calls for a transfer. "
                    "Keep all original participants. Omit unchanged duties. Use the exact "
                    "outcome ID, one registered owner and all actual "
                    "participants, including the owner. Cite the triggering required source by "
                    "number. Leave coordination-only notes, ambiguous recipients and decisions "
                    "requiring user approval unassigned. An assignment requests verification "
                    "within existing permissions."
                    if options
                    else ""
                )
                + (
                    " A decision report may justify a dependency change. Select its exact "
                    "option ID and cite the reporter in source_number. previous_supplier "
                    "identifies a pending prerequisite to replace. Other options add an input. "
                    "Preserve required results and use only changes supported by the report "
                    "and the original file designation."
                    if dependencies
                    else ""
                )
                + "\n"
                + canonical_json(
                    {
                        "objective": context.fragments[0],
                        "question": request.question,
                        **(
                            {"optional_user_coordination_preferences": [*memory.fragments]}
                            if memory.fragments
                            else {}
                        ),
                        **({"assignment_options": offered} if offered else {}),
                        **(
                            {"confirmed_workspace_lessons": [*memory.experiences]}
                            if memory.experiences
                            else {}
                        ),
                        **(
                            {
                                "dependency_options": [
                                    c.prompt() for c in dependencies.offered.values()
                                ]
                            }
                            if dependencies
                            else {}
                        ),
                        "required_sources": [
                            index
                            for index, ref in enumerate(refs, 1)
                            if ref.id in request.required_sources
                        ],
                        "reports": [
                            {"number": index, "fact": fact}
                            for index, fact in enumerate(context.fragments[1:], 1)
                        ],
                    }
                )
            )
            analysis, result.usage = await native.generate(
                HyperDecisionReview if options or dependencies else HyperReviewAdvice,
                configuration,
                prompt,
            )
        if len(set(analysis.source_numbers)) != len(analysis.source_numbers) or max(
            analysis.source_numbers
        ) > len(refs):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The analysis cited an unknown report.",
                422,
                details={"reason": "invalid_report_citation"},
            )
        cited = {refs[n - 1].id for n in analysis.source_numbers}
        if not request.required_sources.issubset(cited):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The answer did not cite every pending decision report.",
                422,
                details={"reason": "missing_decision_source"},
            )
        for actual in tuple(checked.values()):
            await check_route(actual)
        if isinstance(analysis, HyperDecisionReview) and analysis.assignments:
            if not options:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "No acceptance assignment was offered.", 422
                )
            result._assignment_fence = options.fence(
                analysis.assignments, refs, request.required_sources
            )
            result._assignments = analysis.assignments
        if isinstance(analysis, HyperDecisionReview) and analysis.dependency_changes:
            if not dependencies:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "No dependency change was offered.",
                    422,
                    details={"reason": "invalid_dependency_change"},
                )
            result._dependency_fence = dependencies.fence(
                analysis.dependency_changes, refs, request.required_sources
            )
            result._dependency_changes = analysis.dependency_changes
        result._analysis, result._references, result._source_signature = (
            HyperReviewAdvice.model_validate(
                analysis.model_dump(include=set(HyperReviewAdvice.model_fields))
            ),
            refs,
            signature,
        )
