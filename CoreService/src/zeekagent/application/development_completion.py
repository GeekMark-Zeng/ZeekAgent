"""Distinguish a finished response from a verified, completed development goal."""

from sqlalchemy import select

from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.persistence.development_repository import finish_development
from zeekagent.persistence.development_tables import developments
from zeekagent.persistence.run_tables import config_snapshots
from zeekagent.persistence.transactions import Transaction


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
    if reports is None:
        reports = configuration.handoff_context.get("verification_reports", {})
    if not isinstance(reports, dict):
        return False
    for entry in reports.values():
        report = entry.get("report") if isinstance(entry, dict) else None
        if not isinstance(report, dict) or report.get("status") not in {"passed", "skipped"}:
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
        succeeded=run.status == "succeeded" and verification_satisfied(run, configuration),
    )
