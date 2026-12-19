"""Verify a managed report against the original outcomes actually assigned to its recipient."""

import asyncio
import json
import re

from tests.api.test_hyperagent_delivery_summary import deliveries
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_directed_inputs import send, source_record
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.domain.runs import Run


async def test_native_review_gets_a_bindable_original_requirement_only_for_its_own_workspace(
    tmp_path,
):
    async with deliveries(tmp_path, pause=True) as (app, client, _, _, work, _, originals, _):
        for item in work:
            run = Run.model_validate((await client.get("/api/v1/runs/" + item["run_id"])).json())
            review = RunDeliveryContext(app.state.connections.business, run)
            context, criteria = await review.outcomes(check_name="acceptance")
            expected = next(text for text in originals if item["workspace_name"] in text)
            other = next(text for text in originals if text != expected)
            bound = [value.partition("\n") for value in criteria if value.startswith("criterion:")]
            assert [label for _, _, label in bound] == [expected]
            assert re.fullmatch(r"criterion:[a-f0-9]{64}", bound[0][0])
            assert other not in context and not any(other in value for value in criteria)


async def test_pending_participant_cannot_remove_the_producers_only_verification_duty(tmp_path):
    service, web = tmp_path / "producer" / "api", tmp_path / "recipient" / "web"
    joint = f'Save a record through "{service}" and reopen the same record from "{web}".'
    local_web = f'For "{web}" check the ledger page.'
    proposals = [
        {"outcome": "Publish the ledger", "workspace_reference": str(service)},
        {"outcome": "Open the ledger page", "workspace_reference": str(web)},
    ]
    claims = [
        dict(input_revision=1, quote=joint, owner_index=0, participant_indices=[0, 1]),
        dict(input_revision=1, quote=local_web, owner_index=1, participant_indices=[1]),
    ]
    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=[link(0, 1)],
        source_assignments=claims,
        hold_execution=True,
    ) as (app, client, _, invoked, _):
        await register(client, service, "API")
        await register(client, web, "Web")
        goal = await accepted(
            client, await allow_dispatch(client), joint + "\n" + local_web, "joint"
        )
        await asyncio.wait_for(invoked.wait(), 12)
        checklist = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        requirement = next(row for row in checklist if row["text"] == joint)
        producer = (await client.get(f"{ROOT}/tasks/{requirement['owner_task_id']}")).json()
        assert producer["workspace_name"] == "API"
        run = Run.model_validate((await client.get("/api/v1/runs/" + producer["run_id"])).json())
        _, criteria = await RunDeliveryContext(app.state.connections.business, run).outcomes(
            check_name="acceptance"
        )
        assert [c.partition("\n")[2] for c in criteria if c.startswith("criterion:")] == [joint]
        assert requirement["state"] == "joint_evidence_required"


