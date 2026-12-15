"""Plan from complete, authorized originals across the model's physical input boundary."""

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy

import httpx2
import pytest

from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import accepted, wait_plan, write
from tests.api.test_session_starts import wait_job
from tests.integrations.test_models import event
from tests.runtime.hyperagent_inventory_replay import inventory_configuration
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.service.bootstrap import create_app

PRODUCER = "The ledger team must preserve every identifier."
OLD = "Publish one winter receipt."
CHANGE = "Replace the winter receipt with a delivery receipt."
HANDOFF = "The delivery team must use the preserved ledger identifiers."
ARCHIVE = "Archived annotation 100: winter."
LOOKUP = "The delivery receipt must include winter annotation 100."


def history(tag, *clauses):
    notes = "\n".join(f"Archived annotation {index:03d}: {tag}." for index in range(272))
    return "\n".join([clauses[0], notes, *clauses[1:]])


@asynccontextmanager
async def window_service(
    root,
    *,
    defect=None,
    hold=False,
    read_all=False,
    second_copy=False,
    failover=False,
    quotes_only=False,
):
    config = inventory_configuration()
    config["providers"]["first"]["definition"]["model_profiles"][0].update(
        context_window_kind="shared", context_window_tokens=132_096
    )
    if failover:
        second = deepcopy(config["providers"]["first"])
        second["definition"].update(name="second", base_url="https://second.example.test/v1")
        config["providers"]["second"] = second
        config["providers"]["first"]["definition"]["fallback_model_refs"] = ["second/test-model"]
    write(root, config)
    calls, started, release = [], asyncio.Event(), asyncio.Event()

    async def respond(request):
        payload = json.loads(request.content)
        prompt = next(m["content"] for m in payload["messages"] if m["role"] == "user")
        calls.append((request.url.host, payload["max_completion_tokens"], prompt))
        if (
            failover
            and request.url.host == "first.example.test"
            and "Earlier user text may be supplied as exact excerpts" in prompt
            and CHANGE in prompt
        ):
            return httpx2.Response(503)
        if "Source pages:\n" in prompt:
            reading = json.loads(prompt.split("Source pages:\n")[1])
            pages = reading["pages"]
            started.set()
            if hold:
                await release.wait()
            selections = []
            for page in pages:
                quotes = [q for q in (PRODUCER, OLD, CHANGE, HANDOFF, LOOKUP) if q in page["text"]]
                if LOOKUP in json.dumps(reading["latest"]) and ARCHIVE in page["text"]:
                    quotes.append(ARCHIVE)
                if (
                    second_copy
                    and PRODUCER in quotes
                    and f"Confirmed: {PRODUCER}" not in page["text"]
                ):
                    quotes.remove(PRODUCER)
                if read_all:
                    quotes = [page["text"]]
                if defect == "invented":
                    quotes.append("A promise absent from the original.")
                selections.append(
                    {
                        "input_revision": page["input_revision"],
                        "start": page["start"],
                        "quotes": [
                            {"quote": q, "refers_to_earlier_text": q == LOOKUP} for q in quotes
                        ],
                    }
                )
            if quotes_only:
                selections = [{"quotes": row["quotes"]} for row in selections]
            if defect == "missing_page":
                selections.pop()
            if defect == "wrong_offset":
                selections[0]["start"] += 1
            result = {"selections": selections}
        else:
            messages = json.loads(prompt.split("User messages:\n")[1])
            if len(messages) == 1 and "input_revision" not in messages[0]:
                visible = {1: json.dumps(messages[0])}
            else:
                visible = {m["input_revision"]: json.dumps(m) for m in messages}
            required = [(1, PRODUCER, 0), (1, OLD, 1)]
            if any(CHANGE in value for value in visible.values()):
                rev = next(rev for rev, value in visible.items() if CHANGE in value)
                required = [(1, PRODUCER, 0), (rev, CHANGE, 1), (rev, HANDOFF, 1)]
                if defect == "unseen":
                    required[0] = (1, ARCHIVE, 0)
                if LOOKUP in visible[rev]:
                    required.extend([(rev, LOOKUP, 1), (1, ARCHIVE, 1)])
            claims = [
                {"input_revision": rev, "quote": q, "owner_index": i, "participant_indices": [i]}
                for rev, q, i in required
                if q in visible[rev] or defect == "unseen"
            ]
            if quotes_only:
                for claim in claims:
                    claim.pop("input_revision")
            if second_copy:
                for claim in claims:
                    if claim["quote"] == PRODUCER:
                        claim["occurrence"] = 2
            result = {
                "summary": "Plan the two deliveries.",
                "proposals": [
                    {"outcome": q, "workspace_reference": None} for q in (PRODUCER, required[1][1])
                ],
                "source_assignments": claims,
                "dependencies": (
                    [{"upstream_index": 0, "downstream_index": 1, "required_result": PRODUCER}]
                    if any(c["quote"] == HANDOFF for c in claims)
                    else []
                ),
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
        stream = json_stream(result).replace("data: [DONE]", usage + "data: [DONE]")
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, content=stream)

    app = create_app(AppSettings(data_dir=root), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app), open_local(app) as client:
        try:
            await enable_coordination(client)
            yield client, calls, started, release
        finally:
            release.set()


