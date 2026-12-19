"""A workspace receives its own user passages and the host's separately attributed instruction."""

import asyncio
from dataclasses import replace

import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


def records_reviewer(requirements_by_marker):
    async def reply(body):
        messages = body["messages"]
        last_input = max((i for i, msg in enumerate(messages) if msg["role"] == "user"), default=-1)
        observations = [
            str(msg["content"]) for msg in messages[last_input + 1 :] if msg["role"] == "tool"
        ]
        tools = {tool["function"]["name"] for tool in body.get("tools", [])}
        if not observations and "read_file" in tools:
            return tool_stream([("read_file", {"path": "records.txt"})])
        markers = [
            key for key in requirements_by_marker if observations and key in observations[-1]
        ]
        independent = schema_name(body) == "VerificationReport"
        if not independent and ("submit_verification" not in tools or len(markers) != 1):
            return chat_stream()
        (marker,) = markers
        proof = submission(paths=["records.txt"])
        report = proof["report"]
        example = report["acceptance_items"][0]
        report["acceptance_items"] = [
            dict(
                example,
                requirement=quote,
                evidence_kind="inspection",
                evidence=f"Observed {marker} in records.txt.",
            )
            for quote in requirements_by_marker[marker]
        ]
        return json_stream(report) if independent else tool_stream([("submit_verification", proof)])

    return reply


@pytest.mark.parametrize(
    "shared_input", [False, True], ids=["single-legacy-turn", "mixed-legacy-turn"]
)
async def test_old_native_turn_is_checked_before_its_unscoped_input_is_sent_again(
    tmp_path, monkeypatch, shared_input
):
    from zeekagent.domain.resources import InputTextBlock, UserInput
    from zeekagent.service.internal.application.session_starts import SessionStartService

    directory = tmp_path / "ledger"
    assigned = f'Inspect "{directory}".'
    original = assigned + ("\nGlobal-only note LEGACY_GLOBAL_814." if shared_input else "")
    claims = [
        {"input_revision": 1, "quote": assigned, "owner_index": 0, "participant_indices": [0]}
    ]
    admit = SessionStartService.admit_first

    async def legacy_admission(service, tx, prepared, limit=None, *, passages=None):
        # Older builds stored the complete objective as the native user turn, without passage refs.
        unscoped = UserInput(content_blocks=[InputTextBlock(type="text", text=original)])
        older = replace(prepared, turn=prepared.turn.model_copy(update={"input": unscoped}))
        limit = limit.model_copy(update={"source_passages_verified": False})
        return await admit(service, tx, older, limit)

    monkeypatch.setattr(SessionStartService, "admit_first", legacy_admission)
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect ledger entries", "workspace_reference": str(directory)}],
        source_assignments=claims,
    ) as (_, client, _, _, requests):
        await register(client, directory)
        goal = await accepted(client, await allow_dispatch(client), original, "previous-format")
        (item,) = await dispatched(client, goal, 1)
        expected = "failed" if shared_input else "succeeded"
        await wait_status(client, item["run_id"], expected)
        workspace_calls = [r for r in requests if "Propose the outcomes" not in r]
        assert bool(workspace_calls) == (not shared_input)
        assert all("LEGACY_GLOBAL_814" not in r for r in workspace_calls)


async def test_a_new_development_cannot_send_inherited_work_item_text_to_another_provider(tmp_path):
    directory = tmp_path / "ledger"
    original = f'Inspect RECORD_FOR_ORIGINAL_PROVIDER at "{directory}".'
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect the report", "workspace_reference": str(directory)}],
    ) as (_, client, _, _, requests):
        await register(client, directory)
        goal = await accepted(client, await allow_dispatch(client), original, "initial")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        before = len(requests)
        result = await client.post(
            f"/api/v1/sessions/{item['session_id']}/turns",
            headers=key("different-development"),
            json={
                "development_action": "new",
                "model_ref": "second/test-model",
                "input": {
                    "content_blocks": [{"type": "text", "text": "Summarize the new budget."}]
                },
            },
        )
        assert result.status_code == 202, result.text
        await wait_status(client, result.json()["run_id"], "succeeded")
        assert any("Summarize the new budget." in request for request in requests[before:])
        assert all("RECORD_FOR_ORIGINAL_PROVIDER" not in request for request in requests[before:])


