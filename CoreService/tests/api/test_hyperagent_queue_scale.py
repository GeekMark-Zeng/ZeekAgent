"""A cursor page of independent work should cost the same inside a much larger objective."""

import asyncio
import json
import sqlite3
from contextlib import closing
from contextvars import ContextVar

from sqlalchemy import event

from tests.api.test_hyperagent_dependencies import tasks
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_targets import register
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def queued_objective(root):
    workspace = root / "Atlas"
    proposal = {"outcome": "Inspect release 00000", "workspace_reference": str(workspace)}
    async with planner(root, [proposal]) as (_, client, _, _, release):
        await register(client, workspace, "Atlas")
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Inspect the releases in "{workspace}".', "releases")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 1
    return goal


def extend_queue(database, count):
    """Scale one real planning receipt and its registered placements in this isolated fixture."""
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        templates = {}
        for table in ("work_items", "requirements", "target_resolutions", "plan_outcomes"):
            templates[table] = dict(
                conn.execute(f"SELECT * FROM zeek_hyper_{table} LIMIT 1").fetchone()
            )
        start = conn.execute("SELECT COUNT(*) FROM zeek_hyper_work_items").fetchone()[0]
        for table, base in templates.items():
            rows = []
            for i in range(start, count):
                work, requirement, outcome = (
                    f"scale-work-{i:05}",
                    f"scale-requirement-{i:05}",
                    f"Inspect release {i:05}",
                )
                changes = {
                    "work_items": {"id": work, "goal_ref": requirement},
                    "requirements": {
                        "id": requirement,
                        "owner_item_id": work,
                        "expected_outcome": outcome,
                    },
                    "target_resolutions": {
                        "id": f"scale-target-{i:05}",
                        "work_item_id": work,
                        "proposal_index": i,
                        "outcome": outcome,
                    },
                    "plan_outcomes": {"proposal_index": i, "requirement_id": requirement},
                }
                rows.append(base | changes[table])
            columns = list(base)
            params = ", ".join(":" + col for col in columns)
            conn.executemany(
                f"INSERT INTO zeek_hyper_{table} ({', '.join(columns)}) VALUES ({params})", rows
            )
        job = conn.execute(
            "SELECT id,snapshot_json FROM zeek_jobs WHERE kind='hyper_coordination'"
        ).fetchone()
        assert job is not None
        snapshot = json.loads(job["snapshot_json"])
        plan = snapshot["result"]["plan"]
        original = plan["proposals"][0]
        plan["proposals"] += [
            dict(original, outcome=f"Inspect release {i:05}")
            for i in range(len(plan["proposals"]), count)
        ]
        conn.execute(
            "UPDATE zeek_jobs SET snapshot_json=? WHERE id=?", (json.dumps(snapshot), job["id"])
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchone() is None


async def test_large_ready_queue_reads_only_one_cursor_page_at_a_time(tmp_path):
    goal = await queued_objective(tmp_path)
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        engine = app.state.connections.business.engine
        steps = 0
        measuring = ContextVar("queue_request", default=False)

        def configure(conn, entry):
            def count_steps():
                nonlocal steps
                if entry.info.get("queue_request"):
                    steps += 500
                return 0

            conn.run_async(lambda raw: raw.set_progress_handler(count_steps, 500))

        def mark_request(conn, *_):
            conn.info["queue_request"] = measuring.get()

        async def page_costs(field, total):
            observed = set()
            cursor = None
            work = []
            for _ in range(2):
                previous = steps
                filters = {field: "ready", "limit": 50}
                if cursor:
                    filters["cursor"] = cursor
                page = await tasks(client, goal, **filters)
                work.append(steps - previous)
                ids = {item["id"] for item in page["items"] if item["activity"] == "ready"}
                assert len(ids) == 50 and ids.isdisjoint(observed)
                observed.update(ids)
                cursor = page["next_cursor"]
            assert bool(cursor) == (total > 100)
            assert all(count > 0 for count in work)
            return work

        event.listen(engine.sync_engine, "connect", configure)
        event.listen(engine.sync_engine, "before_cursor_execute", mark_request)
        token = measuring.set(True)
        try:
            costs = []
            for total in (100, 10_000):
                await asyncio.to_thread(extend_queue, tmp_path / "zeek.db", total)
                await engine.dispose()
                work = await page_costs("state", total)
                work.extend(await page_costs("activity", total))
                previous = steps
                detail = await client.get(
                    f"{ROOT}/objectives/{goal}", params={"plan_view": "summary"}
                )
                assert (
                    detail.json()["work_item_count"] == total
                    and detail.json()["unassigned_required"] == 1
                )
                work.append(steps - previous)
                costs.append(work)
            for small, large in zip(*costs, strict=True):
                assert large <= small * 1.5 + 2_000, (
                    f"VM steps at 100 vs. 10,000 items (state, activity, summary): {costs}"
                )
        finally:
            measuring.reset(token)
            event.remove(engine.sync_engine, "before_cursor_execute", mark_request)
            event.remove(engine.sync_engine, "connect", configure)
            await engine.dispose()


async def test_plan_summary_preserves_the_original_receipt_and_replays_the_selected_control_view(
    tmp_path,
):
    goal = await queued_objective(tmp_path)
    extend_queue(tmp_path / "zeek.db", 200)
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        path = f"{ROOT}/objectives/{goal}"
        view = {"plan_view": "summary"}
        original = await client.get(path)
        plan = original.json()["planning"]["plan"]
        assert len(plan["proposals"]) == 200
        summary = await client.get(path, params=view)
        history = await client.get(path + "/inputs", params=view)
        assert summary.status_code == history.status_code == 200
        for receipt in (summary.json()["planning"], history.json()["items"][0]["planning"]):
            assert receipt.get("plan") is None and receipt.get("summary") == plan["summary"]
            assert receipt["job_id"] == original.json()["planning"]["job_id"]
        assert (
            summary.json()["work_item_count"] == 200
            and len(summary.content) < len(original.content) / 4
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        headers = {**key("control-view"), "If-Match": summary.headers["etag"]}
        paused = await client.post(
            path + "/pause", params=view, json={"database_epoch": epoch}, headers=headers
        )
        assert paused.status_code == 202 and paused.json()["planning"] == summary.json()["planning"]
        replay = await client.post(
            path + "/pause", params=view, json={"database_epoch": epoch}, headers=headers
        )
        assert replay.json() == paused.json()
        other = await client.post(path + "/pause", json={"database_epoch": epoch}, headers=headers)
        assert other.status_code == 409
        full_history = await client.get(path + "/inputs", params={"input_revision": 1})
        assert full_history.json()["items"][0]["planning"]["plan"] == plan


async def test_sparse_ready_filters_page_past_blocked_and_paused_items(tmp_path):
    goal = await queued_objective(tmp_path)
    database = tmp_path / "zeek.db"
    extend_queue(database, 400)
    with closing(sqlite3.connect(database)) as conn, conn:
        (workspace,) = conn.execute(
            "SELECT workspace_id FROM zeek_hyper_work_items LIMIT 1"
        ).fetchone()
        conn.execute(
            "UPDATE zeek_hyper_work_items SET dispatch_state='dispatch_blocked' "
            "WHERE id NOT BETWEEN 'scale-work-00300' AND 'scale-work-00399'"
        )
        conn.execute("UPDATE zeek_hyper_work_items SET intent='paused' WHERE id='scale-work-00315'")
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        expected = [f"scale-work-{i:05}" for i in range(300, 400) if i != 315]
        for filters in (
            {"objective_id": goal, "state": "ready"},
            {"objective_id": goal, "activity": "ready"},
            {"workspace_id": workspace, "activity": "ready"},
        ):
            query = {"limit": 50, **filters}
            first = await client.get(ROOT + "/tasks", params=query)
            assert first.status_code == 200
            after = first.json()["next_cursor"]
            assert after and [item["id"] for item in first.json()["items"]] == expected[:50]
            second = await client.get(ROOT + "/tasks", params={**query, "cursor": after})
            assert second.status_code == 200 and second.json()["next_cursor"] is None
            assert [item["id"] for item in second.json()["items"]] == expected[50:]


async def test_conversation_needs_input_filters_before_paging_and_binds_the_cursor(tmp_path):
    goal = await queued_objective(tmp_path)
    database = tmp_path / "zeek.db"
    extend_queue(database, 40)
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "UPDATE zeek_hyper_work_items SET dispatch_state='dispatch_blocked' "
            "WHERE id IN ('scale-work-00001', 'scale-work-00002')"
        )
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        scope = {"conversation_id": detail["conversation_id"]}
        path = ROOT + "/tasks"
        page = (await client.get(path, params={**scope, "limit": 30})).json()
        assert len(page["items"]) == 30 and all(row["activity"] == "ready" for row in page["items"])
        query = {**scope, "limit": 1, "needs_input": True}
        first = await client.get(path, params=query)
        assert first.status_code == 200, first.text
        (item,) = first.json()["items"]
        assert (item["id"], item["activity"]) == ("scale-work-00002", "dispatch_blocked")
        cursor = first.json()["next_cursor"]
        assert cursor
        older = (await client.get(path, params={**query, "cursor": cursor})).json()
        assert [row["id"] for row in older["items"]] == ["scale-work-00001"]
        assert older["next_cursor"] is None
        assert (await client.get(path, params={**scope, "cursor": cursor})).status_code == 400
        incompatible = {**query, "cursor": page["next_cursor"]}
        assert (await client.get(path, params=incompatible)).status_code == 400
        ready = await client.get(path, params={**query, "activity": "ready"})
        assert ready.json()["items"] == []


async def test_full_control_replays_the_complete_original_plan_after_a_later_control_and_restart(
    tmp_path,
):
    goal = await queued_objective(tmp_path)
    extend_queue(tmp_path / "zeek.db", 200)
    path = f"{ROOT}/objectives/{goal}"
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        before = await client.get(path)
        headers = {**key("pause-original"), "If-Match": before.headers["etag"]}
        body = {"database_epoch": (await client.get(ROOT)).json()["database_epoch"]}
        paused = await client.post(path + "/pause", headers=headers, json=body)
        assert paused.status_code == 202
        saved = paused.json()
        assert saved == (await client.get(path)).json() and saved["intent"] == "paused"
        assert saved["planning"] == before.json()["planning"]
        assert (
            len(saved["planning"]["plan"]["proposals"]) == 200
            and "summary" not in saved["planning"]
        )
        stopped = await client.post(
            path + "/stop",
            headers={**key("stop-later"), "If-Match": paused.headers["etag"]},
            params={"plan_view": "summary"},
            json=body,
        )
        assert stopped.status_code == 202 and stopped.json()["intent"] == "stopped"
    fresh = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with fresh.router.lifespan_context(fresh), open_local(fresh) as client:
        replay = await client.post(path + "/pause", headers=headers, json=body)
        assert (
            replay.status_code == 202
            and replay.json() == saved
            and replay.headers["etag"] == paused.headers["etag"]
        )


async def test_objective_item_totals_rebuild_and_follow_committed_changes(tmp_path):
    goal = await queued_objective(tmp_path)
    database = tmp_path / "zeek.db"
    extend_queue(database, 200)
    # An older database or a recovered copy may not yet have the derived count.
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute("DROP TABLE IF EXISTS zeek_hyper_item_totals")
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        other = await accepted(client, epoch, "Another objective", "another")

        async def totals():
            values = []
            for ident in (goal, other):
                result = await client.get(
                    f"{ROOT}/objectives/{ident}", params={"plan_view": "summary"}
                )
                assert result.status_code == 200
                values.append(result.json()["work_item_count"])
            return values

        assert await totals() == [200, 0]
        with closing(sqlite3.connect(database)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            sample = dict(conn.execute("SELECT * FROM zeek_hyper_work_items LIMIT 1").fetchone())
            sample.update(id="unassigned-item-for-count")
            add = (
                f"INSERT INTO zeek_hyper_work_items ({', '.join(sample)}) "
                f"VALUES ({', '.join(':' + k for k in sample)})"
            )
            conn.execute(add, sample)
            assert await totals() == [200, 0]
            conn.rollback()
            assert await totals() == [200, 0]
            with conn:
                conn.execute(add, sample)
            assert await totals() == [201, 0]
            with conn:
                conn.execute(
                    "UPDATE zeek_hyper_work_items SET objective_id=? WHERE id=?",
                    (other, sample["id"]),
                )
            assert await totals() == [200, 1]
            with conn:
                conn.execute("DELETE FROM zeek_hyper_work_items WHERE id=?", (sample["id"],))
            assert await totals() == [200, 0]
