"""Retain item-level observations only while their exact declared inputs are unchanged."""

from typing import Any

from pydantic import ValidationError

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport
from zeekagent.modules.agent.internal.runtime.snapshot_scopes import closed_manifest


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
