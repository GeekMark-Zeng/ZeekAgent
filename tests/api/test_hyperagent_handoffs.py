"""Exercise a directed immutable file delivery through real workspace Runs and tool calls."""

import asyncio
import hashlib
import json

import pytest
from sqlalchemy import delete, func, select

from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_resource_lifecycle import remove
from tests.api.test_session_starts import wait_job
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
    read_artifact,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.handoff_reads import HandoffReader
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.run_access import read_run_model_routes
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import handoffs
from zeekagent.adapters.storage.internal.persistence.tables import idempotency
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.hyper_handoffs import ReadHandoffInput


@pytest.mark.parametrize(
    "scenario", ["delivered", "incomplete", "withdrawn", "retired", "reported", "independent"]
)
async def test_only_the_authorized_file_reaches_the_dependent_workspace(
    tmp_path, monkeypatch, scenario
):
    producer, recipient = tmp_path / "left" / "api", tmp_path / "right" / "app"
    source_text = "delivery-version-one"
    private_text = "private-source-file"
    incoming = []
    reading, release = asyncio.Event(), asyncio.Event()
    received, finish = asyncio.Event(), asyncio.Event()
    actual_content = ArtifactService.content

    async def held_content(service, identifier):
        artifact, data = await actual_content(service, identifier)
        if scenario == "withdrawn" and len(incoming) == 2 and data == source_text.encode():
            reading.set()
            await release.wait()
        return artifact, data

    monkeypatch.setattr(ArtifactService, "content", held_content)
    writes = 0
    proposals = [
        {"workspace_reference": str(producer), "outcome": "Publish the ledger format"},
        {"workspace_reference": str(recipient), "outcome": "Consume the published format"},
    ]

    async def reply(body):
        nonlocal writes
        if scenario == "independent" and any(
            token in str(body["messages"]) for token in ("PRIVATE_SEED_61", "NEW_MOORING_72")
        ):
            return chat_stream()
        if "Analyze the workspace reports" in str(body["messages"]):
            data = json.loads("{" + body["messages"][-1]["content"].split("\n{", 1)[1])
            return json_stream(
                {
                    "summary": "Check the ledger format.",
                    "next_steps": [],
                    "source_numbers": data["required_sources"],
                }
            )
        if "Consume the published format" not in json.dumps(body["messages"]):
            writes += 1
            if writes == 1:
                assert "User-designated outputs from this workspace" in json.dumps(body["messages"])
                assert "read_handoff" not in {
                    tool["function"]["name"] for tool in body.get("tools", [])
                }
                return tool_stream(
                    [
                        ("write_file", {"path": "schema.txt", "content": source_text}),
                        ("write_file", {"path": "internal.txt", "content": private_text}),
                    ]
                )
            if writes == 2:
                return tool_stream(
                    [("read_file", {"path": "schema.txt"}), ("read_file", {"path": "internal.txt"})]
                )
            if writes == 3 and scenario != "incomplete":
                evidence = submission(paths=["schema.txt", "internal.txt"])
                if claims:
                    evidence["report"]["acceptance_items"][0].update(
                        requirement=claims[0]["quote"], evidence_kind="inspection"
                    )
                return tool_stream([("submit_verification", evidence)])
            return chat_stream()
        incoming.append(body)
        if len(incoming) == 1:
            assert {"list_handoffs", "read_handoff"} <= {
                tool["function"]["name"] for tool in body.get("tools", [])
            }
            return tool_stream([("list_handoffs", {})])
        if len(incoming) == 2:
            data = json.loads(
                next(m["content"] for m in reversed(body["messages"]) if m["role"] == "tool")
            )
            assert [item["path"] for item in data["items"]] == ["schema.txt"]
            return tool_stream([("read_handoff", {"handoff_id": data["items"][0]["id"]})])
        if scenario == "independent":
            if len(incoming) == 3:
                handoff = json.loads(
                    next(m["content"] for m in reversed(body["messages"]) if m["role"] == "tool")
                )
                assert handoff["text"] == source_text and handoff["receipt_id"]
                return tool_stream([("read_file", {"path": "expected-digest.txt"})])
            if len(incoming) == 4:
                receipts = [
                    json.loads(m["content"]) for m in body["messages"] if m["role"] == "tool"
                ]
                assert receipts[-1]["text"] == receipts[-2]["digest"]
                evidence = submission(paths=["expected-digest.txt"])
                evidence["report"]["acceptance_items"][0].update(
                    requirement=claims[1]["quote"],
                    evidence_kind="inspection",
                    evidence="The file read through the grant matches the expected format digest.",
                )
                return tool_stream([("submit_verification", evidence)])
        if scenario == "delivered" and len(incoming) == 3:
            received.set()
            await finish.wait()
            return chat_stream().replace('"Hello"', json.dumps(source_text))
        if scenario == "reported" and len(incoming) == 3:
            assert source_text in str(body["messages"][-1])
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {
                            "kind": "needs_decision",
                            "summary": "Check the received format " + source_text,
                        },
                    )
                ]
            )
        return chat_stream()

    root = tmp_path / "service"
    root.mkdir()
    dependencies = [link(0, 1, "Ledger format")]
    claims = []
    async with dispatch_service(
        root,
        proposals,
        dependencies=dependencies,
        source_assignments=claims if scenario == "independent" else None,
        main_reply=reply,
        memory=scenario in {"delivered", "reported"},
    ) as (app, client, _, _, model_requests):
        first = await register(client, producer, "API")
        second = await register(client, recipient, "App")
        proposals[0]["workspace_reference"] = first["id"]
        proposals[1]["workspace_reference"] = second["id"]
        original = "Prepare the ledger format and use it in the receiving workspace."
        if scenario == "independent":
            expected_digest = "sha256:" + hashlib.sha256(source_text.encode()).hexdigest()
            (recipient / "expected-digest.txt").write_text(expected_digest, encoding="utf-8")
            private = await ordinary(client, second, "PRIVATE_SEED_61")
            session = private["session_id"]
            proposals[1]["workspace_reference"] = session
            lines = [
                f"For {first['id']}: publish the ledger format.",
                f"Start a new task in session {session}: consume the published format.",
            ]
            claims.extend(
                dict(input_revision=1, quote=line, owner_index=i, participant_indices=[i])
                for i, line in enumerate(lines)
            )
            original = "\n".join(lines)
        epoch = await allow_dispatch(client)
        response = await client.post(
            ROOT + "/objectives",
            headers=key("handoff"),
            json={
                "database_epoch": epoch,
                "text": original,
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": first["id"],
                        "recipient_workspace_id": second["id"],
                        "path": "schema.txt",
                        "required_result": "Ledger format",
                    }
                ],
            },
        )
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        async with asyncio.timeout(12):
            while True:
                changed = app.state.connections.business.events_committed
                rows = (await tasks(client, goal))["items"]
                target = next((r for r in rows if r["workspace_id"] == second["id"]), None)
                if scenario == "incomplete":
                    source = next((r for r in rows if r["workspace_id"] == first["id"]), None)
                    if source and source["activity"] == "execution_finished":
                        assert target["state"] == "waiting_dependency" and not incoming
                        async with app.state.connections.engine.connect() as conn:
                            assert (
                                await conn.scalar(select(func.count()).select_from(handoffs)) == 0
                            )
                        return
                elif target and target["state"] == "dispatched":
                    break
                await changed.wait()
        detail = (await client.get(f"{ROOT}/tasks/{target['id']}")).json()
        if scenario == "delivered":
            try:
                await asyncio.wait_for(received.wait(), 8)
                run = await app.state.runs.get(detail["run_id"])
                async with app.state.connections.engine.connect() as conn:
                    invocation = await conn.scalar(
                        select(invocations.c.id).where(
                            invocations.c.run_id == run.id, invocations.c.parent_id.is_(None)
                        )
                    )
                    grant, artifact = (
                        await conn.execute(
                            select(handoffs.c.id, handoffs.c.artifact_ref).where(
                                handoffs.c.recipient_item_id == target["id"]
                            )
                        )
                    ).one()
                with pytest.raises(ServiceError, match="another scope"):
                    await read_artifact(
                        app.state.artifacts,
                        run.session_id,
                        {"artifact_id": artifact},
                        invocation_id=invocation,
                    )
                stale = HandoffReader(
                    app.state.artifacts,
                    run.model_copy(update={"generation": run.generation + 1}),
                    invocation,
                )
                with pytest.raises(ServiceError, match="no such current file handoff"):
                    await stale.read(ReadHandoffInput(handoff_id=grant))
                reader = HandoffReader(app.state.artifacts, run, invocation)
                async with occupied_writer(app), asyncio.timeout(2):
                    page = await reader.read(ReadHandoffInput(handoff_id=grant, offset=2, length=4))
                assert page["text"] == source_text[2:6] and page["next_offset"] == 6
                upstream = next(row for row in rows if row["workspace_id"] == first["id"])
                origin = (await client.get(f"{ROOT}/tasks/{upstream['id']}")).json()
                run_url = "/api/v1/runs/" + origin["run_id"]
                original = (await client.get(run_url)).json()
                retry = await client.post(
                    f"/api/v1/turns/{original['turn_id']}/runs",
                    json={"retry_of_run_id": original["id"]},
                    headers=key("repeat-producer"),
                )
                assert retry.status_code == 202, retry.text
                assert (await client.get(f"{ROOT}/tasks/{upstream['id']}")).json()[
                    "run_id"
                ] != original["id"]
                source_url = f"{ROOT}/tasks/{target['id']}/handoffs/{grant}/source"
                source = await client.get(source_url, params={"objective_id": goal})
                assert source.status_code == 200, source.text
                assert source.headers["Cache-Control"] == "no-store"
                assert source.json() == {
                    "workspace_id": first["id"],
                    "session_id": origin["session_id"],
                    "run_id": original["id"],
                    "generation": original["generation"],
                    "message_id": origin["execution"]["delivery"]["message_id"],
                    "path": "schema.txt",
                    "digest": page["digest"],
                    "revalidated": False,
                }
                for wrong_url, objective in [
                    (source_url.replace(target["id"], upstream["id"]), goal),
                    (source_url, "unrelated-objective"),
                ]:
                    assert (
                        await client.get(wrong_url, params={"objective_id": objective})
                    ).status_code == 404
                preview = await client.get(
                    run_url + "/change-diff",
                    params={
                        "path": "schema.txt",
                        "delivery_message_id": source.json()["message_id"],
                        "view": "after",
                    },
                )
                assert [row["content"] for row in preview.json()["page"]["rows"]] == [source_text]
            finally:
                finish.set()
        if scenario == "withdrawn":
            try:
                await asyncio.wait_for(reading.wait(), 8)
                history = await client.get(f"{ROOT}/objectives/{goal}/inputs")
                (rule,) = history.json()["items"][0]["file_handoffs"]
                path = f"{ROOT}/objectives/{goal}/file-handoffs/{rule['id']}/withdraw"
                args = {
                    "json": {"database_epoch": epoch},
                    "headers": {**key("withdraw"), "If-Match": '"1"'},
                }
                response = await asyncio.wait_for(client.post(path, **args), 2)
                assert response.status_code == 200 and response.json()["status"] == "revoked"
                assert (await client.post(path, **args)).json() == response.json()
                listed = json.loads(
                    next(
                        m["content"]
                        for m in reversed(incoming[1]["messages"])
                        if m["role"] == "tool"
                    )
                )
                source_url = (
                    f"{ROOT}/tasks/{target['id']}/handoffs/{listed['items'][0]['id']}/source"
                )
                assert (
                    await client.get(source_url, params={"objective_id": goal})
                ).status_code == 404
            finally:
                release.set()
        await wait_status(client, detail["run_id"], "succeeded")
        if scenario == "reported":
            async with asyncio.timeout(8):
                while True:
                    changed = app.state.connections.business.events_committed
                    items = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"]
                    results = [
                        j["result"]
                        for j in items
                        if j["kind"] == "hyper_experience" and j["status"] == "succeeded"
                    ]
                    if results:
                        break
                    await changed.wait()
            assert len(results) == 1 and results[0]["reason"] == "experience_source_changed"
            assert not results[0]["proposed"] and len(incoming) == 4
            assert not any(
                "Infer reusable coordination lessons" in prompt for prompt in model_requests
            )
            assert not (await client.get(ROOT + "/memories")).json()["items"]
            return
        assert len(incoming) == (5 if scenario == "independent" else 3)
        if scenario == "withdrawn":
            assert source_text not in json.dumps(incoming)
            async with app.state.connections.engine.connect() as conn:
                assert await conn.scalar(select(func.count()).select_from(consumptions)) == 0
            return
        returned = json.loads(
            next(m["content"] for m in reversed(incoming[2]["messages"]) if m["role"] == "tool")
        )
        assert returned["text"] == source_text and returned["receipt_id"]
        if scenario == "independent":
            assert detail["session_id"] == private["session_id"]
            old_run = (await client.get(f"/api/v1/runs/{detail['run_id']}")).json()
            assert old_run["execution_limit"]["development_history_only"]
            assert returned["digest"] == expected_digest
            verified = next(phase for phase in old_run["phases"] if phase["phase"] == "verify")
            assert verified["details"]["reports"]["acceptance"]["report"]["status"] == "passed"
            history = await client.get(f"{ROOT}/objectives/{goal}/inputs")
            (rule,) = history.json()["items"][0]["file_handoffs"]
            revoked = await client.post(
                f"{ROOT}/objectives/{goal}/file-handoffs/{rule['id']}/withdraw",
                json={"database_epoch": epoch},
                headers={**key("after-read"), "If-Match": '"1"'},
            )
            assert revoked.status_code == 200, revoked.text
            async with app.state.connections.engine.connect() as conn:
                assert not await read_run_model_routes(conn, session, old_run["id"])
            dependencies.clear()
            claims.clear()
            proposals[:] = [{"outcome": "Inspect NEW_MOORING_72", "workspace_reference": None}]
            start = len(model_requests)
            fresh = await accepted(
                client,
                epoch,
                f"Start a new task in session {session}: inspect NEW_MOORING_72.",
                "fresh",
            )
            (next_item,) = await dispatched(client, fresh, 1)
            await wait_status(client, next_item["run_id"], "succeeded")
            assert (
                next_item["session_id"] == session
                and next_item["development_id"] != detail["development_id"]
            )
            actual = [p for p in model_requests[start:] if "Propose the outcomes" not in p]
            assert actual and any("NEW_MOORING_72" in p for p in actual)
            assert all(source_text not in p and "PRIVATE_SEED_61" not in p for p in actual)
            async with app.state.connections.engine.connect() as conn:
                assert not await read_run_model_routes(conn, session, old_run["id"])
            return
        if scenario == "retired":
            upstream = next(row for row in rows if row["workspace_id"] == first["id"])
            producer_task = (await client.get(f"{ROOT}/tasks/{upstream['id']}")).json()
            async with app.state.connections.engine.connect() as conn:
                artifact = await conn.scalar(
                    select(handoffs.c.artifact_ref).where(
                        handoffs.c.recipient_item_id == target["id"]
                    )
                )
            assert (await client.get(f"/api/v1/artifacts/{artifact}")).status_code == 200
            deletion = await remove(client, producer_task["session_id"])
            assert (await wait_job(client, deletion.json()["job_id"]))["status"] == "succeeded"
            assert (await client.get(f"/api/v1/artifacts/{artifact}")).status_code == 404
            with pytest.raises(ServiceError, match="Artifact not found"):
                await app.state.artifacts.get(artifact)
            assert (await client.get(f"{ROOT}/tasks/{target['id']}")).json()["run_id"] == detail[
                "run_id"
            ]
            return
        assert page["receipt_id"] == returned["receipt_id"]
        async with app.state.connections.engine.connect() as conn:
            extraction = await conn.scalar(
                select(jobs.c.payload_json).where(
                    jobs.c.kind == "memory_extraction",
                    jobs.c.payload_json["run_id"].as_string() == detail["run_id"],
                )
            )
            assert extraction and "Prepare the ledger format" in json.dumps(extraction["messages"])
            assert source_text not in json.dumps(extraction["messages"])
        assert private_text not in json.dumps(incoming)
        query = await client.get(
            f"{ROOT}/tasks/{target['id']}/dependencies", params={"objective_id": goal}
        )
        (edge,) = query.json()["items"]
        assert edge["state"] == "read" and edge["handoff"]["path"] == "schema.txt"
        assert edge["handoff"]["digest"] == returned["digest"]
        planning_call = next(
            request for request in model_requests if "Propose the outcomes" in request
        )
        assert (
            first["id"] in planning_call
            and second["id"] in planning_call
            and "schema.txt" in planning_call
        )
        assert not (recipient / "schema.txt").exists()
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"


