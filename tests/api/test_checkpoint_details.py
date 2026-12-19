"""Historical checkpoint details and file views stay bound to the selected save."""

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from tests.api.test_change_views import app as app
from tests.api.test_change_views import client as client
from tests.api.test_change_views import task
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def history(app, client, tmp_path):
    root, session, run_id = await task(app, client, tmp_path)
    run = await app.state.runs.get(run_id)
    store = SnapshotContentStore(app.state.artifacts.blobs)

    async def capture(label, value, publishing_session=None):
        manifest = store.publish(
            [store.put_file("a.txt", value), store.put_file("private.txt", b"private")]
        )
        async with app.state.runs.database.transaction() as tx:
            await publish_snapshot(
                tx,
                identifier=label,
                workspace_id=session["workspace_id"],
                session_id=publishing_session or session["id"],
                job_id=None,
                reference=manifest,
                manifest=store.read_manifest(manifest),
                captured_at=utc_now(),
                owner_kind="session" if publishing_session else "run",
                owner_id=publishing_session or run_id,
                run_id=None if publishing_session else run_id,
            )
        return {"snapshot_id": label, "digest": manifest.digest}

    baseline = await capture("baseline", b"before\n")

    async def point(label, value, publishing_session=None):
        saved = empty_checkpoint()
        cursor = {
            "baseline": baseline,
            "snapshot": await capture(label, value, publishing_session),
            "changed_paths": ["a.txt", "b", "c", "d", "e", "f", "g", "b", "../outside"],
            "reports": {
                "review": {
                    "required": True,
                    "report": {
                        "acceptance_items": [
                            {
                                "status": "passed",
                                "requirement": "Totals match",
                                "evidence": "Read the saved total.",
                            },
                            {
                                "status": "blocked",
                                "requirement": "Offline restore",
                                "evidence": label,
                            },
                            {"status": "blocked"},
                        ]
                    },
                },
                "optional": {
                    "required": False,
                    "report": {
                        "acceptance_items": [
                            {
                                "status": "blocked",
                                "requirement": "Private optional check",
                                "evidence": "exclude",
                            }
                        ]
                    },
                },
            },
            "messages": ["private graph payload"],
        }
        saved["channel_values"] = {
            "run_id": run_id,
            "generation": run.generation,
            "config_digest": run.config_digest,
            "verification_cursor": cursor,
        }
        await app.state.connections.saver.aput(
            {"configurable": {"thread_id": run.thread_id, "checkpoint_ns": ""}},
            saved,
            {"source": "loop", "step": 2, "parents": {}},
            {},
        )
        return saved["id"]

    first = await point("first-save", b"checkpoint one\n")
    last = await point("later-save", b"checkpoint two\n")
    (root / "a.txt").write_text("live file")
    return session, run_id, first, last, point


async def test_checkpoint_sections_page_all_paths_and_filter_the_recorded_item_evidence(
    client, history
):
    session, run, first, last, _ = history
    path = f"/api/v1/sessions/{session['id']}/checkpoints/{first}"

    async def get(section, offset=0, identifier=first):
        response = await client.get(
            path.replace(first, identifier),
            params={"run_id": run, "section": section, "offset": offset, "limit": 2},
        )
        assert response.status_code == 200, response.text
        return response.json()

    paths = []
    offset = 0
    while offset is not None:
        page = await get("paths", offset)
        assert page["total"] == 7 and page["checkpoint_id"] == first
        paths.extend(page["paths"])
        offset = page["next_offset"]
    assert paths == ["a.txt", "b", "c", "d", "e", "f", "g"]
    blocked = await get("blocked")
    assert [(i["requirement"], i["evidence"]) for i in blocked["items"]] == [
        ("Offline restore", "first-save"),
        (None, None),
    ]
    assert blocked["total"] == 2 and "private" not in str(blocked).lower()
    assert (await get("passed"))["items"][0]["requirement"] == "Totals match"
    assert (await get("blocked", identifier=last))["items"][0]["evidence"] == "later-save"
    other = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "second-session"},
    )
    assert (
        await client.get(
            path.replace(session["id"], other.json()["id"]),
            params={"run_id": run, "section": "blocked"},
        )
    ).status_code == 404
    assert (
        await client.get(path.replace(first, "expired"), params={"run_id": run, "section": "paths"})
    ).status_code == 410


async def test_checkpoint_diff_opens_the_saved_bytes_and_scopes_further_pages(client, history):
    _, run, first, last, _ = history
    path = f"/api/v1/runs/{run}/change-diff"
    options = {"path": "a.txt", "checkpoint_id": first, "view": "after"}
    response = await client.get(path, params=options)
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["rows"][0]["content"] == "checkpoint one"
    second = await client.get(path, params={**options, "checkpoint_id": last})
    assert second.json()["page"]["rows"][0]["content"] == "checkpoint two"
    before = await client.get(path, params={**options, "view": "before"})
    assert before.json()["page"]["rows"][0]["content"] == "before"
    mixed = await client.get(
        path, params={**options, "checkpoint_id": last, "document_id": page["document_id"]}
    )
    assert mixed.status_code == 409
    assert (await client.get(path, params={**options, "path": "private.txt"})).status_code == 404
    assert (
        await client.get(path, params={**options, "delivery_message_id": "final"})
    ).status_code == 422
    missing = await client.get(path, params={**options, "path": "b"})
    assert missing.json()["omitted_reason"] == "snapshot_unavailable"


async def test_checkpoint_cannot_open_snapshot_bytes_from_another_session_in_the_workspace(
    client, history
):
    session, run, _, _, point = history
    other = await seed_session(
        client,
        json={"workspace_id": session["workspace_id"], "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "another-snapshot-owner"},
    )
    assert other.status_code == 201, other.text
    checkpoint = await point("other-session-snapshot", b"private contents", other.json()["id"])
    response = await client.get(
        f"/api/v1/runs/{run}/change-diff",
        params={"path": "a.txt", "checkpoint_id": checkpoint, "view": "after"},
    )
    assert response.status_code == 200, response.text
    record = response.json()
    assert record["omitted_reason"] == "snapshot_unavailable"
    assert record["page"] is None and record["after_artifact_id"] is None
