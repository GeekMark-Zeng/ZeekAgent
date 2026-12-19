"""Reuse only a matching, successful measurement in the owner's automatic repair."""

from typing import TYPE_CHECKING, Any

from pydantic import JsonValue

from zeekagent.modules.agent.internal.verification.sim_test_sets import MEASURE
from zeekagent.modules.agent.internal.verification.verification_context import active_repair_checks
from zeekagent.modules.agent.internal.verification.verification_reuse import reusable_processes
from zeekagent.modules.storage.api.report_receipts import ReportReceiptQueries

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


def measurement_only(arguments: dict[str, Any]) -> bool:
    """Never answer a mixed suite, discovery or shell command from a previous run."""
    args = arguments.get("argv")
    if not isinstance(args, list) or arguments.get("program") not in ("python", "python3"):
        return False
    args = args[1:] if args[:1] == ["-B"] else args
    return (
        args[:2] == ["-m", "unittest"]
        and len(args) > 3
        and args[2] in ("-v", "--verbose")
        and all(
            all(part.isidentifier() for part in name.split("."))
            and MEASURE.search(name.split(".")[-1])
            for name in args[3:]
        )
    )


async def retained_measurement(
    tools: "FileToolMiddleware",
    snapshot: dict[str, Any],
    arguments: dict[str, Any],
    digest: str,
    environment: str,
) -> dict[str, JsonValue] | None:
    if not active_repair_checks() or not measurement_only(arguments):
        return None
    process_id = await ReportReceiptQueries(tools.journal.database, tools.run.id).latest_validation(
        tools.run.generation, tools.observer.invocation_id, digest, snapshot["digest"], environment
    )
    if not process_id:
        return None
    # Use the same checks as formal acceptance, including immutable input and receipt integrity.
    entries = await reusable_processes(tools, snapshot, identifiers=frozenset({process_id}))
    row = entries.get(process_id)
    if (
        not row
        or row.get("exit_code") != 0
        or row.get("arguments") != arguments
        or row.get("invocation_id") != tools.observer.invocation_id
        or not (row.get("assertion_support") or {}).get("observed_candidates")
    ):
        return None
    return {
        **row,
        "process_id": process_id,
        "validation_snapshot_digest": snapshot["digest"],
        "reused_measurement": True,
        "new_process_started": False,
    }
