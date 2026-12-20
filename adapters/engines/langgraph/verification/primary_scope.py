"""Evaluate the same snapshot and review requirements before and after main collection."""

from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolMessage

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.adapters.engines.langgraph.verification.primary_provenance import primary_start
from zeekagent.adapters.engines.langgraph.verification.primary_review_history import (
    has_reviewed_outcome,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
    RECEIPT_CATALOG_LIMIT,
)
from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.verification.snapshot_scopes import closed_manifest
from zeekagent.verification.verification_routes import (
    independent_reasons,
    independent_risks,
    requires_execution,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )
    from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
        VerificationState,
    )


def latest_reviewed_snapshot(reports: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (entry["snapshot"] for entry in reversed(reports.values()) if has_reviewed_outcome(entry)),
        None,
    )


def changed_observations(
    parent: "FileToolMiddleware",
    messages: list[Any],
    paths: set[str],
    current: EvidenceIndex,
) -> dict[str, Any]:
    """Compare names to guide a permitted repair, never credit a historical observation."""
    invocation = parent.observer.invocation_id
    scope = {
        "tool": "run_validation",
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "invocation_id": invocation,
    }
    previous = EvidenceIndex().with_results(
        (
            message
            for message in messages
            if isinstance(message, ToolMessage)
            and message.name == "run_validation"
            and message.additional_kwargs.get("zeek_tool_observation") == scope
        ),
        invocation,
    )

    def names(index: EvidenceIndex) -> dict[str, set[str]]:
        by_path: dict[str, set[str]] = {}
        for ref in index.references.values():
            if (path := ref.get("test_path")) in paths and ref.get("test_name"):
                by_path.setdefault(path, set()).add(ref["test_name"])
        return by_path

    active = names(current)
    changes: dict[str, Any] = {}
    for path, old in names(previous).items():
        now = active.get(path, set())
        if missing := old - now:
            changes[path] = {"previous_only": sorted(missing), "current": sorted(now)}
    # This optional hint must not become a partial or unbounded test catalog.
    return changes if len(canonical_json(changes)) <= 4096 else {}


def missing_execution_inputs(
    changed: list[str], after: FileManifest, candidates: dict[str, dict[str, Any]]
) -> list[str]:
    """Measure the union of inputs seen by eligible commands, never assertion sufficiency."""
    executed: set[str] = set()
    for candidate in candidates.values():
        if candidate.get("execution_scope") != "readonly_snapshot":
            continue
        paths = candidate.get("input_paths")
        manifest = closed_manifest(after, paths) if isinstance(paths, list) else after
        if manifest is not None:
            executed.update(item.path for item in manifest.files)
    return sorted(set(changed) - executed)


async def review_scope(
    parent: "FileToolMiddleware",
    intent: IntentDecision,
    snapshot: dict[str, Any],
    changed: list[str],
    manifests: tuple[FileManifest, FileManifest],
    *,
    reviewed_snapshot: dict[str, Any] | None,
    prior_reports: dict[str, Any] | None,
    submission: VerificationSubmission | None,
    service_collection: bool,
) -> tuple[list[str], bool]:
    """Admission repeats this preflight with the actual proposed report."""
    before, after = manifests
    reasons = independent_reasons(submission, intent, before, after, changed)
    directory_boundary = False
    reviewed_outcome = any(has_reviewed_outcome(entry) for entry in (prior_reports or {}).values())
    if reviewed_snapshot is not None and prior_reports and reviewed_outcome:
        # An independent review has already inspected the new unit. Only non-sensitive
        # incremental fixes may now be closed by the main agent with current receipts.
        reasons = [reason for reason in reasons if reason != "new_acceptance_unit"]
        # Ordinary data repairs can close after the required independent assessment.
        # Security boundaries and explicitly requested independent review remain mandatory;
        # the current behavior obligations and every prior requirement are still checked below.
        delta, reviewed, current = await PipelineSnapshots(parent).difference(
            reviewed_snapshot, snapshot
        )
        from zeekagent.verification.verification_routes import (
            directory_restriction_only,
            required_independent_reasons,
        )

        remaining_risks = independent_risks(
            [*intent.verification_risks, *(submission.risks if submission else [])]
        )
        if (
            remaining_risks == ["isolation"]
            and not intent.independent_verification
            and service_collection
            and "isolation" in intent.verification_risks
            and reviewed_snapshot.get("capture_config_digest")
            and reviewed_snapshot["capture_config_digest"] == snapshot.get("capture_config_digest")
            and parent.configuration.harness
            and parent.configuration.harness.enables("automatic_evidence_binding")
        ):
            from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
                current_scope,
            )

            # Only the collector copies the classifier's risks into a new envelope.
            # Keep any risk raised by a separate explicit agent submission.
            directory_boundary = directory_restriction_only(
                await current_scope(parent),
                parent.run.id,
                [s.text for s in await assigned_sources(parent)],
                [o.requirement for o in intent.acceptance_outcomes],
                changed,
                delta,
                (
                    finding
                    for entry in prior_reports.values()
                    for finding in entry.get("report", {}).get("findings", [])
                ),
            )
        if not remaining_risks or directory_boundary:
            reasons = [reason for reason in reasons if reason != "sensitive_behavior"]
        incremental = required_independent_reasons(intent, reviewed, current, delta)
        from zeekagent.verification.verification_routes import sensitive_path

        sensitive = [path for path in changed if sensitive_path(path)]
        retained = all(
            any(
                entry["snapshot"]["capture_config_digest"] == snapshot["capture_config_digest"]
                and item["status"] == "passed"
                and path in item["dependency_paths"]
                for entry in prior_reports.values()
                for item in entry.get("report", {}).get("acceptance_items", [])
            )
            and not any(
                item["status"] != "passed" and path in item["dependency_paths"]
                for entry in prior_reports.values()
                for item in entry.get("report", {}).get("acceptance_items", [])
            )
            for path in sensitive
        )
        if "sensitive_inputs_changed" not in incremental and retained:
            reasons = [reason for reason in reasons if reason != "sensitive_inputs_changed"]
    return reasons, directory_boundary


