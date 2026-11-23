"""An original project instruction can designate a directory before it is registered."""

import asyncio
from pathlib import Path

import pytest

from tests.api.test_hyperagent_directory_conversation import submit
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, task_rows
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import planner, wait_plan
from tests.api.test_hyperagent_targets import placements
from tests.api.test_session_starts import wait_job
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.parametrize("create", [True, False], ids=["create-and-work", "work-in-existing"])
async def test_project_and_directory_share_the_original_input_and_only_bind_the_named_target(
    tmp_path, create
):
    state, target = tmp_path / "service", tmp_path / "Harbor"
    state.mkdir()
    marker = target / "note.txt"
    suffix = "\uff0c\u5e76\u68c0\u67e5\u53f0\u8d26"
    if create:
        message = f"\u8bf7\u65b0\u5efa\u7a7a\u5de5\u4f5c\u533a{target}{suffix}\u3002"
    else:
        target.mkdir()
        marker.write_text("Existing project material.", encoding="utf-8")
        message = f'Check the ledger in "{target}".'
    invented = tmp_path / "Harbor-other"
    proposals = [
        {"outcome": "Check the ledger", "workspace_reference": str(target)},
        {"outcome": "Check a different ledger", "workspace_reference": str(invented)},
    ]
    async with planner(state, proposals) as (_, client, calls, _, release):
        release.set()
        initial = (await client.get(ROOT)).json()
        assert not initial["dispatch_enabled"]
        source = await submit(
            client,
            initial["database_epoch"],
            message,
            "project",
            execution_settings={"verification_strategy": "goal"},
        )
        goal = source["objective_id"]
        endpoint = f"{ROOT}/objectives/{goal}/inputs"
        (saved,) = (await client.get(endpoint)).json()["items"]
        assert saved["delivery_state"] != "workspace_registration", saved
        await wait_plan(client, goal, "proposed")
        (saved,) = (await client.get(endpoint)).json()["items"]
        assert saved["id"] == source["input_id"] and saved["text"] == message
        assert saved["execution_settings"]["verification_strategy"] == "goal"
        (management,) = saved.get("workspace_registrations", [])
        assert (await wait_job(client, management["job_id"]))["status"] == "succeeded"
        (saved,) = (await client.get(endpoint)).json()["items"]
        (receipt,) = saved["workspace_registrations"]
        assert receipt["outcome"] == ("created" if create else "registered")
        assert Path(receipt["root_path"]) == target and target.is_dir()
        assert not invented.exists() and not target.with_name(target.name + suffix).exists()
        if create:
            assert list(target.iterdir()) == []
        else:
            assert marker.read_text(encoding="utf-8") == "Existing project material."
        bound, untouched = (await placements(client, goal))["items"]
        assert bound["state"] == "registered" and bound["basis"] == "path" and bound["work_item_id"]
        assert bound["workspace"]["id"] == receipt["workspace_id"]
        assert untouched["state"] == "needs_reference" and not untouched["work_item_id"]
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert detail["work_item_count"] == 1 and not detail.get("directory_status")
        assert (await client.get("/api/v1/sessions")).json()["items"] == [] and len(calls) == 1


