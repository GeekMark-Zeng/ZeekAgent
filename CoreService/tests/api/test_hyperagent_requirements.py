"""The original request remains reviewable even when a work plan omits joint acceptance."""

import asyncio

import pytest

from tests.api.test_hyperagent_dependencies import tasks
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_targets import register
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def test_original_joint_outcome_remains_visible_when_the_plan_only_assigns_local_work(
    tmp_path,
):
    backend, frontend = tmp_path / "server" / "api", tmp_path / "client" / "page"
    original = [
        f'The backend at "{backend}" must save records.',
        f'The page at "{frontend}" must show records.',
        "Save a record through the actual service and reopen it from the page.",
    ]
    proposals = [
        {"outcome": "Test the server locally", "workspace_reference": str(backend)},
        {"outcome": "Test the page locally", "workspace_reference": str(frontend)},
    ]
    owners = [
        {"input_revision": 1, "quote": original[i], "owner_index": i, "participant_indices": [i]}
        for i in range(2)
    ]
    async with planner(tmp_path, proposals, source_assignments=owners) as (
        _,
        client,
        _,
        entered,
        release,
    ):
        await register(client, backend, "Ledger API")
        await register(client, frontend, "Ledger Web")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "\n".join(original), "original")
        await asyncio.wait_for(entered.wait(), 8)
        url = f"{ROOT}/objectives/{identity}/requirements"
        first = await client.get(url, params={"limit": 2})
        assert first.status_code == 200, first.text
        first_page = first.json()
        assert [item["text"] for item in first_page["items"]] == original[:2]
        assert all(item["state"] == "unassigned" for item in first_page["items"])
        last = (
            await client.get(url, params={"limit": 2, "cursor": first_page["next_cursor"]})
        ).json()
        assert [row["text"] for row in last["items"]] == original[2:]
        original_ids = [r["id"] for r in [*first_page["items"], *last["items"]]]
        release.set()
        planned = await wait_plan(client, identity, "proposed")
        assert planned["unassigned_required"] == 1 and planned["closure"] == "open"
        assigned = {r["outcome"]: r["id"] for r in (await tasks(client, identity))["items"]}
        saved = (await client.get(url)).json()["items"]
        assert [r["id"] for r in saved] == original_ids
        assert [r["owner_task_id"] for r in saved] == [
            assigned["Test the server locally"],
            assigned["Test the page locally"],
            None,
        ]
        assert [r["participants"][0]["workspace_name"] for r in saved[:2]] == [
            "Ledger API",
            "Ledger Web",
        ]
        assert [r["state"] for r in saved] == [
            "awaiting_evidence",
            "awaiting_evidence",
            "unassigned",
        ]
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        assert (await client.get(url)).json()["items"] == saved


@pytest.mark.parametrize(
    "claims,reason",
    [
        ([{"quote": "invented"}], "source_quote_missing"),
        ([{"quote": "total"}], "source_quote_ambiguous"),
        (
            [{"quote": "Check the total"}, {"quote": "the total", "occurrence": 1}],
            "source_quotes_overlap",
        ),
        ([{"quote": "Check", "participant_indices": [1]}], "invalid_source_participants"),
        ([{"quote": "Check", "input_revision": 2}], "source_input_missing"),
    ],
)
async def test_invalid_source_assignment_preserves_originals_without_registering_work(
    tmp_path, claims, reason
):
    original = "Check the total and reopen the total."
    bindings = [
        dict(input_revision=1, owner_index=0, participant_indices=[0]) | claim for claim in claims
    ]
    async with planner(tmp_path, source_assignments=bindings) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "invalid")
        detail = await wait_plan(client, goal, "blocked")
        assert detail["planning"]["reason"] == reason and detail["work_item_count"] == 0
        checklist = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [(item["text"], item["state"]) for item in checklist] == [(original, "unassigned")]


async def test_inline_quotes_preserve_uncovered_text_and_do_not_reuse_owners_after_a_new_input(
    tmp_path,
):
    path = tmp_path / "project"
    phrase = "Reopen the record"
    original = f'In "{path}": save the record. {phrase} and verify its balance.'
    proposals = [{"outcome": "Reopen locally", "workspace_reference": str(path)}]
    owners = [dict(input_revision=1, quote=phrase, owner_index=0, participant_indices=[0])]
    async with planner(tmp_path, proposals, source_assignments=owners) as (
        _,
        client,
        _,
        entered,
        release,
    ):
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        incomplete = await accepted(client, epoch, original, "single-partial-owner")
        await asyncio.wait_for(entered.wait(), 8)
        release.set()
        blocked = await wait_plan(client, incomplete, "blocked")
        assert blocked["planning"]["reason"] == "source_acceptance_owner_missing"
        assert blocked["work_item_count"] == 0

        # A multi-item plan keeps its uncovered obligations visible for later assignment.
        proposals.append({"outcome": "Verify the balance", "workspace_reference": str(path)})
        goal = await accepted(client, epoch, original, "split")
        await wait_plan(client, goal, "proposed")
        url = f"{ROOT}/objectives/{goal}/requirements"
        page = (await client.get(url)).json()["items"]
        assert [r["text"] for r in page] == [
            f'In "{path}": save the record.',
            phrase,
            "and verify its balance.",
        ]
        assert [r["state"] for r in page] == ["unassigned", "awaiting_evidence", "unassigned"]
        cursor = (await client.get(url, params={"limit": 1})).json()["next_cursor"]
        owners.clear()
        message = "Include the currency in the receipt."
        assert (
            await client.post(
                f"{ROOT}/objectives/{goal}/inputs",
                headers=key("update"),
                json={"database_epoch": epoch, "text": message},
            )
        ).status_code == 202
        await wait_plan(client, goal, "proposed")
        stale = await client.get(url, params={"cursor": cursor})
        assert stale.status_code == 400 and stale.json()["error"]["code"] == "invalid_request"
        updated = (await client.get(url)).json()["items"]
        assert [r["id"] for r in updated[:3]] == [r["id"] for r in page]
        assert all(row["state"] == "unassigned" for row in updated)
        assert updated[-1]["text"] == message


async def test_unresolved_source_and_its_proposal_count_as_one_missing_owner(tmp_path):
    original = "Have the ledger workspace verify the currency."
    proposals = [{"outcome": "Check the currency", "workspace_reference": "ledger"}]
    owners = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    async with planner(tmp_path, proposals, source_assignments=owners) as (
        _,
        client,
        _,
        _,
        release,
    ):
        for parent in ("east", "west"):
            await register(client, tmp_path / parent / "ledger", "ledger")
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "ambiguous")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 0 and detail["unassigned_required"] == 1
        url = f"{ROOT}/objectives/{goal}"
        row = (await client.get(url + "/requirements")).json()["items"][0]
        assert row["state"] == "awaiting_workspace" and row["owner_task_id"] is None
