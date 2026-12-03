"""A single distributive instruction binds separately to each named workspace."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_status
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


@pytest.mark.parametrize("separate_outcome", [False, True])
async def test_local_verification_phases_only_need_a_handoff_for_separately_assigned_work(
    tmp_path, separate_outcome
):
    names = ["StoneLedger", "StoneRoster"]
    work = [f"Implement the README in {name}." for name in names]
    check = "Run regression tests and verify each workspace separately."
    source = [*work, check]
    proposals = [
        {"outcome": f"{action} {name}.", "workspace_reference": name}
        for action in ("Implement", "Test", "Accept")
        for name in names
    ]
    claims = [
        dict(input_revision=1, quote=work[i], owner_index=i, participant_indices=[i])
        for i in range(2)
    ]
    if separate_outcome:
        source.append("Deliver the separate code review in StoneLedger.")
        claims.append(
            dict(input_revision=1, quote=source[-1], owner_index=2, participant_indices=[2])
        )
    edges = [link(0, 2), link(1, 3), link(0, 4), link(2, 4), link(1, 5), link(3, 5)]
    async with planner(tmp_path, proposals, dependencies=edges, source_assignments=claims) as (
        _,
        client,
        _,
        _,
        release,
    ):
        for name in names:
            await profile(client, tmp_path / name / "project", name=name, aliases=[name])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "\n".join(source), "local-verification-phases")
        release.set()
        detail = await wait_plan(client, goal, "proposed")
        plan = detail["planning"]["plan"]
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        if separate_outcome:
            assert detail["work_item_count"] == 6 and plan["dependencies"] == edges
            assert any(r["text"].rstrip(".") == source[-1].rstrip(".") for r in rows)
            return
        assert detail["work_item_count"] == 2 and plan["dependencies"] == []
        assert len(rows) == 3 and {row["state"] for row in rows} == {"awaiting_evidence"}
        for i, name in enumerate(names):
            assignments = [
                c["quote"]
                for c in plan["source_assignments"]
                if plan["proposals"][c["owner_index"]]["workspace_reference"] == name
            ]
            assert sorted(q.rstrip(".") for q in assignments) == sorted([work[i][:-1], check[:-1]])


@pytest.mark.parametrize(
    ("check", "split", "owned"),
    [
        ("Run regression tests and verify each workspace separately.", False, True),
        (
            "\u8bf7\u5206\u522b\u8865\u9f50\u56de\u5f52\u6d4b\u8bd5\u5e76\u5b9e\u9645\u9a8c\u6536\uff0c",
            False,
            True,
        ),
        ("Verify each workspace separately.", True, False),
        ("Run regression tests independently.", False, False),
        ("Verify each workspace separately using the private payroll file.", False, False),
    ],
)
async def test_omitted_local_check_has_one_unambiguous_final_owner_per_workspace(
    tmp_path, check, split, owned
):
    names = ["LedgerCase", "RosterCase"]
    work = [f"Implement the README in {name}." for name in names]
    proposals = [
        {"outcome": f"{action} {name}", "workspace_reference": name}
        for action in ("Implement", "Test", "Accept")
        for name in names
    ]
    dependencies = [link(0, 2, "ledger"), link(1, 3, "roster"), link(3, 5, "tested roster")]
    if not split:
        dependencies.append(link(2, 4, "tested ledger"))
    claims = [
        dict(input_revision=1, quote=clause, owner_index=i, participant_indices=[i])
        for i, clause in enumerate(work)
    ]
    # Keep the separately commissioned intermediate deliverable in this six-task plan.
    work.append("Deliver a migration review in LedgerCase.")
    claims.append(dict(input_revision=1, quote=work[-1], owner_index=2, participant_indices=[2]))
    async with planner(
        tmp_path, proposals, dependencies=dependencies, source_assignments=claims
    ) as (_, client, _, _, release):
        for name in names:
            await profile(client, tmp_path / name / "project", name=name, aliases=[name])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "\n".join([*work, check]), "omitted-local-check")
        release.set()
        await wait_plan(client, goal, "proposed")
        items = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        item = next(
            row for row in items if row["text"].rstrip(".\uff0c") == check.rstrip(".\uff0c")
        )
        if not owned:
            assert item["state"] == "unassigned" and not item["participants"]
            return
        targets = (await placements(client, goal))["items"]
        final_tasks = {row["work_item_id"] for row in targets if row["proposal_index"] in (4, 5)}
        assert item["state"] == "awaiting_evidence"
        assert {p["task_id"] for p in item["participants"]} == final_tasks and len(final_tasks) == 2


@pytest.mark.parametrize(
    ("shared", "admitted", "anchor"),
    [
        ("Please test and verify each workspace separately", True, "Implement in {}."),
        (
            "\u8bf7\u5206\u522b\u8865\u9f50\u56de\u5f52\u6d4b\u8bd5\u5e76\u5b9e\u9645\u9a8c\u6536",
            True,
            "\u5728{}\u5b9e\u73b0 README",
        ),
        ("Please verify each workspace separately", False, "\u5728{}0\u5b9e\u73b0 README"),
        ("Verify the combined release", False, "Implement in {}."),
    ],
)
async def test_duplicate_acceptance_is_bound_only_to_explicitly_separate_receivers(
    tmp_path, shared, admitted, anchor
):
    names = ["SpruceLedger03", "SpruceRoster03"]
    work = [anchor.format(name) for name in names]
    original = "\n".join([*work, shared])
    proposals = [
        {"outcome": outcome, "workspace_reference": name}
        for name, implementation in zip(names, work, strict=True)
        for outcome in [implementation, f"Verify {name}."]
    ]
    claims = [
        {"input_revision": 1, "quote": quote, "owner_index": i, "participant_indices": [i]}
        for i, quote in enumerate([work[0], shared, work[1], shared])
    ]
    async with planner(tmp_path, proposals, source_assignments=claims) as (app, client, _, _, go):
        for name in names:
            await profile(client, tmp_path / name / "project", name=name, aliases=[name])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "per-workspace")
        go.set()
        async with asyncio.timeout(8):
            while True:
                changed = app.state.connections.business.events_committed
                detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
                if detail["planning"]["status"] in {"blocked", "proposed"}:
                    break
                await changed.wait()
        if not admitted:
            assert detail["planning"]["reason"] == "source_quotes_overlap"
            assert detail["work_item_count"] == 0
            return
        assert detail["planning"]["status"] == "proposed", detail["planning"]
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        row = next(r for r in rows if r["text"] == shared)
        assert row["state"] == "awaiting_evidence"
        assert {p["workspace_name"] for p in row["participants"]} == set(names)
        assert len({p["task_id"] for p in row["participants"]}) == 2


@pytest.mark.parametrize("held", [0, 1], ids=["peer-first", "primary-first"])
async def test_each_local_receiver_must_submit_current_evidence_for_the_distributed_check(
    tmp_path, held
):
    names = ["LedgerCase", "RosterCase"]
    own = [f"Inspect release.txt in {name}." for name in names]
    shared = "Please verify each workspace separately."
    proposals = [{"outcome": own[i], "workspace_reference": name} for i, name in enumerate(names)]
    claims = [
        {"input_revision": 1, "quote": clause, "owner_index": i, "participant_indices": [i]}
        for i in range(2)
        for clause in (own[i], shared)
    ]
    dependencies = []
    if held:
        # Replay a planner that split off verification and omitted the distributive source.
        claims = [claim for claim in claims if claim["quote"] != shared]
        proposals.extend(
            {"outcome": f"Verify {name}.", "workspace_reference": name} for name in names
        )
        dependencies = [link(0, 2), link(1, 3)]
    release = asyncio.Event()
    read = set()

    async def respond(body):
        serialized = json.dumps(body["messages"])
        (index,) = [i for i, clause in enumerate(own) if clause in serialized]
        if schema_name(body) == "VerificationReport":
            if index == held:
                await release.wait()
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream([("read_file", {"path": "release.txt"})])
            report = submission(paths=["release.txt"])["report"]
            item = report["acceptance_items"][0]
            report["acceptance_items"] = [
                dict(
                    item, requirement=text, evidence_kind="inspection", evidence="Read release.txt."
                )
                for text in (own[index], shared)
            ]
            return json_stream(report)
        if index not in read and any(
            t["function"]["name"] == "read_file" for t in body.get("tools", [])
        ):
            read.add(index)
            return tool_stream([("read_file", {"path": "release.txt"})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=dependencies,
        source_assignments=claims,
        main_reply=respond,
    ) as (app, client, *_):
        for name in names:
            path = tmp_path / name / "project"
            await profile(client, path, name=name, aliases=[name])
            (path / "release.txt").write_text(f"{name} accepted.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join([*own, shared]), "separate-proofs")
        url = f"{ROOT}/objectives/{goal}"
        database = app.state.connections.business
        try:
            tasks = await dispatched(client, goal, 2)
            by_name = {task["workspace_name"]: task for task in tasks}
            first = by_name[names[1 - held]]
            await wait_status(client, first["run_id"], "succeeded", database=database)
            partial = (await client.get(url + "/requirements")).json()["items"]
            partial_shared = next(r for r in partial if r["text"] == shared)
            assert partial_shared["state"] == "awaiting_evidence"
            assert partial_shared.get("separate_acceptance") is True
            assert not partial_shared.get("peer_evidence") and not partial_shared.get("evidence")
            assert (await client.get(url)).json()["closure"] == "open"
        finally:
            release.set()
        await wait_status(client, by_name[names[held]]["run_id"], "succeeded", database=database)
        complete = (await client.get(url + "/requirements")).json()["items"]
        assert [r["state"] for r in complete] == ["local_verified"] * 3
        detail = (await client.get(url)).json()
        assert detail["closure"] == "completed"
        delivery_url = url + "/deliveries/" + detail["completion"]["id"] + "/outcomes"
        final = (await client.get(delivery_url)).json()["items"]
        shared_item = next(r for r in complete if r["text"] == shared)
        shared_delivery = next(r for r in final if r["requirement"] == shared)
        assert shared_item["evidence"]["session_id"] == by_name[names[0]]["session_id"]
        assert shared_item["peer_evidence"] == shared_delivery["peer_evidence"]
        (peer_proof,) = shared_delivery["peer_evidence"]
        peer_delivery = next(r for r in final if r["requirement"] == own[1])
        assert peer_proof["workspace_id"] == by_name[names[1]]["workspace_id"]
        assert peer_proof["workspace_name"] == names[1]
        assert peer_proof["session_id"] == peer_delivery["reply"]["session_id"]
        assert peer_proof["run_id"] == peer_delivery["reply"]["run_id"]
        assert peer_proof["message_id"] == peer_delivery["reply"]["id"]
        assert peer_proof["message_digest"] == peer_delivery["reply"]["digest"]
        assert peer_proof["snapshot_digest"] == peer_delivery["snapshot_digest"]
        assert not peer_delivery.get("peer_evidence")
        peer = f"/api/v1/workspaces/{by_name[names[1]]['workspace_id']}"
        version = (await client.get(peer)).json()["version"]
        archived = await client.patch(
            peer, headers={"If-Match": f'"{version}"'}, json={"archived": True}
        )
        assert archived.status_code == 200, archived.text
        after = (await client.get(url + "/requirements")).json()["items"]
        stale = next(r for r in after if r["text"] == shared)
        history = next(
            r
            for r in (await client.get(delivery_url)).json()["items"]
            if r["requirement"] == shared
        )
        assert stale["state"] == history["state"] == "evidence_stale"
        assert not stale.get("evidence") and not stale.get("peer_evidence")
        assert not history.get("reply") and not history.get("peer_evidence")
        assert (await client.get(url)).json()["closure"] == "open"
