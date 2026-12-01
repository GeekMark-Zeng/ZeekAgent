"""Route planned outcomes through the local workspace directory before project execution."""

import asyncio

from sqlalchemy import func, select

from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.run_tables import runs


async def register(client, path, name="project"):
    path.mkdir(parents=True)
    response = await client.post(
        "/api/v1/workspaces",
        headers=key(path.parent.name.encode("utf-8").hex()),
        json={"root_path": str(path), "name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def placements(client, objective, **query):
    response = await client.get(f"{ROOT}/objectives/{objective}/target-resolutions", params=query)
    assert response.status_code == 200, response.text
    return response.json()


def edit(token, row):
    return {**key(token), "If-Match": f'"{row["version"]}"'}


async def test_one_plan_distinguishes_ids_from_duplicate_names_and_original_paths(tmp_path):
    proposals = []
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        north = tmp_path / "north" / "app"
        first = await register(client, north, "Project")
        second = await register(client, tmp_path / "south" / "app", "Project")
        label = await register(client, tmp_path / "label" / "app", second["id"])
        profile = "/api/v1/workspaces/" + label["id"]
        saved = await client.patch(
            profile, headers={"If-Match": f'"{label["version"]}"'}, json={"aliases": ["Outbound"]}
        )
        assert saved.status_code == 200
        references = ["Project", str(north), second["id"], "Outbound", "Late alias", "Missing team"]
        proposals.extend(
            {"outcome": f"Check manifest {i}", "workspace_reference": ref}
            for i, ref in enumerate(references)
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(
            client, epoch, "Review " + ", ".join(f'"{r}"' for r in references), "mixed"
        )
        updated = await client.patch(
            profile,
            headers={"If-Match": saved.headers["etag"]},
            json={"aliases": ["Outbound", "Late alias"]},
        )
        assert updated.status_code == 200
        release.set()
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 3
        choice, path, identity, alias, late, missing = (await placements(client, goal))["items"]
        assert choice["state"] == "needs_choice"
        assert {c["id"] for c in choice["candidates"]} == {first["id"], second["id"]}
        assert (path["basis"], path["workspace"]["id"]) == ("path", first["id"])
        assert (identity["basis"], identity["workspace"]["id"]) == ("id", second["id"])
        assert (alias["basis"], alias["workspace"]["id"]) == ("alias", label["id"])
        assert late["state"] == "needs_choice" and [w["id"] for w in late["candidates"]] == [
            label["id"]
        ]
        assert missing["state"] == "needs_reference"
        notices = (await client.get(ROOT + "/notifications", params={"objective_id": goal})).json()
        assert {n["subject_id"] for n in notices["items"]} == {
            choice["id"],
            late["id"],
            missing["id"],
        }


async def test_exact_original_path_registers_only_its_outcome_and_keeps_the_delivery_open(tmp_path):
    path = tmp_path / "\u00dcberblick" / "app"
    other_path = tmp_path / "internal" / "app"
    proposals = [
        {"outcome": "Reconcile the ledger", "workspace_reference": str(path)},
        {"outcome": "Check a second report", "workspace_reference": str(other_path)},
    ]
    async with planner(tmp_path, proposals) as (app, client, _, _, release):
        release.set()
        workspace = await register(client, path)
        await register(client, other_path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        objective = await accepted(client, epoch, f'Check the ledger in "{path}".', "first")
        detail = await wait_plan(client, objective, "proposed")
        assert detail["work_item_count"] == 1
        assert detail["closure"] == "open" and detail["unassigned_required"] >= 1
        first = await placements(client, objective, limit=1)
        second = await placements(client, objective, limit=1, cursor=first["next_cursor"])
        bound, unbound = first["items"][0], second["items"][0]
        assert bound["outcome"] == proposals[0]["outcome"]
        assert bound["state"] == "registered" and bound["workspace"]["id"] == workspace["id"]
        assert bound["basis"] == "path" and bound["work_item_id"]
        assert unbound["state"] == "needs_reference" and unbound["work_item_id"] is None
        assert not unbound["candidates"] and second["next_cursor"] is None
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 0


async def test_frozen_choice_survives_restart_and_replaying_the_answer_registers_one_item(tmp_path):
    outcome = {"outcome": "Verify the report", "workspace_reference": "project"}
    async with planner(tmp_path, [outcome]) as (_, client, calls, _, release):
        release.set()
        a = await register(client, tmp_path / "shared" / "project")
        b = await register(client, tmp_path / "local" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        objective = await accepted(client, epoch, "Verify the report for project.", "first")
        assert (await wait_plan(client, objective, "proposed"))["work_item_count"] == 0
        (choice,) = (await placements(client, objective))["items"]
        assert choice["state"] == "needs_choice"
        assert {row["id"] for row in choice["candidates"]} == {a["id"], b["id"]}
        assert len(calls) == 1
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        endpoint = f"{ROOT}/objectives/{objective}/target-resolutions/{choice['id']}/answer"
        options = {
            "json": {"database_epoch": epoch, "text": "2"},
            "headers": edit("select", choice),
        }
        one, two = await asyncio.gather(
            client.post(endpoint, **options), client.post(endpoint, **options)
        )
        assert one.status_code == two.status_code == 200, one.text
        assert one.json() == two.json()
        target = one.json()
        assert target["workspace"] == choice["candidates"][1]
        assert target["state"] == "registered" and target["basis"] == "user_choice"
        assert (
            target["answer_text"] == "2" and target["source_input_id"] == choice["source_input_id"]
        )
        detail = (await client.get(f"{ROOT}/objectives/{objective}")).json()
        assert detail["work_item_count"] == 1 and detail["input_revision"] == 1


async def test_changed_candidate_requires_a_fresh_lookup_and_control_fences_answers(tmp_path):
    outcome = {"outcome": "Check the report", "workspace_reference": "project"}
    async with planner(tmp_path, [outcome]) as (_, client, _, _, release):
        release.set()
        candidate = await register(client, tmp_path / "original" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        objective = await accepted(client, epoch, "Verify the report for project.", "request")
        await wait_plan(client, objective, "proposed")
        (choice,) = (await placements(client, objective))["items"]
        root = f"{ROOT}/objectives/{objective}"
        answer = f"{root}/target-resolutions/{choice['id']}/answer"
        await register(client, tmp_path / "new" / "project")
        renamed = await client.patch(
            "/api/v1/workspaces/" + candidate["id"],
            headers=edit("rename", candidate),
            json={"name": "retitled"},
        )
        assert renamed.status_code == 200, renamed.text
        selected = {"database_epoch": epoch, "text": "1"}
        assert (
            await client.post(answer, headers=edit("stale", choice), json=selected)
        ).status_code == 409
        lookup = await client.post(
            root + "/target-resolutions",
            headers=edit("refine", choice),
            json={"database_epoch": epoch, "resolution_id": choice["id"], "reference": "retitled"},
        )
        assert lookup.status_code == 200, lookup.text
        fresh = lookup.json()
        assert fresh["version"] > choice["version"]
        assert [item["name"] for item in fresh["candidates"]] == ["retitled"]
        latest = await client.get(root)
        stopped = await client.post(
            root + "/stop",
            headers={**key("stop"), "If-Match": latest.headers["etag"]},
            json={"database_epoch": epoch},
        )
        assert stopped.status_code == 202, stopped.text
        assert (
            await client.post(answer, headers=edit("late", fresh), json=selected)
        ).status_code == 409
        assert (await client.get(root)).json()["work_item_count"] == 0


async def test_names_in_natural_language_suggest_candidates_but_path_prefixes_do_not_bind(
    tmp_path,
):
    named = "\u8d26\u672c"
    path = tmp_path / "Reports"
    proposals = [
        {"outcome": "Compare totals", "workspace_reference": named},
        {"outcome": "Prepare a handoff", "workspace_reference": str(path)},
    ]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        workspace = await register(client, path, named)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        objective = await accepted(
            client, epoch, f"\u8bf7\u5728{named}\u4e2d\u6838\u5bf9 {path}-archive.", "source"
        )
        assert (await wait_plan(client, objective, "proposed"))["work_item_count"] == 0
        named_choice, prefix = (await placements(client, objective))["items"]
        assert [item["id"] for item in named_choice["candidates"]] == [workspace["id"]]
        assert prefix["state"] == "needs_reference" and not prefix["candidates"]


async def test_new_input_fences_old_choice_and_only_explicit_workspace_lookup_registers_the_new_one(
    tmp_path,
):
    item = {"outcome": "Verify the report", "workspace_reference": "project"}
    async with planner(tmp_path, [item]) as (_, client, calls, _, release):
        release.set()
        workspace = await register(client, tmp_path / "work" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        objective = await accepted(client, epoch, "Compare the project totals.", "start")
        root = f"{ROOT}/objectives/{objective}"
        await wait_plan(client, objective, "proposed")
        (original,) = (await placements(client, objective))["items"]
        assert (
            await client.post(
                root + "/inputs",
                headers=key("follow"),
                json={"database_epoch": epoch, "text": "Include the final difference."},
            )
        ).status_code == 202
        await wait_plan(client, objective, "proposed")
        late = await client.post(
            f"{root}/target-resolutions/{original['id']}/answer",
            headers=edit("old", original),
            json={"database_epoch": epoch, "text": "1"},
        )
        assert late.status_code == 409
        (current,) = (await placements(client, objective))["items"]
        assert current["input_revision"] == 2
        body = {
            "database_epoch": epoch,
            "resolution_id": current["id"],
            "reference": workspace["id"],
        }
        saved = await client.post(
            root + "/target-resolutions", headers=edit("lookup", current), json=body
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["basis"] == "id" and saved.json()["work_item_id"]
        assert len(calls) == 2
        (historic,) = (await placements(client, objective, input_revision=1))["items"]
        assert historic == original


async def test_ten_registered_workspaces_keep_identity_and_consume_no_execution_slots(
    tmp_path,
):
    paths = [tmp_path / f"ledger-{index}" / "project" for index in range(10)]
    outcomes = [
        {"outcome": f"Check ledger {index}", "workspace_reference": str(path)}
        for index, path in enumerate(paths)
    ]
    async with planner(tmp_path, outcomes) as (app, client, _, _, release):
        release.set()
        for path in paths:
            await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        body = "Check the ledgers in " + ", ".join(f'"{p}"' for p in paths)
        identity = await accepted(client, epoch, body, "ten")
        detail = await wait_plan(client, identity, "proposed")
        assert detail["work_item_count"] == 10
        assert detail["requirements_revision"] == 2
        items = [row["work_item_id"] for row in (await placements(client, identity))["items"]]
        assert len(set(items)) == 10 and all(items)
        selected = items[-2:]
        visible = await client.get(
            ROOT + "/tasks", params={"objective_id": identity, "task_id": selected}
        )
        assert visible.status_code == 200, visible.text
        assert {row["id"] for row in visible.json()["items"]} == set(selected)
        root = f"{ROOT}/objectives/{identity}"
        follow = await client.post(
            root + "/inputs",
            headers=key("retain"),
            json={"database_epoch": epoch, "text": body + ". Keep one summary."},
        )
        assert follow.status_code == 202
        revised = await wait_plan(client, identity, "proposed")
        assert (revised["work_item_count"], revised["requirements_revision"]) == (10, 2)
        assert [
            row["work_item_id"] for row in (await placements(client, identity))["items"]
        ] == items
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 0


async def test_restoring_and_activating_a_backup_preserves_choices_without_renewing_authority(
    tmp_path,
):
    plan = [{"outcome": "Check the report", "workspace_reference": "project"}]
    async with planner(tmp_path, plan) as (_, client, _, _, release):
        release.set()
        await register(client, tmp_path / "original" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Check the project.", "source")
        await wait_plan(client, identity, "proposed")
        (choice,) = (await placements(client, identity))["items"]
    settings = AppSettings(data_dir=tmp_path)
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    report = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(maintenance.activate, report.report.restore_id, report.review_digest)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        restored = (await client.get(ROOT)).json()["database_epoch"]
        assert restored != epoch
        assert (await placements(client, identity))["items"] == [choice]
        root = f"{ROOT}/objectives/{identity}"
        url = f"{root}/target-resolutions/{choice['id']}/answer"
        for supplied in (epoch, restored):
            denied = await client.post(
                url,
                headers=edit("answer", choice),
                json={
                    "database_epoch": supplied,
                    "text": "1",
                },
            )
            assert denied.status_code == 409, denied.text
        assert (await client.get(root)).json()["work_item_count"] == 0
