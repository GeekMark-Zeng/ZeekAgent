"""Transfer one verified workspace edit and continue the conversation in each legacy layout."""

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from tests.compatibility import native_service
from tests.compatibility.native_service import (
    API,
    SUFFIX,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.rust_history.business import (
    AFTER,
    BEFORE,
    DELIVERY,
    HANDBOOK,
    REQUEST,
    capture,
)
from tests.compatibility.rust_history.current26 import stopped_copy
from tests.compatibility.rust_history.cutover import prepare_arguments
from tests.compatibility.rust_history.revision_layout import historical_copy
from tests.compatibility.rust_history.test_coordination import migrate
from tests.compatibility.test_native_runtime import FINAL, response
from tooling.migration.profile_export import export_profile

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Requires the native Windows service, migration CLI and legacy Python environment.",
)

FOLLOW_UP = "Which label did you record earlier? Answer only from the conversation."
REPLY = "The previously recorded label was indigo."
INDEPENDENT = b"Independent later change.\n"


def checksum(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def transfer(root, old, revision):
    source = historical_copy(old, revision)
    original = checksum(source)
    backup = stopped_copy(source)
    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        points = db.execute("SELECT count(*) FROM checkpoints").fetchone()[0]
        writes = db.execute("SELECT count(*) FROM writes").fetchone()[0]
    assets = root / "assets"
    assets.mkdir()
    shutil.copyfile(old.profile / "config.yaml", assets / "config.yaml")
    shutil.copytree(old.profile / "blobs", assets / "blobs")
    package, target = root / "package", root / "converted"
    digest = export_profile(backup, assets, package)
    manifest = json.loads((package / "manifest.json").read_bytes())
    expected = ["compact"] if revision == 10 else ["backup", "upgrade"] if revision < 26 else []
    assert manifest["maintenance"] == expected
    assert manifest["source_revision"] == f"current-{revision}"
    assert manifest["source_sha256"] == original == checksum(backup)
    assert manifest["target_revision"] == "current-26"
    counts = manifest["graph"]["counts"]
    assert counts["checkpoint"] == points >= len(old.checkpoints) > 1
    assert counts["write"] == writes > 0 and counts["operation"] == len(old.operations) == 1
    result = migrate(target, "import", "--package", package, "--manifest-sha256", digest)
    review = result["review"]
    assert result["stage"] == "review" and not review["blockers"]
    assert review["source_revision"] == f"current-{revision}"
    assert review["graph"] == counts and review["checkpoints"] == len(old.checkpoints)
    binding = migrate(
        target,
        "cutover-prepare",
        *prepare_arguments(
            old.profile,
            backup,
            native_service.BIN / f"zeekagent-server{SUFFIX}",
            result["review_sha256"],
        ),
    )
    assert binding["stage"] == "prepared"
    identity = binding["binding_sha256"]
    assert migrate(target, "cutover-verify", "--binding-sha256", identity)["stage"] == "verified"
    assert migrate(target, "cutover-activate", "--binding-sha256", identity)["stage"] == "active"
    return target, original, backup


def acceptance(run):
    (phase,) = [item for item in run["phases"] if item["phase"] == "verify"]
    assert phase["status"] == "completed"
    receipt = phase["details"]["reports"]["acceptance"]
    assert receipt["report"]["status"] == "passed"
    assert receipt["report"]["dependency_paths"] == [HANDBOOK]
    return receipt


def assert_history(client, old):
    session = "/sessions/" + old.session["id"]
    history = "/runs/" + old.run["id"]
    (workspace,) = resource(client, "/workspaces")["items"]
    assert workspace["id"] == old.session["workspace_id"]
    assert os.path.samefile(workspace["root_path"], old.project)
    current = resource(client, session)
    for key in ("id", "workspace_id", "working_copy_id", "title", "model_ref", "permission_level"):
        assert current[key] == old.session[key]
    (development,) = resource(client, session + "/developments")["items"]
    assert development["id"] == old.run["development_id"] and development["status"] == "completed"
    run = resource(client, history)
    for key in ("id", "session_id", "development_id", "generation", "status", "checkpoint_ref"):
        assert run[key] == old.run[key]
    assert acceptance(run) == acceptance(old.run)
    messages = resource(client, session + "/messages")["items"]
    assert [(m["id"], m["role"], m["content_digest"]) for m in messages] == [
        (m["id"], m["role"], m["content_digest"]) for m in old.messages
    ]
    checkpoints = resource(client, session + "/checkpoints")["items"]
    for point, prior in zip(checkpoints, old.checkpoints, strict=True):
        for key in ("checkpoint_ref", "source_run_id", "generation", "turn_number", "superstep"):
            assert point[key] == prior[key]
        assert datetime.fromisoformat(point["saved_at"]) == datetime.fromisoformat(
            prior["saved_at"]
        )
    assert resource(client, history + "/operations")["items"] == old.operations
    changes = resource(client, history + "/changes")
    assert changes["unknown_operations"] == changes["active_operations"] == 0
    assert changes["total"] == old.changes["total"] == 1
    (file,) = changes["files"]
    (prior,) = old.changes["files"]
    for key in set(file) | set(prior):
        assert file.get(key) == prior.get(key), key
    diff = resource(client, history + "/change-diff?path=" + HANDBOOK)
    for key in set(diff) | set(old.diff):
        assert diff.get(key) == old.diff.get(key), key
    assert diff["diff"].endswith("-" + BEFORE + "+" + AFTER)
    for side, expected in [("before", BEFORE), ("after", AFTER)]:
        artifact = diff[f"{side}_artifact_id"]
        assert artifact == prior[f"{side}_artifact_id"]
        data = client.get(f"{API}/artifacts/{artifact}/content").raise_for_status().content
        assert data == expected.encode()


def follow(client, old, calls):
    path = "/sessions/" + old.session["id"]
    turn = post(
        client,
        path + "/turns",
        {
            "development_action": "new",
            "harness_mode": "standard",
            "input": {"content_blocks": [{"type": "text", "text": FOLLOW_UP}]},
        },
        status=202,
    )
    run_path = "/runs/" + turn["run_id"]
    final = resource(client, run_path, FINAL)
    assert final["status"] == "succeeded", final.get("reason")
    assert (
        final["session_id"] == old.session["id"]
        and final["development_id"] != old.run["development_id"]
    )
    (model,) = calls
    assert model[:2] == ("POST", "/v1/chat/completions")
    assert model[2]["model"] == old.model
    visible = [m for m in model[2]["messages"] if m["role"] in {"user", "assistant", "tool"}]
    assert [m["role"] for m in visible] == ["user", "assistant", "user"]
    for message, expected in zip(visible, [REQUEST, DELIVERY, FOLLOW_UP], strict=True):
        assert expected in str(message["content"])
    (op,) = resource(client, run_path + "/operations")["items"]
    assert op["normalized_action"]["tool"] == "model_request" and op["status"] == "succeeded"
    assert resource(client, run_path + "/changes")["total"] == 0
    assert resource(client, f"/runs/{old.run['id']}/operations")["items"] == old.operations
    assert REPLY in str(resource(client, path + "/messages")["items"][-1]["content_blocks"])


@pytest.mark.parametrize("revision", range(10, 27), ids=lambda n: f"current-{n}")
def test_completed_edit_survives_conversion_and_a_new_turn(tmp_path, revision):
    with local_model(lambda *_: response(REPLY)) as (endpoint, calls):
        old = asyncio.run(capture(tmp_path, endpoint, revision))
        assert old.operations[0]["normalized_action"]["tool"] == "write_file"
        assert old.operations[0]["status"] == "succeeded"
        target, original, backup = transfer(tmp_path, old, revision)
        # A live file is neither historical evidence nor an invitation to replay
        # the original edit. Change it after activation and before the first read.
        handbook = old.project / HANDBOOK
        handbook.write_bytes(INDEPENDENT)
        stamp = handbook.stat().st_mtime_ns
        with native_client(target) as client:
            assert_history(client, old)
        assert not calls and migrate(target, "cutover-status")["first_effect"] is None
        with native_client(target) as client:
            follow(client, old, calls)
        assert handbook.read_bytes() == INDEPENDENT and handbook.stat().st_mtime_ns == stamp
        assert checksum(old.profile / "zeek.db") == original == checksum(backup)
