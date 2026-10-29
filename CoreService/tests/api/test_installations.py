"""Reviewed package bytes are installed once, with failed preparations kept inactive."""

import asyncio
import json

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import running_service as running_service
from tests.api.test_workflow_conversion import document as document
from tests.application.test_packages import skill
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.domain.errors import ErrorCode, ServiceError


async def skill_ids(client):
    return {item["id"] for item in (await client.get("/api/v1/skills")).json()["items"]}


async def create_plan(client, path, kind="skill", key="plan", **extra):
    return await client.post(
        f"/api/v1/{'skills' if kind == 'skill' else 'plugins'}/import-plans",
        json={
            "source_ref": {"kind": "local", "path": str(path)},
            "write_scope": {"scope": "user"},
            **extra,
        },
        headers={"Idempotency-Key": key},
    )


async def execute(client, plan, key="execute"):
    return await client.post(
        f"/api/v1/installation-plans/{plan['id']}/execute",
        json={"plan_digest": plan["digest"], "expected_version": plan["version"]},
        headers={"If-Match": f'"{plan["version"]}"', "Idempotency-Key": key},
    )


async def finished(client, identifier):
    async with asyncio.timeout(15):
        while True:
            value = (await client.get(f"/api/v1/jobs/{identifier}")).json()
            if value["status"] in {"succeeded", "failed", "recovery_required"}:
                return value
            await asyncio.sleep(0.01)


def write_plugin(path, name="example", *, python=False):
    (path / "skills" / "sample").mkdir(parents=True)
    (path / "skills" / "sample" / "SKILL.md").write_bytes(skill())
    components = {"skills": ["skills/sample"]}
    if python:
        components["mcp"] = ["mcp.json"]
        (path / "mcp.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "server": {
                            "enabled": False,
                            "connection": {
                                "transport": "stdio",
                                "execution_mode": "trusted_local",
                                "command": "python",
                                "args": ["server.py"],
                            },
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (path / "server.py").write_text(
            "raise RuntimeError('Never run during installation')", encoding="utf-8"
        )
    (path / "plugin.json").write_text(
        json.dumps(
            {"schema_version": "1.0", "name": name, "version": "1.0.0", "components": components}
        ),
        encoding="utf-8",
    )


async def test_skill_installation_uses_reviewed_bytes_and_preserves_resources(
    running_service, tmp_path
):
    app, client, _, _ = running_service
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "SKILL.md").write_bytes(skill())
    (source / "reference.txt").write_bytes(b"Frozen evidence")
    response = await create_plan(client, source)
    assert response.status_code == 201, response.text
    plan = response.json()
    assert_design_schema("InstallationPlan", plan)
    assert not (app.state.settings.data_dir / "skills" / "sample").exists()
    (source / "reference.txt").write_bytes(b"Changed after preview")
    assert (await create_plan(client, source)).json() == plan
    accepted = await execute(client, plan)
    assert accepted.status_code == 202, accepted.text
    assert (await execute(client, plan)).json() == accepted.json()
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert_design_schema("InstallationJobResult", job["result"])
    installed = (
        await client.get("/api/v1/skills/" + job["result"]["installed_resource_id"])
    ).json()
    assert installed["definition"]["name"] == "sample"
    assert installed["resource_paths"] == ["reference.txt"]
    assert (
        app.state.settings.data_dir / "skills" / "sample" / "reference.txt"
    ).read_bytes() == b"Frozen evidence"
    assert (await client.get(f"/api/v1/installation-plans/{plan['id']}")).json()[
        "status"
    ] == "completed"


