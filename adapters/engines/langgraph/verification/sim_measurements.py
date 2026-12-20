"""Reuse only a matching, successful measurement in a single main invocation."""

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.verification.sim_test_sets import MEASURE

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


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


def _compatible_request(row: dict[str, Any], requested: dict[str, Any]) -> bool:
    original = row.get("arguments")
    if original == requested:
        return True
    if not isinstance(original, dict):
        return False
    old, new = original.get("timeout_seconds"), requested.get("timeout_seconds")
    if (
        type(old) is not int
        or type(new) is not int
        or {**original, "timeout_seconds": new} != requested
    ):
        return False
    try:
        start = datetime.fromisoformat(row["started_at"])
        finish = datetime.fromisoformat(row["finished_at"])
        return 0 < (finish - start).total_seconds() < min(old, new)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


async def retained_measurement(
    tools: "FileToolMiddleware",
    snapshot: dict[str, Any],
    arguments: dict[str, Any],
    digest: Callable[[int | None], str],
    environment: str,
    *,
    policy_digest: str,
    fresh_after: str | None,
) -> dict[str, JsonValue] | None:
    if not measurement_only(arguments):
        return None
    process_id = await ReportReceiptQueries(tools.journal.database, tools.run.id).latest_validation(
        tools.run.generation,
        tools.observer.invocation_id,
        digest(None),
        snapshot["digest"],
        environment,
        view_digest=snapshot["capture_config_digest"],
        policy_digest=policy_digest,
        with_timeout=digest if type(arguments.get("timeout_seconds")) is int else None,
    )
    if not process_id or process_id == fresh_after:
        return None
    # Use the same checks as formal acceptance, including immutable input and receipt integrity.
    # The journal matched both the isolated view and the verification policy.
    # Formal evidence checks take the latter, alongside the actual closed input bytes.
    entries = await reusable_processes(
        tools,
        {**snapshot, "capture_config_digest": policy_digest},
        identifiers=frozenset({process_id}),
    )
    row = entries.get(process_id)
    if (
        not row
        or row.get("exit_code") != 0
        or not _compatible_request(row, arguments)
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
