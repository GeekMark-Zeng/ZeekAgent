"""Run the old and new writers sequentially against an isolated, synthetic Studio home."""

import asyncio
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import httpx2
import pytest

from tests.compatibility import native_service
from tests.compatibility.native_service import native_client, post, resource
from tests.compatibility.rust_history.cutover import prepare_arguments
from tests.compatibility.rust_history.test_native_resume import Transfer
from tests.compatibility.rust_history.test_native_resume import pytestmark as native_only
from tooling.migration.profile_export import export_profile
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app

pytestmark = native_only


async def accepted_by_old_service(source, project):
    async def reject(_request):
        raise AssertionError("No model request is part of this offline migration.")

    project.mkdir()
    app = create_app(AppSettings(data_dir=source), model_transport=httpx2.MockTransport(reject))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        response = await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(project)},
            headers={"Idempotency-Key": "after-rollback"},
        )
        assert response.status_code == 201
        return response.json()["id"]


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@pytest.mark.parametrize("project", ["after-rollback", "core-dev.retired"])
def test_the_second_migration_keeps_work_accepted_after_a_verified_rollback(tmp_path, project):
    home = tmp_path / "synthetic"
    script = Path(__file__).with_name("profile.py")
    subprocess.run([sys.executable, "-I", "-B", script, home, "cutover"], check=True, timeout=90)
    source = home / "core-dev"
    (home / "profile").rename(source)
    target = home / "core-dev.native"
    original_copy = home / "cold.db"
    initial = fingerprint(original_copy)
    command = Transfer(home).command
    candidate = ("--target", target)

    def switch(package, backup, manifest):
        review = command("import", *candidate, "--package", package, "--manifest-sha256", manifest)
        assert review["stage"] == "review" and not review["review"]["blockers"]
        arguments = prepare_arguments(
            source, backup, native_service.BIN / "zeekagent-server.exe", review["review_sha256"]
        )
        pair = command("cutover-prepare", *candidate, *arguments)
        token = ("--binding-sha256", pair["binding_sha256"])
        assert command("cutover-verify", *candidate, *token)["stage"] == "verified"
        assert command("cutover-activate", *candidate, *token)["stage"] == "active"
        return token

    first = switch(home / "package", original_copy, (home / "transfer.sha256").read_text("ascii"))
    assert command("cutover-rollback", *candidate, *first)["stage"] == "retired"
    retained = fingerprint(target / "native.sqlite3")
    added = asyncio.run(accepted_by_old_service(source, home / project))
    backup = home / "second.db"
    package = home / "second-package"
    shutil.copyfile(source / "zeek.db", backup)
    current = fingerprint(backup)
    assert current != initial
    manifest = export_profile(backup, home / "assets", package)
    inputs = ("--package", package, "--manifest-sha256", manifest)
    command("import", *candidate, *inputs, rejected=True)
    request = ("cutover-archive", *candidate, *first, "--backup-copy", backup, *inputs)
    if project == "core-dev.retired":
        before = set((home / project).iterdir())
        command(*request, rejected=True)
        assert set((home / project).iterdir()) == before
        assert fingerprint(target / "native.sqlite3") == retained
        assert not (source / "restore.pending.json").exists()
        return
    proof = command(*request)
    assert proof["stage"] == "archived" and proof["manifest_sha256"] == manifest
    assert command(*request) == proof
    archived = home / "core-dev.retired" / first[1]
    assert fingerprint(archived / "native.sqlite3") == retained
    assert not target.exists() and not (source / "restore.pending.json").exists()
    second = switch(package, backup, manifest)
    assert first != second
    command(*request, rejected=True)
    with native_client(source) as client:
        assert resource(client, f"/workspaces/{added}")["id"] == added
        post(client, "/workspaces", {"root_path": str(archived)}, status=403)
    assert fingerprint(archived / "native.sqlite3") == retained
    assert fingerprint(source / "zeek.db") == fingerprint(backup) == current
    assert fingerprint(original_copy) == initial
