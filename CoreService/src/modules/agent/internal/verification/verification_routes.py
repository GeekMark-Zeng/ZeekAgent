"""Choose the verifier from actual changes and existing requirements, not task size."""

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.task_constraints import TaskConstraintState
from zeekagent.domain.verification import VerificationCheck, VerificationSettings
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.modules.agent.internal.verification.regression_coverage import regression_obligations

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

_WRITES = re.compile(
    r"\b(?:limit|restrict|confine|keep|only|within)\b.{0,60}\b(?:file|files|writes?|edits?|directory|subdirectory)\b"
    r"|\b(?:file operations?|writes?|edits?)\b.{0,40}"
    r"\b(?:only|restricted|limited|confined|within)\b"
    r"|(?:\u6587\u4ef6\u64cd\u4f5c|\u5199\u5165|\u4fee\u6539).{0,12}(?:\u9650\u4e8e|\u4ec5\u9650)"
    r"|(?:\u53ea\u80fd|\u4ec5\u9650|\u53ea\u5728|\u4ec5\u5728).{0,60}(?:\u76ee\u5f55|\u6587\u4ef6\u5939)",
    re.I,
)
_BOUNDARY = re.compile(
    r"isolat|sandbox|privileg|access.control|authoriz|authenticat|permission|credential|"
    r"securit|traversal|path.escape|symlink|junction|container|tenant|chroot|namespace|"
    r"\u9694\u79bb|\u6c99\u7bb1|\u6743\u9650|\u6388\u6743|\u8ba4\u8bc1|\u5b89\u5168|"
    r"\u8d8a\u6743|\u8d8a\u754c|\u9003\u9038|\u7a7f\u8d8a|\u7b26\u53f7\u94fe\u63a5|\u79df\u6237",
    re.I,
)


def directory_restriction_only(
    scope: TaskConstraintState | None,
    run_id: str,
    originals: list[str],
    outcomes: list[str],
    changed: list[str],
    delta: list[str],
    findings: Iterable[str],
) -> bool:
    """Disambiguate isolation only after review of all executable inputs, fail closed."""
    if (
        not scope
        or scope.pending
        or len(scope.inputs) != 1
        or len(scope.restrictions) != 1
        or not originals
        or not outcomes
        or not changed
    ):
        return False
    source = scope.inputs[0]
    rule = scope.restrictions[0]
    if (
        source.run_id != run_id
        or rule.source_ids != [source.id]
        or len(rule.write_scope.allow) != 1
        or not _WRITES.search(rule.evidence)
        or not any(rule.evidence in text for text in originals)
    ):
        return False
    target = rule.write_scope.allow[0]
    if (
        target.kind != "subtree"
        or target.path not in rule.evidence
        or not all(scope.permits(path, "write") for path in changed)
    ):
        return False
    if any(_BOUNDARY.search(text) for text in (*originals, *outcomes, *findings)):
        return False
    return all(
        path in changed
        and PurePosixPath(path).name.casefold() in {"readme.md", "readme.rst"}
        and not sensitive_path(path)
        for path in delta
    )


def independent_risks(risks: Iterable[str]) -> list[str]:
    """These risks still require independent review after incremental repairs."""
    return sorted(set(risks) - {"data_integrity", "recovery"})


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
    if any(item["path"] in changed for item in regression_obligations(before, after)):
        reasons.append("existing_regression_coverage_changed")
    original = {item.path for item in before.files}
    current = {item.path for item in after.files}
    if set(changed) & (original - current):
        reasons.append("deleted_inputs")
    return reasons


def independent_reasons(
    submission: VerificationSubmission | None,
    intent: IntentDecision,
    before: FileManifest,
    after: FileManifest,
    changed: list[str],
) -> list[str]:
    reasons = required_independent_reasons(intent, before, after, changed)
    if submission and submission.risks:
        reasons.append("sensitive_behavior")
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

    from zeekagent.modules.agent.internal.verification.verification_evidence import select_checks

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
