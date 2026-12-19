"""Verify a requested read-only investigation against its original files and observations."""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from zeekagent.adapters.storage.api.verification_inputs import observed_verification_files
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.browser_tools import ASSERTION_TOOLS
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.runs import Run
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

_INSPECTION = re.compile(
    r"^(?:(?:read[- ]only)\s+)?(?:audit|review|reconcile|compare|compute|inspect)\b"
    r"|^(?:\u53ea\u8bfb)?(?:\u5ba1\u8ba1|\u6838\u5bf9|\u5bf9\u7167|\u590d\u6838|\u68c0\u67e5)",
    re.IGNORECASE,
)
_BROWSER = re.compile(
    r"^use (?:the )?(?:real |local |actual )+browser to (?:check|observe|audit)\b"
    r"|^(?:\u7528|\u4f7f\u7528)(?:\u771f\u5b9e|\u672c\u5730)+\u6d4f\u89c8\u5668",
    re.IGNORECASE,
)
_SAVE = re.compile(r"\bsave\b|\u4fdd\u5b58", re.IGNORECASE)
_RELOAD = re.compile(r"\breload\b|\u5237\u65b0", re.IGNORECASE)
_ACTION = re.compile(
    r"(?:\b(?:and(?:\s+then)?|then|also|must|please|should|in order to)\s+|(?<=[.!?;])\s+)"
    r"(?:add|build|change|create|delete|deploy|edit|execute|fix|implement|install|"
    r"launch|migrate|modify|publish|remove|repair|restore|run|update|write)\b"
    r"|(?:\u5e76|\u7136\u540e|\u518d|\u9700\u8981|\u5fc5\u987b)\s*"
    r"(?:\u4fee\u6539|\u4fee\u590d|\u5b9e\u73b0|\u6267\u884c|\u8fd0\u884c|\u6062\u590d|\u90e8\u7f72)",
    re.IGNORECASE,
)
_WORKSPACE = re.compile(
    r"(?:(?:\b(?:in|inside|for)\s+(?:the workspace\s+)?|(?:\u8bf7)?\u5728)\s*)?"
    r'["\u201c\x60](?:[A-Za-z]:[\\/]|/|\\\\)[^"\u201d\x60\r\n]+["\u201d\x60]'
    r"(?:\u5de5\u4f5c\u533a)?[\u5185\u4e2d]?[ \t]*[,:\uff1a\uff0c]?",
    re.I,
)
_PERFORM = re.compile(
    r"\b(?:by|and|then|also)\s+(?:actually\s+)?(?:running|restoring|executing|deploying|"
    r"launching|performing|testing|run|restore|execute|deploy|launch|perform|test)\b"
    r"|\b(?:in (?:a|the) (?:real )?browser|exercise the|through (?:the )?UI)\b"
    r"|(?:\u5b9e\u9645|\u4eb2\u81ea|\u52a1\u5fc5|\u5e76|\u5e76\u4e14|\u968f\u540e|\u7136\u540e|\u540c\u65f6|[\uff0c\uff1b;])\s*(?:\u5b9e\u9645)?(?:\u6267\u884c|\u8fd0\u884c|\u8fdb\u884c.{0,6}\u6f14\u7ec3|"
    r"\u6f14\u7ec3|\u542f\u52a8|\u5b9e\u65bd|\u90e8\u7f72|\u4fee\u590d|\u6062\u590d(?:\u4e00\u6b21|\u5907\u4efd|\u6570\u636e)|\u6253\u5f00|\u5199\u5165|\u521b\u5efa|\u6d4b\u8bd5)",
    re.I,
)
_DOCUMENTARY = re.compile(
    r"\b(?:records?|ledger|dataset|samples?|logs?|manifest|policy|evidence|reports?|results?|"
    r"contract|data|runbook|backup|files?)\b|\u8d26\u672c|\u6837\u672c|\u8bb0\u5f55|\u6e05\u5355|\u6750\u6599|\u7ed3\u679c|\u65e5\u5fd7|\u624b\u518c|\u7b56\u7565|\u6570\u636e|\u5951\u7ea6|\u62a5\u544a|\u8bc1\u636e",
    re.I,
)
_PATH = re.compile(
    r"(?<![\w./\\-])(?:[\w.-]+/)*[\w-]+(?:\.[\w-]+)*\.[A-Za-z][A-Za-z0-9]{0,11}"
    r"(?![\w/\\-])"
)
_ACTIVATION = frozenset(("browser_click", "browser_tap", "browser_press_key", "browser_press_keys"))
_PAGE_CHANGES = _ACTIVATION | {
    "browser_navigate",
    "browser_fill_form",
    "browser_type",
    "browser_file_upload",
    "browser_corrupt_saved_json",
    "browser_resize",
}


@dataclass(frozen=True, slots=True)
class ScopedAudit:
    original: AssignedOutcome
    paths: tuple[str, ...]
    browser_entry: str | None

    @property
    def criterion(self) -> str:
        return f"{self.original.criterion_id}\n{self.original.label}"

    def matches(self, item: AcceptanceEvidence) -> bool:
        return item.requirement == self.original.label and item.criterion_id in (
            None,
            self.original.criterion_id,
        )