async def append_correction(client):
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    originals = [history("winter", PRODUCER, OLD), history("autumn", CHANGE, HANDOFF)]
    identity = await accepted(client, epoch, originals[0], "original")
    assert (await wait_plan(client, identity, ("proposed", "blocked")))["planning"]["status"] == (
        "proposed"
    )
    path = f"{ROOT}/objectives/{identity}"
    change = await client.post(
        path + "/inputs", json={"database_epoch": epoch, "text": originals[1]}, headers=key("edit")
    )
    assert change.status_code == 202, change.text
    return identity, path, epoch, originals


@pytest.mark.parametrize("quotes_only", [False, True])
async def test_long_history_preserves_latest_correction_and_original_dependency(
    tmp_path, quotes_only
):
    async with window_service(tmp_path, quotes_only=quotes_only) as (client, calls, _, _):
        identity, path, epoch, originals = await append_correction(client)
        detail = await wait_plan(client, identity, ("proposed", "blocked"))
        assert detail["planning"]["status"] == "proposed", detail["planning"]
        plan = detail["planning"]["plan"]
        assert [(r["input_revision"], r["quote"]) for r in plan["source_assignments"]] == [
            (1, PRODUCER),
            (2, CHANGE),
            (2, HANDOFF),
        ]
        assert [p["outcome"] for p in plan["proposals"]] == [PRODUCER, CHANGE]
        assert plan["dependencies"] == [
            {"upstream_index": 0, "downstream_index": 1, "required_result": PRODUCER}
        ]
        assert detail["work_item_count"] == 0
        checklist = (await client.get(path + "/requirements")).json()
        assert [(r["input_revision"], r["text"]) for r in checklist["items"]] == [
            (1, PRODUCER),
            (1, OLD),
            (2, CHANGE),
            (2, HANDOFF),
        ]
        assert not checklist.get("next_cursor")
        replaced = checklist["items"][1]
        assert replaced["state"] == "replaced"
        assert replaced["replacement_input_id"] == checklist["items"][2]["source_input_id"]
        inputs = (await client.get(path + "/inputs")).json()["items"]
        assert sorted(
            (r["input_revision"], r["text"]) for r in inputs if r["issuer_kind"] == "user"
        ) == list(enumerate(originals, 1))
        assert {(host, cap) for host, cap, _ in calls} == {("first.example.test", 128_000)}
        job = (await client.get(f"/api/v1/jobs/{detail['planning']['job_id']}")).json()["result"]
        decision_calls = len(calls) - 1
        assert job["usage"]["input_tokens"] == 7 * decision_calls
        assert job["usage"]["output_tokens"] == 3 * decision_calls
        assert job["usage"]["total_tokens"] == 10 * decision_calls
        window = job["history_window"]
        assert window["database_epoch"] == epoch and window["latest_sent_in_full"]
        assert window["context_epoch"] == detail["context_epoch"]
        assert [r["projection_digest"] for r in window["sources"]] == list(
            map(content_digest, originals)
        )
        by_revision = {r["input_revision"]: r["id"] for r in inputs if r["issuer_kind"] == "user"}
        assert all(by_revision[r["input_revision"]] == r["input_id"] for r in window["sources"])
        reads = [
            page
            for _, _, prompt in calls
            if "Source pages:\n" in prompt
            for page in json.loads(prompt.split("Source pages:\n")[1])["pages"]
        ]
        for revision, original in enumerate(originals, 1):
            pages = sorted(
                (p["start"], p["text"]) for p in reads if p["input_revision"] == revision
            )
            cursor = 0
            for start, text in pages:
                assert start == cursor
                cursor += len(text)
            assert "".join(text for _, text in pages) == original
            record = window["sources"][revision - 1]
            assert record["read_ranges"] == [{"start": s, "end": s + len(t)} for s, t in pages]
            assert [original[r["start"] : r["end"]] for r in record["selected_ranges"]] == [
                (PRODUCER, CHANGE)[revision - 1],
                (OLD, HANDOFF)[revision - 1],
            ]
        assert ARCHIVE not in json.dumps(window)


