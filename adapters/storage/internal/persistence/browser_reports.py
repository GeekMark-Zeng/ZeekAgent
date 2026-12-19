"""Resolve settled browser reports through the native Run, operation and process receipt."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.browser_screenshots import BrowserReportReference

_p, _op = processes.c.snapshot_json, operations.c.snapshot_json
_action, _result = _op["normalized_action"], _op["result"]
_doc = artifacts.c.snapshot_json
_report = _p["stdout_artifact_id"].as_string()

browser_reports = (
    select(
        processes.c.id.label("process_id"),
        processes.c.run_id,
        processes.c.created_at,
        _p["generation"].as_integer().label("generation"),
        operations.c.id.label("operation_id"),
        _report.label("report_artifact_id"),
        func.json_extract(_op, "$.normalized_action.browser_scenario.calls").label("calls"),
    )
    .select_from(processes.join(operations, operations.c.id == processes.c.operation_id))
    .where(
        operations.c.owner_key == "run:" + processes.c.run_id,
        operations.c.run_id == processes.c.run_id,
        operations.c.status == "succeeded",
        _op["generation"].as_integer() == _p["generation"].as_integer(),
        _action["browser_engine"].as_string().in_(("chromium", "webkit")),
        _action["execution_scope"].as_string() == "readonly_snapshot",
        _result["process_id"].as_string() == processes.c.id,
        _result["stdout_artifact_id"].as_string() == _report,
    )
    .subquery()
)

browser_images = (
    select(
        artifacts.c.id,
        retention_pins.c.owner_id.label("operation_id"),
        _doc["origin"]["session_id"].as_string().label("session_id"),
        _doc["digest"].as_string().label("digest"),
        _doc["filename"].as_string().label("filename"),
        _doc["media_type"].as_string().label("media"),
    )
    .select_from(retention_pins.join(artifacts, artifacts.c.id == retention_pins.c.target_id))
    .where(
        retention_pins.c.owner_kind == "operation",
        retention_pins.c.target_kind == "artifact",
        retention_pins.c.reason == "Fixed browser SDK evidence",
        _doc["origin"]["purpose"].as_string() == "evidence",
        _doc["status"].as_string() == "ready",
        _doc["media_type"].as_string().in_(("image/png", "image/jpeg")),
    )
    .subquery()
)


async def latest_screenshot_report(
    connection: AsyncConnection, session: str, run: str, generation: int
) -> BrowserReportReference | None:
    source = browser_reports.c
    calls = func.json_each(source.calls).table_valued("value")
    screenshot_requested = (
        select(calls.c.value)
        .select_from(calls)
        .where(func.json_extract(calls.c.value, "$.tool") == "browser_take_screenshot")
        .correlate(browser_reports)
        .exists()
    )
    has_image = (
        select(browser_images.c.id)
        .where(
            browser_images.c.operation_id == source.operation_id,
            browser_images.c.session_id == session,
        )
        .correlate(browser_reports)
        .exists()
    )
    query = (
        select(source.run_id, source.generation, source.process_id, source.report_artifact_id)
        .where(
            source.run_id == run, source.generation == generation, screenshot_requested, has_image
        )
        .order_by(source.created_at.desc(), source.process_id.desc())
        .limit(1)
    )
    row = (await connection.execute(query)).mappings().first()
    return BrowserReportReference.model_validate(row) if row else None
