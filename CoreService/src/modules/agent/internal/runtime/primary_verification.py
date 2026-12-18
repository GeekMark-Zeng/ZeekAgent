"""Validate primary-agent evidence with the same immutable receipt and scope rules."""

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.modules.agent.internal.runtime.cli_transaction_evidence import assigned_cli_entry
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.runtime.primary_requirements import (
    missing_primary_requirements,
)
from zeekagent.modules.agent.internal.runtime.primary_review_history import has_reviewed_outcome
from zeekagent.modules.agent.internal.runtime.receipt_inputs import (
    closed_manifest,
    process_input_digests,
)
from zeekagent.modules.agent.internal.runtime.steering_tasks import acceptance_revision
from zeekagent.modules.agent.internal.runtime.tool_observations import observed_calls
from zeekagent.modules.agent.internal.runtime.verification_context import active_repair_checks
from zeekagent.modules.agent.internal.runtime.verification_evidence import (
    observed_dependencies,
    validate_receipts,
)
from zeekagent.modules.agent.internal.runtime.verification_inspections import verify_inspections
from zeekagent.modules.agent.internal.runtime.verification_reuse import reusable_processes
from zeekagent.modules.agent.internal.runtime.verification_routes import (
    independent_reasons,
    independent_risks,
    requires_execution,
    requires_rendered_evidence,
)
from zeekagent.modules.agent.internal.runtime.verification_sources import (
    assigned_sources,
    require_source_evidence,
)

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


@dataclass
class PrimaryEvidenceDecision:
    evidence: dict[str, Any] | None = None
    reasons: list[str] = field(default_factory=list)
    rejected_report: VerificationReport | None = None


def latest_submission(state: dict[str, Any]) -> dict[str, Any] | None:
    for message in reversed(state.get("messages", [])):
        if not isinstance(message, ToolMessage):
            continue
        observation = message.additional_kwargs.get("zeek_tool_observation")
        if (
            message.name == "submit_verification"
            and message.status == "success"
            and isinstance(observation, dict)
            and observation.get("tool") == "submit_verification"
        ):
            envelope = message.additional_kwargs.get("zeek_verification_submission")
            return envelope if isinstance(envelope, dict) else None
    return None


def observation_risks(
    messages: list[Any],
    owner: dict[str, Any],
    mcp_names: set[str],
    *,
    resolved_process_ids: frozenset[str] = frozenset(),
) -> list[str]:
    failures: dict[str, bool] = {}
    reasons = []
    for name, arguments, message in observed_calls(messages, owner):
        if message.status == "success" and (
            name in mcp_names
            or name in {"git_push", "git_pull", "remember_memory", "run_workflow"}
            or name == "run_shell"
            and (arguments.get("write_paths") != [] or arguments.get("network_targets"))
        ):
            reasons.append("nonlocal_execution_effects")
        if name not in {"run_validation", "run_browser"}:
            continue
        try:
            result = json.loads(message.text)
        except ValueError:
            continue
        if not isinstance(result, dict) or not result.get("process_id"):
            continue
        if result["process_id"] in resolved_process_ids:
            continue
        key = content_digest(
            {key: value for key, value in arguments.items() if key != "input_paths"}
        )
        failures[key] = (
            result.get("exit_code") != 0 or result.get("termination_reason") != "completed"
        )
    if any(failures.values()):
        reasons.append("unresolved_validation_failure")
    return list(dict.fromkeys(reasons))


def has_rendered_evidence(candidates: dict[str, dict[str, Any]]) -> bool:
    return any(
        isinstance(item.get("browser"), dict)
        and not item["browser"].get("error")
        and item["browser"].get("assertions", 0) > 0
        and any(
            str(artifact.get("media_type", "")).startswith("image/")
            for step in item["browser"].get("steps", [])
            for artifact in step.get("artifacts", [])
        )
        for item in candidates.values()
    )


