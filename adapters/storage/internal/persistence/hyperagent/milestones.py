"""User-visible phase receipts. Never turn them into evidence, model input or review jobs."""

from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import publish_subject
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    live_owner,
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.runs import PhaseSummary, Run
from zeekagent.domain.serialization import utc_now


def _fact(phase: PhaseSummary) -> tuple[str, int] | None:
    if phase.status != "started" or phase.phase not in {"verify", "fix"}:
        return None
    details = phase.details
    checks = details.get("required_checks")
    reports = details.get("reports")
    if not isinstance(checks, list) or not checks or not isinstance(reports, dict):
        return None
    if phase.phase == "verify" and not reports:
        paths = details.get("changed_paths")
        if isinstance(paths, list):
            count = len({p for p in paths if isinstance(p, str) and p})
            if count:
                return "checking", count
        return None
    repairing = phase.phase == "fix"
    if not repairing and not details.get("recovery_round"):
        return None
    count = 0
    for name in {key for key in checks if isinstance(key, str)}:
        entry = reports.get(name)
        if not isinstance(entry, dict) or entry.get("stale") or not entry.get("required", True):
            continue
        report = entry.get("report")
        if not isinstance(report, dict):
            continue
        if repairing and report.get("status") == "failed":
            findings = report.get("findings")
            if isinstance(findings, list):
                count += sum(isinstance(item, str) and bool(item.strip()) for item in findings)
        elif not repairing and report.get("status") == "blocked":
            items = report.get("acceptance_items")
            if isinstance(items, list):
                count += sum(
                    isinstance(item, dict) and item.get("status") == "blocked" for item in items
                )
    if not count:
        return None
    return ("repairing" if repairing else "rechecking"), count


async def publish_milestone(tx: Transaction, run: Run, phase: PhaseSummary) -> None:
    limit = run.execution_limit
    if limit is None:
        return
    fact = _fact(phase)
    if not fact:
        return
    owner = (
        live_owner()
        .join(target_resolutions, registered_location())
        .where(
            runs.c.id == run.id,
            runs.c.generation == run.generation,
            runs.c.status == "running",
            work_items.c.id == limit.work_item_id,
            assignments.c.run_limit_ref == limit.id,
            objectives.c.intent == "active",
            work_items.c.intent == "active",
        )
    )
    goal = await tx.connection.scalar(owner.with_only_columns(objectives.c.id))
    if not goal:
        return
    step, count = fact
    # Keep the first observation per generation even when the graph replays a phase.
    await publish_subject(
        tx,
        goal,
        "milestone",
        f"{run.id}:{step}",
        1,
        {
            "task_id": limit.work_item_id,
            "run_id": run.id,
            "generation": run.generation,
            "milestone": step,
            "count": count,
        },
        utc_now(),
    )
