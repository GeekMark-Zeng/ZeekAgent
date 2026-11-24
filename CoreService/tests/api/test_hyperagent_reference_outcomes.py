"""Original reference data stays available without becoming independent delivery work."""

import asyncio
import sqlite3
from contextlib import AsyncExitStack, closing

import pytest
from sqlalchemy.dialects.sqlite import insert

from tests.api.test_hyperagent_delivery_summary import deliveries
from tests.api.test_hyperagent_dispatch import wait_status
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.hyperagent import reference_recovery
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import source_spans


@pytest.mark.parametrize("missing", [False, True], ids=["complete", "missing-joint-result"])
async def test_only_verified_outcomes_close_a_request_with_reference_data(tmp_path, missing):
    facts = [
        "Historical observation 27: 2025-01-31.",
        "## Reference data",
        "Region: north",
        "\u6279\u6b21\uff1ab2",
    ]
    obligation = "The page must reopen the release returned by the service."
    if missing:
        facts.append(obligation)
    async with deliveries(tmp_path, extra_line="\n".join(facts)) as (
        _,
        client,
        goal,
        _,
        work,
        _,
        requirements,
        _,
    ):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        url = f"{ROOT}/objectives/{goal}"
        detail = (await client.get(url)).json()
        assert detail["unassigned_required"] == int(missing)
        assert detail["closure"] == ("open" if missing else "completed")
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert [r["text"] for r in rows] == requirements + ([obligation] if missing else [])
        if missing:
            assert rows[-1]["state"] == "unassigned"
        else:
            receipt = detail["completion"]
            outcomes = (await client.get(f"{url}/deliveries/{receipt['id']}/outcomes")).json()
            assert [r["requirement"] for r in outcomes["items"]] == requirements
        originals = (await client.get(url + "/inputs")).json()["items"]
        assert any(r["text"] == "\n".join([*requirements, *facts]) for r in originals)


async def test_quoting_one_reference_value_retains_only_that_obligation_across_replans(tmp_path):
    facts = [
        "Archive record 81: amber.",
        "Archive record 82: teal.",
        "Use the archived colour in the printed receipt.",
    ]
    quoted = "teal"
    owners = [
        dict(input_revision=1, quote=q, owner_index=0, participant_indices=[0])
        for q in (quoted, facts[-1])
    ]
    async with planner(tmp_path, source_assignments=owners) as (_, client, _, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "\r\n".join(facts), "colours")
        await asyncio.wait_for(entered.wait(), 8)
        url = f"{ROOT}/objectives/{goal}"
        before = (await client.get(url + "/requirements")).json()["items"]
        assert [r["text"] for r in before] == facts[-1:]
        release.set()
        await wait_plan(client, goal, "proposed")
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert [r["text"] for r in rows] == [quoted, facts[-1]]
        original_ids = [r["id"] for r in rows]
        assert rows[-1]["id"] == before[0]["id"]
        # A later plan still cites this revision but omits the previously selected value.
        owners.pop(0)
        changed = await client.post(
            url + "/inputs",
            headers=key("revise"),
            json={"database_epoch": epoch, "text": "Also export the receipt."},
        )
        assert changed.status_code == 202, changed.text
        await wait_plan(client, goal, "proposed")
        after = (await client.get(url + "/requirements")).json()["items"]
        assert [r["id"] for r in after[:2]] == original_ids
        assert after[0]["state"] == "unassigned"
        assert after[-1]["text"] == "Also export the receipt."
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as old, old:
        old.execute(
            "DELETE FROM zeek_service_meta WHERE key IN (?, ?)",
            ("hyper_reference_inventory_v1", "hyper_outcome_inventory_v2"),
        )
    recovered = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with recovered.router.lifespan_context(recovered), open_local(recovered) as client:
        assert (await client.get(url + "/requirements")).json()["items"] == after


async def test_reference_only_input_cannot_satisfy_an_empty_checklist(tmp_path):
    text = "\u53c2\u8003\u8d44\u6599\uff1a\n\u5730\u533a\uff1a\u534e\u5317"
    async with planner(tmp_path) as (_, client, _, _, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, text, "data-only")
        detail = await wait_plan(client, goal, "proposed")
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert rows == []
        assert detail["closure"] == "open" and not detail.get("completion")


