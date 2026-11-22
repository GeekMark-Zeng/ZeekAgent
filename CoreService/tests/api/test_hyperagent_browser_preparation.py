"""A failed browser setup is a settled failed check, with no evidence for objective closure."""

import asyncio
import json
import os
import secrets
import sys

import pytest

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.api.test_hyperagent_browser_delivery import formal_report
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register, task_rows
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires native workspace execution and the installed Electron browser",
)
async def test_known_unstarted_check_cannot_close_objective_and_a_fresh_check_can(tmp_path):
    project = tmp_path / "packing" / "project"
    instruction = f'Check the shipping note in "{project}".'
    plan = [{"outcome": "Verify the displayed shipment", "workspace_reference": str(project)}]
    owners = [
        {"input_revision": 1, "quote": instruction, "owner_index": 0, "participant_indices": [0]}
    ]
    resume = asyncio.Event()
    receipts = []

    async def workspace(body):
        tools = [message["content"] for message in body["messages"] if message["role"] == "tool"]
        if tools:
            content = tools[-1]
            if isinstance(content, list):
                content = next(block["text"] for block in content if block.get("type") == "text")
            value = json.JSONDecoder().raw_decode(content)[0]
            if "exit_code" not in value:
                return chat_stream()
            receipts.append(value)
            if value["exit_code"] == 0:
                proof = formal_report(["index.html"], {instruction: value["process_id"]})
                return tool_stream([("submit_verification", proof)])
            await resume.wait()
        return tool_stream(
            [
                (
                    "run_browser",
                    {
                        "entry_path": "index.html",
                        "input_paths": ["index.html"],
                        "calls": [
                            {
                                "tool": "browser_verify_text_visible",
                                "arguments": {"text": "Packing verified"},
                                "requirement": instruction,
                            }
                        ],
                    },
                )
            ]
        )

    with loopback_listener() as listener:
        secret = secrets.token_hex(32)
        async with (
            dispatch_service(
                tmp_path,
                plan,
                source_assignments=owners,
                main_reply=workspace,
                verification_requested=True,
                browser_host_secret=secret,
                port=listener.getsockname()[1],
            ) as (app, client, *_),
            paired_browser(app, tmp_path / "paired", secret, listener, background=True),
        ):
            await register(client, project, "Packing")
            (project / "index.html").write_text("<h1>Packing verified</h1>", encoding="utf-8")
            blocker = tmp_path / "paired" / "scratch"
            blocker.write_text("Existing fixture file.", encoding="utf-8")
            created = await client.post(
                ROOT + "/objectives",
                headers=key("shipping"),
                json={
                    "database_epoch": await allow_dispatch(client),
                    "text": instruction,
                    "execution_settings": {"permission_level": "workspace_full"},
                },
            )
            assert created.status_code == 202, created.text
            goal = created.json()["objective_id"]
            endpoint = f"{ROOT}/objectives/{goal}"
            db = app.state.connections.business
            try:
                async with asyncio.timeout(20):
                    while True:
                        event = db.events_committed
                        rows = await task_rows(client, goal)
                        if rows:
                            task = (await client.get(f"{ROOT}/tasks/{rows[0]['id']}")).json()
                            run = task.get("run_id")
                            if run:
                                page = (await client.get(f"/api/v1/runs/{run}/processes")).json()[
                                    "items"
                                ]
                                if page and page[0]["status"] in {
                                    "exited",
                                    "failed",
                                    "recovery_required",
                                }:
                                    first = page[0]
                                    break
                        await event.wait()
                assert (first["status"], first.get("exit_code"), first["termination_reason"]) == (
                    "exited",
                    1,
                    "error",
                )
                output = await client.get(
                    f"/api/v1/artifacts/{first['stdout_artifact_id']}/content"
                )
                failed = output.json()
                assert (
                    failed["failure_phase"] == "preparation"
                    and not failed["steps"]
                    and not failed["assertions"]
                )
                operation = await app.state.operations.get(first["operation_id"])
                assert (
                    operation.result["exit_code"] == 1
                    and operation.result["process_id"] == first["id"]
                )
                assert (await client.get(endpoint)).json()["closure"] == "open"
                (required,) = (await client.get(endpoint + "/requirements")).json()["items"]
                assert required["state"] != "local_verified" and not required.get("evidence")
                blocker.unlink()
            finally:
                resume.set()
            async with asyncio.timeout(25):
                while True:
                    event = db.events_committed
                    objective = (await client.get(endpoint)).json()
                    if objective["closure"] == "completed":
                        break
                    await event.wait()
            (verified,) = (await client.get(endpoint + "/requirements")).json()["items"]
            assert (
                verified["state"] == "local_verified"
                and objective["completion"]["outcome_count"] == 1
            )
            assert [r["exit_code"] for r in receipts] == [1, 0]
            assert len({r["process_id"] for r in receipts}) == 2
            assert verified["evidence"]["run_id"] == run
            assert receipts[0]["assertion_references"] == [] and receipts[1]["assertion_references"]
