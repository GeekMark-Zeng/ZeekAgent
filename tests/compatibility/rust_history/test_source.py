"""The offline handoff must reject unsafe copies before interpreting any checkpoints."""

import asyncio
import io
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import ormsgpack
import pytest

from tooling.migration.checkpoint_archive import export_checkpoints
from zeekagent.adapters.storage.internal.persistence.restore_guard import GUARD_KEY
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def cold(tmp_path):
    root = tmp_path / "profile"
    root.mkdir()
    app = create_app(AppSettings(data_dir=root), start_executor=False)
    async with app.router.lifespan_context(app):
        pass
    copy = tmp_path / "snapshot.db"
    with (
        closing(
            sqlite3.connect((root / "zeek.db").as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as source,
        closing(sqlite3.connect(copy)) as destination,
    ):
        source.backup(destination)
    return copy


@pytest.mark.skipif(os.name != "nt", reason="Windows path aliases")
@pytest.mark.parametrize("alias", ["zeek.db.", "zeek.db ", "zeek.db::$DATA"])
def test_live_database_aliases_rejected_before_sqlite_open(tmp_path, alias):
    (tmp_path / "zeek.db").touch()
    with (
        patch.object(sqlite3, "connect", side_effect=AssertionError("opened a live database")),
        pytest.raises(ValueError, match="ambiguous"),
    ):
        export_checkpoints(tmp_path / alias, io.BytesIO())


@pytest.mark.skipif(os.name != "nt", reason="Windows UNC")
def test_network_source_rejected_before_file_probe():
    with (
        patch.object(Path, "is_symlink", side_effect=AssertionError("probed network path")),
        pytest.raises(ValueError, match="local"),
    ):
        export_checkpoints(Path(r"\\offline.invalid\share\stopped.db"), io.BytesIO())


async def test_a_restore_flag_without_its_review_cannot_bypass_reconciliation(cold):
    with closing(sqlite3.connect(cold)) as db, db:
        db.execute(
            "INSERT INTO zeek_service_meta(key,value_json) VALUES(?,?)",
            (GUARD_KEY, json.dumps({"state": "activated"})),
        )
    with pytest.raises(ValueError, match="restore"):
        export_checkpoints(cold, io.BytesIO())


async def test_interrupted_backup_journal_blocks_export(cold):
    await asyncio.to_thread(Path(str(cold) + "-wal").touch)
    with pytest.raises(ValueError, match="closed"):
        export_checkpoints(cold, io.BytesIO())


async def test_unknown_extension_cannot_instantiate_a_python_object(cold):
    value = ormsgpack.Ext(2, ormsgpack.packb(["future.module", "UnknownClass", {}]))
    with closing(sqlite3.connect(cold)) as db, db:
        db.execute(
            "INSERT INTO checkpoints"
            "(thread_id,checkpoint_ns,checkpoint_id,type,checkpoint,metadata) "
            "VALUES('thread','','point','msgpack',?,?)",
            (ormsgpack.packb({"unexpected": value}), b"{}"),
        )
    with pytest.raises(ValueError, match="Unsupported or damaged checkpoint point"):
        export_checkpoints(cold, io.BytesIO())


@pytest.mark.parametrize(
    "malformed",
    [
        bytes.fromhex("82a16101a16102"),
        bytes.fromhex("0102"),
        ormsgpack.packb(
            ormsgpack.Ext(
                2, ormsgpack.packb(["langgraph.types", "Interrupt", {}]) + bytes.fromhex("01")
            )
        ),
    ],
    ids=["duplicate-key", "trailing-object", "inside-extension"],
)
async def test_ambiguous_messagepack_cannot_turn_into_valid_state(cold, malformed):
    with closing(sqlite3.connect(cold)) as db, db:
        db.execute(
            "INSERT INTO checkpoints"
            "(thread_id,checkpoint_ns,checkpoint_id,type,checkpoint,metadata) "
            "VALUES('thread','','point','msgpack',?,?)",
            (malformed, b"{}"),
        )
    with pytest.raises(ValueError, match="Unsupported or damaged checkpoint point"):
        export_checkpoints(cold, io.BytesIO())