def requires_audit_execution(original: str) -> bool:
    instruction = _WORKSPACE.sub(" ", original).strip()
    return bool(
        _BROWSER.match(instruction)
        or (_INSPECTION.match(instruction) and _PERFORM.search(instruction))
    )


def _audit_scopes(
    run: Run,
    sources: list[AssignedOutcome],
) -> tuple[ScopedAudit, ...]:
    """Classify the original instruction, before deriving any unnamed inputs from real reads."""
    limit = run.execution_limit
    if not limit or limit.permission_level != "workspace_readonly":
        return ()
    audits = []
    for source in sources:
        text = _WORKSPACE.sub(" ", source.text).strip()
        if len(text) > 2048 or "\n" in text or "\r" in text or _ACTION.search(text):
            return ()
        browser = bool(_BROWSER.match(text))
        if not browser and not _INSPECTION.match(text):
            return ()
        paths = tuple(sorted({match[0] for match in _PATH.finditer(text)}))
        if len(paths) > 64 or (not browser and _PERFORM.search(text)):
            return ()
        if len(paths) < 2 and (browser or not _DOCUMENTARY.search(text)):
            return ()
        try:
            for path in paths:
                validate_snapshot_path(path)
        except ValueError:
            return ()
        entries = [path for path in paths if path.lower().endswith((".html", ".htm"))]
        if browser and (len(entries) != 1 or not _SAVE.search(text) or not _RELOAD.search(text)):
            return ()
        audits.append(ScopedAudit(source, paths, entries[0] if browser else None))
    return tuple(audits)


async def scoped_audits(
    parent: "FileToolMiddleware",
    sources: list[AssignedOutcome],
) -> tuple[ScopedAudit, ...]:
    scopes = _audit_scopes(parent.run, sources)
    if all(scope.paths for scope in scopes):
        return scopes
    run = parent.run
    observed = await observed_verification_files(
        parent.journal.database,
        run.session_id,
        run.id,
        run.generation,
        scope_id=parent.configuration.execution_scope_id,
    )
    files = tuple(sorted(p for p in observed if p.rsplit("/", 1)[-1].casefold() != "agents.md"))
    if not files or len(files) > 64:
        return ()
    return tuple(
        scope if scope.paths else ScopedAudit(scope.original, files, None) for scope in scopes
    )


def bind_audit_report(
    report: VerificationReport, audits: tuple[ScopedAudit, ...]
) -> VerificationReport:
    if report.status != "passed":
        return report
    items = list(report.acceptance_items)
    for scope in audits:
        matches = [i for i, item in enumerate(items) if scope.matches(item)]
        if len(matches) == 1:
            index = matches[0]
            item = items[index]
            expected_kind = "execution" if scope.browser_entry else "inspection"
            if item.evidence_kind == expected_kind and set(scope.paths) <= set(
                item.dependency_paths
            ):
                items[index] = item.model_copy(update={"criterion_id": scope.original.criterion_id})
                continue
        return report.model_copy(
            update={
                "status": "blocked",
                "user_answer": None,
                "summary": "Bind the original audit to current evidence from all requested files: "
                + ", ".join(scope.paths),
            }
        )
    return report.model_copy(update={"acceptance_items": items})


def observed_browser_reload(action: dict[str, Any], entry: str) -> bool:
    """Require two successful observations around the reload of the same exercised page."""
    scenario = action.get("browser_scenario", {})
    if (
        action.get("validation_backend") not in {"playwright_mcp", "playwright_sdk"}
        or action.get("execution_scope") != "readonly_snapshot"
        or scenario.get("entry_path") != entry
    ):
        return False
    activated = observed_before = reloaded = False
    for step in scenario.get("calls", []):
        tool = step.get("tool")
        if tool == "browser_reload":
            reloaded = observed_before and not reloaded
            activated = observed_before = False
        elif tool in _PAGE_CHANGES:
            activated = tool in _ACTIVATION
            observed_before = reloaded = False
        elif tool in ASSERTION_TOOLS:
            if reloaded:
                return True
            observed_before = activated
    return False


def audit_instructions(audits: tuple[ScopedAudit, ...]) -> str:
    return (
        "Independently verify the completeness and accuracy of the requested read-only audit. "
        "Read every named file from the fixed snapshot and compare the actual contents, including "
        "calculations requested by the user. Return the findings and concrete citations in "
        "user_answer and findings. A reproduced product defect belongs in findings. Use passed "
        "for an audit that correctly reports the observed result, even if the candidate fails "
        "its product policy. Missing evidence or an unsupported finding is blocked. Do not "
        "repair, deploy or extend the candidate. For each frozen criterion return its original "
        "requirement and all cited paths with evidence_kind=inspection for source-only reviews."
        + (
            " For the browser audit read its files and execute the original scenario on the named "
            "entry. Use a native save action and assert the actual saved state before reload. "
            "After reload, assert the actual resulting state before repeating any save. If the "
            "draft disappears, assert the observed empty state and document that the persistence "
            "expectation failed. Use evidence_kind=execution and cite that successful observation "
            "receipt. A script read, screenshot alone or unsuccessful assertion is insufficient."
            if any(audit.browser_entry for audit in audits)
            else ""
        )
    )
