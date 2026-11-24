"""Exercise the accepted coordinator routes at the actual model request boundary."""

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_directed_inputs import send
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_inquiries import finished_review
from tests.api.test_hyperagent_memories import remember
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import accepted, document, wait_plan, write
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


def configured(*fallbacks):
    config = document()
    config["providers"]["first"]["definition"]["fallback_model_refs"] = list(fallbacks)
    return config


def proposed():
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=json_stream(
            {
                "summary": "Compare receipts",
                "proposals": [{"outcome": "Verify the receipt", "workspace_reference": None}],
                "dependencies": [],
            }
        ).encode(),
    )


@asynccontextmanager
async def service(root, config, reply):
    write(root, config)
    app = create_app(AppSettings(data_dir=root), model_transport=httpx2.MockTransport(reply))
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        yield client, (await client.get(ROOT)).json()["database_epoch"]


async def test_planning_uses_the_accepted_fallback_and_reports_its_actual_route(tmp_path):
    calls = []

    async def reply(request):
        calls.append((request.url.host, json.loads(request.content)))
        return httpx2.Response(503) if request.url.host == "first.example.test" else proposed()

    async with service(tmp_path, configured("second/test-model"), reply) as (client, epoch):
        goal = await accepted(client, epoch, "Compare receipt ROUTE_672.", "begin")
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert plan["status"] == "proposed", (plan, [host for host, _ in calls])
        assert (plan["model_ref"], plan["provider_name"]) == ("second/test-model", "second")
        assert [host for host, _ in calls] == ["first.example.test", "second.example.test"]
        assert all("ROUTE_672" in json.dumps(body["messages"]) for _, body in calls)
        job = (await client.get(f"/api/v1/jobs/{plan['job_id']}")).json()["result"]
        assert_design_schema("HyperCoordinationJobResult", job)
        assert_design_schema("HyperPlanningReceipt", plan)
        assert job["model_ref"] == plan["model_ref"]
        change = job["fallback"]
        assert change == plan["fallback"]
        assert (change["from_model_ref"], change["reason"]) == (
            "first/test-model",
            "model_service_unavailable",
        )
        receipts = (await client.get(f"{ROOT}/objectives/{goal}/context")).json()["items"]
        assert {r["model_ref"] for r in receipts} == {"first/test-model", "second/test-model"}
        actual = next(r for r in receipts if r["model_ref"] == job["model_ref"])
        assert_design_schema("HyperContextDecision", actual)
        assert change["provider_id"] == actual["provider_id"]
        assert change["endpoint_ref"] == actual["endpoint_ref"]


async def test_new_fallback_never_receives_an_earlier_primary_only_instruction(tmp_path):
    calls = []

    async def reply(request):
        calls.append((request.url.host, json.loads(request.content)))
        return proposed() if len(calls) == 1 else httpx2.Response(503)

    async with service(tmp_path, configured(), reply) as (client, epoch):
        goal = await accepted(client, epoch, "Verify PRIVATE_FIRST_ROUTE_903.", "original")
        await wait_plan(client, goal, "proposed")
        write(tmp_path, configured("second/test-model"))
        path = f"{ROOT}/objectives/{goal}"
        response = await client.post(
            path + "/inputs",
            json={"database_epoch": epoch, "text": "Also verify the totals."},
            headers=key("more"),
        )
        assert response.status_code == 202, response.text
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert (plan["status"], plan["reason"]) == ("blocked", "required_source_route_denied")
        assert [host for host, _ in calls] == ["first.example.test", "first.example.test"]
        assert "PRIVATE_FIRST_ROUTE_903" in json.dumps(calls[-1][1]["messages"])
        job = (await client.get(f"/api/v1/jobs/{plan['job_id']}")).json()["result"]
        assert job["model_ref"] == "first/test-model" and "fallback" not in job


async def test_removing_a_fallback_while_the_primary_is_in_flight_prevents_sending(tmp_path):
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def reply(request):
        calls.append(request.url.host)
        started.set()
        await release.wait()
        return httpx2.Response(503)

    async with service(tmp_path, configured("second/test-model"), reply) as (client, epoch):
        try:
            goal = await accepted(client, epoch, "Compare the two receipts.", "begin")
            await asyncio.wait_for(started.wait(), 8)
            write(tmp_path, configured())
        finally:
            release.set()
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert (plan["status"], plan["reason"]) == ("blocked", "coordinator_binding_changed")
        assert calls == ["first.example.test"]


async def test_withdrawn_standby_is_skipped_when_a_later_accepted_route_can_finish(tmp_path):
    config = configured("second/test-model", "third/test-model")
    third = deepcopy(config["providers"]["second"])
    third["definition"].update(name="third", base_url="https://third.example.test/v1")
    config["providers"]["third"] = third
    calls = []

    async def reply(request):
        calls.append(request.url.host)
        if request.url.host == "first.example.test":
            config["providers"]["first"]["definition"]["fallback_model_refs"] = ["third/test-model"]
            write(tmp_path, config)
            return httpx2.Response(503)
        return proposed()

    async with service(tmp_path, config, reply) as (client, epoch):
        goal = await accepted(client, epoch, "Check the routing receipt.", "begin")
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert (plan["status"], plan["model_ref"]) == ("proposed", "third/test-model"), plan
        assert calls == ["first.example.test", "third.example.test"]


