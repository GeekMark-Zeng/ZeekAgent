"""Distinguish a finished response from a verified, completed development goal."""

from sqlalchemy import select

from zeekagent.adapters.engines.runtime.agent.internal.application.development_verification import (
    development_verification_satisfied,
)
from zeekagent.adapters.storage.api.development_repository import finish_development
from zeekagent.adapters.storage.api.development_tables import developments
from zeekagent.adapters.storage.api.run_tables import config_snapshots
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.runs import Run, RunConfiguration


def verification_satisfied(run: Run, configuration: RunConfiguration) -> bool:
    latest = next(
        (
            phase
            for phase in reversed(run.phases)
            if phase.phase == "verify" and phase.generation in {None, run.generation}
        ),
        None,
    )
    if latest is not None and latest.status not in {"completed", "skipped"}:
        return False
    reports = latest.details.get("reports") if latest else None
    required = latest.details.get("required_checks", []) if latest else []
    if reports is None:
        reports = {}
    if not isinstance(reports, dict):
        return False
    if not isinstance(required, list) or any(
        not isinstance(name, str) or name not in reports for name in required
    ):
        return False
    for name, entry in reports.items():
        if not isinstance(entry, dict):
            return False
        if name not in required and entry.get("required") is False:
            continue
        report = entry.get("report")
        if not isinstance(report, dict) or entry.get("stale"):
            return False
        if report.get("status") == "passed":
            continue
        if report.get("status") != "skipped" or name in required or entry.get("required", True):
            return False
    return True


async def settle_terminal_development(
    transaction: Transaction,
    run: Run,
    configuration_id: str,
) -> None:
    configuration = RunConfiguration.model_validate(
        await transaction.connection.scalar(
            select(config_snapshots.c.snapshot_json).where(
                config_snapshots.c.id == configuration_id
            )
        )
    )
    if not configuration.development_id or not await transaction.connection.scalar(
        select(developments.c.id).where(developments.c.id == configuration.development_id)
    ):
        return
    await finish_development(
        transaction.connection,
        configuration.development_id,
        run.id,
        succeeded=run.status == "succeeded"
        and verification_satisfied(run, configuration)
        and await development_verification_satisfied(transaction.connection, run, configuration),
    )
