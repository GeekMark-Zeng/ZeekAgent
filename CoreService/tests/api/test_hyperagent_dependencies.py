"""A coordination plan becomes a dependency-aware queue only after the whole plan is valid."""

import sqlite3
from contextlib import closing

import pytest

from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_targets import edit, placements, register
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


def link(upstream, downstream, result="Published interface"):
    return {"upstream_index": upstream, "downstream_index": downstream, "required_result": result}


async def test_a_new_decision_cannot_treat_an_omitted_dependency_declaration_as_independence(
    tmp_path,
):
    async with planner(tmp_path, dependencies=None) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Compare the local ledgers.", "incomplete")
        result = await wait_plan(client, identity, "blocked")
        assert result["planning"]["reason"] == "invalid_planning_response"
        assert result["work_item_count"] == 0 and result["requirements_revision"] == 1


async def tasks(client, identity, **query):
    res = await client.get(ROOT + "/tasks", params={"objective_id": identity, **query})
    assert res.status_code == 200, res.text
    return res.json()


async def test_blank_deliverable_cannot_produce_an_unnamed_ready_work_item(tmp_path):
    path = tmp_path / "repo"
    async with planner(tmp_path, [{"outcome": "  ", "workspace_reference": str(path)}]) as (
        _,
        client,
        _,
        _,
        release,
    ):
        release.set()
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Work in "{path}".', "blank")
        result = await wait_plan(client, goal, ("blocked", "proposed"))
        assert result["planning"]["reason"] == "invalid_planning_response"
        assert (await tasks(client, goal))["items"] == []


async def test_task_and_dependency_pages_are_bound_to_filters_task_and_plan_revision(tmp_path):
    path = tmp_path / "batch" / "repo"
    proposals = [
        {"outcome": name, "workspace_reference": str(path)}
        for name in ("Source", "Consumer", "Peer")
    ]
    edges = [link(0, 1, "Schema"), link(0, 1, "Examples")]
    async with planner(tmp_path, proposals, dependencies=edges) as (_, client, _, _, release):
        release.set()
        workspace = await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        message = f'Work in "{path}".'
        identity = await accepted(client, epoch, message, "first")
        await wait_plan(client, identity, "proposed")
        first = await tasks(client, identity, workspace_id=workspace["id"], limit=1)
        cursor = first["next_cursor"]
        assert cursor
        assert (
            await client.get(
                ROOT + "/tasks",
                params={"objective_id": identity, "state": "ready", "cursor": cursor},
            )
        ).status_code == 400
        items = {r["outcome"]: r for r in (await tasks(client, identity))["items"]}
        consumer = f"{ROOT}/tasks/{items['Consumer']['id']}"
        dep = consumer + "/dependencies"
        assert (
            await client.get(consumer, params={"objective_id": "another-goal"})
        ).status_code == 404
        assert (await client.get(dep, params={"objective_id": "another-goal"})).status_code == 404
        p1 = (await client.get(dep, params={"limit": 1})).json()
        p2 = (await client.get(dep, params={"limit": 1, "cursor": p1["next_cursor"]})).json()
        assert {e["required_result"] for e in p1["items"] + p2["items"]} == {"Schema", "Examples"}
        assert not p2["next_cursor"]
        assert (
            await client.get(
                f"{ROOT}/tasks/{items['Peer']['id']}/dependencies",
                params={"cursor": p1["next_cursor"]},
            )
        ).status_code == 400
        revised = await client.post(
            f"{ROOT}/objectives/{identity}/inputs",
            headers=key("next"),
            json={"database_epoch": epoch, "text": message},
        )
        assert revised.status_code == 202
        await wait_plan(client, identity, "proposed")
        assert (await client.get(dep, params={"cursor": p1["next_cursor"]})).status_code == 400