async def test_optional_memory_is_recalled_again_for_the_fallback_endpoint(tmp_path):
    calls = []
    marker = "Use CARGO_PRIMARY_910 in cargo receipts."

    async def reply(request):
        calls.append((request.url.host, json.loads(request.content)["messages"]))
        return httpx2.Response(503) if len(calls) == 1 else proposed()

    async with service(tmp_path, configured(), reply) as (client, epoch):
        _, memory = await remember(client, epoch, marker, "remember")
        write(tmp_path, configured("second/test-model"))
        goal = await accepted(client, epoch, "Prepare the cargo receipt.", "goal")
        plan = (await wait_plan(client, goal, ("proposed", "blocked")))["planning"]
        assert plan["status"] == "proposed", plan
        assert [host for host, _ in calls] == ["first.example.test", "second.example.test"]
        assert marker in str(calls[0][1]) and marker not in str(calls[1][1])
        uri = f"{ROOT}/objectives/{goal}/context"
        receipts = (await client.get(uri)).json()["items"]
        for receipt in receipts:
            listed = (await client.get(f"{uri}/{receipt['id']}/sources")).json()["items"]
            ids = [item["resource_id"] for item in listed if item["kind"] == "memory"]
            assert ids == ([memory["id"]] if receipt["model_ref"] == "first/test-model" else [])


@pytest.mark.parametrize("outside_report_grant", [False, True])
async def test_report_fallback_obeys_the_reporting_workspace_grant(tmp_path, outside_report_grant):
    project = tmp_path / "ledger"
    owner = "second" if outside_report_grant else "first"
    backup = f"{owner}/backup-review"
    config = configured(backup)
    profiles = config["providers"][owner]["definition"]["model_profiles"]
    profiles.append(dict(profiles[0], name="backup-review"))
    marker = "The retained inventory receipt is REPORT_LOCAL_507."
    reviews = []
    offered = False

    def plan_reply(_):
        # The workspace Run is admitted with a primary-only execution configuration.
        workspace_config = deepcopy(config)
        workspace_config["providers"]["first"]["definition"]["fallback_model_refs"] = []
        write(tmp_path, workspace_config)

    async def reply(body):
        nonlocal offered
        content = json.dumps(body["messages"])
        if "Analyze the workspace reports" in content:
            reviews.append((body["model"], content))
            if body["model"] == "test-model":
                return httpx2.Response(503)
            return json_stream(
                {"summary": "Receipt checked.", "next_steps": [], "source_numbers": [1]}
            )
        if not offered:
            offered = True
            return tool_stream([("report_to_coordinator", {"kind": "result", "summary": marker})])
        return chat_stream()

    plan = [{"outcome": "Check the inventory", "workspace_reference": str(project)}]
    async with dispatch_service(
        tmp_path, plan, config=config, planning_reply=plan_reply, main_reply=reply
    ) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check the inventory in "{project}".', "begin")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        write(tmp_path, config)
        request = await send(client, goal, epoch, "/review Check the inventory receipt.", "review")
        path = f"{ROOT}/objectives/{goal}/reviews/{request['input_id']}"
        receipt = await finished_review(app, client, path)
        assert marker in reviews[0][1]
        published = (await client.get(f"{ROOT}/tasks/{task['id']}/reports")).json()["items"]
        assert published[0]["summary"] == marker
        if outside_report_grant:
            assert (receipt["status"], receipt["reason"]) == (
                "blocked",
                "required_source_route_denied",
            )
            assert [name for name, _ in reviews] == ["test-model"]
        else:
            assert (receipt["status"], receipt["model_ref"]) == ("answered", backup), receipt
            assert_design_schema("HyperInquiryReceipt", receipt)
            assert receipt["fallback"]["from_model_ref"] == "first/test-model"
            assert [name for name, _ in reviews] == ["test-model", "backup-review"]
            assert marker in reviews[1][1] and receipt["sources"][0]["id"] == published[0]["id"]


@pytest.mark.parametrize("withdraw", [False, True])
async def test_extraction_rechecks_its_configured_fallback_before_sending_a_report(
    tmp_path, withdraw
):
    root = tmp_path / "receipts"
    config = configured("first/extraction-backup")
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    profiles.append(dict(profiles[0], name="extraction-backup"))
    marker = "Signed receipt EXTRACTION_216 resolved the difference."
    extraction_calls = []
    reported = False

    async def reply(body):
        nonlocal reported
        prompt = str(body["messages"])
        if "Infer reusable coordination lessons" in prompt:
            extraction_calls.append((body["model"], prompt))
            if body["model"] == "test-model":
                if withdraw:
                    config["providers"]["first"]["definition"]["fallback_model_refs"] = []
                    write(tmp_path, config)
                return httpx2.Response(503)
            return json_stream(
                {"lessons": [{"content": "Check signed receipts.", "quote": "Signed receipt"}]}
            )
        if "Analyze the workspace reports" in prompt:
            return json_stream(
                {"summary": "Check the receipt.", "next_steps": [], "source_numbers": [1]}
            )
        if not reported:
            reported = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": marker})]
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Verify receipts", "workspace_reference": str(root)}],
        config=config,
        memory=True,
        main_reply=reply,
    ) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        await accepted(client, epoch, f'Check receipts in "{root}".', "start")
        async with asyncio.timeout(8):
            while True:
                event = app.state.connections.business.events_committed
                jobs = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"]
                done = [
                    j
                    for j in jobs
                    if j["kind"] == "hyper_experience" and j["status"] == "succeeded"
                ]
                if done:
                    break
                await event.wait()
        assert all(marker in prompt for _, prompt in extraction_calls)
        names = [name for name, _ in extraction_calls]
        outcome = done[0]["result"]
        if withdraw:
            assert names == ["test-model"], names
            assert (outcome["proposed"], outcome["reason"]) == (0, "coordinator_binding_changed")
        else:
            assert names == ["test-model", "extraction-backup"]
            assert outcome["proposed"] == 1 and not outcome["reason"]
