"""A request to summarize workspace results has its own evidence owner."""

import httpx2

from tests.api.test_hyperagent_conversation_turns import send, settled
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, open_local
from tests.api.test_hyperagent_planning import document, wait_plan, write
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def test_conversation_plan_keeps_local_work_and_moves_only_the_terminal_rollup(tmp_path):
    write(tmp_path, document())
    local = [
        "In workspace North implement a local ledger",
        "In workspace South implement a scheduling board",
    ]
    summary = "Finally summarize the delivery results."
    original = "Please dispatch now: " + ". ".join(local) + ". " + summary
    plan = {
        "summary": "Deliver ledger and scheduling board",
        "proposals": [
            {"outcome": local[0], "workspace_reference": "North"},
            {
                "outcome": "Summarize both workspaces' delivery results.",
                "workspace_reference": None,
            },
            {"outcome": local[1], "workspace_reference": "South"},
        ],
        "dependencies": [
            {"upstream_index": a, "downstream_index": b, "required_result": "Verified result"}
            for a, b in [(0, 2), (0, 1), (2, 1)]
        ],
        "source_assignments": [
            {"input_revision": 1, "quote": s, "owner_index": i, "participant_indices": [i]}
            for i, s in enumerate([local[0], summary.rstrip("."), local[1]])
        ],
    }
    decisions = []

    async def respond(request):
        interpretation = "Interpret the newest message" in request.content.decode()
        decisions.append(interpretation)
        value = (
            {"decision": {"kind": "delegate", "authorization": original, "plan": plan}}
            if interpretation
            else plan
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(value).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        turn = await settled(client, await send(client, epoch, original, "rollup"))
        goal = turn["objective_id"]
        state = await wait_plan(client, goal, "proposed")
        assert state.get("synthesis", {}).get("requirements") == [summary]
        assert state["synthesis"]["status"] == "awaiting_evidence"
        assert [p["workspace_reference"] for p in state["planning"]["plan"]["proposals"]] == [
            "North",
            "South",
        ]
        assert state["planning"]["plan"]["dependencies"] == [
            {"upstream_index": 0, "downstream_index": 1, "required_result": "Verified result"}
        ]
        requirements = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [item["text"].strip(" .") for item in requirements] == local
        assert state["closure"] == "open" and not state.get("completion")
        assert decisions == [True]
