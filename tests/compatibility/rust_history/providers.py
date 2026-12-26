"""Freeze the old provider index separately from a directly edited user file."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import httpx2

from tests.api.test_providers import create, definition, register_workspace, resolve
from tests.compatibility.rust_history.current26 import stopped_copy
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app


async def _offline(_request):
    raise AssertionError("Catalog fixtures cannot contact a model")


async def _credential(client: httpx.AsyncClient, *, revoke: bool) -> str:
    response = await client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "synthetic"},
        json={
            "source": "env",
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_TEST_COLD_CATALOG_KEY",
        },
    )
    response.raise_for_status()
    if revoke:
        result = await client.delete(
            response.headers["Location"], headers={"If-Match": response.headers["ETag"]}
        )
        assert result.status_code == 204
    return response.json()["id"]


async def catalog_case(directory: Path, state: str) -> Path:
    profile = directory / "profile"
    profile.mkdir()
    path = profile / "config.yaml"
    cached = state in {
        "catalog-deleted",
        "catalog-disabled",
        "catalog-replaced",
        "catalog-recreated",
    }
    env = {"ZEEK_USER_HOME": str(directory / "home"), "ZEEK_TEST_COLD_CATALOG_KEY": "synthetic"}
    with patch.dict(os.environ, env):
        app = create_app(
            AppSettings(data_dir=profile),
            start_executor=False,
            model_transport=httpx2.MockTransport(_offline),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
            ) as client,
        ):
            project, owner = await register_workspace(client, directory)
            workspace_model = definition()
            workspace_model["base_url"] = "https://project.example.test/v1"
            if state == "catalog-inactive":
                folder = project / ".zeek"
                folder.mkdir(exist_ok=True)
                entry = {"enabled": True, "definition": workspace_model}
                (folder / "config.yaml").write_text(
                    json.dumps({"providers": {"test": entry}}), encoding="utf-8"
                )
                listed = await client.get("/api/v1/providers", params={"workspace_id": owner})
                assert listed.raise_for_status().json()["items"][0]["enabled"] is False
            else:
                entry = await create(
                    client,
                    "local",
                    definition=workspace_model,
                    write_scope={"scope": "workspace", "workspace_id": owner},
                )
                assert entry.raise_for_status().json()["enabled"] is True
            if cached:
                original = (await create(client, "original")).raise_for_status()
                stale = path.read_bytes()
                url = original.headers["Location"]
                headers = {"If-Match": original.headers["ETag"]}
                if state != "catalog-disabled":
                    removed = await client.delete(url, headers=headers)
                    assert removed.status_code == 204
                else:
                    held = await client.patch(url, headers=headers, json={"enabled": False})
                    assert held.raise_for_status().json()["enabled"] is False
                if state == "catalog-recreated":
                    fresh = (await create(client, "replacement")).raise_for_status()
                    assert fresh.json()["id"] != original.json()["id"]
                elif state == "catalog-replaced":
                    other = {"enabled": True, "definition": definition()}
                    path.write_text(json.dumps({"providers": {"test": other}}), encoding="utf-8")
                else:
                    path.write_bytes(stale)
            else:
                user_model = definition()
                if state in {"catalog-revoked", "catalog-credential"}:
                    user_model["credential_ref"] = await _credential(
                        client, revoke=state == "catalog-revoked"
                    )
                user = {"enabled": True, "definition": user_model}
                path.write_text(json.dumps({"providers": {"test": user}}), encoding="utf-8")
                if state == "catalog-workspace":
                    assert (await resolve(app)).provider_scope == "user"
                    assert (await resolve(app, workspace_id=owner)).provider_scope == "workspace"
    (profile / "blobs").mkdir(exist_ok=True)
    copy = stopped_copy(profile / "zeek.db")
    with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT count(*) FROM zeek_provider_versions").fetchone()[0] > 0
        assert db.execute(
            "SELECT count(*) FROM zeek_providers WHERE workspace_id IS NULL"
        ).fetchone()[0] == int(cached) + int(state == "catalog-recreated")
    return copy