async def dispatched(client, goal, count):
    async with asyncio.timeout(12):
        while True:
            rows = await task_rows(client, goal)
            if len(rows) == count and all(row["state"] == "dispatched" for row in rows):
                return [(await client.get(f"{ROOT}/tasks/{row['id']}")).json() for row in rows]
            await asyncio.sleep(0.03)


@pytest.mark.parametrize("same_workspace", [False, True], ids=["two-workspaces", "two-work-items"])
async def test_each_work_item_receives_its_own_verbatim_passages_and_shared_work(
    tmp_path, same_workspace
):
    first = tmp_path / "billing" / "invoices"
    second = first if same_workspace else tmp_path / "settlement" / "payments"
    outcomes = ["Inspect the invoice report", "Inspect the payment report"]
    own = [
        f'In "{first}" verify the invoice marker INVOICE_ONLY_431.',
        f'In "{second}" verify the payment marker PAYMENT_ONLY_972.',
    ]
    shared = "Both participants must check the shared settlement total."
    global_only = "Keep the final coordination note GLOBAL_ONLY_918 in the final report."
    original = "\n".join([*own, shared, global_only])
    proposals = [
        {"outcome": result, "workspace_reference": str(directory)}
        for result, directory in zip(outcomes, (first, second), strict=True)
    ]
    claims = [
        {"input_revision": 1, "quote": quote, "owner_index": i, "participant_indices": [i]}
        for i, quote in enumerate(own)
    ] + [{"input_revision": 1, "quote": shared, "owner_index": 1, "participant_indices": [0, 1]}]
    async with dispatch_service(tmp_path, proposals, source_assignments=claims) as (
        _app,
        client,
        _,
        _,
        model_calls,
    ):
        for directory in {first, second}:
            await register(client, directory, directory.name)
        goal = await accepted(client, await allow_dispatch(client), original, "one-request")
        assigned = await dispatched(client, goal, 2)
        targets = (await client.get(f"{ROOT}/objectives/{goal}/target-resolutions")).json()["items"]
        assert {t["work_item_id"] for t in targets if t.get("instruction_received")} == {
            r["id"] for r in assigned
        }
        for item in assigned:
            index = outcomes.index(item["outcome"])
            await wait_status(client, item["run_id"], "succeeded")
            response = await client.get(f"/api/v1/sessions/{item['session_id']}/messages")
            assert response.status_code == 200, response.text
            messages = response.json()["items"]
            words = [
                block["text"]
                for m in messages
                if m["role"] == "user"
                for block in m["content_blocks"]
            ]
            assert words == [own[index], shared]
            assert all(
                item["source_input_id"] in m["source_ids"] for m in messages if m["role"] == "user"
            )
            instructions = [m for m in messages if m["role"] == "coordinator"]
            assert (
                len(instructions) == 1
                and outcomes[index] in instructions[0]["content_blocks"][0]["text"]
            )
            receipt = await client.get(
                f"{ROOT}/tasks/{item['id']}/instructions", params={"objective_id": goal}
            )
            assert receipt.status_code == 200, receipt.text
            (delivered,) = receipt.json()["items"]
            assert (delivered["message_id"], delivered["turn_id"], delivered["status"]) == (
                instructions[0]["id"],
                instructions[0]["turn_id"],
                "delivered",
            )
            assert delivered["source_input_id"] == item["source_input_id"]
            assert delivered["text"] == instructions[0]["content_blocks"][0]["text"]
            other = next(task for task in assigned if task["id"] != item["id"])
            foreign_session = f"{ROOT}/sessions/{other['session_id']}"
            origin = f"{foreign_session}/instructions/{delivered['message_id']}/source"
            assert (
                await client.get(
                    origin,
                    params={
                        "message_version": delivered["message_version"],
                        "message_digest": delivered["message_digest"],
                    },
                )
            ).status_code == 404
        workspace_requests = [call for call in model_calls if "Propose the outcomes" not in call]
        assert workspace_requests and all(
            "GLOBAL_ONLY_918" not in call for call in workspace_requests
        )
        assert all(
            not ("INVOICE_ONLY_431" in call and "PAYMENT_ONLY_972" in call)
            for call in workspace_requests
        )
        source_page = await client.get(f"{ROOT}/objectives/{goal}/inputs")
        assert source_page.json()["items"][0]["text"] == original


