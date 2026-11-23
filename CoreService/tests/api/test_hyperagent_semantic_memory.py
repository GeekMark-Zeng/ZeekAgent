"""Only sources approved for both destinations can be recalled by the native vector index."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_experience import LESSON, PRIVATE, REPORT, preference_matching
from tests.api.test_hyperagent_inquiries import send, source_record
from tests.api.test_hyperagent_memories import remember
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import accepted, choose, document, wait_plan, write
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

PREFERENCE = "Reconcile vessel manifests before docking."
QUERY = "Audit freight paperwork prior to arrival."
OTHER = "Label every greenhouse seedling."


def configuration():
    config = document()
    config["providers"]["vectors"] = {
        "enabled": True,
        "definition": {
            "name": "vectors",
            "protocol": "openai_chat",
            "base_url": "https://unused.example.test/chat",
            "model_profiles": [],
            "embedding_profile": {
                "model": "cargo-vectors",
                "dimensions": 2,
                "base_url": "https://vectors.example.test/approved/v1",
            },
        },
    }
    config["settings"]["memory"] = {"embedding_provider_ref": "vectors", "top_k": 1}
    return config


def vector(text):
    return [1.0, 0.0] if text in {QUERY, PREFERENCE} else [0.0, 1.0]


def embedding_response(body, values, project):
    return httpx2.Response(
        200,
        json={
            "object": "list",
            "model": body["model"],
            "data": [
                {"index": i, "object": "embedding", "embedding": project(value)}
                for i, value in enumerate(values)
            ],
            "usage": {"prompt_tokens": len(values) * 3, "total_tokens": len(values) * 3},
        },
    )


@asynccontextmanager
async def service(root, config=None, *, on_embed=None, limits=None):
    if config is not None:
        write(root, config)
    requests, chats = [], []

    async def respond(request):
        body = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            values = body["input"] if isinstance(body["input"], list) else [body["input"]]
            requests.append((str(request.url), values))
            if on_embed:
                await on_embed(values)
            return embedding_response(body, values, vector)
        chats.append(str(body["messages"]))
        result = {
            "summary": "Check the shipment",
            "dependencies": [],
            "proposals": [{"outcome": "Verify the records", "workspace_reference": None}],
        }
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=json_stream(result).encode()
        )

    first_start = not (root / "zeek.db").exists()
    app = create_app(
        AppSettings(data_dir=root, limits=limits or {}),
        model_transport=httpx2.MockTransport(respond),
    )
    async with app.router.lifespan_context(app), open_local(app) as client:
        if first_start:
            await enable_coordination(client)
        yield app, client, requests, chats


async def plan(client, epoch, text, token):
    goal = await accepted(client, epoch, text, token)
    detail = await wait_plan(client, goal, "proposed")
    job = await client.get("/api/v1/jobs/" + detail["planning"]["job_id"])
    return goal, job.json()["result"]


async def test_paraphrase_finds_an_authorized_preference_and_reuses_only_its_private_index(
    tmp_path,
):
    async with service(tmp_path, configuration()) as (app, client, requests, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        _, memory = await remember(client, epoch, PREFERENCE, "prefer")
        await remember(client, epoch, OTHER, "other")
        ordinary = await client.post(
            "/api/v1/memories",
            headers=key("ordinary"),
            json={"scope": "user", "category": "preference", "content": "PRIVATE_PROJECT_840"},
        )
        assert ordinary.status_code == 201
        assert not requests
        goal, result = await plan(client, epoch, QUERY, "paraphrase")
        assert_design_schema("HyperCoordinationJobResult", result)
        assert PREFERENCE in chats[-1] and OTHER not in chats[-1]
        assert sorted(text for _, values in requests for text in values) == sorted(
            (PREFERENCE, OTHER, QUERY)
        )
        assert all(
            url == "https://vectors.example.test/approved/v1/embeddings" for url, _ in requests
        )
        assert result["memory_retrieval"]["usage"]["total_tokens"] == 9
        history = f"{ROOT}/objectives/{goal}/context"
        (receipt,) = (await client.get(history)).json()["items"]
        sources = (await client.get(history + "/" + receipt["id"] + "/sources")).json()["items"]
        (source,) = [s for s in sources if s["kind"] == "memory"]
        assert_design_schema("HyperContextSource", source)
        assert (source["resource_id"], source["retrieval_method"]) == (memory["id"], "semantic")
        projections = await app.state.connections.store.alist_namespaces(
            prefix=("zeek_memory_index",)
        )
        assert len(projections) == 1 and projections[0][2:] == ("coordination", memory["scope_id"])
        saved = await app.state.connections.store.aget(projections[0], memory["id"])
        assert saved and PREFERENCE not in str(saved.value)
        before = len(requests)
        await plan(client, epoch, "Check vessel manifests.", "keyword")
        assert len(requests) == before and PREFERENCE in chats[-1]
        assert await app.state.memories.prune_semantic_projections() == 0
    async with service(tmp_path) as (_, client, requests, chats):
        await plan(client, epoch, QUERY, "reuse")
        assert [values for _, values in requests] == [[QUERY]] and PREFERENCE in chats[-1]
        ordinary_view = await client.post(
            "/api/v1/memory-search",
            json={
                "scope": "user",
                "query": QUERY,
                "mode": "semantic",
            },
        )
        assert ordinary_view.status_code == 200 and memory["id"] not in ordinary_view.text
        removed = await client.post(
            f"{ROOT}/memories/{memory['id']}/forget",
            json={"database_epoch": epoch},
            headers={**key("forget"), "If-Match": '"1"'},
        )
        assert removed.status_code == 200
        await plan(client, epoch, QUERY, "removed")
        assert PREFERENCE not in chats[-1] and OTHER not in chats[-1]


@pytest.mark.parametrize("case", ["older_memory", "replaced_endpoint", "foreign_chat"])
async def test_semantic_selection_cannot_expand_existing_source_permission(tmp_path, case):
    config = configuration()
    if case == "older_memory":
        config["settings"]["memory"]["embedding_provider_ref"] = None
    async with service(tmp_path, config) as (_, client, requests, chats):
        state = (await client.get(ROOT)).json()
        epoch = state["database_epoch"]
        await remember(client, epoch, PREFERENCE, "old")
        if case == "foreign_chat":
            assert (await choose(client, state, "second/test-model", "switch")).status_code == 200
        else:
            config["settings"]["memory"]["embedding_provider_ref"] = "vectors"
            if case == "replaced_endpoint":
                config["providers"]["vectors"]["definition"]["embedding_profile"]["base_url"] = (
                    "https://other.example.test/v1"
                )
            write(tmp_path, config)
        await plan(client, epoch, QUERY, "do-not-expand")
        assert not requests and PREFERENCE not in chats[-1]


async def test_forgetting_a_preference_while_query_embedding_is_in_flight_removes_its_hit(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def gate(values):
        if QUERY in values:
            entered.set()
            await release.wait()

    async with service(tmp_path, configuration(), on_embed=gate) as (_, client, requests, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        _, memory = await remember(client, epoch, PREFERENCE, "remember")
        goal = await accepted(client, epoch, QUERY, "in-flight")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            async with asyncio.timeout(2):
                removed = await client.post(
                    f"{ROOT}/memories/{memory['id']}/forget",
                    json={"database_epoch": epoch},
                    headers={**key("forget"), "If-Match": '"1"'},
                )
                assert removed.status_code == 200, removed.text
        finally:
            release.set()
        await wait_plan(client, goal, "proposed")
        assert len(chats) == 1 and PREFERENCE not in chats[0]


async def test_withdrawal_during_provider_authorization_prevents_outbound_text(
    tmp_path, monkeypatch
):
    entered, release = asyncio.Event(), asyncio.Event()
    async with service(tmp_path, configuration()) as (app, client, requests, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        _, memory = await remember(client, epoch, PREFERENCE, "remember")
        factory = app.state.memories.semantic.factory
        original = factory.authorize

        async def delay(provider):
            await original(provider)
            entered.set()
            await release.wait()

        monkeypatch.setattr(factory, "authorize", delay)
        goal = await accepted(client, epoch, QUERY, "withdraw-before-wire")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            removed = await client.post(
                f"{ROOT}/memories/{memory['id']}/forget",
                json={"database_epoch": epoch},
                headers={**key("forget"), "If-Match": '"1"'},
            )
            assert removed.status_code == 200, removed.text
        finally:
            release.set()
        detail = await wait_plan(client, goal, "proposed")
        receipt = (await client.get("/api/v1/jobs/" + detail["planning"]["job_id"])).json()[
            "result"
        ]
        assert not requests and PREFERENCE not in chats[-1]
        assert receipt["memory_retrieval"]["status"] == "source_changed"


async def test_embedding_outage_preserves_local_matches_and_reports_the_unavailable_route(tmp_path):
    config = configuration()
    config["settings"]["memory"]["top_k"] = 2

    async def fail(_):
        raise httpx2.ConnectError("Embedding test service unavailable.")

    async with service(tmp_path, config, on_embed=fail) as (_, client, requests, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        await remember(client, epoch, PREFERENCE, "found")
        await remember(client, epoch, OTHER, "spare")
        _, result = await plan(client, epoch, "Verify vessel manifests.", "with-outage")
        assert PREFERENCE in chats[-1] and OTHER not in chats[-1]
        assert len(requests) == 1 and result["memory_retrieval"]["status"] == "unavailable"
        assert result["memory_retrieval"]["usage"]["total_tokens"] is None


async def test_correction_written_with_indexing_off_cannot_later_send_its_new_text(tmp_path):
    config = configuration()
    async with service(tmp_path, config) as (_, client, requests, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        _, memory = await remember(client, epoch, OTHER, "original")
        config["settings"]["memory"]["retrieval_enabled"] = False
        write(tmp_path, config)
        revised = await client.post(
            f"{ROOT}/memories/{memory['id']}/revise",
            json={"database_epoch": epoch, "content": PREFERENCE},
            headers={**key("correct"), "If-Match": '"1"'},
        )
        assert revised.status_code == 200, revised.text
        config["settings"]["memory"]["retrieval_enabled"] = True
        write(tmp_path, config)
        await plan(client, epoch, QUERY, "semantic")
        assert not requests and PREFERENCE not in chats[-1]
        await plan(client, epoch, "Review vessel manifests.", "keyword")
        assert not requests and PREFERENCE in chats[-1]


async def test_unresponsive_optional_embedder_leaves_time_to_finish_the_actual_plan(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def stall(_):
        entered.set()
        await release.wait()

    async with service(
        tmp_path, configuration(), on_embed=stall, limits={"tool_timeout_seconds": 6}
    ) as (_, client, _, chats):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        await remember(client, epoch, PREFERENCE, "remember")
        goal = await accepted(client, epoch, QUERY, "slow-provider")
        try:
            await asyncio.wait_for(entered.wait(), 5)
            detail = await wait_plan(client, goal, "proposed")
        finally:
            release.set()
        result = (await client.get("/api/v1/jobs/" + detail["planning"]["job_id"])).json()["result"]
        assert len(chats) == 1 and result["plan"]["summary"] == "Check the shipment"
        assert result["memory_retrieval"]["status"] == "unavailable"


@pytest.mark.parametrize(
    "access",
    ["native", "separate", "workspace_opt_out", "withdraw_during_review", "retarget_during_check"],
)
async def test_confirmed_report_uses_only_its_native_indexing_grant_for_review(
    tmp_path, access, monkeypatch
):
    config = configuration()
    if access != "separate":
        config["settings"]["memory"]["embedding_provider_ref"] = "first"
        config["providers"]["first"]["definition"]["embedding_profile"] = config["providers"][
            "vectors"
        ]["definition"]["embedding_profile"]
    project = tmp_path / "berth"
    objective = f'Inspect "{project}".'
    reviews, embedded = [], []
    reported = False
    entered, release = asyncio.Event(), asyncio.Event()

    def disable_workspace():
        settings_path = project / ".zeek" / "config.yaml"
        settings_path.parent.mkdir(exist_ok=True)
        settings_path.write_text(
            json.dumps({"settings": {"memory": {"retrieval_enabled": False}}}), encoding="utf-8"
        )

    def embed(body):
        values = body["input"]
        embedded.extend(values)
        return embedding_response(
            body,
            values,
            lambda value: [1.0, 0.0] if value == LESSON or QUERY in value else [0.0, 1.0],
        )

    async def reply(body):
        nonlocal reported
        prompt = str(body["messages"])
        if "Infer reusable coordination lessons" in prompt:
            return json_stream({"lessons": [{"content": LESSON, "quote": "signed manifest"}]})
        if "Analyze the workspace reports" in prompt:
            reviews.append(prompt)
            if access == "withdraw_during_review" and LESSON in prompt:
                entered.set()
                await release.wait()
            return json_stream(
                {"summary": "Review the shipment.", "next_steps": [], "source_numbers": [1]}
            )
        if not reported:
            reported = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": REPORT})]
            )
        return chat_stream().replace("Hello", PRIVATE)

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect supplies", "workspace_reference": str(project)}],
        config=config,
        memory=True,
        main_reply=reply,
        embedding_reply=embed,
    ) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, objective, "inspect")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        candidate = await preference_matching(app, client, LESSON)
        assert not embedded
        confirmed = await client.post(
            f"{ROOT}/memories/{candidate['id']}/confirm",
            json={"database_epoch": epoch},
            headers={**key("confirm"), "If-Match": '"1"'},
        )
        assert confirmed.status_code == 200, confirmed.text
        if access == "workspace_opt_out":
            disable_workspace()
        if access == "retarget_during_check":
            index = app.state.memories.semantic
            authorize, read_settings = index.factory.authorize, index._read_workspace_settings
            checking = False

            async def observe_wire(provider):
                nonlocal checking
                await authorize(provider)
                checking = True

            async def retarget(workspace):
                view = await read_settings(workspace)
                if checking:
                    config["settings"]["memory"]["embedding_provider_ref"] = None
                    write(tmp_path, config)
                return view

            monkeypatch.setattr(index.factory, "authorize", observe_wire)
            monkeypatch.setattr(index, "_read_workspace_settings", retarget)
        question = "/review " + QUERY
        request = await send(client, goal, epoch, question, "review")
        if access == "withdraw_during_review":
            try:
                await asyncio.wait_for(entered.wait(), 8)
                disable_workspace()
            finally:
                release.set()
        async with asyncio.timeout(8):
            while True:
                committed = app.state.connections.business.events_committed
                inquiry = (await source_record(client, goal, request))["inquiry"]
                if inquiry["status"] not in ("queued", "running"):
                    break
                await committed.wait()
        assert inquiry["status"] == "answered" and REPORT in reviews[-1]
        assert (LESSON in reviews[-1]) == (access == "native")
        expected = (
            [LESSON, objective + "\n" + question]
            if access in {"native", "withdraw_during_review"}
            else []
        )
        assert embedded == expected
