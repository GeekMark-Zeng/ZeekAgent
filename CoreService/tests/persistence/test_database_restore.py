"""Offline restoration verifies native data and recovers interrupted file replacement."""

import asyncio
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.graph import END, START, StateGraph

from zeekagent.config import AppSettings
from zeekagent.database_cli import main
from zeekagent.domain.database_restore import RestoreJournal
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.internal.persistence.backups import create_backup
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.restore_files import (
    DATABASE_FILES,
    validate_backup,
)
from zeekagent.modules.storage.internal.persistence.restore_guard import JOURNAL_NAME


@pytest.fixture
async def backup(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    connections = Connections(settings)
    await connections.open()
    try:
        await connections.store.aput(("user", "facts"), "retained", {"text": "Keep this fact."})
        graph = StateGraph(dict)
        graph.add_node("answer", lambda state: {"answer": state["question"] + " answered"})
        graph.add_edge(START, "answer")
        graph.add_edge("answer", END)
        await graph.compile(checkpointer=connections.saver).ainvoke(
            {"question": "Retained"}, {"configurable": {"thread_id": "native"}}
        )
        saved = await connections.saver.aget_tuple({"configurable": {"thread_id": "native"}})
    finally:
        await connections.close()
    maintenance = DatabaseMaintenance(settings)
    source = await asyncio.to_thread(maintenance.backup)
    return maintenance, source, saved


async def test_restore_preserves_native_store_and_checkpoints_behind_explicit_activation(backup):
    maintenance, source, saved = backup
    manifest = maintenance.validate(source)
    assert manifest.data_directory == str(maintenance.directory)
    config = maintenance.directory / "config.yaml"
    config.write_text("current configuration", encoding="utf-8")
    restored = await asyncio.to_thread(maintenance.restore, source)
    assert restored.state == "awaiting_review"
    assert restored.report.database_only is True
    assert config.read_text(encoding="utf-8") == "current configuration"
    blocked = Connections(maintenance.settings)
    with pytest.raises(ServiceError) as error:
        await blocked.open()
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert blocked.engine is None
    for identifier, digest in [
        ("restore_changed", restored.review_digest),
        (restored.report.restore_id, "sha256:" + "0" * 64),
    ]:
        with pytest.raises(ValueError, match="identity or review digest"):
            maintenance.activate(identifier, digest)
    activated = maintenance.activate(restored.report.restore_id, restored.review_digest)
    assert activated.state == "activated"
    assert maintenance.activate(restored.report.restore_id, restored.review_digest) == activated
    reopened = Connections(maintenance.settings)
    await reopened.open()
    try:
        fact = await reopened.store.aget(("user", "facts"), "retained")
        assert fact.value == {"text": "Keep this fact."}
        actual = await reopened.saver.aget_tuple(saved.config)
        assert actual.checkpoint == saved.checkpoint
        assert actual.metadata == saved.metadata
    finally:
        await reopened.close()
    assert not list(maintenance.directory.glob(".restore_*"))
    assert (Path(restored.report.rescue_directory) / "zeek.db").is_file()


async def test_running_service_excludes_offline_mutations(backup):
    maintenance, source, _ = backup
    connections = Connections(maintenance.settings)
    await connections.open()
    try:
        for command, args in [
            (maintenance.backup, ()),
            (maintenance.restore, (source,)),
            (maintenance.activate, ("restore_x", "sha256:x")),
            (maintenance.recover, ("finish",)),
        ]:
            with pytest.raises(ServiceError) as error:
                await asyncio.to_thread(command, *args)
            assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
        assert connections.engine is not None
        assert not (maintenance.directory / JOURNAL_NAME).exists()
    finally:
        await connections.close()


def replace_manifest(source, **changes):
    path = source / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.update(changes)
    path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.parametrize(
    "damage", ["hash", "sqlite", "revision", "newer", "foreign_key", "sidecar", "origin"]
)
async def test_invalid_backup_never_changes_the_live_database(backup, damage):
    maintenance, source, _ = backup
    database = source / "zeek.db"
    before = (maintenance.directory / "zeek.db").read_bytes()
    if damage == "hash":
        replace_manifest(source, database_sha256="0" * 64)
    elif damage == "sqlite":
        database.write_bytes(b"Corrupt SQLite database")
    elif damage == "revision":
        replace_manifest(source, application_revision="mismatched")
    elif damage == "origin":
        replace_manifest(source, data_directory=str(maintenance.directory.parent / "other"))
    elif damage == "sidecar":
        (source / "zeek.db-wal").write_bytes(b"not a sealed backup")
    else:
        with closing(sqlite3.connect(database)) as connection:
            if damage == "newer":
                connection.execute("UPDATE zeek_schema_version SET version_num='future_schema'")
                replace_manifest(source, application_revision="future_schema")
            else:
                connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
                connection.execute("CREATE TABLE child (owner INTEGER REFERENCES parent(id))")
                connection.execute("INSERT INTO child VALUES (999)")
            connection.commit()
    if damage in {"sqlite", "newer", "foreign_key"}:
        replace_manifest(source, database_sha256=hashlib.sha256(database.read_bytes()).hexdigest())
    with pytest.raises((ValueError, sqlite3.Error, RuntimeError)):
        await asyncio.to_thread(maintenance.restore, source)
    assert (maintenance.directory / "zeek.db").read_bytes() == before
    assert not (maintenance.directory / JOURNAL_NAME).exists()
    assert not list(maintenance.directory.glob(".restore_*"))


@pytest.mark.parametrize("shared", ["backup", "live"])
async def test_restore_rejects_shared_database_files(backup, tmp_path, shared):
    maintenance, source, _ = backup
    path = (source if shared == "backup" else maintenance.directory) / "zeek.db"
    alias = tmp_path / "shared.db"
    os.link(path, alias)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="unshared regular files"):
        await asyncio.to_thread(maintenance.restore, source)
    assert alias.read_bytes() == before
    assert not (maintenance.directory / JOURNAL_NAME).exists()


