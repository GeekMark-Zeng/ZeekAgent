"""Require an explicit, snapshot-bound account of changed regression coverage."""

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.process_tables import processes

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


REGRESSION_INSTRUCTIONS = (
    "For every regression_obligations entry, include an acceptance_items entry with its exact "
    "obligation_id. Compare the old and new tests: explain preserved, removed or disabled cases "
    "and identify current replacement assertions and test dependency_paths. A smaller passing "
    "suite is not evidence that removed coverage is preserved. Missing replacement coverage "
    "must be blocked or failed, never an optional improvement. For an executed check, cite "
    "matching process_ids that include those current test inputs. Reuse valid receipts; this "
    "does not request another test layer or model call."
)


def is_test_source(path: str) -> bool:
    value = PurePosixPath(path.lower())
    if value.suffix not in {
        ".py",
        ".js",
        ".cjs",
        ".mjs",
        ".jsx",
        ".ts",
        ".tsx",
        ".go",
        ".rs",
        ".cs",
        ".java",
        ".kt",
        ".rb",
        ".php",
        ".sh",
    }:
        return False
    return (
        bool(set(value.parts[:-1]) & {"test", "tests", "__tests__", "spec", "specs", "e2e"})
        or value.name.startswith("test_")
        or any(marker in value.name for marker in (".test.", ".spec.", "_test.", "_spec."))
        or value.stem.endswith(("test", "tests", "spec"))
    )


def regression_obligations(before: FileManifest, after: FileManifest) -> list[dict[str, Any]]:
    current = {item.path: item for item in after.files}
    result = []
    for old in before.files:
        new = current.get(old.path)
        if not is_test_source(old.path) or new == old:
            continue
        identity: dict[str, JsonValue] = {
            "path": old.path,
            "before": old.digest,
            "after": new.digest if new else None,
        }
        result.append(
            {
                "id": "test-change:" + content_digest(identity).removeprefix("sha256:"),
                **identity,
                "change": "modified" if new else "deleted",
            }
        )
    return sorted(result, key=lambda item: item["path"])


def enforce_regression_coverage(
    report: VerificationReport,
    obligations: list[dict[str, Any]],
    current_tests: set[str],
    receipt_paths: dict[str, set[str]],
    *,
    requires_process: bool,
) -> VerificationReport:
    if report.status != "passed":
        return report
    missing = []
    for obligation in obligations:
        items = [item for item in report.acceptance_items if item.obligation_id == obligation["id"]]
        if len(items) != 1 or items[0].status != "passed":
            missing.append(obligation["path"])
            continue
        item = items[0]
        replacements = set(item.dependency_paths) & current_tests
        executed = set().union(*(receipt_paths.get(pid, set()) for pid in item.process_ids))
        if not replacements or (requires_process and not replacements <= executed):
            missing.append(obligation["path"])
    if not missing:
        return report
    return report.model_copy(
        update={
            "status": "blocked",
            "summary": f"Regression coverage is not accounted for ({len(missing)} test changes): "
            + ", ".join(missing[:3])
            + ". Review the changed or deleted tests and provide current replacement coverage; "
            "the contract retains all obligations. A reduced passing suite cannot waive them.",
        }
    )


async def validate_regression_coverage(
    parent: "FileToolMiddleware",
    report: VerificationReport,
    check: VerificationCheck,
    review: dict[str, Any],
    snapshot: dict[str, Any],
    receipts: list[dict[str, Any]],
) -> VerificationReport:
    if report.status != "passed" or not isinstance(review.get("before"), dict):
        return report
    snapshots = PipelineSnapshots(parent)
    before, after = await snapshots.manifest(review["before"]), await snapshots.manifest(snapshot)
    declared = snapshot.get("input_paths")
    if declared is not None:
        allowed = set(declared)
        before, after = (
            FileManifest(files=tuple(item for item in tree.files if item.path in allowed))
            for tree in (before, after)
        )
    obligations = regression_obligations(before, after)
    if isinstance(review.get("change_paths"), list):
        selected = set(review["change_paths"])
        obligations = [item for item in obligations if item["path"] in selected]
    if not obligations:
        return report
    current = {item.path for item in after.files}
    valid = {
        item["process_id"]
        for item in receipts
        if item.get("exit_code") == 0 and item.get("termination_reason") == "completed"
    }
    receipt_paths = {}
    if valid:
        async with parent.journal.database.engine.connect() as connection:
            for identifier, action in await connection.execute(
                select(processes.c.id, operations.c.snapshot_json["normalized_action"])
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(processes.c.id.in_(valid))
            ):
                paths = action.get("closed_input_paths")
                receipt_paths[identifier] = (
                    set(paths) if isinstance(paths, list) and paths else current
                )
    return enforce_regression_coverage(
        report,
        obligations,
        {path for path in current if is_test_source(path)},
        receipt_paths,
        requires_process=check.requires_process,
    )
