"""Inspect the evidence of the final planning request through its own receipt and source."""

from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_planning_windows import (
    CHANGE,
    HANDOFF,
    OLD,
    PRODUCER,
    append_correction,
    history,
    window_service,
)


async def sources(client, goal, job):
    route = f"{ROOT}/objectives/{goal}/context"
    decisions = (await client.get(route)).json()["items"]
    receipt = next(r["id"] for r in decisions if r["job_id"] == job)
    items = (await client.get(f"{route}/{receipt}/sources")).json()["items"]
    return f"{route}/{receipt}", {
        r["input_revision"]: r for r in items if r["kind"] == "user_input"
    }


async def test_inspector_pages_only_the_exact_original_passages_used_in_the_final_plan(tmp_path):
    async with window_service(tmp_path) as (client, calls, _, _):
        goal, _, epoch, originals = await append_correction(client)
        detail = await wait_plan(client, goal, "proposed")
        uri, inputs = await sources(client, goal, detail["planning"]["job_id"])
        count = len(calls)
        assert all(item.get("has_planning_passages") for item in inputs.values())
        path = f"{uri}/inputs/{inputs[1]['input_id']}/passages"
        first = await client.get(path, params={"limit": 1})
        assert first.status_code == 200, first.text
        page = first.json()
        assert (page["mode"], page["input_revision"]) == ("excerpts", 1)
        assert page["items"] == [{"start": 0, "end": len(PRODUCER), "text": PRODUCER}]
        rest = (await client.get(path, params={"limit": 1, "cursor": page["next_cursor"]})).json()
        assert rest["items"] == [
            {"start": originals[0].index(OLD), "end": len(originals[0]), "text": OLD}
        ]
        assert rest["next_cursor"] is None
        second = f"{uri}/inputs/{inputs[2]['input_id']}/passages"
        full = (await client.get(second)).json()
        assert full["mode"] == "full" and full["items"][0]["text"] == originals[1]
        assert (await client.get(second, params={"cursor": page["next_cursor"]})).status_code == 400
        assert len(calls) == count
        other = await accepted(client, epoch, originals[0], "separate-source")
        assert (await client.get(path.replace(goal, other))).status_code == 404
        assert (
            await client.get(path.replace(inputs[1]["input_id"], "unrelated-input"))
        ).status_code == 404
        earlier = (await client.get(f"{ROOT}/objectives/{goal}/context")).json()["items"][-1]["id"]
        assert (await client.get(path.replace(uri.split("/")[-1], earlier))).status_code == 404


async def test_full_planning_input_excludes_report_only_text_at_its_original_offsets(tmp_path):
    async with window_service(tmp_path) as (client, _, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, history("winter", PRODUCER, OLD), "initial")
        await wait_plan(client, goal, "proposed")
        note = 'In the final summary, include the note "PORT_FINAL_827".'
        original = "\U0001f6a2 " + history("autumn", CHANGE, note, HANDOFF)
        path = f"{ROOT}/objectives/{goal}"
        response = await client.post(
            path + "/inputs",
            headers=key("change"),
            json={"database_epoch": epoch, "text": original},
        )
        assert response.status_code == 202
        detail = await wait_plan(client, goal, "proposed")
        uri, inputs = await sources(client, goal, detail["planning"]["job_id"])
        view = await client.get(f"{uri}/inputs/{inputs[2]['input_id']}/passages")
        assert view.status_code == 200, view.text
        expected = original.replace(note, " " * len(note))
        assert view.json()["mode"] == "full"
        assert view.json()["original_differs"] is True
        assert view.json()["items"] == [{"start": 0, "end": len(original), "text": expected}]
        assert any(
            row["text"] == original for row in (await client.get(path + "/inputs")).json()["items"]
        )


async def test_failed_synthesis_never_exposes_excerpts_as_a_published_decision(tmp_path):
    async with window_service(tmp_path, defect="unseen") as (client, _, _, _):
        goal, _, _, _ = await append_correction(client)
        detail = await wait_plan(client, goal, "blocked")
        uri, inputs = await sources(client, goal, detail["planning"]["job_id"])
        assert not any(row.get("has_planning_passages") for row in inputs.values())
        assert (
            await client.get(f"{uri}/inputs/{inputs[1]['input_id']}/passages")
        ).status_code == 404


async def test_source_read_as_background_has_no_final_excerpts(tmp_path):
    async with window_service(tmp_path) as (client, _, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, history("winter", PRODUCER, OLD), "original")
        await wait_plan(client, goal, "proposed")
        path = f"{ROOT}/objectives/{goal}"
        for token, message in [
            ("background", history("summer", "Archived observations.")),
            ("correction", history("autumn", CHANGE, HANDOFF)),
        ]:
            response = await client.post(
                path + "/inputs",
                headers=key(token),
                json={"database_epoch": epoch, "text": message},
            )
            assert response.status_code == 202
            detail = await wait_plan(client, goal, "proposed")
        uri, inputs = await sources(client, goal, detail["planning"]["job_id"])
        view = await client.get(f"{uri}/inputs/{inputs[2]['input_id']}/passages")
        assert view.status_code == 200
        assert view.json()["mode"] == "excerpts" and view.json()["items"] == []


async def test_fallback_rereads_history_and_only_its_completed_plan_owns_the_excerpts(tmp_path):
    async with window_service(tmp_path, failover=True) as (client, calls, _, _):
        goal, path, _, _ = await append_correction(client)
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert plan["status"] == "proposed" and plan["model_ref"] == "second/test-model", plan
        assert {host for host, _, prompt in calls if "Source pages:\n" in prompt} == {
            "first.example.test",
            "second.example.test",
        }
        assert {cap for _, cap, _ in calls} == {128_000}
        records = (await client.get(path + "/context")).json()["items"]
        receipts = [r for r in records if r["job_id"] == plan["job_id"]]
        assert len(receipts) == 2
        for receipt in receipts:
            uri = f"{path}/context/{receipt['id']}"
            source = (await client.get(uri + "/sources")).json()["items"][0]
            excerpts = await client.get(f"{uri}/inputs/{source['input_id']}/passages")
            if receipt["model_ref"] == plan["model_ref"]:
                assert source["has_planning_passages"] and excerpts.status_code == 200
                assert [span["text"] for span in excerpts.json()["items"]] == [PRODUCER, OLD]
            else:
                assert not source.get("has_planning_passages") and excerpts.status_code == 404
