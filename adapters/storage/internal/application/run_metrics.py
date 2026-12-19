"""Derive counters lazily from existing journals with the run visibility gate in one snapshot."""

import json
from typing import Any

from sqlalchemy import and_, func, select

from zeekagent.adapters.storage.internal.application.request_metrics import (
    ESTIMATES,
    request_metrics,
)
from zeekagent.adapters.storage.internal.persistence.context_tables import contexts
from zeekagent.adapters.storage.internal.persistence.execution_tables import (
    attempts,
    invocations,
    usage_records,
)
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.run_metrics import RunMetrics

_WORKING = (
    "groups",
    "archived",
    "pinned",
    "protected_groups",
    "saved_tokens_estimate",
    "reclaimable_tokens_estimate",
    "reclaimable_sources",
    "reclaimable_discussion",
    "reclaimable_exploration",
    "reclaimable_validation",
    "reclaimable_browser",
    "reclaimable_phase_notes",
    "phase_archived",
    "ignored_revisions",
)
_ACTIONS = {"automatic", "archive", "summarize", "pin", "unpin", "restore"}


def _partition(rows: list[Any]) -> dict[str, Any]:
    counters = []
    latest: dict[str, int | None] = {}
    working: dict[str, int | str] = {}
    for identifier, child, usage, raw in rows:
        data = json.loads(raw or "{}")
        estimate = data.get("context_token_estimate", {})
        counters.append((identifier, bool(child), usage or {}, estimate))
        if child or not estimate:
            continue
        if estimate.get("activity") in ("summary", "intent", "report_correction", "job", "probe"):
            continue
        if latest and estimate.get("activity") in ("delivery", "verification"):
            continue
        latest = {k: v if type(v := estimate.get(k)) is int and v >= 0 else None for k in ESTIMATES}
        project = data.get("project_brief")
        if type(project) is int and project >= 0:
            latest["project_tokens"] = project
        view = data.get("working_context", {})
        working = {key: view[key] for key in _WORKING if type(view.get(key)) is int}
        if view.get("last_action") in _ACTIONS:
            working["last_action"] = view["last_action"]
        gain = data.get("context_compressed")
        if type(gain) is int:
            working["compaction_saved_tokens"] = gain
    return {**request_metrics(counters), "latest_input": latest, "working_context": working}


async def run_metrics(database: Database, run_id: str) -> RunMetrics:
    async with database.engine.connect() as connection:
        await connection.exec_driver_sql("BEGIN")
        run = run_record(await run_row(connection, run_id))
        facts = func.json_each(contexts.c.snapshot_json, "$.diagnostics").table_valued("value")
        # Traverse each envelope once, without transferring messages or project contents.
        from sqlalchemy import case

        code = func.json_extract(facts.c.value, "$.code")
        observed = case(
            (
                code == "project_brief",
                func.json_extract(facts.c.value, "$.details.estimated_tokens"),
            ),
            (
                code == "context_compressed",
                func.json_extract(facts.c.value, "$.details.input_tokens_before")
                - func.json_extract(facts.c.value, "$.details.input_tokens_after"),
            ),
            else_=func.json_extract(facts.c.value, "$.details"),
        )
        counters = (
            select(func.json_group_object(code, observed))
            .where(
                code.in_(
                    (
                        "context_token_estimate",
                        "working_context",
                        "project_brief",
                        "context_compressed",
                    )
                )
            )
            .correlate(contexts)
            .scalar_subquery()
        )
        rows = (
            await connection.execute(
                select(
                    attempts.c.id,
                    invocations.c.parent_id.is_not(None),
                    usage_records.c.usage_json,
                    counters,
                )
                .select_from(attempts)
                .join(
                    invocations,
                    and_(
                        invocations.c.id == attempts.c.invocation_id, invocations.c.run_id == run.id
                    ),
                )
                .outerjoin(
                    usage_records,
                    and_(
                        usage_records.c.run_id == run.id,
                        usage_records.c.attempt_id == attempts.c.id,
                        usage_records.c.invocation_id == attempts.c.invocation_id,
                    ),
                )
                .outerjoin(
                    contexts,
                    and_(
                        contexts.c.session_id == run.session_id,
                        contexts.c.attempt_id == attempts.c.id,
                        contexts.c.invocation_id == attempts.c.invocation_id,
                    ),
                )
                .where(attempts.c.run_id == run.id, attempts.c.kind == "model")
                .order_by(attempts.c.ordinal)
            )
        ).all()
    metrics = _partition(list(rows))
    return RunMetrics(
        run_id=run.id,
        harness_mode=run.harness_mode,
        harness_mode_source=run.harness_mode_source,
        usage=run.usage,
        **metrics,
    )