async def test_file_designation_retries_compare_the_original_scope_after_cache_expiry(tmp_path):
    async with dispatch_service(tmp_path, []) as (app, client, *_):
        left = (await register(client, tmp_path / "one" / "project", "One"))["id"]
        right = (await register(client, tmp_path / "two" / "project", "Two"))["id"]
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        rule = {
            "producer_workspace_id": left,
            "recipient_workspace_id": right,
            "path": "chosen.txt",
        }
        body = {
            "database_epoch": epoch,
            "text": "Deliver the chosen file.",
            "file_handoffs": [rule],
        }
        path = ROOT + "/objectives"
        first = await client.post(path, headers=key("original"), json=body)
        assert first.status_code == 202
        for cached in (True, False):
            if not cached:
                async with app.state.connections.business.transaction() as tx:
                    await tx.connection.execute(
                        delete(idempotency).where(idempotency.c.normalized_path == path)
                    )
            repeated = await client.post(path, headers=key("original"), json=body)
            assert repeated.status_code == 202 and repeated.json() == first.json()
            changed = await client.post(
                path,
                headers=key("original"),
                json={**body, "file_handoffs": [{**rule, "path": "different.txt"}]},
            )
            assert changed.status_code == 409
        missing = await client.post(
            path,
            headers=key("unregistered"),
            json={**body, "file_handoffs": [{**rule, "recipient_workspace_id": "missing"}]},
        )
        assert missing.status_code == 409
        assert len((await client.get(path)).json()["items"]) == 1


