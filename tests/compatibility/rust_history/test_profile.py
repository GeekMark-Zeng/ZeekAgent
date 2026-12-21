"""Historical revisions use original offline maintenance on a disposable copy."""

import asyncio
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from tests.persistence.test_coordination_upgrade import previous_database
from tooling.migration.profile_export import export_profile
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.database_schema import PREVIOUS_FRAMEWORK
from zeekagent.config import AppSettings


async def _seed(directory):
    conn = Connections(AppSettings(data_dir=directory))
    await conn.open()
    try:
        await conn.store.aput(("user", "memory"), "entry", {"text": "Stored before conversion."})
        head = await conn.saver.aput(
            {"configurable": {"thread_id": "before", "checkpoint_ns": ""}},
            empty_checkpoint(),
            {"source": "loop", "step": 0, "parents": {}},
            {},
        )
        await conn.saver.aput_writes(head, [("text", "retained")], "original")
    finally:
        await conn.close()


def _copy(tmp_path, version):
    if version < 24:
        _, database, _ = asyncio.run(previous_database(tmp_path, f"current-{max(version, 11)}"))
    else:
        asyncio.run(_seed(tmp_path / "data"))
        database = tmp_path / "data" / "zeek.db"
    source = tmp_path / "source.db"
    shutil.copyfile(database, source)
    with closing(sqlite3.connect(source)) as db, db:
        if version == 10:
            from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
                STORAGE_TYPE,
            )

            # current-10 precedes the compressed checkpoint storage adapter.
            assert db.execute("SELECT count(*) FROM writes").fetchone()[0] == 0
            import ormsgpack

            for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND "
                "(name LIKE 'checkpoint_%' OR name LIKE 'zeek_checkpoints_%'"
                " OR name LIKE 'zeek_writes_%')"
            ).fetchall():
                db.execute(f'DROP TRIGGER "{name}"')
            assert db.execute("SELECT count(*) FROM checkpoints").fetchone() == (1,)
            for part in ("parts", "chunks", "payloads"):
                db.execute(f"DROP TABLE zeek_checkpoint_{part}")
            value = empty_checkpoint()
            old_id = db.execute("SELECT checkpoint_id FROM checkpoints").fetchone()[0]
            value["id"] = old_id
            db.execute(
                "UPDATE checkpoints SET type='msgpack', checkpoint=?", (ormsgpack.packb(value),)
            )
            assert db.execute(
                "SELECT count(*) FROM checkpoints WHERE type=?", (STORAGE_TYPE,)
            ).fetchone() == (0,)
        if version == 24:
            db.execute("DROP TABLE zeek_hyper_conversation_turns")
        if version in (24, 25):
            db.execute("ALTER TABLE writes DROP COLUMN task_path")
            db.execute(
                "UPDATE zeek_service_meta SET value_json=? WHERE key='framework_versions'",
                (json.dumps(PREVIOUS_FRAMEWORK),),
            )
        db.execute("UPDATE zeek_schema_version SET version_num=?", (f"current-{version}",))
    (tmp_path / "assets").mkdir()
    return source


@pytest.mark.parametrize("revision", range(10, 27))
def test_copy_revisions_keep_original_bytes_and_history(tmp_path, revision):
    source = _copy(tmp_path, revision)
    prior = source.read_bytes()
    destination = tmp_path / "package"
    digest = export_profile(source, tmp_path / "assets", destination)
    raw = (destination / "manifest.json").read_bytes()
    report = json.loads(raw)
    expected = ["compact"] if revision == 10 else ["backup", "upgrade"] if revision < 26 else []
    assert report["maintenance"] == expected
    assert report["source_revision"] == f"current-{revision}"
    assert report["target_revision"] == "current-26"
    assert report["source_sha256"] == hashlib.sha256(prior).hexdigest()
    assert hashlib.sha256(raw).hexdigest() == digest
    assert source.read_bytes() == prior
    assert report["graph"]["counts"]["checkpoint"] == 1
    assert report["entities"]["counts"]["store"] == 1
    assert b"event_signing_key" not in (destination / "entities.ndjson").read_bytes()


@pytest.mark.parametrize("revision", [9, 27])
def test_unsupported_revision_never_publishes_a_partial_directory(tmp_path, revision):
    source = _copy(tmp_path, 26)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE zeek_schema_version SET version_num=?", (f"current-{revision}",))
    with pytest.raises(ValueError):
        export_profile(source, tmp_path / "assets", tmp_path / "package")
    assert not (tmp_path / "package").exists()


def test_live_profile_is_not_an_asset_directory(tmp_path):
    source = _copy(tmp_path, 26)
    with pytest.raises(ValueError, match="data-only"):
        export_profile(source, tmp_path / "data", tmp_path / "package")


def test_inline_provider_key_is_never_copied_to_the_handoff(tmp_path):
    source = _copy(tmp_path, 26)
    (tmp_path / "assets" / "config.yaml").write_text(
        "providers:\n  demo:\n    api_key: synthetic\n", "utf-8"
    )
    with pytest.raises(ValueError, match="inline secrets"):
        export_profile(source, tmp_path / "assets", tmp_path / "package")
    assert not (tmp_path / "package").exists()


def test_mcp_configuration_keeps_environment_references_opaque(tmp_path):
    source = _copy(tmp_path, 26)
    config = {
        "mcpServers": {
            "example": {
                "url": "https://example.invalid/mcp",
                "headers": {"Authorization": "Bearer \u0024{MY_TOKEN}"},
            }
        }
    }
    raw = json.dumps(config).encode()
    (tmp_path / "assets" / "mcp.json").write_bytes(raw)
    output = tmp_path / "package"
    export_profile(source, tmp_path / "assets", output)
    entry = json.loads((output / "manifest.json").read_bytes())["files"]["mcp.json"]
    assert (output / "objects" / entry["sha256"]).read_bytes() == raw


@pytest.mark.parametrize(
    ("name", "value"),
    [
        (
            "mcp.json",
            {
                "mcpServers": {
                    "example": {"url": "https://example.invalid", "headers": {"X-API-Key": "demo"}}
                }
            },
        ),
        (
            "mcp.json",
            {"mcpServers": {"example": {"command": "python", "env": {"EXAMPLE": "demo"}}}},
        ),
        ("agents/example.yaml", {"custom": {"private_key": "demo"}}),
    ],
)
def test_secret_in_a_resource_blocks_the_whole_handoff(tmp_path, name, value):
    source = _copy(tmp_path, 26)
    config = tmp_path / "assets" / name
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps(value), "utf-8")
    with pytest.raises(ValueError, match="inline secrets"):
        export_profile(source, tmp_path / "assets", tmp_path / "package")
    assert not (tmp_path / "package").exists()
