"""A single distributive instruction binds separately to each named workspace."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_status
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, planner
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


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
        tmp_path, proposals, source_assignments=claims, main_reply=respond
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
            assert next(r for r in partial if r["text"] == shared)["state"] == "awaiting_evidence"
            assert (await client.get(url)).json()["closure"] == "open"
        finally:
            release.set()
        await wait_status(client, by_name[names[held]]["run_id"], "succeeded", database=database)
        complete = (await client.get(url + "/requirements")).json()["items"]
        assert [r["state"] for r in complete] == ["local_verified"] * 3
        assert (await client.get(url)).json()["closure"] == "completed"
        peer = f"/api/v1/workspaces/{by_name[names[1]]['workspace_id']}"
        version = (await client.get(peer)).json()["version"]
        archived = await client.patch(
            peer, headers={"If-Match": f'"{version}"'}, json={"archived": True}
        )
        assert archived.status_code == 200, archived.text
        after = (await client.get(url + "/requirements")).json()["items"]
        assert next(r for r in after if r["text"] == shared)["state"] == "evidence_stale"
        assert (await client.get(url)).json()["closure"] == "open"
