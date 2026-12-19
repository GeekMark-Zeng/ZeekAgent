"""Conversation exports freeze public data and publish verified downloadable results."""

import asyncio
import io
import json
import zipfile

import httpx
import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import PNG, upload
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.config import AppSettings
from zeekagent.domain.exports import ExportSettings
from zeekagent.domain.resources import ContentBlock, SessionCreate
from zeekagent.service.bootstrap import create_app


async def message(app, session_id, text, **kwargs):
    async with app.state.connections.business.transaction() as transaction:
        return await HistoryService(app.state.connections.business).record_message(
            transaction, session_id, "assistant", [ContentBlock(type="text", text=text)], **kwargs
        )


async def accept(client, session_id, format="json", key="export", **options):
    return await client.post(
        f"/api/v1/sessions/{session_id}/exports",
        json={"format": format, **options},
        headers={"Idempotency-Key": key},
    )


async def execute(app):
    lease = await app.state.jobs.claim_next({"export"})
    result = await app.state.exports.execute(lease)
    completed = await app.state.jobs.finish(lease, "succeeded", result=result)
    return lease, completed


@pytest.mark.parametrize(
    "format,media,marker",
    [
        ("json", "application/json", b'"schema_version"'),
        ("html", "text/html", b"<!doctype html>"),
        ("markdown", "text/markdown", b"# Conversation export"),
    ],
)
async def test_export_formats_publish_real_artifact_and_job_result(
    app, client, format, media, marker
):
    run = await seed_run(app)
    await message(app, run.session_id, "Public answer.")
    accepted = await accept(client, run.session_id, format)
    assert accepted.status_code == 202, accepted.text
    assert_design_schema("JobAccepted", accepted.json())
    _, job = await execute(app)
    assert job.artifact_ids == [job.result.artifact_id]
    response = await client.get(f"/api/v1/jobs/{job.id}")
    assert_design_schema("Job", response.json())
    artifact = await app.state.artifacts.get(job.result.artifact_id)
    download = await client.get(artifact.content_url)
    assert download.status_code == 200 and download.headers["Content-Type"].startswith(media)
    assert marker in download.content and b"Public answer." in download.content
    assert "attachment;" in download.headers["Content-Disposition"]


async def test_acceptance_freezes_history_and_idempotency_does_not_refreeze(app, client):
    run = await seed_run(app)
    await message(app, run.session_id, "First answer.")
    first = await accept(client, run.session_id)
    await message(app, run.session_id, "Later answer.")
    assert (await accept(client, run.session_id)).json() == first.json()
    assert (await accept(client, run.session_id, format="html")).status_code == 409
    _, job = await execute(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    assert b"First answer." in data and b"Later answer." not in data


async def test_default_omits_child_messages_but_details_include_public_records(app, client):
    await seed_run(app)
    run = await app.state.runs.claim("export-test")
    journal = ExecutionJournal(app.state.connections.business)
    parent = await journal.begin_invocation(run.id, 1, "main")
    child = await journal.begin_invocation(run.id, 1, "child", kind="subagent", parent_id=parent.id)
    await message(app, run.session_id, "Main answer.", turn_id=run.turn_id, invocation_id=parent.id)
    await message(app, run.session_id, "Child detail.", turn_id=run.turn_id, invocation_id=child.id)
    await accept(client, run.session_id)
    _, job = await execute(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    document = json.loads(data)
    assert b"Main answer." in data and b"Child detail." not in data
    assert document["subagent_summaries"][0]["invocation_id"] == child.id
    await accept(client, run.session_id, key="detailed", include_subagent_details=True)
    _, job = await execute(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    assert b"Child detail." in data
    assert len(json.loads(data)["invocations"]) == 2


@pytest.mark.parametrize(
    "images,artifacts,expected",
    [(True, False, {"image"}), (False, True, {"text"}), (True, True, {"image", "text"})],
)
async def test_zip_options_select_independent_artifact_classes_and_relative_links(
    app, client, images, artifacts, expected
):
    run = await seed_run(app)
    image = (await upload(client)).json()
    text = (await upload(client, data=b"Text artifact", media="text/plain", key="text")).json()
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction,
            run.session_id,
            "assistant",
            [
                ContentBlock(type="image", artifact_id=image["id"]),
                ContentBlock(type="artifact", artifact_id=text["id"]),
            ],
        )
    await accept(
        client, run.session_id, format="html", include_images=images, include_artifacts=artifacts
    )
    _, job = await execute(app)
    artifact, data = await app.state.artifacts.content(job.result.artifact_id)
    assert artifact.media_type == "application/zip"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        wanted = {image["id"] if kind == "image" else text["id"] for kind in expected}
        assert {item["id"] for item in manifest["artifacts"]} == wanted
        for item in manifest["artifacts"]:
            assert item["bundle_path"] in archive.namelist()
            assert item["bundle_path"].encode() in archive.read("conversation.html")
            assert archive.read(item["bundle_path"]) == (
                PNG if item["id"] == image["id"] else b"Text artifact"
            )
        assert all(not name.startswith(("/", "..")) for name in archive.namelist())


async def test_corrupt_selected_artifact_fails_export_instead_of_omitting_it(app, client):
    run = await seed_run(app)
    image = (await upload(client)).json()
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction,
            run.session_id,
            "assistant",
            [ContentBlock(type="image", artifact_id=image["id"])],
        )
    await accept(client, run.session_id, include_images=True)
    (app.state.connections.settings.data_dir / "blobs" / image["digest"][7:]).write_bytes(
        b"corrupt"
    )
    lease = await app.state.jobs.claim_next({"export"})
    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError, match="integrity"):
        await app.state.exports.execute(lease)


