"""Control a real waiting workspace task while an ordinary restart checks its checkpoint."""

import asyncio
import json
import sqlite3
from contextlib import closing
from time import perf_counter
from unittest.mock import AsyncMock

import pytest
from langgraph.checkpoint.base import WRITES_IDX_MAP, empty_checkpoint
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Interrupt

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.capabilities.models.api.models import NativeAdapterImports
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.connections import ManagedSqliteSaver
from zeekagent.modules.storage.internal.persistence.hyperagent.reference_recovery import (
    ReferenceInventory,
)


async def test_failed_reference_repair_releases_directory_for_restart(tmp_path, monkeypatch):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, start_executor=False)
    attempted = asyncio.Event()

    async def fail_repair(inventory):
        attempted.set()
        raise RuntimeError("reference repair failed")

    try:
        with monkeypatch.context() as fault:
            fault.setattr(ReferenceInventory, "pending", AsyncMock(return_value=True))
            fault.setattr(ReferenceInventory, "run", fail_repair)
            with pytest.raises(RuntimeError, match="reference repair failed"):
                async with app.router.lifespan_context(app):
                    await asyncio.wait_for(attempted.wait(), 5)

        reopened = create_app(settings, start_executor=False)
        async with reopened.router.lifespan_context(reopened):
            assert await reopened.state.connections.ready()
    finally:
        await app.state.connections.close()


async def waiting_project(root, *, answered=False):
    project = root / "ledger"

    async def question(_):
        return tool_stream([("ask_user", {"prompt": "Which release?"})])

    proposals = [{"outcome": "Inspect the release", "workspace_reference": str(project)}]
    async with dispatch_service(root, proposals, main_reply=question) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect the release in "{project}".', "release")
        item = await wait_task(app, client, goal, "dispatched")
        task = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        run = await wait_status(client, task["run_id"], "waiting_input")
        if answered:
            app.state.runs.claim = AsyncMock(return_value=None)
            questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
            answer = await client.post(
                f"/api/v1/runs/{run['id']}/inputs",
                headers={**key("saved-answer"), "If-Match": f'"{run["version"]}"'},
                json={
                    "kind": "answer",
                    "expected_generation": run["generation"],
                    "question_id": questions[0]["id"],
                    "input": {"content_blocks": [{"type": "text", "text": "May."}]},
                },
            )
            assert answer.status_code == 202, answer.text
        await app.state.runs.finish(
            run["id"], run["generation"], "recovery_required", "Interrupted for restart."
        )
        return goal, task["id"], run, epoch


def add_waiting_sessions(root, run, count, *, interrupted=0):
    """Bulk-load independent waiting sessions with the same shape as the native question."""
    with closing(sqlite3.connect(root / "zeek.db")) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        selection = [
            ("zeek_sessions", "id", run["session_id"]),
            ("zeek_turns", "id", run["turn_id"]),
            ("zeek_graph_threads", "thread_id", run["thread_id"]),
            ("zeek_runs", "id", run["id"]),
            ("zeek_run_questions", "run_id", run["id"]),
        ]
        templates = [
            dict(db.execute(f"SELECT * FROM {table} WHERE {field}=?", (value,)).fetchone())
            for table, field, value in selection
        ]
        saved_run = json.loads(templates[3]["snapshot_json"])
        rows = [[] for _ in templates]
        checkpoints, writes = [], []
        serde = JsonPlusSerializer()
        for index in range(count):
            sid, tid, thread, rid, qid = (
                f"{p}-waiting-{index:05}" for p in ("s", "t", "thread", "zrun", "q")
            )
            status = "recovery_required" if index < interrupted else "waiting_input"
            original = dict(
                saved_run, id=rid, session_id=sid, turn_id=tid, thread_id=thread, status=status
            )
            for field in (
                "execution_limit",
                "execution_limit_ref",
                "pending_hyper_adoption",
                "development_id",
            ):
                original.pop(field, None)
            original["checkpoint_ref"] = dict(original["checkpoint_ref"], thread_id=thread)
            checkpoint = empty_checkpoint()
            checkpoint["id"] = original["checkpoint_ref"]["checkpoint_id"]
            checkpoint["channel_values"].update(
                run_id=rid,
                generation=original["generation"],
                config_digest=original["config_digest"],
            )
            native = (thread, "", checkpoint["id"])
            checkpoints.append(
                (*native, *serde.dumps_typed(checkpoint), b'{"step":1,"source":"loop"}')
            )
            question = Interrupt(value={"kind": "question", "question_id": qid}, id=qid)
            writes.append(
                (
                    *native,
                    rid,
                    WRITES_IDX_MAP["__interrupt__"],
                    "__interrupt__",
                    *serde.dumps_typed((question,)),
                )
            )
            overrides = [
                dict(id=sid, workspace_id=None, working_copy_id=None, active_run_id=rid),
                dict(id=tid, session_id=sid, effective_run_id=rid),
                dict(thread_id=thread, session_id=sid),
                dict(
                    id=rid,
                    session_id=sid,
                    turn_id=tid,
                    thread_id=thread,
                    slot_session_id=sid,
                    status=status,
                    snapshot_json=json.dumps(original),
                ),
                dict(id=qid, run_id=rid, input_id=None),
            ]
            for batch, template, values in zip(rows, templates, overrides, strict=True):
                batch.append(tuple((template | values).values()))
        for (name, _, _), template, batch in zip(selection, templates, rows, strict=True):
            columns = ",".join(template)
            placeholders = ",".join("?" for _ in template)
            db.executemany(
                f"INSERT INTO {name} ({columns}) VALUES ({placeholders})",
                batch,
            )
        db.executemany(
            "INSERT INTO checkpoints(thread_id,checkpoint_ns,checkpoint_id,"
            "type,checkpoint,metadata) "
            "VALUES (?,?,?,?,?,?)",
            checkpoints,
        )
        db.executemany(
            "INSERT INTO writes(thread_id,checkpoint_ns,checkpoint_id,"
            "task_id,idx,channel,type,value) "
            "VALUES (?,?,?,?,?,?,?,?)",
            writes,
        )
        db.commit()


