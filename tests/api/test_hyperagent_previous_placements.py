"""A new plan can carry confirmed local responsibilities without guessing a workspace."""

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_targets import placements, register
from tests.api.test_hyperagent_task_controls import change
from tests.api.test_hyperagent_workspace_policy import change as change_intake
from tests.api.test_hyperagent_workspace_policy import policy_url


@pytest.mark.parametrize(
    "case",
    [
        "same",
        "ambiguous-name",
        "two-names",
        "two-paths",
        "independent-duty",
        "unaddressed-addition",
        "changed-scope",
        "stopped",
        "stopped-path",
        "no-source",
        "planning-without-dispatch",
        "disabled-on-replan",
        "partial-quote",
        "changed-outcome",
    ],
)
async def test_inherited_placement_requires_the_original_responsibility_and_a_current_recipient(
    tmp_path, case
):
    north, south = [tmp_path / name / "reports" for name in ("North", "South")]
    lines = [f'Check the ledger in "{north}".', f'Check the calendar in "{south}".']
    plans = [
        dict(outcome=outcome, workspace_reference=str(path))
        for path, outcome in zip(
            (north, south), ("Ledger inspection", "Calendar inspection"), strict=True
        )
    ]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(lines)
    ]
    async with planner(tmp_path, plans, source_assignments=claims) as (_, client, _, _, release):
        first = await register(client, north, "North")
        second = await register(client, south, "North" if case == "ambiguous-name" else "South")
        for item in (first, second):
            observed = await client.get(policy_url(item["id"]))
            assert (
                await change_intake(client, item["id"], observed, "paused", item["id"])
            ).status_code == 200
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        if case != "planning-without-dispatch":
            epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(lines), "old-scope")
        release.set()
        await wait_plan(client, goal, "proposed")
        old = (await placements(client, goal))["items"][0]
        assert old["workspace"]["id"] == first["id"] and old["work_item_id"]
        if case in {"stopped", "stopped-path"}:
            stopped = await change(
                client, f"{ROOT}/tasks/{old['work_item_id']}", "stop", epoch, "stop"
            )
            assert stopped.status_code == 202
        if case == "no-source":
            del claims[0]
        if case == "disabled-on-replan":
            state = await client.get(ROOT)
            disabled = await client.patch(
                ROOT,
                headers={**key("disable"), "If-Match": state.headers["etag"]},
                json={"database_epoch": epoch, "dispatch_enabled": False},
            )
            assert disabled.status_code == 200
        if case == "changed-outcome":
            plans[0]["outcome"] = "Prepare an unrelated publication"
        addition = {
            "stopped-path": f'Inspect the autumn ledger in "{north}".',
            "changed-scope": f'Use only the workspace at "{south}" for the North review.',
            "two-names": "Inspect the North and South autumn editions.",
            "two-paths": f'Inspect the ledgers in "{north}" and "{south}".',
            "independent-duty": f'Start a new independent task in "{north}" to inspect totals.',
            "partial-quote": "North supplied the files, but South should review them.",
            "unaddressed-addition": "Inspect the new edition.",
        }.get(case, "Inspect the North autumn edition.")
        claimed = "North supplied the files" if case == "partial-quote" else addition
        claims.append(dict(input_revision=2, quote=claimed, owner_index=0, participant_indices=[0]))
        result = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("replan"),
            json={"database_epoch": epoch, "text": addition},
        )
        assert result.status_code == 202
        await wait_plan(client, goal, "proposed")
        current = (await placements(client, goal))["items"][0]
        if case == "same":
            assert current["basis"] == "binding" and current["work_item_id"] == old["work_item_id"]
            assert current["workspace"]["id"] == first["id"]
        else:
            assert current["state"] == "needs_reference" and not current["work_item_id"]