async def test_local_export_replay_reuses_artifact_after_worker_restart(app, client):
    run = await seed_run(app)
    await accept(client, run.session_id, include_images=True)
    lease = await app.state.jobs.claim_next({"export"})
    first = await app.state.exports.execute(lease)
    await app.state.jobs.recover_interrupted()
    new_lease, completed = await execute(app)
    assert new_lease.job.id == lease.job.id and completed.result == first
    async with app.state.connections.business.engine.connect() as connection:
        names = list((await connection.execute(select(events.c.type))).scalars())
        pins = list((await connection.execute(select(retention_pins.c.target_id))).scalars())
    assert names.count("artifact.created") == 1
    assert first.artifact_id in pins


async def test_html_and_markdown_preserve_text_without_executing_embedded_markup(app, client):
    run = await seed_run(app)
    attack = '</pre><script>alert("bad")</script>\n`````\n[link](javascript:alert(1))'
    await message(app, run.session_id, attack)
    await accept(client, run.session_id, format="html")
    _, job = await execute(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    assert b"<script>" not in data and b"&lt;script&gt;" in data
    await accept(client, run.session_id, format="markdown", key="markdown")
    _, job = await execute(app)
    _, data = await app.state.artifacts.content(job.result.artifact_id)
    assert b"``````text\n" in data and attack.encode() in data


async def test_source_limit_rejects_atomically_without_queuing_a_partial_export(app, client):
    run = await seed_run(app)
    app.state.exports.settings.max_bytes = 1
    response = await accept(client, run.session_id)
    assert response.status_code == 413
    assert await app.state.jobs.claim_next({"export"}) is None


async def test_background_export_finishes_without_a_model_provider(tmp_path):
    application = create_app(
        AppSettings(data_dir=tmp_path, exports=ExportSettings(max_bytes=1024 * 1024))
    )
    async with application.router.lifespan_context(application):
        session = await ResourceService(application.state.connections.business).create_session(
            SessionCreate(workspace_id=None, execution_mode="trusted_local"), "session"
        )
        await message(application, session.body["id"], "Export without a model.")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(application), base_url="http://127.0.0.1:8765"
        ) as client:
            accepted = await accept(client, session.body["id"])
            async with asyncio.timeout(5):
                while True:
                    job = await application.state.jobs.get(accepted.json()["job_id"])
                    if job.status in {"succeeded", "failed"}:
                        break
                    await asyncio.sleep(0.01)
            assert job.status == "succeeded", job.diagnostics
