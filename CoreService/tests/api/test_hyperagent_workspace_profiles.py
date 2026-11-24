"""Route only user-confirmed aliases of live workspace identities."""

import asyncio

import pytest

from tests.api.test_hyperagent_directed_inputs import send, source_record
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key, open_local
from tests.api.test_hyperagent_planning import planner, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def profile(client, path, *, description="", aliases=(), name="project"):
    path.mkdir(parents=True)
    response = await client.post(
        "/api/v1/workspaces",
        headers=key(path.parent.name),
        json={
            "root_path": str(path),
            "name": name,
            "description": description,
            "aliases": list(aliases),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def patch(client, workspace, **values):
    return await client.patch(
        f"/api/v1/workspaces/{workspace['id']}",
        headers={"If-Match": f'"{workspace["version"]}"'},
        json=values,
    )


async def test_registered_profile_persists_and_an_exact_alias_reaches_only_its_original_workspace(
    tmp_path,
):
    alias = "\u652f\u4ed8\u4e3b\u7ebf"
    request = f"\u8bf7\u5728{alias}\u4fee\u590d\u9000\u6b3e\u3002"
    plan = [{"outcome": "Inspect refunds", "workspace_reference": alias}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        owner = await profile(
            client, tmp_path / "live" / "project", description="Payment refunds", aliases=[alias]
        )
        await profile(
            client,
            tmp_path / "lab" / "project",
            description="Experimental payment refunds",
            aliases=["Lab"],
        )
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, request, "refund")
        (work,) = await dispatched(client, goal, 1)
        assert work["workspace_id"] == owner["id"]
        (resolution,) = (await placements(client, goal))["items"]
        assert resolution["basis"] == "alias"
        await wait_status(client, work["run_id"], "succeeded")
        native = (await client.get(f"/api/v1/sessions/{work['session_id']}/messages")).json()[
            "items"
        ]
        assert [m["content_blocks"][0]["text"] for m in native if m["role"] == "user"] == [request]
        unchanged = await patch(client, owner, aliases=[alias], description="Payment refunds")
        assert unchanged.status_code == 200 and unchanged.json()["version"] == owner["version"]
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        saved = (await client.get("/api/v1/workspaces/" + owner["id"])).json()
        assert saved["description"] == "Payment refunds" and saved["aliases"] == [alias]
        assert saved["modified_at"] == owner["modified_at"]
        assert [
            w["id"]
            for w in (await client.get(ROOT + "/workspaces", params={"query": alias})).json()[
                "items"
            ]
        ] == [owner["id"]]
        assert {
            w["id"]
            for w in (await client.get(ROOT + "/workspaces", params={"query": "refunds"})).json()[
                "items"
            ]
        } > {owner["id"]}


@pytest.mark.parametrize("kind", ["alias", "chinese", "path", "id", "alternate", "quoted-prefix"])
async def test_work_explicitly_excludes_one_workspace_and_still_reaches_the_named_recipient(
    tmp_path, kind
):
    proposals = []
    async with dispatch_service(tmp_path, proposals) as (_, client, *_):
        excluded = await profile(
            client,
            tmp_path / "live" / "project",
            aliases=["Main ledger", "\u652f\u4ed8\u4e3b\u7ebf", "Refund lab archive"],
        )
        lab = await profile(
            client, tmp_path / "lab" / "project", aliases=["Refund lab", "\u652f\u4ed8\u5b9e\u9a8c"]
        )
        unsafe_ref = {
            "alias": "Main ledger",
            "chinese": "\u652f\u4ed8\u4e3b\u7ebf",
            "path": excluded["root_path"],
            "id": excluded["id"],
            "alternate": excluded["id"],
            "quoted-prefix": "Refund lab archive",
        }[kind]
        safe_ref = "\u652f\u4ed8\u5b9e\u9a8c" if kind == "chinese" else "Refund lab"
        if kind == "chinese":
            request = (
                f"\u4e0d\u8981\u5728{unsafe_ref}\u4fee\u590d\u9000\u6b3e\u3002"
                f"\u8bf7\u5728{safe_ref}\u6838\u5bf9\u9000\u6b3e\u3002"
            )
        elif kind == "alternate":
            request = (
                f'Do not use workspace "Main ledger". Its ID is {unsafe_ref}. '
                f"Avoid Refund laboratory. Ask {safe_ref} to verify refunds."
            )
        else:
            request = (
                f'Do not use workspace "{unsafe_ref}". '
                f"Ask {safe_ref} to verify refunds without deleting records."
            )
        proposals.extend(
            [
                {"outcome": "Misplaced suggestion", "workspace_reference": unsafe_ref},
                {"outcome": "Verify refunds", "workspace_reference": safe_ref},
            ]
        )
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, request, "route")
        result = await wait_plan(client, goal, "proposed")
        assert result["work_item_count"] == 1
        rejected, allowed = (await placements(client, goal))["items"]
        assert rejected["state"] == "needs_reference" and not rejected["candidates"]
        assert allowed["workspace"]["id"] == lab["id"]
        (task,) = await dispatched(client, goal, 1)
        assert task["workspace_id"] == lab["id"]
        await wait_status(client, task["run_id"], "succeeded")


async def test_description_suggests_candidates_and_a_changed_profile_invalidates_a_frozen_answer(
    tmp_path,
):
    plan = [{"outcome": "Inspect billing", "workspace_reference": "refunds"}]
    async with planner(tmp_path, plan) as (_, client, _, _, release):
        release.set()
        owner = await profile(
            client,
            tmp_path / "live" / "project",
            description="Production refunds",
            aliases=["Main ledger"],
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Check refunds.", "pick")
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        (frozen,) = (await placements(client, goal))["items"]
        assert frozen["state"] == "needs_choice"
        assert [(c["description"], c["aliases"]) for c in frozen["candidates"]] == [
            ("Production refunds", ["Main ledger"])
        ]
        saved = await patch(client, owner, aliases=["New ledger"])
        assert saved.status_code == 200, saved.text
        assert (await patch(client, owner, description="Lost edit")).status_code == 412
        lookup = f"{ROOT}/objectives/{goal}/target-resolutions"
        old = await client.post(
            f"{lookup}/{frozen['id']}/answer",
            headers=edit("stale", frozen),
            json={"database_epoch": epoch, "text": "1"},
        )
        assert old.status_code == 409
        fresh = await client.post(
            lookup,
            headers=edit("look-again", frozen),
            json={"database_epoch": epoch, "resolution_id": frozen["id"], "reference": "refunds"},
        )
        assert fresh.status_code == 200, fresh.text
        assert fresh.json()["state"] == "needs_choice"
        answer = await client.post(
            f"{lookup}/{frozen['id']}/answer",
            headers=edit("pick-alias", fresh.json()),
            json={"database_epoch": epoch, "text": "New ledger"},
        )
        assert answer.status_code == 200 and answer.json()["workspace"]["id"] == owner["id"]
        assert not (await client.get(ROOT + "/workspaces", params={"query": "Main ledger"})).json()[
            "items"
        ]


@pytest.mark.parametrize("collision", [False, True], ids=["unique-choice", "new-name-collision"])
async def test_conversational_reply_keeps_the_original_question_and_rechecks_its_alias(
    tmp_path, collision
):
    main_alias = "\u652f\u4ed8\u4e3b\u7ebf"
    raw_answer = main_alias + "\u90a3\u4e2a"
    proposal = {"outcome": "Verify the original refund", "workspace_reference": "project"}
    async with planner(tmp_path, [proposal]) as (_, client, calls, _, release):
        main = await profile(client, tmp_path / "main" / "project", aliases=[main_alias])
        await profile(client, tmp_path / "lab" / "project", aliases=["Payments lab"])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Check the refund for project.", "original")
        release.set()
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        (question,) = (await placements(client, goal))["items"]
        assert len(question["candidates"]) == 2
        endpoint = f"{ROOT}/objectives/{goal}/target-resolutions/{question['id']}/answer"
        if collision:
            await profile(client, tmp_path / "other" / "project", name=main_alias)
            rejected = await client.post(
                endpoint,
                headers=edit("collision", question),
                json={"database_epoch": epoch, "text": raw_answer},
            )
            assert rejected.status_code == 409, rejected.text
            assert (await placements(client, goal))["items"] == [question]
            index = next(i for i, w in enumerate(question["candidates"]) if w["id"] == main["id"])
            raw_answer = ("the first one", "the second one")[index]
        options = dict(
            headers=edit("reply", question), json={"database_epoch": epoch, "text": raw_answer}
        )
        answered = await client.post(endpoint, **options)
        assert answered.status_code == 200, answered.text
        receipt = answered.json()
        assert (
            receipt["id"] == question["id"]
            and receipt["source_input_id"] == question["source_input_id"]
        )
        assert receipt["outcome"] == proposal["outcome"] and receipt["answer_text"] == raw_answer
        assert receipt["workspace"]["id"] == main["id"] and receipt["basis"] == "user_choice"
        assert (await client.post(endpoint, **options)).json() == receipt
        state = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert (state["input_revision"], state["work_item_count"], len(calls)) == (1, 1, 1)


async def test_pending_model_plan_cannot_transfer_a_reassigned_alias_to_the_new_owner(tmp_path):
    alias = "Main ledger"
    async with planner(tmp_path, [{"outcome": "Inspect totals", "workspace_reference": alias}]) as (
        _,
        client,
        _,
        entered,
        release,
    ):
        first = await profile(client, tmp_path / "first" / "project", aliases=[alias])
        second = await profile(client, tmp_path / "second" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, 'Inspect totals in "Main ledger".', "old")
        await asyncio.wait_for(entered.wait(), 8)
        assert (await patch(client, first, aliases=[])).status_code == 200
        assert (await patch(client, second, aliases=[alias])).status_code == 200
        release.set()
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        fresh = await accepted(client, epoch, 'Inspect totals in "Main ledger".', "fresh")
        assert (await wait_plan(client, fresh, "proposed"))["work_item_count"] == 1
        assert (await placements(client, fresh))["items"][0]["workspace"]["id"] == second["id"]


async def test_concurrent_alias_claims_and_unarchiving_preserve_a_single_visible_owner(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, *_):
        first = await profile(client, tmp_path / "north" / "project")
        second = await profile(client, tmp_path / "south" / "project")
        variants = ["Deposit  Desk", "\uff24eposit desk"]
        saved = await asyncio.gather(
            patch(client, first, aliases=[variants[0]]),
            patch(client, second, aliases=[variants[1]]),
        )
        assert sorted(r.status_code for r in saved) == [200, 409]
        winner = next(r.json() for r in saved if r.status_code == 200)
        other = first if winner["id"] == second["id"] else second
        assert (
            next(r for r in saved if r.status_code == 409).json()["error"]["details"]["reason"]
            == "workspace_alias_conflict"
        )
        assert (await client.get("/api/v1/workspaces/" + other["id"])).json()["version"] == other[
            "version"
        ]
        hidden = (await patch(client, winner, archived=True)).json()
        assert (await patch(client, other, aliases=["deposit desk"])).status_code == 200
        assert (await patch(client, hidden, archived=False)).status_code == 409
        assert (
            await patch(client, hidden, archived=False, aliases=["Replacement"])
        ).status_code == 200


async def test_remember_and_forget_in_conversation_change_the_same_profile_without_replanning(
    tmp_path,
):
    root = tmp_path / "live" / "project"
    async with planner(
        tmp_path, [{"outcome": "Inspect totals", "workspace_reference": str(root)}]
    ) as (_, client, calls, _, release):
        release.set()
        owner = await profile(client, root)
        await profile(client, tmp_path / "other" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Inspect "{root}".', "initial")
        initial = await wait_plan(client, goal, "proposed")
        alias = "\u652f\u4ed8\u4e3b\u7ebf"
        instruction = "\u4ee5\u540e\u53eb\u5b83" + alias
        saved = await send(client, goal, epoch, instruction, "remember")
        entry = await source_record(client, goal, saved)
        assert entry["delivery_state"] == "workspace_profile"
        assert (
            entry["profile_edit"]["workspace_id"] == owner["id"]
            and entry["profile_edit"]["alias"] == alias
        )
        path = "/api/v1/workspaces/" + owner["id"]
        assert (await client.get(path)).json()["aliases"] == [alias]
        await send(client, goal, epoch, f'Forget the alias "{alias}" for this workspace.', "forget")
        assert not (await client.get(path)).json().get("aliases")
        assert await send(client, goal, epoch, instruction, "remember") == saved
        assert not (await client.get(path)).json().get("aliases")
        after = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert after["planning"] == initial["planning"] and len(calls) == 1
        assert after["requirements_revision"] == initial["requirements_revision"]


async def test_settings_only_changes_do_not_strand_a_bound_work_item_before_dispatch(tmp_path):
    root = tmp_path / "live" / "project"
    alias = "Main ledger"
    request = 'For "Main ledger": inspect totals.'
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect totals", "workspace_reference": alias}],
        source_assignments=[
            {"input_revision": 1, "quote": request, "owner_index": 0, "participant_indices": [0]}
        ],
        hold_execution=True,
    ) as (_, client, release, invoked, _):
        owner = await profile(client, root, aliases=[alias])
        other = await profile(client, tmp_path / "new" / "project")
        epoch = await allow_dispatch(client, window=1)
        await accepted(client, epoch, request, "occupy")
        await asyncio.wait_for(invoked.wait(), 8)
        goal = await accepted(client, epoch, request, "queue")
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 1
        assert (
            await patch(client, owner, aliases=["Different name"], description="Revised purpose")
        ).status_code == 200
        assert (await patch(client, other, aliases=[alias])).status_code == 200
        release.set()
        (work,) = await dispatched(client, goal, 1)
        assert work["workspace_id"] == owner["id"]
        await wait_status(client, work["run_id"], "succeeded")


@pytest.mark.parametrize("name", ["Main ledger", "\uff2d\uff21\uff29\uff2e  LEDGER"])
async def test_ambiguous_alias_answers_cannot_bypass_a_new_live_name_collision(tmp_path, name):
    async with planner(
        tmp_path, [{"outcome": "Inspect entries", "workspace_reference": "refunds"}]
    ) as (_, client, _, _, release):
        release.set()
        owner = await profile(
            client, tmp_path / "live" / "project", aliases=["Main ledger"], description="refunds"
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Inspect refunds.", "choose")
        await wait_plan(client, goal, "proposed")
        (question,) = (await placements(client, goal))["items"]
        await profile(client, tmp_path / "new" / "project", name=name)
        path = f"{ROOT}/objectives/{goal}/target-resolutions/{question['id']}/answer"
        ambiguous = await client.post(
            path,
            headers=edit("ambiguous", question),
            json={"database_epoch": epoch, "text": "Main ledger"},
        )
        assert ambiguous.status_code == 409
        chosen = await client.post(
            path,
            headers=edit("exact", question),
            json={"database_epoch": epoch, "text": owner["id"]},
        )
        assert chosen.status_code == 200 and chosen.json()["workspace"]["id"] == owner["id"]


async def test_alias_and_display_name_in_the_same_choice_require_an_explicit_workspace(tmp_path):
    async with planner(tmp_path, [{"outcome": "Check both", "workspace_reference": "refunds"}]) as (
        _,
        client,
        _,
        _,
        release,
    ):
        release.set()
        await profile(
            client, tmp_path / "main" / "project", description="refunds", aliases=["Ledger"]
        )
        named = await profile(
            client, tmp_path / "lab" / "project", description="refunds", name="Ledger"
        )
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Inspect refunds.", "ambiguous-label")
        await wait_plan(client, goal, "proposed")
        (question,) = (await placements(client, goal))["items"]
        path = f"{ROOT}/objectives/{goal}/target-resolutions/{question['id']}/answer"
        answer = await client.post(
            path, headers=edit("shared", question), json={"text": "Ledger", "database_epoch": epoch}
        )
        assert answer.status_code == 422, answer.text
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["work_item_count"] == 0
        chosen = await client.post(
            path,
            headers=edit("owner", question),
            json={"text": named["id"], "database_epoch": epoch},
        )
        assert chosen.json()["workspace"]["id"] == named["id"]


async def test_standalone_command_needs_an_owner_and_reassociation_clears_its_labels(
    tmp_path,
):
    root = tmp_path / "west" / "project"
    async with planner(tmp_path) as (_, client, calls, *_):
        owner = await profile(client, root, description="Payment reconciliation")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        ambiguous = await client.post(
            ROOT + "/objectives",
            headers=key("ambiguous"),
            json={"database_epoch": epoch, "text": 'Call this workspace "Billing" from now on.'},
        )
        assert (
            ambiguous.status_code == 409
            and not (await client.get(ROOT + "/objectives")).json()["items"]
        )
        text = f'Remember "Billing" as an alias for workspace "{owner["id"]}".'
        goal = await accepted(client, epoch, text, "add")
        assert await accepted(client, epoch, text, "add") == goal
        assert len((await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]) == 1
        path = "/api/v1/workspaces/" + owner["id"]
        registered = (await client.get(path)).json()
        assert registered["aliases"] == ["Billing"] and not calls
        elsewhere = tmp_path / "replacement"
        elsewhere.mkdir()
        moved = await client.post(
            path + "/reassociate",
            headers=edit("move", registered),
            json={"root_path": str(elsewhere)},
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["id"] == registered["id"]
        assert not moved.json().get("aliases") and not moved.json().get("description")
        assert not (await client.get(ROOT + "/workspaces", params={"query": "Billing"})).json()[
            "items"
        ]


async def test_recent_work_search_uses_only_the_latest_live_report_and_opens_its_versioned_source(
    tmp_path,
):
    root = tmp_path / "live" / "project"
    shared, old = "Verified refund replay at the terminal.", "Obsolete billing investigation."
    secret = "PRIVATE_WORKSPACE_ONLY"
    reports = iter([old, shared])
    proposals = [{"outcome": "Inspect entries", "workspace_reference": str(root)}]

    async def respond(body):
        summary = next(reports, None)
        if summary:
            return tool_stream([("report_to_coordinator", {"kind": "result", "summary": summary})])
        return chat_stream().replace("Hello", secret)

    async with dispatch_service(
        tmp_path,
        proposals,
        main_reply=respond,
    ) as (_, client, *_):
        owner = await profile(client, root)
        goal = await accepted(client, await allow_dispatch(client), f'Inspect "{root}".', "recent")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        path = f"{ROOT}/workspaces/{owner['id']}/activity"
        result = await client.get(path)
        assert result.status_code == 200, result.text
        (item,) = result.json()["items"]
        assert (
            item["summary"] == shared and item["kind"] == "report" and item["task_id"] == work["id"]
        )
        source = (
            await client.get(f"{ROOT}/tasks/{work['id']}/reports", params={"report_id": item["id"]})
        ).json()["items"][0]
        assert source["version"] == item["version"] and source["digest"] == item["digest"]
        assert (await client.get(path, params={"task_id": work["id"]})).json()["items"] == [item]
        assert not (await client.get(path, params={"task_id": "hitem_unrelated"})).json()["items"]
        for term, expected in [
            ("refund replay", [owner["id"]]),
            ("Obsolete billing", []),
            (secret, []),
        ]:
            found = (await client.get(ROOT + "/workspaces", params={"query": term})).json()["items"]
            assert [w["id"] for w in found] == expected
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        proposals[:] = [{"outcome": "Compare payouts", "workspace_reference": "refund replay"}]
        follow = await accepted(
            client, epoch, "Use the workspace that verified refund replay.", "pick"
        )
        await wait_plan(client, follow, "proposed")
        (question,) = (await placements(client, follow))["items"]
        assert question["state"] == "needs_choice" and len(question["candidates"]) == 1
        assert (
            await change(
                client,
                f"{ROOT}/tasks/{work['id']}",
                "detach",
                (await client.get(ROOT)).json()["database_epoch"],
                "detach",
            )
        ).status_code == 202
        answer = await client.post(
            f"{ROOT}/objectives/{follow}/target-resolutions/{question['id']}/answer",
            headers=edit("stale-result", question),
            json={"database_epoch": epoch, "text": "1"},
        )
        assert answer.status_code == 409, answer.text
        assert (await client.get(f"{ROOT}/objectives/{follow}")).json()["work_item_count"] == 0
        assert question["candidates"][0]["recent_match"] == {
            k: item[k] for k in ("id", "kind", "task_id", "version", "digest")
        }
        assert not (await client.get(path)).json()["items"]
        assert not (
            await client.get(ROOT + "/workspaces", params={"query": "refund replay"})
        ).json()["items"]
