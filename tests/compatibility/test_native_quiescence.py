"""A clean stop must leave a self-contained database for offline operations."""

import os
import sqlite3
from contextlib import closing

import pytest

from tests.compatibility.native_service import native_client, post, resource


@pytest.mark.skipif(os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires built native server.")
def test_shutdown_after_reads_leaves_an_independently_readable_backup_source(tmp_path):
    directory = tmp_path / "profile"
    project = tmp_path / "project"
    project.mkdir()
    with native_client(directory) as client:
        workspace = post(client, "/workspaces", {"root_path": str(project)})
        assert resource(client, "/workspaces/" + workspace["id"])["id"] == workspace["id"]
    wal = directory / "native.sqlite3-wal"
    assert not wal.exists() or wal.stat().st_size == 0
    frozen = (directory / "native.sqlite3").as_uri() + "?immutable=1&mode=ro"
    with closing(sqlite3.connect(frozen, uri=True)) as db:
        assert db.execute("SELECT id FROM zeek_workspaces").fetchall() == [(workspace["id"],)]
