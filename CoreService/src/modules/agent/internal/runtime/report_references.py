"""Complete dependency paths from unchanged, individually validated acceptance items."""

from typing import Any

from pydantic import ValidationError

from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport


def contradictory_pass(candidate: Any) -> bool:
    """An unmet, validated requirement cannot support an aggregate passing verdict."""
    if not isinstance(candidate, dict) or candidate.get("status") != "passed":
        return False
    if not isinstance(candidate.get("acceptance_items"), list):
        return False
    try:
        items = [AcceptanceEvidence.model_validate(item) for item in candidate["acceptance_items"]]
    except ValidationError:
        return False
    return any(item.status != "passed" for item in items)


def complete_verification_references(candidate: Any) -> Any:
    if not isinstance(candidate, dict) or not isinstance(candidate.get("acceptance_items"), list):
        return candidate
    for field in ("dependency_paths", "affected_paths", "process_ids"):
        if not isinstance(values := candidate.get(field), list) or not all(
            isinstance(value, str) for value in values
        ):
            return candidate
    try:
        items = [AcceptanceEvidence.model_validate(item) for item in candidate["acceptance_items"]]
    except ValidationError:
        return candidate
    paths = list(candidate["dependency_paths"])
    known_paths = set(paths) | set(candidate["affected_paths"])
    for item in items:
        for path in item.dependency_paths:
            if path not in known_paths:
                paths.append(path)
                known_paths.add(path)
    if paths == candidate["dependency_paths"]:
        return candidate
    completed = {**candidate, "dependency_paths": paths}
    try:
        # Only a fully valid report can use this mechanical completion. Status,
        # findings, summary, process IDs, items and raw history stay unchanged.
        VerificationReport.model_validate(completed)
    except ValidationError:
        return candidate
    return completed