async def test_unallocated_original_is_not_projected_as_user_authority(tmp_path):
    directories = [tmp_path / name / "project" for name in ("ledger", "archive")]
    proposals = [
        {"outcome": f"Inspect local marker {name}.", "workspace_reference": str(path)}
        for name, path in zip(("LEDGER_TASK", "ARCHIVE_TASK"), directories, strict=True)
    ]
    async with dispatch_service(tmp_path, proposals) as (app, client, _, _, calls):
        for directory in directories:
            await register(client, directory)
        original = (
            f'Inspect "{directories[0]}" and "{directories[1]}".\nFinal note GLOBAL_ONLY_918.'
        )
        goal = await accepted(client, await allow_dispatch(client), original, "unallocated")
        for task in await dispatched(client, goal, 2):
            await wait_status(client, task["run_id"], "succeeded")
            rows = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()[
                "items"
            ]
            assert not [m for m in rows if m["role"] == "user"]
            (instruction,) = [m for m in rows if m["role"] == "coordinator"]
            assert instruction["content_blocks"][0]["text"] == task["outcome"]
            from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id

            run = await app.state.runs.get(task["run_id"])
            async with app.state.connections.business.engine.connect() as conn:
                authority = await read_scope(conn, scope_id(run))
            assert authority is not None and not authority.inputs
        ordinary = [c for c in calls if "Propose the outcomes" not in c]
        assert ordinary and all("GLOBAL_ONLY_918" not in c for c in ordinary)
        main = [c for c in ordinary if "Classify the user's current goal" not in c]
        assert all(any(p["outcome"] in c for c in main) for p in proposals)


async def test_replanned_passages_link_to_each_actual_user_revision(tmp_path):
    path = tmp_path / "ledger"
    first_quote = "\U0001f9fe Check the original invoice in records.txt."
    second_quote = "Use the revised currency."
    first_text = "Private planning comment. " + first_quote
    second_text = f'Use "{path}". {second_quote} Keep the summary private.'
    plans = [{"outcome": "Review invoice currency", "workspace_reference": str(path)}]
    claims = [
        {"input_revision": 1, "quote": first_quote, "owner_index": 0, "participant_indices": [0]}
    ]
    async with dispatch_service(
        tmp_path,
        plans,
        source_assignments=claims,
        main_reply=records_reviewer({"INV-42": (first_quote, second_quote)}),
    ) as (_, client, *_):
        await register(client, path)
        (path / "records.txt").write_text("INV-42 EUR\n", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, first_text, "unplaced")
        await wait_plan(client, goal, "proposed")
        claims.append(
            {
                "input_revision": 2,
                "quote": second_quote,
                "owner_index": 0,
                "participant_indices": [0],
            }
        )
        accepted_input = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("place"),
            json={"database_epoch": epoch, "text": second_text},
        )
        assert accepted_input.status_code == 202, accepted_input.text
        (item,) = await dispatched(client, goal, 1)
        sources = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        originals = {s["input_revision"]: s for s in sources}
        rows = (await client.get(f"/api/v1/sessions/{item['session_id']}/messages")).json()["items"]
        user_rows = [m for m in rows if m["role"] == "user"]
        assert len(user_rows) == 2
        for revision, (message, quote) in enumerate(
            zip(user_rows, [first_quote, second_quote], strict=True), 1
        ):
            original = originals[revision]
            assert message["source_ids"] == [original["id"]]
            (block,) = message["content_blocks"]
            assert block["text"] == quote and block["data"]["revision"] == revision
            start, end = block["data"]["start_offset"], block["data"]["end_offset"]
            assert original["text"][start:end] == quote
            link = await client.get(
                f"{ROOT}/sessions/{item['session_id']}/instructions/{message['id']}/source",
                params={
                    "message_version": message["version"],
                    "message_digest": message["content_digest"],
                },
            )
            assert link.status_code == 200, link.text
            assert (link.json()["input_id"], link.json()["input_revision"]) == (
                original["id"],
                revision,
            )
        await wait_status(client, item["run_id"], "succeeded")


