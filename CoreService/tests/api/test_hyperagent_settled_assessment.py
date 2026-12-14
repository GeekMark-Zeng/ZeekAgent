"""A finished workspace with incomplete formal evidence yields an actionable negative assessment."""

import asyncio

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


@pytest.mark.parametrize(
    ("summary", "observation", "expected_blocker"),
    [
        pytest.param(
            "The signed reference is absent.",
            "The reference is absent.",
            "The reference is absent.",
            id="recorded-blocker",
        ),
        pytest.param(
            "Read the signed reference.\nExisting observations without a complete supported "
            "scenario: 0. Their recorded evidence is retained.",
            "The reference was read and both signatures matched.",
            "Some observations lack a complete verification scenario and matching assertions.",
            id="blocked-observation",
        ),
    ],
)
async def test_only_a_current_settled_workspace_can_report_an_unsuccessful_assessment(
    tmp_path, summary, observation, expected_blocker
):
    directory = tmp_path / "journal"
    duty = f'In "{directory.as_posix()}" inspect release.txt.'
    rollup = "Give the release manager a go/no-go recommendation based on the findings."
    release = asyncio.Event()
    published = False

    async def respond(body):
        nonlocal published
        if schema_name(body) == "VerificationReport":
            report = submission(paths=["release.txt"])["report"]
            report.update(status="blocked", summary=summary, user_answer=None)
            report["acceptance_items"][0].update(
                requirement=duty, status="blocked", evidence=observation
            )
            return json_stream(report)
        if not published and any(
            t["function"]["name"] == "report_to_coordinator" for t in body.get("tools", [])
        ):
            published = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": "The local file exists."})]
            )
        await release.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": duty, "workspace_reference": str(directory)}],
        source_assignments=[
            dict(input_revision=1, quote=duty, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
        verification_requested=True,
    ) as (app, client, *_):
        await register(client, directory, "journal")
        (directory / "release.txt").write_text("Unsigned.\n", encoding="utf-8")
        goal = await accepted(
            client, await allow_dispatch(client), duty + "\n" + rollup, "blocked-assessment"
        )
        path = f"{ROOT}/objectives/{goal}"
        try:
            plan = await wait_plan(client, goal, ("blocked", "proposed"))
            assert plan["planning"]["status"] == "proposed", plan["planning"]
            (item,) = await dispatched(client, goal, 1)
            pending = (await client.get(path)).json()
            assert pending["synthesis"]["status"] == "awaiting_evidence"
        finally:
            release.set()
        await wait_status(
            client, item["run_id"], "succeeded", database=app.state.connections.business
        )
        done = (await client.get(path)).json()
        assessment = done["synthesis"]
        assert (
            assessment["status"] == "blocked"
            and assessment["reason"] == "workspace_acceptance_incomplete"
        )
        assert assessment["assessment_digest"].startswith("sha256:")
        assert_design_schema("HyperSynthesis", assessment)
        (workspace_result,) = assessment["workspace_assessments"]
        assert workspace_result["task_id"] == item["id"]
        assert workspace_result["workspace_name"] == "journal"
        assert workspace_result["status"] == "incomplete"
        assert workspace_result["blocker"] == expected_blocker
        assert workspace_result["result"]["excerpt"] == "The local file exists."
        assert workspace_result["result"]["run_id"] == item["run_id"]
        assert done["closure"] == "open" and not done.get("completion")
        assert (await client.get(path)).json()["synthesis"]["assessment_digest"] == assessment[
            "assessment_digest"
        ]
        workspace = item["workspace_id"]
        resource = f"/api/v1/workspaces/{workspace}"
        version = (await client.get(resource)).json()["version"]
        archived = await client.patch(
            resource, headers={"If-Match": f'"{version}"'}, json={"archived": True}
        )
        assert archived.status_code == 200
        after = (await client.get(path)).json()["synthesis"]
        assert "assessment_digest" not in after
        assert "workspace_assessments" not in after