async def test_existing_verified_work_settles_once_when_legacy_reference_rows_are_recovered(
    tmp_path,
):
    fact = "Source observation 119: amber."
    async with deliveries(tmp_path, extra_line=fact, pause=True) as (
        app,
        client,
        goal,
        _,
        work,
        gate,
        required,
        _,
    ):
        url = f"{ROOT}/objectives/{goal}"
        original = next(
            r
            for r in (await client.get(url + "/inputs")).json()["items"]
            if r["issuer_kind"] == "user"
        )
        start = original["text"].index(fact)
        # Recreate the derived row written by the prior release before either real task finishes.
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                insert(source_spans)
                .on_conflict_do_nothing()
                .values(
                    objective_id=goal,
                    source_input_id=original["id"],
                    source_revision=1,
                    start_offset=start,
                    end_offset=start + len(fact),
                    plan_revision=1,
                    participant_indices=[],
                    joint_required=False,
                )
            )
        gate.set()
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        assert (await client.get(url)).json()["closure"] == "open"
        previous = (await client.get(url + "/requirements")).json()["items"]
        assert [r["state"] for r in previous] == ["local_verified", "local_verified", "unassigned"]
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as old, old:
        old.execute(
            "DELETE FROM zeek_service_meta WHERE key IN (?, ?)",
            ("hyper_reference_inventory_v1", "hyper_outcome_inventory_v2"),
        )
    receipts = []
    for _ in range(2):
        recovered = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
        async with recovered.router.lifespan_context(recovered), open_local(recovered) as client:
            detail = (await client.get(url)).json()
            assert detail["closure"] == "completed" and detail["unassigned_required"] == 0
            manifest = detail["completion"]
            rows = (await client.get(url + "/requirements")).json()["items"]
            assert rows == previous[:2]
            outcomes = (await client.get(f"{url}/deliveries/{manifest['id']}/outcomes")).json()
            assert [r["requirement"] for r in outcomes["items"]] == required
            receipts.append((manifest["id"], detail["requirements_revision"], detail["version"]))
    assert receipts[0] == receipts[1]


async def test_explicit_context_prose_does_not_hide_an_instruction_or_an_unknown_field(tmp_path):
    facts = [
        "For reference only: The previous release was published in the northern region.",
        "\u4ec5\u4f9b\u53c2\u8003\uff1a\u65e7\u7248\u5728\u5317\u533a\u4e0a\u7ebf\u3002",
    ]
    required = [
        "Archive",
        "\u5f52\u6863\u8bb0\u5f55 83\uff1a\u91cd\u65b0\u6253\u5f00\u4ea4\u6613\u8bb0\u5f55",
        "For reference only: the new version must preserve every identifier.",
        "For reference only: the previous release was stable and now publish the result.",
        "Status: ready",
        "Verify receipt delivery in both workspaces.",
    ]
    async with planner(tmp_path) as (_, client, _, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "\n".join([*facts, *required]), "explicit-context")
        await asyncio.wait_for(entered.wait(), 8)
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [r["text"] for r in rows] == required
        release.set()


async def test_individually_requested_reference_checks_stay_required(tmp_path):
    lines = [
        "Verify every reference record individually.",
        "Reference record 10: east.",
        "Reference record 11: west.",
    ]
    async with planner(tmp_path) as (_, client, _, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "\n".join(lines), "every-record")
        await asyncio.wait_for(entered.wait(), 8)
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [r["text"] for r in rows] == lines
        assert all(r.get("required", True) for r in rows)
        release.set()


async def test_opening_studio_can_read_other_goals_during_legacy_inventory_repair(
    tmp_path, monkeypatch
):
    fact = "Historical record 41: yellow."
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, fact + "\nVerify the north warehouse.", "old")
        await wait_plan(client, goal, "proposed")
        other = await accepted(client, epoch, "Reopen the east invoice.", "unrelated")
        await wait_plan(client, other, "proposed")
        source = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"][0]["id"]
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as old, old:
        old.execute(
            "DELETE FROM zeek_service_meta WHERE key IN (?, ?)",
            ("hyper_reference_inventory_v1", "hyper_outcome_inventory_v2"),
        )
        old.execute(
            "INSERT INTO zeek_hyper_source_spans "
            "(objective_id,source_input_id,source_revision,start_offset,end_offset,participant_indices,"
            "joint_required) VALUES (?,?,1,0,?,'[]',0)",
            (goal, source, len(fact)),
        )
    entered, resume = asyncio.Event(), asyncio.Event()
    normal = reference_recovery._unused

    async def delayed(conn, identity, *args):
        if identity == goal:
            entered.set()
            await resume.wait()
        return await normal(conn, identity, *args)

    monkeypatch.setattr(reference_recovery, "_unused", delayed)
    restored = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with AsyncExitStack() as stack:
        opening = asyncio.create_task(
            stack.enter_async_context(restored.router.lifespan_context(restored))
        )
        try:
            await asyncio.wait_for(entered.wait(), 8)
            await asyncio.wait_for(asyncio.shield(opening), 3)
            async with open_local(restored) as client:
                data = (await client.get(f"{ROOT}/objectives/{other}")).json()
                assert data["id"] == other and data["unassigned_required"] > 0
        finally:
            resume.set()
            await opening
