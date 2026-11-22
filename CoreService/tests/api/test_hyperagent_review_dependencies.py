"""A decision report may repair the plan only within a current user-designated handoff."""

import asyncio
import json

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.config import AppSettings
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.service.bootstrap import create_app


async def work_item(client, identity):
    response = await client.get(f"{ROOT}/tasks/{identity}")
    assert response.status_code == 200, response.text
    return response.json()


async def prerequisites(client, identity):
    response = await client.get(f"{ROOT}/tasks/{identity}/dependencies")
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def wait_review(app, client, url):
    async with asyncio.timeout(20):
        while True:
            event = app.state.connections.business.events_committed
            response = await client.get(url)
            assert response.status_code == 200, response.text
            receipt = response.json()
            if receipt["status"] not in {"queued", "running"}:
                return receipt
            await event.wait()


@pytest.mark.parametrize(
    "case",
    [
        "reroute",
        "other_prerequisite",
        "withdrawn",
        "recipient_changed",
        "cycle",
        "duplicate",
        "protected",
        "mixed",
        "redundant",
    ],
)
async def test_report_corrects_the_waiting_supplier_without_repeating_native_work(tmp_path, case):
    names = ["Ledger", "Archive", "Dashboard"]
    paths = [tmp_path / n / "project" for n in names]
    outcomes = ["Export the ledger format", "Inspect the archive", "Read the dashboard format"]
    proposals = [
        {"workspace_reference": str(p), "outcome": o} for p, o in zip(paths, outcomes, strict=True)
    ]
    clauses = [f'For "{p}": {o}.' for p, o in zip(paths, outcomes, strict=True)]
    private = "For HyperAgent: keep the inventory note here."
    claims = [
        dict(input_revision=1, quote=c, owner_index=i, participant_indices=[i])
        for i, c in enumerate(clauses)
    ]
    edges = [link(1, 2, "Ledger format")]
    if case == "redundant":
        edges.append(link(0, 2, "Ledger format"))
    if case == "other_prerequisite":
        edges.append(link(1, 2, "Archive audit"))
    if case == "cycle":
        edges.append(link(2, 0, "Page contract"))
    ready_to_report, review_started, finish_review, release_reporter = (
        asyncio.Event() for _ in range(4)
    )
    read = asyncio.Event()
    calls = [0, 0, 0]
    offered = []
    value = "verified ledger fields"

    async def reply(body):
        messages = body["messages"]
        prompt = str(messages)
        if "Analyze the workspace reports" in prompt:
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            required = data["required_sources"]
            offered.extend(data.get("dependency_options", []))
            review_started.set()
            await finish_review.wait()
            result = {
                "summary": "Use the file from Ledger.",
                "next_steps": [],
                "source_numbers": required,
            }
            if offered:
                selected = next(o for o in offered if o.get("previous_supplier"))
                proposal = {"option_id": selected["id"], "source_number": required[0]}
                result["dependency_changes"] = [proposal] * (2 if case == "duplicate" else 1)
            if case == "mixed":
                duties = data["assignment_options"]
                gap = next(g for g in duties["outcomes"] if g["text"] == private)
                reporter = next(
                    t["task_id"] for t in duties["work_items"] if t["outcome"] == outcomes[1]
                )
                result["assignments"] = [
                    dict(
                        requirement_id=gap["id"],
                        owner_task_id=reporter,
                        participant_task_ids=[reporter],
                        source_number=required[0],
                    )
                ]
            return json_stream(result)
        side = next(n for n, outcome in enumerate(outcomes) if outcome in prompt)
        calls[side] += 1
        if side == 0:
            if calls[side] == 1:
                return tool_stream([("write_file", {"path": "format.txt", "content": value})])
            if calls[side] == 2:
                return tool_stream([("read_file", {"path": "format.txt"})])
            if calls[side] == 3:
                return tool_stream([("submit_verification", submission(paths=["format.txt"]))])
        elif side == 1:
            if calls[side] == 1:
                await ready_to_report.wait()
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {
                                "kind": "needs_decision",
                                "summary": "Dashboard needs the format from Ledger, not Archive.",
                            },
                        )
                    ]
                )
            await release_reporter.wait()
        elif calls[side] == 1:
            return tool_stream([("list_handoffs", {})])
        elif calls[side] == 2:
            last = next(m["content"] for m in reversed(messages) if m["role"] == "tool")
            (grant,) = json.loads(last)["items"]
            return tool_stream([("read_handoff", {"handoff_id": grant["id"]})])
        elif calls[side] == 3:
            last = next(m["content"] for m in reversed(messages) if m["role"] == "tool")
            assert json.loads(last)["text"] == value
            read.set()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=edges,
        source_assignments=claims if case == "mixed" else None,
        main_reply=reply,
    ) as (
        app,
        client,
        *_,
    ):
        spaces = [await register(client, p, n) for p, n in zip(paths, names, strict=True)]
        epoch = await allow_dispatch(client)
        response = await client.post(
            ROOT + "/objectives",
            headers=key("route"),
            json={
                "database_epoch": epoch,
                "text": "\n".join([*clauses, private] if case == "mixed" else clauses),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[0]["id"],
                        "recipient_workspace_id": spaces[2]["id"],
                        "path": "format.txt",
                        "required_result": "Ledger format",
                    }
                ]
                + (
                    [
                        {
                            "producer_workspace_id": spaces[1]["id"],
                            "recipient_workspace_id": spaces[2]["id"],
                            "path": "archive-format.txt",
                            "required_result": "Ledger format",
                        }
                    ]
                    if case == "protected"
                    else []
                ),
            },
        )
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        root = f"{ROOT}/objectives/{goal}"
        try:
            async with asyncio.timeout(35):
                while True:
                    event = app.state.connections.business.events_committed
                    rows = {r["outcome"]: r for r in (await tasks(client, goal))["items"]}
                    if len(rows) == 3 and (
                        case == "cycle" or rows[outcomes[0]]["activity"] == "execution_finished"
                    ):
                        break
                    await event.wait()
            supplier, reporter, consumer = [r["id"] for r in (rows[o] for o in outcomes)]
            before = (await client.get(root)).json()
            initial_edges = await prerequisites(client, consumer)
            original = next(
                edge
                for edge in initial_edges
                if edge["required_result"] == "Ledger format"
                and edge["upstream_task_id"] == reporter
            )
            if case == "other_prerequisite":
                url_edges = f"{ROOT}/tasks/{consumer}/dependencies"
                page = (await client.get(url_edges, params={"limit": 1})).json()
                cursor = page["next_cursor"]
                assert cursor
            assert (
                original["upstream_task_id"] == reporter
                and original["state"] == "awaiting_delivery"
            )
            original_run = (await work_item(client, supplier)).get("run_id")
            ready_to_report.set()
            await asyncio.wait_for(review_started.wait(), 20)
            (report,) = (await client.get(f"{ROOT}/tasks/{reporter}/reports")).json()["items"]
            url = f"{root}/reviews/{report['review_id']}"
            if case == "reroute":
                (review_context,) = (
                    await client.get(root + "/context", params={"decision_id": report["review_id"]})
                ).json()["items"]
                facts = (await client.get(f"{root}/context/{review_context['id']}/sources")).json()[
                    "items"
                ]
                (option,) = offered
                for role in ("supplier", "previous_supplier", "recipient"):
                    actor = option[role]
                    fact = next(
                        f
                        for f in facts
                        if f["kind"] == "work_item" and f["resource_id"] == actor["task_id"]
                    )
                    assert fact["included"] and fact["digest"] == content_digest(actor)
                file = next(f for f in facts if f["kind"] == "file_handoff")
                assert file["included"] and file["digest"] == content_digest(option["file"])
                assert value not in json.dumps(offered)
            rules = (await client.get(root + "/inputs")).json()["items"][0]["file_handoffs"]
            rule = next(r for r in rules if r["path"] == "format.txt")
            if case == "withdrawn":
                withdrawal = await client.post(
                    f"{root}/file-handoffs/{rule['id']}/withdraw",
                    headers={**key("withdraw"), "If-Match": f'"{rule["version"]}"'},
                    json={"database_epoch": epoch},
                )
                assert withdrawal.status_code == 200
            if case == "recipient_changed":
                for action in ("pause", "resume"):
                    assert (
                        await change(client, f"{ROOT}/tasks/{consumer}", action, epoch, action)
                    ).status_code == 202
            finish_review.set()
            receipt = await wait_review(app, client, url)
            if case == "protected":
                assert receipt["status"] == "answered" and not receipt.get("dependency_changes")
                assert not offered and await prerequisites(client, consumer) == [original]
                assert (await client.get(root)).json()["requirements_revision"] == before[
                    "requirements_revision"
                ]
                return
            assert any(
                o.get("previous_supplier", {}).get("task_id") == reporter for o in offered
            ), receipt
            if case not in {"reroute", "other_prerequisite", "redundant"}:
                reasons = {
                    "withdrawn": "dependency_scope_changed",
                    "recipient_changed": "dependency_scope_changed",
                    "cycle": "dependency_cycle",
                    "duplicate": "invalid_dependency_change",
                    "mixed": "source_receiver_mismatch",
                }
                assert receipt["status"] == "blocked" and receipt["reason"] == reasons[case], (
                    receipt
                )
                assert not receipt.get("dependency_changes") and not receipt.get("assignments")
                assert await prerequisites(client, consumer) == [original] and calls[2] == 0
                assert (await client.get(root)).json()["requirements_revision"] == before[
                    "requirements_revision"
                ]
                return
            assert receipt["status"] == "answered", receipt
            assert_design_schema("HyperInquiryReceipt", receipt)
            (applied,) = receipt["dependency_changes"]
            assert applied["previous_supplier"]["task_id"] == reporter
            assert (
                applied["supplier"]["task_id"] == supplier
                and applied["recipient"]["task_id"] == consumer
            )
            assert applied["rule_id"] == rule["id"] and applied["source_report_id"] == report["id"]
            assert (
                applied["source_report"]["id"] == report["id"]
                and applied["previous_edge_id"] == original["id"]
            )
            assert applied["required_result"] == "Ledger format"
            if case == "other_prerequisite":
                outdated = await client.get(url_edges, params={"cursor": cursor, "limit": 1})
                assert outdated.status_code == 400
                current_edges = {
                    e["required_result"]: e for e in await prerequisites(client, consumer)
                }
                assert (await work_item(client, consumer))["dependency_revision"] == before[
                    "requirements_revision"
                ] + 1
                assert current_edges["Archive audit"] == next(
                    e for e in initial_edges if e["required_result"] == "Archive audit"
                )
                assert current_edges["Ledger format"]["state"] == "available"
                assert (await work_item(client, consumer))[
                    "state"
                ] == "waiting_dependency" and calls[2] == 0
                return
            await asyncio.wait_for(read.wait(), 20)
            (routed,) = await prerequisites(client, consumer)
            assert routed["id"] == applied["edge_id"] and routed["upstream_task_id"] == supplier
            if case == "redundant":
                prior = next(edge for edge in initial_edges if edge["upstream_task_id"] == supplier)
                assert prior["id"] == routed["id"] and prior["handoff"] == routed["handoff"]
            assert routed["state"] == "read" and routed["handoff"]["path"] == "format.txt"
            assert (await work_item(client, supplier))["run_id"] == original_run
            assert (await client.get(root)).json()["requirements_revision"] == before[
                "requirements_revision"
            ] + 1
            assert {r["id"] for r in (await tasks(client, goal))["items"]} == {
                supplier,
                reporter,
                consumer,
            }
        finally:
            ready_to_report.set()
            release_reporter.set()
            finish_review.set()
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        assert (await client.get(url)).json()["dependency_changes"] == [applied]
        assert (await prerequisites(client, consumer))[0]["id"] == routed["id"]
        withdrawal = await client.post(
            f"{root}/file-handoffs/{rule['id']}/withdraw",
            headers={**key("withdraw-after-restart"), "If-Match": f'"{rule["version"]}"'},
            json={"database_epoch": epoch},
        )
        assert withdrawal.status_code == 200
        hidden = (await client.get(url)).json()
        assert (
            hidden["status"] == "superseded"
            and not hidden.get("analysis")
            and not hidden.get("dependency_changes")
        )


