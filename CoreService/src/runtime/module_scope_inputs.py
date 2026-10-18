"""Resolve declared verification inputs from accepted module versions and frozen configuration."""

from dataclasses import dataclass
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePlan, ModuleVerificationScope
from zeekagent.domain.module_pipeline_state import ModuleDelivery, ModulePipelineState


def _blocked(message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409)


def _owners(state: ModulePipelineState, paths: list[str], members: set[str]) -> set[str]:
    selected: set[str] = set()
    for path in paths:
        matches = [
            module
            for module in state.plan.modules
            if any(value.casefold() == path.casefold() for value in module.files)
        ]
        if any(path not in module.files for module in matches):
            raise _blocked("A scope input aliases a differently spelled module file.")
        if not any(module.id in members for module in matches):
            selected.update(module.id for module in matches)
    return selected


def _direct_prerequisites(state: ModulePipelineState, module: ModulePlan) -> set[str]:
    inputs = [
        path
        for scope in state.plan.scopes
        if scope.check.enabled and scope.level == "module" and module.id in scope.module_ids
        for path in scope.input_paths
    ]
    return set(module.depends_on) | _owners(state, inputs, {module.id})


def prerequisite_ids(state: ModulePipelineState, module_ids: list[str]) -> set[str]:
    """Resolve true implementation/local-input prerequisites, never unrelated group members."""
    modules = {module.id: module for module in state.plan.modules}
    if set(module_ids) - modules.keys():
        raise _blocked("A verification input references an unknown module.")
    visited: set[str] = set()
    pending: set[str] = set()

    def visit(identifier: str) -> None:
        if identifier in pending:
            raise _blocked(
                "Module prerequisites and local input ownership form a dependency cycle."
            )
        if identifier in visited:
            return
        pending.add(identifier)
        for dependency in sorted(_direct_prerequisites(state, modules[identifier])):
            visit(dependency)
        pending.remove(identifier)
        visited.add(identifier)

    for identifier in module_ids:
        visit(identifier)
    return visited - set(module_ids)


def delivery_input_paths(state: ModulePipelineState, module_id: str) -> list[str]:
    """Freeze required local dependencies and participating scopes' declared configurations."""
    modules = {module.id: module for module in state.plan.modules}
    dependencies = prerequisite_ids(state, [module_id])
    selected = {module_id, *dependencies}
    paths = {path for key in selected for path in modules[key].files}
    owned_paths = {path.casefold() for module in modules.values() for path in module.files}
    paths.update(
        path
        for scope in state.plan.scopes
        if scope.check.enabled and module_id in scope.module_ids
        for path in scope.input_paths
        if path.casefold() not in owned_paths or path in paths
    )
    return sorted(paths)


@dataclass(frozen=True)
class ScopeInputs:
    module_versions: dict[str, int]
    input_paths: list[str]
    baseline_snapshot: dict[str, Any]
    sources: list[tuple[dict[str, Any], list[str]]]
    local_snapshot: dict[str, Any] | None = None


def _frozen_digest(delivery: ModuleDelivery, path: str) -> str | None:
    snapshot = delivery.snapshot
    declared, digests = snapshot.get("input_paths"), snapshot.get("file_digests")
    if not isinstance(declared, list) or path not in declared or not isinstance(digests, dict):
        raise _blocked("A delivery did not freeze the declared verification input: " + path)
    if path not in digests or (digests[path] is not None and not isinstance(digests[path], str)):
        raise _blocked("A delivery is missing its authoritative file or absence digest: " + path)
    value: str | None = digests[path]
    return value


def resolve_scope_inputs(state: ModulePipelineState, scope: ModuleVerificationScope) -> ScopeInputs:
    """Return a version-complete frozen input plan; never read a mutable workspace."""
    modules = {module.id: module for module in state.plan.modules}
    members = set(scope.module_ids)
    if scope.level == "overall":
        members = set(modules)
    roots = members | _owners(state, scope.input_paths, members)
    effective = roots | prerequisite_ids(state, sorted(roots))
    deliveries: dict[str, ModuleDelivery] = {}
    require_accepted_members = scope.level == "group" or (
        scope.level == "overall" and len(modules) > 1
    )
    for identifier in sorted(effective):
        delivery = state.deliveries.get(identifier)
        if delivery is None or delivery.status == "stale":
            raise _blocked("A required module input has no current delivery: " + identifier)
        if (
            identifier not in members or require_accepted_members
        ) and delivery.status != "accepted":
            raise _blocked("Accept the required module input before this check: " + identifier)
        deliveries[identifier] = delivery
    versions = {key: value.version for key, value in deliveries.items()}
    for identifier, delivery in deliveries.items():
        for prerequisite in prerequisite_ids(state, [identifier]):
            if (
                prerequisite not in versions
                or delivery.dependency_versions.get(prerequisite) != versions[prerequisite]
            ):
                raise _blocked(
                    "A delivered dependency version is no longer current: " + prerequisite
                )

    paths = sorted(
        set(scope.input_paths) | {path for key in effective for path in modules[key].files}
    )
    sources = [(deliveries[key].snapshot, modules[key].files) for key in sorted(deliveries)]
    owned: dict[str, str | None] = {}
    for identifier, delivery in deliveries.items():
        for path in modules[identifier].files:
            digest = _frozen_digest(delivery, path)
            if path in owned and owned[path] != digest:
                raise _blocked(
                    "Overlapping module deliveries disagree about a shared file: " + path
                )
            owned[path] = digest

    local = scope.level == "module"
    if local:
        if len(members) != 1:
            raise _blocked("A local check must have one original delivery.")
        original = deliveries[next(iter(members))]
        for path in paths:
            frozen = _frozen_digest(original, path)
            if path in owned and frozen != owned[path]:
                raise _blocked(
                    "The local delivery captured a different accepted input version: " + path
                )
        return ScopeInputs(versions, paths, original.snapshot, [], original.snapshot)

    readonly = [path for path in paths if path not in owned]
    for path in readonly:
        captured = [
            (_frozen_digest(deliveries[key], path), deliveries[key]) for key in sorted(members)
        ]
        if len({digest for digest, _ in captured}) != 1:
            raise _blocked("Member deliveries captured conflicting configuration versions: " + path)
        sources.append((captured[0][1].snapshot, [path]))
    return ScopeInputs(versions, paths, state.baseline_snapshot, sources)
