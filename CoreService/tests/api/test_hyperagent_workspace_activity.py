"""Activity and legacy messages retain the owning conversation's scope."""

from tests.api.test_hyperagent_conversation_turns import send
from tests.api.test_hyperagent_conversations import submit
from tests.api.test_hyperagent_notifications import page as notifications
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import planner, wait_plan
from tests.api.test_hyperagent_targets import register
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def test_activity_pages_work_from_each_objective_without_leaking_another_conversation(
    tmp_path,
):
    workspace = tmp_path / "ledger"
    proposal = {"outcome": "Check the closing balance", "workspace_reference": str(workspace)}
    async with planner(tmp_path, [proposal]) as (_, http, _, _, release):
        await register(http, workspace)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        release.set()

        async def create(token, **scope):
            result = await submit(
                http, epoch, token, f'Inspect the ledger in "{workspace}". {token}', **scope
            )
            assert result.status_code == 202, result.text
            return await wait_plan(http, result.json()["objective_id"], "proposed")

        first = await create("first", new_conversation=True)
        chat = first["conversation_id"]
        second = await create("second", conversation_id=chat)
        foreign = await create("foreign", new_conversation=True)
        path = ROOT + "/tasks"
        newest = await http.get(path, params={"conversation_id": chat, "limit": 1})
        assert newest.status_code == 200, newest.text
        (new_item,) = newest.json()["items"]
        assert new_item["objective_id"] == second["id"]
        next_cursor = newest.json()["next_cursor"]
        older = await http.get(
            path, params={"conversation_id": chat, "cursor": next_cursor, "limit": 1}
        )
        assert older.status_code == 200, older.text
        (old_item,) = older.json()["items"]
        assert old_item["objective_id"] == first["id"]
        assert old_item["created_at"] <= new_item["created_at"] and not older.json()["next_cursor"]
        crossed = await http.get(
            path, params={"conversation_id": foreign["conversation_id"], "cursor": next_cursor}
        )
        assert crossed.status_code in {400, 409, 410}, crossed.text


async def test_pending_notices_follow_the_selected_conversation(tmp_path):
    proposal = {"outcome": "Check the balance", "workspace_reference": "project"}
    async with planner(tmp_path, [proposal]) as (_, http, _, _, release):
        await register(http, tmp_path / "west" / "project")
        await register(http, tmp_path / "east" / "project")
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        release.set()

        async def create(token, **scope):
            response = await submit(http, epoch, token, "Inspect project.", **scope)
            assert response.status_code == 202, response.text
            return await wait_plan(http, response.json()["objective_id"], "proposed")

        one = await create("west", new_conversation=True)
        two = await create("east", new_conversation=True)
        (left,) = (
            await notifications(http, conversation_id=one["conversation_id"], pending_only=True)
        )["items"]
        (right,) = (
            await notifications(http, conversation_id=two["conversation_id"], pending_only=True)
        )["items"]
        assert left["objective_id"] == one["id"] and right["objective_id"] == two["id"]
        assert left["source"]["id"] != right["source"]["id"]


async def test_standalone_messages_page_across_objectives_and_leave_chat_turns_separate(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await submit(
            http, epoch, "first", "The first legacy request.", new_conversation=True
        )
        goal = first.json()["objective_id"]
        chat = (await http.get(f"{ROOT}/objectives/{goal}")).json()["conversation_id"]
        await submit(http, epoch, "later", "A later legacy request.", conversation_id=chat)
        await submit(http, epoch, "foreign", "A private request.", new_conversation=True)
        turn = await send(http, epoch, "A normal turn.", "turn", chat=chat)
        path = f"{ROOT}/conversations/{chat}/inputs"
        latest = await http.get(path, params={"limit": 1})
        assert latest.status_code == 200, latest.text
        (later,) = latest.json()["items"]
        previous = await http.get(path, params={"limit": 1, "cursor": latest.json()["next_cursor"]})
        assert previous.status_code == 200, previous.text
        (earlier,) = previous.json()["items"]
        assert (earlier["text"], later["text"]) == (
            "The first legacy request.",
            "A later legacy request.",
        )
        assert earlier["objective_id"] == goal != later["objective_id"]
        assert not previous.json()["next_cursor"]
        turns = (await http.get(f"{ROOT}/conversations/{chat}/turns")).json()["items"]
        assert [item["id"] for item in turns] == [turn["turn_id"]]


async def test_a_recorded_status_question_remains_answerable_in_the_chat_transcript(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        first = await submit(http, epoch, "first", "Review the release.", new_conversation=True)
        goal = first.json()["objective_id"]
        chat = (await http.get(f"{ROOT}/objectives/{goal}")).json()["conversation_id"]
        status = await http.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("read-status"),
            json={"database_epoch": epoch, "text": "/status", "interpretation": "conversation"},
        )
        assert status.is_success, status.text
        history = await http.get(f"{ROOT}/conversations/{chat}/inputs")
        assert history.status_code == 200, history.text
        current, original = history.json()["items"]
        assert current["text"] == "/status" and current["objective_id"] == goal
        assert current["inquiry"]["kind"] == "status"
        assert current["inquiry"]["snapshot"]["closure"] == "open"
        assert original["text"] == "Review the release." and "inquiry" not in original