@pytest.mark.parametrize("phase", ["settled", "waiting_input"])
async def test_added_input_revalidates_in_the_same_session_after_the_original_execution_settles(
    tmp_path, phase
):
    roots = [tmp_path / name / "project" for name in ("ledger", "dashboard")]
    titles = ["Supply the agreed format", "Inspect the retained dashboard notes"]
    plan = [dict(workspace_reference=str(p), outcome=o) for p, o in zip(roots, titles, strict=True)]
    may_report, may_publish, adopted = asyncio.Event(), asyncio.Event(), asyncio.Event()
    producer_calls = initial_calls = successor_calls = 0

    async def respond(body):
        nonlocal producer_calls, initial_calls, successor_calls
        messages = body["messages"]
        prompt = str(messages)
        if "Analyze the workspace reports" in prompt:
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            refs = data["required_sources"]
            return json_stream(
                {
                    "summary": "Add the designated input.",
                    "next_steps": [],
                    "source_numbers": refs,
                    "dependency_changes": [
                        {"option_id": data["dependency_options"][0]["id"], "source_number": refs[0]}
                    ],
                }
            )
        if titles[0] in prompt:
            producer_calls += 1
            if producer_calls == 1:
                await may_report.wait()
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {
                                "kind": "needs_decision",
                                "summary": "The dashboard's designated format is missing.",
                            },
                        )
                    ]
                )
            if producer_calls == 2:
                await may_publish.wait()
                return tool_stream(
                    [("write_file", {"path": "format.txt", "content": "ledger format 7"})]
                )
            if producer_calls == 3:
                return tool_stream([("read_file", {"path": "format.txt"})])
            if producer_calls == 4:
                return tool_stream([("submit_verification", submission(paths=["format.txt"]))])
            return chat_stream()
        if "Revalidate this delivery" in prompt:
            successor_calls += 1
            if successor_calls == 1:
                return tool_stream([("list_handoffs", {})])
            latest = next((m["content"] for m in reversed(messages) if m["role"] == "tool"), "{}")
            if successor_calls == 2:
                (grant,) = json.loads(latest)["items"]
                return tool_stream([("read_handoff", {"handoff_id": grant["id"]})])
            if successor_calls == 3:
                assert json.loads(latest)["text"] == "ledger format 7"
                return tool_stream([("read_file", {"path": "notes.txt"})])
            if successor_calls == 4:
                assert json.loads(latest)["text"] == "Retained local result."
                adopted.set()
                return tool_stream([("submit_verification", submission(paths=["notes.txt"]))])
            return chat_stream()
        initial_calls += 1
        if initial_calls == 1:
            return tool_stream(
                [("write_file", {"path": "notes.txt", "content": "Retained local result."})]
            )
        if initial_calls == 2 and phase == "waiting_input":
            return tool_stream([("ask_user", {"prompt": "Which display should be checked?"})])
        call = initial_calls - (phase == "waiting_input")
        if call == 2:
            return tool_stream([("read_file", {"path": "notes.txt"})])
        if call == 3:
            return tool_stream([("submit_verification", submission(paths=["notes.txt"]))])
        return chat_stream()

    async with dispatch_service(tmp_path, plan, main_reply=respond) as (app, client, *_):
        spaces = [await register(client, p, p.parent.name) for p in roots]
        epoch = await allow_dispatch(client)
        res = await client.post(
            ROOT + "/objectives",
            headers=key("missing-input"),
            json={
                "text": "\n".join(f'Check "{p}".' for p in roots),
                "database_epoch": epoch,
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[0]["id"],
                        "recipient_workspace_id": spaces[1]["id"],
                        "path": "format.txt",
                        "required_result": "Ledger format",
                    }
                ],
            },
        )
        assert res.status_code == 202, res.text
        goal = res.json()["objective_id"]
        try:
            async with asyncio.timeout(30):
                while True:
                    event = app.state.connections.business.events_committed
                    rows = {r["outcome"]: r for r in (await tasks(client, goal))["items"]}
                    if len(rows) == 2 and all(r["state"] == "dispatched" for r in rows.values()):
                        break
                    await event.wait()
            source = rows[titles[0]]["id"]
            consumer = rows[titles[1]]["id"]
            original = await work_item(client, consumer)
            native = original["run_id"]
            await wait_status(
                client, native, "succeeded" if phase == "settled" else "waiting_input"
            )
            questions = f"/api/v1/runs/{native}/questions"
            if phase == "waiting_input":
                (question,) = (await client.get(questions)).json()["items"]
            may_report.set()
            async with asyncio.timeout(20):
                while True:
                    event = app.state.connections.business.events_committed
                    reports = (await client.get(f"{ROOT}/tasks/{source}/reports")).json()["items"]
                    if reports and reports[0].get("review_id"):
                        break
                    await event.wait()
            receipt = await wait_review(
                app, client, f"{ROOT}/objectives/{goal}/reviews/{reports[0]['review_id']}"
            )
            if phase == "settled":
                # The cited delivery predates this added requirement.
                assert (
                    receipt["status"] == "superseded"
                    and receipt["reason"] == "report_sources_changed"
                )
                assert not receipt.get("analysis")
                assert receipt["dependency_changes"][0]["source_report"]["id"] == reports[0]["id"]
            else:
                assert receipt["status"] == "answered", receipt
            assert len(receipt["dependency_changes"]) == 1
            assert not receipt["dependency_changes"][0].get("previous_supplier")
            assert (await prerequisites(client, consumer))[0]["state"] == "awaiting_delivery"
            assert (await work_item(client, consumer))["run_id"] == native and not adopted.is_set()
            if phase == "waiting_input":
                assert (await client.get(questions)).json()["items"] == [question]
            may_publish.set()
            if phase == "waiting_input":
                await answer(client, native, question, "recheck-retained")
            await asyncio.wait_for(adopted.wait(), 30)
            current = await work_item(client, consumer)
            assert current["run_id"] != native and current["session_id"] == original["session_id"]
            assert current["development_id"] == original["development_id"]
            await wait_status(client, current["run_id"], "succeeded")
            assert (await prerequisites(client, consumer))[0]["state"] == "read"
            instructions = (await client.get(f"{ROOT}/tasks/{consumer}/instructions")).json()[
                "items"
            ]
            assert sum("Revalidate this delivery" in item["text"] for item in instructions) == 1
        finally:
            may_report.set()
            may_publish.set()