async def test_primary_report_can_bind_the_same_inspected_file_after_a_paraphrase_is_rejected(
    tmp_path,
):
    original = "Inspect the release note in Harbor."
    plan = [{"outcome": "Check the release note", "workspace_reference": "Harbor"}]
    claims = [
        {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    ]
    responses = []

    async def respond(body):
        responses.append(body["messages"])
        if len(responses) == 1:
            return tool_stream([("read_file", {"path": "release.txt"})])
        if len(responses) in (2, 3):
            proof = submission(paths=["release.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement="The release note is readable." if len(responses) == 2 else original,
                evidence_kind="inspection",
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path, plan, source_assignments=claims, main_reply=respond, verification_requested=True
    ) as (_, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / "release.txt").write_text("Release 3 is ready.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "release")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        (outcome,) = (await client.get(path + "/requirements")).json()["items"]
        assert (await client.get(path)).json()["closure"] == "completed"
        assert (outcome["text"], outcome["state"], outcome["evidence"]["run_id"]) == (
            original,
            "local_verified",
            task["run_id"],
        )
        assert any(
            "Current evidence has not been bound" in str(message.get("content", ""))
            for message in responses[2]
            if message.get("role") == "tool"
        )


async def test_followup_delivered_during_execution_requires_evidence_in_the_same_run(tmp_path):
    project = tmp_path / "project"
    original = f'Inspect the release note in "{project}".'
    addition = f'For "{project}": verify the release date as well.'
    proposal = {"outcome": "Check the release note", "workspace_reference": str(project)}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    started, release = asyncio.Event(), asyncio.Event()
    inspected, submissions = False, []

    async def respond(body):
        nonlocal inspected
        messages = body["messages"]
        if "verify the release date as well" not in json.dumps(messages):
            started.set()
            await release.wait()
            return chat_stream()
        if not inspected:
            inspected = True
            return tool_stream([("read_file", {"path": "release.txt"})])
        feedback = next((m["content"] for m in reversed(messages) if m["role"] == "tool"), "")
        if not submissions or len(submissions) == 1 and "has not been bound" in feedback:
            texts = [original, addition] if submissions else [original]
            proof = submission(paths=["release.txt"])
            item = proof["report"]["acceptance_items"][0]
            proof["report"]["acceptance_items"] = [
                {**item, "requirement": t, "evidence_kind": "inspection"} for t in texts
            ]
            submissions.append(texts)
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [proposal],
        source_assignments=[claim],
        main_reply=respond,
        verification_requested=True,
    ) as (app, client, *_):
        await profile(client, project, aliases=["Harbor"])
        (project / "release.txt").write_text("Release 3, dated 24 November.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "release-with-date")
        try:
            (task,) = await dispatched(client, goal, 1)
            await asyncio.wait_for(started.wait(), 10)
            added = await send(client, goal, epoch, addition, "followup-date")
            (delivery,) = (await source_record(client, goal, added))["deliveries"]
            assert delivery["state"] == "pending"
            pending = await app.state.runs.get(task["run_id"])
            _, before = await RunDeliveryContext(app.state.connections.business, pending).outcomes(
                check_name="acceptance"
            )
            assert [c.partition("\n")[2] for c in before if c.startswith("criterion:")] == [
                original
            ]
        finally:
            release.set()
        await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        (delivery,) = (await source_record(client, goal, added))["deliveries"]
        assert delivery["state"] == "delivered"
        run = await app.state.runs.get(task["run_id"])
        _, criteria = await RunDeliveryContext(app.state.connections.business, run).outcomes(
            check_name="acceptance"
        )
        assert [c.partition("\n")[2] for c in criteria if c.startswith("criterion:")] == [
            original,
            addition,
        ]
        assert submissions == [[original], [original, addition]]
        goal_path = f"{ROOT}/objectives/{goal}"
        outcomes = (await client.get(goal_path + "/requirements")).json()["items"]
        assert [(row["text"], row["state"], row["evidence"]["run_id"]) for row in outcomes] == [
            (text, "local_verified", run.id) for text in (original, addition)
        ]
        assert (await client.get(goal_path)).json()["closure"] == "completed"


async def test_goal_signs_the_original_from_a_paraphrased_independent_inspection(tmp_path):
    original = "Inspect the release note in Harbor."
    plan = [{"outcome": "Check the release note", "workspace_reference": "Harbor"}]
    claims = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    actions = []
    paths = ["release.txt", "receipt.test.cjs"]

    async def respond(body):
        tools = {t["function"]["name"] for t in body.get("tools", [])}
        if not actions and "read_file" in tools and schema_name(body) != "VerificationReport":
            actions.append("owner-read")
            return tool_stream([("read_file", {"path": path}) for path in paths])
        if "GoalCriterionPatch" in tools:
            actions.append("bind")
            return tool_stream(
                [
                    (
                        "GoalCriterionPatch",
                        {
                            "bindings": [
                                {
                                    "criterion_id": "criterion:1",
                                    "item_index": 0,
                                    "evidence_ref": "observation:1",
                                }
                            ],
                        },
                    )
                ]
            )
        if schema_name(body) == "VerificationReport":
            if "inspect" not in actions:
                actions.append("inspect")
                return tool_stream(
                    [
                        (
                            "run_validation",
                            {
                                "program": "node",
                                "argv": ["--test", paths[1]],
                                "input_paths": paths,
                            },
                        )
                    ]
                )
            message = next(m for m in reversed(body["messages"]) if m["role"] == "tool")
            receipt = json.loads(message["content"])
            assert receipt["exit_code"] == 0, receipt
            report = submission(paths=paths, process_ids=[receipt["process_id"]])["report"]
            report["acceptance_items"][0].update(
                requirement="The release note is readable.",
                evidence_kind="execution",
                evidence="The release note check verified the complete release.txt contents.",
            )
            return json_stream(report)
        return chat_stream()

    async with dispatch_service(
        tmp_path, plan, source_assignments=claims, main_reply=respond, verification_requested=True
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / "release.txt").write_text("Release 3 is ready.", encoding="utf-8")
        (project / paths[1]).write_text(
            "const assert = require('node:assert/strict');\n"
            "const fs = require('node:fs');\n"
            "require('node:test')('release note', () => "
            "assert.equal(fs.readFileSync('release.txt', 'utf8'), 'Release 3 is ready.'));\n",
            encoding="utf-8",
        )
        epoch = await allow_dispatch(client)
        result = await client.post(
            ROOT + "/objectives",
            headers=key("goal-inspection"),
            json={
                "database_epoch": epoch,
                "text": original,
                "execution_settings": {
                    "verification_strategy": "goal",
                    "permission_level": "workspace_full",
                },
            },
        )
        assert result.status_code == 202
        goal = result.json()["objective_id"]
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        run = await app.state.runs.get(task["run_id"])
        _, criteria = await RunDeliveryContext(app.state.connections.business, run).outcomes(
            check_name="acceptance"
        )
        (source_id,) = [c.partition("\n")[0] for c in criteria if c.startswith("criterion:")]
        phase = next(p for p in reversed(run.phases) if p.phase == "verify")
        report = phase.details["reports"]["acceptance"]["report"]
        assert [(row["criterion_id"], row["status"]) for row in report["acceptance_items"]] == [
            (source_id, "passed")
        ]
        path = f"{ROOT}/objectives/{goal}"
        (outcome,) = (await client.get(path + "/requirements")).json()["items"]
        assert actions == ["owner-read", "inspect", "bind"]
        assert (await client.get(path)).json()["closure"] == "completed"
        assert outcome["text"] == original and outcome["state"] == "local_verified"
        assert outcome["evidence"]["run_id"] == task["run_id"]
        notices = (
            await client.get(
                ROOT + "/notifications",
                params={"objective_id": goal, "include_execution_summaries": True},
            )
        ).json()["items"]
        assert all(notice["purpose"] != "execution_summary" for notice in notices)
