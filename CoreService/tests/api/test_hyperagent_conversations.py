"""A coordination conversation groups independent objectives without sharing their receipts."""

import asyncio
import json
import sqlite3
from contextlib import closing

from sqlalchemy import delete

from tests.api.test_hyperagent_delivery_summary import deliveries
from tests.api.test_hyperagent_dispatch import wait_status
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import planner, wait_plan
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.internal.persistence.tables import idempotency


async def submit(http, epoch, token, text, **query):
    return await http.post(
        ROOT + "/objectives",
        params=query,
        headers=key(token),
        json={"database_epoch": epoch, "text": text},
    )


async def test_conversation_title_uses_its_first_planned_task_summary(tmp_path):
    def summary_for(payload):
        context = json.dumps(payload["messages"])
        if "workflow.md" in context:
            return "  Check session\n workflows  "
        if "upgrade.md" in context:
            return "Review the offline database upgrade"
        return "Check workspace registration"

    async with planner(tmp_path, summary_for=summary_for) as (_, http, _, entered, release):
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        prefix = "Please read the release handoff documents in Release Docs, starting with "
        original = prefix + "workflow.md."
        response = await submit(http, epoch, "a", original, new_conversation=True)
        first = response.json()["objective_id"]
        chat = (await http.get(f"{ROOT}/objectives/{first}")).json()["conversation_id"]
        chat_path = f"{ROOT}/conversations/{chat}"
        await asyncio.wait_for(entered.wait(), 5)
        assert (await http.get(chat_path)).json()["title"] == original
        release.set()
        detail = await wait_plan(http, first, "proposed")
        assert detail["title"] == original
        assert (await http.get(chat_path)).json()["title"] == "Check session workflows"

        response = await submit(http, epoch, "b", prefix + "upgrade.md.", conversation_id=chat)
        sibling = response.json()["objective_id"]
        await wait_plan(http, sibling, "proposed")
        response = await submit(
            http, epoch, "c", prefix + "registration.md.", new_conversation=True
        )
        other = response.json()["objective_id"]
        other_detail = await wait_plan(http, other, "proposed")
        rows = (await http.get(f"{ROOT}/conversations")).json()["items"]
        assert {row["id"]: row["title"] for row in rows} == {
            chat: "Check session workflows",
            other_detail["conversation_id"]: "Check workspace registration",
        }
        sidebar = (await http.get(chat_path, params={"include_activity": True})).json()
        assert sidebar["topic"] == "Review the offline database upgrade"
        groups = {item["objective_id"]: item for item in sidebar["unread"]}
        assert set(groups) == {first, sibling}
        seen = await http.post(
            chat_path + "/read",
            headers=key("view-second-goal"),
            json={
                "database_epoch": epoch,
                "objective_id": sibling,
                "token": groups[sibling]["token"],
            },
        )
        assert seen.status_code == 204
        reopened = (await http.get(chat_path, params={"include_activity": True})).json()
        assert reopened["unread"] == [groups[first]]


