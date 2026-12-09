"""Published outcomes and coordination-only report instructions keep their original scope."""

import asyncio
import json
from collections import Counter
from contextlib import asynccontextmanager

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream


@asynccontextmanager
async def deliveries(root, *, extra_line="", pause=False, followups=(), names=("North", "South")):
    paths = [root / name / "release" for name in names]
    requirements = [f'Inspect the release note in "{path}".' for path in paths]
    plans = [
        {"outcome": f"Inspect {name} release", "workspace_reference": str(path)}
        for name, path in zip(names, paths, strict=True)
    ]
    owners = [
        {"input_revision": 1, "quote": text, "owner_index": i, "participant_indices": [i]}
        for i, text in enumerate(requirements)
    ]
    gate = asyncio.Event()
    counts = Counter()
    received = {}

    async def respond(body):
        context = json.dumps(body["messages"])
        (index,) = [i for i, p in enumerate(plans) if p["outcome"] in context]
        additions = [line for line in followups if line in context]
        if additions and additions != received.get(index):
            received[index] = additions
            counts[index] = 0
        counts[index] += 1
        if counts[index] == 1:
            if pause:
                await gate.wait()
            return tool_stream([("read_file", {"path": "release.txt"})])
        if counts[index] == 2:
            evidence = submission(paths=["release.txt"])
            evidence["report"]["summary"] = f"{names[index]} release checked on Windows only."
            item = evidence["report"]["acceptance_items"][0]
            evidence["report"]["acceptance_items"] = [
                {**item, "requirement": line, "evidence_kind": "inspection"}
                for line in [requirements[index], *received.get(index, [])]
            ]
            return tool_stream([("submit_verification", evidence)])
        return chat_stream()

    async with dispatch_service(
        root, plans, source_assignments=owners, main_reply=respond, verification_requested=True
    ) as (app, client, _, _, calls):
        for name, path in zip(names, paths, strict=True):
            await register(client, path, name)
            (path / "release.txt").write_text(name + " ready", encoding="utf-8")
        epoch = await allow_dispatch(client)
        prompt = "\n".join([*requirements, *([extra_line] if extra_line else [])])
        goal = await accepted(client, epoch, prompt, "start")
        try:
            items = await dispatched(client, goal, len(names))
            yield app, client, goal, epoch, items, gate, requirements, calls
        finally:
            gate.set()


async def test_final_outcomes_page_links_each_verified_version_and_rejects_foreign_receipts(
    tmp_path,
):
    async with deliveries(tmp_path) as (_, client, goal, epoch, work, _, requirements, _):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        final = (await client.get(path)).json()["completion"]
        url = path + "/deliveries/" + final["id"] + "/outcomes"
        first = await client.get(url, params={"limit": 1})
        assert first.status_code == 200, first.text
        cursor = first.json()["next_cursor"]
        assert cursor
        last = (await client.get(url, params={"cursor": cursor, "limit": 1})).json()
        assert last["next_cursor"] is None
        evidence = (await client.get(path + "/requirements")).json()["items"]
        rows = first.json()["items"] + last["items"]
        assert [r["requirement"] for r in rows] == requirements
        for outcome, original in zip(rows, evidence, strict=True):
            proof = original["evidence"]
            task = next(t for t in work if t["id"] == proof["task_id"])
            source = outcome["reply"]
            assert outcome["state"] == "local_verified" and outcome["check"] == proof["check"]
            assert outcome["snapshot_digest"] == proof["snapshot_digest"]
            assert (
                outcome["verification_summary"]
                == task["workspace_name"] + " release checked on Windows only."
            )
            assert (source["id"], source["version"], source["digest"]) == (
                proof["message_id"],
                proof["message_version"],
                proof["message_digest"],
            )
            assert (
                source["workspace_id"],
                source["session_id"],
                source["run_id"],
                source["generation"],
            ) == (task["workspace_id"], task["session_id"], task["run_id"], proof["generation"])
        other = await accepted(client, epoch, "Check another release.", "other")
        assert (await client.get(url.replace(goal, other))).status_code == 404
        assert (await client.get(url.replace(final["id"], "unpublished"))).status_code == 404
        assert (await client.get(url, params={"cursor": cursor + "x"})).status_code == 400


