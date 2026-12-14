"""A malformed participant index may be clarified once before any workspace receives work."""

import httpx2
import pytest

from tests.api.test_hyperagent_dispatch import dispatch_service
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, open_local
from tests.api.test_hyperagent_planning import accepted, document, wait_plan, write
from tests.integrations.test_models import event
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@pytest.mark.parametrize(
    "owner,participants,valid",
    [(0, [0], True), (0, [2], False), (1, [1], False)],
    ids=["repaired", "still-invalid", "owner-changed"],
)
async def test_only_unresolved_participant_indexes_are_repaired_before_dispatch(
    tmp_path, owner, participants, valid
):
    original = "Inspect the stock receipt."
    proposals = [
        {"outcome": "Inspect receipt", "workspace_reference": None},
        {"outcome": "Review format", "workspace_reference": None},
    ]
    claims = [
        {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [2]}
    ]
    corrections = []

    async def repair(request):
        corrections.append(request)
        return json_stream(
            {
                "assignments": [
                    {
                        "source_index": 0,
                        "owner_index": owner,
                        "participant_indices": participants,
                    }
                ]
            }
        )

    async with dispatch_service(
        tmp_path, proposals, source_assignments=claims, main_reply=repair
    ) as (_, client, *_):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "stock-owner")
        detail = await wait_plan(client, goal, ("proposed", "blocked"))
        assert len(corrections) == 1
        assert detail["work_item_count"] == 0
        if valid:
            plan = detail["planning"]["plan"]
            assert plan["proposals"] == proposals
            assert plan["source_assignments"] == [
                {
                    **claims[0],
                    "occurrence": None,
                    "participant_indices": [0],
                }
            ]
        else:
            assert detail["planning"]["reason"] == "invalid_source_participants"


@pytest.mark.parametrize("missing_first", [False, True])
async def test_unparseable_patch_keeps_both_provider_usage_receipts_and_publishes_no_work(
    tmp_path, missing_first
):
    original = "Verify the stock."
    write(tmp_path, document())
    calls = []

    async def respond(request):
        calls.append(request.url.host)
        plan = {
            "summary": "Inspect locally",
            "proposals": [{"outcome": "Inspect stock", "workspace_reference": None}],
            "dependencies": [],
            "source_assignments": [
                {
                    "input_revision": 1,
                    "quote": original,
                    "owner_index": 0,
                    "participant_indices": [1],
                }
            ],
        }
        usage = event(
            {
                "id": "intent-response",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "test-model",
                "choices": [],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            }
        )
        if missing_first and len(calls) == 1:
            usage = ""
        stream = json_stream(plan if len(calls) == 1 else {"unusable": True})
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=stream.replace("data: [DONE]", usage + "data: [DONE]"),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "bad-index-patch")
        result = await wait_plan(client, goal, ("blocked",))
        assert result["planning"]["reason"] == "invalid_source_participants"
        assert result["work_item_count"] == 0 and calls == ["first.example.test"] * 2
        job = (await client.get(f"/api/v1/jobs/{result['planning']['job_id']}")).json()
        if missing_first:
            assert job["result"]["usage"]["total_tokens"] is None
        else:
            assert job["result"]["usage"]["total_tokens"] == 20


async def test_reused_conversation_plan_counts_the_index_patch_as_its_only_planning_call(tmp_path):
    from tests.api.test_hyperagent_conversation_turns import send, settled

    write(tmp_path, document())
    instruction = "Assign a stock check and a separate pricing check."
    proposals = [
        {"outcome": "Inspect stock", "workspace_reference": None},
        {"outcome": "Inspect pricing", "workspace_reference": None},
    ]
    plan = {
        "summary": "Inspect stock and pricing",
        "proposals": proposals,
        "dependencies": [],
        "source_assignments": [
            {
                "input_revision": 1,
                "quote": instruction,
                "owner_index": 0,
                "participant_indices": [0, 2],
            },
        ],
    }
    requests = []

    async def respond(request):
        requests.append(request.content)
        if len(requests) == 1:
            result = {"decision": {"kind": "delegate", "authorization": instruction, "plan": plan}}
        else:
            result = {
                "assignments": [
                    {"source_index": 0, "owner_index": 0, "participant_indices": [0, 1]}
                ]
            }
        tokens = 33 if len(requests) == 1 else 7
        usage = event(
            {
                "id": "intent-response",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "test-model",
                "choices": [],
                "usage": {
                    "prompt_tokens": tokens,
                    "completion_tokens": 3,
                    "total_tokens": tokens + 3,
                },
            }
        )
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=json_stream(result).replace("data: [DONE]", usage + "data: [DONE]"),
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        turn = await settled(client, await send(client, epoch, instruction, "reused-plan"))
        assert turn["status"] == "delegated", turn
        detail = await wait_plan(client, turn["objective_id"], ("proposed", "blocked"))
        assert len(requests) == 2 and b"ParticipantIndexPatch" in requests[1]
        assert detail["planning"]["plan"]["proposals"] == proposals
        job = (await client.get(f"/api/v1/jobs/{detail['planning']['job_id']}")).json()
        assert job["result"]["usage"]["total_tokens"] == 10
