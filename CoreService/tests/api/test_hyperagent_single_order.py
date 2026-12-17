"""One explicit single-workspace order remains one bounded original assignment."""

import pytest

from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import dispatch_service, task_rows
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_workspace_profiles import profile

HEADER = (
    "\u8bf7\u73b0\u5728\u7ed9\u5df2\u767b\u8bb0\u7684 Harbor \u5de5\u4f5c\u533a"
    "\u6d3e\u53d1\u4e00\u5f20\u72ec\u7acb\u5f00\u53d1\u5de5\u5355\uff0c"
)
FIRST = "Build a booking CLI in the new folder. Only modify this folder. "
SECOND = "Test a restart and a two-process race. Report the observed throughput."


ORIGINAL_QUOTES = (FIRST.strip(), SECOND)


async def test_fully_quoted_single_order_can_share_constraints_with_later_local_stages(tmp_path):
    parts = [
        HEADER + "Build a booking CLI.",
        "Only modify the selected directory.",
        "Allocate the smallest available room.",
        "Test a restart.",
        "Summarize the results.",
    ]
    original = " ".join(parts)
    claims = [
        {
            "input_revision": 1,
            "quote": part,
            "owner_index": owner,
            "participant_indices": participants,
        }
        for part, owner, participants in zip(
            parts, [0, 0, 0, 1, 2], [[0, 1, 2], [0, 1], [0], [1], [2]], strict=True
        )
    ]
    async with dispatch_service(
        tmp_path,
        [
            {"workspace_reference": "Harbor", "outcome": step}
            for step in ("Build", "Test", "Report")
        ],
        dependencies=[link(0, 1, "CLI"), link(1, 2, "Test results")],
        source_assignments=claims,
    ) as (_, client, *_):
        await profile(client, tmp_path / "project", aliases=["Harbor"])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "single-quoted")
        detail = await wait_plan(client, goal, ("proposed", "blocked"))
        assert detail["planning"]["status"] == "proposed"
        (task,) = await task_rows(client, goal)
        (requirement,) = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()[
            "items"
        ]
        assert requirement["owner_task_id"] == task["id"]
        assert requirement["text"] == original


async def one_plan(
    tmp_path,
    text,
    *,
    quotes=ORIGINAL_QUOTES,
    targets=("Harbor", "Harbor"),
    revision=2,
    participants=False,
):
    proposals = [
        {"outcome": step, "workspace_reference": name}
        for step, name in zip(("Develop", "Test"), targets, strict=True)
    ]
    claims = [
        {
            **({"input_revision": revision} if revision is not None else {}),
            "quote": quote,
            "owner_index": i,
            "participant_indices": [i] if participants else [],
        }
        for i, quote in enumerate(quotes)
    ]
    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=[link(0, 1, "Inspect the runnable build")],
        source_assignments=claims,
    ) as (_, client, *_):
        await profile(client, tmp_path / "project", aliases=["Harbor"])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, text, "single-request")
        detail = await wait_plan(client, goal, ("proposed", "blocked"))
        tasks = await task_rows(client, goal)
        requirements = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        return detail["planning"], tasks, requirements


@pytest.mark.parametrize(
    ("prefix", "revision", "participants"),
    [
        (HEADER, 2, False),
        (HEADER, None, True),
        ("Send one independent development ticket to Harbor workspace: ", 1, True),
    ],
)
async def test_one_original_order_owns_implementation_and_verification(
    tmp_path, prefix, revision, participants
):
    text = prefix + FIRST + SECOND
    plan, tasks, requirements = await one_plan(
        tmp_path, text, revision=revision, participants=participants
    )
    assert plan["status"] == "proposed"
    (item,) = tasks
    (requirement,) = requirements
    assert requirement["text"] == text
    assert requirement["owner_task_id"] == item["id"]
    assert plan["plan"]["dependencies"] == []


@pytest.mark.parametrize(
    "text,quotes,targets",
    [
        (HEADER + FIRST + SECOND, ("Not in the request", SECOND), ("Harbor", "Harbor")),
        (HEADER + FIRST + SECOND, (FIRST.strip(), SECOND), ("Harbor", "Archive")),
        (
            HEADER + FIRST + SECOND + " Ask Archive to review this.",
            (FIRST.strip(), SECOND),
            ("Harbor", "Harbor"),
        ),
        ("Example: " + HEADER + FIRST + SECOND, (FIRST.strip(), SECOND), ("Harbor", "Harbor")),
        (
            HEADER + FIRST + SECOND + " Assign a separate task to Archive.",
            (FIRST.strip(), SECOND + " Assign a separate task to Archive."),
            ("Harbor", "Harbor"),
        ),
    ],
)
async def test_single_order_cannot_rebind_uncertain_or_foreign_sources(
    tmp_path, text, quotes, targets
):
    plan, tasks, _ = await one_plan(tmp_path, text, quotes=quotes, targets=targets)
    assert plan["reason"] == "source_input_missing"
    assert not tasks


