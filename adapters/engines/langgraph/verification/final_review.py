"""Schedule a single read-only closing decision over the actual repaired snapshot."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.verification.primary_scope import (
    MANDATORY_REVIEW_REASONS,
)
from zeekagent.adapters.engines.langgraph.verification.verification_sources import assigned_sources
from zeekagent.adapters.storage.api.verification_policy import FinalReview, final_review_scope
from zeekagent.domain.verification import VerificationCheck
from zeekagent.domain.verification_policy import STANDARD_REVIEW_LIMIT
from zeekagent.verification.verification_routes import requires_execution

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
        PrimaryCollection,
    )
    from zeekagent.adapters.engines.langgraph.verification.verification_graph import (
        VerificationState,
    )
    from zeekagent.adapters.engines.langgraph.verification.verification_stage import (
        VerificationStage,
    )


async def finish_review(
    stage: "VerificationStage",
    previous: "VerificationState",
    result: dict[str, Any],
    changed: list[str],
    reasons: list[str],
    collected: "PrimaryCollection | None",
    *,
    missing_criteria: tuple[str, ...] = (),
) -> dict[str, Any]:
    snapshot = result["snapshot"]
    keys = ("digest", "capture_config_digest", "input_paths")
    mandatory = bool(MANDATORY_REVIEW_REASONS.intersection(reasons))
    if mandatory:
        result["pending_review"] = {
            "reasons": reasons,
            **{key: snapshot.get(key) for key in keys},
            "observations": collected.observations
            if collected
            and collected.envelope
            and all(collected.envelope.get("snapshot", {}).get(k) == snapshot.get(k) for k in keys)
            else [],
        }
    parent = stage.parent
    if (
        not stage.settings.automatic
        or stage.settings.checks
        or not parent.configuration.task_scope_required
        or not parent.configuration.development_id
        or not parent.configuration.workspace_id
        or parent.configuration.workflow_parent
        or parent.configuration.replay_preview_id
        or not requires_execution(changed)
        or len(previous["checks"]) != 1
        or not collected
        or collected.report.status == "failed"
        or any(item.status == "failed" for item in collected.report.acceptance_items)
    ):
        return result
    check = VerificationCheck.model_validate(previous["checks"][0])
    prior = previous["reports"].get(check.name, {})
    if (
        not check.enabled
        or not check.required
        or check.executor != "worker"
        or check.name != "acceptance"
        or not prior.get("invocation_id")
        or prior.get("verification_executor") == "main"
        or prior.get("configuration_digest") != parent.run.config_digest
        or prior.get("snapshot", {}).get("capture_config_digest")
        != snapshot["capture_config_digest"]
    ):
        return result
    missing = {
        item.criterion_id
        for item in collected.report.acceptance_items
        if item.criterion_id and item.status == "blocked"
    }
    if (
        "assigned_source_gap" in reasons
        and collected.envelope
        and all(collected.envelope.get("snapshot", {}).get(k) == snapshot.get(k) for k in keys)
    ):
        # A proposed pass can lack service-required bindings even when all 64 slots are used.
        missing.update(missing_criteria)
    unbound = bool(
        missing and any(source.criterion_id in missing for source in await assigned_sources(parent))
    )
    if not mandatory and not unbound:
        return result
    if not unbound and prior["snapshot"]["digest"] == snapshot["digest"]:
        return result
    policy = await stage.policy()
    if policy.get("strategy") != "standard" or policy.get("admissions_used") not in {
        STANDARD_REVIEW_LIMIT,
        STANDARD_REVIEW_LIMIT + 1,
    }:
        return result
    # Never use the self-check as the baseline for regression or incremental evidence.
    # Re-run the same service check against the last independent review.
    grant = FinalReview(
        parent.configuration.development_id,
        parent.run.id,
        parent.run.generation,
        policy["revision"],
        parent.configuration.workspace_id,
        snapshot["snapshot_id"],
        snapshot["digest"],
        check.name,
    )
    with final_review_scope(grant):
        review = await stage.check(
            check,
            {
                **previous,
                "messages": result["messages"],
                "snapshot": snapshot,
                "changed_paths": changed,
            },
            final_revision=policy["revision"],
        )
    if not review.get("invocation_id"):
        return result
    review["policy_strategy"] = "standard"
    stage.verification_route = {
        **stage.verification_route,
        "executor": "independent_final",
        "reasons": list(dict.fromkeys([*reasons, *(["assigned_source_gap"] if unbound else [])])),
        "reviewed_digest": prior["snapshot"]["digest"],
    }
    return {**result, "reports": {check.name: review}, "pending_review": {}}