@pytest.mark.parametrize("point", ["before_replace", "after_replace"])
@pytest.mark.parametrize("action", ["finish", "rollback"])
async def test_interrupted_restore_blocks_startup_and_can_finish_or_restore_raw_files(
    backup, monkeypatch, point, action
):
    maintenance, source, _ = backup
    directory = maintenance.directory
    # A stopped, corrupt database must remain recoverable as an exact raw file set.
    original = {name: ("original " + name).encode() for name in DATABASE_FILES}
    for name, body in original.items():
        (directory / name).write_bytes(body)
    replace = os.replace
    fired = False

    def interrupt(source_path, target_path):
        nonlocal fired
        if Path(target_path) == directory / "zeek.db" and not fired:
            fired = True
            if point == "after_replace":
                replace(source_path, target_path)
            raise OSError("Simulated interruption during file replacement")
        return replace(source_path, target_path)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(OSError, match="Simulated interruption"):
        await asyncio.to_thread(maintenance.restore, source)
    journal = maintenance.status()
    assert isinstance(journal, RestoreJournal)
    blocked = Connections(maintenance.settings)
    with pytest.raises(ServiceError, match="interrupted"):
        await blocked.open()
    assert blocked.engine is None
    result = maintenance.recover(action)
    assert not (directory / JOURNAL_NAME).exists()
    assert not list(directory.glob(".restore_*"))
    if action == "rollback":
        assert result is None
        assert {name: (directory / name).read_bytes() for name in DATABASE_FILES} == original
    else:
        assert result.state == "awaiting_review"
        assert result.report.restore_id == journal.restore_id
        assert not any((directory / name).exists() for name in DATABASE_FILES[1:])


async def test_cli_emits_review_bound_reports_and_redacts_invalid_manifest(backup, capsys):
    maintenance, source, _ = backup
    prefix = ["--data-dir", str(maintenance.directory)]
    await asyncio.to_thread(main, [*prefix, "restore", str(source)])
    report = json.loads(capsys.readouterr().out)
    main([*prefix, "status"])
    assert json.loads(capsys.readouterr().out) == report
    main(
        [
            *prefix,
            "activate",
            "--restore-id",
            report["report"]["restore_id"],
            "--review-digest",
            report["review_digest"],
        ]
    )
    assert json.loads(capsys.readouterr().out)["state"] == "activated"
    (source / "manifest.json").write_text('{"secret": "do not print"}', encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        main([*prefix, "validate", str(source)])
    assert error.value.code == 1
    output = capsys.readouterr()
    assert not output.out
    assert "Database maintenance failed" in output.err
    assert "do not print" not in output.err


async def test_noncurrent_backup_is_rejected_without_replacing_live_database(tmp_path):
    directory = tmp_path / "data"
    directory.mkdir()
    database = directory / "zeek.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE previous_data (value TEXT)")
        connection.execute("INSERT INTO previous_data VALUES ('retained content')")
        connection.commit()
    source = await create_backup(database, "unsupported")
    before = database.read_bytes()
    maintenance = DatabaseMaintenance(AppSettings(data_dir=directory))
    with pytest.raises((ValueError, RuntimeError)):
        await asyncio.to_thread(maintenance.restore, source)
    assert database.read_bytes() == before
    assert not (directory / JOURNAL_NAME).exists()


