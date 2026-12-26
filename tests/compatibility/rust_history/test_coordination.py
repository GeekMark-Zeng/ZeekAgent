"""The native service must project original ownership, never resubmit completed work."""

import asyncio
import json
import os
import shutil
import subprocess

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_directed_inputs import send, source_record
from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.compatibility import native_service
from tests.compatibility.native_service import SUFFIX, native_client, resource
from tests.compatibility.rust_history.current26 import stopped_copy
from tests.compatibility.rust_history.cutover import prepare_arguments
from tests.compatibility.rust_history.legacy_owner import inspect as check_legacy_writer
from tooling.migration.profile_export import export_profile

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native service and offline converter."
)


async def capture(root, *, inquiries=None):
    source = root / "original"
    source.mkdir()
    project = root / "ledger"
    text = f'Inspect "{project}".'
    async with dispatch_service(
        source,
        [{"workspace_reference": str(project), "outcome": "Count the entries."}],
        source_assignments=[
            dict(input_revision=1, quote=text, owner_index=0, participant_indices=[0])
        ],
        hold_execution=True,
    ) as (_, client, release, active, _seen):
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, text, "inspect")
        await asyncio.wait_for(active.wait(), 10)
        (task,) = await task_rows(client, goal)
        prior = (await client.get(f"{ROOT}/tasks/{task['id']}")).raise_for_status().json()
        if inquiries is not None:
            for request in ("/status", "/review What is known so far?"):
                asked = await send(client, goal, epoch, request, "ask-" + str(len(inquiries)))
                inquiries.append((await source_record(client, goal, asked))["inquiry"])
        release.set()
        await wait_status(client, prior["run_id"], "succeeded")
        objective = (await client.get(f"{ROOT}/objectives/{goal}")).raise_for_status().json()
    assets = root / "assets"
    assets.mkdir()
    shutil.copyfile(source / "config.yaml", assets / "config.yaml")
    if (source / "blobs").exists():
        shutil.copytree(source / "blobs", assets / "blobs")
    return stopped_copy(source / "zeek.db"), assets, prior, objective, text


def migrate(target, command, *args):
    run = subprocess.run(
        [native_service.BIN / f"zeekagent-migrate{SUFFIX}", command, "--target", target, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=45,
    )
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def activate(tmp_path, db, assets):
    digest = export_profile(db, assets, tmp_path / "package")
    target = tmp_path / "converted"
    imported = migrate(
        target,
        "import",
        "--package",
        tmp_path / "package",
        "--manifest-sha256",
        digest,
    )
    assert not imported["review"]["blockers"], imported["review"]["blockers"]
    source = tmp_path / "original"
    prepared = migrate(
        target,
        "cutover-prepare",
        *prepare_arguments(
            source, db, native_service.BIN / f"zeekagent-server{SUFFIX}", imported["review_sha256"]
        ),
    )
    assert prepared["stage"] == "prepared"
    binding = prepared["binding_sha256"]
    asyncio.run(check_legacy_writer(source, True))
    assert migrate(target, "cutover-verify", "--binding-sha256", binding)["stage"] == "verified"
    assert migrate(target, "cutover-activate", "--binding-sha256", binding)["stage"] == "active"
    return target


def test_owned_instruction_is_readable_after_a_cold_conversion(tmp_path):
    db, assets, prior, objective, text = asyncio.run(capture(tmp_path))
    target = activate(tmp_path, db, assets)
    with native_client(target) as client:
        root = "/hyperagent"
        assert resource(client, root)["enabled"]
        chat = resource(client, root + "/conversations/" + objective["conversation_id"])
        assert chat["objective_count"] == 1
        path = root + "/objectives/" + objective["id"]
        actual = resource(client, path)
        assert_design_schema("HyperObjectiveDetail", actual)
        assert actual["closure"] == objective["closure"]
        original = resource(client, path + "/inputs")
        assert_design_schema("HyperInputPage", original)
        assert original["items"][0]["text"] == text
        requirements = resource(client, path + "/requirements")
        assert_design_schema("HyperRequirementPage", requirements)
        assert requirements["items"][0]["owner_task_id"] == prior["id"]
        details = root + "/tasks/" + prior["id"]
        task = resource(client, details)
        assert_design_schema("HyperTaskDetail", task)
        for name in ["run_id", "session_id", "development_id", "workspace_id"]:
            assert task[name] == prior[name]
        linked = resource(client, details + "/instructions?include_replies=true")
        assert_design_schema("HyperInstructionPage", linked)
        assert linked["items"][0]["source_input_id"] == original["items"][0]["id"]
        alerts = resource(client, root + "/notifications?include_execution_summaries=true")
        assert_design_schema("HyperNotificationPage", alerts)
        assert len(resource(client, "/sessions")["items"]) == 1


def test_progress_and_review_receipts_do_not_break_imported_input_history(tmp_path):
    retained = []
    db, assets, prior, objective, text = asyncio.run(capture(tmp_path, inquiries=retained))
    status, review = retained
    assert status["status"] == "recorded" and status["snapshot"]["activities"] == {"running": 1}
    assert review["status"] == "blocked"
    target = activate(tmp_path, db, assets)
    path = "/hyperagent/objectives/" + objective["id"]
    with native_client(target) as client:
        original = resource(client, path + "/inputs")
        assert_design_schema("HyperInputPage", original)
        blocked, progress, source = original["items"]
        assert source["text"] == text and source["input_revision"] == 1
        assert progress["inquiry"]["snapshot"] == status["snapshot"]
        assert progress["inquiry"] == resource(client, path + "/reviews/" + status["id"])
        assert blocked["inquiry"] == resource(client, path + "/reviews/" + review["id"])
        assert blocked["inquiry"]["status"] == "blocked" and not blocked["inquiry"].get("analysis")
        assert blocked["inquiry"]["snapshot"] == review["snapshot"]
        assert resource(client, path)["input_revision"] == 1
        assert resource(client, "/hyperagent/tasks/" + prior["id"])["run_id"] == prior["run_id"]
    with native_client(target) as client:
        assert resource(client, path + "/inputs") == original
