"""Read-only availability of claimed receipt IDs within one run's session."""

from sqlalchemy import select

from zeekagent.modules.storage.internal.persistence.process_tables import processes
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Database


class ReportReceiptQueries:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def known_ids(self, identifiers: frozenset[str], passing: bool = False) -> frozenset[str]:
        if not identifiers:
            return frozenset()
        current = runs.alias("report_run")
        session_id = (
            select(current.c.session_id).where(current.c.id == self._run_id).scalar_subquery()
        )
        query = (
            select(processes.c.id)
            .join(runs, runs.c.id == processes.c.run_id)
            .where(processes.c.id.in_(identifiers), runs.c.session_id == session_id)
        )
        if passing:
            query = query.where(
                processes.c.status == "exited",
                processes.c.snapshot_json["exit_code"].as_integer() == 0,
                processes.c.snapshot_json["termination_reason"].as_string() == "completed",
            )
        async with self._database.engine.connect() as connection:
            result = await connection.scalars(query)
            return frozenset(result)
