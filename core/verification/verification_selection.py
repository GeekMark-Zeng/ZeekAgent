"""Expand frozen verification obligations when an implementation changes its design."""

from typing import Any

from pathspec import GitIgnoreSpec

from zeekagent.domain.verification import VerificationCheck, VerificationSettings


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


def select_checks(
    settings: VerificationSettings,
    changed: list[str],
    *,
    requested: bool,
    source_inspection: bool = False,
) -> list[VerificationCheck]:
    checks = list(settings.checks)
    if settings.automatic and not checks and requested and not changed and source_inspection:
        return [
            VerificationCheck(
                name="acceptance",
                stage="review",
                instructions="Verify each assigned original requirement against the relevant "
                "content read from the fixed workspace snapshot. For each source-only result "
                "cite the observed paths and passages with evidence_kind=inspection. "
                "Keep any required behavior without execution evidence, and any source that "
                "cannot be inspected, blocked.",
            )
        ]
    if settings.automatic and not checks and (changed or requested):
        documentation_only = bool(changed) and all(
            path.endswith((".md", ".txt", ".rst")) for path in changed
        )
        checks.append(
            VerificationCheck(
                name="acceptance",
                stage="review",
                executor="worker",
                requires_process=not documentation_only,
                instructions="Independently assess the changed acceptance unit and its actual "
                "dependencies for actionable defects. Inspect existing focused test and validation "
                "receipts; reuse unchanged, sufficient evidence. Execute only missing relevant "
                "checks and cite real process IDs. Report concrete defects and missing evidence "
                "for required behavior; do not edit source files or repeat broad review of "
                "unchanged code. A faithful executed probe is evidence even without a duplicate "
                "persistent test; explicit user or project regression requirements still apply. "
                "Missing coverage or environment is blocked, never passed. Report locations and "
                "dependency paths. For user-facing changes, assess the intended visual and "
                "interaction outcome as well as code correctness: coherent presentation, readable "
                "layout, responsive behavior and essential state feedback. Use actual rendered "
                "evidence when available; test counts or DOM stubs do not prove appearance. "
                "Report material defects or missing visual evidence without requiring subjective "
                "restyling. Keep this one check bounded to the requested acceptance unit.",
            )
        )
    return [
        check
        for check in checks
        if check.enabled
        and (
            (requested and not changed)
            or any(GitIgnoreSpec.from_lines(check.paths).match_file(path) for path in changed)
        )
    ]
