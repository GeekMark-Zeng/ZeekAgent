"""Choose the verifier from actual changes and existing requirements, not task size."""

import re
from pathlib import PurePosixPath

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.verification import VerificationCheck, VerificationSettings
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.modules.agent.internal.runtime.regression_coverage import regression_obligations

SENSITIVE_PARTS = frozenset(
    {
        "auth",
        "authentication",
        "authorization",
        "security",
        "permission",
        "permissions",
        "credential",
        "credentials",
        "secret",
        "secrets",
        "sandbox",
        "isolation",
        "migration",
        "migrations",
        "checkpoint",
        "checkpoints",
        "recovery",
        "ownership",
        "lease",
        "leases",
        "database",
        "storage",
        "payment",
        "payments",
        "billing",
        "deploy",
        "deployment",
    }
)
SENSITIVE_FILES = frozenset(
    {"agents.md", "skill.md", "package.json", "pyproject.toml", "dockerfile", "requirements.txt"}
)
PROSE_SUFFIXES = frozenset({".md", ".txt", ".rst"})
VISUAL_SUFFIXES = frozenset({".html", ".htm", ".css", ".scss", ".sass", ".less", ".svg"})


def sensitive_path(path: str) -> bool:
    value = PurePosixPath(path.casefold())
    parts = set(re.split(r"[^a-z0-9]+", path.casefold()))
    return (
        bool(parts & SENSITIVE_PARTS)
        or value.name in SENSITIVE_FILES
        or bool(set(value.parts) & {".zeek", ".github"})
        or value.suffix in {".lock", ".db", ".sqlite", ".sqlite3", ".pem", ".key"}
    )


def required_independent_reasons(
    intent: IntentDecision,
    before: FileManifest,
    after: FileManifest,
    changed: list[str],
) -> list[str]:
    reasons = []
    if intent.independent_verification:
        reasons.append("required_independent_review")
    if intent.verification_risks:
        reasons.append("sensitive_behavior")
    if any(sensitive_path(path) for path in changed):
        reasons.append("sensitive_inputs_changed")
    if regression_obligations(before, after):
        reasons.append("existing_regression_coverage_changed")
    original = {item.path for item in before.files}
    current = {item.path for item in after.files}
    if set(changed) & (original - current):
        reasons.append("deleted_inputs")
    return reasons


def independent_reasons(
    submission: VerificationSubmission,
    intent: IntentDecision,
    before: FileManifest,
    after: FileManifest,
    changed: list[str],
) -> list[str]:
    reasons = required_independent_reasons(intent, before, after, changed)
    if submission.executor == "independent":
        reasons.append("main_requested_independent")
    if submission.risks:
        reasons.append("sensitive_behavior")
    if submission.change_scope in {"feature", "architecture", "sensitive"}:
        reasons.append("independent_perspective_needed")
    if submission.remaining_uncertainties:
        reasons.append("unresolved_uncertainty")
    original = {item.path for item in before.files}
    runtime = [path for path in changed if PurePosixPath(path).suffix.lower() not in PROSE_SUFFIXES]
    if runtime and not any(path in original for path in runtime):
        reasons.append("new_acceptance_unit")
    return list(dict.fromkeys(reasons))


def enforce_independent_check(
    checks: list[VerificationCheck], changed: list[str], reasons: list[str]
) -> list[VerificationCheck]:
    if not reasons:
        return checks
    from pathspec import GitIgnoreSpec

    from zeekagent.modules.agent.internal.runtime.verification_evidence import select_checks

    if any(
        check.executor == "worker"
        and check.required
        and check.stage == "review"
        and all(GitIgnoreSpec.from_lines(check.paths).match_file(path) for path in changed)
        for check in checks
    ):
        return checks
    check = select_checks(VerificationSettings(), changed, requested=True)[0]
    names = {item.name for item in checks}
    index = 1
    while f"safety_review_{index}" in names:
        index += 1
    return [*checks, check.model_copy(update={"name": f"safety_review_{index}"})]


def requires_rendered_evidence(submission: VerificationSubmission, changed: list[str]) -> bool:
    return submission.change_scope == "presentation" or any(
        PurePosixPath(path).suffix.lower() in VISUAL_SUFFIXES for path in changed
    )


def requires_execution(changed: list[str]) -> bool:
    return any(PurePosixPath(path).suffix.lower() not in PROSE_SUFFIXES for path in changed)