@pytest.mark.parametrize("damaged", ["stage", "rescue", "journal"])
async def test_damaged_recovery_inputs_keep_the_restore_guard_and_live_file(
    backup, monkeypatch, damaged
):
    maintenance, source, _ = backup
    original = os.replace

    def interrupt(source_path, target_path):
        if Path(target_path) == maintenance.directory / "zeek.db":
            raise OSError("Simulated interruption")
        return original(source_path, target_path)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(OSError, match="Simulated interruption"):
        await asyncio.to_thread(maintenance.restore, source)
    monkeypatch.setattr(os, "replace", original)
    journal = maintenance.status()
    before = (maintenance.directory / "zeek.db").read_bytes()
    if damaged == "stage":
        target = maintenance.directory / ("." + journal.restore_id) / "zeek.db"
    elif damaged == "rescue":
        target = (
            maintenance.directory
            / ("rescue_" + journal.restore_id.removeprefix("restore_"))
            / "zeek.db"
        )
    else:
        target = maintenance.directory / JOURNAL_NAME
    target.write_bytes(b"Corrupted recovery input")
    with pytest.raises(ValueError):
        maintenance.recover("finish")
    assert (maintenance.directory / "zeek.db").read_bytes() == before
    assert (maintenance.directory / JOURNAL_NAME).exists()
    with pytest.raises(ServiceError, match="interrupted"):
        await Connections(maintenance.settings).open()


async def test_backup_changed_after_validation_cannot_reach_the_live_database(backup, monkeypatch):
    maintenance, source, _ = backup
    before = (maintenance.directory / "zeek.db").read_bytes()

    def replace_after_validation(path):
        manifest = validate_backup(path)
        with closing(sqlite3.connect(path / "zeek.db")) as connection:
            connection.execute("CREATE TABLE unexpected_after_validation (value TEXT)")
            connection.commit()
        return manifest

    monkeypatch.setattr(
        "zeekagent.modules.service.internal.application.database_maintenance.validate_backup",
        replace_after_validation,
    )
    with pytest.raises(ValueError, match="changed after validation"):
        await asyncio.to_thread(maintenance.restore, source)
    assert (maintenance.directory / "zeek.db").read_bytes() == before
    assert not (maintenance.directory / JOURNAL_NAME).exists()


@pytest.mark.parametrize("entrypoint", ["service", "cli"])
async def test_restore_keeps_a_local_commit_made_after_the_original_was_copied(
    backup, monkeypatch, capsys, entrypoint
):
    from zeekagent.database_cli import main
    from zeekagent.modules.service.internal.application import database_maintenance

    maintenance, source, _ = backup
    live = maintenance.directory / "zeek.db"
    rescue = database_maintenance.rescue_files

    def concurrent_commit(directory, target):
        previous = rescue(directory, target)
        with closing(sqlite3.connect(live)) as connection:
            connection.execute("CREATE TABLE locally_committed (value TEXT)")
            connection.execute("INSERT INTO locally_committed VALUES ('newer local record')")
            connection.commit()
        return previous

    monkeypatch.setattr(database_maintenance, "rescue_files", concurrent_commit)
    if entrypoint == "service":
        with pytest.raises(ValueError, match="original database changed during restore"):
            await asyncio.to_thread(maintenance.restore, source)
    else:
        with pytest.raises(SystemExit) as exit_code:
            await asyncio.to_thread(
                main, ["--data-dir", str(maintenance.directory), "restore", str(source)]
            )
        assert exit_code.value.code == 1
        stderr = capsys.readouterr().err
        assert "original database changed during restore" in stderr
        copies = list(maintenance.directory.glob("rescue_*"))
        assert len(copies) == 1 and str(copies[0]) in stderr
    with closing(sqlite3.connect(live)) as connection:
        assert connection.execute("SELECT value FROM locally_committed").fetchall() == [
            ("newer local record",)
        ]
    assert maintenance.status() is None