@pytest.mark.parametrize("include_address", [True, False], ids=["complete-clause", "inner-quote"])
async def test_a_quote_addressed_to_a_different_workspace_is_held_without_blocking_its_peer(
    tmp_path, include_address
):
    dirs = [tmp_path / label / "project" for label in ("ledger", "payments", "audit")]
    addressed = [
        f'For "{p}": inspect {tag}.' for p, tag in zip(dirs, ("ONE", "TWO", "THREE"), strict=True)
    ]
    proposals = [
        {"outcome": "Inspect " + p.parent.name, "workspace_reference": str(p)} for p in dirs
    ]
    claims = [
        {
            "input_revision": 1,
            "quote": addressed[source] if include_address else addressed[source].split('": ')[1],
            "owner_index": owner,
            "participant_indices": [owner],
        }
        for source, owner in enumerate((1, 0, 2))
    ]
    async with dispatch_service(tmp_path, proposals, source_assignments=claims) as (
        _,
        client,
        _,
        _,
        calls,
    ):
        for root in dirs:
            await register(client, root)
        goal = await accepted(client, await allow_dispatch(client), "\n".join(addressed), "swapped")
        async with asyncio.timeout(8):
            while True:
                rows = await task_rows(client, goal)
                if len(rows) == 3 and all(
                    r["state"] in {"dispatch_blocked", "dispatched"} for r in rows
                ):
                    break
                await asyncio.sleep(0.04)
        assert {r["outcome"] for r in rows if r["state"] == "dispatched"} == {"Inspect audit"}
        for row in rows:
            task = (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
            if row["state"] == "dispatch_blocked":
                assert task["dispatch_reason"] == "source_receiver_mismatch" and not task["run_id"]
            else:
                await wait_status(client, task["run_id"], "succeeded")
        assert all(
            "inspect ONE." not in c and "inspect TWO." not in c
            for c in calls
            if "Propose the outcomes" not in c
        )


async def test_an_unassigned_reporting_note_stays_global_with_one_direct_recipient(tmp_path):
    directory = tmp_path / "project"
    addressed = f'Inspect "{directory}".'
    original = addressed + " Keep GLOBAL_ONLY_918 in my final coordination report."
    async with dispatch_service(
        tmp_path, [{"outcome": "Inspect the ledger", "workspace_reference": str(directory)}]
    ) as (_, client, _, _, calls):
        await register(client, directory)
        goal = await accepted(client, await allow_dispatch(client), original, "direct")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        messages = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()[
            "items"
        ]
        assert [
            b["text"] for m in messages if m["role"] == "user" for b in m["content_blocks"]
        ] == [addressed]
        request = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"][0]
        assert request["reporting"]["notes"] == ["GLOBAL_ONLY_918"]
        checklist = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [entry["text"] for entry in checklist] == [addressed]
        assert all(
            "GLOBAL_ONLY_918" not in call for call in calls if "Propose the outcomes" not in call
        )


async def test_replay_does_not_turn_a_delegated_instruction_into_an_original_user_message(tmp_path):
    from tests.runtime.test_replays import create_replay
    from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import CheckpointService
    from zeekagent.adapters.engines.langgraph.agent.api.replays import ReplayService

    directory = tmp_path / "active"
    proposals = [
        {"outcome": text, "workspace_reference": str(directory)}
        for text in ("Check invoices", "Check payments")
    ]
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        await register(client, directory)
        goal = await accepted(
            client, await allow_dispatch(client), f'Review "{directory}".', "review"
        )
        task = (await dispatched(client, goal, 2))[0]
        await wait_status(client, task["run_id"], "succeeded")
        source = await app.state.runs.get(task["run_id"])
        checkpoints = CheckpointService(app.state.connections.business, app.state.connections.saver)
        service = ReplayService(app.state.runs, checkpoints, app.state.working_copies)
        checkpoint = next(
            row
            for row in (await checkpoints.page(source.session_id, limit=100)).items
            if row.superstep == 0
        )
        replay = await create_replay(service, source, checkpoint)
        await wait_status(client, replay.id, "succeeded")
        messages = (await client.get(f"/api/v1/sessions/{source.session_id}/messages")).json()[
            "items"
        ]
        (original,) = [
            m for m in messages if m["turn_id"] == source.turn_id and m["role"] == "coordinator"
        ]
        received = [
            m
            for m in messages
            if m["turn_id"] == replay.turn_id and m["role"] in {"coordinator", "user"}
        ]
        assert [(m["role"], m["content_blocks"][0]["text"]) for m in received] == [
            ("coordinator", task["outcome"])
        ]
        assert original["id"] in received[0]["source_ids"]