async def test_a_single_oversized_original_preserves_the_confirmed_occurrence(tmp_path):
    async with window_service(tmp_path, second_copy=True) as (client, calls, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        original = (
            history("winter", PRODUCER, OLD)
            + "\n"
            + history(
                "autumn", "Review the second release.", f"Confirmed: {PRODUCER}", CHANGE, HANDOFF
            )
        )
        identity = await accepted(client, epoch, original, "single-long")
        detail = await wait_plan(client, identity, ("proposed", "blocked"))
        assert detail["planning"]["status"] == "proposed", detail["planning"]
        plan = detail["planning"]["plan"]
        citation = next(c for c in plan["source_assignments"] if c["quote"] == PRODUCER)
        assert citation["occurrence"] == 2
        job = (await client.get(f"/api/v1/jobs/{detail['planning']['job_id']}")).json()["result"]
        (record,) = job["history_window"]["sources"]
        start = original.index(PRODUCER, original.index(PRODUCER) + 1)
        assert {"start": start, "end": start + len(PRODUCER)} in record["selected_ranges"]
        assert len(record["read_ranges"]) > 1 and not job["history_window"]["latest_sent_in_full"]
        final = json.loads(calls[-1][2].split("User messages:\n")[1])
        assert {"quote": PRODUCER, "occurrence": 2} in final[0]["excerpts"]


async def test_irreducible_evidence_blocks_without_publishing_a_partial_plan(tmp_path):
    async with window_service(tmp_path, read_all=True) as (client, calls, _, _):
        identity, _, _, _ = await append_correction(client)
        detail = await wait_plan(client, identity, ("proposed", "blocked"))
        assert detail["planning"]["reason"] == "coordination_history_window_full"
        assert detail["planning"]["plan"] is None and detail["work_item_count"] == 0
        assert all(cap == 128_000 for _, cap, _ in calls)


async def test_later_pages_of_a_long_message_can_refer_back_to_a_specific_earlier_detail(tmp_path):
    async with window_service(tmp_path) as (client, _, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        original = "\n".join(
            [
                history("winter", PRODUCER, OLD),
                history("spring", "Review the delivery requirements.", LOOKUP),
                history("autumn", CHANGE, HANDOFF),
            ]
        )
        identity = await accepted(client, epoch, original, "cross-page-lookup")
        detail = await wait_plan(client, identity, ("proposed", "blocked"))
        assert detail["planning"]["status"] == "proposed", detail["planning"]
        citations = detail["planning"]["plan"]["source_assignments"]
        assert [
            (c["input_revision"], c["owner_index"]) for c in citations if c["quote"] == ARCHIVE
        ] == [(1, 1)]
        rows = (await client.get(f"{ROOT}/objectives/{identity}/requirements")).json()["items"]
        assert [r["text"] for r in rows if "annotation 100:" in r["text"]] == [ARCHIVE]


async def test_history_reads_keep_final_report_notes_out_of_planning_requests(tmp_path):
    marker = "PORT_FINAL_827"
    async with window_service(tmp_path) as (client, calls, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        original = (
            history("winter", PRODUCER, OLD)
            + f'\nIn the final summary, include the note "{marker}".'
        )
        identity = await accepted(client, epoch, original, "private-note")
        await wait_plan(client, identity, "proposed")
        path = f"{ROOT}/objectives/{identity}"
        response = await client.post(
            path + "/inputs",
            headers=key("correct"),
            json={"database_epoch": epoch, "text": history("autumn", CHANGE, HANDOFF)},
        )
        assert response.status_code == 202, response.text
        current = await wait_plan(client, identity, ("proposed", "blocked"))
        assert current["planning"]["status"] == "proposed"
        assert any("Source pages:\n" in prompt for _, _, prompt in calls)
        assert all(marker not in prompt for _, _, prompt in calls)
        inputs = (await client.get(path + "/inputs")).json()["items"]
        assert any(r["text"] == original for r in inputs)


@pytest.mark.parametrize("defect", ["invented", "unseen", "missing_page", "wrong_offset"])
async def test_segmented_plan_rejects_invented_and_unseen_citations(tmp_path, defect):
    async with window_service(tmp_path, defect=defect) as (client, _, _, _):
        identity, _, _, _ = await append_correction(client)
        detail = await wait_plan(client, identity, ("proposed", "blocked"))
        assert detail["planning"]["reason"] == "invalid_planning_excerpt"
        assert detail["planning"]["plan"] is None and detail["work_item_count"] == 0


async def test_stop_during_segmented_read_prevents_further_requests_or_publication(tmp_path):
    async with window_service(tmp_path, hold=True) as (client, calls, started, release):
        _, path, epoch, _ = await append_correction(client)
        await asyncio.wait_for(started.wait(), 8)
        detail = await client.get(path)
        job_id = detail.json()["planning"]["job_id"]
        count = len(calls)
        stop = await client.post(
            path + "/stop",
            headers={**key("stop"), "If-Match": detail.headers["etag"]},
            json={"database_epoch": epoch},
        )
        assert stop.status_code == 202
        release.set()
        await wait_job(client, job_id, states=("succeeded", "cancelled"))
        current = (await client.get(path)).json()
        assert current["intent"] == "stopped" and current["planning"]["plan"] is None
        assert current["work_item_count"] == 0 and len(calls) == count
