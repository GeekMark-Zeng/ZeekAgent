"""Bind the global coordinator to the native model stack with no project tools or Run."""

import asyncio

import httpx2
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.jobs import HyperCoordinationJobResult
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.modules.context.api.coordination import prepare_coordination_context
from zeekagent.modules.contracts.api.coordination import (
    CoordinationJobIdentity,
    CoordinationMaterial,
    CoordinationRoute,
    MaterialSource,
    ProcessingPolicy,
)
from zeekagent.modules.contracts.api.coordinator_models import (
    ModelLookup,
    PlanningInput,
    freeze_model,
)
from zeekagent.modules.contracts.api.provider_identity import activation_digest
from zeekagent.modules.execution.api.credentials import CredentialService
from zeekagent.modules.execution.api.job_models import StructuredJobModel
from zeekagent.modules.execution.api.model_selection import ModelResolver
from zeekagent.modules.execution.api.policy import ModelTargetPolicy
from zeekagent.modules.hyperagent.api.plans import validate_plan, validate_source_assignments
from zeekagent.modules.storage.api.hyperagent import PlanningJournal
from zeekagent.modules.storage.api.jobs import JobLease


class UserCoordinatorModels:
    def __init__(self, resolver: ModelResolver) -> None:
        self.resolver = resolver

    async def load(self) -> ModelLookup:
        try:
            user, empty = await self.resolver.documents(None)
        except ServiceError as error:

            def unavailable(reference: str | None, failure: ServiceError = error) -> ModelBinding:
                raise failure

            return unavailable

        def resolve(reference: str | None) -> ModelBinding:
            return self.resolver.resolve_documents(
                user,
                empty,
                workspace_id=None,
                turn_model=reference,
                turn_model_present=reference is not None,
                session_model=None,
            )

        return resolve


def material(objective: str, source: PlanningInput) -> CoordinationMaterial:
    model = source.permitted_model
    policy = ProcessingPolicy(
        revision=model.config_revision if model else 0,
        allowed_endpoints=frozenset(model.routes.items()) if model else frozenset(),
    )
    origin = MaterialSource(objective, "user_input", source.input_id, source.revision, policy)
    return CoordinationMaterial(source.text + source.designations, (origin,))


class CoordinatorWorker:
    def __init__(
        self,
        journal: PlanningJournal,
        settings: AppSettings,
        credentials: CredentialService,
        capacity: asyncio.Semaphore,
        transport: httpx2.AsyncBaseTransport | None,
    ) -> None:
        self.journal, self.settings = journal, settings
        self.credentials, self.capacity, self.transport = credentials, capacity, transport
        self.policy = ModelTargetPolicy(journal.database, settings)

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
            frozen, sources = await self.journal.sources(lease)
            lookup = await self.journal.load_models()
            binding = lookup(f"{frozen.provider_id}/{frozen.model_name}")
            if (
                freeze_model(binding, frozen.config_revision, frozen.source).binding_digest
                != frozen.binding_digest
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The accepted coordinator route changed.",
                    403,
                    details={"reason": "coordinator_binding_changed"},
                )
            result.model_ref = frozen.model_ref
            materials = tuple(material(identity.objective_id, source) for source in sources)
            route = CoordinationRoute(frozen.provider_id, frozen.routes[frozen.provider_id])
            context = prepare_coordination_context(identity, route, "coordinate", materials)
            checked_bindings = {(frozen.provider_id, binding.profile.name): binding}

            async def authorize(actual: ModelBinding) -> None:
                await self.policy.authorize_coordinator(actual)
                actual_route = CoordinationRoute(
                    actual.provider_resource_id or "", activation_digest(actual.provider, None)
                )
                if actual_route != route:
                    prepare_coordination_context(identity, actual_route, "coordinate", materials)
                await self.journal.require_current(lease)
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
            configuration = RunConfiguration(
                model_ref=binding.model_ref,
                model_binding=binding,
                execution_mode="trusted_local",
                workspace_id=None,
                context_epoch=identity.context_epoch,
                limits=self.settings.limits.model_dump(mode="json"),
            )
            prompt = (
                "Propose the outcomes needed to meet the objective. Refer to a workspace only "
                "when named by the user. Account for later corrections and express proposals in "
                "the user's language. Describe future work and its intended deliverables. "
                "Declare every prerequisite between proposals using zero-based indexes. "
                "Name the result the consumer needs from its producer. Use an empty dependencies "
                "array for independent work. Include shared integration outcomes when requested. "
                "In source_assignments quote each independent original outcome verbatim, "
                "with its one-based input revision and zero-based proposal indices. Include all "
                "participants in a shared result and identify its acceptance owner. Use null for "
                "an unassigned owner. Quote only user text. For repeated text specify its "
                "one-based occurrence.\n"
                "User messages:\n"
                + canonical_json(
                    [
                        {"input_revision": source.revision, "text": text}
                        for source, text in zip(sources, context.fragments, strict=True)
                    ]
                )
            )
            plan, result.usage = await native.generate(HyperPlanningOutput, configuration, prompt)
            validate_plan(plan)
            validate_source_assignments(plan, {source.revision: source.text for source in sources})
            for checked in checked_bindings.values():
                await self.policy.authorize_coordinator(checked)
            await self.journal.require_current(lease)
            result.plan = plan
            result.source_refs = [source.input_id for source in sources]
        except (ValidationError, OutputParserException):
            result.reason = "invalid_planning_response"
        except ServiceError as error:
            result.reason = str(error.details.get("reason") or error.code.value)
        except Exception as error:
            diagnostic = provider_failure_diagnostic(error)
            result.reason = diagnostic.code if diagnostic else "coordination_model_failed"
        return result