async def test_restoring_a_designation_requires_review_before_it_can_be_used(tmp_path):
    from tests.api.test_hyperagent_objectives import enable_coordination, open_local
    from zeekagent.config import AppSettings
    from zeekagent.service.bootstrap import create_app
    from zeekagent.service.internal.application.database_maintenance import (
        DatabaseMaintenance,
    )

    settings = AppSettings(data_dir=tmp_path / "service")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        left = await register(client, tmp_path / "one" / "docs", "Docs")
        right = await register(client, tmp_path / "two" / "website", "Website")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key("before-backup"),
            json={
                "text": "Publish the guide.",
                "database_epoch": epoch,
                "file_handoffs": [
                    {
                        "producer_workspace_id": left["id"],
                        "recipient_workspace_id": right["id"],
                        "path": "guide.md",
                    }
                ],
            },
        )
        assert accepted.status_code == 202
        goal = accepted.json()["objective_id"]
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    restored = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, restored.report.restore_id, restored.review_digest
    )
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        history = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()
        (rule,) = history["items"][0]["file_handoffs"]
        assert (rule["status"], rule["path"], rule["version"]) == ("review_required", "guide.md", 2)
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["review_required"]
        rejected = await client.post(
            f"{ROOT}/objectives/{goal}/file-handoffs/{rule['id']}/withdraw",
            headers={**key("old-window"), "If-Match": '"2"'},
            json={"database_epoch": epoch},
        )
        assert rejected.status_code == 409


