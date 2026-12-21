"""Working-copy visibility across the actual process and SQLite commit boundary."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import begin, local_model, native_client, provider, resource

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Build the native Windows service first.",
)


def test_baseline_excludes_service_state_and_preserves_exact_bytes_across_restart(tmp_path):
    project = tmp_path / "project"
    private = project / ".zeek"
    private.mkdir(parents=True)
    (private / "config.yaml").write_text("settings: {}\n# internal\n", encoding="utf8")
    (project / ".env").write_text("private", encoding="utf8")
    (project / "readme.md").write_bytes(b"first\r\n")
    directory = tmp_path / "data"
    answer = {
        "choices": [{"message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}]
    }
    with local_model(lambda *_: answer) as (endpoint, _):
        with native_client(directory) as client:
            provider(client, endpoint)
            started = begin(client, "Confirm receipt.", project)
            assert_design_schema("SessionStarted", started)
            copy_id = started["session"]["working_copy_id"]
            path = f"/working-copies/{copy_id}"
            baseline = resource(client, path, ("ready", "failed"))
            assert_design_schema("WorkingCopy", baseline)
            assert baseline["status"] == "ready", baseline.get("diagnostics")
            assert resource(client, f"/jobs/{baseline['job_id']}")["status"] == "succeeded"
        (project / "readme.md").write_text("second", encoding="utf8")
        with native_client(directory) as client:
            assert resource(client, path)["base_snapshot_id"] == baseline["base_snapshot_id"]
    with closing(
        sqlite3.connect((directory / "native.sqlite3").as_uri() + "?mode=ro", uri=True)
    ) as db:
        raw = db.execute(
            "SELECT snapshot_json FROM zeek_snapshots WHERE id=?", (baseline["base_snapshot_id"],)
        ).fetchone()
        assert raw
        metadata = json.loads(raw[0])
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    digest = metadata["manifest"]["digest"]
    data = (directory / "blobs" / digest[7:]).read_bytes()
    assert "sha256:" + hashlib.sha256(data).hexdigest() == digest
    files = json.loads(data)["files"]
    assert [item["path"] for item in files] == ["readme.md"]
    assert files[0]["digest"] == "sha256:" + hashlib.sha256(b"first\r\n").hexdigest()