@pytest.mark.parametrize("blocked_reads", [1, 4])
async def test_slow_checkpoints_allow_controls_and_never_restart_a_stopped_workspace(
    tmp_path, monkeypatch, blocked_reads
):
    goal, task, run, epoch = await waiting_project(tmp_path)
    await asyncio.to_thread(add_waiting_sessions, tmp_path, run, 999, interrupted=blocked_reads - 1)
    slow_threads = {run["thread_id"], *(f"thread-waiting-{i:05}" for i in range(blocked_reads - 1))}
    observed = set()
    entered, release = asyncio.Event(), asyncio.Event()
    native = ManagedSqliteSaver.aget_tuple

    async def slow(self, config, *args, **kwargs):
        thread = config["configurable"]["thread_id"]
        if thread in slow_threads:
            observed.add(thread)
            if observed == slow_threads:
                entered.set()
            await release.wait()
            raise ValueError("Unreadable retained checkpoint")
        return await native(self, config, *args, **kwargs)

    monkeypatch.setattr(ManagedSqliteSaver, "aget_tuple", slow)
    app = create_app(AppSettings(data_dir=tmp_path))
    lifespan = app.router.lifespan_context(app)
    start = perf_counter()
    startup = asyncio.create_task(lifespan.__aenter__())
    try:
        await asyncio.wait_for(entered.wait(), 10)
        done, _ = await asyncio.wait({startup}, timeout=2)
        assert startup in done, (
            "A blocked checkpoint still prevents the HTTP service from accepting controls"
        )
        await startup
        async with open_local(app) as client:
            progress = (await client.get(ROOT)).json()["startup_recovery"]
            assert (
                progress["phase"] == "checking"
                and progress["total"] == 1000
                and progress["remaining"] >= 1
            )
            assert (await client.get(f"{ROOT}/tasks/{task}")).json()[
                "activity"
            ] == "checking_startup"
            query_at = perf_counter()
            stopped = await change(
                client, f"{ROOT}/tasks/{task}", "stop", epoch, "stop-before-check"
            )
            assert stopped.status_code == 202, stopped.text
            stop_at = perf_counter()
            assert (await client.get(f"{ROOT}/tasks/{task}")).json()["intent"] == "stopped"
            async with asyncio.timeout(12):
                while True:
                    if (await client.get(ROOT)).json()["startup_recovery"][
                        "remaining"
                    ] == blocked_reads:
                        break
                    await asyncio.sleep(0.05)
            release.set()
            async with asyncio.timeout(10):
                while True:
                    if (await client.get(ROOT)).json()["startup_recovery"]["phase"] == "completed":
                        break
                    await asyncio.sleep(0.05)
            settled = (await client.get(ROOT)).json()["startup_recovery"]
            assert settled == {
                "phase": "completed",
                "total": 1000,
                "remaining": 0,
                "needs_review": blocked_reads - 1,
            }
            current = await wait_status(client, run["id"], "cancelled")
            assert (
                current["generation"] == run["generation"]
                and current["checkpoint_sync"] == run["checkpoint_sync"]
            )
            assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
            print(
                f"Startup to first query {(query_at - start) * 1000:.1f} ms, "
                f"durable stop {(stop_at - start) * 1000:.1f} ms, "
                f"reconciliation {(perf_counter() - start) * 1000:.1f} ms"
            )
    finally:
        release.set()
        await startup
        await lifespan.__aexit__(None, None, None)