async def test_withdrawing_an_indirect_source_invalidates_the_last_delivery(tmp_path):
    from tests.api.test_run_execution import create_turn
    from zeekagent.adapters.storage.api.run_access import read_run_model_routes

    titles = ["Produce source notes", "Prepare the combined notes", "Read the joined notes"]
    proposals = [{"outcome": title, "workspace_reference": None} for title in titles]
    counts = [0, 0, 0]
    material = ["source evidence", "combined evidence"]

    async def reply(body):
        messages = body["messages"]
        if "Fresh conversation after clearing context." in json.dumps(messages):
            assert all(value not in json.dumps(messages) for value in material)
            return chat_stream()
        stage = next(i for i, title in enumerate(titles) if title in json.dumps(messages))
        counts[stage] += 1
        call = counts[stage]
        if stage and call <= 2:
            if call == 1:
                return tool_stream([("list_handoffs", {})])
            listed = json.loads(
                next(m["content"] for m in reversed(messages) if m["role"] == "tool")
            )
            return tool_stream([("read_handoff", {"handoff_id": listed["items"][0]["id"]})])
        if stage and call == 3:
            received = json.loads(
                next(m["content"] for m in reversed(messages) if m["role"] == "tool")
            )
            assert received["text"] == material[stage - 1]
        call -= 2 if stage else 0
        if stage < 2:
            path = ["one.md", "two.md"][stage]
            if call == 1:
                return tool_stream([("write_file", {"path": path, "content": material[stage]})])
            if call == 2:
                return tool_stream([("read_file", {"path": path})])
            if call == 3:
                return tool_stream([("submit_verification", submission(paths=[path]))])
        return chat_stream()

    root = tmp_path / "service"
    root.mkdir()
    async with dispatch_service(
        root,
        proposals,
        dependencies=[link(0, 1, "First notes"), link(1, 2, "Combined notes")],
        main_reply=reply,
    ) as (app, client, *_):
        ids = []
        for index, title in enumerate(titles):
            ws = await register(client, tmp_path / str(index) / "workspace", title)
            ids.append(ws["id"])
            proposals[index]["workspace_reference"] = ws["id"]
        epoch = await allow_dispatch(client)
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key("three"),
            json={
                "database_epoch": epoch,
                "text": "Deliver the notes across the three workspaces.",
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": ids[i],
                        "recipient_workspace_id": ids[i + 1],
                        "path": path,
                        "required_result": purpose,
                    }
                    for i, (path, purpose) in enumerate(
                        [("one.md", "First notes"), ("two.md", "Combined notes")]
                    )
                ],
            },
        )
        assert accepted.status_code == 202, accepted.text
        goal = accepted.json()["objective_id"]
        for ws in ids:
            async with asyncio.timeout(12):
                while True:
                    changed = app.state.connections.business.events_committed
                    rows = (await tasks(client, goal))["items"]
                    stage = next((row for row in rows if row["workspace_id"] == ws), None)
                    if stage and stage["state"] == "dispatched":
                        break
                    await changed.wait()
            run = (await client.get(f"{ROOT}/tasks/{stage['id']}")).json()
            await wait_status(client, run["run_id"], "succeeded")
        path = f"{ROOT}/tasks/{stage['id']}/dependencies"
        assert (await client.get(path)).json()["items"][0]["state"] == "read"
        rules = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"][0][
            "file_handoffs"
        ]
        withdrawn = await client.post(
            f"{ROOT}/objectives/{goal}/file-handoffs/{rules[0]['id']}/withdraw",
            headers={**key("withdraw-first"), "If-Match": '"1"'},
            json={"database_epoch": epoch},
        )
        assert withdrawn.status_code == 200
        final_edge = (await client.get(path)).json()["items"][0]
        assert final_edge["state"] == "review_required" and "handoff" not in final_edge
        async with app.state.connections.engine.connect() as connection:
            assert not await read_run_model_routes(connection, run["session_id"], run["run_id"])
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
        session = run["session_id"]
        context_path = f"/api/v1/sessions/{session}/context"
        version = (await client.get(context_path)).json()["version"]
        cleared = await client.post(
            context_path + "/clear",
            headers={**key("clear-old"), "If-Match": f'"{version}"'},
            json={"expected_context_version": version},
        )
        assert cleared.status_code == 200, cleared.text
        response = await create_turn(
            client,
            session,
            "fresh",
            text="Fresh conversation after clearing context.",
            development_action="new",
        )
        assert response.status_code == 202, response.text
        await wait_status(client, response.json()["run_id"], "succeeded")
        async with app.state.connections.engine.connect() as connection:
            assert not await read_run_model_routes(connection, session, run["run_id"])