MANDATORY_REVIEW_REASONS = frozenset({"sensitive_behavior", "required_independent_review"})


async def incomplete_report_reasons(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    snapshot: dict[str, Any],
    changed: list[str],
    manifests: tuple[FileManifest, FileManifest],
) -> list[str]:
    """An incomplete report cannot supersede an outstanding independent review."""
    raw = state["intent"]
    if "task_constraint" in raw:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks import (
            task_constraint_intent,
        )

        intent: IntentDecision = task_constraint_intent.ScopedIntentDecision.model_validate(raw)
    else:
        intent = IntentDecision.model_validate(raw)
    if not intent.independent_verification and not intent.verification_risks:
        return ["main_report_incomplete"]
    reasons, _ = await review_scope(
        parent,
        intent,
        snapshot,
        changed,
        manifests,
        reviewed_snapshot=latest_reviewed_snapshot(state["reports"]),
        prior_reports=state["reports"],
        submission=None,
        service_collection=True,
    )
    return ["main_report_incomplete", *(r for r in reasons if r in MANDATORY_REVIEW_REASONS)]


def _supports_plan(parent: "FileToolMiddleware", changed: list[str]) -> bool:
    policy = parent.configuration.harness
    return bool(
        policy
        and policy.compact_sim
        and policy.enables("automatic_evidence_binding")
        and parent.configuration.task_scope_required
        and parent.configuration.execution_mode == "trusted_local"
        and requires_execution(changed)
    )


async def repair_review_plan(
    parent: "FileToolMiddleware", state: "VerificationState"
) -> dict[str, Any]:
    """Rebuild the service decision for this handoff. Never inherit a previous permission."""
    changed = state["changed_paths"]
    if not _supports_plan(parent, changed):
        return {}
    snapshots = PipelineSnapshots(parent)
    delta, before, after = await snapshots.difference(state["baseline"], state["snapshot"])
    owned = await snapshots.task_changes(delta)
    if set(owned) != set(changed):
        return {}
    return await _review_plan(parent, state, state["snapshot"], owned, (before, after))


async def _review_plan(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    snapshot: dict[str, Any],
    changed: list[str],
    manifests: tuple[FileManifest, FileManifest],
) -> dict[str, Any]:
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_verification_policy import (
        task_policy,
    )

    reviewed = latest_reviewed_snapshot(state["reports"])
    if not reviewed or reviewed.get("capture_config_digest") != snapshot["capture_config_digest"]:
        return {}
    live = await task_policy(parent)
    if live.get("strategy") != "standard" or live.get("admissions_used", 0) < 2:
        return {}
    reasons, _ = await review_scope(
        parent,
        IntentDecision.model_validate(state["intent"]),
        snapshot,
        changed,
        manifests,
        reviewed_snapshot=reviewed,
        prior_reports=state["reports"],
        submission=None,
        service_collection=True,
    )
    return {
        "snapshot_digest": snapshot["digest"],
        "reviewed_digest": reviewed["digest"],
        "fresh_independent_review_required": bool(reasons),
        "independent_admissions_used": live["admissions_used"],
        "report_owner": "main",
        "additional_independent_reasons": reasons,
        "delivery_authority": "service",
    }


async def collection_scope(
    parent: "FileToolMiddleware",
    state: "VerificationState",
    snapshot: dict[str, Any],
    changed: list[str],
    manifests: tuple[FileManifest, FileManifest],
    candidates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Expose service-owned facts without granting review, execution or delivery authority."""
    if not _supports_plan(parent, changed):
        return {}
    facts = await _review_plan(parent, state, snapshot, changed, manifests)
    if not facts:
        return {}
    if start := await primary_start(parent, state, manifests[0], manifests[1], snapshot, changed):
        facts["task_start"] = start
    # A truncated catalog cannot disprove coverage. Admission rechecks all cited IDs.
    if facts["fresh_independent_review_required"] or len(candidates) >= RECEIPT_CATALOG_LIMIT:
        return facts
    if not any(tool.name in {"run_validation", "run_browser"} for tool in parent.tools):
        return facts
    missing = missing_execution_inputs(changed, manifests[1], candidates)
    if missing:
        facts.update(
            missing_inputs=missing,
            current_process_ids=[
                key
                for key, candidate in candidates.items()
                if candidate.get("execution_scope") == "readonly_snapshot"
            ],
        )
    return facts
