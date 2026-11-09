"""Complete aggregate references without changing the acceptance evidence or verdict."""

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
    # A missing item index can be derived from its explicit assertion references only
    # when every identifier is already in the report's declared aggregate. An explicit
    # item index, including an empty one, remains authoritative and is never expanded.
    declared = set(candidate["process_ids"])
    indexed = []
    for item in candidate["acceptance_items"]:
        scenario = item.get("scenario") if isinstance(item, dict) else None
        references = scenario.get("assertions") if isinstance(scenario, dict) else None
        observed = scenario.get("observed") if isinstance(scenario, dict) else None
        if (
            isinstance(item, dict)
            and "dependency_paths" not in item
            and candidate["dependency_paths"]
        ):
            # The report already declared these dependencies. Inheriting the entire
            # scope is conservative for invalidation; it adds no receipt or observation.
            item = {**item, "dependency_paths": list(candidate["dependency_paths"])}
        if (
            isinstance(item, dict)
            and "evidence" not in item
            and isinstance(observed, str)
            and observed.strip()
            and len(observed) <= 4096
        ):
            # Reuse the report's exact existing observation, never create a new factual claim.
            item = {**item, "evidence": observed}
        if (
            isinstance(item, dict)
            and "process_ids" not in item
            and isinstance(references, list)
            and references
            and all(
                isinstance(ref, dict)
                and isinstance(ref.get("process_id"), str)
                and ref["process_id"] in declared
                for ref in references
            )
        ):
            item = {
                **item,
                "process_ids": list(dict.fromkeys(ref["process_id"] for ref in references)),
            }
        indexed.append(item)
    if indexed != candidate["acceptance_items"]:
        candidate = {**candidate, "acceptance_items": indexed}
    try:
        items = [AcceptanceEvidence.model_validate(item) for item in candidate["acceptance_items"]]
    except ValidationError:
        return candidate
    paths = list(candidate["dependency_paths"])
    known_paths = set(paths) | set(candidate["affected_paths"])
    processes = list(candidate["process_ids"])
    known_processes = set(processes)
    for item in items:
        for path in item.dependency_paths:
            if path not in known_paths:
                paths.append(path)
                known_paths.add(path)
        for identifier in item.process_ids:
            if identifier not in known_processes:
                processes.append(identifier)
                known_processes.add(identifier)
    if paths == candidate["dependency_paths"] and processes == candidate["process_ids"]:
        return candidate
    completed = {**candidate, "dependency_paths": paths, "process_ids": processes}
    try:
        # This completes indexes of already declared claims, not proof of a receipt.
        # The execution gate still checks every ID, ownership, input and exit result.
        # A fully valid report must retain its status, findings, summary and items.
        VerificationReport.model_validate(completed)
    except ValidationError:
        return candidate
    return completed