async def test_reporting_only_followup_keeps_the_active_plan_and_creates_no_workspace_work(
    tmp_path,
):
    async with deliveries(tmp_path, pause=True) as (
        _,
        client,
        goal,
        epoch,
        work,
        gate,
        original,
        calls,
    ):
        path = f"{ROOT}/objectives/{goal}"
        before = (await client.get(path)).json()
        text = "\u6700\u7ec8\u6c47\u603b\u8bf7\u5217\u660e\u7248\u672c\u3002"
        body = {"text": text, "database_epoch": epoch}
        request = await client.post(path + "/inputs", headers=key("versions"), json=body)
        assert request.status_code == 202, request.text
        same = await client.post(path + "/inputs", headers=key("versions"), json=body)
        assert same.json() == request.json()
        saved = (await client.get(path + "/inputs")).json()["items"][0]
        assert saved["text"] == text and saved["delivery_state"] == "delivery_reporting"
        assert saved["reporting"]["fields"] == ["versions"] and not saved.get("deliveries")
        live = (await client.get(path)).json()
        assert (live["input_revision"], live["requirements_revision"]) == (
            before["input_revision"],
            before["requirements_revision"],
        )
        gate.set()
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        final = (await client.get(path)).json()
        assert final["closure"] == "completed" and final["completion"]["outcome_count"] == len(
            original
        )
        assert sum("Propose the outcomes" in call for call in calls) == 1
        for task in work:
            assert not (await client.get("/api/v1/runs/" + task["run_id"] + "/inputs")).json()[
                "items"
            ]


async def test_initial_report_note_does_not_become_an_unassigned_project_requirement(tmp_path):
    line = 'In the final summary, include the note "PORT_FINAL_827".'
    async with deliveries(tmp_path, extra_line=line) as (
        _,
        client,
        goal,
        _,
        items,
        _,
        original,
        calls,
    ):
        for task in items:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        checklist = (await client.get(path + "/requirements")).json()["items"]
        assert [r["text"] for r in checklist] == original
        final = (await client.get(path)).json()
        assert final["closure"] == "completed" and final["completion"]["outcome_count"] == 2
        assert final["completion"]["reporting"]["notes"] == ["PORT_FINAL_827"]
        assert all(
            "PORT_FINAL_827" not in call for call in calls if "Propose the outcomes" not in call
        )


async def test_reporting_after_delivery_reuses_checked_notice_and_retains_its_read_revision(
    tmp_path,
):
    from sqlalchemy import delete

    from tests.api.test_hyperagent_notifications import page, read
    from zeekagent.modules.storage.internal.persistence.tables import idempotency

    async with deliveries(tmp_path) as (app, client, goal, epoch, work, _, _, _):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        initial = (await client.get(path)).json()["completion"]
        notice = next(
            n for n in (await page(client, objective_id=goal))["items"] if n["id"] == initial["id"]
        )
        assert (await read(client, notice, epoch, "read-delivery")).status_code == 200
        (source, _) = (
            await client.get(path + "/deliveries/" + initial["id"] + "/outcomes")
        ).json()["items"]
        url = path + "/inputs"
        request = {
            "text": "In the final summary, list versions.",
            "continue_from": source["reply"],
            "database_epoch": epoch,
        }
        first = await client.post(url, json=request, headers=key("late-format"))
        assert first.status_code == 202, first.text
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == url)
            )
        assert (
            await client.post(url, json=request, headers=key("late-format"))
        ).json() == first.json()
        mixed = '/status\nIn the final summary, include the note "WEST_RELEASE".'
        receipt = await client.post(
            url, json={"text": mixed, "database_epoch": epoch}, headers=key("report-and-status")
        )
        assert receipt.status_code == 202, receipt.text
        history = (await client.get(url)).json()["items"]
        assert history[0]["inquiry"]["snapshot"]["closure"] == "completed"
        assert history[0]["reporting"]["notes"] == ["WEST_RELEASE"]
        final = (await client.get(path)).json()["completion"]
        assert final == {
            **initial,
            "reporting": {"fields": ["versions"], "notes": ["WEST_RELEASE"]},
        }
        assert history[-1]["completions"] == [final]
        (same,) = [
            n for n in (await page(client, objective_id=goal))["items"] if n["purpose"] == "final"
        ]
        assert (same["id"], same["semantic_revision"], same["read_revision"]) == (
            notice["id"],
            notice["semantic_revision"],
            notice["semantic_revision"],
        )