async def test_an_unassigned_producer_blocks_only_its_consumer_even_across_restart(tmp_path):
    ui = tmp_path / "desktop" / "ui"
    archive = tmp_path / "data" / "archive"
    proposals = [
        {"outcome": "Publish the interface", "workspace_reference": "server"},
        {"outcome": "Integrate the interface", "workspace_reference": str(ui)},
        {"outcome": "Inventory archive records", "workspace_reference": str(archive)},
    ]
    async with planner(tmp_path, proposals, dependencies=[link(0, 1)]) as (
        _,
        client,
        calls,
        _,
        release,
    ):
        release.set()
        await register(client, tmp_path / "backend" / "server", "server")
        await register(client, ui)
        await register(client, archive)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(
            client, epoch, f'Coordinate server, "{ui}" and "{archive}".', "one"
        )
        saved = await wait_plan(client, identity, "proposed")
        assert saved["work_item_count"] == 2 and saved["unassigned_required"] == 2
        queue = {r["outcome"]: r for r in (await tasks(client, identity))["items"]}
        consumer, independent = queue[proposals[1]["outcome"]], queue[proposals[2]["outcome"]]
        assert (consumer["state"], consumer["ready_since"]) == ("waiting_dependency", None)
        assert independent["state"] == "ready" and independent["ready_since"]
        url = f"{ROOT}/tasks/{consumer['id']}/dependencies"
        (blocked,) = (await client.get(url)).json()["items"]
        assert blocked["required_result"] == "Published interface"
        assert (
            blocked["upstream_task_id"] is None
            and blocked["upstream_outcome"] == proposals[0]["outcome"]
        )
        assert len(calls) == 1
        first, *_ = (await placements(client, identity))["items"]
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        answering = f"{ROOT}/objectives/{identity}/target-resolutions/{first['id']}/answer"
        chosen = await client.post(
            answering, headers=edit("choose", first), json={"database_epoch": epoch, "text": "1"}
        )
        assert chosen.status_code == 200, chosen.text
        updated = (await client.get(f"{ROOT}/objectives/{identity}")).json()
        assert updated["work_item_count"] == 3 and updated["unassigned_required"] == 1
        (upstream,) = (await client.get(url)).json()["items"]
        assert upstream["upstream_task_id"] == chosen.json()["work_item_id"]
        assert upstream["state"] == "awaiting_delivery"
        ready = await tasks(client, identity, state="ready")
        assert {r["id"] for r in ready["items"]} == {
            independent["id"],
            chosen.json()["work_item_id"],
        }
        assert (await client.get(f"{ROOT}/tasks/{consumer['id']}")).json()[
            "state"
        ] == "waiting_dependency"
        assert (await client.get(f"{ROOT}/tasks/{consumer['id']}")).json()["session_id"] is None


async def test_archiving_a_workspace_removes_its_work_from_the_ready_view(tmp_path):
    path = tmp_path / "repo"
    proposals = [{"outcome": "Review the figures", "workspace_reference": str(path)}]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        workspace = await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Review work in "{path}".', "source")
        await wait_plan(client, goal, "proposed")
        (ready,) = (await tasks(client, goal, state="ready"))["items"]
        url = f"/api/v1/workspaces/{workspace['id']}"
        archived = await client.patch(
            url, json={"archived": True}, headers={"If-Match": f'"{workspace["version"]}"'}
        )
        assert archived.status_code == 200
        assert (await tasks(client, goal, state="ready"))["items"] == []
        (held,) = (await tasks(client, goal, state="workspace_unavailable"))["items"]
        assert held["id"] == ready["id"] and held["ready_since"] is None
        restored = await client.patch(
            url, json={"archived": False}, headers={"If-Match": archived.headers["ETag"]}
        )
        assert restored.status_code == 200
        (again,) = (await tasks(client, goal, state="ready"))["items"]
        assert (again["id"], again["ready_since"]) == (ready["id"], ready["ready_since"])


@pytest.mark.parametrize(
    ("edges", "reason"),
    [
        ([link(2, 0)], "dependency_target_missing"),
        ([link(0, 0)], "dependency_cycle"),
        ([link(0, 1), link(1, 0)], "dependency_cycle"),
        ([link(0, 1), link(0, 1)], "duplicate_dependency"),
    ],
)
async def test_invalid_dependency_graph_has_no_partial_work_or_extra_requirements(
    tmp_path, edges, reason
):
    paths = [tmp_path / name / "repo" for name in ("one", "two")]
    proposals = [
        {"outcome": f"Deliver {i}", "workspace_reference": str(p)} for i, p in enumerate(paths)
    ]
    async with planner(tmp_path, proposals, dependencies=edges) as (_, client, _, _, release):
        release.set()
        for path in paths:
            await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(
            client, epoch, "Coordinate " + ", ".join(f'"{p}"' for p in paths), "graph"
        )
        result = await wait_plan(client, identity, "blocked")
        assert result["planning"]["reason"] == reason
        assert (
            result["work_item_count"],
            result["unassigned_required"],
            result["requirements_revision"],
        ) == (0, 1, 1)
        assert (await placements(client, identity))["items"] == []


