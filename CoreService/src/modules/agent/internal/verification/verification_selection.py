"""Expand frozen verification obligations when an implementation changes its design."""

from typing import Any

from zeekagent.domain.verification import VerificationCheck


def expanded_checks(
    backend: Any, current: list[dict[str, Any]], paths: list[str]
) -> list[dict[str, Any]]:
    """Keep prior obligations and add or strengthen checks from frozen settings."""
    select = getattr(backend, "checks_for", None)
    if not callable(select):
        return current
    checks = {item["name"]: VerificationCheck.model_validate(item) for item in current}
    for candidate in select(paths):
        previous = checks.get(candidate.name)
        if previous is not None:
            candidate = candidate.model_copy(
                update={
                    "required": previous.required or candidate.required,
                    "requires_process": previous.requires_process or candidate.requires_process,
                    "outcome_requirements": list(
                        {
                            item.id: item
                            for item in [
                                *candidate.outcome_requirements,
                                *previous.outcome_requirements,
                            ]
                        }.values()
                    ),
                    "coverage_requirements": list(
                        {
                            item.id: item
                            for item in [
                                *previous.coverage_requirements,
                                *candidate.coverage_requirements,
                            ]
                        }.values()
                    ),
                }
            )
        checks[candidate.name] = candidate
    return [check.model_dump(mode="json") for check in checks.values()]
