"""Prepare authorized model input without manufacturing a workspace Run."""

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import (
    CoordinationContext,
    CoordinationJobIdentity,
    CoordinationManifestEntry,
    CoordinationMaterial,
    CoordinationPurpose,
    CoordinationRoute,
)


def prepare_coordination_context(
    identity: CoordinationJobIdentity,
    route: CoordinationRoute,
    purpose: CoordinationPurpose,
    materials: tuple[CoordinationMaterial, ...],
    *,
    dependencies: tuple[CoordinationRoute, ...] = (),
) -> CoordinationContext:
    fragments: list[str] = []
    manifest: list[CoordinationManifestEntry] = []
    destinations = (route, *dependencies)
    for material in materials:
        if not material.sources or any(
            source.objective_id != identity.objective_id
            or not source.resource_id
            or source.version < 1
            for source in material.sources
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Unverified source for this coordination goal.", 403
            )
        permitted = all(
            source.policy.permits(destination, purpose)
            for source in material.sources
            for destination in destinations
        )
        if material.required and not permitted:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The selected model route cannot process a required coordination source.",
                403,
                details={"reason": "required_source_route_denied"},
            )
        if permitted:
            fragments.append(material.text)
        manifest.append(
            CoordinationManifestEntry(
                content_digest(material.text),
                tuple(s.reference for s in material.sources),
                permitted,
            )
        )
    return CoordinationContext(identity, route, purpose, tuple(fragments), tuple(manifest))
