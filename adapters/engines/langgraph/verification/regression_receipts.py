"""Read sealed regression records before requesting the independent coverage decision."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.verification.regression_coverage import (
    enforce_regression_coverage,
    is_test_source,
    regression_obligations,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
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
