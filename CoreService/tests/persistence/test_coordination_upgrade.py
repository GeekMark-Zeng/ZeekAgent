"""Exercise the explicit offline upgrade on previously populated local databases."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from zeekagent.config import AppSettings
from zeekagent.database_cli import main
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.database_schema import DatabaseFormatError
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import HANDOFF_TABLES


def remove_conversations(connection):
    connection.execute("DROP TABLE IF EXISTS zeek_hyper_conversation_turns")
    connection.execute("DROP TABLE IF EXISTS zeek_hyper_conversation_objectives")
    connection.execute("DROP TABLE IF EXISTS zeek_hyper_conversations")


def remove_context_schema(connection):
    connection.execute("DROP INDEX ix_zeek_memory_owner")
    connection.execute("DROP TABLE zeek_hyper_context_sources")
    connection.execute("DROP TABLE zeek_hyper_context_decisions")


def remove_purpose_schema(connection):
    from zeekagent.modules.storage.internal.persistence.hyperagent.purpose_tables import (
        PROFILE_TABLES,
    )

    remove_context_schema(connection)
    connection.execute("DROP TABLE zeek_hyper_run_grants")
    connection.execute("DROP INDEX ix_hyper_directory_result_date")
    connection.execute("DROP INDEX ix_hyper_directory_delivery_date")
    for table in reversed(PROFILE_TABLES):
        connection.execute(f'DROP TABLE "{table.name}"')
    connection.execute("ALTER TABLE zeek_workspaces DROP COLUMN purpose_revision")


def remove_profile_schema(connection):
    remove_purpose_schema(connection)
    connection.execute("DROP TABLE zeek_workspace_aliases")
    connection.execute("DROP INDEX ix_zeek_workspaces_live_label")
    for name in (
        "display_name_key",
        "description",
        "aliases",
        "profile_modified_at",
        "directory_edits",
        "location_epoch",
    ):
        connection.execute(f"ALTER TABLE zeek_workspaces DROP COLUMN {name}")
    for name in ("alias_cutoff", "profile_edit"):
        connection.execute(f"ALTER TABLE zeek_hyper_inputs DROP COLUMN {name}")


def remove_report_tables(connection):
    remove_profile_schema(connection)
    connection.execute("DROP TABLE zeek_hyper_workspace_reports")
    connection.execute("DROP TABLE zeek_hyper_inquiries")


def remove_handoff_tables(connection):
    remove_report_tables(connection)
    connection.execute("DROP TABLE zeek_hyper_setting_changes")
    connection.execute("DROP TABLE zeek_hyper_source_spans")
    for table in reversed(HANDOFF_TABLES):
        connection.execute(f'DROP TABLE "{table.name}"')


async def previous_database(tmp_path, revision="current-11"):
    settings = AppSettings(data_dir=tmp_path / "data")
    previous = Connections(settings)
    await previous.open()
    try:
        await previous.store.aput(("user", "memory"), "prior", {"text": "Before coordination"})
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"evidence": b"verified evidence " * 1024}
        await previous.saver.aput(
            {"configurable": {"thread_id": "historical", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "loop", "step": 1, "parents": {}},
            {},
        )
    finally:
        await previous.close()
    data = settings.data_dir / "zeek.db"
    with closing(sqlite3.connect(data)) as conn:
        if revision == "current-23":
            pass
        elif revision == "current-22":
            conn.execute("DROP INDEX ix_zeek_memory_owner")
        elif revision == "current-21":
            remove_context_schema(conn)
        elif revision == "current-20":
            remove_context_schema(conn)
            conn.execute("DROP TABLE zeek_hyper_run_grants")
        elif revision == "current-19":
            remove_purpose_schema(conn)
        elif revision == "current-18":
            remove_profile_schema(conn)
        elif revision == "current-17":
            remove_report_tables(conn)
        elif revision == "current-16":
            remove_report_tables(conn)
            conn.execute("DROP TABLE zeek_hyper_setting_changes")
        elif revision == "current-15":
            remove_report_tables(conn)
            conn.execute("DROP TABLE zeek_hyper_setting_changes")
            conn.execute("DROP TABLE zeek_hyper_source_spans")
        else:
            remove_handoff_tables(conn)
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'zeek_hyper_*'"
        ).fetchall():
            if (
                revision == "current-11"
                or (
                    revision in {"current-12", "current-13"}
                    and name in {"zeek_hyper_plan_edges", "zeek_hyper_plan_outcomes"}
                )
                or (revision == "current-12" and name == "zeek_hyper_target_resolutions")
            ):
                conn.execute(f'DROP TABLE "{name}"')
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num = ?", (revision,))
        conn.commit()
        epoch = conn.execute(
            "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'"
        ).fetchone()[0]
    return settings, data, epoch


async def test_previous_format_upgrades_settings_history_without_inventing_grants(tmp_path):
    settings, data, epoch = await previous_database(tmp_path, "current-16")
    original = data.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (report["source_revision"], report["target_revision"]) == ("current-16", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    with closing(sqlite3.connect(data)) as conn:
        assert conn.execute("SELECT count(*) FROM zeek_hyper_setting_changes").fetchone() == (0,)
        assert conn.execute(
            "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'"
        ).fetchone() == (epoch,)


@pytest.mark.parametrize(("revision", "enabled"), [("current-11", False), ("current-12", True)])
async def test_upgrading_keeps_coordination_disabled_when_the_feature_is_new(
    tmp_path, revision, enabled
):
    from tests.api.test_hyperagent_objectives import ROOT, open_local
    from zeekagent.modules.service.bootstrap import create_app

    settings, data, _ = await previous_database(tmp_path, revision)
    with closing(sqlite3.connect(data)) as db, db:
        db.execute("DELETE FROM zeek_service_meta WHERE key='hyperagent.coordinator_model'")
    await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        state = await http.get(ROOT)
        assert state.status_code == 200
        assert (state.json()["enabled"], state.json()["dispatch_enabled"]) == (enabled, False)


async def test_upgrading_current_20_keeps_existing_data_without_issuing_live_authority(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    service = Connections(settings)
    await service.open()
    try:
        await service.store.aput(
            ("user", "memory"), "original", {"text": "Retain the previous scope"}
        )
    finally:
        await service.close()
    database = settings.data_dir / "zeek.db"
    with closing(sqlite3.connect(database)) as conn:
        remove_context_schema(conn)
        conn.execute("DROP TABLE IF EXISTS zeek_hyper_run_grants")
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-20'")
        conn.commit()
    original = database.read_bytes()
    result = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (result["source_revision"], result["target_revision"]) == ("current-20", "current-25")
    assert (Path(result["original_directory"]) / "zeek.db").read_bytes() == original
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM zeek_hyper_run_grants").fetchone() == (0,)
    reopened = Connections(settings)
    await reopened.open()
    try:
        assert (await reopened.store.aget(("user", "memory"), "original")).value[
            "text"
        ] == "Retain the previous scope"
    finally:
        await reopened.close()


async def test_upgrade_current_21_preserves_the_original_plan_and_records_only_new_model_requests(
    tmp_path,
):
    from tests.api.test_hyperagent_planning import ROOT, accepted, planner, wait_plan

    async with planner(tmp_path) as (_, client, _, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Count the delivered orders.", "orders")
        await asyncio.wait_for(entered.wait(), 8)
        release.set()
        initial = await wait_plan(client, goal, "proposed")
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as conn:
        remove_context_schema(conn)
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-21'")
        conn.commit()
    original = database.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(AppSettings(data_dir=tmp_path)).upgrade)
    assert (report["source_revision"], report["target_revision"]) == ("current-21", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    async with planner(tmp_path) as (_, client, _, entered, release):
        target = f"{ROOT}/objectives/{goal}"
        assert (await client.get(target)).json()["planning"] == initial["planning"]
        assert (await client.get(target + "/context")).json()["items"] == []
        second = await accepted(client, epoch, "Count the returned orders.", "returns")
        await asyncio.wait_for(entered.wait(), 8)
        release.set()
        await wait_plan(client, second, "proposed")
        (receipt,) = (await client.get(f"{ROOT}/objectives/{second}/context")).json()["items"]
        assert receipt["kind"] == "planning" and receipt["source_count"] == 1


@pytest.mark.parametrize("revision", ["current-17", "current-18", "current-19"])
async def test_upgrade_keeps_original_assignments_and_only_historical_reports(
    tmp_path, revision, monkeypatch
):
    from tests.api.test_hyperagent_dispatch import (
        ROOT,
        accepted,
        allow_dispatch,
        dispatch_service,
        register,
        wait_status,
    )
    from tests.api.test_hyperagent_objectives import open_local
    from tests.api.test_hyperagent_receiver_instructions import dispatched
    from tests.integrations.test_models import chat_stream
    from tests.runtime.test_file_tools import tool_stream
    from zeekagent.modules.service.bootstrap import create_app

    project = tmp_path / "catalog"
    replies = iter(["Recorded catalog totals"] if revision != "current-17" else [])

    async def respond(body):
        if summary := next(replies, None):
            return tool_stream([("report_to_coordinator", {"kind": "result", "summary": summary})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect catalog", "workspace_reference": str(project)}],
        main_reply=respond,
    ) as (_, client, *_):
        owner = await register(client, project, "Stra\u00dfe")
        workspace_url = "/api/v1/workspaces/" + owner["id"]
        if revision == "current-19":
            changed = await client.patch(
                workspace_url,
                json={"description": "Historical user purpose", "aliases": ["Catalog"]},
                headers={"If-Match": f'"{owner["version"]}"'},
            )
            assert changed.status_code == 200
        workspace_before = (await client.get(workspace_url)).json()
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{project}".', "source")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        requirements_url = f"{ROOT}/objectives/{goal}/requirements"
        original_requirements = (await client.get(requirements_url)).json()["items"]
        assert original_requirements
        reports_url = f"{ROOT}/tasks/{task['id']}/reports"
        original_reports = (await client.get(reports_url)).json()["items"]
        assert bool(original_reports) == (revision != "current-17")
    database = tmp_path / "zeek.db"
    with closing(sqlite3.connect(database)) as conn, conn:
        if revision == "current-17":
            remove_report_tables(conn)
        elif revision == "current-18":
            remove_profile_schema(conn)
        else:
            remove_purpose_schema(conn)
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num=?", (revision,))
    before = database.read_bytes()
    settings = AppSettings(data_dir=tmp_path)
    result = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert result["source_revision"] == revision and result["target_revision"] == "current-25"
    assert (Path(result["original_directory"]) / "zeek.db").read_bytes() == before
    restored = create_app(settings, start_executor=False)
    async with restored.router.lifespan_context(restored), open_local(restored) as client:
        assert (await client.get(ROOT)).json()["database_epoch"] == epoch
        assert (await client.get(requirements_url)).json()["items"] == original_requirements
        assert (await client.get(f"{ROOT}/tasks/{task['id']}")).json()["run_id"] == task["run_id"]
        assert (await client.get(reports_url)).json()["items"] == original_reports
        workspace = (await client.get(workspace_url)).json()
        assert workspace == workspace_before
        if revision == "current-19":
            assert (
                workspace["aliases"] == ["Catalog"]
                and workspace["description"] == "Historical user purpose"
            )
        else:
            assert not workspace.get("aliases") and not workspace.get("description")
        review = (await client.get(f"{ROOT}/workspaces/{owner['id']}/profile")).json()
        assert not review["suggestions"] and review["verified_source"] is None
        found = (await client.get(f"{ROOT}/workspaces", params={"query": "STRASSE"})).json()[
            "items"
        ]
        assert [row["id"] for row in found] == [workspace["id"]]
    if revision == "current-19":
        from datetime import datetime, timedelta

        from zeekagent.domain import serialization

        clock = datetime.fromisoformat(original_reports[0]["created_at"]) + timedelta(days=8)
        monkeypatch.setattr(serialization, "utc_now", lambda: clock)
        running = create_app(settings)
        async with running.router.lifespan_context(running), open_local(running) as client:
            async with asyncio.timeout(5):
                while True:
                    event = running.state.connections.business.events_committed
                    state = (await client.get(f"{ROOT}/workspaces/{owner['id']}/profile")).json()
                    if state["checked_at"]:
                        break
                    await event.wait()
            assert (
                state["description"] == "Historical user purpose" and state["state"] == "unverified"
            )


async def test_offline_upgrade_retains_original_bytes_epoch_and_memory_and_can_be_retried(
    tmp_path, capsys
):
    settings, data, epoch = await previous_database(tmp_path)
    original = data.read_bytes()
    with pytest.raises(RuntimeError, match="database upgrade"):
        await Connections(settings).open()
    assert data.read_bytes() == original
    command = ["--data-dir", str(settings.data_dir), "upgrade"]
    await asyncio.to_thread(main, command)
    report = json.loads(capsys.readouterr().out)
    assert (report["source_revision"], report["target_revision"]) == ("current-11", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    with closing(sqlite3.connect(data)) as conn:
        assert (
            conn.execute(
                "SELECT value_json FROM zeek_service_meta WHERE key='event_epoch'"
            ).fetchone()[0]
            == epoch
        )
        assert conn.execute("SELECT count(*) FROM zeek_hyper_objectives").fetchone() == (0,)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    await asyncio.to_thread(main, command)
    assert json.loads(capsys.readouterr().out)["changed"] is False
    current = Connections(settings)
    await current.open()
    try:
        saved = await current.saver.aget_tuple({"configurable": {"thread_id": "historical"}})
        assert saved.checkpoint["channel_values"]["evidence"] == b"verified evidence " * 1024
        assert (await current.store.aget(("user", "memory"), "prior")).value == {
            "text": "Before coordination"
        }
        with pytest.raises(ServiceError, match="Stop the service"):
            await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    finally:
        await current.close()


@pytest.mark.parametrize(
    "revision",
    [
        "current-11",
        "current-12",
        "current-13",
        "current-14",
        "current-15",
        "current-16",
        "current-17",
        "current-18",
        "current-19",
        "current-20",
        "current-21",
        "current-22",
        "current-23",
    ],
)
async def test_restoring_a_previous_format_backup_upgrades_only_the_staged_copy(tmp_path, revision):
    settings, data, old_epoch = await previous_database(tmp_path, revision)
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    original = (backup / "zeek.db").read_bytes()
    report = await asyncio.to_thread(maintenance.restore, backup)
    assert (report.report.source_revision, report.report.restored_revision) == (
        revision,
        "current-25",
    )
    assert (backup / "zeek.db").read_bytes() == original
    assert report.report.event_epoch != json.loads(old_epoch)
    with pytest.raises(ServiceError, match="review"):
        await Connections(settings).open()
    await asyncio.to_thread(maintenance.activate, report.report.restore_id, report.review_digest)
    with closing(sqlite3.connect(data)) as conn:
        assert conn.execute("SELECT count(*) FROM zeek_hyper_file_rules").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM zeek_hyper_inputs").fetchone() == (0,)


async def test_offline_upgrade_rejects_a_logically_inconsistent_checkpoint_copy(tmp_path):
    settings, data, _ = await previous_database(tmp_path)
    with closing(sqlite3.connect(data)) as connection:
        changed = connection.execute("UPDATE zeek_checkpoint_payloads SET refs=refs+1")
        assert changed.rowcount > 0
        connection.commit()
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    original = data.read_bytes()
    with pytest.raises(ValueError, match="Checkpoint reference accounting"):
        await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert data.read_bytes() == original
    assert DatabaseMaintenance(settings).status() is None


async def test_version_15_upgrade_recovers_every_original_input_without_inventing_evidence(
    tmp_path,
):
    from tests.api.test_hyperagent_objectives import ROOT, key, open_local
    from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
    from zeekagent.modules.service.bootstrap import create_app

    settings = AppSettings(data_dir=tmp_path)
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(
            client, epoch, "Implement the page.\nExercise the backend.", "earlier"
        )
        await wait_plan(client, goal, "proposed")
        await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("more"),
            json={"database_epoch": epoch, "text": "Keep the receipt."},
        )
        await wait_plan(client, goal, "proposed")
    data = tmp_path / "zeek.db"
    with closing(sqlite3.connect(data)) as conn, conn:
        remove_report_tables(conn)
        conn.execute("DROP TABLE zeek_hyper_setting_changes")
        conn.execute("DROP TABLE zeek_hyper_source_spans")
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-15'")
    original = data.read_bytes()
    with pytest.raises(DatabaseFormatError):
        await Connections(settings).open()
    assert original == data.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (report["source_revision"], report["target_revision"]) == ("current-15", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        assert (await client.get(ROOT)).json()["database_epoch"] == epoch
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [(row["input_revision"], row["text"]) for row in rows] == [
            (1, "Implement the page."),
            (1, "Exercise the backend."),
            (2, "Keep the receipt."),
        ]
        assert all(row["state"] == "unassigned" and not row.get("evidence") for row in rows)


@pytest.mark.parametrize("operation", ["upgrade", "compact"])
async def test_offline_maintenance_preserves_prior_plans_without_registering_historical_work(
    tmp_path, operation
):
    from tests.api.test_hyperagent_objectives import ROOT, open_local
    from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
    from zeekagent.modules.service.bootstrap import create_app

    settings = AppSettings(data_dir=tmp_path)
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Historical objective", "source")
        historic = await wait_plan(client, identity, "proposed")
    data = tmp_path / "zeek.db"
    with closing(sqlite3.connect(data)) as conn:
        remove_handoff_tables(conn)
        conn.execute("DROP TABLE zeek_hyper_plan_edges")
        conn.execute("DROP TABLE zeek_hyper_plan_outcomes")
        conn.execute("DROP TABLE zeek_hyper_target_resolutions")
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-12'")
        conn.commit()
    old = data.read_bytes()
    with pytest.raises(DatabaseFormatError, match="database upgrade"):
        await Connections(settings).open()
    assert data.read_bytes() == old
    maintenance = DatabaseMaintenance(settings)
    report = await asyncio.to_thread(
        maintenance.upgrade if operation == "upgrade" else maintenance.compact
    )
    assert (report["source_revision"], report["target_revision"]) == ("current-12", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == old
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        saved = (await client.get(f"{ROOT}/objectives/{identity}")).json()
        assert saved["title"] == "Historical objective" and saved["work_item_count"] == 0
        assert saved["planning"] == historic["planning"]
        assert (await client.get(f"{ROOT}/objectives/{identity}/target-resolutions")).json()[
            "items"
        ] == []


async def test_startup_offers_no_migration_for_an_incompatible_framework(tmp_path):
    settings, data, _ = await previous_database(tmp_path)
    with closing(sqlite3.connect(data)) as connection:
        connection.execute(
            "UPDATE zeek_service_meta SET value_json=? WHERE key='framework_versions'",
            (json.dumps({"langgraph": "incompatible"}),),
        )
        connection.commit()
    original = data.read_bytes()
    with pytest.raises(DatabaseFormatError, match="framework") as failure:
        await Connections(settings).open()
    assert failure.value.maintenance_action is None
    assert data.read_bytes() == original


async def test_version_14_upgrade_keeps_an_existing_dependency_without_granting_file_access(
    tmp_path,
):
    from tests.api.test_hyperagent_dependencies import link, tasks
    from tests.api.test_hyperagent_dispatch import dispatch_service, register
    from tests.api.test_hyperagent_objectives import ROOT
    from tests.api.test_hyperagent_planning import accepted, wait_plan

    left, right = tmp_path / "first" / "project", tmp_path / "second" / "project"
    plan = [
        {"outcome": name, "workspace_reference": str(path)}
        for name, path in [("Produce", left), ("Receive", right)]
    ]
    async with dispatch_service(tmp_path, plan, dependencies=[link(0, 1, "Prior result")]) as (
        _,
        client,
        *_,
    ):
        await register(client, left)
        await register(client, right)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Work in "{left}" and "{right}".', "previous-format")
        await wait_plan(client, goal, "proposed")
        before = (await tasks(client, goal))["items"]
        assert {x["state"] for x in before} == {"ready", "waiting_dependency"}
    data = tmp_path / "zeek.db"
    with closing(sqlite3.connect(data)) as conn, conn:
        remove_handoff_tables(conn)
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-14'")
    original = data.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(AppSettings(data_dir=tmp_path)).upgrade)
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        assert (await client.get(ROOT)).json()["database_epoch"] == epoch
        assert (await tasks(client, goal))["items"] == before
        assert (
            "file_handoffs"
            not in (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"][0]
        )
        with closing(sqlite3.connect(data)) as conn:
            assert conn.execute("SELECT count(*) FROM zeek_hyper_handoffs").fetchone() == (0,)


async def test_version_13_assigned_work_waits_for_a_checked_plan_after_upgrade(tmp_path):
    from tests.api.test_hyperagent_dependencies import tasks
    from tests.api.test_hyperagent_objectives import ROOT, key
    from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
    from tests.api.test_hyperagent_targets import register

    path = tmp_path / "ledger"
    proposals = [{"outcome": "Prepare ledger report", "workspace_reference": str(path)}]
    request = f'Prepare a report in "{path}".'
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, request, "before-upgrade")
        await wait_plan(client, identity, "proposed")
        (item,) = (await tasks(client, identity))["items"]
    data = tmp_path / "zeek.db"
    with closing(sqlite3.connect(data)) as connection, connection:
        remove_handoff_tables(connection)
        connection.execute("DROP TABLE zeek_hyper_plan_edges")
        connection.execute("DROP TABLE zeek_hyper_plan_outcomes")
        connection.execute("DROP INDEX ix_hyper_items_workspace_page")
        connection.execute("DROP INDEX uq_hyper_requirement_scope")
        connection.execute(
            "UPDATE zeek_hyper_work_items SET dispatch_state='registered', ready_since=NULL"
        )
        connection.execute(
            "UPDATE zeek_jobs SET snapshot_json="
            "json_remove(snapshot_json, '$.result.plan.dependencies') "
            "WHERE kind='hyper_coordination'"
        )
        remove_conversations(connection)
        connection.execute("UPDATE zeek_schema_version SET version_num='current-13'")
    original = data.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(AppSettings(data_dir=tmp_path)).upgrade)
    assert (report["source_revision"], report["target_revision"]) == ("current-13", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        assert (await client.get(ROOT)).json()["database_epoch"] == epoch
        saved = (await client.get(f"{ROOT}/objectives/{identity}")).json()
        assert saved["planning"]["plan"]["proposals"] == proposals
        assert "dependencies" not in saved["planning"]["plan"]
        remembered = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert (remembered["state"], remembered["session_id"], remembered["ready_since"]) == (
            "registered",
            None,
            None,
        )
        assert not (await tasks(client, identity, state="ready"))["items"]
        response = await client.post(
            f"{ROOT}/objectives/{identity}/inputs",
            headers=key("after-upgrade"),
            json={"database_epoch": epoch, "text": request},
        )
        assert response.status_code == 202
        await wait_plan(client, identity, "proposed")
        (current,) = (await tasks(client, identity, state="ready"))["items"]
        assert current["id"] == item["id"] and current["ready_since"]


async def test_current_22_upgrade_keeps_ordinary_memories_out_of_coordination(
    tmp_path,
):
    from tests.api.test_hyperagent_objectives import ROOT, open_local
    from tests.api.test_memories import remember
    from tests.api.test_memory_retrieval import workspace
    from zeekagent.modules.service.bootstrap import create_app

    settings = AppSettings(data_dir=tmp_path / "data")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        space = await workspace(client, tmp_path / "project", "workspace")
        user = (await remember(client, content="Private user cargo fact.", key="user")).json()
        local = (
            await remember(
                client, content="Private workspace cargo fact.", key="project", workspace_id=space
            )
        ).json()
    db = settings.data_dir / "zeek.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("DROP INDEX ix_zeek_memory_owner")
        remove_conversations(conn)
        conn.execute("UPDATE zeek_schema_version SET version_num='current-22'")
        conn.commit()
    original = db.read_bytes()
    report = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (report["source_revision"], report["target_revision"]) == ("current-22", "current-25")
    assert (Path(report["original_directory"]) / "zeek.db").read_bytes() == original
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        for fact in (user, local):
            assert (await client.get("/api/v1/memories/" + fact["id"])).json() == fact
            assert (await client.get(f"{ROOT}/memories/{fact['id']}")).status_code == 404
        assert (await client.get(ROOT + "/memories")).json()["items"] == []