async def test_upgrading_old_histories_keeps_each_as_a_separate_conversation(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        goals = [
            (await submit(http, epoch, token, "Repeated title")).json()["objective_id"]
            for token in ("a", "b")
        ]
        reply = (
            await http.post(
                f"{ROOT}/objectives/{goals[0]}/inputs",
                headers=key("notes"),
                json={"database_epoch": epoch, "text": "Keep the original notes."},
            )
        ).json()
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as database, database:
        database.execute("DROP TABLE zeek_hyper_conversation_turns")
        database.execute("DROP TABLE zeek_hyper_conversation_objectives")
        database.execute("DROP TABLE zeek_hyper_conversations")
        database.execute("UPDATE zeek_schema_version SET version_num='current-23'")
    upgrade = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (upgrade["source_revision"], upgrade["target_revision"]) == ("current-23", "current-25")
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        chats = (await http.get(ROOT + "/conversations")).json()["items"]
        assert len({c["id"] for c in chats}) == 2
        assert {c["latest_objective_id"] for c in chats} == set(goals)
        for chat in chats:
            rows = (
                await http.get(ROOT + "/objectives", params={"conversation_id": chat["id"]})
            ).json()["items"]
            assert [r["id"] for r in rows] == [chat["latest_objective_id"]]
            assert chat["objective_count"] == 1
        messages = (await http.get(f"{ROOT}/objectives/{goals[0]}/inputs")).json()["items"]
        assert (messages[0]["id"], messages[0]["text"]) == (
            reply["input_id"],
            "Keep the original notes.",
        )


async def test_current_24_upgrade_preserves_a_chat_with_multiple_goals(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        goal = (await submit(http, epoch, "first", "Prepare notes")).json()["objective_id"]
        chat = (await http.get(f"{ROOT}/objectives/{goal}")).json()["conversation_id"]
        await submit(http, epoch, "second", "Check the release", conversation_id=chat)
        old_summary = (await http.get(f"{ROOT}/conversations/{chat}")).json()
        old_goals = (await http.get(f"{ROOT}/objectives", params={"conversation_id": chat})).json()
        assert old_summary["objective_count"] == 2
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
        db.execute("DROP TABLE zeek_hyper_conversation_turns")
        db.execute("CREATE TEMP TABLE saved AS SELECT * FROM zeek_hyper_conversations")
        db.execute("DROP TABLE zeek_hyper_conversations")
        db.execute(
            "CREATE TABLE zeek_hyper_conversations(id TEXT PRIMARY KEY,first_objective_id TEXT "
            "NOT NULL UNIQUE REFERENCES zeek_hyper_objectives(id),"
            "latest_objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),"
            "objective_count INTEGER NOT NULL "
            "CHECK(objective_count>0),updated_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO zeek_hyper_conversations SELECT id,first_objective_id,"
            "latest_objective_id,objective_count,updated_at FROM saved"
        )
        db.execute("UPDATE zeek_schema_version SET version_num='current-24'")
    upgraded = await asyncio.to_thread(DatabaseMaintenance(settings).upgrade)
    assert (upgraded["source_revision"], upgraded["target_revision"]) == (
        "current-24",
        "current-25",
    )
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        assert (await http.get(f"{ROOT}/conversations/{chat}")).json() == old_summary
        assert (
            await http.get(f"{ROOT}/objectives", params={"conversation_id": chat})
        ).json() == old_goals
        assert (await http.get(f"{ROOT}/conversations/{chat}/turns")).json()["items"] == []


async def test_chats_keep_independent_goals_and_followups_after_restart(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        created = await submit(http, epoch, "first", "Check the API.", new_conversation=True)
        assert created.status_code == 202, created.text
        one = created.json()["objective_id"]
        chat = (await http.get(f"{ROOT}/objectives/{one}")).json()["conversation_id"]
        other = (
            await submit(http, epoch, "other", "Inspect billing.", new_conversation=True)
        ).json()["objective_id"]
        other_chat = (await http.get(f"{ROOT}/objectives/{other}")).json()["conversation_id"]
        assert chat != other_chat
        results = await asyncio.gather(
            *(
                submit(http, epoch, name, label, conversation_id=chat)
                for name, label in [("web", "Check the page."), ("readme", "Check the guide.")]
            )
        )
        assert all(r.status_code == 202 for r in results)
        two, three = (r.json()["objective_id"] for r in results)
        assert len({one, two, three}) == 3
        follow = await http.post(
            f"{ROOT}/objectives/{two}/inputs",
            headers=key("follow"),
            json={"database_epoch": epoch, "text": "Also inspect the chart."},
        )
        assert (follow.status_code, follow.json()["input_revision"]) == (202, 2)
        assert (await http.get(f"{ROOT}/conversations/{chat}")).json()["latest_objective_id"] == two
        stopped = await http.post(
            f"{ROOT}/objectives/{one}/stop",
            headers={**key("stop"), "If-Match": '"1"'},
            json={"database_epoch": epoch},
        )
        assert stopped.status_code == 202, stopped.text
    second = create_app(settings, start_executor=False)
    async with second.router.lifespan_context(second), open_local(second) as http:
        chats = (await http.get(ROOT + "/conversations")).json()["items"]
        assert [(c["id"], c["title"], c["objective_count"]) for c in chats] == [
            (chat, "Check the API.", 3),
            (other_chat, "Inspect billing.", 1),
        ]
        first_page = (await http.get(ROOT + "/conversations", params={"limit": 1})).json()
        last_page = (
            await http.get(ROOT + "/conversations", params={"cursor": first_page["next_cursor"]})
        ).json()
        assert (
            first_page["items"] + last_page["items"] == chats and last_page["next_cursor"] is None
        )
        path = ROOT + "/objectives"
        page = (await http.get(path, params={"conversation_id": chat, "limit": 2})).json()
        assert len(page["items"]) == 2 and page["next_cursor"]
        older = (
            await http.get(path, params={"conversation_id": chat, "cursor": page["next_cursor"]})
        ).json()
        goals = {g["id"]: g for g in page["items"] + older["items"]}
        assert set(goals) == {one, two, three}
        assert {g["conversation_id"] for g in goals.values()} == {chat}
        assert (goals[one]["intent"], goals[two]["intent"]) == ("stopped", "active")
        history_path = f"{ROOT}/conversations/{chat}/inputs"
        history_first = (
            await http.get(history_path, params={"include_receipts": True, "limit": 2})
        ).json()
        more = {"include_receipts": True, "cursor": history_first["next_cursor"]}
        history_last = (await http.get(history_path, params=more)).json()
        assert len(history_first["items"]) == len(history_last["items"]) == 2
        assert {
            item["objective_id"] for item in history_first["items"] + history_last["items"]
        } == set(goals)
        foreign = await http.get(f"{ROOT}/conversations/{other_chat}/inputs", params=more)
        assert foreign.status_code == 400
        assert (
            await http.get(
                path, params={"conversation_id": other_chat, "cursor": page["next_cursor"]}
            )
        ).status_code == 400
        for goal, expected in [
            (one, ["Check the API."]),
            (two, ["Also inspect the chart.", "Check the page."]),
        ]:
            history = (await http.get(f"{path}/{goal}/inputs")).json()["items"]
            assert [row["text"] for row in history] == expected


async def test_new_goal_retries_cannot_duplicate_or_move_it_to_another_chat(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        chats = []
        for token in ["A", "B"]:
            goal = (await submit(http, epoch, token, "Same title")).json()["objective_id"]
            chats.append((await http.get(f"{ROOT}/objectives/{goal}")).json()["conversation_id"])
        responses = await asyncio.gather(
            *(
                submit(http, epoch, "retry", "New milestone", conversation_id=chats[0])
                for _ in range(2)
            )
        )
        assert [r.status_code for r in responses] == [202, 202]
        assert responses[0].json() == responses[1].json()
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(delete(idempotency))
        assert (
            await submit(http, epoch, "retry", "New milestone", conversation_id=chats[0])
        ).json() == responses[0].json()
        for query in [{"conversation_id": chats[1]}, {"new_conversation": True}, {}]:
            assert (await submit(http, epoch, "retry", "New milestone", **query)).status_code == 409
        assert (
            await submit(http, epoch, "absent", "Never created", conversation_id="missing")
        ).status_code == 404
        assert (
            await submit(
                http,
                epoch,
                "ambiguous",
                "Never created",
                conversation_id=chats[0],
                new_conversation=True,
            )
        ).status_code == 422
        assert [
            (await http.get(f"{ROOT}/conversations/{chat}")).json()["objective_count"]
            for chat in chats
        ] == [2, 1]


async def test_a_delivered_goal_keeps_its_own_evidence_when_the_same_chat_starts_another(tmp_path):
    async with deliveries(tmp_path) as (_, http, goal, epoch, work, _, requirements, _):
        for task in work:
            await wait_status(http, task["run_id"], "succeeded")
        path = ROOT + "/objectives/" + goal
        original = (await http.get(path)).json()
        assert original["closure"] == "completed"
        receipt = original["completion"]["id"]
        outcomes = f"/deliveries/{receipt}/outcomes"
        before = (await http.get(path + outcomes)).json()
        assert [r["requirement"] for r in before["items"]] == requirements
        response = await submit(
            http,
            epoch,
            "another-goal",
            "Check the next release.",
            conversation_id=original["conversation_id"],
        )
        assert response.status_code == 202, response.text
        second = ROOT + "/objectives/" + response.json()["objective_id"]
        sibling = (await http.get(second)).json()
        assert sibling["id"] != goal and sibling["conversation_id"] == original["conversation_id"]
        assert sibling["closure"] == "open" and not sibling.get("completion")
        assert (await http.get(second + outcomes)).status_code == 404
        assert (await http.get(path)).json()["completion"] == original["completion"]
        assert (await http.get(path + outcomes)).json() == before
