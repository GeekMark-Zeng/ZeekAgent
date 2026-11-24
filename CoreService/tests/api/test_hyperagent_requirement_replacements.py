"""Only an identifiable user correction can retire an earlier delivery obligation."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import delete

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import transitions


@pytest.mark.parametrize("legacy", [False, True], ids=["new", "old-profile"])
async def test_revised_receipt_closes_once_with_the_current_outcome_and_original_user_correction(
    tmp_path: Path, legacy: bool
):
    project = tmp_path / "harbor"
    old = "Inspect the winter receipt."
    replacement = "Replace the winter receipt with a delivery receipt."
    plans = [dict(outcome="Inspect the winter receipt", workspace_reference=str(project))]
    claims = [dict(input_revision=1, quote=old, owner_index=0, participant_indices=[0])]
    step = 0
    ready = asyncio.Event()

    async def reply(_body):
        nonlocal step
        step += 1
        if step == 1:
            await ready.wait()
            return tool_stream([("read_file", {"path": "delivery.txt"})])
        if step == 2:
            proof = submission(paths=["delivery.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=replacement,
                evidence_kind="inspection",
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path, plans, source_assignments=claims, main_reply=reply, verification_requested=True
    ) as (app, client, *_):
        space = await register(client, project, "Harbor")
        (project / "delivery.txt").write_text("Release A17 delivered.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, old, "winter")
        url = f"{ROOT}/objectives/{goal}"
        await wait_plan(client, goal, "proposed")
        original = (await client.get(url + "/requirements")).json()["items"][0]
        claims[:] = [
            dict(input_revision=2, quote=replacement, owner_index=0, participant_indices=[0])
        ]
        plans[0]["outcome"] = "Inspect the delivery receipt"
        body = {"database_epoch": epoch, "text": replacement}
        accepted_edit = await client.post(url + "/inputs", headers=key("delivery"), json=body)
        assert accepted_edit.status_code == 202, accepted_edit.text
        duplicate = await client.post(url + "/inputs", headers=key("delivery"), json=body)
        assert duplicate.json() == accepted_edit.json()
        await wait_plan(client, goal, "proposed")
        (selection,) = (await placements(client, goal))["items"]
        chosen = await client.post(
            url + "/target-resolutions",
            headers=edit("choose-harbor", selection),
            json={
                "database_epoch": epoch,
                "resolution_id": selection["id"],
                "reference": space["id"],
            },
        )
        assert chosen.status_code == 200, chosen.text
        if legacy:
            # Older releases kept the superseded span but never created an authenticated edit link.
            async with app.state.connections.business.transaction() as tx:
                await tx.connection.execute(
                    delete(transitions).where(transitions.c.action == "replace_user_outcome")
                )
        ready.set()
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        detail = (await client.get(url)).json()
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert rows[-1]["state"] == "local_verified"
        assert detail["closure"] == ("open" if legacy else "completed")
    if legacy:
        with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
            db.execute("DELETE FROM zeek_service_meta WHERE key='hyper_outcome_inventory_v2'")
    notices = []
    for _ in range(2):
        restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
        async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
            detail = (await client.get(url)).json()
            assert detail["closure"] == "completed" and detail["unassigned_required"] == 0
            previous, current = (await client.get(url + "/requirements")).json()["items"]
            assert (previous["id"], previous["text"], previous["state"]) == (
                original["id"],
                old,
                "replaced",
            )
            assert previous["required"] is False and previous.get("evidence") is None
            assert (
                previous["replacement_input_id"]
                == current["source_input_id"]
                == accepted_edit.json()["input_id"]
            )
            assert previous["replacement_input_revision"] == current["input_revision"] == 2
            final = detail["completion"]
            assert final["outcome_count"] == 1
            outcomes = (await client.get(f"{url}/deliveries/{final['id']}/outcomes")).json()[
                "items"
            ]
            assert [(r["id"], r["requirement"]) for r in outcomes] == [(current["id"], replacement)]
            notices.append((final["id"], detail["requirements_revision"]))
    assert notices[0] == notices[1]


@pytest.mark.parametrize(
    ("previous", "edit", "retired"),
    [
        (
            "Publish one winter receipt.\nInspect the winter receipt.",
            "Replace the winter receipt with a delivery receipt.",
            [],
        ),
        (
            "Publish one winter receipt and keep the signed original.",
            "Replace the winter receipt with a delivery receipt.",
            [],
        ),
        (
            "Publish one winter receipt.",
            "> Replace the winter receipt with a delivery receipt.",
            [],
        ),
        (
            "Publish one winter receipt.",
            "If time permits, replace the winter receipt with a delivery receipt.",
            [],
        ),
        ("Publish one winter receipt.", "Replace the winter receipt with a delivery receipt?", []),
        (
            "Publish one winter receipt.",
            "Replace the winter receipt with a delivery receipt. Keep the original too.",
            [],
        ),
        (
            "Publish one winter receipt.\nInspect the winter receipt.",
            'Replace "Publish one winter receipt." with a delivery receipt.',
            [0],
        ),
        (
            "\u53d1\u5e03\u4e00\u4efd\u51ac\u5b63\u6536\u636e\u3002",
            "\u628a\u51ac\u5b63\u6536\u636e\u6539\u4e3a\u4ea4\u4ed8\u6536\u636e\u3002",
            [0],
        ),
    ],
)
async def test_only_a_unique_user_substitution_changes_the_checklist(
    tmp_path, previous, edit, retired
):
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, previous, "original")
        url = f"{ROOT}/objectives/{goal}"
        await wait_plan(client, goal, "proposed")
        saved = await client.post(
            url + "/inputs", headers=key("change"), json={"database_epoch": epoch, "text": edit}
        )
        assert saved.status_code == 202, saved.text
        await wait_plan(client, goal, "proposed")
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert [i for i, row in enumerate(rows) if row["state"] == "replaced"] == retired
        assert rows[-1]["text"] == edit
        assert rows[-1].get("required", True) is (not edit.startswith("If time permits,"))
        assert (await client.get(url)).json()["closure"] == "open"


async def test_a_model_cannot_allocate_the_user_replaced_original_to_a_new_task(tmp_path):
    old = "Publish the winter receipt."
    claims = [dict(input_revision=1, quote=old, owner_index=0, participant_indices=[0])]
    async with planner(tmp_path, source_assignments=claims) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, old, "original")
        url = f"{ROOT}/objectives/{goal}"
        await wait_plan(client, goal, "proposed")
        change = "Replace the winter receipt with a delivery receipt."
        claims.append(dict(input_revision=2, quote=change, owner_index=0, participant_indices=[0]))
        assert (
            await client.post(
                url + "/inputs",
                headers=key("replace"),
                json={"database_epoch": epoch, "text": change},
            )
        ).status_code == 202
        decision = await wait_plan(client, goal, ("proposed", "blocked"))
        assert decision["planning"]["reason"] == "source_requirement_replaced"
        assert decision["planning"]["plan"] is None and decision["work_item_count"] == 0


async def test_another_goals_matching_receipt_cannot_be_retired_by_a_user_edit(tmp_path):
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        old = "Publish one winter receipt."
        unrelated = await accepted(client, epoch, old, "private")
        goal = await accepted(client, epoch, "Inspect the shared ledger.", "shared")
        for identity in (unrelated, goal):
            await wait_plan(client, identity, "proposed")
        other = f"{ROOT}/objectives/{unrelated}/requirements"
        preserved = (await client.get(other)).json()["items"]
        url = f"{ROOT}/objectives/{goal}"
        change = "Replace the winter receipt with a delivery receipt."
        posted = await client.post(
            url + "/inputs",
            headers=key("edit-current"),
            json={"database_epoch": epoch, "text": change},
        )
        assert posted.status_code == 202, posted.text
        await wait_plan(client, goal, "proposed")
        own = (await client.get(url + "/requirements")).json()["items"]
        assert [(r["text"], r["state"]) for r in own] == [
            ("Inspect the shared ledger.", "unassigned"),
            (change, "unassigned"),
        ]
        assert (await client.get(other)).json()["items"] == preserved
        assert preserved[0]["text"] == old and preserved[0].get("required", True)


async def test_subsequent_replacement_preserves_the_chain_of_user_sources(tmp_path):
    originals = [
        "Publish one winter receipt.",
        "Replace the winter receipt with a delivery receipt.",
        "Change the delivery receipt to a final invoice.",
    ]
    async with planner(tmp_path) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, originals[0], "original")
        url = f"{ROOT}/objectives/{goal}"
        await wait_plan(client, goal, "proposed")
        for i, text in enumerate(originals[1:]):
            posted = await client.post(
                url + "/inputs",
                headers=key(f"edit-{i}"),
                json={"database_epoch": epoch, "text": text},
            )
            assert posted.status_code == 202
            await wait_plan(client, goal, "proposed")
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert [r["text"] for r in rows] == originals
        assert [r["state"] for r in rows] == ["replaced", "replaced", "unassigned"]
        assert [r["replacement_input_id"] for r in rows[:-1]] == [
            r["source_input_id"] for r in rows[1:]
        ]
