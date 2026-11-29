"""Skill resource APIs preserve source files, versions, overrides, and deletion archives."""

import asyncio
from pathlib import Path

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_copy_dispatch import occupied_writer
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.skills import SkillDefinition
from zeekagent.modules.capabilities.files.internal.configuration.skill_files import render_skill
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def skills(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data", user_home=tmp_path / "home")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            yield app, client, settings


def body(name="example"):
    return {
        "definition": {
            "name": name,
            "description": "Use for example work.",
            "body": "Read the project guide.",
            "allowed_tools": ["read_file"],
        },
        "write_scope": {"scope": "user"},
    }


async def test_unchanged_runtime_skill_catalog_remains_available_during_a_write(skills):
    app, client, _ = skills
    created = await client.post("/api/v1/skills", json=body(), headers={"Idempotency-Key": "skill"})
    assert created.status_code == 201
    patched = await client.patch(
        created.headers["Location"], json={"enabled": False}, headers={"If-Match": '"1"'}
    )
    assert patched.status_code == 200
    catalog = app.state.skills.catalog
    expected = await catalog.available(None)
    async with occupied_writer(app), asyncio.timeout(2):
        listed = await catalog.available(None)
    assert listed == expected
    assert next(item for item in listed if item.id == created.json()["id"]).enabled is False


async def test_skill_creation_patch_and_delete_are_versioned_and_preserve_assets(skills):
    _, client, settings = skills
    created = await client.post("/api/v1/skills", json=body(), headers={"Idempotency-Key": "skill"})
    assert created.status_code == 201, created.text
    value = created.json()
    assert_design_schema("Skill", value)
    path = Path(value["source"]["path"])
    assert path == settings.data_dir / "skills" / "example" / "SKILL.md"
    assert b"allowed-tools: read_file" in await asyncio.to_thread(path.read_bytes)
    loaded = await client.get(created.headers["Location"])
    assert loaded.json() == value and loaded.headers["ETag"] == '"1"'
    assert (
        await client.post("/api/v1/skills", json=body(), headers={"Idempotency-Key": "skill"})
    ).json() == value
    changed = await client.patch(
        created.headers["Location"], json={"enabled": False}, headers={"If-Match": '"1"'}
    )
    assert changed.status_code == 200 and changed.json()["enabled"] is False
    stale = await client.patch(
        created.headers["Location"], json={"enabled": True}, headers={"If-Match": '"1"'}
    )
    assert stale.status_code == 412
    (path.parent / "asset.txt").write_text("Retain deleted resources")
    current = (await client.get(created.headers["Location"])).json()
    removed = await client.delete(
        created.headers["Location"], headers={"If-Match": f'"{current["version"]}"'}
    )
    assert removed.status_code == 204, removed.text
    assert not path.parent.exists()
    archives = list((settings.data_dir / "skills" / ".trash").glob("*/asset.txt"))
    assert len(archives) == 1 and archives[0].read_text() == "Retain deleted resources"
    assert (await client.get(created.headers["Location"])).status_code == 404
    assert all(
        item["source"]["scope"] == "builtin"
        for item in (await client.get("/api/v1/skills")).json()["items"]
    )


async def test_common_skill_is_read_only_and_managed_override_is_explicit(skills):
    _, client, settings = skills
    directory = settings.user_home / ".agents" / "skills" / "example"
    directory.mkdir(parents=True)
    raw = render_skill(SkillDefinition.model_validate(body()["definition"]))
    (directory / "SKILL.md").write_bytes(raw)
    common = next(
        item
        for item in (await client.get("/api/v1/skills")).json()["items"]
        if item["definition"]["name"] == "example"
    )
    assert common["source"]["scope"] == "user_common" and common["source"]["writable"] is False
    rejected = await client.patch(
        f"/api/v1/skills/{common['id']}",
        json={"definition": body()["definition"]},
        headers={"If-Match": '"1"'},
    )
    assert rejected.status_code == 403
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "override"}
    )
    assert created.status_code == 201
    effective = [
        item
        for item in (await client.get("/api/v1/skills")).json()["items"]
        if item["definition"]["name"] == "example"
    ]
    assert len(effective) == 1 and effective[0]["source"]["scope"] == "user_zeek"
    assert effective[0]["overridden_sources"][0]["scope"] == "user_common"
    assert (directory / "SKILL.md").read_bytes() == raw


async def test_skill_validation_reports_directory_mismatch_without_writing(skills):
    _, client, settings = skills
    result = await client.post(
        "/api/v1/skills/validations",
        json={"definition": body()["definition"], "directory_name": "other"},
    )
    assert result.status_code == 200 and result.json()["valid"] is False
    assert_design_schema("ValidationResult", result.json())
    assert not (settings.data_dir / "skills").exists()


async def test_invalid_override_does_not_silently_activate_a_lower_priority_skill(skills):
    _, client, settings = skills
    common = settings.user_home / ".agents" / "skills" / "example"
    common.mkdir(parents=True)
    (common / "SKILL.md").write_bytes(
        render_skill(SkillDefinition.model_validate(body()["definition"]))
    )
    original = next(
        item
        for item in (await client.get("/api/v1/skills")).json()["items"]
        if item["definition"]["name"] == "example"
    )
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "override"}
    )
    path = Path(created.json()["source"]["path"])
    await asyncio.to_thread(path.write_text, "Invalid frontmatter")
    result = await client.get("/api/v1/skills")
    assert result.status_code == 200, result.text
    assert not any(item["definition"]["name"] == "example" for item in result.json()["items"])
    assert (await client.get(f"/api/v1/skills/{original['id']}")).json() == original
    assert (await client.get("/api/v1/health")).json()["status"] == "degraded"