async def test_equal_titles_in_one_workspace_keep_the_task_that_owned_each_original_passage(
    tmp_path,
):
    project = tmp_path / "North" / "project"
    lines = [f'Check the {quarter} ledger in "{project}".' for quarter in ("winter", "summer")]
    plans = [dict(outcome="Verify the ledger", workspace_reference=str(project)) for _ in lines]
    claims = [
        dict(input_revision=1, quote=line, owner_index=i, participant_indices=[i])
        for i, line in enumerate(lines)
    ]
    async with planner(tmp_path, plans, source_assignments=claims) as (_, client, _, _, release):
        workspace = (await register(client, project, "North"))["id"]
        observed = await client.get(policy_url(workspace))
        assert (
            await change_intake(client, workspace, observed, "paused", "hold")
        ).status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(lines), "two-ledgers")
        release.set()
        await wait_plan(client, goal, "proposed")
        initial = (await placements(client, goal))["items"]
        assert len({row["work_item_id"] for row in initial}) == 2
        ordered = sorted(initial, key=lambda row: row["work_item_id"], reverse=True)
        for index, old in enumerate(ordered):
            claims[old["proposal_index"]].update(owner_index=index, participant_indices=[index])
        addition = "Recheck the North autumn totals."
        claims.append(
            dict(input_revision=2, quote=addition, owner_index=0, participant_indices=[0])
        )
        response = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("new-edition"),
            json={"database_epoch": epoch, "text": addition},
        )
        assert response.status_code == 202
        await wait_plan(client, goal, "proposed")
        actual = (await placements(client, goal))["items"]
        assert [(row["work_item_id"], row["basis"]) for row in actual] == [
            (row["work_item_id"], "binding") for row in ordered
        ]


@pytest.mark.parametrize("roles", ["same", "changed-owner", "missing-participant"])
async def test_redistributing_joint_only_work_requires_the_same_confirmed_participants_and_owner(
    tmp_path, roles
):
    names = ("Catalog", "Service", "Page", "Audit")
    paths = [tmp_path / n / "project" for n in names]
    group = "Verify the integration together across " + ", ".join(f'"{p}"' for p in paths[:3]) + "."
    extra = f'Inspect the log in "{paths[3]}".'
    proposals = [
        dict(outcome=f"{n} release", workspace_reference=str(p))
        for n, p in zip(names, paths, strict=True)
    ]
    plans = list(proposals[:3])
    claims = [dict(input_revision=1, quote=group, owner_index=2, participant_indices=[0, 1, 2])]
    async with planner(tmp_path, plans, source_assignments=claims) as (_, client, _, _, release):
        for n, p in zip(names, paths, strict=True):
            ws = (await register(client, p, n))["id"]
            assert (
                await change_intake(client, ws, await client.get(policy_url(ws)), "paused", ws)
            ).status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, group, "joint")
        release.set()
        await wait_plan(client, goal, "proposed")
        before = (await placements(client, goal))["items"]
        assert all(row["work_item_id"] for row in before)
        order = [2, 3, 0, 1]
        plans[:] = [proposals[i] for i in order]
        claims[0].update(
            owner_index=2 if roles == "changed-owner" else 0,
            participant_indices=[0, 2] if roles == "missing-participant" else [0, 2, 3],
        )
        claims.append(dict(input_revision=2, quote=extra, owner_index=1, participant_indices=[1]))
        entry = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("add-independent"),
            json={"database_epoch": epoch, "text": extra},
        )
        assert entry.status_code == 202, entry.text
        await wait_plan(client, goal, "proposed")
        after = (await placements(client, goal))["items"]
        assert after[1]["work_item_id"]
        observed = [after[order.index(i)]["work_item_id"] for i in range(3)]
        if roles == "same":
            assert observed == [row["work_item_id"] for row in before]
            checked, _ = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()[
                "items"
            ]
            assert checked["owner_task_id"] == before[2]["work_item_id"]
            assert {r["task_id"] for r in checked["participants"]} == set(observed)
        else:
            assert observed == [None, None, None]
        assert not (await client.get("/api/v1/sessions")).json()["items"]
