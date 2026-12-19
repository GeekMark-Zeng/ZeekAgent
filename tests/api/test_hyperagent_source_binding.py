"""The planner proposes work while the coordinator owns input identities."""

import json

from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan

FIRST = "Build a meeting room booking system."
NEXT = "Add a concurrency check."


def claim(text):
    return {"quote": text, "owner_index": 0, "participant_indices": [0]}


async def test_a_single_message_requires_no_revision_arithmetic_from_the_model(tmp_path):
    async with planner(tmp_path, source_assignments=[claim(FIRST)]) as (
        _,
        client,
        calls,
        _,
        release,
    ):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, FIRST, "booking")
        result = await wait_plan(client, goal, ("blocked", "proposed"))
        assert result["planning"]["status"] == "proposed", result["planning"]
        (assigned,) = result["planning"]["plan"]["source_assignments"]
        assert assigned["input_revision"] == 1 and assigned["quote"] == FIRST
        assert len(calls) == 1
        assert "input_revision" not in json.dumps(calls[0][1]["messages"])


async def test_quotes_from_different_turns_resolve_by_original_text_even_in_reverse_order(tmp_path):
    claims = [claim(FIRST)]
    async with planner(tmp_path, source_assignments=claims) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, FIRST, "booking")
        first = await wait_plan(client, goal, ("blocked", "proposed"))
        assert first["planning"]["status"] == "proposed"
        claims.insert(0, claim(NEXT))
        response = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("next"),
            json={"database_epoch": epoch, "text": NEXT},
        )
        assert response.status_code == 202
        result = await wait_plan(client, goal, ("blocked", "proposed"))
        assert result["planning"]["status"] == "proposed", result["planning"]
        assigned = result["planning"]["plan"]["source_assignments"]
        assert {item["quote"]: item["input_revision"] for item in assigned} == {FIRST: 1, NEXT: 2}


async def test_identical_quotes_in_multiple_inputs_require_disambiguation(tmp_path):
    claims = [claim(FIRST)]
    async with planner(tmp_path, source_assignments=claims) as (_, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, FIRST, "booking")
        first = await wait_plan(client, goal, ("blocked", "proposed"))
        assert first["planning"]["status"] == "proposed"
        response = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("again"),
            json={"database_epoch": epoch, "text": FIRST + " " + NEXT},
        )
        assert response.status_code == 202
        result = await wait_plan(client, goal, ("blocked", "proposed"))
        assert result["planning"]["reason"] == "source_quote_ambiguous"
