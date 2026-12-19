"""Locate a pending effect from the original session without copying its execution history."""

import asyncio

from sqlalchemy import update

from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    task_rows,
    wait_task,
)
from tests.api.test_hyperagent_dispatch import register as register_workspace
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import evidence, register
from tests.api.test_operations import running as running
from zeekagent.adapters.storage.api.tables import service_meta


async def effect(app, run, key, status):
    entry = await register(
        app, run, key, {"tool": "write_file", "arguments": {"content": "original workspace value"}}
    )
    lease = await app.state.operations.record_start(entry.id, entry.version)
    return await app.state.operations.record_result(lease, status, None)


def recovery_path(run):
    return f"/api/v1/sessions/{run.session_id}/runs/{run.id}/unknown-operations"


async def test_browser_recovery_reference_identifies_the_browser_without_listing_page_arguments(
    app, client, running
):
    details = {
        "tool": "run_validation",
        "validation_backend": "playwright_sdk",
        "browser_engine": "chromium",
        "execution_scope": "readonly_snapshot",
        "browser_scenario": {"entry_path": "packing.html"},
    }
    item = await register(app, running, "browser", details)
    lease = await app.state.operations.record_start(item.id, item.version)
    await app.state.operations.record_result(lease, "unknown", None)
    result = await client.get(recovery_path(running))
    assert result.json()["items"][0]["tool"] == "run_browser"
    assert "packing.html" not in result.text


async def test_work_item_exposes_its_own_pending_effect_only_in_the_opened_detail(tmp_path):
    site = tmp_path / "packing"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Review packing", "workspace_reference": str(site)}],
        hold_execution=True,
    ) as (service, http, release, invoked, _):
        await register_workspace(http, site)
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, f'Review packing in "{site}".', "packing-source")
        item = await wait_task(service, http, goal, "dispatched")
        await asyncio.wait_for(invoked.wait(), 8)
        path = f"{ROOT}/tasks/{item['id']}"
        previous = (await http.get(path)).json()
        assert not previous["execution"].get("has_unknown_operations")
        run = await service.state.runs.get(previous["run_id"])
        unknown = await effect(service, run, "packing", "unknown")
        detail = (await http.get(path)).json()
        assert detail["execution"].get("has_unknown_operations") is True
        assert "original workspace value" not in str(detail)
        assert "has_unknown_operations" not in (await task_rows(http, goal))[0]
        refs = (await http.get(recovery_path(run))).json()["items"]
        assert [ref["id"] for ref in refs] == [unknown.id]
        release.set()


async def test_paginated_recovery_reads_only_owned_unknown_effects_while_a_writer_is_busy(
    app, client, running
):
    pending = [await effect(app, running, f"open-{i}", "unknown") for i in range(3)]
    await effect(app, running, "settled", "succeeded")
    await register(app, running, "unstarted")
    path = recovery_path(running)
    async with occupied_writer(app):
        async with asyncio.timeout(2):
            first = await client.get(path, params={"limit": 2})
            assert first.status_code == 200, first.text
            page = first.json()
            second = await client.get(path, params={"limit": 2, "cursor": page["next_cursor"]})
            assert second.status_code == 200, second.text
            assert not second.json()["next_cursor"]
            references = page["items"] + second.json()["items"]
            assert [r["id"] for r in references] == sorted(item.id for item in pending)
            assert all(
                set(r) == {"id", "created_at", "generation", "version", "action_digest", "tool"}
                for r in references
            )
            assert all(r["tool"] == "write_file" for r in references)
            selected = references[-1]
            options = {
                "generation": selected["generation"],
                "version": selected["version"],
                "action_digest": selected["action_digest"],
                "database_epoch": page["database_epoch"],
            }
            exact = await client.get(f"{path}/{selected['id']}", params=options)
            assert exact.status_code == 200, exact.text
            assert (
                exact.json()["normalized_action"]["arguments"]["content"]
                == "original workspace value"
            )
            assert exact.headers["etag"] == f'"{selected["version"]}"'
            for other_path, fields in [
                (path.replace(running.session_id, "another-session"), {}),
                (path.replace(running.id, "another-run"), {}),
                (path, {"version": selected["version"] + 1}),
                (path, {"generation": selected["generation"] + 1}),
                (path, {"action_digest": "sha256:" + "f" * 64}),
                (path, {"database_epoch": "other-database"}),
            ]:
                denied = await client.get(f"{other_path}/{selected['id']}", params=options | fields)
                assert (
                    denied.status_code in {404, 409}
                    and "original workspace value" not in denied.text
                )