async def phased_order(tmp_path, *, middle, participants):
    parts = ["Build the CLI under ledger/ only", "Test a restart.", "Report the results."]
    original = HEADER + parts[0] + middle + parts[1] + " " + parts[2]
    proposals = [{"workspace_reference": "Harbor", "outcome": step} for step in parts]
    claims = [
        {
            "input_revision": 1,
            "quote": step,
            "owner_index": index,
            "participant_indices": members,
        }
        for index, (step, members) in enumerate(zip(parts, participants, strict=True))
    ]
    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=[link(0, 1, "Runnable CLI"), link(1, 2, "Test results")],
        source_assignments=claims,
    ) as (_, client, *_):
        await profile(client, tmp_path / "project", aliases=["Harbor"])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "local-phases")
        detail = await wait_plan(client, goal, ("proposed", "blocked"))
        return original, detail["planning"], await task_rows(client, goal)


@pytest.mark.parametrize(
    "middle",
    [
        ", README and tests. ",
        ", documentation, and reproducible automated tests. ",
        "\u3001README \u548c\u6d4b\u8bd5\u3002",
        "\u3001\u4e2d\u6587 README \u548c\u53ef\u91cd\u590d\u7684"
        "\u81ea\u52a8\u5316\u6d4b\u8bd5\u3002",
    ],
)
async def test_single_ticket_preserves_the_entire_deliverable_list_for_joint_local_phases(
    tmp_path, middle
):
    original, plan, tasks = await phased_order(
        tmp_path, middle=middle, participants=[[0], [0, 1], [0, 1, 2]]
    )
    assert plan["status"] == "proposed"
    assert len(tasks) == 1
    (proposal,) = plan["plan"]["proposals"]
    assert proposal["outcome"] == original
    (claim,) = plan["plan"]["source_assignments"]
    assert claim["quote"] == original
    assert claim["participant_indices"] == [claim["owner_index"]] == [0]
    assert not plan["plan"]["dependencies"]


@pytest.mark.parametrize(
    ("middle", "participants"),
    [
        (", README. Ask Finance to approve. ", [[0], [0, 1], [0, 1, 2]]),
        (", README. Archive the export. ", [[0], [0, 1], [0, 1, 2]]),
        (", then send a copy to Finance. ", [[0], [0, 1], [0, 1, 2]]),
        (", README and send a copy to Finance. ", [[0], [0, 1], [0, 1, 2]]),
        ("\uff0c\u7136\u540e\u5220\u9664\u5907\u4efd\u3002", [[0], [0, 1], [0, 1, 2]]),
        (", README and tests. ", [[0, 1], [0, 1], [0, 1, 2]]),
    ],
)
async def test_single_ticket_cannot_absorb_an_uncovered_sentence_or_future_participant(
    tmp_path, middle, participants
):
    _, plan, tasks = await phased_order(tmp_path, middle=middle, participants=participants)
    assert plan["status"] == "blocked"
    assert plan["reason"] == "source_acceptance_owner_missing"
    assert not tasks


@pytest.mark.parametrize(
    "limit",
    [
        "At most one reservation can succeed. ",
        "\u540c\u4e00\u5e93\u5b58\u53ea\u80fd\u4e00\u4eba\u6210\u529f\u3002",
    ],
)
async def test_a_limit_between_local_execution_and_verification_stays_in_the_order(tmp_path, limit):
    text = HEADER + FIRST + limit + SECOND
    plan, tasks, requirements = await one_plan(tmp_path, text, revision=1, participants=True)
    assert plan["status"] == "proposed"
    (item,) = tasks
    (requirement,) = requirements
    assert requirement["owner_task_id"] == item["id"]
    assert requirement["text"] == text
    assert plan["plan"]["proposals"][0]["outcome"] == text


@pytest.mark.parametrize(
    "gap",
    [
        "At most one reservation can succeed. Send a copy to Finance. ",
        "At most one reservation can succeed, then send a copy to Finance. ",
        "\u53ea\u80fd\u4e00\u4eba\u6210\u529f\u5e76\u5220\u9664\u5907\u4efd\u3002",
        pytest.param(
            "\u540c\u6279\u53ea\u80fd\u4e00\u4eba\u6210\u529f\u5e76\u5220\u9664\u5907\u4efd\u3002",
            id="quantity-followed-by-an-action",
        ),
        "> At most one reservation can succeed.\n",
    ],
)
async def test_an_unclaimed_instruction_or_example_cannot_become_a_limit(tmp_path, gap):
    plan, tasks, _ = await one_plan(
        tmp_path, HEADER + FIRST + gap + SECOND, revision=1, participants=True
    )
    assert plan["status"] == "blocked"
    assert not tasks