async def precheck_primary_receipts(
    parent: "FileToolMiddleware", submission: VerificationSubmission, snapshot: dict[str, Any]
) -> None:
    """Return actionable receipt gaps without granting authority or replacing the final gate."""
    report = submission.report
    assert report is not None
    sources = await assigned_sources(parent)
    limit = parent.run.execution_limit
    inspection_only = (
        limit is not None
        and limit.permission_level == "workspace_readonly"
        and bool(sources)
        and all(item.evidence_kind == "inspection" for item in report.acceptance_items)
    )
    # A finding can name an affected source file even when this readonly run made no edits.
    # Final admissibility still uses the actual snapshot diff and the original requirements.
    changed_paths = [] if inspection_only else report.affected_paths
    candidates = (
        await reusable_processes(parent, snapshot, identifiers=frozenset(report.process_ids))
        if report.process_ids
        else {}
    )
    reason = None
    if any(
        identifier not in candidates
        or candidates[identifier].get("execution_scope") != "readonly_snapshot"
        for identifier in report.process_ids
    ):
        reason = "The cited receipts are not available for the current owned read-only inputs."
    else:
        checked, _ = await validate_receipts(
            parent.journal.database,
            report,
            VerificationCheck(
                name="acceptance",
                stage="review",
                instructions="Check the proposed current process evidence.",
                requires_process=requires_execution(changed_paths),
                coverage_requirements=list(
                    {
                        requirement.id: requirement
                        for definition in active_repair_checks()
                        for requirement in VerificationCheck.model_validate(
                            definition
                        ).coverage_requirements
                        if definition.get("required", True) and definition.get("enabled", True)
                    }.values()
                ),
            ),
            run_id=parent.run.id,
            generation=parent.run.generation,
            invocation_id=parent.observer.invocation_id,
            reusable_process_ids=frozenset(candidates),
            expected_snapshot_digest=snapshot["digest"],
            expected_capture_config_digest=snapshot["capture_config_digest"],
            reusable_process_snapshots=await process_input_digests(
                parent, snapshot, report.process_ids
            ),
            snapshot_store=parent.mutations.writes.store if parent.mutations else None,
        )
        checked, inspections = await verify_inspections(
            parent, checked, parent.observer.invocation_id, snapshot
        )
        checked = require_source_evidence(checked, sources, inspections)
        if checked.status != "passed":
            reason = checked.summary
        elif requires_rendered_evidence(submission, changed_paths) and not has_rendered_evidence(
            candidates
        ):
            reason = "Rendered evidence needs a successful browser assertion and screenshot."
    if reason:
        if submission.change_scope == "documentation" and not requires_execution(changed_paths):
            guidance = (
                "Documentation-only changes do not require process receipts. Review changed "
                "text against its sources; omit unrelated or unavailable receipts instead of "
                "rerunning completed behavior checks. "
            )
        elif requires_rendered_evidence(submission, changed_paths):
            guidance = (
                "For page conditions use browser_verify_expression returning boolean true "
                "and retain a screenshot. "
            )
        else:
            guidance = (
                "For changed behavior cite successful checks of the relevant current inputs. "
            )
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Primary evidence is incomplete: "
            + reason
            + " "
            + guidance
            + "Reuse valid unchanged receipts; correct only the missing evidence or hand off "
            "the actual blocker. No delivery authority was issued.",
            422,
            details={"reason": "primary_evidence_incomplete"},
        )