async def test_resolution_rechecks_the_database_even_when_the_request_is_a_replay(
    app, client, running
):
    item = await effect(app, running, "open", "unknown")
    epoch = (await client.get(recovery_path(running))).json()["database_epoch"]
    artifact = await evidence(client)
    path = f"/api/v1/operations/{item.id}/resolutions"
    body = {
        "expected_version": item.version,
        "action_digest": item.action_digest,
        "database_epoch": epoch,
        "outcome": "abort",
        "note": "Reviewed the recorded effect.",
        "evidence_artifact_ids": [artifact["id"]],
    }
    headers = {"If-Match": f'"{item.version}"', "Idempotency-Key": "review-source"}
    accepted = await client.post(path, headers=headers, json=body)
    assert accepted.status_code == 200, accepted.text
    assert (await client.post(path, headers=headers, json=body)).json() == accepted.json()
    assert (await client.get(recovery_path(running))).json()["items"] == []
    stale = await client.get(
        f"{recovery_path(running)}/{item.id}",
        params={
            "generation": item.generation,
            "version": item.version,
            "action_digest": item.action_digest,
            "database_epoch": epoch,
        },
    )
    assert stale.status_code == 409
    async with app.state.connections.business.transaction() as tx:
        await tx.connection.execute(
            update(service_meta)
            .where(service_meta.c.key == "event_epoch")
            .values(value_json="restored-db")
        )
    replay = await client.post(path, headers=headers, json=body)
    assert (
        replay.status_code == 409
        and replay.json()["error"]["details"]["reason"] == "database_epoch_changed"
    )


async def test_restore_during_evidence_read_cannot_commit_the_previous_operation_decision(
    app, client, running, monkeypatch
):
    item = await effect(app, running, "first", "unknown")
    await effect(app, running, "second", "unknown")
    page = (await client.get(recovery_path(running), params={"limit": 1})).json()
    artifact = await evidence(client)
    reading, release = asyncio.Event(), asyncio.Event()
    read = app.state.artifacts.content

    async def held(identifier, *args, **kwargs):
        if identifier == artifact["id"]:
            reading.set()
            await release.wait()
        return await read(identifier, *args, **kwargs)

    monkeypatch.setattr(app.state.artifacts, "content", held)
    request = asyncio.create_task(
        client.post(
            f"/api/v1/operations/{item.id}/resolutions",
            headers={"If-Match": f'"{item.version}"', "Idempotency-Key": "interrupted-review"},
            json={
                "expected_version": item.version,
                "action_digest": item.action_digest,
                "database_epoch": page["database_epoch"],
                "outcome": "abort",
                "evidence_artifact_ids": [artifact["id"]],
                "note": "Inspected before restore.",
            },
        )
    )
    try:
        async with asyncio.timeout(2):
            await reading.wait()
            async with app.state.connections.business.transaction() as tx:
                await tx.connection.execute(
                    update(service_meta)
                    .where(service_meta.c.key == "event_epoch")
                    .values(value_json="replaced-during-evidence")
                )
    finally:
        release.set()
        result = await request
    assert (
        result.status_code == 409 and (await app.state.operations.get(item.id)).status == "unknown"
    )
    old_page = await client.get(
        recovery_path(running), params={"limit": 1, "cursor": page["next_cursor"]}
    )
    assert old_page.status_code == 400