async def test_invalid_external_skill_does_not_block_independent_skills(skills):
    _, client, settings = skills
    directory = settings.user_home / ".agents" / "skills" / "external"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "---\nname: external\ndescription: External instructions.\n"
        "disable-model-invocation: true\n---\nMust not activate automatically.\n"
    )
    result = await client.get("/api/v1/skills")
    assert result.status_code == 200, result.text
    assert result.json()["items"]
    assert all(item["source"]["scope"] == "builtin" for item in result.json()["items"])
    health = (await client.get("/api/v1/health")).json()
    assert health["status"] == "degraded"
    assert "invalid_skill_source" in str(health)


async def test_repaired_override_becomes_available_and_clears_diagnostics(skills):
    _, client, settings = skills
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "repair"}
    )
    original = created.json()
    path = Path(original["source"]["path"])
    raw = await asyncio.to_thread(path.read_bytes)
    await asyncio.to_thread(path.write_text, "Invalid frontmatter")
    broken = await client.get("/api/v1/skills")
    assert broken.status_code == 200, broken.text
    assert original["id"] not in {item["id"] for item in broken.json()["items"]}
    assert (await client.get("/api/v1/health")).json()["status"] == "degraded"
    await asyncio.to_thread(path.write_bytes, raw)
    repaired = await client.get("/api/v1/skills")
    restored = next(item for item in repaired.json()["items"] if item["id"] == original["id"])
    assert restored["enabled"] is True
    assert restored["definition"] == original["definition"]
    assert restored["version"] > original["version"]
    assert (await client.get("/api/v1/health")).json()["status"] == "ok"


async def test_invalid_lower_source_does_not_hide_valid_higher_override(skills):
    _, client, settings = skills
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "valid-override"}
    )
    directory = settings.user_home / ".agents" / "skills" / "example"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("Invalid frontmatter")
    result = await client.get("/api/v1/skills")
    assert result.status_code == 200, result.text
    effective = [item for item in result.json()["items"] if item["definition"]["name"] == "example"]
    assert [item["id"] for item in effective] == [created.json()["id"]]


async def test_invalid_workspace_override_does_not_change_global_skill_versions(skills):
    _, client, settings = skills
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "global-source"}
    )
    original = created.json()
    root = settings.data_dir.parent / "workspace"
    root.mkdir()
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace-scope"},
    )
    assert workspace.status_code == 201, workspace.text
    override = root / ".zeek" / "skills" / "example"
    override.mkdir(parents=True)
    (override / "SKILL.md").write_text("Invalid frontmatter")
    scoped = await client.get("/api/v1/skills", params={"workspace_id": workspace.json()["id"]})
    assert scoped.status_code == 200, scoped.text
    assert original["id"] not in {item["id"] for item in scoped.json()["items"]}
    unscoped = await client.get(f"/api/v1/skills/{original['id']}")
    assert unscoped.status_code == 200, unscoped.text
    assert unscoped.json() == original


async def test_unreadable_skill_root_still_blocks_unknown_overrides(skills, monkeypatch):
    import os

    _, client, settings = skills
    root = settings.user_home / ".agents" / "skills"
    root.mkdir(parents=True)
    original = os.scandir

    def denied(path):
        if Path(path) == root:
            raise PermissionError("Unavailable root")
        return original(path)

    monkeypatch.setattr(os, "scandir", denied)
    result = await client.get("/api/v1/skills")
    assert result.status_code == 503, result.text
    assert "skill_discovery_unavailable" in result.text


async def test_delete_conflict_releases_pending_write_and_preserves_external_edit(
    skills, monkeypatch
):
    app, client, _ = skills
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "conflict"}
    )
    path = Path(created.json()["source"]["path"])
    original = app.state.skills.archive

    def edit_before_archive(change, identifier):
        path.write_bytes(
            render_skill(
                SkillDefinition.model_validate(
                    {**body()["definition"], "body": "Externally edited instructions."}
                )
            )
        )
        original(change, identifier)

    monkeypatch.setattr(app.state.skills, "archive", edit_before_archive)
    rejected = await client.delete(created.headers["Location"], headers={"If-Match": '"1"'})
    assert rejected.status_code == 409
    monkeypatch.setattr(app.state.skills, "archive", original)
    current = await client.get(created.headers["Location"])
    assert current.status_code == 200, current.text
    assert current.json()["definition"]["body"] == "Externally edited instructions."
    patched = await client.patch(
        created.headers["Location"],
        json={"enabled": False},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert patched.status_code == 200, patched.text


async def test_archived_skill_deletion_resumes_after_database_publication_failure(
    skills, monkeypatch
):
    app, client, settings = skills
    created = await client.post(
        "/api/v1/skills", json=body(), headers={"Idempotency-Key": "recovery"}
    )
    path = Path(created.json()["source"]["path"])
    (path.parent / "asset.txt").write_text("Preserved asset")
    current = await client.get(created.headers["Location"])
    original = app.state.skills.finalize

    async def unavailable(transaction, payload):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Injected publication failure.", 409)

    monkeypatch.setattr(app.state.skills, "finalize", unavailable)
    result = await client.delete(
        created.headers["Location"], headers={"If-Match": current.headers["ETag"]}
    )
    assert result.status_code == 409
    assert not path.parent.exists()
    monkeypatch.setattr(app.state.skills, "finalize", original)
    await app.state.skills.recover()
    assert (await client.get(created.headers["Location"])).status_code == 404
    assert all(
        item["source"]["scope"] == "builtin"
        for item in (await client.get("/api/v1/skills")).json()["items"]
    )
    archives = list((settings.data_dir / "skills" / ".trash").glob("*/asset.txt"))
    assert len(archives) == 1 and archives[0].read_text() == "Preserved asset"