async def test_replans_replace_prerequisites_keep_unrelated_queue_age_and_fence_outdated_work(
    tmp_path,
):
    path = tmp_path / "team" / "ledger"
    old = {"outcome": "Retired responsibility", "workspace_reference": str(path)}
    proposals = [
        {"outcome": name, "workspace_reference": str(path)}
        for name in ("Produce", "Consume", "Independent")
    ]
    proposals.append(old)
    edges = [link(0, 1)]
    async with planner(tmp_path, proposals, dependencies=edges) as (_, client, _, _, release):
        release.set()
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        request = f'Work in "{path}".'
        identity = await accepted(client, epoch, request, "start")
        first = await wait_plan(client, identity, "proposed")
        initial = {r["outcome"]: r for r in (await tasks(client, identity))["items"]}
        edges.clear()
        edges.append(link(1, 0, "Revised input"))
        proposals.pop()
        root = f"{ROOT}/objectives/{identity}"
        follow = await client.post(
            root + "/inputs",
            headers=key("change"),
            json={"database_epoch": epoch, "text": f"{request} Use the revised order."},
        )
        assert follow.status_code == 202, follow.text
        second = await wait_plan(client, identity, "proposed")
        latest = {r["outcome"]: r for r in (await tasks(client, identity))["items"]}
        assert (
            latest["Produce"]["id"] == initial["Produce"]["id"]
            and latest["Produce"]["state"] == "waiting_dependency"
        )
        assert (
            latest["Consume"]["id"] == initial["Consume"]["id"]
            and latest["Consume"]["state"] == "ready"
        )
        assert latest["Independent"]["ready_since"] == initial["Independent"]["ready_since"]
        assert latest["Retired responsibility"]["state"] == "awaiting_plan"
        assert second["requirements_revision"] > first["requirements_revision"]
        paused = await client.post(
            root + "/pause", json={"database_epoch": epoch}, headers=edit("pause", second)
        )
        assert paused.status_code == 202
        assert not (await tasks(client, identity, state="ready"))["items"]
        assert {r["state"] for r in (await tasks(client, identity))["items"]} == {"paused"}
        stopped = await client.post(
            root + "/stop", json={"database_epoch": epoch}, headers=edit("stop", paused.json())
        )
        assert stopped.status_code == 202
        assert {r["state"] for r in (await tasks(client, identity))["items"]} == {"stopped"}


async def test_replanning_retires_and_reactivates_only_the_affected_delivery_link(tmp_path):
    path = tmp_path / "repo"
    proposals = [{"outcome": name, "workspace_reference": str(path)} for name in ("Data", "App")]
    edges = [link(0, 1)]
    async with planner(tmp_path, proposals, dependencies=edges) as (_, client, _, _, release):
        release.set()
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        request = f'Coordinate work in "{path}".'
        identity = await accepted(client, epoch, request, "initial")
        await wait_plan(client, identity, "proposed")

        def durable_link():
            with closing(sqlite3.connect(tmp_path / "zeek.db")) as connection:
                (row,) = connection.execute(
                    "SELECT id, status, result_ref FROM zeek_hyper_dependencies "
                    "WHERE objective_id=?",
                    (identity,),
                ).fetchall()
                return row

        identifier, status, evidence = durable_link()
        assert (status, evidence) == ("pending", None)
        for revision, declaration, state in [
            (2, [], "superseded"),
            (3, [link(0, 1)], "pending"),
        ]:
            edges[:] = declaration
            follow = await client.post(
                f"{ROOT}/objectives/{identity}/inputs",
                headers=key(f"rev-{revision}"),
                json={"database_epoch": epoch, "text": request},
            )
            assert follow.status_code == 202
            await wait_plan(client, identity, "proposed")
            assert durable_link() == (identifier, state, None)
            work = {r["outcome"]: r for r in (await tasks(client, identity))["items"]}
            assert work["App"]["state"] == ("waiting_dependency" if declaration else "ready")
            old = await client.get(f"{ROOT}/objectives/{identity}/inputs")
            plans = {i["input_revision"]: i["planning"]["plan"] for i in old.json()["items"]}
            assert plans[1]["dependencies"] == [link(0, 1)]