async def test_multiple_plugins_preserve_namespaces_and_independent_activation(
    running_service, tmp_path
):
    _, client, _, _ = running_service
    baseline = await skill_ids(client)
    identifiers = []
    for name in ["first", "second"]:
        source = tmp_path / name
        write_plugin(source, name)
        response = await create_plan(client, source, "plugin", name)
        assert response.status_code == 201, response.text
        accepted = await execute(client, response.json(), name)
        assert accepted.status_code == 202, accepted.text
        job = await finished(client, accepted.json()["job_id"])
        assert job["status"] == "succeeded", job
        identifiers.append(job["result"]["installed_resource_id"])
    plugins = await client.get("/api/v1/plugins")
    assert_design_schema("PluginPage", plugins.json())
    assert len(plugins.json()["items"]) == 2
    skills = [
        item
        for item in (await client.get("/api/v1/skills")).json()["items"]
        if item["id"] not in baseline
    ]
    assert len(skills) == 2
    assert {item["source"]["qualified_name"] for item in skills} == {
        "plugin:user:first/sample",
        "plugin:user:second/sample",
    }
    read = await client.get("/api/v1/skills/" + skills[0]["id"])
    assert read.status_code == 200, read.text
    changed = await client.patch(
        "/api/v1/plugins/" + identifiers[0], json={"enabled": False}, headers={"If-Match": '"1"'}
    )
    assert changed.status_code == 200, changed.text
    states = {
        item["source"]["qualified_name"]: item["enabled"]
        for item in (await client.get("/api/v1/skills")).json()["items"]
        if item["id"] not in baseline
    }
    assert states == {"plugin:user:first/sample": False, "plugin:user:second/sample": True}
    enabled = await client.patch(
        "/api/v1/plugins/" + identifiers[0], json={"enabled": True}, headers={"If-Match": '"2"'}
    )
    assert enabled.status_code == 200, enabled.text
    removed = await client.delete("/api/v1/plugins/" + identifiers[0], headers={"If-Match": '"3"'})
    assert removed.status_code == 204, removed.text
    assert (await client.get("/api/v1/plugins/" + identifiers[0])).status_code == 404
    assert await skill_ids(client) == baseline | {
        item["id"]
        for item in skills
        if item["source"]["qualified_name"] == "plugin:user:second/sample"
    }


async def test_dependency_failure_never_publishes_plugin_components(
    running_service, tmp_path, monkeypatch
):
    import zeekagent.modules.service.internal.application.installations as implementation

    _, client, _, _ = running_service
    source = tmp_path / "python-plugin"
    baseline = await skill_ids(client)
    write_plugin(source, python=True)

    async def fail(*args):
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Dependency preparation failed.", 503)

    monkeypatch.setattr(implementation, "prepare_environment", fail)
    response = await create_plan(client, source, "plugin")
    assert response.status_code == 201, response.text
    accepted = await execute(client, response.json())
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "failed", job
    assert (await client.get("/api/v1/plugins")).json()["items"] == []
    assert await skill_ids(client) == baseline
    assert (await client.get("/api/v1/mcp-servers")).json()["items"] == []
    plan = (await client.get("/api/v1/installation-plans/" + response.json()["id"])).json()
    assert plan["status"] == "failed"


