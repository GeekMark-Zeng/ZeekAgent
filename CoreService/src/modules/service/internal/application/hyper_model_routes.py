"""Replay a coordination decision from its sources on each accepted processing route."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_planning import HyperModelFallback
from zeekagent.domain.jobs import (
    HyperConversationJobResult,
    HyperCoordinationJobResult,
    HyperReviewJobResult,
)
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import Usage
from zeekagent.modules.capabilities.models.api.models import transient_model_error
from zeekagent.modules.capabilities.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.modules.context.api.coordination import prepare_coordination_context
from zeekagent.modules.contracts.api.coordination import (
    CoordinationContext,
    CoordinationJobIdentity,
    CoordinationMaterial,
    CoordinationRoute,
)
from zeekagent.modules.contracts.api.coordinator_models import (
    FrozenCoordinationModel,
    FrozenModelRoute,
    LoadUserModels,
    ModelLookup,
    freeze_route,
)
from zeekagent.modules.storage.api.usage import aggregate_usage


def _changed() -> ServiceError:
    return ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "The accepted coordinator route changed.",
        403,
        details={"reason": "coordinator_binding_changed"},
    )


class WithdrawnFallback(ServiceError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.PERMISSION_DENIED,
            "The accepted fallback model is no longer configured.",
            403,
            details={"reason": "coordinator_binding_changed"},
        )


def pinned_binding(lookup: ModelLookup, route: FrozenModelRoute) -> ModelBinding:
    binding = lookup(f"{route.provider_id}/{route.model_name}")
    if freeze_route(binding).binding_digest != route.binding_digest:
        raise _changed()
    return binding


@dataclass(frozen=True)
class CoordinationAttempt:
    accepted: FrozenCoordinationModel
    route: FrozenModelRoute
    load: LoadUserModels

    def resolve(self, lookup: ModelLookup) -> ModelBinding:
        primary = pinned_binding(lookup, self.accepted)
        if self.route is self.accepted:
            return primary
        if self.route.model_ref not in primary.provider.fallback_model_refs:
            raise WithdrawnFallback()
        try:
            current = lookup(self.route.model_ref)
        except ServiceError as error:
            if error.code not in (ErrorCode.RESOURCE_NOT_FOUND, ErrorCode.DEPENDENCY_UNAVAILABLE):
                raise
            raise WithdrawnFallback() from error
        if freeze_route(current).binding_digest != self.route.binding_digest:
            raise WithdrawnFallback()
        return current

    async def binding(self) -> ModelBinding:
        return self.resolve(await self.load())

    async def recheck_fallback(self) -> None:
        if self.route is not self.accepted:
            await self.binding()

    def context(
        self, identity: CoordinationJobIdentity, materials: tuple[CoordinationMaterial, ...]
    ) -> CoordinationContext:
        routes = self.route.routes
        primary = CoordinationRoute(self.route.provider_id, routes[self.route.provider_id])
        dependencies = tuple(
            CoordinationRoute(k, v) for k, v in routes.items() if k != primary.provider_id
        )
        return prepare_coordination_context(
            identity, primary, "coordinate", materials, dependencies=dependencies
        )


def decision_failure(error: Exception, invalid_response: str) -> str:
    if isinstance(error, (ValidationError, OutputParserException)):
        return invalid_response
    if isinstance(error, ServiceError):
        return str(error.details.get("reason") or error.code.value)
    diagnostic = provider_failure_diagnostic(error)
    return diagnostic.code if diagnostic else "coordination_model_failed"


def may_try_next_route(error: Exception) -> bool:
    return (
        transient_model_error(error)
        or isinstance(error, WithdrawnFallback)
        or (
            isinstance(error, ServiceError)
            and error.details.get("reason") == "required_source_route_denied"
        )
    )


async def run_decision[
    R: (HyperCoordinationJobResult, HyperReviewJobResult, HyperConversationJobResult)
](
    accepted: FrozenCoordinationModel,
    load: LoadUserModels,
    initial: R,
    perform: Callable[[CoordinationAttempt, ModelBinding, R], Awaitable[None]],
    invalid_response: str,
) -> R:
    reported: list[Usage] = []
    first_failure = None
    last_model: str | None = None
    result = initial
    for route in (accepted, *accepted.fallbacks):
        attempt = CoordinationAttempt(accepted, route, load)
        result = initial.model_copy(deep=True)
        result.model_ref = last_model
        try:
            binding = await attempt.binding()
            await perform(attempt, binding, result)
        except Exception as error:
            result.reason = decision_failure(error, invalid_response)
            retryable = may_try_next_route(error)
            first_failure = first_failure or result.reason
        else:
            retryable = False
            result.model_ref = route.model_ref
            if first_failure:
                result.fallback = HyperModelFallback(
                    from_model_ref=accepted.model_ref,
                    model_ref=route.model_ref,
                    provider_id=route.provider_id,
                    provider_name=route.provider_name,
                    endpoint_ref=route.routes[route.provider_id],
                    reason=first_failure,
                )
        if result.usage.source != "unavailable":
            reported.append(result.usage)
        last_model = result.model_ref
        if not retryable:
            break
    if reported:
        result.usage = aggregate_usage(reported) if len(reported) > 1 else reported[0]
    return result
