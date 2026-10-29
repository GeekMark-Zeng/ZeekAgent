"""Uploads persist verified bytes and feed native image messages without local paths."""

import base64
import json

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import app as app
from tests.api.test_run_execution import wait_status
from tests.integrations.test_models import anthropic_stream, binding, chat_stream, responses_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aKxkAAAAASUVORK5CYII="
)


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as client:
        yield client


async def upload(client, data=PNG, media="image/png", key="upload", **fields):
    return await client.post(
        "/api/v1/artifacts",
        files={"file": ("picture.png", data, media)},
        data=fields,
        headers={"Idempotency-Key": key},
    )


async def test_upload_replay_retains_metadata_content_and_one_creation_event(app, client):
    first = await upload(client, filename="../../safe.png")
    assert first.status_code == 201, first.text
    resource = first.json()
    assert_design_schema("Artifact", resource)
    assert resource["filename"] == "safe.png"
    assert resource["status"] == "ready"
    replay = await upload(client, filename="../../safe.png")
    assert replay.json() == resource
    assert (await upload(client, data=b"changed", media="text/plain")).status_code == 409
    assert (await client.get(first.headers["Location"])).json() == resource
    downloaded = await client.get(resource["content_url"])
    assert downloaded.content == PNG
    assert downloaded.headers["Content-Type"] == "image/png"
    assert "attachment;" in downloaded.headers["Content-Disposition"]
    assert resource["digest"] in downloaded.headers["ETag"]
    async with app.state.connections.business.engine.connect() as connection:
        from sqlalchemy import select

        from zeekagent.modules.storage.internal.persistence.tables import events

        names = (await connection.execute(select(events.c.type))).scalars().all()
    assert names.count("artifact.created") == 1


@pytest.mark.parametrize(
    "value,expected",
    [
        ("bytes=1-3", b"bcd"),
        ("bytes=4-", b"ef"),
        ("bytes=-2", b"ef"),
        ("bytes=0-99", b"abcdef"),
        ("bytes=-99", b"abcdef"),
    ],
)
async def test_download_single_ranges(client, value, expected):
    resource = (await upload(client, data=b"abcdef", media="text/plain")).json()
    response = await client.get(resource["content_url"], headers={"Range": value})
    assert response.status_code == 206
    assert response.content == expected
    assert response.headers["Content-Range"].endswith("/6")
    assert int(response.headers["Content-Length"]) == len(expected)


@pytest.mark.parametrize(
    "value", ["bytes=6-", "bytes=-0", "bytes=4-2", "bytes=0-1,3-4", "items=0-1"]
)
async def test_invalid_or_multiple_ranges_return_416(client, value):
    resource = (await upload(client, data=b"abcdef", media="text/plain")).json()
    response = await client.get(resource["content_url"], headers={"Range": value})
    assert response.status_code == 416
    assert response.json()["error"]["code"] == "range_not_satisfiable"
    assert response.headers["Content-Range"] == "bytes */6"


async def test_upload_rejects_type_spoofing_and_accepts_opaque_import(client):
    assert (await upload(client, data=b"not an image")).status_code == 415
    assert (await upload(client, media="image/jpeg")).status_code == 415
    archive = b"PK\x03\x04\x00\xff"
    response = await upload(client, data=archive, media="application/zip", purpose="import")
    assert response.status_code == 201
    assert response.json()["media_type"] == "application/octet-stream"
    assert (await client.get(response.json()["content_url"])).content == archive


async def test_upload_rejects_unknown_duplicate_and_missing_fields(client):
    assert (await upload(client, unknown="value")).status_code == 422
    duplicate = await client.post(
        "/api/v1/artifacts",
        headers={"Idempotency-Key": "duplicate"},
        files=[
            ("file", ("a.txt", b"a", "text/plain")),
            ("purpose", (None, "message")),
            ("purpose", (None, "import")),
        ],
    )
    assert duplicate.status_code == 422
    assert (await upload(client, session_id="missing")).status_code == 404
    missing = await client.post(
        "/api/v1/artifacts", json={}, headers={"Idempotency-Key": "missing"}
    )
    assert missing.status_code == 422


async def test_multipart_is_bounded_before_parsing_and_not_accepted_elsewhere(client, app):
    response = await upload(
        client, data=b"x" * app.state.settings.max_request_bytes, media="text/plain"
    )
    assert response.status_code == 413
    assert not (app.state.settings.data_dir / "blobs").exists()
    assert (await client.post("/api/v1/sessions", files={"file": b"x"})).status_code == 415


async def test_tampered_and_missing_blob_never_served_as_original(client, app):
    resource = (await upload(client)).json()
    path = app.state.settings.data_dir / "blobs" / resource["digest"][7:]
    path.write_bytes(b"corrupt")
    assert (await client.get(resource["content_url"])).status_code == 503
    assert (await upload(client, key="new")).status_code == 503
    path.unlink()
    assert (await client.get(resource["content_url"])).status_code == 503


@pytest.mark.parametrize(
    "protocol,accepted_types",
    [
        ("openai_chat", ["image/png"]),
        ("openai_responses", ["image/png"]),
        ("anthropic_messages", ["image/png"]),
        ("openai_chat", ["image/jpeg"]),
    ],
)
async def test_uploaded_image_obeys_declared_types_and_reaches_native_provider(
    tmp_path, protocol, accepted_types
):
    requests = []

    async def respond(request):
        payload = json.loads(request.content)
        if payload["model"] == "intent-model":
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=json_stream(decision("question")),
            )
        requests.append(payload)
        stream = {
            "openai_chat": chat_stream,
            "openai_responses": responses_stream,
            "anthropic_messages": anthropic_stream,
        }[protocol]()
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, text=stream)

    definition = binding(protocol).provider.model_dump(mode="json")
    definition["model_profiles"][0]["image_media_types"] = accepted_types
    auxiliary = binding("openai_chat").provider.model_dump(mode="json")
    auxiliary["name"] = "auxiliary"
    auxiliary["model_profiles"][0]["name"] = "intent-model"
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "pipeline": {"intent": "off", "intent_model_ref": "auxiliary/intent-model"},
                },
                "providers": {
                    "test": {"enabled": True, "definition": definition},
                    "auxiliary": {"enabled": True, "definition": auxiliary},
                },
            }
        ),
        encoding="utf-8",
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            artifact = (await upload(client)).json()
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            accepted = await client.post(
                f"/api/v1/sessions/{session['id']}/turns",
                json={
                    "input": {
                        "content_blocks": [
                            {"type": "image", "artifact_id": artifact["id"], "detail": "high"}
                        ]
                    }
                },
                headers={"Idempotency-Key": "turn"},
            )
            assert accepted.status_code == 202, accepted.text
            run_id = accepted.json()["run_id"]
            run = await wait_status(client, run_id, {"succeeded", "failed", "paused"})
            if "image/png" not in accepted_types:
                assert run["status"] == "failed"
                assert requests == []
                return
            assert run["status"] == "succeeded", run
            assert len(requests) == 1
            body = json.dumps(requests[0])
            assert base64.b64encode(PNG).decode() in body
            assert "image/png" in body
            if protocol != "anthropic_messages":
                assert '"detail": "high"' in body
            page = (await client.get(f"/api/v1/runs/{run_id}/artifacts")).json()
            assert_design_schema("ArtifactPage", page)
            assert [value["id"] for value in page["items"]] == [artifact["id"]]