async def test_mcp_environment_and_component_preferences_survive_plugin_toggle(
    running_service, tmp_path
):
    import sys
    from pathlib import Path

    _, client, _, _ = running_service
    source = tmp_path / "managed-python"
    write_plugin(source, python=True)
    plan_response = await create_plan(client, source, "plugin")
    assert plan_response.status_code == 201, plan_response.text
    accepted = await execute(client, plan_response.json())
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["environment_id"] is not None
    servers = (await client.get("/api/v1/mcp-servers")).json()["items"]
    assert len(servers) == 1
    server = servers[0]
    assert server["enabled"] is False
    assert server["connection"]["command"] != sys.executable
    assert await asyncio.to_thread(Path(server["connection"]["command"]).is_file)
    assert server["connection"]["args"] == ["-B", "server.py"]
    plugin_id = job["result"]["installed_resource_id"]
    disabled = await client.patch(
        "/api/v1/plugins/" + plugin_id, json={"enabled": False}, headers={"If-Match": '"1"'}
    )
    assert disabled.status_code == 200, disabled.text
    current = (await client.get("/api/v1/mcp-servers/" + server["id"])).json()
    enabled = await client.patch(
        "/api/v1/mcp-servers/" + server["id"],
        json={"enabled": True},
        headers={"If-Match": f'"{current["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["enabled"] is False
    restored = await client.patch(
        "/api/v1/plugins/" + plugin_id, json={"enabled": True}, headers={"If-Match": '"2"'}
    )
    assert restored.status_code == 200, restored.text
    assert (await client.get("/api/v1/mcp-servers/" + server["id"])).json()["enabled"] is True
    removed = await client.delete("/api/v1/plugins/" + plugin_id, headers={"If-Match": '"3"'})
    assert removed.status_code == 204, removed.text


async def test_conflicting_skill_import_can_be_renamed_without_overwriting_existing_files(
    running_service, tmp_path
):
    app, client, _, _ = running_service
    source = tmp_path / "rename-source"
    source.mkdir()
    (source / "SKILL.md").write_bytes(skill())
    existing = app.state.settings.data_dir / "skills" / "sample"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_bytes(
        skill().replace(b"Keep supported evidence.", b"Original installed skill.")
    )
    rejected = await create_plan(client, source)
    assert rejected.status_code == 409
    renamed = await create_plan(client, source, key="renamed", conflict_policy="rename")
    assert renamed.status_code == 201, renamed.text
    accepted = await execute(client, renamed.json())
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    installed = (
        await client.get("/api/v1/skills/" + job["result"]["installed_resource_id"])
    ).json()
    assert installed["definition"]["name"].startswith("sample-")
    assert b"Original installed skill." in (existing / "SKILL.md").read_bytes()


async def test_publication_failure_keeps_a_moved_skill_inactive_until_explicit_job_resume(
    running_service, tmp_path, monkeypatch
):
    import zeekagent.modules.service.internal.application.installations as implementation

    _, client, _, _ = running_service
    source = tmp_path / "publication-gap"
    baseline = await skill_ids(client)
    source.mkdir()
    (source / "SKILL.md").write_bytes(skill())
    plan = (await create_plan(client, source)).json()
    original = implementation.publish_components

    async def fail(*args):
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Publication transaction failed.", 503)

    monkeypatch.setattr(implementation, "publish_components", fail)
    accepted = await execute(client, plan)
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "failed", job
    assert await skill_ids(client) == baseline
    monkeypatch.setattr(implementation, "publish_components", original)
    resumed = await client.post(
        f"/api/v1/jobs/{job['id']}/resume",
        json={"expected_version": job["version"]},
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": "resume"},
    )
    assert resumed.status_code == 202, resumed.text
    completed = await finished(client, job["id"])
    assert completed["status"] == "succeeded", completed
    assert await skill_ids(client) == baseline | {completed["result"]["installed_resource_id"]}


async def test_plugin_workflow_template_is_readable_compilable_and_explicitly_enabled(
    running_service, tmp_path, approval_document
):
    _, client, _, session = running_service
    source = tmp_path / "workflow-plugin"
    source.mkdir()
    (source / "plugin.json").write_text(
        json.dumps(
            {
                "name": "workflow-plugin",
                "version": "1.0.0",
                "components": {"workflows": ["workflow.json"]},
            }
        ),
        encoding="utf-8",
    )
    (source / "workflow.json").write_text(json.dumps(approval_document), encoding="utf-8")
    response = await create_plan(client, source, "plugin")
    assert response.status_code == 201, response.text
    accepted = await execute(client, response.json())
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    workflows = await client.get("/api/v1/workflows")
    assert workflows.status_code == 200, workflows.text
    workflow = workflows.json()["items"][0]
    assert workflow["enabled"] is False
    assert workflow["template_document"]["id"] == approval_document["id"]
    path = "/api/v1/workflows/" + workflow["id"]
    compiled = await client.post(
        path + "/versions",
        json={"source": {"format": "json", "document": workflow["template_document"]}},
        headers={"If-Match": '"1"', "Idempotency-Key": "compile"},
    )
    assert compiled.status_code == 201, compiled.text
    enabled = await client.patch(path, json={"enabled": True}, headers={"If-Match": '"2"'})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["enabled"] is True
    run = await client.post(
        path + "/runs",
        json={
            "session_id": session,
            "version_id": compiled.json()["id"],
            "input": {"topic": "Package workflow"},
        },
        headers={"Idempotency-Key": "workflow-run"},
    )
    assert run.status_code == 202, run.text
    from tests.api.test_run_execution import wait_status

    waiting = await wait_status(client, run.json()["run_id"], {"waiting_input", "failed"})
    assert waiting["status"] == "waiting_input", waiting


async def test_changed_plugin_script_is_rejected_before_mcp_launch(running_service, tmp_path):
    from pathlib import Path

    _, client, _, _ = running_service
    source = tmp_path / "tampered-plugin"
    write_plugin(source, python=True)
    plan = (await create_plan(client, source, "plugin")).json()
    accepted = await execute(client, plan)
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    plugin = (await client.get("/api/v1/plugins/" + job["result"]["installed_resource_id"])).json()
    path = Path(plugin["source"]["path"]) / "server.py"
    await asyncio.to_thread(path.write_bytes, b"raise RuntimeError('Modified unreviewed code')")
    server = (await client.get("/api/v1/mcp-servers")).json()["items"][0]
    current = await client.get("/api/v1/mcp-servers/" + server["id"])
    assert current.status_code == 409, current.text
    health = (await client.get("/api/v1/plugins/" + plugin["id"])).json()
    assert health["status"] == "unavailable"
    assert health["diagnostics"][-1]["code"] == "plugin_integrity_failed"


async def test_uninstalled_plugin_can_be_imported_again_with_fresh_resource_identities(
    running_service, tmp_path
):
    _, client, _, _ = running_service
    source = tmp_path / "reinstall"
    write_plugin(source)
    first = (await create_plan(client, source, "plugin", "first")).json()
    accepted = await execute(client, first, "first")
    previous = await finished(client, accepted.json()["job_id"])
    assert previous["status"] == "succeeded", previous
    old = previous["result"]["installed_resource_id"]
    removed = await client.delete("/api/v1/plugins/" + old, headers={"If-Match": '"1"'})
    assert removed.status_code == 204, removed.text
    second = await create_plan(client, source, "plugin", "second")
    assert second.status_code == 201, second.text
    accepted = await execute(client, second.json(), "second")
    installed = await finished(client, accepted.json()["job_id"])
    assert installed["status"] == "succeeded", installed
    assert installed["result"]["installed_resource_id"] != old
    assert len((await client.get("/api/v1/plugins")).json()["items"]) == 1


async def test_failed_plan_can_be_replaced_and_cannot_resume_over_its_replacement(
    running_service, tmp_path, monkeypatch
):
    import zeekagent.modules.service.internal.application.installations as implementation

    _, client, _, _ = running_service
    source = tmp_path / "retry-plan"
    write_plugin(source, python=True)
    original = implementation.prepare_environment

    async def fail(*args):
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Unavailable dependency.", 503)

    monkeypatch.setattr(implementation, "prepare_environment", fail)
    first = (await create_plan(client, source, "plugin", "first")).json()
    accepted = await execute(client, first, "first")
    old = await finished(client, accepted.json()["job_id"])
    assert old["status"] == "failed", old
    monkeypatch.setattr(implementation, "prepare_environment", original)
    second = await create_plan(client, source, "plugin", "replacement")
    assert second.status_code == 201, second.text
    accepted = await execute(client, second.json(), "replacement")
    new = await finished(client, accepted.json()["job_id"])
    assert new["status"] == "succeeded", new
    stale = await client.post(
        f"/api/v1/jobs/{old['id']}/resume",
        json={"expected_version": old["version"]},
        headers={"If-Match": f'"{old["version"]}"', "Idempotency-Key": "resume-old"},
    )
    assert stale.status_code == 409, stale.text


@pytest.mark.parametrize("change,expected", [("digest", 409), ("version", 412), ("expired", 410)])
async def test_installation_requires_the_current_unexpired_reviewed_plan(
    running_service, tmp_path, monkeypatch, change, expected
):
    from datetime import datetime, timedelta

    import zeekagent.modules.service.internal.application.installation_plans as implementation

    _, client, _, _ = running_service
    source = tmp_path / "reviewed"
    baseline = await skill_ids(client)
    source.mkdir()
    (source / "SKILL.md").write_bytes(skill())
    response = await create_plan(client, source)
    assert response.status_code == 201, response.text
    plan = response.json()
    if change == "digest":
        plan["digest"] = "sha256:" + "0" * 64
    if change == "version":
        plan["version"] += 1
    if change == "expired":
        after = datetime.fromisoformat(plan["expires_at"]) + timedelta(seconds=1)
        monkeypatch.setattr(implementation, "utc_now", lambda: after)
    refused = await execute(client, plan)
    assert refused.status_code == expected, refused.text
    assert await skill_ids(client) == baseline
