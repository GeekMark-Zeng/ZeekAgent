"""A local contribution may create every file required by its original order."""

import asyncio

import pytest

from tests.api.test_hyperagent_dispatch import ROOT, allow_dispatch, dispatch_service, wait_status
from tests.api.test_hyperagent_notifications import page
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_task_constraints import scope_decision


@pytest.mark.parametrize("case", ["required_files", "empty_handoff", "explicit_limit"])
async def test_local_development_preserves_the_original_file_scope(tmp_path, case):
    header = (
        "Develop two offline projects in the following two registered workspaces, "
        "one work order per workspace. Each project must write a runnable implementation, "
        "README.md, and reproducible automated tests."
    )
    entry = "Build an offline planner in planner.py."
    limit = "Only edit planner.py in North."
    duties = [f"North: {entry}", "South: Inspect the local notes."]
    if case == "explicit_limit":
        duties[0] += " " + limit
    original = "\n\n".join([header, *duties])
    proposals = [dict(outcome=duty, workspace_reference=duty.split(":")[0]) for duty in duties]
    first_handoff = False
    wrote = False
    reported = False
    result = "The local planner implementation is available for review."
    main_resumed = asyncio.Event()
    settle = asyncio.Event()

    def classify(body):
        prompt = str(body["messages"])
        if duties[0] not in prompt:
            return decision("question")
        intent = decision()
        intent["task_constraint"] = scope_decision(
            evidence=limit if case == "explicit_limit" else entry,
            allow=[dict(kind="file", path="planner.py", operations=["create", "write"])],
        )["task_constraint"]
        return intent

    async def respond(body):
        nonlocal first_handoff, wrote, reported
        if duties[0] not in str(body["messages"]):
            return chat_stream()
        tools = {t["function"]["name"] for t in body.get("tools", [])}
        if "write_file" not in tools:
            return chat_stream()
        if case == "empty_handoff" and not first_handoff:
            first_handoff = True
            return chat_stream()
        if not wrote:
            wrote = True
            paths = {
                "planner.py": "print(1)\n",
                "README.md": "Run planner.py.\n",
                "tests/test_planner.py": "assert 1 == 1\n",
            }
            return tool_stream([("write_file", dict(path=p, content=c)) for p, c in paths.items()])
        if not reported and "report_to_coordinator" in tools:
            reported = True
            return tool_stream([("report_to_coordinator", dict(kind="result", summary=result))])
        main_resumed.set()
        await settle.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, proposals, main_reply=respond, intent_reply=classify) as (
        _,
        client,
        _,
        _,
        calls,
    ):
        north = tmp_path / "north" / "project"
        await profile(client, north, name="North", aliases=["North"])
        await profile(client, tmp_path / "south" / "project", name="South", aliases=["South"])
        response = await client.post(
            ROOT + "/objectives",
            json={
                "database_epoch": await allow_dispatch(client),
                "text": original,
                "execution_settings": {"permission_level": "workspace_full"},
            },
            headers=key(case),
        )
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        try:
            north_task = next(
                t for t in await dispatched(client, goal, 2) if t["workspace_name"] == "North"
            )
            try:
                await asyncio.wait_for(main_resumed.wait(), timeout=8)
            except TimeoutError:
                run = (await client.get(f"/api/v1/runs/{north_task['run_id']}")).json()
                pytest.fail(
                    f"No implementation handoff: {run['status']} {run.get('reason')} "
                    f"({len(calls)} calls, wrote={wrote}, reported={reported})"
                )
            run = await wait_status(client, north_task["run_id"], "running")
            assert run["status"] == "running" and (north / "planner.py").exists()
            assert (north / "README.md").exists() == (case != "explicit_limit")
            assert (north / "tests/test_planner.py").exists() == (case != "explicit_limit")
            notices = (await page(client, objective_id=goal, include_stage_previews=True))["items"]
            assert any(
                n.get("source", {}).get("label") == result and n["state"] == "recorded"
                for n in notices
                if n.get("source")
            )
        finally:
            settle.set()