@pytest.mark.parametrize("missing", [True, False], ids=["missing", "retained"])
async def test_queued_answer_only_runs_when_its_checkpoint_is_retained(
    tmp_path, monkeypatch, missing
):
    _, _, run, _ = await waiting_project(tmp_path, answered=True)

    def marker():
        with closing(
            sqlite3.connect((tmp_path / "zeek.db").as_uri() + "?mode=ro", uri=True)
        ) as conn:
            return conn.execute(
                "SELECT status FROM zeek_run_continuations WHERE run_id=?", (run["id"],)
            ).fetchone()[0]

    assert await asyncio.to_thread(marker) == "queued"
    if missing:
        monkeypatch.setattr(ManagedSqliteSaver, "aget_tuple", AsyncMock(return_value=None))
    finish = AsyncMock(return_value=chat_stream())
    async with dispatch_service(tmp_path, [], main_reply=finish) as (_, client, *_):
        async with asyncio.timeout(8):
            while True:
                progress = (await client.get(ROOT)).json()["startup_recovery"]
                if progress["phase"] == "completed":
                    break
                await asyncio.sleep(0.05)
        if missing:
            assert await asyncio.to_thread(marker) == "blocked"
            assert (await client.get("/api/v1/runs/" + run["id"])).json()[
                "status"
            ] == "recovery_required"
            assert progress["needs_review"] == 1
            finish.assert_not_called()
        else:
            settled = await wait_status(client, run["id"], "succeeded")
            assert settled["generation"] == run["generation"]
            assert await asyncio.to_thread(marker) == "consumed"
            assert progress["needs_review"] == 0
            finish.assert_awaited_once()


async def test_interrupted_startup_resumes_the_unchecked_run_on_the_next_boot(
    tmp_path, monkeypatch
):
    _, task, run, _ = await waiting_project(tmp_path)
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    read = ManagedSqliteSaver.aget_tuple
    prepared = []
    prepare = NativeAdapterImports.prepare

    def observe_import(self, binding):
        prepared.append(binding.model_ref)
        prepare(self, binding)

    async def blocked(self, config, *args, **kwargs):
        if config["configurable"]["thread_id"] == run["thread_id"]:
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return await read(self, config, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ManagedSqliteSaver, "aget_tuple", blocked)
        patch.setattr(NativeAdapterImports, "prepare", observe_import)
        app = create_app(AppSettings(data_dir=tmp_path))
        async with app.router.lifespan_context(app), open_local(app) as client:
            await asyncio.wait_for(entered.wait(), 8)
            assert prepared == ["first/test-model"]
            assert (await client.get(f"{ROOT}/tasks/{task}")).json()[
                "activity"
            ] == "checking_startup"
        assert cancelled.is_set()

    async with dispatch_service(tmp_path, []) as (_, client, _, invoked, _):
        async with asyncio.timeout(8):
            while True:
                result = (await client.get(ROOT)).json()["startup_recovery"]
                if result["phase"] == "completed":
                    break
                await asyncio.sleep(0.05)
        assert result == {"phase": "completed", "total": 1, "remaining": 0, "needs_review": 0}
        reviewed = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        assert reviewed["status"] == "waiting_input" and reviewed["generation"] == run["generation"]
        assert not invoked.is_set()


@pytest.mark.parametrize("corrupt", [False, True], ids=["held", "unreadable"])
async def test_restore_review_keeps_interrupted_model_idle_and_controls_available(
    tmp_path, monkeypatch, corrupt
):
    _, _, run, _ = await waiting_project(tmp_path)
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db:
        review = {"invalid": True} if corrupt else [run["id"]]
        db.execute(
            "INSERT OR REPLACE INTO zeek_service_meta(key,value_json) VALUES (?,?)",
            ("restore_pending_run_ids", json.dumps(review)),
        )
        db.commit()
    prepared = []
    monkeypatch.setattr(
        NativeAdapterImports, "prepare", lambda _, binding: prepared.append(binding)
    )
    app = create_app(AppSettings(data_dir=tmp_path))
    async with app.router.lifespan_context(app), open_local(app) as client:
        response = await client.get(f"/api/v1/runs/{run['id']}")
        assert response.status_code == 200 and response.json()["status"] == "recovery_required"
        assert response.json()["generation"] == run["generation"]
        assert not prepared
