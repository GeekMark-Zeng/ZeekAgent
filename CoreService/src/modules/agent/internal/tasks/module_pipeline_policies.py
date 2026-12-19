"""Pure contract, summary, and convergence policies for module coordination."""

from collections.abc import Mapping, Sequence
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord, ModulePipelineState
from zeekagent.domain.serialization import canonical_json, content_digest


def _conflict(message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409)


def validate_plan_update(old: ModulePipelinePlan, new: ModulePipelinePlan) -> None:
    """Permit additive coverage without silently rewriting accepted obligations."""
    modules = {module.id: module for module in new.modules}
    for old_module in old.modules:
        new_module = modules.get(old_module.id)
        if (
            new_module is None
            or old_module.owner_key != new_module.owner_key
            or set(old_module.files) != set(new_module.files)
        ):
            raise _conflict("Architecture updates must preserve existing module file ownership.")
        if not set(old_module.acceptance_criteria) <= set(new_module.acceptance_criteria):
            raise _conflict("Existing module acceptance criteria cannot be removed or weakened.")
    if any(new.requirements.get(key) != value for key, value in old.requirements.items()):
        raise _conflict("Architecture updates must preserve committed acceptance requirements.")
    if not set(old.non_goals) <= set(new.non_goals):
        raise _conflict("Architecture updates cannot silently remove existing scope exclusions.")
    scopes = {scope.id: scope for scope in new.scopes}
    for old_scope in old.scopes:
        if not old_scope.check.required or not old_scope.check.enabled:
            continue
        new_scope = scopes.get(old_scope.id)
        if new_scope is None or not new_scope.check.required or not new_scope.check.enabled:
            raise _conflict("An enabled required verification scope cannot be removed or waived.")
        if old_scope.level != new_scope.level:
            raise _conflict("Required verification scopes must retain their coverage level.")
        for field in ("module_ids", "requirement_ids", "relationship_ids", "input_paths"):
            if not set(getattr(old_scope, field)) <= set(getattr(new_scope, field)):
                raise _conflict("Required verification scope coverage cannot be narrowed.")
        original, revised = old_scope.check, new_scope.check
        if any(
            getattr(original, field) != getattr(revised, field)
            for field in ("name", "executor", "template_ref", "command", "stage", "instructions")
        ):
            raise _conflict(
                "Preserve the original required check; add a separate check for new behavior."
            )
        if original.requires_process and not revised.requires_process:
            raise _conflict("Required process evidence cannot be downgraded to a source review.")
        if not set(original.paths) <= set(revised.paths):
            raise _conflict("Required check selectors cannot be narrowed.")
    relationships = {relationship.id: relationship for relationship in new.relationships}
    required_relationships = {
        identifier
        for scope in old.scopes
        if scope.check.required and scope.check.enabled
        for identifier in scope.relationship_ids
    }
    for old_relationship in old.relationships:
        if old_relationship.id not in required_relationships:
            continue
        new_relationship = relationships.get(old_relationship.id)
        if new_relationship is None or any(
            getattr(old_relationship, field) != getattr(new_relationship, field)
            for field in ("source", "target", "kind")
        ):
            raise _conflict(
                "Required interaction coverage cannot be redirected to another relation."
            )


def _text(value: str, maximum: int) -> str:
    return value if len(value) <= maximum else value[: maximum - 3] + "..."


def _bounded_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    remaining = 24_000
    retained: list[dict[str, Any]] = []
    for row in rows:
        size = len(canonical_json(row).encode("utf-8")) + 1
        if size <= remaining:
            retained.append(row)
            remaining -= size
    return retained, len(rows) - len(retained)


def bounded_pipeline_summary(state: ModulePipelineState) -> dict[str, Any]:
    """Keep polling payloads below 50 KB; full evidence remains on the original task."""
    modules: list[dict[str, Any]] = []
    for module in state.plan.modules:
        delivery = state.deliveries.get(module.id)
        modules.append(
            {
                "id": module.id,
                "owner_key": module.owner_key,
                "task_id": state.owners.get(module.owner_key),
                "depends_on": module.depends_on[:8],
                "dependencies_omitted": max(0, len(module.depends_on) - 8),
                "delivery": {
                    "module_id": delivery.module_id,
                    "version": delivery.version,
                    "status": delivery.status,
                    "summary": _text(delivery.summary, 256),
                }
                if delivery
                else None,
            }
        )
    checks: list[dict[str, Any]] = []
    for scope in state.plan.scopes:
        if not scope.check.enabled:
            continue
        record = state.checks.get(scope.id)
        report = record.report if record else None
        checks.append(
            {
                "id": scope.id,
                "level": scope.level,
                "modules": scope.module_ids[:8],
                "modules_omitted": max(0, len(scope.module_ids) - 8),
                "required": scope.check.required,
                "status": record.status if record else "waiting_inputs",
                "task_id": record.task_id if record else None,
                "report": {
                    "status": report.status,
                    "summary": _text(report.summary, 512),
                    "findings": [_text(finding, 256) for finding in report.findings[:3]],
                    "findings_omitted": max(0, len(report.findings) - 3),
                }
                if report
                else None,
            }
        )
    order = {"failed": 0, "blocked": 1, "queued": 2, "stale": 3, "waiting_inputs": 4, "passed": 5}
    checks.sort(key=lambda row: order.get(row["status"], 6))
    module_rows, modules_omitted = _bounded_rows(modules)
    check_rows, checks_omitted = _bounded_rows(checks)
    return {
        "revision": state.revision,
        "pending_coverage": state.plan.pending_coverage(),
        "modules": module_rows,
        "modules_omitted": modules_omitted,
        "checks": check_rows,
        "checks_omitted": checks_omitted,
        "repairs_used": len(state.repair_batches),
        "repair_limit": state.repair_limit,
    }


def repair_issue_fingerprint(
    failed: Mapping[str, ModuleCheckRecord], selected_modules: Sequence[str]
) -> str:
    """Match stable findings, never incidental delivery, worker, or snapshot identities."""
    issues = {}
    for scope_id, record in failed.items():
        report = record.report
        descriptions = (report.findings or [report.summary]) if report else []
        if report is not None and report.acceptance_items:
            descriptions = [
                item.criterion_id or " ".join(item.requirement.casefold().split())
                for item in report.acceptance_items
                if item.status != "passed"
            ]
        issues[scope_id] = sorted({" ".join(value.split()) for value in descriptions})
    payload: dict[str, Any] = {"modules": sorted(set(selected_modules)), "issues": issues}
    return content_digest(payload)


def no_progress(state: ModulePipelineState, fingerprint: str) -> bool:
    """Stop before a third repair when the last two batches left the same defect set."""
    return (
        bool(fingerprint)
        and len(state.repair_batches) >= 2
        and all(batch.issue_fingerprint == fingerprint for batch in state.repair_batches[-2:])
    )
