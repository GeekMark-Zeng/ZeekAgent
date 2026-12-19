"""Retain item-level observations only while their exact declared inputs are unchanged."""

from typing import Any

from pydantic import ValidationError

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import AcceptanceEvidence, VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.delivery.snapshot_scopes import closed_manifest


def collected_report(value: dict[str, Any]) -> VerificationReport:
    """Keep broad collector evidence conservative, including already saved checkpoints."""
    if value.get("dependency_paths") == [] and value.get("acceptance_items"):
        # The collector clears the report scope after unbounded observations. Its items
        # must lose narrow reuse eligibility as well, without losing findings or receipts.
        # Validate item paths before clearing them; malformed source reports stay invalid.
        value = {
            **value,
            "acceptance_items": [
                AcceptanceEvidence.model_validate(item).model_copy(update={"dependency_paths": []})
                for item in value["acceptance_items"]
            ],
        }
    return VerificationReport.model_validate(value)


def collect_dependencies(
    report: VerificationReport, paths: list[str] | None, directories: set[str], *, observed: bool
) -> VerificationReport:
    """Bind service-observed input scopes to the report and every affected item."""
    original = report.model_dump(mode="json")
    if paths is None or not observed:
        return collected_report({**original, "dependency_paths": []})
    try:
        return collected_report(
            {
                **original,
                "dependency_paths": sorted(set(report.dependency_paths) | set(paths)),
                "acceptance_items": [
                    {
                        **item.model_dump(mode="json"),
                        "dependency_paths": sorted(set(item.dependency_paths) | directories),
                    }
                    for item in report.acceptance_items
                ],
            }
        )
    except ValidationError:
        # The source report is already validated. An unrepresentable collector scope
        # loses narrow reuse eligibility, never findings, verdicts or receipt evidence.
        return collected_report({**original, "dependency_paths": []})


def unchanged_acceptance_items(
    report: dict[str, Any] | None,
    before: FileManifest,
    after: FileManifest,
    *,
    compatible: bool,
) -> list[dict[str, Any]]:
    if report is None or not compatible:
        return []
    try:
        parsed = VerificationReport.model_validate(report)
    except ValueError:
        return []
    result = []
    for item in parsed.acceptance_items:
        if item.status != "passed" or not item.dependency_paths:
            continue
        old = closed_manifest(before, item.dependency_paths)
        new = closed_manifest(after, item.dependency_paths)
        if old is not None and new is not None and old.canonical_bytes() == new.canonical_bytes():
            result.append(item.model_dump(mode="json"))
    return result


def omitted_goal_outcomes(
    report: VerificationReport,
    check: VerificationCheck,
    previous: dict[str, Any] | None,
    snapshot: dict[str, Any],
    *,
    configuration_digest: str,
    acceptance_revision: int,
) -> list[str]:
    """Find omitted worker outcomes before the gate inserts blocked placeholders."""
    if (
        not previous
        or not check.outcome_requirements
        or check.executor != "worker"
        or previous.get("policy_strategy") != "goal"
        or previous.get("verification_executor") == "main"
        or not previous.get("invocation_id")
        or previous.get("configuration_digest") != configuration_digest
        or previous.get("acceptance_revision", 0) != acceptance_revision
        or previous.get("check_digest") != content_digest(check.model_dump(mode="json"))
        or any(
            not snapshot.get(key) or previous["snapshot"].get(key) != snapshot[key]
            for key in ("digest", "capture_config_digest")
        )
    ):
        return []
    frozen = {item.id: item for item in check.outcome_requirements}
    submitted_ids = {item.criterion_id for item in report.acceptance_items}
    submitted_texts = {item.requirement for item in report.acceptance_items}
    prior = collected_report(previous["report"])
    return [
        item.criterion_id
        for item in prior.acceptance_items
        if item.criterion_id is not None
        and item.criterion_id in frozen
        and item.criterion_id not in submitted_ids
        and item.requirement not in submitted_texts
        and item.requirement == frozen[item.criterion_id].requirement
        and item.status in {"passed", "failed"}
        and item.dependency_paths
        and (item.process_ids or frozen[item.criterion_id].kind == "documentation")
    ]