async def test_project_placement_in_a_missing_directory_explains_why_without_creating_it(tmp_path):
    state, target = tmp_path / "service", tmp_path / "Missing Harbor"
    state.mkdir()
    proposal = {"outcome": "Inspect the ledger", "workspace_reference": str(target)}
    async with planner(state, [proposal]) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        source = await submit(client, epoch, f'Inspect the ledger in "{target}".', "missing")
        goal = source["objective_id"]
        await wait_plan(client, goal, "proposed")
        (row,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        (failed,) = row.get("workspace_registrations", [])
        assert failed["status"] == "failed" and failed["reason"] == "directory_missing"
        assert failed["root_path"] == str(target) and not failed.get("job_id")
        assert (await placements(client, goal))["items"][0]["state"] == "needs_reference"
        assert not target.exists()


async def test_disambiguating_a_project_while_registration_waits_preserves_the_users_choice(
    tmp_path, monkeypatch
):
    state, target, other = tmp_path / "service", tmp_path / "original", tmp_path / "user-selected"
    state.mkdir()
    other.mkdir()
    proposal = {"outcome": "Review the ledger", "workspace_reference": str(target)}
    entered, proceed = asyncio.Event(), asyncio.Event()
    async with planner(state, [proposal]) as (app, client, _, _, release):
        journal = app.state.workspace_registrations.records
        verify = journal.verify_current

        async def wait_for_choice(payload):
            entered.set()
            await proceed.wait()
            return await verify(payload)

        monkeypatch.setattr(journal, "verify_current", wait_for_choice)
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        other_workspace = await client.post(
            "/api/v1/workspaces", json={"root_path": str(other)}, headers=key("existing")
        )
        assert other_workspace.status_code == 201
        source = await submit(
            client,
            epoch,
            f'Create an empty workspace at "{target}", then review the ledger.',
            "work",
        )
        goal = source["objective_id"]
        try:
            await asyncio.wait_for(entered.wait(), 8)
            (initial,) = (await placements(client, goal))["items"]
            assert initial["state"] == "needs_reference"
            chosen = await client.post(
                f"{ROOT}/objectives/{goal}/target-resolutions",
                json={
                    "database_epoch": epoch,
                    "resolution_id": initial["id"],
                    "reference": str(other),
                },
                headers={**key("choice"), "If-Match": f'"{initial["version"]}"'},
            )
            assert chosen.status_code == 200, chosen.text
        finally:
            proceed.set()
        (row,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        (operation,) = row["workspace_registrations"]
        assert (await wait_job(client, operation["job_id"]))["status"] == "failed"
        (final,) = (await placements(client, goal))["items"]
        assert final == chosen.json() and final["workspace"]["id"] == other_workspace.json()["id"]
        assert not target.exists()


async def test_uncertain_chinese_continuation_never_creates_a_directory_named_after_the_project(
    tmp_path,
):
    state, target = tmp_path / "service", tmp_path / "berth"
    state.mkdir()
    suffix = "\uff0c\u7136\u540e\u7edf\u8ba1\u8d26\u76ee"
    message = f"\u65b0\u5efa\u5de5\u4f5c\u533a{target}{suffix}\u3002"
    async with planner(state) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        source = await submit(client, epoch, message, "undesignated-output")
        goal = source["objective_id"]
        (row,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        assert row["delivery_state"] != "workspace_registration"
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        assert not target.with_name(target.name + suffix).exists()


@pytest.mark.parametrize("example", [False, True], ids=["withdrawn-creation", "quoted-example"])
async def test_examples_and_withdrawn_instructions_cannot_authorize_project_registration(
    tmp_path, example
):
    state, target = tmp_path / "service", tmp_path / "Example Harbor"
    state.mkdir()
    if example:
        target.mkdir()
        message = f'Review the following example: check the ledger in "{target}".'
    else:
        message = (
            f'Create an empty workspace at "{target}", then do not create the workspace "{target}".'
        )
    proposal = {"outcome": "Review the example", "workspace_reference": str(target)}
    async with planner(state, [proposal]) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        source = await submit(client, epoch, message, "example")
        goal = source["objective_id"]
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        (row,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        assert not row.get("workspace_registrations")
        assert (await client.get("/api/v1/workspaces")).json()["items"] == []
        assert target.exists() is example


async def test_an_explicit_base_directory_takes_precedence_over_an_alias_with_the_same_leaf(
    tmp_path,
):
    state, base, unrelated = tmp_path / "service", tmp_path / "specified", tmp_path / "unrelated"
    for directory in (state, base, unrelated):
        directory.mkdir()
    leaf = "Harbor"
    proposal = {"outcome": "Check the harbor note", "workspace_reference": leaf}
    async with planner(state, [proposal]) as (_, client, _, _, release):
        release.set()
        other = await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(unrelated), "aliases": [leaf]},
            headers=key("alias"),
        )
        assert other.status_code == 201
        message = (
            f'Create an empty workspace "{leaf}" relative to "{base}", then check the harbor note.'
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        source = await submit(client, epoch, message, "qualified")
        goal = source["objective_id"]
        await wait_plan(client, goal, "proposed")
        (original,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        (creation,) = original.get("workspace_registrations", [])
        assert (await wait_job(client, creation["job_id"]))["status"] == "succeeded"
        (placed,) = (await placements(client, goal))["items"]
        assert placed["basis"] == "path" and Path(placed["workspace"]["root_path"]) == base / leaf
        assert placed["workspace"]["id"] != other.json()["id"] and list(unrelated.iterdir()) == []


async def test_registered_project_runs_readonly_and_closes_from_its_original_file_evidence(
    tmp_path,
):
    state, project = tmp_path / "service", tmp_path / "Harbor Ledger"
    state.mkdir()
    project.mkdir()
    (project / "note.txt").write_text("Harbor slip 41.", encoding="utf-8")
    message = f'Inspect the harbor note in "{project}".'
    proposal = {"outcome": "Read the harbor note", "workspace_reference": str(project)}
    owners = [dict(input_revision=1, quote=message, owner_index=0, participant_indices=[0])]
    evidence = submission(paths=["note.txt"])
    evidence["report"]["acceptance_items"][0].update(
        requirement=message, evidence_kind="inspection"
    )
    reads = []

    async def workspace_reply(body):
        tools = [entry for entry in body["messages"] if entry["role"] == "tool"]
        if not tools:
            return tool_stream([("read_file", {"path": "note.txt"})])
        if len(tools) == 1:
            assert "Harbor slip 41." in str(tools[0]["content"])
            reads.append(tools[0]["tool_call_id"])
            return tool_stream([("submit_verification", evidence)])
        return chat_stream()

    async with dispatch_service(
        state,
        [proposal],
        source_assignments=owners,
        main_reply=workspace_reply,
        verification_requested=True,
    ) as (app, client, _, _, _):
        epoch = await allow_dispatch(client)
        source = await submit(
            client,
            epoch,
            message,
            "original",
            execution_settings={"permission_level": "workspace_readonly"},
        )
        goal = source["objective_id"]
        async with asyncio.timeout(20):
            while True:
                changed = app.state.connections.business.events_committed
                detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
                if detail["closure"] == "completed":
                    break
                await changed.wait()
        assert detail["completion"]["outcome_count"] == 1 and len(reads) == 1
        (task,) = await task_rows(client, goal)
        item = (await client.get(f"{ROOT}/tasks/{task['id']}")).json()
        session = (await client.get("/api/v1/sessions/" + item["session_id"])).json()
        (row,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        (receipt,) = row["workspace_registrations"]
        assert receipt["workspace_id"] == session["workspace_id"] == item["workspace_id"]
        assert session["permission_level"] == "workspace_readonly" and item["run_id"]
        assert row["id"] == source["input_id"] and receipt["outcome"] == "registered"