async def test_one_addressed_project_receives_only_work_and_never_the_adjacent_final_report_note(
    tmp_path,
):
    from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record

    followups = []
    async with deliveries(tmp_path, pause=True, followups=followups) as (
        app,
        client,
        goal,
        epoch,
        work,
        gate,
        initial,
        calls,
    ):
        target, sibling = work
        line = f"For {target['id']}: inspect release.txt once more."
        followups.append(line)
        full = line + ' In the final summary, include the note "ONLY_AT_COORDINATOR".'
        response = await send(client, goal, epoch, full, "two-intents")
        original = await source_record(client, goal, response)
        assert original["text"] == full and original["reporting"]["notes"] == [
            "ONLY_AT_COORDINATOR"
        ]
        assert [entry["work_item_id"] for entry in original["deliveries"]] == [target["id"]]
        gate.set()
        for task in work:
            await wait_status(
                client, task["run_id"], "succeeded", database=app.state.connections.business
            )
        (received,) = await native_inputs(client, target["run_id"])
        assert received["input"]["content_blocks"][0]["text"] == line
        assert not await native_inputs(client, sibling["run_id"])
        assert all("ONLY_AT_COORDINATOR" not in call for call in calls)
        outcomes = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert {row["text"] for row in outcomes if row["state"] == "local_verified"} == {
            *initial,
            line,
        }


async def test_restoring_a_delivery_keeps_outcomes_without_private_source_links(
    tmp_path,
):
    from zeekagent.config import AppSettings
    from zeekagent.modules.service.internal.application.database_maintenance import (
        DatabaseMaintenance,
    )

    async with deliveries(tmp_path) as (_, client, goal, _, work, _, requirements, _):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        receipt = (await client.get(path)).json()["completion"]
        url = path + "/deliveries/" + receipt["id"] + "/outcomes"
        original = (await client.get(url, params={"limit": 1})).json()
        assert original["items"][0]["reply"]["digest"]
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    restored = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, restored.report.restore_id, restored.review_digest
    )
    async with dispatch_service(tmp_path, []) as (_, client, _, _, calls):
        assert (
            await client.get(url, params={"cursor": original["next_cursor"]})
        ).status_code == 400
        results = (await client.get(url)).json()["items"]
        assert [row["requirement"] for row in results] == requirements
        assert all(
            row["state"] == "review_required" and set(row) == {"id", "requirement", "state"}
            for row in results
        )
        assert not calls


async def test_legacy_deliveries_keep_versions_without_backfilling_unattested_prose(
    tmp_path,
):
    import sqlite3
    from contextlib import closing

    from zeekagent.domain.serialization import content_digest

    async with deliveries(tmp_path) as (_, client, goal, _, work, _, _, _):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        before = (await client.get(path)).json()["completion"]
        url = path + "/deliveries/" + before["id"] + "/outcomes"
        originals = (await client.get(url)).json()["items"]
    # Older notices signed the same native evidence without attesting to the verifier's prose.
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
        manifest = json.loads(
            db.execute(
                "SELECT source_refs FROM zeek_hyper_notifications WHERE id=?", (before["id"],)
            ).fetchone()[0]
        )
        for entry in manifest["outcomes"]:
            owner = (goal, entry["source"], entry["start"])
            where = "WHERE objective_id=? AND source_input_id=? AND start_offset=?"
            evidence = json.loads(
                db.execute(
                    "SELECT evidence FROM zeek_hyper_source_spans " + where, owner
                ).fetchone()[0]
            )
            assert evidence.pop("summary_digest")
            entry["proof_digest"] = content_digest(evidence)
            db.execute(
                "UPDATE zeek_hyper_source_spans SET evidence=? " + where,
                (json.dumps(evidence), *owner),
            )
        db.execute(
            "UPDATE zeek_hyper_notifications SET source_refs=?, batch_key=? WHERE id=?",
            (json.dumps(manifest), content_digest(manifest), before["id"]),
        )
    async with dispatch_service(tmp_path, []) as (_, client, _, _, calls):
        assert (await client.get(path)).json()["completion"] == before
        assert (await client.get(url)).json()["items"] == [
            {k: v for k, v in row.items() if k != "verification_summary"} for row in originals
        ]
        assert not calls
