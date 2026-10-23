"""Retain item-level observations only while their exact declared inputs are unchanged."""

from typing import Any

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.verification import VerificationReport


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
    old, new = ({item.path: item for item in tree.files} for tree in (before, after))
    return [
        item.model_dump(mode="json")
        for item in parsed.acceptance_items
        if item.status == "passed"
        and item.dependency_paths
        and all(path in old and old[path] == new.get(path) for path in item.dependency_paths)
    ]
