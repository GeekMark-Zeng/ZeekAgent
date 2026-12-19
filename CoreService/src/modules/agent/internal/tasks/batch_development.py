"""Use an admitted per-workspace development order at local execution boundaries."""

import re

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run
from zeekagent.domain.task_constraints import TaskConstraintProposal

_BUILD = re.compile(
    r"\S[^:\uff1a\n]*[:\uff1a]\s*(?:build|develop|implement|create)\b"
    r"|\S[^:\uff1a\n]*[:\uff1a]\s*(?:\u5b9e\u73b0|\u5f00\u53d1|\u6784\u5efa|\u642d\u5efa)",
    re.I,
)
_README = re.compile(r"\bREADME(?:\.md)?\b", re.I)
_AUTOMATED_TESTS = re.compile(r"\bautomated tests?\b|\u81ea\u52a8\u5316\u6d4b\u8bd5", re.I)
_WORKSPACE_ONLY = re.compile(
    r"\bonly (?:in|within) (?:its|their) (?:own|respective) (?:workspace|director(?:y|ies))\b"
    r"|\u4ec5\u5728\u5404\u81ea\u7684?\u76ee\u5f55(?:\u5185|\u4e2d)?\u4ea4\u4ed8",
    re.I,
)
_SCOPE_LIMIT = re.compile(
    r"\b(?:only|except|excluding|preserv\w*|leave\s+.+\s+untouched|read[- ]only|"
    r"never\s+(?:edit|write))\b"
    r"|\b(?:do not|don't|must not)\s+(?:edit|change|touch|write|create|modify|overwrite|delete)\b"
    r"|\u53ea\u8bfb|\u53ea\u80fd|\u53ea\u5141\u8bb8|\u53ea\u4fee\u6539|\u4ec5|\u9664\u5916|\u4e0d\u5f97|"
    r"(?:\u7981\u6b62|\u4e0d\u8981|\u4e0d\u80fd|\u4e0d\u5141\u8bb8)(?:\u521b\u5efa|\u5199|\u6539|\u8986\u76d6|\u5220)|"
    r"\u4fdd\u7559.{0,32}(?:\u6587\u4ef6|\u76ee\u5f55)",
    re.I,
)


def project_order(run: Run, sources: list[AssignedOutcome]) -> str | None:
    limit = run.execution_limit
    if (
        not limit
        or not limit.source_passages_verified
        or limit.permission_level != "workspace_full"
        or len(sources) != 2
    ):
        return None
    header, local = sources
    if (
        header.work_item_id != limit.work_item_id
        or local.work_item_id is not None
        or header.input_id != local.input_id
        or not _BUILD.match(local.text)
        or not _README.search(header.text)
        or not _AUTOMATED_TESTS.search(header.text)
    ):
        return None
    return local.text


def contradicts_project_order(
    run: Run, sources: list[AssignedOutcome], proposal: TaskConstraintProposal
) -> bool:
    scope = proposal.write_scope
    if (
        proposal.action != "restrict"
        or not scope
        or scope.deny
        or not scope.allow
        or any(
            rule.kind != "file" or set(rule.operations) - {"create", "write"}
            for rule in scope.allow
        )
    ):
        return False
    local = project_order(run, sources)
    if (
        not local
        or proposal.evidence not in local
        or any(rule.path not in proposal.evidence for rule in scope.allow)
        or _SCOPE_LIMIT.search(_WORKSPACE_ONLY.sub("", "\n".join(s.text for s in sources)))
    ):
        return False
    return not any(scope.permits(path, "create") for path in ("README.md", "README"))
