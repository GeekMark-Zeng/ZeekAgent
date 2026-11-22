"""Only a work item still capable of receiving the named file may hold up its delivery."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_targets import edit, placements
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.parametrize("known", ["producer", "recipient", "neither"])
async def test_an_unrelated_unresolved_edge_cannot_hold_a_designated_file(tmp_path, known):
    names = ["Ledger", "Dashboard", "Inventory", "Shipping"]
    paths = [tmp_path / n / "project" for n in names]
    outcomes = [
        "Publish the format",
        "Inspect the format",
        "Prepare the inventory",
        "Ship the order",
    ]
    references = [
        str(path)
        if i < 2 or (i == 2 and known == "producer") or (i == 3 and known == "recipient")
        else names[i]
        for i, path in enumerate(paths)
    ]
    proposals = [
        {"outcome": outcome, "workspace_reference": reference}
        for outcome, reference in zip(outcomes, references, strict=True)
    ]
    publisher_calls = 0
    delivered = asyncio.Event()

    async def reply(body):
        nonlocal publisher_calls
        messages = body["messages"]
        prompt = str(messages)
        if outcomes[0] in prompt:
            publisher_calls += 1
            if publisher_calls == 1:
                return tool_stream([("write_file", {"path": "schema.txt", "content": "ledger-v1"})])
            if publisher_calls == 2:
                return tool_stream([("read_file", {"path": "schema.txt"})])
            if publisher_calls == 3:
                return tool_stream([("submit_verification", submission(paths=["schema.txt"]))])
        elif outcomes[1] in prompt:
            replies = [m["content"] for m in messages if m["role"] == "tool"]
            if not replies:
                return tool_stream([("list_handoffs", {})])
            data = json.loads(replies[-1])
            if "items" in data:
                (grant,) = data["items"]
                return tool_stream([("read_handoff", {"handoff_id": grant["id"]})])
            assert data["text"] == "ledger-v1"
            delivered.set()
        return chat_stream()

    edges = [link(0, 1, "Format"), link(2, 3, "Format")]
    async with dispatch_service(tmp_path, proposals, dependencies=edges, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        spaces = [await register(client, p, n) for p, n in zip(paths, names, strict=True)]
        epoch = await allow_dispatch(client)
        response = await client.post(
            ROOT + "/objectives",
            headers=key("same-purpose"),
            json={
                "database_epoch": epoch,
                "text": "Coordinate " + ", ".join(references) + ".",
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[0]["id"],
                        "recipient_workspace_id": spaces[1]["id"],
                        "path": "schema.txt",
                        "required_result": "Format",
                    }
                ],
            },
        )
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        async with asyncio.timeout(35):
            while True:
                changed = app.state.connections.business.events_committed
                rows = {r["outcome"]: r for r in (await tasks(client, goal))["items"]}
                if rows.get(outcomes[0], {}).get("activity") == "execution_finished":
                    break
                await changed.wait()
        source = (await client.get(f"{ROOT}/tasks/{rows[outcomes[0]]['id']}")).json()
        prerequisites = f"{ROOT}/tasks/{rows[outcomes[1]]['id']}/dependencies"
        if known == "neither":
            (edge,) = (await client.get(prerequisites)).json()["items"]
            assert edge["state"] == "awaiting_delivery" and not edge.get("handoff")
            choices = {r["outcome"]: r for r in (await placements(client, goal))["items"]}
            choice = choices[outcomes[2]]
            assert [w["id"] for w in choice["candidates"]] == [spaces[2]["id"]]
            answered = await client.post(
                f"{ROOT}/objectives/{goal}/target-resolutions/{choice['id']}/answer",
                headers=edit("confirm-supplier", choice),
                json={"database_epoch": epoch, "text": "1"},
            )
            assert answered.status_code == 200, answered.text
            assert (await placements(client, goal))["items"][3]["work_item_id"] is None
        (edge,) = (await client.get(prerequisites)).json()["items"]
        assert edge["state"] in {"available", "read"} and edge["handoff"]["path"] == "schema.txt"
        await asyncio.wait_for(delivered.wait(), 12)
        assert (await client.get(f"{ROOT}/tasks/{source['id']}")).json()["run_id"] == source[
            "run_id"
        ]
