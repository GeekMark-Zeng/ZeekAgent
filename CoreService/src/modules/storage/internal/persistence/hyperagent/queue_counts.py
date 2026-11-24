"""Transactional item totals for objective headers, rebuildable from the work item ledger."""

from sqlalchemy import Integer, String, column, func, select, table
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

totals = table("zeek_hyper_item_totals", column("objective_id", String), column("total", Integer))
_ADD = """
    INSERT INTO zeek_hyper_item_totals (objective_id, total) VALUES (NEW.objective_id, 1)
    ON CONFLICT(objective_id) DO UPDATE SET total = total + 1;
"""
_REMOVE = """
    UPDATE zeek_hyper_item_totals SET total = total - 1 WHERE objective_id = OLD.objective_id;
    DELETE FROM zeek_hyper_item_totals WHERE objective_id = OLD.objective_id AND total = 0;
"""
_TRIGGERS = {
    "zeek_hyper_item_total_insert": ("INSERT", "", _ADD),
    "zeek_hyper_item_total_delete": ("DELETE", "", _REMOVE),
    "zeek_hyper_item_total_move": (
        "UPDATE OF objective_id",
        "WHEN NEW.objective_id <> OLD.objective_id",
        _REMOVE + _ADD,
    ),
}


def work_item_count(objective: str | ColumnElement[str]) -> ColumnElement[int]:
    count = select(totals.c.total).where(totals.c.objective_id == objective).scalar_subquery()
    return func.coalesce(count, 0)


async def install_item_totals(connection: AsyncConnection) -> None:
    objects = (totals.name, *_TRIGGERS)
    present = await connection.exec_driver_sql(
        "SELECT name FROM sqlite_schema WHERE name IN (?, ?, ?, ?)", objects
    )
    if set(present.scalars()) == set(objects):
        return
    async with connection.begin_nested():
        await connection.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS zeek_hyper_item_totals "
            "(objective_id TEXT PRIMARY KEY, total INTEGER NOT NULL CHECK (total >= 0)) "
            "WITHOUT ROWID"
        )
        await connection.exec_driver_sql("DELETE FROM zeek_hyper_item_totals")
        await connection.exec_driver_sql(
            "INSERT INTO zeek_hyper_item_totals SELECT objective_id, count(*) "
            "FROM zeek_hyper_work_items GROUP BY objective_id"
        )
        for name, (operation, condition, body) in _TRIGGERS.items():
            await connection.exec_driver_sql(
                f"CREATE TRIGGER IF NOT EXISTS {name} AFTER {operation} ON zeek_hyper_work_items "
                f"{condition} BEGIN {body} END"
            )