async def primary_evidence(
    parent: "FileToolMiddleware",
    state: dict[str, Any],
    snapshot: dict[str, Any],
    changed: list[str],
    manifests: tuple[FileManifest, FileManifest],
    *,
    reviewed_snapshot: dict[str, Any] | None = None,
    prior_reports: dict[str, Any] | None = None,
    submission_envelope: dict[str, Any] | None = None,
) -> PrimaryEvidenceDecision:
    envelope = submission_envelope if submission_envelope is not None else latest_submission(state)
    if envelope is None:
        return PrimaryEvidenceDecision(reasons=["no_main_submission"])
    expected = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "config_digest": parent.run.config_digest,
        "invocation_id": parent.observer.invocation_id,
        "acceptance_revision": await acceptance_revision(parent),
    }
    if any(envelope.get(key) != value for key, value in expected.items()):
        return PrimaryEvidenceDecision(reasons=["submission_scope_changed"])
    observed_risks = observation_risks(
        state.get("messages", []),
        {key: expected[key] for key in ("run_id", "generation", "invocation_id")},
        set(parent.mcp_bindings),
    )
    if "nonlocal_execution_effects" in observed_risks:
        return PrimaryEvidenceDecision(reasons=observed_risks)
    recorded = envelope.get("snapshot")
    if not isinstance(recorded, dict) or any(
        recorded.get(key) != snapshot.get(key)
        for key in ("digest", "capture_config_digest", "input_paths")
    ):
        return PrimaryEvidenceDecision(reasons=["submission_inputs_changed"])
    try:
        submission = VerificationSubmission.model_validate(envelope.get("submission"))
    except ValueError:
        return PrimaryEvidenceDecision(reasons=["invalid_main_submission"])
    before, after = manifests
    intent = IntentDecision.model_validate(state["intent"])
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
        _, reviewed, current = await PipelineSnapshots(parent).difference(
            reviewed_snapshot, snapshot
        )
        delta = await PipelineSnapshots(parent).changed(reviewed_snapshot, snapshot)
        from zeekagent.modules.agent.internal.runtime.verification_routes import (
            directory_restriction_only,
            required_independent_reasons,
        )

        remaining_risks = independent_risks([*intent.verification_risks, *submission.risks])
        if (
            remaining_risks == ["isolation"]
            and not intent.independent_verification
            and submission_envelope is not None
            and "isolation" in intent.verification_risks
            and reviewed_snapshot.get("capture_config_digest")
            and reviewed_snapshot["capture_config_digest"] == snapshot.get("capture_config_digest")
            and parent.configuration.harness
            and parent.configuration.harness.enables("automatic_evidence_binding")
        ):
            from zeekagent.modules.agent.internal.runtime.task_scope_guard import current_scope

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
        from zeekagent.modules.agent.internal.runtime.verification_routes import sensitive_path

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
    if reasons:
        return PrimaryEvidenceDecision(reasons=reasons)
    report = submission.report
    if report is None:
        return PrimaryEvidenceDecision(reasons=["missing_main_report"])
    if prior_reports:
        if missing_primary_requirements(report, prior_reports):
            return PrimaryEvidenceDecision(reasons=["prior_requirements_missing_from_main_closure"])
    current_paths = {item.path for item in after.files}
    declared = set(report.dependency_paths) | set(report.affected_paths)
    covered = set().union(*(set(item.dependency_paths) for item in report.acceptance_items))
    if not declared <= current_paths or not set(changed) <= covered:
        return PrimaryEvidenceDecision(reasons=["uncovered_changed_inputs"])
    check = VerificationCheck(
        name="acceptance",
        stage="review",
        requires_process=requires_execution(changed),
        instructions="Verify the required outcomes using actual scoped primary-agent evidence.",
    )
    from zeekagent.modules.agent.internal.runtime.behavior_coverage import (
        coverage_checks,
        coverage_input_paths,
    )

    check = VerificationCheck.model_validate(
        coverage_checks(
            [check.model_dump(mode="json")],
            state.get("intent", {}),
            coverage_input_paths(changed, [item.path for item in after.files]),
            goal=False,
        )[0]
    )
    candidates = await reusable_processes(
        parent, snapshot, identifiers=frozenset(report.process_ids)
    )
    if report.process_ids and any(
        identifier not in candidates
        or candidates[identifier].get("execution_scope") != "readonly_snapshot"
        for identifier in report.process_ids
    ):
        return PrimaryEvidenceDecision(reasons=["missing_scoped_process_evidence"])
    sources = await assigned_sources(parent)
    report, receipts = await validate_receipts(
        parent.journal.database,
        report,
        check,
        run_id=parent.run.id,
        generation=parent.run.generation,
        invocation_id=parent.observer.invocation_id,
        reusable_process_ids=frozenset(candidates),
        expected_snapshot_digest=snapshot["digest"],
        expected_capture_config_digest=snapshot["capture_config_digest"],
        reusable_process_snapshots=await process_input_digests(
            parent, snapshot, report.process_ids
        ),
        snapshot_store=parent.mutations.writes.store if parent.mutations else None,
        command_entry=assigned_cli_entry(sources, changed),
    )
    report, inspections = await verify_inspections(
        parent,
        report,
        parent.observer.invocation_id,
        snapshot,
        manifest=after,
        intent=state["intent"],
    )
    report = require_source_evidence(report, sources, inspections)
    if report.status != "passed":
        return PrimaryEvidenceDecision(reasons=["main_receipts_invalid"], rejected_report=report)
    executed_paths: set[str] = set()
    for candidate in candidates.values():
        paths = candidate.get("input_paths")
        manifest = closed_manifest(after, paths) if isinstance(paths, list) else after
        if manifest is not None:
            executed_paths.update(item.path for item in manifest.files)
    if check.requires_process and not set(changed) <= executed_paths:
        return PrimaryEvidenceDecision(reasons=["unexecuted_changed_inputs"])
    if requires_rendered_evidence(submission, changed) and not has_rendered_evidence(candidates):
        return PrimaryEvidenceDecision(reasons=["missing_rendered_evidence"])
    observed, _ = await observed_dependencies(
        parent.journal.database, parent.run.session_id, parent.observer.invocation_id
    )
    if not observed and not receipts:
        return PrimaryEvidenceDecision(reasons=["missing_direct_evidence"])
    if check.requires_process and any(
        not item.process_ids and item.evidence_kind != "inspection"
        for item in report.acceptance_items
    ):
        return PrimaryEvidenceDecision(reasons=["outcome_without_execution_evidence"])
    resolved = {}
    if observed_risks:
        from zeekagent.modules.agent.internal.runtime.primary_probe_resolution import (
            resolve_primary_probes,
        )

        resolved = await resolve_primary_probes(
            parent, state.get("messages", []), snapshot, declared
        )
        remaining = observation_risks(
            state.get("messages", []),
            {key: expected[key] for key in ("run_id", "generation", "invocation_id")},
            set(parent.mcp_bindings),
            resolved_process_ids=frozenset(resolved),
        )
        if remaining:
            return PrimaryEvidenceDecision(reasons=remaining)
    for receipt in receipts:
        if receipt["execution_origin"] == "verification":
            receipt["execution_origin"] = "implementation"
    return PrimaryEvidenceDecision(
        evidence={
            "name": check.name,
            "required": True,
            **({"inspections": inspections} if inspections else {}),
            **(
                {"source_citations_verified": True}
                if inspections and envelope.get("source_citations_verified")
                else {}
            ),
            **({"assigned_sources": {s.criterion_id: s.label for s in sources}} if sources else {}),
            "report": report.model_dump(mode="json"),
            "snapshot": snapshot,
            "configuration_digest": parent.run.config_digest,
            "invocation_id": parent.observer.invocation_id,
            "receipts": receipts,
            "verification_executor": "main",
            **({"reviewed_directory_scope": True} if directory_boundary else {}),
            **({"resolved_validation_probes": resolved} if resolved else {}),
        }
    )
